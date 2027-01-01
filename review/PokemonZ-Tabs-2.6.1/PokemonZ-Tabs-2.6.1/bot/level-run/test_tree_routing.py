"""Offline replay of blocked approaches, source terrain and the local hunt."""
import json
import os
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ["PZ_CLIENT"]="tabs"
from PIL import Image
import nav
import seek
import coast_approach as coast
import world_routing as routes


class Walker:
    """Replay movement on the compiled grid. No game, host or keyboard calls."""
    def __init__(self,origin):
        data=json.loads(Path(__file__).with_name("atlas").joinpath("main.json").read_text())
        self.pos=origin
        self.free=set(map(tuple,data["free"]))
        self.wall={(tuple(t),k):n for t,k,n in data["wall"]}
        self.edge_cooldown={}
        self.transit_blocks={}
        self.allow_ordinary_encounter=False
        self.steps=[]
        self.tiles=[origin]
        self.emit=Mock()
        self.fix=Mock()
        self.transit_hazards=Mock(side_effect=set)
        self.transit_occupants=Mock(side_effect=set)

    @property
    def scene(self):
        return {"Pueblito":"Tiny Pueblo","Plains1":"Mellow Meadow","Forest":"Bug Bite Forest",
                "Plains2":"Blue Nest Pass","WeedleForestEnd":"Bug Bite Forest"}[routes.area(self.pos)]

    def step(self,key,count):
        self.steps.append((self.pos,key,count))
        dx,dy=routes.STEPS[key]
        for _ in range(count):
            self.pos=self.pos[0]+dx,self.pos[1]+dy
            self.tiles.append(self.pos)


