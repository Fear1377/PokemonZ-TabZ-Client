"""Labeled, offline replay. The action sink never sends game input."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock,patch

L=Path(__file__).resolve().parent
R=L.parent/"level-run"
sys.path[:0]=[str(L),str(R)]
os.environ["PZ_CLIENT"]="tabs"
from PIL import Image,ImageDraw
from scene_state import SceneTracker, Detection, Grid, ActionLease
from move_observer import Mask,Watcher
from move_index import index
from move_store import Store
from readiness import UnitTimers
from action_policy import legal_aims,dispatch,casting_positions
from field_control import detections

EMPTY=Mask(frozenset(),frozenset())
MID="silverwind"


def opened(boundary,turn,phase,targets,select=True):
    """Plan and open the first card. As in a fight, ask again when a busy computer was too slow: a build stopped at that on
    2026-12-27 at 05:36."""
    from adaptive_combat import loadout
    from combat_runtime import CombatRecheck
    for _ in range(8):
        frame=phase.capture()
        if boundary.prepare(turn,frame,phase,1,targets):
            card=loadout(frame)[0]
            try:
                if select:
                    phase.select_card(card)
                return card
            except CombatRecheck:
                pass
    raise AssertionError("no plan in eight pictures")


class Replay(unittest.TestCase):
    def setUp(self):
        self.now=1.
        self.clock=lambda:self.now
        self.tracker=SceneTracker(self.clock)
        self.sink=Mock()

    def frame(self,role="me",actor="slot-a",tile=(1,0),side="hostile",other=(),**kwargs):
        self.now+=.033
        units=[Detection((0,0),"friendly","same-art",role,actor,True),
               Detection(tile,side,"other",positive=True),*other]
        args=dict(captured=self.now,window=1,area="Arena",mode="battle",turn=1,owner=role,units=units,
                  layout=((1,MID,5,False),),resources=(10,2,30))
        args.update(kwargs)
        return self.tracker.update(**args)

    def stable(self,**kw):
        self.frame(**kw)
        return self.frame(**kw)

    def test_switches_interrupt_between_card_and_aim(self):
        for change in (dict(actor="another-instance"),dict(role="ally"),dict(turn=2),dict(manual=True),
                       dict(window=2),dict(mode="chooser"),dict(mode="disconnected"),dict(mode="field"),
                       dict(area="new-area"),dict(zero=True),dict(resources=(1,2,30)),
                       dict(layout=((3,MID,5,False),)),dict(tile=(2,0)),dict(side="friendly"),
                       dict(grid=Grid((487,256))),dict(captured=0.0),dict(units=[])):
            with self.subTest(change=change):
                lease=ActionLease.issue(self.stable(),1,MID,(1,0))
                self.assertIsNotNone(lease)
                self.assertNotEqual(dispatch(lease,self.frame(**change),True,self.sink,clock=self.clock),"dispatched")
                self.sink.assert_not_called()

    def test_same_species_crossing_and_overlap_drop_binding(self):
        clone=Detection((1,2),"hostile","other",positive=True)
        self.stable(other=[clone])
        self.assertIsNone(self.frame(tile=(1,1)).at((1,1)))           # either of the two may have come here
        self.assertIsNone(self.stable(other=[Detection((1,0),"friendly","party",positive=True)]).at((1,0)))
        self.assertIsNone(self.stable(actor="").actor)

    def test_two_of_a_kind_side_by_side_can_both_be_attacked(self):
        """2026-12-23 11:24:43: two Zigzagoons on neighboring tiles, seven cards opened, no attack."""
        scene=self.stable(other=[Detection((2,0),"hostile","other",positive=True)])
        self.assertNotEqual(scene.at((1,0)).track_id,scene.at((2,0)).track_id)
        for tile in ((1,0),(2,0)):
            self.assertIsNotNone(ActionLease.issue(scene,1,MID,tile))

    def test_stale_timer_reconnect_and_manual_takeover_revoke(self):
        old=self.stable()
        lease=ActionLease.issue(old,1,MID,(1,0))
        self.assertIn("stale",self.frame(captured=old.captured).hold)
        self.tracker.reset()
        self.assertTrue(lease.check(self.stable(),self.now))
        lease=ActionLease.issue(self.stable(),1,MID,(1,0))
        self.assertNotEqual(dispatch(lease,self.frame(),False,self.sink,clock=self.clock),"dispatched")
        self.sink.assert_not_called()
        self.assertEqual(dispatch(lease,self.frame(),True,self.sink,clock=self.clock),"dispatched")
        self.sink.assert_called_once()

    def test_field_camera_and_other_players(self):
        pos=[(508,257)]
        self.assertFalse(detections(pos,[])[0].positive)
        self.assertEqual(detections(pos,[(508,245,"neutral")])[0].side,"neutral")
        self.assertEqual(detections(pos,[(508,245,"friendly"),(508,250,"hostile")])[0].side,"unknown")
        self.assertEqual(detections(pos,[(508,245,"hostile")])[0].side,"hostile")
        self.assertFalse(detections([(476,241)],[(476,241,"hostile")]))
        first=self.stable(mode="field",tile=(4,0))
        second=self.frame(mode="field",tile=(2,0),camera=(2,0))
        self.assertEqual(first.at((4,0)).track_id,second.at((2,0)).track_id)
        self.assertIsNone(self.frame(mode="field",tile=(6,0)).at((6,0)))

    def test_legal_targets_and_friendly_splash(self):
        scene=self.stable(other=[Detection((2,0),"friendly","partner",positive=True)])
        options=dict(painted={(0,0),(1,0),(2,0)},visible={(0,0),(1,0),(2,0)})
        self.assertEqual([o.tile for o in legal_aims(scene,**options)],[(1,0)])
        self.assertFalse(legal_aims(scene,effect=((0,0),(1,0)),**options))
        self.assertFalse(legal_aims(scene,blocked={(1,0)},**options))
        self.assertEqual(legal_aims(scene,policy="self",**options)[0].tile,(0,0))
        self.assertEqual(legal_aims(scene,policy="ally",**options)[0].tile,(2,0))
        self.assertEqual(casting_positions([(2,0),(3,0)],[(2,0)],[(4,0)],[(1,0),(2,0)]),[(3,0)])

    def test_diamond_masks_at_full_viewport(self):
        def painted(offsets):
            im=Image.new("RGB",(960,608),"black")
            brush=ImageDraw.Draw(im)
            for pt in offsets:
                x,y=Grid().pixel(pt)
                brush.polygon([(x-31,y),(x,y-15),(x+31,y),(x,y+15)],(86,113,15))
            return Mask.read(im)
        for shape in ({(0,0)}, {(1,0),(3,0),(5,0),(8,0)}, {(1,0),(2,-1),(2,1)},
                      {(-1,0),(1,0),(0,-1),(0,1)},{(0,0),(1,0),(1,1),(0,1)}):
            self.assertEqual(painted(shape).highlighted,shape)
        self.assertFalse(painted({(0,0)}).diff(painted({(0,0)})).highlighted)

    def test_cross_slot_and_partner_restart_with_wall(self):
        mask=Mask(frozenset([(1,0),(2,0)]),frozenset([(1,0),(2,0)]),blocked=frozenset([(3,0)]))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"moves.sqlite3"
            with Store(path) as store:
                w=Watcher(store,index())
                w.update(self.stable(),EMPTY)
                w.update(self.frame(),mask,slot=1)
                w.update(self.frame(),mask,complete=True)
                w.update(self.frame(),EMPTY,receipt=MID,result="miss")
                self.assertTrue(store.flush())
                self.assertEqual(w.status,"accepted")
            with Store(path) as store:
                prediction=store.prediction(MID,"battle","aim")
                self.assertEqual(prediction["trust"],"provisional")
                self.assertEqual(prediction["offsets"],[[1,0],[2,0]])
                w=Watcher(store,index())
                b=dict(role="ally",actor="slot-b",layout=((3,MID,6,False),))
                w.update(self.stable(**b),EMPTY)
                full=frozenset([(1,0),(2,0),(3,0)])
                w.update(self.frame(**b),Mask(full,full),slot=3)
                w.update(self.frame(**b),Mask(full,full),complete=True)
                w.update(self.frame(**b),EMPTY,result="cancelled")
                self.assertTrue(store.flush())
                self.assertEqual(store.prediction(MID,"battle","aim")["offsets"],[[1,0],[2,0],[3,0]])
                self.assertIsNone(w.timers.get(1,"slot-b",MID).last_cast)

    def test_manual_activation_and_fast_receipt_deduplicate(self):
        import numpy as np
        for method in ("panel","keyboard","automation","assist"):
            store=Mock()
            w=Watcher(store,index())
            panel=np.zeros((8,8,3),dtype=np.uint8)
            changed=panel.copy()
            changed[:4,4:]=220
            initial=self.stable()
            w.update(initial,EMPTY,panel=panel)
            mask=Mask(frozenset([(0,0)]),frozenset([(0,0)]))
            if method!="keyboard":
                w.update(self.frame(),mask,panel=changed,slot=1 if method!="panel" else None)
                w.update(self.frame(),mask,panel=changed)
            fresh=self.frame()
            w.update(fresh,EMPTY,receipt=MID)
            w.update(fresh,EMPTY,receipt=MID)
            rows=[c.args[0] for c in store.enqueue.call_args_list]
            self.assertEqual(sum(r["phase"]=="cast" for r in rows),1)
            self.assertEqual(sum(r["phase"]=="aim" for r in rows),int(method!="keyboard"))
            self.assertFalse(any(r["phase"]=="effect" for r in rows))

    def test_clocks_are_not_shared(self):
        timers=UnitTimers()
        a=timers.get(1,"p1",MID)
        b=timers.get(1,"p2",MID)
        a.receipt(1,accepted=True,duration=2,basis="own")
        for turn in [1,2,2]:timers.tick(1,turn,"p1")
        timers.tick(1,3,"p2")
        self.assertEqual(a.ticks,{2})
        self.assertIsNone(b.last_cast)
        self.assertEqual(a.observe(3,rights=True,pp=12,cost=5),"cooling")
        timers.tick(1,4,"p1")
        self.assertEqual(a.observe(4,rights=True,pp=12,cost=5),"ready")
        a.observe(5,rights=True,pp=12,cost=5,cooling=True)
        a.observe(6,rights=True,pp=12,cost=5,ready=True)
        self.assertEqual((a.last_blocked,a.first_ready),(5,6))
        timers.remove(1,"p1")
        self.assertIsNone(timers.get(1,"p1",MID).last_cast)

    def test_confirmed_action_in_live_dispatch_path(self):
        from types import SimpleNamespace
        from adaptive_combat import AdaptiveTurn,loadout
        from combat_runtime import Boundary
        import tabs_io
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        def capture():
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=dict(pp=20,mp=3,hp=31,level=23,map="Arena",combatSession="test"))
            return im
        paints=dict(aim=[],movement=[])
        clicked=Mock()
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=clicked,click_here=self.sink,
                              cancel_card=Mock(),record=Mock(),log=lambda f:[],footprint=lambda *a:paints)
        turn=AdaptiveTurn()
        boundary=Boundary()
        targets={(1,0):dict(x=512,y=272,kind="confirmed")}
        boundary.wrap(phase,targets)
        with patch.object(tabs_io,"ally_ready",return_value=False),patch.dict(os.environ,PZ_MOVE_DB=""), \
                patch("live_scene.hostile_appearance",return_value=True):
            self.assertFalse(boundary.prepare(turn,capture(),phase,1,targets))
            card=opened(boundary,turn,phase,targets)
            clicked.assert_called_once_with(*card.point)
            paints["aim"]=[dict(u=1,v=0)]
            phase.click_here(512,272)
        self.assertIsNone(boundary.armed)
        self.sink.assert_called_once_with(512,272)

    def aimed(self,case):
        """Aim a second time in one turn, 2026-12-24 at 13:55:42 and 13:56:21. The attack was dropped with 3 PP left."""
        from types import SimpleNamespace
        from adaptive_combat import AdaptiveTurn,loadout
        from combat_runtime import Boundary,CombatRecheck
        import tabs_io
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        def capture():
            time.sleep(.02)
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=dict(pp=20,mp=3,hp=31,level=23,map="Arena",combatSession="test"))
            return im
        paints,lag=dict(aim=[],movement=[]),[0]
        def footprint(*_):
            time.sleep(lag[0])
            return paints
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=Mock(),click_here=self.sink,
                              cancel_card=Mock(),record=Mock(),log=lambda f:[],footprint=footprint)
        turn,boundary,targets=AdaptiveTurn(),Boundary(),{(1,0):dict(x=512,y=272,kind="confirmed")}
        boundary.wrap(phase,targets)
        with patch.object(tabs_io,"ally_ready",return_value=False),patch.dict(os.environ,PZ_MOVE_DB=""), \
                patch("live_scene.hostile_appearance",return_value=True):
            boundary.prepare(turn,capture(),phase,1,targets)
            opened(boundary,turn,phase,targets)
            paints["aim"]=[dict(u=1,v=0)]
            if case=="slow":
                planned=boundary.tracker.last.captured
                time.sleep(max(0,planned+1.2*boundary.tracker.max_age/.55-.12-time.monotonic()))      # the plan is nearly too old
                lag[0]=.2
            elif case=="slow paint":
                lag[0]=boundary.tracker.max_age+.1
            elif case=="card timed out":           # 2026-12-27 00:46:30, Leech Seed on a lit Machop
                from dataclasses import replace
                boundary.armed=replace(boundary.armed,deadline=time.monotonic()+.01)
                time.sleep(.03)
            elif case.startswith("hover"):         # 2026-12-27 04:04:07, Leech Life on a lit Wingull
                boundary.tracker.max_age=1.2
                from dataclasses import replace
                boundary.armed=replace(boundary.armed,deadline=time.monotonic()+2.5)
                time.sleep(max(0,boundary.tracker.last.captured+.7-time.monotonic()))
                phase.confirmed_tile,phase.confirmed_frame=(1,0),capture()
                update,first=boundary.tracker.update,[True]
                def after_a_gap(**kw):
                    if first:
                        first.clear()
                        boundary.tracker.revoke()
                        if case=="hover, card closed":paints["aim"]=[]
                        if case=="hover, target gone":targets.clear()
                    if case=="hover, target gone":kw["units"]=tuple(u for u in kw["units"] if u.side!="hostile")
                    return update(**kw)
                boundary.tracker.update=after_a_gap
            elif case.startswith("gap"):
                update,first=boundary.tracker.update,[True]
                def after_a_gap(**kw):
                    if first:
                        first.clear()
                        if case=="gap, late picture":kw["captured"]-=3
                        else:boundary.tracker.revoke()
                        if case=="gap, target gone":targets.clear()
                        if case=="gap, card closed":paints["aim"]=[]
                        if case=="gap, target gone":kw["units"]=tuple(u for u in kw["units"] if u.side!="hostile")
                    return update(**kw)
                boundary.tracker.update=after_a_gap
            else:
                real,seen=boundary.hover_plan,[]
                def hover(*a):
                    seen.append(1)
                    if case=="lost":paints["aim"]=[]
                    return None if case=="lost" or len(seen)==1 else real(*a)
                boundary.hover_plan=hover
            try:
                phase.click_here(512,272)
            except CombatRecheck:
                pass
        return phase

    def test_a_target_unclear_for_one_picture_is_looked_at_again_with_the_card_open(self):
        self.aimed("again")
        self.sink.assert_called_once_with(512,272)

    def test_a_target_that_stays_unclear_is_not_clicked(self):
        phase=self.aimed("lost")
        self.sink.assert_not_called()
        self.assertEqual([c.args[0] for c in phase.record.call_args_list].count("looking at the target once more"),2)

    def test_a_plan_just_confirmed_does_not_expire_while_the_paint_is_read(self):
        self.aimed("slow")
        self.sink.assert_called_once_with(512,272)

    def test_an_open_card_survives_a_long_gap_between_two_pictures(self):
        """2026-12-26 23:05:46: Leech Life was open and Whismur beside us on a lit tile, and a busy computer lost the turn."""
        for case in ("gap","gap, late picture","card timed out","hover gap","slow paint"):
            with self.subTest(case=case):
                self.sink.reset_mock()
                self.aimed(case)
                self.sink.assert_called_once_with(512,272)

    def test_after_a_gap_the_same_target_and_the_lit_tile_are_still_needed(self):
        for case in ("gap, target gone","gap, card closed","hover, target gone","hover, card closed"):
            with self.subTest(case=case):
                self.aimed(case)
                self.sink.assert_not_called()

    def refused_click(self,*,ours,turn_number=1,late=False):
        """A card is open and its click was refused. Return the next decisions."""
        from types import SimpleNamespace
        from adaptive_combat import AdaptiveTurn,loadout
        from combat_runtime import Boundary,CombatRecheck
        import tabs_io
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        def capture():
            time.sleep(.02)  # A separate tick of the Windows clock.
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=dict(pp=20,mp=3,hp=31,level=23,map="Arena",combatSession="test"))
            return im
        paints=dict(aim=[],movement=[])
        cancel=Mock(side_effect=lambda card:paints.update(aim=[]))
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=Mock(),click_here=self.sink,
                              cancel_card=cancel,record=Mock(),log=lambda f:[],footprint=lambda *a:paints,
                              pp=lambda f:20,mp=lambda f:3,health=lambda f:1,subject=lambda f:"me")
        turn=AdaptiveTurn()
        turn.turn=1
        boundary=Boundary()
        targets={(1,0):dict(x=512,y=272,kind="confirmed")}
        boundary.wrap(phase,targets)
        with patch.object(tabs_io,"ally_ready",return_value=False),patch.dict(os.environ,PZ_MOVE_DB=""), \
                patch("live_scene.hostile_appearance",return_value=True):
            boundary.prepare(turn,capture(),phase,1,targets)
            card=opened(boundary,turn,phase,targets,select=ours)
            if ours:
                turn.selected=card
            paints["aim"]=[dict(u=2,v=0)]
            with self.assertRaises(CombatRecheck):
                phase.click_here(512,272)
            if late:
                # One late picture is unusable and restarts the tracking.
                old=capture()
                old.info["captured"]-=6
                boundary.prepare(turn,old,phase,1,targets)
            # Stop once the floor is clear again: later planning is covered elsewhere.
            with patch.object(turn,"resolve_pending_hit",side_effect=StopIteration):
                for _ in range(3):
                    try:
                        turn.act(capture(),turn_number,targets,phase)
                    except (CombatRecheck,StopIteration):
                        pass
        return cancel,paints,turn

    def test_refused_click_closes_our_own_card_and_plans_again(self):
        cancel,paints,_=self.refused_click(ours=True)
        cancel.assert_called_once()
        self.assertEqual(paints["aim"],[])

    def confused_turn(self,health,movement=(),far=False):
        from types import SimpleNamespace
        import adaptive_combat
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        state=dict(log=["Wild Tentacool Confused Player!"],pp=6,health=health)
        def capture():
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=dict(pp=state["pp"],mp=3,hp=31,level=23,map="Arena",combatSession="test",combatProfile=True))
            return im
        steps=[dict(u=u,v=v,x=u,y=v) for u,v in movement]
        aim=dict(aim=[dict(u=0,v=-1,x=444,y=240)],movement=[])
        def strike(*point):
            state["log"]=[*state["log"],"Player hurt themselves in confusion"]
            state["pp"]-=3
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=Mock(),click_here=Mock(side_effect=strike),
                              select_card=Mock(),cancel_card=Mock(),record=Mock(),log=lambda f:list(state["log"]),
                              footprint=lambda *a:dict(aim=[],movement=steps),pp=lambda f:state["pp"],mp=lambda f:3,
                              health=lambda f:state["health"],subject=lambda f:"me",reds=lambda f:[60],rank=lambda s:0,
                              confirm=lambda f,point,tile:(f,point),step=Mock(return_value=(0,True)),confused=lambda:True)
        action=adaptive_combat.AdaptiveTurn()
        card=adaptive_combat.Card(1,(700,500),name="Attack",cost=3)
        tile=(0,-4) if far else (0,-1)
        def act():
            with patch.object(adaptive_combat,"loadout",return_value=[card]),\
                 patch.object(adaptive_combat,"await_footprint",side_effect=lambda phase,*_,**__:(phase.capture(),aim)):
                return action.act(capture(),1,{tile:dict(x=444,y=240,kind="confirmed")},phase)
        return SimpleNamespace(phase=phase,action=action,act=act,adaptive=adaptive_combat)

    def test_weak_battler_attacks_first_and_then_leaves_the_fight_to_the_healthy_one(self):
        away=[(0,1),(0,2),(1,1)]
        for mate,pp,steps in ((1.,0,1),(.2,0,0),(None,0,0)):
            turn=self.confused_turn(.3,away)
            turn.phase.confused=lambda:False
            turn.phase.pp=lambda f,pp=pp:pp
            turn.phase.mate=lambda f,mate=mate:mate
            turn.act()
            names=[c.args[0] for c in turn.phase.record.call_args_list]
            self.assertEqual(names.count("protective retreat"),steps,mate)
        turn=self.confused_turn(.3,away)
        turn.phase.pp=lambda f:0; turn.phase.confused=lambda:False; turn.phase.mate=lambda f:1.
        self.assertTrue(turn.act())
        self.assertFalse(turn.act())
        self.assertEqual(turn.action.end_reason,turn.adaptive.HOLD_PROTECT)

    def test_confused_battler_steps_away_when_a_self_hit_could_finish_it(self):
        away=[(0,1),(0,2),(1,1)]
        turn=self.confused_turn(.2,away)
        self.assertTrue(turn.act())
        turn.phase.step.assert_called_once()
        self.assertFalse(turn.act())
        self.assertEqual(turn.action.end_reason,turn.adaptive.HOLD_CONFUSED)
        self.assertIn(turn.action.end_reason,turn.adaptive.PASS_REASONS)
        turn.phase.select_card.assert_not_called()
        # Cornered: an attack is the better chance. Out of reach: wait.
        turn=self.confused_turn(.2)
        turn.act()
        turn.phase.click_here.assert_called_once()
        turn=self.confused_turn(.2,away,far=True)
        self.assertFalse(turn.act())
        turn.phase.step.assert_not_called()

    def test_self_hit_is_explained_and_counted_before_the_bar_drops(self):
        turn=self.confused_turn(.45,[(0,1),(0,2),(1,1)])
        began=time.monotonic()
        self.assertTrue(turn.act())
        self.assertLess(time.monotonic()-began,1.5)
        names=[call.args[0] for call in turn.phase.record.call_args_list]
        self.assertIn("hurt itself in confusion",names)
        self.assertNotIn("equipped move pending delayed confirmation",names)
        self.assertTrue(turn.act())
        turn.phase.click_here.assert_called_once()
        turn.phase.step.assert_called_once()

    def test_cards_that_never_open_are_not_selected_all_turn(self):
        from types import SimpleNamespace
        import adaptive_combat
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        def capture():
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=dict(pp=20,mp=0,hp=31,level=23,map="Arena",combatSession="test",combatProfile=True))
            return im
        nothing=dict(aim=[],movement=[])
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=Mock(),click_here=Mock(),
                              select_card=Mock(),cancel_card=Mock(),record=Mock(),log=lambda f:[],footprint=lambda *a:nothing,
                              pp=lambda f:20,mp=lambda f:0,health=lambda f:1,subject=lambda f:"me",reds=lambda f:[60])
        action=adaptive_combat.AdaptiveTurn()
        def play(turn):
            phase.select_card.reset_mock()
            for _ in range(12):
                action.act(capture(),turn,{(1,0):dict(x=512,y=272,kind="confirmed")},phase)
                # A flickering card picture forgets which cards had failed.
                action.signature=None
            return phase.select_card.call_count
        with patch.object(adaptive_combat,"await_footprint",side_effect=lambda phase,*_,**__:(phase.capture(),nothing)):
            self.assertEqual(play(1),4)
            self.assertEqual(play(2),4)

    def test_late_picture_does_not_disown_our_open_card(self):
        cancel,paints,_=self.refused_click(ours=True,late=True)
        cancel.assert_called_once()
        self.assertEqual(paints["aim"],[])

    def test_card_opened_by_a_person_or_in_an_earlier_turn_is_left_alone(self):
        from adaptive_combat import MANUAL_AIM
        for case in (dict(ours=False),dict(ours=True,turn_number=2)):
            with self.subTest(**case):
                cancel,paints,turn=self.refused_click(**case)
                cancel.assert_not_called()
                self.assertTrue(paints["aim"])
                self.assertEqual(turn.end_reason,MANUAL_AIM)

    def test_actor_change_cancels_aim_in_live_dispatch_path(self):
        from types import SimpleNamespace
        from adaptive_combat import AdaptiveTurn,loadout
        from combat_runtime import Boundary
        from control_priority import ManualIntervention
        import tabs_io
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        hud=dict(pp=20,mp=3,hp=31,level=23,map="Arena",combatSession="test")
        def capture():
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=hud.copy())
            return im
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=Mock(),click_here=self.sink,
                              cancel_card=Mock(),record=Mock(),log=lambda f:[],footprint=lambda *a:dict(aim=[],movement=[]))
        turn=AdaptiveTurn()
        boundary=Boundary()
        boundary.wrap(phase,{})
        with patch.object(tabs_io,"ally_ready",return_value=False),patch.dict(os.environ,PZ_MOVE_DB=""):
            self.assertFalse(boundary.prepare(turn,capture(),phase,1,{}))
            card=opened(boundary,turn,phase,{})
            self.assertIsNotNone(boundary.armed)
            hud["turnRole"]="ally"
            with self.assertRaises(ManualIntervention):
                phase.click_here(512,272)
        self.assertIsNone(boundary.armed)
        self.sink.assert_not_called()

    def test_a_finished_turn_ends_although_the_battler_was_out_of_sight_for_a_picture(self):
        """2026-12-26 20:39:48: a long gap between two pictures, and the whole turn was planned again for three seconds."""
        from types import SimpleNamespace
        from adaptive_combat import AdaptiveTurn
        from combat_runtime import Boundary
        from control_priority import ManualIntervention
        import tabs_io
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        for change,point in ((c,p) for c in ({},dict(turnRole="ally"),dict(pp=5)) for p in ((480,525),(512,240))):
            with self.subTest(change=change,point=point):        # the end of a turn, and (20:53:27) a walk after closing a card
                hud=dict(pp=20,mp=3,hp=31,level=23,map="Arena",combatSession="test")
                def capture():
                    im=board.copy()
                    im.info.update(captured=time.monotonic(),hud=hud.copy())
                    return im
                click=Mock()
                phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=click,click_here=self.sink,
                                      cancel_card=Mock(),record=Mock(),log=lambda f:[],
                                      footprint=lambda *a:dict(aim=[],movement=[dict(u=0,v=-1,x=512,y=240,step=(512,240))]))
                boundary=Boundary()
                boundary.wrap(phase,{})
                with patch.object(tabs_io,"ally_ready",return_value=False),patch.dict(os.environ,PZ_MOVE_DB=""):
                    boundary.prepare(AdaptiveTurn(),capture(),phase,1,{})
                    self.assertTrue(boundary.prepare(AdaptiveTurn(),capture(),phase,1,{}))
                    tracker,old=boundary.tracker,boundary.tracker.last
                    update,first=tracker.update,[True]
                    def after_a_gap(**kw):
                        if first:
                            first.clear()
                            tracker.revoke()
                        return update(**kw)
                    tracker.update=after_a_gap
                    hud.update(change)
                    if change:
                        with self.assertRaises(ManualIntervention):
                            phase.click(*point)
                        click.assert_not_called()
                    else:
                        phase.click(*point)
                        click.assert_called_once_with(*point)

    def test_real_board_replay_uses_two_captures_and_no_input(self):
        from passive_moves import PassiveMoves
        import tabs_io
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ, PZ_MOVE_DB=str(Path(tmp)/"db.sqlite3"), LOCALAPPDATA=tmp), \
                patch.object(tabs_io,"call",side_effect=AssertionError("No input or host requests permitted")):
            watcher=PassiveMoves((333,447))
            try:
                for file,acting in ((L.parents[4]/"ui/turn.png",True),(L/"fixtures/forest-sunset.png",False)):
                    with Image.open(file) as im:im=im.convert("RGB")
                    watcher.reset()
                    sure=[]
                    for _ in range(5):               # on a busy computer two pictures can be too far apart to count as a pair
                        im.info["captured"]=time.monotonic()
                        sure.append(watcher.read(im,None)["actor_confirmed"])
                        if len(sure)>1 and sure[-1]:
                            break
                    self.assertFalse(sure[0])
                    self.assertEqual(any(sure),acting)
            finally:
                watcher.close()
