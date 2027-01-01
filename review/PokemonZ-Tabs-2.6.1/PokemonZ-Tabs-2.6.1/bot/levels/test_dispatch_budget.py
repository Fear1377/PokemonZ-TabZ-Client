"""Regression checks for spent-turn decisions and field-risk recognition."""
from types import SimpleNamespace
from unittest.mock import Mock, patch
import unittest
import os
os.environ["PZ_CLIENT"]="tabs"
import campaign_battle as battle
from forest_targets import bank, sprite_species, HOOTHOOT


class DispatchTests(unittest.TestCase):
    def test_spending_all_pp_preserves_escape_moves_under_pressure(self):
        a=SimpleNamespace(retreated_turn=None,last_volley_loss=.1)
        self.assertTrue(battle.need_spacing(a,2,3,.9,4))
        self.assertTrue(battle.need_spacing(a,2,2,.2,1))
        self.assertFalse(battle.need_spacing(a,2,2,.9,1))
        self.assertFalse(battle.need_spacing(a,2,0,.2,4))
        a.retreated_turn=2
        self.assertFalse(battle.need_spacing(a,2,2,.2,4))

    def test_card_that_reached_nobody_is_not_opened_again_from_the_same_tile(self):
        action=battle.AdaptiveTurn()
        near=frozenset({(0,1),(1,0)})
        action.seen_paint={3:(2,0,frozenset({(2,2)}),near),1:(2,0,frozenset({(2,2)}),near|{(2,2)})}
        self.assertEqual(action.out_of_reach(2,0,{(0,0):{},(2,2):{}}),{3})
        for turn,mp,foes in ((3,0,{(2,2)}),(2,1,{(2,2)}),(2,None,{(2,2)}),(2,0,{(2,1)})):
            self.assertEqual(action.out_of_reach(turn,mp,foes),set())

    def test_a_nearly_fainted_battler_only_approaches_to_attack(self):
        near={(0,1),(0,-1),(1,0),(-1,0)}
        steps=[dict(u=u,v=0,x=512+32*u,y=256+16*u) for u in (1,2,3)]
        for left,foe,walks in ((1,(6,0),True),(.1,(6,0),False),(.1,(4,0),True),(None,(6,0),True)):
            action=battle.AdaptiveTurn()
            phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,health=lambda _:left,record=Mock(),
                                  step=Mock(return_value=(0,True)))
            self.assertEqual(action.walk_to_range(None,phase,dict(movement=steps),{foe},[near]),walks,(left,foe))

    def test_a_partly_hidden_range_still_counts_whole_for_a_walk(self):
        # 2026-12-23 11:53:13: Magical Leaf reached Hoothoot from three steps away. Its last picture had not shown (0,-3).
        from adaptive_combat import ring,whole_shape
        last={(-3,0),(-2,-1),(-2,0),(-2,1),(-1,-2),(-1,-1),(-1,0),(-1,1),(-1,2),(0,-1),(0,1),(0,2),(0,3),(1,-2),(1,-1),
              (1,0),(1,2),(2,-1),(2,0),(2,1),(3,0)}
        self.assertEqual(whole_shape(last),ring(3))
        self.assertEqual(whole_shape({(1,0),(2,0),(-1,0),(0,1)}),{(u,v) for u,v in ring(2) if not u*v})
        self.assertEqual(whole_shape({(1,1),(3,0)}),{(1,1),(3,0)})
        steps=[dict(u=u,v=v,x=480+32*(u-v),y=256+16*(u+v)) for u,v in ring(3) if u<=1 and v<=2]
        for shape,opens in ((ring(3),True),(ring(2),False)):
            phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,health=lambda _:.9,record=Mock(),friendly_tiles={(-4,0)},
                                  step=Mock(return_value=(0,True)))
            self.assertTrue(battle.AdaptiveTurn().walk_to_range(None,phase,dict(movement=steps),{(-4,-4),(-2,-4)},[shape]))
            self.assertEqual(phase.record.call_args.kwargs["reason"].startswith("opens"),opens)

    def test_turns_lost_at_noon_open_an_attack_now(self):
        """2026-12-23: 12:24:00 Leech Life from under a tree, 12:32:50 Magical Leaf, 12:23:56 with the partner unplaced."""
        from adaptive_combat import location_safe,ring
        steps=[dict(u=u,v=v,x=480+32*(u-v),y=256+16*(u+v)) for u,v in ring(3)]
        for move,foes,friend in (("Leech Life",{(0,-3),(-3,-3),(-2,-4)},(-4,-1)),("Magical Leaf",{(-2,-4),(-1,-5),(2,-5)},(-1,0))):
            card=SimpleNamespace(name=move,detail={},intent="attack",cost=4,disabled=False)
            action=battle.AdaptiveTurn()
            phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,health=lambda _:.9,record=Mock(),friendly_tiles={friend},
                                  step=Mock(return_value=(0,True)))
            self.assertTrue(action.walk_to_range(None,phase,dict(movement=steps),foes,[action.approach_offsets(card)]))
            self.assertTrue(phase.record.call_args.kwargs["reason"].startswith("opens"),move)
            self.assertTrue(location_safe(card,set(),1),move)

    def test_walk_ends_beside_a_blocked_line_not_in_it(self):
        # 2026-12-22 21:13:17: the partner stood between Roselia and a Marill four tiles away.
        ring={(u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2}
        steps=[dict(u=u,v=v,x=480+32*(u-v),y=256+16*(u+v)) for u in range(-3,4) for v in range(-3,4)
               if 0<abs(u)+abs(v)<=3 and (u,v)!=(0,3)]
        action=battle.AdaptiveTurn()
        phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,health=lambda _:1,record=Mock(),friendly_tiles={(0,3)},
                              step=Mock(return_value=(0,True)))
        self.assertTrue(action.walk_to_range(None,phase,dict(movement=steps),{(0,4)},[ring]))
        tile=phase.record.call_args.kwargs["tile"]
        self.assertEqual(min(abs(tile[0]-u)+abs(tile[1]-v) for u,v in ((1,3),(-1,3))),1)
        self.assertNotEqual(tile[0],0)

    def test_owl_signature(self):
        self.assertTrue(bank("Hoothoot"))
        self.assertEqual(sprite_species(HOOTHOOT["sig"][:4]),"Hoothoot")

    def test_spent_turn_requires_new_proof_for_the_same_main_actor(self):
        frame=Mock()
        action=Mock(turn=2,selected=None,end_reason="")
        watch=Mock()
        watch.boundary.armed=None
        phase=Mock()
        phase.boundary.plan.return_value=frame
        phase.boundary.tracker.last.resources=(0,1,12)
        phase.pp.return_value=0
        phase.mp.return_value=1
        cards=[SimpleNamespace(name="Absorb",cost=3)]
        with patch.object(battle.play,"TABS",True), patch.object(battle,"loadout",return_value=cards), patch.object(
                battle,"adaptive_view",return_value=phase), patch.object(battle.level_badge,"pp_value",return_value=0):
            def attempt(mode="me",turn=2):
                return battle.spent_turn(frame,action,watch,turn,mode,Mock())
            self.assertFalse(attempt("ally"))
            self.assertFalse(attempt(turn=3))
            action.end_reason=battle.MANUAL_AIM
            self.assertFalse(attempt())
            action.end_reason=""
            cards[0].cost=0
            self.assertFalse(attempt())
            cards[0].cost=3
            phase.pp.return_value=3
            self.assertFalse(attempt())
            phase.pp.return_value=0
            phase.boundary.plan.return_value=None
            self.assertFalse(attempt())
            phase.boundary.plan.return_value=frame
            action.ready_to_end.return_value=False
            self.assertFalse(attempt())
            phase.click.assert_not_called()
            action.ready_to_end.return_value=True
            self.assertTrue(attempt())
            phase.click.assert_called_once_with(480,525)


