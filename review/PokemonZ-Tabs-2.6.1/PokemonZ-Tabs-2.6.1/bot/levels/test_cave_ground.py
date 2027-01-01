"""The first fight in Glimmering Cave, 2026-12-24 from 11:36: walls as black as the board's border, and two kinds of ground."""
import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

os.environ['PZ_CLIENT']='tabs'
LEVELS=Path(__file__).resolve().parent
sys.path[:0]=[str(LEVELS),str(LEVELS.parent/'level-run')]
import numpy as np
import any_vision
import campaign_battle as battle
import rare_look
import tabs_io
from battle_roles import hostile_appearance
from combat_identity import PlayerIdentity
from live_scene import binding
from move_footprint import analyse
from PIL import Image
from precise_hit import gauges, grid_origin


def board(name,**hud):
    with Image.open(LEVELS/'fixtures'/f'{name}.png') as image:
        frame=image.convert('RGB')
    frame.info.update(captured=1.,game_window_active=True,hud={'combatProfile':True,'map':'Glimmering Cave',**hud})
    return frame


def targets(frame):
    watch=any_vision.Watch()
    foes=battle.adaptive_foes([dict(q,rare=True) for q in rare_look.look(watch,frame,battle.CASTER) or ()],frame)
    return watch,{tile for tile,foe in foes.items() if hostile_appearance(frame,foe)}


