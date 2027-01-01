"""Headless regressions for expensive arena scans and interrupted action proofs."""
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import time
import unittest
from unittest.mock import Mock,patch

import numpy as np
from PIL import Image

L=Path(__file__).resolve().parent
sys.path[:0]=[str(L),str(L.parent/'level-run')]
os.environ["PZ_CLIENT"]="tabs"
import adaptive_combat as ac
import any_vision as vision
import battle_roles as roles
import campaign_battle as battle
import combat_runtime as runtime
from control_priority import ManualIntervention
from lighting import STRONG,familiar_overlays
from live_scene import binding,snapshot
from move_index import index
from move_footprint import analyse
from scene_state import ActionLease,SceneTracker
import tabs_io


def frame(name="nincada-party",age=0,**hud):
    with Image.open(L/"fixtures"/(name+".png")) as im:
        result=im.convert("RGB")
    result.info.update(captured=time.monotonic()-age,hud=dict(
        map="Arena",playerPartyIndex=1,combatSession="test",combatProfile=True,**hud))
    return result


class Responsiveness(unittest.TestCase):
    def test_checked_step_is_single_use_fresh_and_revocable(self):
        board=frame()
        for case in ("fresh","stale","duplicate","blocked","turn-change"):
            now=[2.]
            def capture():
                now[0]+=.04
                im=board.copy()
                im.info.update(captured=now[0]-.01,hud=dict(board.info["hud"]))
                return im
            point=(512,272)
            paint=dict(aim=[],movement=[dict(u=1,v=0,x=512,y=272,step=point)])
            phase=SimpleNamespace(actor="me",capture=Mock(side_effect=capture),record=Mock(),
                own=lambda _:True,log=lambda _:[],click=Mock(),click_here=Mock(),
                cancel_card=Mock(),footprint=lambda *_:paint)
            sink=phase.click
            boundary=runtime.Boundary()
            boundary.tracker.clock=lambda:now[0]
            boundary.wrap(phase,{})
            with self.subTest(case=case),patch.object(runtime.time,"monotonic",side_effect=lambda:now[0]), \
                 patch.object(tabs_io,"ally_ready",return_value=True),patch.dict(os.environ,PZ_MOVE_DB=""):
                ready=boundary.plan(ac.AdaptiveTurn(),capture(),phase,1,{})
                self.assertIsNotNone(ready)
                phase.capture.reset_mock()
                phase.checked_step=ready if case=="duplicate" else capture()
                if case=="stale":now[0]+=.2
                if case=="blocked":paint["aim"]=[dict(u=0,v=0)]
                if case=="turn-change":phase.checked_step.info["hud"]["turnRole"]="ally"
                if case in ("blocked","turn-change"):
                    with self.assertRaises(runtime.CombatRecheck):
                        phase.click(*point)
                    sink.assert_not_called()
                else:
                    phase.click(*point)
                    sink.assert_called_once_with(*point)
                self.assertIsNone(phase.checked_step)
                self.assertEqual(phase.capture.call_count,int(case in ("stale","duplicate")))

    def test_a_walk_holds_while_a_wing_beats_over_its_tile(self):
        """2026-12-31 from 16:25:08: the free point of the tile moved with every picture, and the walk was held back twelve times."""
        board=frame()
        for step,allowed in (((512,272),True),((517,275),True),(None,False)):
            now=[2.]
            def capture():
                now[0]+=.04
                im=board.copy()
                im.info.update(captured=now[0]-.01,hud=dict(board.info["hud"]))
                return im
            paint=dict(aim=[],movement=[dict(u=1,v=0,x=512,y=272,step=step)] if step else [dict(u=0,v=-1,x=512,y=240,step=(512,240))])
            phase=SimpleNamespace(actor="me",capture=Mock(side_effect=capture),record=Mock(),own=lambda _:True,log=lambda _:[],
                                  click=Mock(),click_here=Mock(),cancel_card=Mock(),footprint=lambda *_:paint)
            sink=phase.click
            boundary=runtime.Boundary()
            boundary.tracker.clock=lambda:now[0]
            boundary.wrap(phase,{})
            with self.subTest(step=step),patch.object(runtime.time,"monotonic",side_effect=lambda:now[0]), \
                 patch.object(tabs_io,"ally_ready",return_value=True),patch.dict(os.environ,PZ_MOVE_DB=""):
                self.assertIsNotNone(boundary.plan(ac.AdaptiveTurn(),capture(),phase,1,{}))
                phase.checked_step=capture()
                if allowed:
                    phase.click(512,270)
                    sink.assert_called_once_with(512,270)
                else:
                    with self.assertRaisesRegex(runtime.CombatRecheck,"movement-not-legal"):
                        phase.click(512,270)

    def test_an_arrow_key_passes_the_same_last_check_as_a_click(self):
        board=frame()
        for case in ("open","card lit","turn-change"):
            now=[2.]
            def capture():
                now[0]+=.04
                im=board.copy()
                im.info.update(captured=now[0]-.01,hud=dict(board.info["hud"]))
                return im
            paint=dict(aim=[],movement=[dict(u=1,v=0,x=512,y=272,step=(512,272))])
            phase=SimpleNamespace(actor="me",capture=Mock(side_effect=capture),record=Mock(),
                own=lambda _:True,log=lambda _:[],click=Mock(),click_here=Mock(),press=Mock(),
                cancel_card=Mock(),footprint=lambda *_:paint)
            sink=phase.press
            boundary=runtime.Boundary()
            boundary.tracker.clock=lambda:now[0]
            boundary.wrap(phase,{})
            with self.subTest(case=case),patch.object(runtime.time,"monotonic",side_effect=lambda:now[0]), \
                 patch.object(tabs_io,"ally_ready",return_value=True),patch.dict(os.environ,PZ_MOVE_DB=""):
                boundary.plan(ac.AdaptiveTurn(),capture(),phase,1,{})
                phase.checked_key=capture()
                if case=="card lit":paint["aim"]=[dict(u=0,v=0)]
                if case=="turn-change":phase.checked_key.info["hud"]["turnRole"]="ally"
                if case=="open":
                    phase.press("Left")
                    sink.assert_called_once_with("Left")
                else:
                    with self.assertRaises(runtime.CombatRecheck):
                        phase.press("Left")
                    sink.assert_not_called()

    def test_a_picture_that_ages_while_its_paint_is_read_is_taken_again(self):
        """2026-12-26 22:51:53: Leech Seed against Steelix was dropped as expired on a busy computer, and the turn was lost."""
        board=frame()
        for case,sent in (("unchanged",True),("turn-change",False),("points",False)):
            now=[2.]
            slow=[]
            def capture():
                now[0]+=.04
                im=board.copy()
                im.info.update(captured=now[0]-.01,hud=dict(board.info["hud"]))
                if slow and case=="turn-change":im.info["hud"]["turnRole"]="ally"
                if slow and case=="points":im.info["hud"].update(pp=0,mp=0)
                return im
            point=(512,272)
            paint=dict(aim=[],movement=[dict(u=1,v=0,x=512,y=272,step=point)])
            def footprint(*_):
                if armed:
                    slow.append(1); now[0]+=1.3
                return paint
            armed=[]
            phase=SimpleNamespace(actor="me",capture=Mock(side_effect=capture),record=Mock(),
                own=lambda f:f.info["hud"].get("turnRole")!="ally",log=lambda _:[],click=Mock(),click_here=Mock(),
                cancel_card=Mock(),footprint=footprint)
            sink=phase.click
            boundary=runtime.Boundary()
            boundary.tracker.clock=lambda:now[0]
            boundary.wrap(phase,{})
            with self.subTest(case=case),patch.object(runtime.time,"monotonic",side_effect=lambda:now[0]), \
                 patch.object(tabs_io,"ally_ready",return_value=True),patch.dict(os.environ,PZ_MOVE_DB=""):
                self.assertIsNotNone(boundary.plan(ac.AdaptiveTurn(),capture(),phase,1,{}))
                phase.checked_step=capture()
                armed.append(1)
                if sent:
                    phase.click(*point)
                    sink.assert_called_once_with(*point)
                else:
                    with self.assertRaises(runtime.CombatRecheck):
                        phase.click(*point)
                    sink.assert_not_called()

    def test_slow_computer_renews_an_unchanged_board_but_never_a_changed_one(self):
        board=frame()
        for case in ("unchanged","turn-change","always-slow"):
            now=[2.]
            captures=[]
            def capture():
                captures.append(1)
                # The first picture taken for the click arrives after the plan's deadline.
                late=slow and (len(captures)==slow or case=="always-slow" and len(captures)>slow)
                now[0]+=1.05 if late else .04
                im=board.copy()
                im.info.update(captured=now[0]-.01,hud=dict(board.info["hud"]))
                now[0]+=(.8 if case=="always-slow" else .2) if late else 0   # .8: the picture itself is out of date
                if case=="turn-change" and slow and len(captures)>=slow:
                    im.info["hud"]["turnRole"]="ally"
                return im
            slow=0
            point=(512,272)
            paint=dict(aim=[],movement=[dict(u=1,v=0,x=512,y=272,step=point)])
            phase=SimpleNamespace(actor="me",capture=capture,record=Mock(),own=lambda _:True,log=lambda _:[],
                click=Mock(),click_here=Mock(),cancel_card=Mock(),footprint=lambda *_:paint)
            sink=phase.click
            boundary=runtime.Boundary()
            boundary.tracker.clock=lambda:now[0]
            boundary.wrap(phase,{})
            with self.subTest(case=case),patch.object(runtime.time,"monotonic",side_effect=lambda:now[0]), \
                 patch.object(tabs_io,"ally_ready",return_value=True),patch.dict(os.environ,PZ_MOVE_DB=""):
                first=board.copy()
                first.info.update(captured=now[0]-.01,hud=dict(board.info["hud"]))
                real,case=case,"unchanged"
                self.assertIsNotNone(boundary.plan(ac.AdaptiveTurn(),first,phase,1,{}))
                case,slow=real,len(captures)+1
                if case=="unchanged":
                    phase.click(*point)
                    sink.assert_called_once_with(*point)
                else:
                    with self.assertRaises(runtime.CombatRecheck):
                        phase.click(*point)
                    sink.assert_not_called()

    def test_clock_running_out_keeps_the_fight_and_a_person_still_takes_over(self):
        from control_priority import ClockAtZero
        for stop,kept in ((ClockAtZero,True),(ManualIntervention,False)):
            board=frame()
            def capture():
                im=board.copy()
                im.info.update(captured=time.monotonic(),hud=dict(board.info["hud"]))
                return im
            point=(512,272)
            phase=SimpleNamespace(actor="me",capture=capture,record=Mock(),own=lambda _:True,log=lambda _:[],
                click=Mock(side_effect=stop),click_here=Mock(),cancel_card=Mock(),
                footprint=lambda *_:dict(aim=[],movement=[dict(u=1,v=0,x=512,y=272,step=point)]))
            boundary=runtime.Boundary()
            boundary.wrap(phase,{})
            with patch.object(tabs_io,"ally_ready",return_value=True),patch.dict(os.environ,PZ_MOVE_DB=""):
                self.assertIsNotNone(boundary.plan(ac.AdaptiveTurn(),capture(),phase,1,{}))
                with self.assertRaises(ManualIntervention) as raised:
                    phase.click(*point)
            self.assertEqual(isinstance(raised.exception,runtime.CombatRecheck),kept)

    def test_one_late_picture_is_taken_again_and_a_slow_computer_is_accepted(self):
        boundary=runtime.Boundary()
        def ask(*ages):
            pictures=[SimpleNamespace(info=dict(captured=100-age)) for age in ages]
            phase=SimpleNamespace(capture=Mock(side_effect=pictures))
            with patch.object(runtime.time,"monotonic",return_value=100),patch.object(boundary,"wait_for_tick"):
                return pictures.index(boundary.next_capture(phase))
        boundary.tracker.ages=(.2,.2,.2,.2,.2)
        self.assertEqual(ask(.2),0)
        self.assertEqual(ask(.9,.2),1)
        boundary.tracker.ages=(.8,.8,.8,.8,.8)
        self.assertEqual(ask(.9),0)

    def test_capture_time_counts_towards_poll_delay(self):
        with patch.object(ac.time,"perf_counter",side_effect=[.005,.12]),patch.object(ac.time,"sleep") as delay:
            ac.finish_sample(0,.025)
            ac.finish_sample(0,.07)
            delay.assert_called_once()
            self.assertAlmostEqual(delay.call_args.args[0],.02)

    def test_matching_support_cooldown_ends_wait_without_cast(self):
        board=frame()
        marked=board.copy()
        phase=SimpleNamespace(actor="me",capture=Mock(side_effect=[board,marked]),own=lambda _:True,
             read_cards=lambda _:[ac.parse_card(2,ac.SLOTS[2],["Growth PP 4"])],
             pp=lambda _:6,health=lambda _:1,subject=lambda _:"me",record=Mock(),select_card=Mock(),
             click=Mock(),footprint=lambda *_:dict(aim=[],movement=[]),
             log=lambda f:["You can't use Growth until 1 more turn"] if f is marked else [])
        action=ac.AdaptiveTurn()
        action.end_reason=ac.NO_VISIBLE_TARGET
        self.assertFalse(action.try_support(3,phase))
        self.assertEqual(action.unavailable_turn,{2:3})
        self.assertEqual(phase.capture.call_count,2)
        phase.click.assert_not_called()

    def growth_trial(self,replies,*,aim=True):
        board=frame()
        marked=board.copy()
        receipt=board.copy()
        phase=SimpleNamespace(actor="me",capture=Mock(side_effect=[board,marked,receipt] if aim else [board,receipt]),
              own=lambda _:True,read_cards=lambda _:[ac.parse_card(2,ac.SLOTS[2],["Growth PP 4"])],
              pp=lambda f:2 if f is receipt else 6,health=lambda _:1,subject=lambda _:"me",
              record=Mock(),select_card=Mock(),click=Mock(),log=lambda f:replies if f is receipt else [],
              footprint=lambda f,_:dict(aim=[dict(u=0,v=0,x=480,y=256)] if f is marked else [],movement=[]))
        action=ac.AdaptiveTurn()
        action.end_reason=ac.NO_VISIBLE_TARGET
        if aim:
            action.try_support(1,phase)
        else:
            with patch.object(ac,"await_footprint",return_value=(receipt,dict(aim=[],movement=[]))):
                action.try_support(1,phase)
        phase.capture=Mock(return_value=board)
        action.pp_ceiling_until=0  # A new turn follows the one-second PP settle guard.
        phase.select_card.reset_mock()
        return action,phase

    def test_growth_skips_three_personal_turns_not_global_ids_or_retries(self):
        action,phase=self.growth_trial(["Player used Growth!","Player's Attack increased!"])
        self.assertEqual(phase.click.call_count,1)
        self.assertTrue(action.support_ready)
        for turn in (3,3,5,7):
            self.assertFalse(action.try_support(turn,phase))
        phase.select_card.assert_not_called()
        with patch.object(ac,"await_footprint",return_value=(None,None)):
            action.try_support(9,phase)
        phase.select_card.assert_called_once()

    def test_on_a_long_walk_she_heals_while_one_weak_opponent_is_left(self):
        """2026-12-27 20:13: two won fights on the way to Vileplume, then home with 38 of 60."""
        action,view=ac.AdaptiveTurn(),lambda left,**more:SimpleNamespace(**dict(dict(actor="me",reds=lambda _:left),**more))
        self.assertIsNone(action.heal_up(view([10]),None,.6))                       # near the healer: attack
        with patch.object(ac,"LONG_WALK",[True]):
            self.assertEqual(action.heal_up(view([10]),None,.6),.8)
            self.assertEqual(action.heal_up(view([10],mate_health=lambda _:45),None,.6),.8)
            self.assertIsNone(action.heal_up(view([10],mate_health=lambda _:6),None,.6))   # 2026-12-28 20:13: the partner is the one in danger
            for phase,health in ((view([10,30]),.6),(view([40]),.6),(view([]),.6),(view([10]),.9),(view([10]),None),
                                 (view([10],actor="ally"),.6),(view([10],strong=True),.6)):
                self.assertIsNone(action.heal_up(phase,None,health))
            action.heals=[.6,.5]
            self.assertIsNone(action.heal_up(view([10]),None,.55))                  # no gain
            self.assertEqual(action.heal_up(view([10]),None,.7),.8)
            action.heals=[.3,.4,.5,.6]
            self.assertIsNone(action.heal_up(view([10]),None,.7))                   # not forever

    def test_the_partners_bar_is_the_other_one(self):
        import campaign_battle
        for main,left in ((0,6),(1,40),(None,None)):
            seen=SimpleNamespace(info={"hud":{"playerPartyIndex":main}})
            with patch.object(campaign_battle,"gauges",lambda _:[("green",0,40),("green",1,6),("red",0,10)]):
                self.assertEqual(campaign_battle.mate_health(seen),left)

    def test_a_heal_is_cast_up_to_the_wanted_health_and_confirmed(self):
        for aim in (True,False):
            with self.subTest(aim=aim):
                board=frame()
                marked,receipt=board.copy(),board.copy()
                healed=lambda f:f is receipt or not aim and f is marked
                phase=SimpleNamespace(actor="me",capture=Mock(side_effect=[board,marked,receipt] if aim else [board]),
                      own=lambda _:True,read_cards=lambda _:[ac.parse_card(2,ac.SLOTS[2],["Synthesis PP 4"])],
                      pp=lambda f:2 if healed(f) else 6,health=lambda f:.9 if healed(f) else .7,subject=lambda _:"me",
                      record=Mock(),select_card=Mock(),click=Mock(),log=lambda f:["Player used Synthesis!"] if healed(f) else [],
                      footprint=lambda f,_:dict(aim=[dict(u=0,v=0,x=480,y=256)] if aim and f is marked else [],movement=[]))
                action=ac.AdaptiveTurn()
                self.assertFalse(action.try_support(1,SimpleNamespace(**{**vars(phase),"capture":lambda:board}),emergency=True))
                phase.select_card.assert_not_called()
                with patch.object(ac,"await_footprint",return_value=(marked,phase.footprint(marked,None))):
                    phase.capture=Mock(side_effect=[board,receipt] if aim else [board])
                    self.assertTrue(action.try_support(1,phase,emergency=True,upto=.8))
                self.assertEqual(phase.record.call_args.args[0],"confirmed self move")
                # 2026-12-29 03:10:13 and 03:10:29: on her third and fourth turn after it the game said it was cooling down.
                asked=[]
                action.pp_ceiling=None             # the PP spent count for a second only
                for turn in (3,5,7,9,11):
                    phase.capture,phase.select_card=Mock(return_value=board),Mock()
                    with patch.object(ac,"await_footprint",return_value=(None,None)):
                        action.try_support(turn,phase,emergency=True,upto=.8)
                    asked.append(phase.select_card.called)
                self.assertEqual(asked,[False,False,False,False,True])

    def test_petal_dance_is_not_asked_for_before_the_game_allows_it(self):
        action=ac.AdaptiveTurn()
        card=ac.parse_card(1,ac.SLOTS[1],["Petal Dance PP 5"])
        slow=ac.parse_card(2,ac.SLOTS[2],["Solar Beam PP 5"])
        open_=[]
        for turn in (1,3,5):
            action.observe_personal_turn(turn)
            open_.append(not action.still_locked(card))
        self.assertEqual(open_,[False,False,True])
        with patch.dict(ac.OPENING_LOCK):
            first=ac.AdaptiveTurn();first.observe_personal_turn(1)
            self.assertFalse(first.still_locked(slow))
            first.note_lock(slow,1)
            later=ac.AdaptiveTurn();later.observe_personal_turn(1)
            self.assertTrue(later.still_locked(slow))
            later.observe_personal_turn(3)
            self.assertFalse(later.still_locked(slow))

    def test_growth_lock_is_bound_to_session_and_actor(self):
        for change in ("actor","session"):
            action,phase=self.growth_trial(["Player used Growth!","Player's Attack increased!"])
            if change=="actor":
                phase.subject=lambda _:"replacement"
            else:
                phase.capture.return_value.info["hud"]["combatSession"]="another"
            with patch.object(ac,"await_footprint",return_value=(None,None)):
                action.try_support(3,phase)
            phase.select_card.assert_called_once()

    def test_numeric_support_lock_and_unconfirmed_cast(self):
        action,phase=self.growth_trial(["You can't use Growth until 2 more turns"],aim=False)
        self.assertFalse(action.try_support(3,phase))
        phase.select_card.assert_not_called()
        with patch.object(ac,"await_footprint",return_value=(None,None)):
            action.try_support(5,phase)
        phase.select_card.assert_called_once()
        action,phase=self.growth_trial(["Player used Growth!"],aim=False)
        self.assertFalse(action.support_ready)

    def test_boost_requires_this_caster_after_this_cast(self):
        cast="Player used Growth"
        effect="Player's Special Attack RAISED by one stage"
        wild="Wild Yanma's Movement was RAISED by one stage"
        action,phase=self.growth_trial([cast,wild],aim=False)
        self.assertFalse(action.support_ready)
        for lines in ([effect,cast],[cast,"Wild Yanma used Agility",effect],[cast,"Other's Attack increased!"]):
            self.assertIsNone(ac.boost_receipt(lines,"Growth"))
        self.assertEqual(ac.boost_receipt([cast,effect],"Growth"),effect)
        partner="Ally Paras's Attack increased!"
        self.assertEqual(ac.boost_receipt(["Ally Paras used Growth",partner],"Growth",
                                         ally=True,caster="Paras"),partner)

    def test_unknown_ally_location_stops_unsafe_selection_before_arming(self):
        image=frame("team-paras")
        labels=[(10,145,"Struggle Bug PP 4"),(135,145,"Rock Slide PP 5")]
        phase=SimpleNamespace(actor="ally",centered_partner=lambda _:True,own=lambda _:True,
              pp=lambda _:6,mp=lambda _:2,subject=lambda _:("ally","test"),health=lambda _:1,
              read_cards=lambda _:ac.partner_loadout((labels,None)),record=Mock(),select_card=Mock(),
              friendly_tiles=set(),friendly_count=1,log=lambda _:[],
              footprint=lambda *_:dict(aim=[],movement=[]),step=Mock())
        action=ac.AdaptiveTurn()
        with patch.object(ac,"await_footprint",return_value=(None,None)):
            self.assertFalse(action.act(image,8,{(1,0):{}},phase))
            self.assertEqual(action.end_reason,ac.NO_SAFE_CARDS)
            self.assertTrue(action.ready_to_end(image,phase))
            phase.select_card.assert_not_called()
            phase.step.assert_not_called()
            phase.friendly_tiles={(5,5)}
            phase.reds=lambda _:[60]
            action.act(image,8,{(1,0):{}},phase)
            phase.select_card.assert_called_once()
        drain=ac.parse_card(1,ac.SLOTS[1],["Absorb PP 3"])
        self.assertTrue(ac.location_safe(drain,set(),1))
        self.assertFalse(ac.location_safe(phase.read_cards(image)[-1],set(),1))

    def test_visible_main_still_excluded_without_arena_origin(self):
        ally=frame("team-paras")
        ally.info["hud"]["playerPartyIndex"]=0
        positions={}
        watch=SimpleNamespace(origin=None,N=None)
        self.assertEqual(battle.track_allies(watch,ally,"ally",positions),({(1,1)},1))
        self.assertFalse(positions)
        self.assertEqual(battle.track_allies(watch,ally,"me",positions),(set(),1))
        ally.info["hud"]["playerPartyIndex"]=None
        self.assertEqual(battle.track_allies(watch,ally,"ally",positions),(set(),1))

    def test_pass_pidgey_has_positive_roster_and_airborne_body_even_if_common(self):
        image=frame("pass-pidgey")
        image.info["hud"].update(playerPartyIndex=0,map="Blue Nest Pass")
        self.assertEqual(battle.hostile_health(image,"Pidgey"),[60])
        watch=vision.Watch()
        for limit in (170,0):
            # A zero rarity limit forces the repeated-palette fallback.
            foes=battle.rare_look.look(watch,image,battle.CASTER,limit)
            visible=battle.adaptive_foes(foes,image)
            self.assertEqual(set(visible),{(1,-3)})
            target=visible[1,-3]
            self.assertEqual(target["pass_species"],"pidgey")
            self.assertEqual(battle.sprite_species(target["sig"]),"Pidgey")
            self.assertTrue(battle.same_occupant(image,target,battle.CASTER,watch,False))
            with patch.object(battle.play,"TABS",True):
                self.assertTrue(battle.exact_occupant(image,target,battle.CASTER,lambda f:True))
                self.assertFalse(battle.exact_occupant(image,target,battle.CASTER,lambda f:False))
                self.assertFalse(battle.exact_occupant(image,dict(target,du=2),battle.CASTER,lambda f:True))
            hidden=image.copy()
            hidden.paste((80,184,24),(593,189,621,220))
            self.assertFalse(roles.hostile_appearance(hidden,target))
            different=image.copy()
            different.paste(image.crop((837,132,858,152)),(837,196))
            self.assertFalse(roles.hostile_appearance(different,target))
            mixed=image.copy()
            mixed.paste(image.crop((837,196,858,216)),(837,132))
            mixed.paste((173,239,74),(866,138,928,144))
            self.assertFalse(roles.hostile_appearance(mixed,target))

    def test_adjacent_paras_are_separate_after_camera_handoff(self):
        watch=vision.Watch(vision.FOREST)
        positions={}
        ally=frame("twins-ally")
        ally.info["hud"].update(playerPartyIndex=0,map="Bug Bite Forest")
        watch.look(ally,battle.CASTER)
        battle.track_allies(watch,ally,"ally",positions)
        self.assertEqual(positions,{"ally":(2,4),"me":(3,3)})
        mark=roles.partner_face(ally,0)
        main=frame("twins")
        main.info["hud"].update(playerPartyIndex=0,map="Bug Bite Forest")
        targets=watch.look(main,battle.CASTER)
        friendly,count=battle.track_allies(watch,main,"me",positions)
        self.assertEqual((friendly,count),({(-1,1)},1))
        self.assertFalse(battle.adaptive_foes(targets,main))
        roles.bind_partner_position(main,targets,next(iter(friendly)),mark)
        self.assertEqual(set(battle.adaptive_foes(targets,main)),{(-1,2)})
        for x,y in ((412,241),(380,257)):
            hidden=main.copy()
            hidden.paste((88,144,0),(x-14,y-12,x+15,y+13))
            self.assertFalse(battle.adaptive_foes(targets,hidden))
        crossing=main.copy()
        # Move both bodies halfway through the gap, leaving only partial
        # palettes on the two cells. Neither is a reliable target.
        crossing.paste((88,144,0),(362,228,430,272))
        crossing.paste(main.crop((368,247,393,268)),(378,242))
        crossing.paste(main.crop((400,231,425,252)),(390,236))
        self.assertFalse(battle.adaptive_foes(targets,crossing))

    def test_pair_of_identical_opponents_around_one_partner(self):
        main=frame("twins")
        main.info["hud"].update(playerPartyIndex=0,map="Bug Bite Forest")
        ally=frame("twins-ally")
        ally.info["hud"].update(playerPartyIndex=0,map="Bug Bite Forest")
        mark=roles.partner_face(ally,0)
        group=[dict(du=-1,dv=1,x=412,y=241),dict(du=-1,dv=2,x=380,y=257),
               dict(du=-1,dv=0,x=444,y=225)]
        # Use the existing two-body fixture, adding a third independent body.
        main.paste(main.crop((368,247,393,268)),(432,215))
        real=battle.gauges(main)
        red=next(item for item in real if item[0]=="red")
        rows=real+[red]
        with patch.object(roles,"gauges",return_value=rows),patch.object(battle,"gauges",return_value=rows):
            roles.bind_partner_position(main,group,(-1,1),mark)
            self.assertEqual(set(battle.adaptive_foes(group,main)),{(-1,0),(-1,2)})
            for member in group:
                covered=main.copy()
                x,y=member["x"],member["y"]
                covered.paste((88,144,0),(x-12,y-10,x+13,y+11))
                self.assertFalse(battle.adaptive_foes(group,covered))
            roles.bind_partner_position(main,group,(-1,1),"wrong")
            self.assertFalse(battle.adaptive_foes(group,main))
            roles.bind_partner_position(main,group[:2],(-1,1),mark)
            self.assertFalse(battle.adaptive_foes(group[:2],main))

    def test_lookalike_pair_needs_prior_control_and_both_visible_now(self):
        partner=frame("team-paras")
        partner.info["hud"]["playerPartyIndex"]=0
        mark=roles.partner_face(partner,0)
        self.assertTrue(mark)
        self.assertEqual(roles.visible_main_tile(partner,battle.gauges(partner),0),(1,1))
        main=frame("two-paras")
        main.info["hud"]["playerPartyIndex"]=0
        self.assertIsNone(roles.partner_face(main,0))
        targets=vision.Watch(vision.FOREST).look(main,battle.CASTER)
        self.assertEqual(len(targets),2)
        self.assertFalse(battle.adaptive_foes(targets,main))
        for tile,proof in [((1,0),"wrong"),((2,0),mark),((0,0),mark),((1,0),None)]:
            roles.bind_partner_position(main,targets,tile,proof)
            self.assertFalse(battle.adaptive_foes(targets,main))
        roles.bind_partner_position(main,targets,(1,0),mark)
        visible=battle.adaptive_foes(targets,main)
        self.assertEqual(set(visible),{(-1,0)})
        foe=visible[(-1,0)]
        for x,y in [(508,257),(444,225),(476,241)]:
            hidden=main.copy()
            hidden.paste((88,144,0),(x-14,y-13,x+15,y+14))
            self.assertFalse(roles.hostile_appearance(hidden,foe))
        shifted=main.copy()
        shifted.info["hud"]=dict(main.info["hud"],playerPartyIndex=1)
        self.assertFalse(roles.hostile_appearance(shifted,foe))
        roles.bind_partner_position(main,targets+[dict(foe)],(1,0),mark)
        self.assertFalse(battle.adaptive_foes(targets,main))

    def test_an_attack_from_behind_a_tree_needs_a_named_panel_and_two_reads(self):
        image=frame("covered-party")
        image.info["hud"].update(map="Bug Bite Forest",playerPartyIndex=0)
        panel=([(10,6,"Ally Paras"),(181,28,"6"),(227,45,"4"),(10,66,"Bug Bite PP 4")],None)
        with patch.object(tabs_io,"ally_ready",return_value=True),patch.object(tabs_io,"ally_moves",return_value=panel):
            self.assertEqual(battle.turn_owner(image),"ally")
        self.assertEqual(image.info["hud"]["occludedMainTile"],(-2,0))
        self.assertEqual(image.info["hud"]["identityEvidence"],"occluded partner")
        paint=analyse(image,(480,256),strong=STRONG)
        point=battle.escape_tile(paint,4,{(-2,0)})
        self.assertIsNotNone(point)
        self.assertNotEqual((point["u"],point["v"]),(-2,0))
        tracker=SceneTracker(clock=lambda:1.3)
        for t in (1.,1.1,1.2):
            image.info["captured"]=t
            scene,cards=snapshot(tracker,image,index(),window=1,turn=1,panel=panel,
                                targets={(-3,0):dict(du=-3,dv=0,x=382,y=198)})
            self.assertEqual([c.name for c in cards],["Bug Bite"])
            if t==1.:
                self.assertIsNone(ActionLease.issue(scene))
            elif t==1.1:
                lease=ActionLease.issue(scene)
                self.assertIsNotNone(lease)
                self.assertEqual(scene.at((-2,0)).unit.side,"friendly")
            else:
                self.assertEqual(lease.check(scene,1.3),"")

    def test_reciprocal_cover_excludes_the_teammate(self):
        # The two captures show different canopy palettes. Exercise both
        # roles in each scene with matching, freshly supplied panel labels.
        for area in ("Mellow Meadow","Blue Nest Pass","Bug Bite Forest"):
            forest=area=="Bug Bite Forest"
            for actor in ("me","ally"):
                main=int((actor=="ally")!=forest)
                image=frame("covered-party" if forest else "covered-main")
                image.info["hud"].update(map=area,playerPartyIndex=main,
                    playerSpecies=("Roselia","Paras")[main],mp=4 if forest else 3,pp=6)
                panel=([(10,6,"Ally "+("Paras","Roselia")[main]),(181,28,"6"),
                        (227,45,"4" if forest else "3")],None)
                tile=(-2,0) if forest else (-3,0)
                tracker=SceneTracker(clock=lambda:1.3)
                for t in (1.,1.1):
                    image.info["captured"]=t
                    scene,cards=snapshot(tracker,image,index(),window=1,turn=2,panel=panel,
                                         targets={tile:dict(du=tile[0],dv=0,x=380,y=193)})
                    with self.subTest(area=area,actor=actor,t=t):
                        self.assertEqual(scene.owner,actor)
                        self.assertEqual(bool(cards),actor=="me")          # this panel lists no moves of the partner
                        self.assertEqual(scene.resources[3:],("cover",tile))
                        self.assertEqual(bool(ActionLease.issue(scene)),t==1.1)
                self.assertEqual(scene.at(tile).unit.side,"friendly")

    def test_main_cover_revalidates_body_timer_canopy_and_panel(self):
        panel=([(10,6,"Ally Paras"),(181,28,"0"),(227,45,"0")],None)
        original=frame("covered-main")
        original.info["hud"].update(map="Mellow Meadow",playerPartyIndex=0,playerSpecies="Roselia",mp=3,pp=6)
        self.assertEqual(binding(original,panel,battle.gauges(original))[0],"me")
        for issue in ("timer","ally","canopy","wrong-panel","mp","choice","blind-panel",
                      "wrong-role","wrong-main","enemy-twin","inactive","paint"):
            image=original.copy()
            image.info["hud"]=h=dict(original.info["hud"])
            check=panel
            if issue=="timer":image.paste("black",(370,456,592,587))
            if issue=="ally":image.paste("black",(358,176,396,211))
            if issue=="canopy":image.paste("black",(457,216,502,262))
            if issue=="wrong-panel":check=([(10,6,"Ally Roselia")],None)
            if issue=="mp":h["mp"]=1
            if issue=="choice":h["chooser"]=True
            if issue=="blind-panel":check=True
            if issue=="wrong-role":h["turnRole"]="ally"
            if issue=="wrong-main":h["playerSpecies"]="Rattata"
            if issue=="inactive":image.info["game_window_active"]=False
            if issue=="paint":
                image.paste("black",(145,60,825,368))
                for box in ((358,176,396,211),(457,216,502,262)):
                    image.paste(original.crop(box),box[:2])
            roster=battle.gauges(image)
            if issue=="enemy-twin":roster.append(("red",roster[1][1],20))
            with self.subTest(issue=issue):
                self.assertEqual(binding(image,check,roster),("",""))
                self.assertNotIn("occludedPartnerTile",h)
                self.assertNotIn("occludedMainTile",h)

    def test_verified_main_escape_one_blue_step_and_veto_on_changed_body(self):
        original=frame("covered-main")
        original.info["hud"].update(map="Mellow Meadow",playerPartyIndex=0,playerSpecies="Roselia",mp=3,pp=6)
        panel=([(10,6,"Ally Paras"),(181,28,"0"),(227,45,"0")],None)
        for changed in (False,True):
            count=[0]
            now=[2.]
            def capture():
                count[0]+=1
                now[0]+=.05
                f=original.copy()
                f.info.update(captured=now[0]-.01,hud=dict(original.info["hud"]))
                if changed and count[0]>=3:f.paste("black",(358,176,396,211))
                if count[0]>3:f.paste("black",(370,456,592,587))
                return f
            watch=vision.Watch(vision.MEADOW)
            watch.boundary=runtime.Boundary()
            watch.boundary.tracker.clock=lambda:now[0]
            with self.subTest(changed=changed),patch.object(runtime.time,"monotonic",side_effect=lambda:now[0]), \
                 patch.object(tabs_io,"ally_ready",return_value=True),patch.object(tabs_io,"ally_moves",return_value=panel), \
                 patch.object(tabs_io,"call",side_effect=AssertionError("unexpected native call")), \
                 patch.object(battle,"capture",side_effect=capture),patch.object(battle.fast_io,"click") as click, \
                 patch.dict(battle._ally,own={"ally":(88,54),"me":(87,54)}):
                start=capture()
                self.assertEqual(battle.turn_owner(start),"me")
                battle.escape_cover(start,watch,ac.AdaptiveTurn(),1,Mock(),actor="me")
                if changed:
                    click.assert_not_called()
                else:
                    click.assert_called_once_with(448,272)      # one step is enough
                    self.assertEqual(watch.boundary.tracker.last.resources[3:],("cover",(-3,0)))

    def test_cover_rejects_stale_wrong_panel_or_missing_camera_evidence(self):
        for issue in ("timer","main","canopy","name","mp","chooser","inactive","blind-panel"):
            image=frame("covered-party")
            image.info["hud"].update(map="Bug Bite Forest",playerPartyIndex=0)
            panel=([(10,6,"Ally Paras" if issue!="name" else "Ally Roselia"),
                    (181,28,"6"),(227,45,"4" if issue!="mp" else "1")],None)
            if issue=="timer":
                image.paste("black",(370,456,592,587))
            if issue=="main":
                image.paste("black",(400,190,428,225))
            if issue=="canopy":
                image.paste("black",(454,212,502,260))
            if issue=="chooser":
                image.info["hud"]["chooser"]=True
            if issue=="inactive":
                image.info["game_window_active"]=False
            if issue=="blind-panel":
                panel=True
            with self.subTest(issue=issue):
                self.assertEqual(binding(image,panel,battle.gauges(image)),("",""))

    def test_panel_read_once_only_within_same_capture(self):
        first=frame()
        with patch.object(tabs_io,"ally_ready",side_effect=[True,False]) as check, \
             patch.object(tabs_io,"ally_moves",return_value=([],None)) as read:
            self.assertTrue(runtime.panel_ready(first))
            self.assertEqual(runtime.panel_for(first),([],None))
            self.assertEqual(runtime.panel_for(first),([],None))
            self.assertFalse(runtime.panel_for(first.copy()))
            self.assertEqual(check.call_count,2)
            read.assert_called_once()

    def test_long_scan_requires_two_new_observations_and_live_target(self):
        for positive in (True,False):
            with self.subTest(positive=positive),patch.object(tabs_io,"ally_ready",return_value=True), \
                 patch.dict(os.environ,PZ_MOVE_DB=""),patch("live_scene.hostile_appearance",side_effect=[True,positive]):
                boundary=runtime.Boundary()
                phase=SimpleNamespace(actor="me",capture=Mock(side_effect=frame),record=Mock(),log=lambda f:[])
                old=frame(age=.73)
                current=boundary.plan(ac.AdaptiveTurn(),old,phase,1,{(1,-1):dict(kind="wild_rattata")})
                self.assertEqual(phase.capture.call_count,2)
                self.assertEqual(boundary.tracker.seq,2)
                self.assertIsNot(current,old)
                self.assertEqual(current is not None,positive)
                if positive:
                    self.assertTrue(boundary.tracker.last.actor.confirmed)
                    self.assertTrue(boundary.tracker.last.at((1,-1)).confirmed)

    def test_changed_window_and_still_old_capture_are_not_promoted(self):
        for change in ("window","old"):
            with self.subTest(change=change),patch.object(tabs_io,"ally_ready",return_value=True):
                old=frame(age=.72)
                again=frame(age=.62 if change=="old" else 0)
                if change=="window":
                    again.info["hud"]["combatSession"]="other"
                phase=SimpleNamespace(actor="me",capture=Mock(return_value=again),record=Mock())
                boundary=runtime.Boundary()
                self.assertIsNone(boundary.plan(ac.AdaptiveTurn(),old,phase,1,{}))
                # A late picture is replaced once per look, never used.
                self.assertLessEqual(phase.capture.call_count,1 if change=="window" else 4)
                self.assertTrue(boundary.tracker.last is None or boundary.tracker.last.hold=="stale")

    def test_local_recheck_preserves_fight_but_human_input_exits(self):
        image=frame()
        watch=Mock(floor=None,N=None,scenery=True,origin=None)
        watch.look.return_value=None
        with patch.object(battle,"capture",return_value=image), \
             patch.object(tabs_io,"call",side_effect=AssertionError("unexpected native request")), \
             patch.object(tabs_io,"ally_ready",return_value=True), \
             patch.object(battle.V,"Watch",return_value=watch) as create, \
             patch.object(ac.AdaptiveTurn,"act",side_effect=[runtime.CombatRecheck("stale"),ManualIntervention()]) as act:
            with self.assertRaises(ManualIntervention) as error:
                battle.fight(seconds=4,emit=Mock())
            self.assertIs(type(error.exception),ManualIntervention)
            create.assert_called_once()
            self.assertEqual(act.call_count,2)
            self.assertEqual(act.call_args_list[0].args[1],act.call_args_list[1].args[1])

    def test_ground_tolerances_match_original_per_pixel(self):
        rng=np.random.default_rng(8)
        for color in ((88,144,0),(80,184,24),(224,200,136),(76,188,219)):
            floor=np.array(color,dtype=float)
            refs=(floor,*vision.tints(floor).values())
            patch=np.clip(np.rint(np.asarray(refs)[:,None]+rng.integers(-6,7,(6,2000,3))),0,255).astype(np.uint8)
            distance=np.min([np.abs(patch-c).max(axis=2) for c in refs],axis=0)
            plain,bare=vision.ground_masks(patch,floor)
            np.testing.assert_array_equal(plain,distance<=4)
            np.testing.assert_array_equal(bare,distance<=1.2)

    def test_fast_native_paint_matches_recolored_board(self):
        for name in ("nincada-party","ledyba-party","team-paras","two-paras"):
            with self.subTest(name=name):
                image=frame(name)
                colors=vision.tints(np.array((88,144,0) if "nincada" not in name else (224,200,136)))
                expected=analyse(familiar_overlays(image),(480,256),tints=colors)
                self.assertTrue(expected["aim"] or expected["movement"])
                self.assertEqual(analyse(image,(480,256),tints=colors,strong=STRONG),expected)

    def test_distant_partner_walks_or_passes_without_probing_four_cards(self):
        for mp in (0,3):
            with self.subTest(mp=mp):
                image=frame()
                labels=[(12,75,"Bug Bite PP 4"),(135,75,"Leech Seed PP 3"),
                        (10,145,"Scratch PP 3"),(135,145,"Attack PP 5")]
                phase=SimpleNamespace(actor="ally",centered_partner=lambda _:True,own=lambda _:True,
                      pp=lambda _:6,mp=lambda _:mp,subject=lambda _:("ally","test"),health=lambda _:1,
                      read_cards=lambda _:ac.partner_loadout((labels,None)),record=Mock(),select_card=Mock(),
                      log=lambda _:[],footprint=lambda *_:dict(aim=[],movement=[dict(u=-2,v=1,x=384,y=240)]),
                      step=Mock(return_value=(0,True)))
                action=ac.AdaptiveTurn()
                self.assertEqual(action.act(image,1,{(-2,3):{}},phase),bool(mp))
                phase.select_card.assert_not_called()
                self.assertEqual(phase.step.call_count,int(bool(mp)))


if __name__=="__main__":
    unittest.main()
