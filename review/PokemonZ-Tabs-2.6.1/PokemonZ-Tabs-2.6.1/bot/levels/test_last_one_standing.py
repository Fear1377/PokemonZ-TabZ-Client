"""One of ours falls while the other's bar is too short to show a color. On 2026-12-31 at 11:59:04 Golem had 1 of 60 left, and
Roselia's turn passed because Parasect's defeat was taken for hers."""
from pathlib import Path
import sys
import unittest

from PIL import Image,ImageDraw

sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"level-run"))
from combat_identity import PlayerIdentity
from precise_hit import gauges

BEFORE=["Ally Paras used LeechLife","Boss Golem used Stone Edge","It's super effective!"]
FELL=[*BEFORE,"1","Boss Golem defeated Ally Paras"]
GREEN=(173,239,74)


def picture(name):
    with Image.open(Path(__file__).resolve().parent/"fixtures"/name) as im:
        return im.convert("RGB")


class LastOne(unittest.TestCase):
    def setUp(self):
        self.identity=PlayerIdentity("offline")
        self.both,self.one=picture("golem-both-of-ours.png"),picture("golem-her-last-turn.png")
        first=self.both.copy()                              # earlier in the fight her bar still showed its color
        ImageDraw.Draw(first).rectangle((868,139,882,142),fill=GREEN)
        self.first=first

    def read(self,picture,at,log,hp=2):
        frame=picture.copy()
        frame.info.update(captured=at,game_window_active=True,hud=dict(map="Gravel Mountain",log=log,hp=hp,pp=6,mp=3,level=58))
        self.identity.observe_bars(frame,frame.info["hud"])
        return [side for side,_,_ in gauges(frame)]

    def test_her_turn_comes_when_the_partner_has_fallen(self):
        self.read(self.first,1,BEFORE,hp=60)
        self.assertEqual(self.read(self.both,5,BEFORE),["red","green","green"])
        for at in (6,6.5,7,9,14,30):
            self.assertEqual(self.read(self.one,at,FELL),["red","green"],at)

    def test_she_is_down_when_her_health_is_gone(self):
        self.read(self.first,1,BEFORE,hp=60)
        self.read(self.both,5,BEFORE)
        self.assertEqual(self.read(self.one,6,[*BEFORE,"Boss Golem defeated Tester"],hp=0),["red"])
        self.assertEqual(self.read(self.one,9,[*BEFORE,"Boss Golem defeated Tester"],hp=0),["red"])

    def test_the_partner_goes_on_with_an_empty_bar_after_she_fell(self):
        from hashlib import blake2s
        import numpy as np
        face=lambda im,row:blake2s(np.asarray(im.crop((837,100+32*row,858,120+32*row))).tobytes()).hexdigest()
        self.identity.roles={face(self.both,2):"me",face(self.both,1):"ally"}       # here the one with the empty bar is the partner
        self.read(self.first,1,BEFORE,hp=60)
        self.read(self.both,5,BEFORE,hp=20)
        for at in (6,8,12):
            self.assertEqual(self.read(self.one,at,[*BEFORE,"Boss Golem defeated Tester"],hp=0),["red","green"],at)


if __name__=="__main__":
    unittest.main()