class EncounterBoundaryTests(unittest.TestCase):
    def test_a_walk_the_client_did_not_order_is_logged(self):
        for ordered in (False,True):
            event=Mock()
            wave=battle.EncounterBoundary(event)
            wave._board=dict(key=(3,"me"),first=dict(here=[5,7]),last=dict(here=[5,4]))
            if ordered:
                wave("decision",reason="step",result="dispatched")
            wave.close_board()
            self.assertEqual("walked without a click of ours" in [c.args[0] for c in event.call_args_list],not ordered)

    def test_a_turn_without_a_click_names_what_holds_it_up(self):
        event=Mock()
        wave=battle.EncounterBoundary(event)
        action=SimpleNamespace(end_reason="why",selected=None)
        wave.clicked,wave.step=100,"camera moving"
        wave.idle(102,action,"ally",1,2)
        event.assert_not_called()
        wave.idle(103,action,"ally",1,2)
        wave.idle(104,action,"ally",1,2)
        event.assert_called_once()
        self.assertEqual(event.call_args.kwargs["step"],"camera moving")
        self.assertEqual(event.call_args.kwargs["seconds"],3)
        with patch.object(battle.time,"monotonic",return_value=105):
            wave("decision",reason="select",result="dispatched")
        wave.idle(107,action,"ally",1,2)
        self.assertEqual([c.args[0] for c in event.call_args_list],["no click yet","decision"])

    def test_a_held_up_partner_turn_is_logged_with_its_own_points(self):
        """2026-12-26 20:39:48: the line gave PP 2 and MP 0, which were Roselia's. Parasect had 1 and 2."""
        event=Mock()
        wave=battle.EncounterBoundary(event)
        wave.clicked=100
        wave._board=dict(key=(2,"ally"),first={},last=dict(pp=1,mp=2))
        wave.idle(103,SimpleNamespace(end_reason="",selected=None),"ally",2,0)
        self.assertEqual([event.call_args.kwargs[k] for k in ("pp","mp")],[1,2])
        wave._board=None

    def test_immediate_new_team_invalidates_old_arena_once(self):
        event=Mock()
        wave=battle.EncounterBoundary(event)
        old=[("red",None,22)]
        new=[("red",None,60)]*3
        self.assertFalse(wave.advance(old))
        wave("confirmed equipped move",before=[22],after=[])
        self.assertTrue(wave.advance(new))
        self.assertFalse(wave.advance(new))
        event.assert_called_once()

    def test_flash_or_heal_does_not_count_as_win(self):
        wave=battle.EncounterBoundary(Mock())
        red=[("red",None,24)]
        self.assertFalse(wave.advance(red))
        self.assertFalse(wave.advance([]))
        self.assertFalse(wave.advance([("red",None,60)]))
        wave("equipped move targeted",before=[60],after=[])
        self.assertFalse(wave.advance(red))
        self.assertFalse(wave.advance([]))
        self.assertFalse(wave.advance([]))
        self.assertFalse(wave.advance(red))
        self.assertFalse(wave.advance([]))
        self.assertFalse(wave.advance([]))
        self.assertTrue(wave.advance([("red",None,60)]*2))

    def test_reject_stale_width_after_new_enemy_group(self):
        import numpy as np
        from any_vision import Watch
        watch=Watch()
        watch.N=8
        frame=np.zeros((608,960,3),dtype=np.uint8)
        with patch("any_vision.arena",side_effect=[(0,0,.31,8),(544,130,.94,10)]):
            watch.objects(frame)
        self.assertEqual(watch.N,10)
        self.assertEqual(watch.origin,(544,130))