class TreeRouting(unittest.TestCase):
    def test_survey_avoids_repeated_wall_hits_on_the_actual_pass_round_trip(self):
        for origin,goal in [((0,0),(14,174)),((14,174),(0,-1))]:
            player=Walker(origin)
            obstacles=routes.atlas_obstacles(player)
            self.assertIn((18,104),obstacles)
            direct=routes.route(origin,goal,verified_origin=True)
            self.assertTrue(routes.follow(player,goal,0,10))
            self.assertEqual(len(player.tiles),len(direct))
            self.assertTrue(obstacles.isdisjoint(player.tiles[1:]))
            self.assertTrue(all(routes.state(t) in (1,4) for t in player.tiles[1:]))
            self.assertEqual(player.pos,goal)

    def test_partial_movement_checks_next_step_before_marking_an_obstacle(self):
        player=Walker((1,0))
        original=player.step
        def move(key,count):
            original(key,min(count,1))
        with patch.object(player,"step",side_effect=move) as observed:
            self.assertTrue(routes.follow(player,(4,0),0,3))
            self.assertEqual(observed.call_args_list[0].args,("Right",3))
            self.assertEqual(observed.call_args_list[1].args,("Right",1))
        self.assertFalse(player.transit_blocks)

    def test_temporary_respawn_lock_rechecks_the_only_legal_exit(self):
        player=Walker((0,0))
        player.transit_hazards=Mock(return_value={(1,0)})
        original=player.step
        def move(key,count):
            if player.fix.called:
                original(key,count)
        with patch.object(player,"step",side_effect=move) as moves,patch.object(routes.time,"sleep"):
            self.assertTrue(routes.follow(player,(0,-1),0,3))
            self.assertEqual([c.args for c in moves.call_args_list],[("Down",1)]*2)
            player.fix.assert_called_once()

    def test_retry_respects_new_hazards_and_never_walks_through_a_boss(self):
        player=Walker((0,0))
        player.transit_hazards=Mock(side_effect=lambda:{(1,0),(0,-1)} if player.fix.called else {(1,0)})
        with patch.object(player,"step") as moves,patch.object(routes.time,"sleep"):
            self.assertFalse(routes.follow(player,(0,-1),0,3))
            moves.assert_called_once_with("Down",1)

    def test_survey_is_advisory_when_no_alternative_exists(self):
        tile=(18,104)
        self.assertEqual(routes.route((18,103),tile,discouraged={tile}),[(18,103),tile])
        self.assertIsNone(routes.route((18,103),tile,discouraged={tile},hazards={tile}))

    def test_two_live_contacts_deny_all_approaches_only_until_expiry(self):
        runner=Walker((18,103))
        edge=((18,103),"Up")
        runner.edge_cooldown[edge]=2
        runner.transit_blocks[edge]=3
        self.assertFalse(routes.blocked_tiles(routes.blocked_edges(runner,0)))
        runner.transit_blocks[(19,104),"Left"]=5
        self.assertEqual(routes.blocked_tiles(routes.blocked_edges(runner,1)),{(18,104)})
        self.assertFalse(routes.blocked_tiles(routes.blocked_edges(runner,4)))
        self.assertFalse(routes.blocked_edges(runner,6))

    def test_atlas_fallback_rejects_hard_tree_even_if_old_position_drifted(self):
        actor=nav.Nav.__new__(nav.Nav)
        actor.name="main"
        actor.scene="Mellow Meadow"
        actor.pos=(3,25)
        actor.free={actor.pos,(3,26)}
        actor.edge_cooldown={}
        actor.wall={}
        actor.terrain={}
        actor.survey_only=True
        self.assertEqual(routes.state((3,26)),2)
        self.assertIsNone(actor.route((3,26),radius=2))

    def test_target_behind_a_tree_uses_a_side_step_before_moving_forward(self):
        # The DMM tree at (13,97) blocks a direct approach to (15,97).
        search=coast.FieldSearch()
        self.assertEqual(routes.state((13,97)),2)
        plan=search.chase((572,289),search.available(0),0,origin=(12,97))
        self.assertIn(plan[2],("Up","Down"))
        self.assertEqual(plan[:2],(4,1))

    def test_blocked_local_target_detours_without_immediate_reverse(self):
        search=coast.FieldSearch()
        search.observe("Right",0,None,None,0)
        first=search.chase((572,289),search.available(1),1)
        self.assertIn(first[2],("Up","Down"))
        search.observe(first[2],1,None,None,1)
        dy=routes.STEPS[first[2]][1]
        next_step=search.chase((572-32*dy,289+16*dy),search.available(2),2)
        self.assertEqual(next_step[2],"Right")

    def test_conflicting_or_stale_location_does_not_anchor_the_local_search(self):
        runner=SimpleNamespace(scene="Mellow Meadow",frame=object(),field_picture=Mock(),
                               locate=Mock(return_value=[(.91,(3,25)),(.90,(4,25))]),labels={})
        self.assertIsNone(seek.hunt_origin(runner,object(),runner.scene))
        runner.locate.return_value=[(.93,(3,25))]
        self.assertIsNone(seek.hunt_origin(runner,object(),"Bug Bite Forest"))
        self.assertEqual(seek.hunt_origin(runner,object(),runner.scene),(3,25))

    def test_reranks_visible_sprites_by_reachable_path_length(self):
        frame=Image.new("RGB",(960,608))
        frame.info["hud"]={"map":"Bug Bite Forest"}
        runner=Walker((12,97))
        runner.frame=frame
        runner.labels={}
        runner.field_picture=Mock()
        runner.locate=Mock(return_value=[(.95,runner.pos)])
        # Three east behind a tree takes four steps. Four west needs only three.
        with (patch.object(seek,"field_targets",return_value=[(572,289),(348,177)]),
              patch.object(seek,"roster",return_value=False),patch.object(seek.fast_io,"move") as move,
              patch.object(seek.fast_io,"click") as click):
            seek.approach(1,initial=frame,name=runner.scene,navigator=lambda:runner,stopped=lambda:move.called)
            self.assertEqual(move.call_args.args[0],"Left")
            click.assert_not_called()

    def test_start_in_zone_uses_scout_to_anchor_after_confirmed_stall(self):
        frame=Image.new("RGB",(960,608))
        frame.info["hud"]={"map":"Mellow Meadow"}
        scout=Mock(return_value=False)
        with (patch.object(seek,"field_targets",return_value=[(572,289)]),
              patch.object(seek,"roster",return_value=False),patch.object(seek.fast_io,"move") as move,
              patch.object(seek.fast_io,"snap",return_value=frame),patch.object(seek,"displacement",return_value=0)):
            seek.approach(2,initial=frame,navigator=lambda:None,scout=scout,stopped=lambda:scout.called)
            scout.assert_called_once_with(frame)
            move.assert_called_once()

    def test_unconfirmed_fish_does_not_trap_the_search_on_the_same_sprite(self):
        frame=Image.new("RGB",(960,608))
        frame.info["hud"]={"map":"Karp Kove"}
        with (patch.object(coast,"target_points",return_value=[(508,257)]),
              patch.object(coast,"roster",return_value=False),patch.object(coast.fast_io,"move") as move,
              patch.object(coast.fast_io,"snap",return_value=frame),
              patch("field_control.field_click",return_value=False) as click):
            coast.run(frame,stopped=lambda:move.called or click.call_count>=2)
            click.assert_called_once()
            move.assert_called_once()


if __name__=="__main__":
    unittest.main()
