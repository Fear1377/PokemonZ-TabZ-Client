"""Gravel Mountain, 2026-12-31: holes in the ground that passed for opponents, and two Kangaskhan that passed for one."""
import sys
import unittest
from pathlib import Path

from PIL import Image

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"level-run")]
import any_vision
import campaign_battle as battle
import rare_look
from battle_roles import hostile_appearance


def board(name):
    with Image.open(Path(__file__).resolve().parent/"fixtures"/f"{name}.png") as im:
        frame=im.convert("RGB")
    frame.info.update(game_window_active=True,captured=1.,hud=dict(map="Gravel Mountain",log=["Wild Munchlax used Tackle"],hp=60,pp=6,mp=3))
    return frame


def foes(frame):
    return battle.adaptive_foes(rare_look.look(any_vision.Watch(None),frame,battle.CASTER) or [],frame)


class Mountain(unittest.TestCase):
    def test_a_hole_on_a_blue_tile_is_nobody(self):
        """12:47:00 and 12:47:20: Munchlax beside Roselia did not count, because the hole looked like a second one."""
        frame=board("mountain-hole-blue")
        self.assertEqual(set(foes(frame)),{(-1,0)})

    def test_blue_paint_is_no_proof_of_an_opponent(self):
        """The tile he was picked on turned red when the card opened, and the attack was withheld."""
        frame=board("mountain-hole-blue")
        foe=foes(frame)[-1,0]
        self.assertTrue(foe.get("lone"))
        self.assertTrue(hostile_appearance(frame,foe))
        empty=dict(foe,du=1,dv=1,x=480,y=275)
        empty.pop("lone")
        self.assertFalse(hostile_appearance(frame,empty))

    def test_two_large_ones_close_together_are_two(self):
        self.assertEqual(set(foes(board("mountain-twins-side"))),{(-2,0),(-2,-1),(-3,-3)})
        self.assertEqual(set(foes(board("mountain-twins-behind"))),{(-1,0),(-2,-1),(-1,1)})

    def test_a_single_large_one_is_not_cut(self):
        from unittest.mock import patch
        frame=board("mountain-twins-side")
        import precise_hit
        gauges=precise_hit.gauges
        def without_the_twin(im):
            rows,reds=[],0
            for row in gauges(im):
                reds+=row[0]=="red"
                if reds!=1 or row[0]!="red":
                    rows.append(row)
            return rows
        with patch.object(precise_hit,"gauges",without_the_twin):
            self.assertEqual(sum(bool(q.get("large")) for q in rare_look.look(any_vision.Watch(None),frame,battle.CASTER)),1)


if __name__=="__main__":
    unittest.main()
