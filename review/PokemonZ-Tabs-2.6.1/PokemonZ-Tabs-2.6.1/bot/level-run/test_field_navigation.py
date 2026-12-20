"""Offline routing and recognition checks. Use the bundled Python from level-run."""
import os
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ["PZ_CLIENT"]="tabs"
from PIL import Image
import nav
import campaign
import fieldfoes
import recover
import seek
import world
import world_routing as routing


HERE=Path(__file__).resolve().parent


class RouteTests(unittest.TestCase):
    def test_real_spawner_routes_against_supplied_dmm(self):
        source=(HERE.parents[3]/"World (1).dmm").read_text(encoding="utf8",errors="replace")
        header,blob=source.split("(1,1,1) = {",1)
        codes={line[1:3]:line for line in header.splitlines() if " = (" in line}
        rows=blob.splitlines()[1:501]

        def objects(tile):
            x,y=world._w(tile)
            return codes[rows[500-y][2*x-2:2*x]]

        self.assertIn("startRespawnHeal",objects((0,0)))
        for group in ("MellowMeadow","BugBiteForest","BlueNestPass","KarpCove"):
            with self.subTest(zone=group):
                goal=min(world.spawners(group)[group],key=lambda t:routing.distance((0,0),t))
                self.assertIn("/mob/Enemies/Regular/"+group,objects(goal))
                path=routing.route((0,0),goal,near=1,verified_origin=True)
                self.assertIsNotNone(path)
                self.assertLessEqual(routing.distance(path[-1],goal),1)
                for a,b in zip(path,path[1:]):
                    self.assertEqual(routing.distance(a,b),1)
                    self.assertIn(routing.state(b),(1,4))
                    self.assertNotIn("/turf/Density",objects(b))
                    self.assertNotIn("/mob/Enemies/Bosses",objects(b))

    def test_occupants_and_bosses_cannot_be_ignored_when_sealed(self):
        goal=(2,0)
        start=(1,0)
        self.assertIsNone(routing.route(start,goal,occupied=[goal]))
        self.assertEqual(routing.route(start,goal,occupied=[goal],allow_encounter=True),[start,goal])
        self.assertIsNone(routing.route(start,goal,hazards=[goal],allow_encounter=True))
        self.assertIsNone(routing.route(start,goal,occupied=[goal],allow_encounter=True,require_clear=True))

    def test_blocked_edge_detour(self):
        path=routing.route((1,0),(2,0),blocked=[((1,0),"Right")])
        self.assertGreater(len(path),2)
        self.assertEqual(path[-1],(2,0))
        self.assertNotEqual(path[1],(2,0))

    def test_zone_crossing_before_next_batch(self):
        events=[]
        player=campaign.RunNav("main",lambda name,**kw:events.append((name,kw)))
        tile=(0,0)

        def view(_):
            x,y=nav.px(*tile)
            x+=player.org[0]-480
            y+=player.org[1]-256
            im=Image.fromarray(player.canvas[y:y+608,x:x+960].copy())
            im.info["hud"]={"map":campaign.MEADOW if world.area(tile)=="Plains1" else campaign.TOWN}
            return im

        def move(key,count):
            nonlocal tile
            dx,dy=nav.STEP[key]
            for i in range(count):
                self.assertEqual(world.area(tile),"Pueblito")
                tile=tile[0]+dx,tile[1]+dy

        with patch.object(nav.Nav,"rawlook",view),patch.object(player,"move_tiles",move):
            player.fix(((3,-2),(0,-1),(3,2)),view(player))
            self.assertTrue(player.walk((3,15),1,20,until=lambda p:p.scene==campaign.MEADOW))
        self.assertEqual(player.pos,(3,11))
        self.assertEqual(tile,player.pos)
        self.assertEqual([kw["tile"] for name,kw in events if name=="area transition verified"],[tile])


class FieldTests(unittest.TestCase):
    def test_unconfirmed_sprite_does_not_stall_field_search(self):
        frame=Image.new("RGB",(960,608),(80,184,24))
        frame.info["hud"]={"map":campaign.MEADOW}
        with (patch.object(seek,"roster",return_value=[]),
              patch.object(seek,"approach_order",return_value=[(508,253)]),
              patch.object(seek,"field_targets",return_value=[(508,253)]),
              patch.object(seek,"movement",return_value=[(1,"Right")]),
              patch.object(seek.fast_io,"snap",return_value=frame),
              patch.object(seek.fast_io,"move") as move,
              patch("field_control.field_click",return_value=False) as attempt):
            self.assertFalse(seek.approach(1,initial=frame,stopped=lambda:move.called))
            attempt.assert_called_once()
            move.assert_called_once()

    def test_meadow_species_filter(self):
        with Image.open(HERE/"atlas/fixture-meadow.png") as f:
            frame=f.convert("RGB")
        self.assertEqual(seek.field_targets(frame,campaign.MEADOW,"wild_rattata"),[(652,263)])
        self.assertEqual(seek.field_targets(frame,campaign.MEADOW,"bidoof"),[])

    def test_visible_forest_sprites_above_and_below_gradient(self):
        with Image.open(HERE/"atlas/fixture-forest.png") as f:
            frame=f.convert("RGB")
        frame.info["hud"]={"map":campaign.FOREST}
        self.assertEqual([(name,x,y) for name,x,y,_ in fieldfoes.see(frame)],
                         [("Paras",684,161),("Paras",308,350)])

    def test_grass_floor_and_local_player_exclusion(self):
        frame=Image.new("RGB",(960,608),(80,184,24))
        frame.info["hud"]={"map":campaign.PASS}
        with Image.open(HERE/"atlas/fixture-forest.png") as f:
            sprite=f.convert("RGB").crop((669,138,699,166))
        frame.paste(sprite,(669,138))
        frame.paste(sprite,(465,227))
        self.assertEqual([(name,x) for name,x,_,_ in fieldfoes.see(frame)],[("Paras",684)])

    def test_healer_fallback_checks_dialog_again_and_sends_no_movement(self):
        before=Image.new("RGB",(960,608))
        before.info["hud"]={"map":"Tiny Pueblo","ok":True}
        after=before.copy()
        after.info["hud"]={"map":"Tiny Pueblo"}
        labels=[(255,376,"Ok"),(13,378,"All done!\r\nBe safe from now on!")]
        with patch.object(recover.fast_io,"snap",side_effect=[before]*9+[after]), \
             patch.object(recover.tabs_io,"call",return_value=labels) as query, \
             patch.object(recover,"press_button",return_value=True),patch.object(recover,"save_hp"), \
             patch.object(recover,"move") as move,patch.object(recover.time,"sleep"), \
             patch.object(recover.fast_io,"click") as click:
            self.assertTrue(recover.heal_and_return())
            self.assertEqual(query.call_count,2)
            click.assert_called_once_with(319,410)
            move.assert_not_called()

    def test_unrelated_ok_is_ignored(self):
        with patch.object(recover.tabs_io,"call",return_value=[(255,376,"Ok"),(13,378,"Other text")]):
            self.assertIsNone(recover.healer_button())


if __name__=="__main__":
    unittest.main()