class CaveGround(unittest.TestCase):
    def setUp(self):
        any_vision._LAST.clear()

    def test_a_pure_black_outline_is_an_outline(self):
        """12:57:41: Roselia had 6 PP and a Meditite in reach, and Mega Drain was held back because nobody was found there."""
        frame=board('cave-meditite',playerPartyIndex=0,turnRole='me')
        self.assertIn((3,-1),targets(frame)[1])

    def test_a_crystal_is_nobody(self):
        """12:33:43: two Mega Drains went to the crystal beside Roselia while Cleffa stood behind Parasect."""
        found={(q['du'],q['dv']) for q in rare_look.look(any_vision.Watch(),board('cave-crystal-in-range',playerPartyIndex=0),battle.CASTER)}
        self.assertNotIn((0,1),found)
        self.assertLessEqual({(1,-2),(4,-2)},found)

    def test_the_board_is_found_between_black_walls(self):
        for name,corner,foes in (('cave-partner-turn',(480,16),{(1,-4),(-4,-4),(0,-5)}),
                                 ('cave-own-turn',(576,96),{(5,-3),(0,-3),(4,-4)})):
            with self.subTest(name):
                frame=board(name,playerPartyIndex=0,turnRole='ally' if 'partner' in name else 'me')
                x,y,sure,size=any_vision.arena(np.asarray(frame))
                self.assertEqual((x,y,size),(*corner,10))
                self.assertGreater(sure,.8)
                self.assertEqual(any_vision.arena(np.asarray(frame),(10,))[:2],corner)      # the quick look
                self.assertEqual(targets(frame)[1],foes)

    def test_a_board_that_moved_a_pixel_is_measured_again(self):
        frame=board('cave-own-turn')
        any_vision.arena(np.asarray(frame))
        moved=frame.transform(frame.size,Image.Transform.AFFINE,(1,0,-1,0,1,0))
        self.assertEqual(any_vision.arena(np.asarray(moved),(10,))[:2],(577,96))

    def test_black_alone_is_no_board(self):
        self.assertLess(any_vision.arena(np.zeros((608,960,3),np.uint8))[2],.8)

    def test_a_painted_tile_on_teal_ground_is_seen(self):
        frame=board('cave-aim-on-teal',playerPartyIndex=0,turnRole='ally')
        watch,foes=targets(frame)
        self.assertEqual(foes,{(2,0)})
        paint=analyse(frame,grid_origin(battle.CASTER),tints=any_vision.tints(watch.floor),strong=battle.STRONG)
        self.assertIn((2,0),{(tile['u'],tile['v']) for tile in paint['aim']})
        self.assertIsNotNone(battle.painted(frame,544,288,watch.floor,familiar=True))

    def test_an_opponent_beside_painted_teal_ground_stays_apart_from_it(self):
        self.assertEqual(targets(board('cave-paint-beside-riolu',playerPartyIndex=0,turnRole='ally'))[1],{(2,0)})

    def test_paint_on_a_ground_nobody_knew_is_learned_from_the_board(self):
        """The same picture with the teal ground turned to a brown that no known place has."""
        from move_footprint import CAVE_GROUND
        frame=board('cave-aim-on-teal',playerPartyIndex=0,turnRole='ally')
        a=np.asarray(frame).copy()
        for ground in CAVE_GROUND[2:]:
            brown=np.array((ground[2],ground[0],ground[1]//2),float)
            for label,color in (('plain',np.array(ground,float)),('aim',any_vision.tints(np.array(ground,float))['aim'])):
                new=brown if label=='plain' else any_vision.tints(brown)['aim']
                a[(np.asarray(frame)==np.rint(color)).all(2)]=np.rint(new)
        strange=Image.fromarray(a); strange.info.update(frame.info)
        any_vision.GROUNDS.clear()
        self.assertIsNone(battle.painted(strange,544,288,np.array((24,72,112)),familiar=True))
        watch,_=targets(strange)
        self.assertIsNotNone(battle.painted(strange,544,288,watch.floor,familiar=True))
        paint=analyse(strange,grid_origin(battle.CASTER),tints=any_vision.tints(watch.floor),strong=battle.STRONG)
        self.assertIn((2,0),{(tile['u'],tile['v']) for tile in paint['aim']})

    def test_a_crystal_is_no_tree(self):
        """13:12:40: Roselia spent both Mega Drains on the empty tile before a crystal, with Meditite right beside her."""
        import see_through
        frame=board('cave-beside-crystal',map='Glimmering Cave',playerPartyIndex=0,turnRole='me')
        self.assertEqual(see_through.out_of_sight(frame),set())
        self.assertIn((-1,0),targets(frame)[1])

    def test_a_guess_that_hit_nobody_is_not_repeated(self):
        said=[]
        log=battle.EncounterBoundary(lambda event,**data:said.append((event,data)))
        alarms=lambda:[d["turns"] for e,d in said if e=="ALARM: turns in a row whose attacks hit nobody"]
        def turn(place,tile=(0,-1),hit=False):
            log("turn",n=1)
            log.guess,log.guess_tile=((1,"me"),place),(0,-1)
            log("equipped move targeted",tile=list(tile),move="Mega Drain")
            if hit:log("confirmed equipped move",before=[60],after=[50])
        turn((2,1)); log("turn",n=2)
        self.assertEqual((log.disproved,alarms(),log.lost(.2)),({(2,1)},[],False))
        turn((3,1)); log("turn",n=3)
        self.assertEqual((log.disproved,alarms()),({(2,1),(3,1)},[2]))
        log("confirmed delayed seed effect",before=[60],after=[50])       # the last one did hit, seen a moment later
        self.assertEqual((log.disproved,log.vain),({(2,1)},0))
        turn((4,1),tile=(1,0)); log("turn",n=4)                            # a body in sight was attacked, not the guess
        self.assertEqual(log.disproved,{(2,1)})
        turn((5,1),hit=True); log("turn",n=5)
        self.assertEqual((log.disproved,log.vain),({(2,1)},0))
        for _ in range(4):turn((6,1))
        log("turn",n=9)
        self.assertEqual((log.lost(.4),log.lost(.9),log.lost(None)),(True,False,False))

    def test_a_turn_spent_on_healing_is_not_reported_as_unused(self):
        """2026-12-28 20:13:04: Synthesis took all 6 PP, and the turn ended before the next look at the board."""
        for actor,left in (("me",0),("ally",6)):
            said=[]
            log=battle.EncounterBoundary(lambda event,**data:said.append((event,data)))
            view=dict(here=[3,5],pp=6,mp=3)
            log._board=dict(key=(9,"me"),first=view,last=view)
            log("confirmed self move",actor=actor,move="Synthesis",ppBefore=6,ppAfter=0)
            log("scene",mode="field")
            account=next(d for e,d in said if e=="turn account")
            self.assertEqual((account["start"]["pp"],account["end"]["pp"]),(6,left))

    def test_four_unused_turns_raise_an_alarm(self):
        said=[]
        log=battle.EncounterBoundary(lambda event,**data:said.append((event,data)))
        blind=lambda:log("ended turn without a reliable arena view",pp=6,mp=3)
        for _ in range(3):blind()
        log("equipped move targeted",tile=[0,1],move="Scratch")
        for _ in range(3):blind()
        self.assertFalse([e for e,_ in said if e.startswith("ALARM")])
        blind()
        self.assertEqual([(d["turns"],d["without_a_view"]) for e,d in said if e.startswith("ALARM")],[(4,4)])
        self.assertGreaterEqual(log.blind,4)
        log("ended the turn after checking the equipped cards",who="me",pp=6,mp=0,reason="far")      # seen, but out of reach
        self.assertEqual(log.blind,0)

    def test_a_start_in_mid_fight_claims_the_one_in_the_middle(self):
        identity=PlayerIdentity('s')
        def seen():
            frame=board('cave-own-turn',hp=106,level=48)
            identity.observe(frame)
            return frame
        frame=seen()
        self.assertIsNone(frame.info['hud'].get('playerPartyIndex'))
        with patch.object(tabs_io,'_identity',identity),patch.object(battle.play,'tabs_io',tabs_io,create=True), \
                patch.object(battle.play,'owns_turn',return_value=True):
            with patch.object(battle,'panel_ready',return_value=True):
                self.assertFalse(battle.claim_the_middle(frame,gauges(frame)))
                self.assertTrue(battle.claim_the_middle(frame,gauges(frame),late=True))      # a panel left open does not cost the turn
            tabs_io._identity.roles=None
            with patch.object(battle,'panel_ready',return_value=False):
                self.assertTrue(battle.claim_the_middle(frame,gauges(frame)))
            frame=seen()
            self.assertEqual(frame.info['hud'].get('playerPartyIndex'),0)
            self.assertEqual(binding(frame,False,gauges(frame))[0],'me')

    def test_the_next_trainer_start_still_knows_who_is_ours(self):
        """12:53:23: a start in a running fight had a new session, knew nobody, and Roselia's turn passed."""
        import tempfile
        with tempfile.TemporaryDirectory() as folder:
            file=Path(folder)/'combat-profile.json'
            greens=[face for side,face,_ in gauges(board('cave-crystal-in-range')) if side=='green']
            self.assertEqual(len(greens),2)
            PlayerIdentity('first',file).keep_roles(greens,0)
            later=PlayerIdentity('second',file)
            frame=board('cave-crystal-in-range')
            later.observe(frame)
            self.assertEqual(frame.info['hud'].get('playerPartyIndex'),0)
            self.assertEqual(later.role_slot(greens[::-1]),1)
            self.assertIsNone(later.role_slot([greens[0],greens[0][::-1]]))


class WalkingPaint(unittest.TestCase):
    def test_every_blue_tile_on_dark_ground_is_seen(self):
        """2026-12-27 00:07:40 and 00:08:27: 14 of 24 tiles were missed, Roselia walked away and two attacks were lost."""
        from move_footprint import analyse
        whole={(u,v) for u in range(-3,4) for v in range(-3,4) if 0<abs(u)+abs(v)<=3}
        for name in ("cave-meditite","cave-own-turn"):
            with Image.open(Path(__file__).with_name("fixtures")/f"{name}.png") as im:
                seen={(t["u"],t["v"]) for t in analyse(im.convert("RGB"),(480,256))["movement"]}
            self.assertEqual(seen,whole,name)


if __name__=='__main__':
    unittest.main()
