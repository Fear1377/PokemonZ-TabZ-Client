"""Offline camera and spawn matching using the shipped atlas."""
import os
import unittest
from unittest.mock import patch

os.environ["PZ_CLIENT"]="tabs"
import numpy as np
from PIL import Image
import nav
import karp_vision
import world_routing as routes
import forest_locator
from types import SimpleNamespace


class LocationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.actor=nav.Nav("main",persist=False)

    def frame(self,tile):
        actor=self.actor
        x,y=nav.px(*tile)
        x+=actor.org[0]-480
        y+=actor.org[1]-256
        return Image.fromarray(actor.canvas[y:y+608,x:x+960].copy())

    def test_spawn_healer_and_teleporter_shortlist_does_not_reset_position(self):
        actor=self.actor
        old=actor.pos
        with patch.object(actor,"scene","Tiny Pueblo",create=True):
            for tile in ((3,-2),(0,0),(0,-1),(3,2),(15,-1),(-5,1)):
                with self.subTest(tile=tile):
                    pic=actor.field_picture(self.frame(tile))
                    hits=actor.town_match(pic)
                    self.assertTrue(hits)
                    self.assertEqual(hits[0][1],tile)
                    self.assertGreaterEqual(hits[0][0],.83)
                    self.assertEqual(actor.pos,old)

    def test_non_town_scene_and_unrecognizable_frame_cannot_select_a_spawn(self):
        actor=self.actor
        pic=actor.field_picture(self.frame((3,-2)))
        with patch.object(actor,"scene","Bug Bite Forest",create=True):
            self.assertFalse(actor.town_match(pic))
        blank=actor.field_picture(Image.new("RGB",(960,608)))
        self.assertFalse(actor.town_match(blank))

    def test_conflicting_anchor_evidence_requires_full_search(self):
        actor=self.actor
        old=actor.pos
        with patch.object(actor,"locate",side_effect=lambda *a:[(.94,actor.pos)]):
            self.assertFalse(actor.town_match(object()))
            self.assertEqual(actor.pos,old)

    def test_restart_matches_surveyed_tiles_after_battle_and_preserves_anchor(self):
        old=self.actor.pos
        for tile in ((3,-2),(5,37),(8,65),(8,81),(12,98),(14,174)):
            with self.subTest(tile=tile):
                picture=self.actor.field_picture(self.frame(tile))
                self.assertEqual(self.actor.survey_match(picture)[0][1],tile)
                self.assertEqual(self.actor.pos,old)
        blank=self.actor.field_picture(Image.new("RGB",(960,608)))
        self.assertFalse(self.actor.survey_match(blank))

    def test_cached_canopy_correlation_matches_full_convolution(self):
        from scipy.signal import fftconvolve
        mask,tiles,xs,ys,norm=forest_locator.canopy_map()
        sample=np.random.default_rng(1377).random((88,196),dtype=np.float32)
        sample-=sample.mean()
        expected=fftconvolve(mask,sample[::-1,::-1],mode="valid")[ys,xs]/(norm*np.sqrt((sample**2).sum()))
        np.testing.assert_allclose(forest_locator.canopy_scores(sample),expected,rtol=1e-4,atol=2e-6)
        np.testing.assert_allclose(forest_locator.canopy_scores(sample),expected,rtol=1e-4,atol=2e-6)

    def test_displacement_scores_match_full_pixel_comparison(self):
        actor=self.actor
        frame=self.frame((4,24))
        later=self.frame((4,25))
        p,q=[np.asarray(im.convert("L").crop(nav.VIEW),dtype=np.int16) for im in (frame,later)]
        mid=np.median(p)
        left,right=p[:-16,32:],q[16:,:-32]
        mask=(np.abs(left-mid)>14)|(np.abs(right-mid)>14)
        expected=(np.abs(left-right)<10)[mask].mean()
        step,score=actor.shift(frame,later,[(0,i) for i in range(6)])
        self.assertEqual(step,(0,1))
        self.assertAlmostEqual(score,expected)

    def test_fast_step_requires_fresh_unique_translated_terrain(self):
        actor=self.actor
        origin=(0,0)
        initial=self.frame(origin)
        after=self.frame((1,0))
        for im in (initial,after):
            im.info["hud"]={"map":"Tiny Pueblo"}
        with (patch.object(actor,"scene","Tiny Pueblo",create=True),
              patch.object(actor,"pos",origin),patch.object(actor,"raw",initial,create=True),
              patch.object(actor,"frame",initial),patch.object(actor,"move_tiles"),
              patch.object(actor,"paint"),patch.object(actor,"rawlook",side_effect=[initial,after]) as read,
              patch.object(nav,"nav_day",side_effect=lambda im:im)):
            self.assertEqual(actor.step("Right",1),1)
            self.assertEqual(actor.pos,(1,0))
            self.assertEqual(read.call_count,2)

    def test_repeating_terrain_requires_confirmation(self):
        im=Image.fromarray(np.tile(np.array([[0,255]],dtype=np.uint8),(608,480))).convert("RGB")
        self.actor.shift(im,im,[(0,0),(1,0),(2,0)])
        self.assertFalse(self.actor._strong_shift)

    def test_forest_straight_runs_stop_before_each_risk_or_missing_survey(self):
        path=[(8,y) for y in range(68,75)]
        actor=SimpleNamespace(verified_frames=1,free=set(path),wall={})
        def stride(occupied=(),hazards=(),blocked=(),observed=()):
            return routes.forest_stride(actor,path,occupied,hazards,blocked,observed)
        self.assertEqual(stride(),4)
        self.assertEqual(stride(occupied={(9,70)}),1)
        self.assertEqual(stride(hazards={(8,71)}),2)
        self.assertEqual(stride(blocked={((8,70),"Up")}),2)
        self.assertEqual(stride(observed={(8,72)}),3)
        actor.free.remove((8,71))
        self.assertEqual(stride(),2)
        actor.survey_only=True
        self.assertEqual(stride(),1)

    def test_walking_signatures_match_full_detector_in_day_and_tint(self):
        from lighting import normalize
        with Image.open(nav.B/"atlas/fixture-meadow.png") as src:
            day=src.convert("RGB")
        dark=Image.fromarray((np.asarray(day).astype(np.uint16)*3//4).astype(np.uint8))
        for im in (day,dark,normalize(day),normalize(dark)):
            result=karp_vision.field_read(im,"Mellow Meadow")
            full=karp_vision.read(im)
            self.assertEqual(result["rats"],full["rats"])
            self.assertEqual(result["wild"],[p for p in full["wild"] if p["kind"] in ("meadow_gold","meadow_brown","bidoof")])
            coast=karp_vision.field_read(im,"Karp Kove")
            self.assertEqual(coast["wild"],[p for p in full["wild"] if p["kind"] in ("magikarp","feebas")])


if __name__=="__main__":
    unittest.main()
