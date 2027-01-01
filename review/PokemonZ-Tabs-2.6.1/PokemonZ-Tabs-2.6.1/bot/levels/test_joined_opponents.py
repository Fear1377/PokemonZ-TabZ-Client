"""Creatures standing so close that their pictures touch. No live client or input."""
from pathlib import Path
import os
import sys
import unittest

import numpy as np
from PIL import Image

LEVELS=Path(__file__).resolve().parent
sys.path[:0]=[str(LEVELS),str(LEVELS.parent/'level-run')]
os.environ['PZ_CLIENT']='tabs'
import any_vision
import campaign_battle as battle
import rare_look
from lighting import daylight


def targets(name,place='Raging Caelum'):
    with Image.open(LEVELS/'fixtures'/f'{name}.png') as image:
        frame=image.convert('RGB')
    frame.info['hud']={'combatProfile':True,'map':place,'playerPartyIndex':0}
    clean=daylight(frame)
    seen=rare_look.look(any_vision.Watch(None),clean,battle.CASTER) or []
    seen=[q for q in battle.recover_hovering_foes(clean,seen) if battle.body_fits(clean,q)]
    return set(battle.adaptive_foes(seen,clean))


class JoinedOpponents(unittest.TestCase):
    def test_two_opponents_in_one_shape_are_both_targets(self):
        self.assertEqual(targets('joined-ally'),{(0,-1),(-1,-2)})
        self.assertEqual(targets('joined-main'),{(2,0),(1,-1)})

    def test_opponent_touching_a_teammate_is_the_only_target(self):
        self.assertEqual(targets('joined-friend'),{(0,-1)})

    def test_partner_with_a_damage_bubble_is_not_the_opponent(self):
        self.assertEqual(targets('partner-bubble'),{(-1,1)})
        self.assertEqual(targets('partner-beside'),{(-1,0),(0,-1)})
        self.assertEqual(targets('main-on-ripple'),{(0,-1)})

    def test_the_foot_of_a_tree_does_not_hide_the_opponent_beside_it(self):
        self.assertEqual(targets('chansey-beside-tree','Happy Forest'),{(0,-4)})      # 2026-12-31, 04:11:55

    def test_damage_number_is_never_cut_off_as_a_body(self):
        self.assertEqual(targets('joined-number'),{(0,-1)})            # the opponent beside the 13, and not the number

    def test_one_large_creature_is_not_cut(self):
        y,x=np.mgrid[0:70,0:60]
        self.assertIsNone(rare_look.cut_joined(((x-30)/29.)**2+((y-35)/34.)**2<=1))
        self.assertIsNone(rare_look.cut_joined(((x-15)/14.)**2+((y-35)/34.)**2<=1))


class LargeOpponent(unittest.TestCase):
    """No fight with one is recorded yet, so its map sprite stands in a real arena."""
    def setUp(self):
        import rainbow_lodge
        self.lodge=rainbow_lodge
        with Image.open(LEVELS/'fixtures'/'boss-gyarados-map.png') as image:
            self.map=image.convert('RGB')

    def fight(self,u,v):
        body=np.asarray(self.lodge.bright(self.map).convert('RGB'))[240:316,315:393]
        shown=np.ones(body.shape[:2],bool)
        for color,reach in (((136,224,160),3),((104,192,168),3),((72,160,144),6)):
            shown&=np.abs(body.astype(int)-color).max(axis=2)>reach
        labels,_=rare_look.ndimage.label(shown)
        yy,xx=np.nonzero(labels==np.argmax(np.bincount(labels.ravel())[1:])+1)
        with Image.open(LEVELS/'fixtures'/'joined-friend.png') as image:
            board=np.asarray(image.convert('RGB')).copy()
        board[205:240,490:525]=board[240:275,492:525]=(136,224,160)     # only the active battler stays
        left,top=476+32*(u-v)-(xx.min()+xx.max())//2,250+16*(u+v)-yy.max()
        board[yy+top,xx+left]=body[yy,xx]
        frame=Image.fromarray(board)
        frame.info['hud']={'combatProfile':True,'map':'Raging Caelum','playerPartyIndex':0}
        return daylight(frame)

    def test_boss_is_one_target_on_its_own_tile(self):
        for tile in ((3,-1),(0,3),(1,0),(0,1),(-1,0),(0,-1),(1,1)):
            with self.subTest(tile=tile):
                frame=self.fight(*tile)
                seen=rare_look.look(any_vision.Watch(None),frame,battle.CASTER) or []
                self.assertEqual(set(battle.adaptive_foes([q for q in seen if battle.body_fits(frame,q)],frame)),{tile})

    def test_partner_fights_on_after_the_player_fainted(self):
        with Image.open(LEVELS/'fixtures'/'boss-partner-alone.png') as image:
            frame=image.convert('RGB')
        frame.info['hud']={'combatProfile':True,'map':'Raging Caelum','hp':0,'playerSpecies':'Roselia','playerRosterMissing':True}
        clean=daylight(frame)
        for panel,owner in ((True,'ally'),(False,None)):
            clean.info['hud'].update(frame.info['hud'])
            self.assertEqual(battle.turn_owner(clean,panel=panel),owner)
        clean.info['hud']['hp']=30                       # still standing: the picture is only incomplete
        self.assertIsNone(battle.turn_owner(clean,panel=True))
        seen=rare_look.look(any_vision.Watch(None),clean,battle.CASTER) or []
        self.assertEqual(len(battle.adaptive_foes([q for q in seen if battle.body_fits(clean,q)],clean)),1)

    def test_boss_is_found_on_the_map(self):
        self.assertEqual(self.lodge.spot(self.map,'Gyarados'),[(0,-4)])


if __name__=='__main__':
    unittest.main()
