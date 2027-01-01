"""Onix on Gravel Mountain, 2026-12-31 from 19:32:21: three tiles wide, gray like the wall, and seen as nobody or by its horn."""
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from PIL import Image

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"level-run")]
import any_vision
import campaign_battle as battle
import live_scene
import onix
import rare_look
import tabs_io
from battle_roles import hostile_appearance, tree_canopy


def board(name,**hud):
    with Image.open(Path(__file__).resolve().parent/"fixtures"/f"{name}.png") as im:
        frame=im.convert("RGB")
    frame.info.update(game_window_active=True,captured=1.,
                      hud=dict(map="Gravel Mountain",log=[],hp=60,pp=6,mp=3,playerPartyIndex=0,playerSpecies="Roselia",**hud))
    return frame


def foes(frame):
    return battle.adaptive_foes(rare_look.look(any_vision.Watch(None),frame,battle.CASTER) or [],frame)


class Onix(unittest.TestCase):
    def setUp(self):
        self.addCleanup(live_scene.PLACES.clear)
        live_scene.PLACES.clear()

    def test_it_counts_once_and_on_the_tile_it_stands_on(self):
        for name,tile in (("onix-beside-roselia-aim",(1,0)),("onix-beside-parasect-aim",(1,0)),("onix-hides-both",(1,1)),
                          ("onix-horn-over-parasect",(1,1)),("onix-far",(-1,-4))):
            with self.subTest(name=name):
                frame=board(name)
                found=foes(frame)
                self.assertEqual(set(found),{tile})
                self.assertTrue(hostile_appearance(frame,found[tile]))
                self.assertFalse(hostile_appearance(frame,dict(found[tile],du=tile[0]-1)))

    def test_its_lit_tile_is_offered_for_an_attack(self):
        for name in ("onix-beside-roselia-aim","onix-beside-parasect-aim"):
            with self.subTest(name=name):
                frame=board(name)
                view=battle.adaptive_view(SimpleNamespace(floor=None),foes(frame),lambda *a,**k:None,lambda q:0,snap=lambda:frame)
                view.friendly_tiles=set()
                self.assertIn((1,0),{(p["u"],p["v"]) for p in view.footprint(frame,(480,256))["aim"]})

    def test_whoever_it_hides_is_known_by_the_tile(self):
        """19:36:13: both of ours behind it. Nobody was to be seen in the middle, and Roselia's turns ran out."""
        frame=board("onix-hides-both")
        self.assertTrue(tree_canopy(frame))
        with patch.object(tabs_io,"ally_ready",return_value=False):
            self.assertIsNone(battle.turn_owner(frame))
            live_scene.PLACES.update(me=(1,1),ally=(1,2))
            self.assertEqual(battle.turn_owner(frame),"me")
        self.assertFalse(tree_canopy(board("onix-far")))

    def test_a_board_without_one_has_none(self):
        for name in ("mountain-twins-side","mountain-hole-blue"):
            self.assertEqual(onix.find(board(name)),[])


class Walks(unittest.TestCase):
    def setUp(self):
        self.addCleanup(live_scene.PLACES.clear)
        live_scene.PLACES.clear()

    def walk(self,frames,owners):
        """Roselia presses an arrow key on the first picture and sees the others."""
        frames=iter(frames); last=[None]
        def snap():
            last[0]=next(frames,last[0])
            return last[0]
        owner=iter(owners); who=[None]
        def turn_owner(frame,*rest):
            who[0]=next(owner,who[0])
            return who[0]
        with patch.object(battle,"turn_owner",turn_owner),patch.object(battle.fast_io,"press",create=True),\
                patch.dict(battle._ally,own=live_scene.PLACES):
            view=battle.adaptive_view(SimpleNamespace(floor=None),{},lambda *a,**k:None,lambda q:0,snap=snap,actor="me")
            view.press=lambda name:None
            view.subject=lambda frame:"me"
            steps=iter((3,))
            view.mp=lambda frame:next(steps,2)
            return view.key_step(None,"Up",3)

    def test_the_tile_after_the_last_steps_is_written_down(self):
        """19:32:36: Roselia's last steps led behind it, her old tile stayed known, and Parasect's Giga Drain went to the new one."""
        start=board("onix-beside-roselia-aim")
        live_scene.PLACES.update(me=live_scene.center_place(start))
        self.assertEqual(live_scene.PLACES["me"],(1,1))
        with patch.object(battle,"analyse",lambda *a,**k:dict(aim=[],movement=[])),patch.object(battle,"own_tile_lit",lambda *a:False):
            after,moved=self.walk([start],["me","me",None,"ally"])
        self.assertTrue(moved)
        self.assertEqual(live_scene.PLACES["me"],(1,0))


if __name__=="__main__":
    unittest.main()