class PanelObservations(unittest.TestCase):
    def test_solo_avoids_panel_rpc_only_with_known_main(self):
        from combat_runtime import panel_ready
        for count,slot,role,skipped in [(1,0,None,True),(1,0,"ally",False),
                                       (1,None,None,False),(2,0,None,False)]:
            f=SimpleNamespace(info={"hud":dict(playerPartyIndex=slot,combatProfile=True,turnRole=role)})
            with patch("precise_hit.gauges",return_value=[("green",None,25)]*count), patch(
                    "tabs_io.ally_ready",return_value=True) as probe:
                self.assertEqual(panel_ready(f),not skipped)
                self.assertEqual(probe.call_count,int(not skipped))


class LatePanelTests(unittest.TestCase):
    def test_boolean_panel_does_not_grant_partner_control(self):
        import live_scene as scene
        from PIL import Image
        f=Image.new("RGB",(960,608),"white")
        f.info["hud"]={"map":"Mellow Meadow","combatProfile":True}
        tracker=Mock()
        with patch.object(scene,"binding",return_value=("ally","slot")), patch.object(
                scene,"mode_of",return_value="battle"),patch.object(scene,"partner_loadout") as read,patch.object(
                scene,"gauges",return_value=[]):
            _,cards=scene.snapshot(tracker,f,Mock(),window="test",turn=3,panel=True)
            read.assert_not_called()
            self.assertEqual(cards,[])
            self.assertEqual(tracker.update.call_args.kwargs["owner"],"")
