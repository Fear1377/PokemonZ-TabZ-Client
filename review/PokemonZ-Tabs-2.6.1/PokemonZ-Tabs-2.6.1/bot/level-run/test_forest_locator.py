"""Offline navigation checks for a night-time canopy hiding the player."""
from pathlib import Path
from unittest.mock import patch
import os
import unittest
os.environ['PZ_CLIENT']='tabs'
from PIL import Image
import campaign
import forest_locator
import world
import world_routing as routes

HERE=Path(__file__).resolve().parent


def field():
    frame=Image.new('RGB',(960,608))
    with Image.open(HERE/'atlas/fixture-forest-trees.png') as fixture:
        frame.paste(fixture,(48,24))
    frame.info['hud']={'map':campaign.FOREST}
    return frame


class TreeNavigation(unittest.TestCase):
    def test_world_reference(self):
        data=(HERE.parents[3]/'World (1).dmm').read_text(encoding='utf8',errors='replace')
        self.assertEqual(forest_locator.extract_trees(data),
                         [tuple(p) for p in forest_locator.json.loads(forest_locator.SOURCE.read_text())])

    def test_localize_and_plan_around_tree(self):
        frame=field()
        player=campaign.RunNav('main',lambda *a,**kw:None)
        with patch.object(player,'rawlook',return_value=frame.copy()) as fresh:
            self.assertTrue(player.fix(field=frame))
            fresh.assert_called_once()
        self.assertEqual(player.pos,(12,98))
        self.assertEqual(player.run_cap(),1)
        self.assertIsNone(player.route_hint((12,97),'Right',(13,97)))
        goal=min(world.spawners('BlueNestPass')['BlueNestPass'],key=lambda t:campaign.distance(t,player.pos))
        path=routes.route(player.pos,goal,near=1)
        self.assertEqual(path[1],(12,99))
        self.assertTrue(all(routes.state(t) in (1,4) for t in path))
        alternate=routes.route(player.pos,goal,near=1,blocked=[(player.pos,'Up')])
        self.assertNotEqual(alternate[1],path[1])

    def test_night_scrolling_and_stationary_frames(self):
        frame=field()
        player=campaign.RunNav('main',lambda *a,**kw:None)
        player.scene=campaign.FOREST
        for offset,expected in [((-30,15),(0,1)),((-34,17),(0,1)),((0,0),(0,0))]:
            after=Image.new('RGB',frame.size)
            after.paste(frame,offset)
            move,score=player.shift(frame,after,[(0,0),(0,1)])
            self.assertEqual(move,expected)
            self.assertGreater(score,.85)

    def test_two_map_fixes_confirm_a_low_contrast_step(self):
        frame=field()
        player=campaign.RunNav('main',lambda *a,**kw:None)
        player.commit(frame,(12,97))
        with patch.object(player,'move_tiles') as move, patch.object(player,'shift',return_value=((0,0),.4)), \
                patch.object(player,'rawlook',return_value=frame), patch.object(player,'forest_match',wraps=player.forest_match) as locate:
            self.assertEqual(player.step('Up'),1)
            self.assertEqual(player.pos,(12,98))
            self.assertEqual(locate.call_count,2)
            move.assert_called_once_with('Up',1)

    def test_blocked_step_changes_direction(self):
        frame=field()
        player=campaign.RunNav('main',lambda *a,**kw:None)
        player.commit(frame,(12,98))
        calls=[]
        def step(key,count):
            calls.append((key,count))
            if len(calls)>1:
                x,y=routes.STEPS[key]
                player.pos=(player.pos[0]+x,player.pos[1]+y)
        with patch.object(player,'step',side_effect=step),patch.object(player,'transit_occupants',return_value=set()),patch.object(player,'transit_hazards',return_value=set()):
            self.assertTrue(routes.follow(player,(12,100),0,2,until=lambda p:len(calls)>=2))
        self.assertEqual(calls[0],('Up',1))
        self.assertNotEqual(calls[1][0],'Up')
        self.assertEqual(calls[1][1],1)

    def test_crossing_and_invalid_frames(self):
        ref=campaign.RunNav('main',lambda *a,**kw:None).crossing_reference
        ref.info['hud']={'map':campaign.FOREST}
        self.assertEqual(forest_locator.locate(ref)[1],(23,99))
        im=field()
        im.info['hud']['map']=campaign.MEADOW
        self.assertIsNone(forest_locator.locate(im))
        im=Image.new('RGB',(960,608),(44,72,0))
        im.info['hud']={'map':campaign.FOREST}
        self.assertIsNone(forest_locator.locate(im))
