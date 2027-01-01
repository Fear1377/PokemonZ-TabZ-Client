"""Offline routing and recognition checks. Use the bundled Python from level-run."""
import os
import tempfile
from pathlib import Path
import unittest
from unittest.mock import patch

os.environ["PZ_CLIENT"]="tabs"
from PIL import Image
import numpy as np
import nav
import campaign
import fieldfoes
import recover
import seek
import world
import world_routing as routing


HERE=Path(__file__).resolve().parent


class RouteTests(unittest.TestCase):
    def test_encounter_while_reacquiring_route_resumes_same_destination(self):
        from unittest.mock import Mock
        game=Mock(state=None)
        game.path.pos=(-7,207)
        game.path.walk.side_effect=[RuntimeError('lost track after Left 2'),True]
        game.path.fix.side_effect=nav.Battle()
        self.assertTrue(campaign.Campaign.travel(game,(-40,225)))
        game.battle.assert_called_once_with()
        self.assertEqual([a.args[0] for a in game.path.walk.call_args_list],[(-40,225)]*2)
        game.path.walk.side_effect=RuntimeError('unrelated')
        with self.assertRaisesRegex(RuntimeError,'unrelated'):
            campaign.Campaign.travel(game,(-40,225))
        game.battle.assert_called_once_with()

    def test_pass_shore_transit_avoids_spawn_clusters(self):
        origin,goal=(14,169),(-40,225)
        spawns=world.spawners()['BlueNestPass']
        path=routing.route(origin,goal,risks=routing.transit_risks())
        direct=routing.route(origin,goal)
        self.assertLessEqual(len(path),len(direct)+2)
        self.assertLessEqual(sum(min(campaign.distance(tile,s) for s in spawns)<=2 for tile in path),12)
        self.assertNotIn((-7,207),path)
        self.assertEqual(path[-1],goal)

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

    def test_sprites_low_on_the_screen_at_dawn_and_dusk(self):
        from forest_look import _slope
        with Image.open(HERE/"atlas/fixture-forest.png") as f:
            day=np.asarray(f.convert("RGB")).astype(float)
        with Image.open(HERE/"atlas/fixture-forest.png") as f:
            sprite=np.asarray(f.convert("RGB").crop((669,138,699,166))).astype(float)
        for area,ground in ((campaign.FOREST,(88,144,0)),(campaign.PASS,(80,184,24))):
            for tone,color in ((0,(255,162,72)),(1,(133,11,177))):
                a=np.zeros((608,960,3)); a[:446]=ground
                part=sprite.copy(); part[(np.abs(sprite-(88,144,0)).max(2)<=3)]=ground
                a[120:148,669:699]=part; a[340:368,500:530]=part
                share=_slope()[tone]
                a[:446]=np.floor(a[:446]*.85*(1-share)+share*np.array(color))
                frame=Image.fromarray(a.astype(np.uint8)); frame.info["hud"]={"map":area}
                self.assertEqual(sorted((name,x) for name,x,_,_ in fieldfoes.see(frame)),[("Paras",515),("Paras",684)],(area,tone))

    def test_vespiquen_is_named_and_not_taken_for_a_combee(self):
        import numpy as np
        from forest_look import _slope
        with Image.open(HERE/"atlas/fixture-vespiquen-dawn.png") as f:
            seen=np.asarray(f.convert("RGB"))
        a=np.zeros((608,960,3)); a[:446]=(88,144,0); share=_slope()[0]
        a[:446]=np.floor(a[:446]*.85*(1-share)+share*np.array((255,162,72)))
        a[300:372,180:260]=seen                       # where she stood
        frame=Image.fromarray(a.astype(np.uint8)); frame.info["hud"]={"map":campaign.FOREST}
        self.assertEqual([name for name,_,_ in campaign.sightings(frame)],["Vespiquen"])

    def test_a_meadow_tree_at_dusk_is_no_large_figure(self):
        """2026-12-26 17:58:54: a tree of the Meadow and the Rattata beside it, seen from the edge of the forest."""
        with Image.open(HERE/"atlas/fixture-meadow-edge-dusk.png") as f:
            view=f.convert("RGB")
        view.info["hud"]={"map":campaign.FOREST}
        self.assertEqual(fieldfoes.large(view),[])

    def test_the_first_walk_after_a_fight_gets_one_press_more(self):
        """2026-12-22 to 26: the first press after a fight moved nobody, 179 of 183 single steps."""
        sent=[]
        run=object.__new__(campaign.Campaign)
        run.stage=run.state=None
        with tempfile.TemporaryDirectory() as folder,patch.object(nav.tabs_io,"try_move_tiles",lambda key,n:sent.append(n) or True), \
                patch.object(nav.time,"sleep"),patch.dict(os.environ,PZ_CLIENT="tabs"):
            run.directory=Path(folder)
            for tiles,careful,expected in ((1,False,[2]),(4,False,[5]),(5,False,[1,5]),(1,True,[1])):
                run.event("battle result",result="returned to field")
                sent.clear()
                nav.Nav.move_tiles("Up",tiles,careful)
                self.assertEqual(sent,expected)
                sent.clear()
                nav.Nav.move_tiles("Up",tiles)
                self.assertEqual(sent,[tiles])

    def test_no_press_more_when_the_next_tile_is_not_free(self):
        for free in (True,False):
            player=object.__new__(campaign.RunNav)
            player.last_field_at,player.pos,player.scene,player.first_input_logged=None,(8,65),campaign.FOREST,True
            player.clear=lambda tiles:free and tiles==[(8,67)]
            nav.Nav.first_press_lost=True
            with patch.object(nav.Nav,"step",lambda *_:1):
                player.step("Up",1)
            self.assertEqual(nav.Nav.first_press_lost,free)
        nav.Nav.first_press_lost=False

    def test_large_figure_is_seen_day_and_night_and_kept_away_from(self):
        with Image.open(HERE/"atlas/fixture-forest.png") as f:
            view=f.convert("RGB")
        view.info["hud"]={"map":campaign.FOREST}
        self.assertEqual(fieldfoes.large(view),[])
        a=np.asarray(view).copy(); y,x=np.ogrid[:608,:960]
        a[((x-620)/28)**2+((y-160)/28)**2<1]=(150,60,200)
        for light in (1,.5):
            frame=Image.fromarray(np.rint(a*light).astype(np.uint8)); frame.info["hud"]={"map":campaign.FOREST}
            (name,left,foot),=fieldfoes.large(frame)
            self.assertLess(abs(left-620)+abs(foot-188),8)
            self.assertIn(name,campaign.BOSSES)
            nav=object.__new__(campaign.RunNav)
            nav.frame,nav.sighting_frame,nav.species,nav.pos,nav.scene=frame,None,"Paras",(0,0),campaign.FOREST
            nav.patrol_hazards,nav.avoid_encounters_to_heal,nav.strong={},False,True
            dx,dy=campaign.relative(left,foot)
            self.assertIn((dx,dy),nav.transit_hazards())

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


class CombeeTests(unittest.TestCase):
    def test_a_combee_is_no_boss_and_a_much_larger_one_is(self):
        """2026-12-23 11:16:24: she waited eight seconds for a Vespiquen that was a Combee."""
        from pathlib import Path
        from unittest.mock import patch
        from PIL import Image
        import fieldfoes
        im=Image.open(Path(__file__).resolve().parent/"fixtures/combee.png").convert("RGB")
        im.info["hud"]={"map":"Bug Bite Forest"}
        names=[row[0] for row in fieldfoes.see(im)]
        self.assertIn("Combee",names)
        self.assertNotIn("Vespiquen",names)
        with patch.object(fieldfoes,"LARGEST_COMBEE",60):
            self.assertIn("Vespiquen",[row[0] for row in fieldfoes.see(im)])


if __name__=="__main__":
    unittest.main()
