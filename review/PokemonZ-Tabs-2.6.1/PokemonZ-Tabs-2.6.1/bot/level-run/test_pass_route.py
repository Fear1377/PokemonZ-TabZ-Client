"""North shore checks. No live window or input required."""
import os
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

with patch.object(sys,"argv",["level.py"]):
    import level
import campaign
import tab_train
import world
import world_routing


class ShoreRouteTests(unittest.TestCase):
    def test_roaming_owl_cannot_close_the_pass_entrance(self):
        p=campaign.RunNav("main",lambda *a,**k:None)
        p.scene=campaign.PASS
        p.pos=(15,169)
        p.species=None
        p.known_sightings=lambda:[("Hoothoot",464,213)]
        self.assertEqual(p.transit_occupants(),{(13,170)})
        self.assertEqual(p.transit_hazards(),{(13,170)})
        path=world_routing.route(p.pos,(-40,225),occupied=p.transit_occupants(),
                                 verified_origin=True,hazards=p.transit_hazards())
        self.assertTrue(path)
        self.assertNotIn((13,170),path)
        p.species="Pidgey"
        self.assertIn((14,169),p.transit_hazards())
        p.species=None
        p.known_sightings=lambda:[("Pidgeotto",464,213)]
        self.assertIn((14,169),p.transit_hazards())

    def test_plan_and_world_endpoint(self):
        _,_,_,mode,options=tab_train.parse_options(
            ["1","2","--mode","level","--one-fight","--area","north-shore"],{})
        self.assertEqual(mode,"level")
        self.assertEqual(options[options.index("--area")+1],"north-shore")
        trail=world_routing.route((14,171),level.NORTH_EDGE,verified_origin=True)
        self.assertEqual(trail[-1],level.NORTH_EDGE)
        self.assertTrue(all(world.area(t)=="Plains2" for t in trail))
        self.assertEqual(world.area(level.NORTH_SHORE),"Beach")
        self.assertEqual(world_routing.movement_run([level.NORTH_EDGE,level.NORTH_SHORE],1),("Down",1))

    def run_route(self,events,*,landing=None,result="won",hp=1):
        position=(14,171)
        path=Mock(pos=position,scene=campaign.PASS)
        def fix(expected,field,post_battle):
            path.scene=field.info["hud"]["map"]
        path.fix.side_effect=fix
        def follow(runner,goal,*args,**kwargs):
            self.assertFalse(runner.allow_ordinary_encounter)
            self.assertEqual(goal,level.NORTH_EDGE)
            if events and events[0]=="battle":
                runner.pos=(-20,234)
                raise campaign.nav.Battle()
            runner.pos=goal
            return True
        def step(key,count):
            self.assertEqual((key,count),("Down",1))
            path.pos=landing or level.NORTH_SHORE
        path.step.side_effect=step
        def frame():
            event=events.pop(0)
            return SimpleNamespace(info={"hud":{"map":event}})
        with (patch.dict(os.environ,PZ_TABS_INFO="test"),patch.object(level,"STOP") as stop,
              patch.object(level,"log"),patch.object(level,"fight",return_value={"result":result,"hp":hp}) as fight,
              patch.object(level.fast_io,"snap",side_effect=frame),
              patch.object(level.play,"roster",side_effect=lambda f:f.info["hud"]["map"]=="battle"),
              patch.object(level.level_badge,"read",return_value={"level":30}),
              patch.object(campaign,"RunNav",return_value=path),
              patch.object(world_routing,"follow",side_effect=follow)):
            stop.exists.return_value=False
            code=level.walk_north_shore()
        return code,path,fight

    def test_verified_arrival_after_incidental_battle(self):
        code,path,fight=self.run_route([campaign.PASS,"battle",campaign.PASS,campaign.PASS,campaign.KOVE])
        self.assertEqual(code,0)
        fight.assert_called_once()
        path.step.assert_called_once_with("Down",1)
        self.assertEqual(path.fix.call_args_list[1].args[0],((-20,234),))

    def test_southern_kove_cannot_trigger_arrival(self):
        code,path,fight=self.run_route([campaign.KOVE])
        self.assertEqual(code,level.EXIT_NEEDS_PLAYER)
        path.step.assert_not_called()
        fight.assert_not_called()

    def test_wrong_landing_cannot_trigger_arrival(self):
        code,_,fight=self.run_route([campaign.PASS,campaign.PASS,campaign.KOVE],landing=(-31,-42))
        self.assertEqual(code,level.EXIT_NEEDS_PLAYER)
        fight.assert_not_called()

    def test_low_health_pauses_before_walking_into_another_fight(self):
        code,path,_=self.run_route([campaign.PASS,"battle"],hp=.65)
        self.assertEqual(code,level.EXIT_NEEDS_PLAYER)
        path.step.assert_not_called()

    def test_defeat_returns_control(self):
        code,path,_=self.run_route([campaign.PASS,"battle"],result="lost")
        self.assertEqual(code,level.EXIT_NEEDS_PLAYER)
        path.step.assert_not_called()
