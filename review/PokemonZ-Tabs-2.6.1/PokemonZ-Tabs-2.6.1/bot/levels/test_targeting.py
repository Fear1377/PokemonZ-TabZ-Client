"""Offline replay with the bundled runtime. No host, account or live input required."""
import os
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

LEVELS=Path(__file__).resolve().parent
RUN=LEVELS.parent/'level-run'
sys.path[:0]=[str(LEVELS),str(RUN)]
os.environ["PZ_CLIENT"]="tabs"
import adaptive_combat as moves
import campaign_battle as battle
import lighting
from combat_identity import PlayerIdentity


class ForestReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # Live encounters replace level-run/next-real-fight.png.
        with Image.open(LEVELS/'fixtures'/'forest-sunset.png') as capture:
            cls.raw=capture.convert("RGB")
        cls.frame=lighting.daylight(cls.raw)

    def setUp(self):
        self.watch=battle.V.Watch(battle.V.FOREST)
        candidates=self.watch.look(self.frame,moves.CASTER)
        self.targets=battle.equipped_targets(self.watch,self.frame,
            battle.play.state(self.frame,read_level=False),candidates)

    def test_sunset_frame_detects_both_enemies_and_no_terrain(self):
        phase=battle.adaptive_view(self.watch,self.targets,Mock(),Mock(),snap=lambda:self.frame)
        self.assertEqual({t:phase.target_kind(t) for t in self.targets},
                         {(4,-4):'Wurmple',(4,-5):'Paras'})
        self.assertTrue(all(battle.hostile_appearance(self.frame,q) for q in self.targets.values()))
        self.assertTrue(np.array_equal(np.asarray(self.raw)[449:],np.asarray(self.frame)[449:]))
        self.assertIsNone(battle.turn_owner(self.frame,panel=False))

    def test_move_card_clock_does_not_hide_silver_wind(self):
        cards=moves.loadout(self.raw)
        self.assertEqual([(c.name,c.cost,c.disabled) for c in cards],
            [('Silver Wind',5,False),('Bug Buzz',6,False),('Sword Dance',6,False),('Leech Life',5,False)])
        self.assertEqual(cards[2].intent,'self_boost')
        self.assertFalse(moves.damage_card(cards[2]))
        # An actual conflict between live text and the pixels still fails closed.
        self.assertTrue(moves.read_card(2,moves.SLOTS[2],['Bug Buzz'],np.asarray(self.raw)).disabled)

    def test_mid_battle_attach_binds_only_a_matching_green_portrait(self):
        session=PlayerIdentity('test')
        frame=self.raw.copy()
        session.observe(frame)
        self.assertEqual(frame.info['hud']['playerSpecies'],'Ninjask')
        self.assertEqual(frame.info['hud']['playerPartyIndex'],0)
        mismatched=self.raw.copy()
        mismatched.paste((0,0,0),(837,100,858,120))
        PlayerIdentity('test').observe(mismatched)
        self.assertNotIn('playerSpecies',mismatched.info['hud'])

    def test_overlay_can_cover_every_floor_tile(self):
        # The saved partner stall views have movement paint over the entire visible floor.
        rgb=np.full((608,960,3),(54,138,98),dtype=np.uint8)
        floor=battle.V.floor_colours(rgb)
        self.assertEqual(tuple(floor),(88,144,0))
        tiles=battle.analyse(Image.fromarray(rgb),(480,256),tints=battle.V.tints(floor))
        self.assertFalse(tiles['aim'])
        self.assertTrue(tiles['movement'])

    def test_lost_foe_or_lost_paint_prevents_target_lock(self):
        # Simulate one red diamond on top of the recorded Wurmple tile.
        floor=self.watch.floor
        board=np.array(self.frame)
        y,x=np.ogrid[:608,:960]
        diamond=np.abs(x-736)/32+np.abs(y-256)/16<.94
        tint=np.rint(battle.V.tints(floor)['aim'])
        board[diamond & (np.abs(board-floor).max(2)<3)]=tint
        armed=Image.fromarray(board)
        board[230:253,719:744]=floor
        board[diamond]=tint
        empty=Image.fromarray(board)
        tile=(4,-4)
        center=(736,256)
        latest=Mock(return_value=armed)
        phase=battle.adaptive_view(self.watch,self.targets,Mock(),Mock(),snap=latest)
        with patch.object(battle,'turn_owner',return_value='me'), patch.object(battle.fast_io,'hover'):
            self.assertEqual(phase.confirm(armed,center,tile)[1],center)
            latest.return_value=empty
            self.assertIsNone(phase.confirm(armed,center,tile))
            latest.return_value=self.frame
            self.assertIsNone(phase.confirm(armed,center,tile))

    def test_approach_checks_live_blue_floor_and_avoids_covered_centre(self):
        center=(448,272)              # (512,240) is the tile of a tree
        board=np.array(self.frame)
        y,x=np.ogrid[:608,:960]
        diamond=np.abs(x-center[0])/32+np.abs(y-center[1])/16<.94
        color=np.rint(battle.V.tints(self.watch.floor)['move']).astype(np.uint8)
        board[diamond]=color
        board[269:276,445:452]=0
        blue=Image.fromarray(board)
        latest=Mock(return_value=self.frame)
        phase=battle.adaptive_view(self.watch,self.targets,Mock(),Mock(),snap=latest)
        phase.mp=lambda frame:3
        phase.click=Mock()
        with patch.object(battle,'turn_owner',return_value='me') as owner:
            self.assertEqual(phase.step(blue,center,3),(3,False))
            phase.click.assert_not_called()
            latest.return_value=blue
            owner.side_effect=['me','ally']
            phase.step(blue,center,3)
            point=phase.click.call_args.args
            self.assertNotEqual(point,center)
            self.assertEqual(blue.getpixel(point),tuple(color))
            # One picture without the tile does not drop the walk.
            phase.click.reset_mock()
            owner.side_effect=None
            latest.side_effect=[self.frame]+[blue]*200
            phase.step(blue,center,3)
            phase.click.assert_called_once()

    def test_a_walk_refused_under_a_crown_does_not_use_up_the_turn(self):
        """2026-12-27 03:14:07: "cover-exit-unsafe" nine times in nine seconds, after the attack."""
        center=(448,272)
        board=np.array(self.frame)
        y,x=np.ogrid[:608,:960]
        board[np.abs(x-center[0])/32+np.abs(y-center[1])/16<.94]=np.rint(battle.V.tints(self.watch.floor)['move']).astype(np.uint8)
        blue=Image.fromarray(board)
        for pp,tries in ((2,2),(6,4)):
            event=battle.EncounterBoundary(lambda *a,**k:None)
            phase=battle.adaptive_view(self.watch,self.targets,event,Mock(),snap=lambda:blue)
            phase.mp,phase.pp=lambda frame:3,lambda frame:pp
            phase.click=Mock(side_effect=battle.CombatRecheck("cover-exit-unsafe"))
            with patch.object(battle,'turn_owner',return_value='me'):
                for turn in (1,2):
                    event("turn",n=turn)
                    phase.click.reset_mock()
                    for _ in range(tries-1):
                        with self.assertRaises(battle.CombatRecheck):
                            phase.step(blue,center,3)
                    self.assertEqual([phase.step(blue,center,3) for _ in range(3)],[(3,False)]*3)
                    self.assertEqual(phase.click.call_count,tries)
                phase.click.side_effect=battle.CombatRecheck("actor-changed")
                event("turn",n=3)
                with self.assertRaises(battle.CombatRecheck):
                    phase.step(blue,center,3)
                self.assertEqual(event.unsafe,0)

    def test_a_tile_whose_paint_is_gone_twice_is_left_alone_that_turn(self):
        """2026-12-31 16:25:08: "movement-not-legal" twelve times for one tile, and Parasect's turn was over."""
        center=(448,272)
        board=np.array(self.frame)
        y,x=np.ogrid[:608,:960]
        board[np.abs(x-center[0])/32+np.abs(y-center[1])/16<.94]=np.rint(battle.V.tints(self.watch.floor)['move']).astype(np.uint8)
        blue=Image.fromarray(board)
        event=battle.EncounterBoundary(lambda *a,**k:None)
        phase=battle.adaptive_view(self.watch,self.targets,event,Mock(),snap=lambda:blue)
        phase.mp,phase.pp=lambda frame:3,lambda frame:6
        phase.click=Mock(side_effect=battle.CombatRecheck("movement-not-legal"))
        with patch.object(battle,'turn_owner',return_value='me'):
            for turn in (1,2):
                event("turn",n=turn)
                with self.assertRaises(battle.CombatRecheck):
                    phase.step(blue,center,3)
                self.assertEqual(phase.step(blue,center,3),(3,False))          # the plan then goes on without this tile

    def test_hidden_candidates_and_missing_enemies_are_rejected(self):
        foe=self.targets[(4,-4)]
        self.assertFalse(battle.adaptive_foes([dict(foe,hidden=True)],self.frame))
        self.assertFalse(battle.adaptive_foes([dict(foe,size=(80,80))],self.frame))
        self.assertFalse(battle.adaptive_foes([foe],Image.new('RGB',(960,608))))


