"""2026-12-23, Happy Forest: two turns lost with the only opponent, a Scyther, in plain sight."""
import os
from pathlib import Path
from types import SimpleNamespace
import sys
import time
import unittest
from unittest.mock import Mock,patch

import numpy as np
from PIL import Image

L=Path(__file__).resolve().parent
sys.path[:0]=[str(L),str(L.parent/'level-run')]
os.environ["PZ_CLIENT"]="tabs"
import any_vision
import campaign_battle as battle
import rare_look
from lighting import daylight
from see_through import Behind

TREE=(409,212)


def picture(name,log=()):
    with Image.open(L/"fixtures"/(name+".png")) as image:
        frame=image.convert("RGB")
    frame.info.update(captured=time.monotonic(),hud=dict(map="Happy Forest",playerPartyIndex=0,combatProfile=True,log=list(log)))
    light=daylight(frame)
    light.info["hud"]=frame.info["hud"]
    return light


def opponents(frame):
    return battle.adaptive_foes(rare_look.look(any_vision.Watch(None),frame,battle.CASTER) or (),frame)


class KnownOpponents(unittest.TestCase):
    def setUp(self):
        for part in (patch.object(battle.play,"TABS",True),):
            part.start();self.addCleanup(part.stop)

    def test_on_a_bed_of_flowers(self):
        self.assertEqual(set(opponents(picture("scyther-on-flowers"))),{(-2,0)})

    def test_stays_known_until_an_opponent_acts(self):
        first=("Ally Paras used Leech Seed","Wild Scyther used Wing Attack")
        frame=picture("scyther-on-flowers",(*first,"Player used Petal Dance"))
        foe=opponents(frame)[-2,0]
        emit=SimpleNamespace(began=time.monotonic(),guess=None)
        tracked={1:dict(tile=(0,3),seen=emit.began-5,foe=foe,log=first)}
        recall=lambda image,here=(2,3):battle.remembered_foes(image,{},tracked,(),emit,(16,"ally"),here,1)
        self.assertEqual(set(recall(frame)),{(-2,0)})
        self.assertNotIn("remembered",recall(frame)[-2,0])          # the usual check before the click
        self.assertEqual(recall(frame,(3,3)),{})                    # nobody of that kind stands there
        self.assertEqual(recall(picture("scyther-on-flowers",(*first,"Wild Scyther used Leer"))),{})
        tracked[1]["log"]=None
        self.assertEqual(recall(frame),{})

    def test_found_behind_a_tree_and_the_look_ends_there(self):
        solid,opened=picture("scyther-behind-tree"),picture("scyther-behind-tree-open")
        self.assertEqual(opponents(solid),{})
        at=[None];hovered=[]
        def hover(x,y):
            at[0]=(x,y)
            if y==TREE[1]:hovered.append((x,y))
        def snap():
            frame=(opened if at[0]==TREE else solid)
            copy=frame.copy();copy.info.update(frame.info)
            return copy
        behind=Behind(snap,hover)
        emit=Mock(began=time.monotonic()-1,guess=None)
        memory=dict(foes={1:dict(tile=(0,7),seen=0,foe={},log=None)},nid=1)
        found=lambda frame:battle.note_found(frame,{t:q for t,q in opponents(frame).items() if t!=(-1,0)},{},memory,(2,5),1,emit)
        self.assertEqual(behind.look([TREE,(537,138),(569,282)],found=found),(1,1))
        self.assertEqual(len(behind.log),1)
        self.assertEqual(memory["foes"][1]["tile"],(0,5))
        self.assertEqual(len(memory["foes"]),1)
        at[0]=None
        covered=battle.remembered_foes(snap(),{},memory["foes"],(),emit,(5,"me"),(2,5),1)
        self.assertEqual(set(covered),{(-2,0)})

    def test_nobody_is_found_outside_the_arena(self):
        """2026-12-31 04:11:35: Chansey "found behind a tree" at (-1,0), a half open crown. She stood in plain view."""
        frame=picture("scyther-behind-tree-open")
        emit=Mock(began=time.monotonic()-1,guess=None)
        memory=dict(foes={1:dict(tile=(2,2),seen=0,foe={},log=None)},nid=1)
        self.assertFalse(battle.note_found(frame,{(-3,-6):{}},{},memory,(2,6),1,emit,8))
        self.assertEqual(memory["foes"][1]["tile"],(2,2))
        self.assertTrue(battle.note_found(frame,{(0,-6):{}},{},memory,(2,6),1,emit,8))
        self.assertEqual(memory["foes"][1]["tile"],(2,0))


if __name__=="__main__":
    unittest.main()
