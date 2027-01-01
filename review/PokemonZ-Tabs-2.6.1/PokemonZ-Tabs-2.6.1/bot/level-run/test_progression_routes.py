"""Source-backed travel checks. No game, credentials or input device required."""
import unittest
from types import SimpleNamespace
from unittest.mock import Mock
import progression_routes as planner
import world_routing as routes


class ProgressionRoutes(unittest.TestCase):
    def test_north_beach_requires_main_atlas_and_verified_dmm_ground(self):
        actor=SimpleNamespace(scene="Karp Kove",pos=(-37,226),name="main",free=set())
        self.assertFalse(routes.on_mainland(actor))
        actor.free.add(actor.pos)
        self.assertTrue(routes.on_mainland(actor))
        actor.name="kove"
        self.assertFalse(routes.on_mainland(actor))
        actor.name="main"
        for tile in ((-34,-39),(-37,227),(-41,223),(-41,225)):
            actor.pos=tile
            actor.free.add(tile)
            self.assertFalse(routes.on_mainland(actor))

    def test_live_follower_can_move_on_north_beach_but_not_southern_kove(self):
        actor=SimpleNamespace(scene="Karp Kove",pos=(-37,226),name="main",free={(-37,226)},wall={},
            transit_hazards=set,transit_occupants=set,emit=Mock(),edge_cooldown={},transit_blocks={},
            allow_ordinary_encounter=False)
        def step(key,count):
            dx,dy=routes.STEPS[key]
            actor.pos=actor.pos[0]+dx*count,actor.pos[1]+dy*count
            actor.free.add(actor.pos)
        actor.step=Mock(side_effect=step)
        self.assertTrue(routes.follow(actor,(-40,225),0,2))
        self.assertEqual(actor.pos,(-40,225))
        actor.step.reset_mock()
        actor.pos=(-34,-39)
        actor.free.add(actor.pos)
        self.assertIsNone(routes.follow(actor,(-40,225),0,2))
        actor.step.assert_not_called()

    def test_boundary_stop_and_legal_moves_to_shore(self):
        plan=planner.itinerary((14,174),npc="Lapras",area="Ocean",tiles=True)
        self.assertEqual(plan["steps"],123)
        self.assertEqual(plan["stand"],(-40,225))
        self.assertEqual(plan["target"]["tile"],(-41,223))
        self.assertEqual(plan["rangeChebyshev"],2)
        self.assertEqual(plan["rangeManhattan"],3)
        self.assertEqual([p["end"] for p in plan["crossingChecks"]],[(-40,226)])
        self.assertEqual(sum(p["steps"] for p in plan["batches"]),plan["steps"])
        for a,b in zip(plan["tiles"],plan["tiles"][1:]):
            self.assertEqual(routes.distance(a,b),1)
            self.assertIn(routes.state(b),(1,4))

    def test_alternate_lapras_stand_when_occupied(self):
        plan=planner.itinerary((-37,226),npc="Lapras",area="Ocean",blocked=[(-40,225)],tiles=True)
        self.assertNotIn((-40,225),plan["tiles"])
        self.assertEqual(plan["stand"],(-42,225))

    def test_duplicate_npcs_are_scoped_to_reachable_component(self):
        plan=planner.itinerary((-37,226),npc="Wailmer")
        self.assertEqual(plan["target"]["area"],"Ocean")
        self.assertEqual(plan["stand"],(-48,223))
        self.assertEqual(plan["steps"],14)
        with self.assertRaises(ValueError):
            planner.itinerary((-37,226),npc="Wailmer",area="Glimmering",reach=3)
        with self.assertRaises(ValueError):
            planner.itinerary((-37,226),npc="Lapras",reach=1)

    def test_verified_map_marker_can_exit_but_cannot_be_used_as_a_shortcut(self):
        origin=(-42,379)
        with self.assertRaises(ValueError):
            planner.itinerary(origin,npc="Manaphy")
        plan=planner.itinerary(origin,npc="Manaphy",verified_origin=True)
        self.assertEqual(plan["stand"],(18,371))
        self.assertEqual(plan["target"]["area"],"Azul")
        with self.assertRaises(ValueError):
            planner.itinerary((-37,226),goal=(-41,225))

    def test_source_gate_prevents_false_route_through_crystal(self):
        self.assertNotEqual(planner.component((394,204)),planner.component((394,206)))
        self.assertEqual(routes.state((394,205)),3)
        with self.assertRaises(ValueError):
            planner.itinerary((401,181),goal=(405,255))
        self.assertEqual(planner.itinerary((401,181),npc="Miner Machoke")["steps"],20)

    def test_service_npc_and_wrong_layer_are_handled_without_guessing(self):
        plan=planner.itinerary((3,-2),npc="Move Fixer",area="Pueblito",verified_origin=True)
        self.assertEqual(plan["target"]["kind"],"service")
        self.assertEqual(plan["target"]["tile"],(15,5))
        with self.assertRaises(ValueError):
            planner.itinerary((3,-2),npc="Unknown NPC",verified_origin=True)


if __name__=="__main__":
    unittest.main()
