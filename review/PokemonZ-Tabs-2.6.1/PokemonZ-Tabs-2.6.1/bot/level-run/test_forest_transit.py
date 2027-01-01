"""Offline forest motion and source-route replay. No game or input is used."""
import os
import unittest
from unittest.mock import Mock, call, patch

os.environ["PZ_CLIENT"]="tabs"
from PIL import Image
import forest_locator
import nav
import world_routing as routes
from test_forest_locator import field
from test_tree_routing import Walker


def shifted(first,dx,dy):
    frame=Image.new("RGB",first.size)
    frame.paste(first,(-dx,-dy))
    frame.info["hud"]={"map":"Bug Bite Forest"}
    return frame


class ForestMotion(unittest.TestCase):
    def setUp(self):
        actor=self.actor=nav.Nav.__new__(nav.Nav)
        actor.name="main"
        actor.scene="Bug Bite Forest"
        actor.raw=actor.frame=self.first=field()
        actor.pos=(8,65)
        actor.free={(8,65),(8,66),(9,66),(10,66),(11,66)}
        actor.verified_frames=1
        actor.labels={}
        actor.recent_edges={}
        actor.wall={}
        actor.edge_cooldown={}
        actor.move_tiles=Mock()
        actor.paint=Mock()

    def test_confirm_step_requires_correct_position_and_map_label(self):
        self.assertEqual(forest_locator.confirm_step(self.first,(12,97),(12,98))[1],(12,98))
        self.assertIsNone(forest_locator.confirm_step(self.first,(12,98),(12,99)))
        self.first.info["hud"]={"map":"Mellow Meadow"}
        self.assertIsNone(forest_locator.confirm_step(self.first,(12,97),(12,98)))

    def test_partial_pan_detected_without_confirming_a_step(self):
        for pixels in (4,9,14,20,24):
            with self.subTest(pixels=pixels):
                im=shifted(self.first,pixels,-(pixels//2))
                _,score=self.actor.shift(self.first,im,[(0,i) for i in range(4)])
                self.assertEqual(self.actor._scroll_pixels,pixels)
                self.assertLess(score,.85)
                self.assertFalse(self.actor._strong_shift)
        self.actor.shift(self.first,shifted(self.first,20,10),[(0,i) for i in range(4)])
        self.assertEqual(self.actor._scroll_pixels,0)

    def test_multi_tile_camera_drift_and_ambiguous_background(self):
        near=[(0,i) for i in range(6)]
        delta,score=self.actor.shift(self.first,shifted(self.first,92,-46),near)
        self.assertEqual(delta,(0,3))
        self.assertGreater(score,.9)
        flat=Image.new("RGB",(960,608),(44,72,0))
        self.actor.shift(flat,flat,[(0,i) for i in range(4)])
        self.assertFalse(self.actor._strong_shift)
        self.assertEqual(self.actor._scroll_pixels,0)

    def test_corner_checks_for_battle_between_inputs_and_measures_endpoint(self):
        actor=self.actor
        original_free=actor.free.copy()
        first=shifted(self.first,4,-2)
        second=shifted(self.first,9,-4)
        goal=shifted(self.first,*nav.px(3,1))
        actor.rawlook=Mock(side_effect=[self.first,first,second,second,second,goal,goal])
        with patch.object(nav,"nav_day",side_effect=lambda im:im):
            self.assertEqual(actor.step_turn("Up","Right",3),3)
        self.assertEqual(actor.pos,(11,66))
        self.assertEqual(actor.free,original_free)
        self.assertEqual(actor.move_tiles.call_args_list,[call("Up",1)]+[call("Right",1)]*3)
        self.assertIsNone(actor._turn_request)

    def test_battle_cancels_any_remaining_corner_inputs(self):
        actor=self.actor
        actor.rawlook=Mock(side_effect=[shifted(self.first,4,-2),shifted(self.first,9,-4),nav.Battle()])
        with self.assertRaises(nav.Battle):
            actor.step_turn("Up","Right",3)
        self.assertEqual(actor.move_tiles.call_args_list,[call("Up",1),call("Right",1)])
        self.assertIsNone(actor._turn_request)

    def test_stale_or_uncertain_pan_never_queues_a_turn(self):
        actor=self.actor
        end=shifted(self.first,32,-16)
        partial=shifted(self.first,9,-4)
        actor.rawlook=Mock(side_effect=[self.first,partial,partial,end,end])
        with patch.object(nav,"nav_day",side_effect=lambda im:im):
            self.assertEqual(actor.step_turn("Up","Right",3),0)
        actor.move_tiles.assert_called_once_with("Up",1)
        self.assertEqual(actor.pos,(8,66))


class ForestRoutes(unittest.TestCase):
    def test_protected_turn_stops_at_hazards_or_zone_change(self):
        player=Walker((8,65))
        player.verified_frames=1
        path=[(8,65),(8,66),(9,66),(10,66),(11,66),(12,66),(12,67)]
        def turn(occupied=(),hazards=(),blocked=(),observed=()):
            return routes.forest_turn(player,path,occupied,hazards,blocked,observed)
        self.assertEqual(turn(),("Right",3))
        self.assertIsNone(turn(occupied={(10,65)}))
        self.assertEqual(turn(hazards={(10,66)}),("Right",1))
        self.assertIsNone(turn(blocked={((8,66),"Right")}))
        self.assertIsNone(turn(observed={(8,66)}))
        player.free.remove((9,66))
        self.assertIsNone(turn())
        path[:]=[(8,64),(8,65),(9,65),(10,65),(11,65),(12,65),(12,66)]
        player.free.update(path)
        self.assertNotEqual(routes.area(path[0]),"Forest")
        self.assertIsNone(turn())

    def test_group_risk_is_local_to_multiple_sightings(self):
        self.assertFalse(routes.group_risks({(8,82)}))
        self.assertFalse(routes.group_risks({(8,82),(8,87)}))
        risk=routes.group_risks({(8,82),(9,82),(8,84)})
        self.assertGreater(risk[(8,83)],0)
        self.assertNotIn((20,83),risk)

    def test_long_transit_avoids_observed_encounters_and_forest_stall(self):
        for start,goal in [((0,0),(14,174)),((14,174),(0,-1))]:
            player=Walker(start)
            player.name="main"
            player.verified_frames=1
            self.assertTrue(routes.follow(player,goal,0,10))
            self.assertTrue(routes.atlas_obstacles(player).isdisjoint(player.tiles[1:]))
            for tile in ((5,37),(8,82),(21,102),(21,111),(9,64),(26,127),(26,128),(27,130),
                         (27,143),(19,144),(15,158),(16,158),(18,161),(17,166),(14,163)):
                self.assertNotIn(tile,player.tiles)
            self.assertIn((30,128),player.tiles)
            self.assertIn((14,158),player.tiles)
            self.assertFalse(any(routes.state(v)==4 for v in player.tiles))
            self.assertLessEqual(len(player.tiles),236)

    def test_after_fight_restart_keeps_pass_transit_preferences(self):
        player=Walker((16,156))
        player.name="main"
        player.verified_frames=1
        player.threats={(16,158):15}
        player.heat=Mock(return_value=routes.risk_map([((16,158),2,15)]))
        cached=routes.transit_risks().copy()
        self.assertTrue(routes.follow(player,(14,174),1,10))
        player.heat.assert_called_once()
        self.assertEqual(routes.transit_risks(),cached)
        self.assertIn((14,158),player.tiles)
        self.assertTrue(set(player.tiles).isdisjoint({(15,158),(16,158),(14,163)}))


if __name__=="__main__":
    unittest.main()