class MoveSelection(unittest.TestCase):
    def test_cooldown_rejection_is_scoped_to_one_turn(self):
        frame=Image.new("RGB",(960,608))
        frame.info['hud']={'combatProfile':True}
        cards=[moves.Card(0,moves.SLOTS[0],"Bug Buzz",6),
               moves.Card(1,moves.SLOTS[1],"Silver Wind",5)]
        log=[]
        selected=[]
        events=[]
        def select(card):
            selected.append(card.name)
            if len(selected)==1:
                log.append('Bug Buzz is cooling down!')
        def click(*point):
            self.assertEqual(point,(512,272))
            log.append('Trainer used Silver Wind!')
        def footprint(*args):
            armed=selected==['Bug Buzz','Silver Wind']
            return dict(movement=[],aim=[dict(x=512,y=272,u=1,v=0)] if armed else [])
        phase=SimpleNamespace(own=lambda f:True,actor='me',health=lambda f:1,mp=lambda f:0,
                              pp=lambda f:6,log=lambda f:list(log),read_cards=lambda f:cards,
                              select_card=select,capture=lambda:frame,footprint=footprint,
                              rank=lambda t:0,confirm=lambda f,p,t:(f,p),click_here=click,
                              reds=lambda f:[60] if len(log)<2 else [35],
                              record=lambda event,**kwargs:events.append(event))
        action=moves.AdaptiveTurn()
        self.assertTrue(action.act(frame,1,{(1,0)},phase))
        self.assertEqual(selected,['Bug Buzz','Silver Wind'])
        self.assertIn('confirmed equipped move',events)
        self.assertNotIn(cards[0],action.cards(frame,1,6,1,phase.read_cards))
        self.assertIn(cards[0],action.cards(frame,2,6,1,phase.read_cards))

    def test_line_and_area_attacks_check_allies(self):
        self.assertTrue(moves.risks_ally('line',(3,0),(0,0),{(1,0)},1))
        self.assertTrue(moves.risks_ally('line',(1,1),(-3,1),{(-1,1)},1))
        self.assertFalse(moves.risks_ally('line',(3,0),(0,0),{(1,1)},1))
        self.assertTrue(moves.risks_ally('area of attack',(3,0),(0,0),{(2,0)},1))
        self.assertTrue(moves.risks_ally('area of attack',(3,0),(0,0),{(-1,0)},2))
        self.assertFalse(moves.risks_ally('area of attack',(3,0),(0,0),{(-1,0)},1))


if __name__=="__main__":
    unittest.main(verbosity=2)
