"""Offline move learning and execution replays. No game input or live accounts."""
import os
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image, ImageDraw

LEVELS=Path(__file__).resolve().parent
sys.path[:0]=[str(LEVELS),str(LEVELS.parent/"level-run")]
os.environ["PZ_CLIENT"]="tabs"
import adaptive_combat as moves
from combat_runtime import Boundary
from move_index import index
from move_observer import DETECTOR, Mask, Watcher
from move_store import Store
from passive_moves import independent_bounds
from readiness import UnitTimers
from scene_state import Detection, Grid, SceneTracker


def board(*labels):
    image=Image.new("RGB",(960,608))
    image.info["hud"]={"combatProfile":True,"moveLabels":[(*p,t) for p,t in zip(moves.SLOTS,labels)]}
    return image


def paint(offsets, rgb=(152,89,0)):
    image=board()
    draw=ImageDraw.Draw(image)
    for offset in offsets:
        x,y=Grid().pixel(offset)
        draw.polygon(((x-31,y),(x,y-15),(x+31,y),(x,y+15)),fill=rgb)
    return image


class Learning(unittest.TestCase):
    def test_forest_mask_without_estimate_distinguishes_movement(self):
        offsets={(1,0),(0,-1)}
        self.assertEqual(Mask.read(paint(offsets)).highlighted,offsets)
        self.assertFalse(Mask.read(paint(offsets,(54,138,98))).highlighted)
        self.assertFalse(Mask.read(paint(offsets,(88,144,0))).highlighted)

    def test_the_strongest_move_against_each_kind_comes_first(self):
        combat=moves.AdaptiveTurn()
        cards=[moves.Card(i,moves.SLOTS[i],n,c,visible_type=t) for i,(n,c,t) in
               enumerate((("Attack",5,"???"),("Petal Dance",5,"Grass"),("Growth",4,"Normal"),("Mega Drain",3,"Grass")))]
        strength=dict(attack=50,megadrain=120,petaldance=180)
        with patch.object(moves.AdaptiveTurn,"known_offsets",return_value={(1,0)}):
            def order(kind,strength=strength):
                return [c.name for c in combat.order_probes(cards,{(1,0)},lambda _:kind,strength)][:3]
            self.assertEqual(order("Scyther")[0],"Attack")
            self.assertEqual(order("Gloom")[0],"Attack")
            self.assertEqual(order("Heracross"),["Petal Dance","Mega Drain","Attack"])
            self.assertEqual(order("Corphish")[:2],["Petal Dance","Mega Drain"])
            # Draining gets a bonus while we are hurt, not first place.
            near=dict(attack=50,megadrain=120,petaldance=130)
            self.assertEqual(order("Corphish",near)[0],"Petal Dance")
            hurt=[c.name for c in combat.order_probes(cards,{(1,0)},lambda _:"Corphish",near,True)]
            self.assertEqual(hurt[0],"Mega Drain")
            self.assertEqual(combat.order_probes(cards,{(1,0)},lambda _:"Gloom",strength,True)[0].name,"Attack")
            self.assertEqual(order("Scyther",{})[0],"Attack")
            for slot in (1,3):
                combat.observe_type_effect(slot,"Scyther",["It's not very effective..."])
            self.assertEqual(combat.effectiveness(cards[3],"Scyther"),.25)
            self.assertEqual(order("Scyther")[0],"Attack")

    def test_low_contrast_gate_does_not_hide_complete_titles(self):
        with Image.open(LEVELS/"fixtures/forest-sunset.png") as frame, patch.object(moves,"visible_card",return_value=False):
            self.assertEqual([c.name for c in moves.loadout(frame.convert("RGB"))],
                             ["Silver Wind","Bug Buzz","Sword Dance","Leech Life"])

    def test_every_known_title_can_be_read_even_with_an_undrawn_letter(self):
        import numpy as np
        import card_alphabet as alphabet
        frame=np.zeros((608,960,3),np.uint8)
        with Image.open(LEVELS/"fixtures/card-mega-drain.png") as card:
            frame[525:577,813:938]=np.asarray(card.convert("RGB"))
        self.assertEqual(moves.decode_title(frame,(875,545)),"Mega Drain")
        with Image.open(LEVELS/"fixtures/card-synthesis.png") as card:       # 2026-12-27 20:28, the s without its left edge
            frame[525:577,688:813]=np.asarray(card.convert("RGB"))
        self.assertEqual(moves.decode_title(frame,(750,545)),"Synthesis")
        drawn,titles=alphabet._spellings()
        for spelled,title in (row for rows in titles.values() for row in rows):
            word=["?" if c not in drawn else c for c in spelled]
            if "?" in word:
                self.assertEqual(alphabet._complete(word),title)
        self.assertEqual(alphabet._complete(list("??ga")),"")

    def test_unreadable_card_is_reported_with_its_picture_only(self):
        frame=board()
        record=Mock()
        card=moves.Card(3,moves.SLOTS[3])
        with tempfile.TemporaryDirectory() as folder,patch.dict(os.environ,{"PZ_RUN_DIRECTORY":folder}):
            moves.keep_unread([card,moves.Card(0,moves.SLOTS[0],"Absorb")],frame,record)
            kept=list(Path(folder,"unread-cards").iterdir())
            self.assertEqual(len(kept),1)
            with Image.open(kept[0]) as saved:
                self.assertEqual(saved.size,(125,52))
        record.assert_called_once_with("move card not readable",slot=4,picture=kept[0].name)

    def test_ambiguous_labels_unknown_moves_and_spread_are_held(self):
        frame=board("Pound PP 3\nScratch", "Scratch PP 3\nPP 4", "Unknown Card PP 3","Surf PP 5")
        cards=moves.loadout(frame)
        self.assertEqual(len(cards),4)
        self.assertTrue(cards[0].disabled and cards[1].disabled)
        self.assertFalse(any(moves.can_select(c,False) for c in cards))
        self.assertTrue(moves.can_select(cards[-1],True))
        self.assertFalse(moves.damage_card(cards[2]))
        self.assertFalse(moves.can_select(moves.loadout(board("Vine Whip PP 3"))[0],False))

    def test_pp_and_game_mechanics_override_hints(self):
        cards=moves.loadout(board("Pound 4 PP","Psychic PP 5","Body Slam PP 5","Metal Claw PP 3"))
        self.assertEqual([(c.name,c.cost) for c in cards],[("Pound",4),("Psychic",5),("Body Slam",5),("Metal Claw",3)])
        self.assertEqual(cards[0].detail["power"],55)
        self.assertEqual(cards[2].detail["source_pp"],4)
        self.assertTrue(all(moves.can_select(card,False) for card in cards))

    def test_replacement_slot_rebinds_on_level_up_but_log_never_adds_a_move(self):
        action=moves.AdaptiveTurn()
        before=board("Attack PP 5","Scratch PP 3")
        action.cards(before,1,6,1)
        action.learned[1]=("Scratch",40)
        action.unavailable_turn[1]=1
        after=board("Attack PP 5","Fury Swipes PP 4")
        after.info["hud"].update(playerSpecies="Nincada",level=14,xpLog=["You learned Fury Swipes!", "You learned Sand Attack!"])
        record=Mock()
        cards=action.cards(after,1,6,1,record=record)
        self.assertEqual([c.name for c in cards],["Fury Swipes","Attack"])
        self.assertEqual(action.learned,{})
        self.assertEqual(record.call_args.kwargs["slots"][1]["guideLevel"],14)
        self.assertEqual(record.call_args.kwargs["learnedUnequipped"],["sandattack"])
        action.learned[1]=("Fury Swipes",22)
        after.info["hud"]["xpLog"]=[]
        action.cards(after,1,6,1)
        self.assertIn(1,action.learned)
        action.cards(after,1,6,1,subject=("ally","partner"))
        self.assertFalse(action.learned)

    def test_direct_guide_moves_use_the_actual_actor_panel_and_positive_tile(self):
        for actor,title in (("ally","Poison Sting"),("ally","Fury Swipes"),("me","Water Gun")):
            with self.subTest(actor=actor,move=title):
                base=board("Scratch PP 5",title+" PP 3")
                armed=base.copy()
                result=base.copy()
                phase=SimpleNamespace(actor=actor,own=lambda _:True,subject=lambda _:actor,health=lambda _:1,
                    pp=lambda f:0 if f is result else 3,mp=lambda _:0,record=Mock(),solo=lambda _:False,
                    rank=lambda _:0,capture=Mock(side_effect=[armed,result]),select_card=Mock(),click_here=Mock(),
                    footprint=lambda f,_:dict(movement=[],aim=[dict(u=1,v=0,x=512,y=272)] if f is armed else []),
                    confirm=lambda f,p,t:(f,p),reds=lambda f:[27] if f is result else [60],
                    log=lambda f:[("Ally Partner" if actor=="ally" else "Player")+" used "+title+"!"] if f is result else [])
                if actor=="ally":
                    phase.caster=lambda _:"Partner"
                    phase.read_cards=lambda _:moves.partner_loadout(([(132,145,title+" PP 3")],None))
                action=moves.AdaptiveTurn()
                self.assertTrue(action.act(base,1,{(1,0):{}},phase))
                self.assertEqual(phase.select_card.call_args.args[0].slot,3 if actor=="ally" else 1)
                phase.click_here.assert_called_once_with(512,272)
                self.assertEqual(phase.record.call_args.args[0],"confirmed equipped move")

    def test_spend_is_not_damage_and_second_absorb_is_available(self):
        initial=board("Absorb PP 3")
        aimed=initial.copy()
        spent=initial.copy()
        phase=SimpleNamespace(actor="me",own=lambda _:True,subject=lambda _:"me",health=lambda _:1,
            pp=lambda f:3 if f is spent else 6,mp=lambda _:0,record=Mock(),rank=lambda _:0,
            capture=Mock(side_effect=[aimed,spent]),select_card=Mock(),click_here=Mock(),
            footprint=lambda f,_:dict(movement=[],aim=[dict(u=1,v=0,x=512,y=272)] if f is aimed else []),
            confirm=lambda f,p,t:(f,p),reds=lambda _:[60],log=lambda f:["Player used Absorb"] if f is spent else [])
        action=moves.AdaptiveTurn()
        self.assertTrue(action.act(initial,1,{(1,0):{}},phase))
        self.assertEqual(phase.record.call_args.args[0],"equipped move spent PP awaiting effect")
        self.assertFalse(action.learned)
        self.assertEqual(action.cards(spent,1,3,1,subject="me")[0].name,"Absorb")

    def test_leech_life_goes_before_scratch_at_its_own_range(self):
        cards=[moves.Card(0,moves.SLOTS[0],"Leech Life",4,visible_type="Bug"),moves.Card(2,moves.SLOTS[2],"Scratch",5,visible_type="Normal")]
        self.assertTrue(moves.damage_card(cards[0]))
        self.assertEqual(moves.MAX_KNOWN_RANGE["leechlife"],max(abs(u)+abs(v) for u,v in moves.VERIFIED_ATTACK_OFFSETS["leechlife"]))
        combat=moves.AdaptiveTurn()
        self.assertEqual(combat.order_probes(cards,{(2,0)},lambda _:"Gloom",{})[0].name,"Leech Life")

    def test_no_live_paint_no_click_even_with_confirmed_prediction(self):
        frame=board("Water Gun PP 4")
        act=moves.AdaptiveTurn()
        act.predictions["watergun"]=dict(trust="confirmed",offsets=((2,0),))
        clear=dict(aim=[],movement=[])
        phase=SimpleNamespace(actor="me",own=lambda _:True,health=lambda _:1,pp=lambda _:6,mp=lambda _:0,
                              footprint=lambda *_:clear,record=Mock(),select_card=Mock(),click_here=Mock())
        with patch.object(moves,"await_footprint",return_value=(frame,clear)):
            self.assertFalse(act.act(frame,1,{(2,0):{}},phase))
        phase.click_here.assert_not_called()
        self.assertEqual(act.end_reason,moves.NO_HIGHLIGHTED_TARGET)

    def test_late_damage_needs_the_same_actor_turn_and_a_single_cast(self):
        for owner,turn,after,other,credited in (
                ("me",3,[22,24],[],True),("me",3,[6,22,24],[],False),
                ("ally",3,[22,24],[],False),("me",4,[22,24],[],False),
                ("me",3,[22,24],["Wild Pidgey used Tackle"],False)):
            a=moves.AdaptiveTurn()
            a.pending_cast_receipt=dict(turn=3,slot=1,move="Absorb",before=[6,22,24],log=[],
                                       ally=False,owner="me",tile=(1,0),caster=None)
            phase=SimpleNamespace(reds=lambda _:after,record=Mock(),
                log=lambda _:["Player used Absorb","Player defeated Wild Pidgey"]+other)
            a.resolve_pending_hit(None,phase,turn,owner,False)
            self.assertEqual(any(c.args[0]=="confirmed equipped move" for c in phase.record.call_args_list),credited)

    def test_upgrade_needs_a_live_card_and_equal_cost_or_the_original_drain_wins(self):
        a=moves.AdaptiveTurn()
        absorb,mega,attack=moves.loadout(board("Absorb PP 3","Mega Drain PP 3","Attack PP 5"))
        ordered=lambda *cards:a.order_drains(list(cards),{(0,2)},lambda t:"Paras")[0]
        self.assertEqual(ordered(attack,absorb,mega),mega)
        self.assertEqual(ordered(attack,absorb),absorb)
        self.assertEqual(ordered(attack,absorb,moves.Card(1,(0,0),"Mega Drain",5)),absorb)
        giga=moves.loadout(board("Absorb PP 3","Giga Drain PP 3","Attack PP 5"))[1]
        self.assertEqual(ordered(attack,absorb,giga),giga)
        a.shapes["gigadrain"]={(1,0)}                      # a tree hid part of the last paint: the measured range counts
        self.assertEqual(ordered(attack,absorb,giga),giga)

    def test_fresh_sleep_stops_probes_and_clears_at_wakeup_or_actor_change(self):
        before=board("Absorb PP 3","Attack PP 5","Growth PP 4")
        asleep=before.copy()
        lines=["You are asleep!"]
        phase=SimpleNamespace(actor="me",own=lambda _:True,health=lambda _:1,pp=lambda _:6,
            mp=lambda _:3,record=Mock(),reds=lambda _:[60],subject=lambda _:"main",
            log=lambda f:lines if f is asleep else [],select_card=Mock(),capture=Mock(return_value=asleep),
            footprint=lambda *_:dict(movement=[],aim=[]))
        a=moves.AdaptiveTurn()
        self.assertFalse(a.act(before,1,{(1,0):{}},phase))
        self.assertEqual(a.end_reason,moves.ASLEEP)
        self.assertFalse(a.try_support(1,phase))
        self.assertTrue(a.ready_to_end(asleep,phase))
        phase.select_card.assert_called_once()
        block=a.sleep_block
        lines.append("Roselia woke up!")
        self.assertFalse(a.ready_to_end(asleep,phase))
        self.assertIsNone(a.sleep_block)
        self.assertFalse(moves.fresh_sleep(lines))
        self.assertFalse(moves.fresh_sleep(["Someone says You are asleep!"]))
        a.sleep_block=block
        phase.subject=lambda _:"partner"
        self.assertFalse(a.sleeping(asleep,phase,1))

    def test_sleeping_partner_answers_in_its_own_words(self):
        for actor,line,stops in (("ally","How cute, Ally Paras is asleep!",True),("me","How cute, Ally Paras is asleep!",False),
                                 ("ally","You are asleep!",False),("ally","How cute, Wild Oddish is asleep!",False)):
            self.assertEqual(moves.fresh_sleep([line],actor),stops,(actor,line))
        before=board("Scratch PP 3","Bug Bite PP 4","Leech Seed PP 3")
        asleep=before.copy()
        lines=["How cute, Ally Paras is asleep!"]
        phase=SimpleNamespace(actor="ally",own=lambda _:True,health=lambda _:1,pp=lambda _:6,
            mp=lambda _:3,record=Mock(),reds=lambda _:[60],subject=lambda _:"partner",
            log=lambda f:lines if f is asleep else [],select_card=Mock(),capture=Mock(return_value=asleep),
            footprint=lambda *_:dict(movement=[],aim=[]))
        a=moves.AdaptiveTurn()
        self.assertFalse(a.act(before,1,{(1,0):{}},phase))
        self.assertEqual(a.end_reason,moves.ASLEEP)
        phase.select_card.assert_called_once()

    def test_a_frozen_battler_tries_three_cards_and_ends_the_turn(self):
        """2026-12-29 10:02:37: six cards in 14 seconds, each answered with "You are Frozen! Brrrr..."."""
        frozen="You are Frozen! Brrrr..."
        self.assertTrue(moves.frozen_answer(frozen))
        self.assertTrue(moves.frozen_answer("How cute, Ally Paras is Frozen!","ally"))
        for line,actor in ((frozen,"ally"),("Wild Totodile Froze Tester!","me"),("Someone says You are Frozen!","me")):
            self.assertFalse(moves.frozen_answer(line,actor))
        for thaws in (None,2):
            before=board("Absorb PP 3","Attack PP 5","Mega Drain PP 3","Scratch PP 3")
            lines=[]
            def capture():
                im=before.copy();im.lines=list(lines);return im
            def select(card):
                n=phase.select_card.call_count
                if not thaws or n<=thaws:lines.append("Tester thawed out!" if n==thaws else frozen)
            phase=SimpleNamespace(actor="me",own=lambda _:True,health=lambda _:1,pp=lambda _:6,
                mp=lambda _:0,record=Mock(),reds=lambda _:[60],subject=lambda _:"main",
                log=lambda f:getattr(f,"lines",[]),select_card=Mock(side_effect=select),capture=capture,
                footprint=lambda *_:dict(movement=[],aim=[]))
            a=moves.AdaptiveTurn()
            now=capture()
            for _ in range(3):
                a.act(now,1,{(1,0):{}},phase)
                now=capture()
                if a.end_reason==moves.FROZEN:
                    break
            if thaws:
                self.assertNotEqual(a.end_reason,moves.FROZEN)
                continue
            self.assertEqual(phase.select_card.call_count,3)
            self.assertEqual(a.end_reason,moves.FROZEN)
            self.assertTrue(a.ready_to_end(now,phase))
            self.assertFalse(a.act(now,1,{(1,0):{}},phase))
            self.assertEqual(phase.select_card.call_count,3)
            lines.append("Tester thawed out!")
            self.assertFalse(a.ready_to_end(capture(),phase))
            lines.append(frozen)
            a.act(capture(),2,{(1,0):{}},phase)                     # the next turn starts from the beginning
            self.assertGreater(phase.select_card.call_count,3)

    def test_partner_does_not_probe_melee_at_seed_range(self):
        frame=board("Bug Bite PP 4","Leech Seed PP 3","Scratch PP 3","Attack PP 5")
        phase=SimpleNamespace(actor="ally",own=lambda _:True,health=lambda _:1,pp=lambda _:6,
            centered_partner=lambda _:True,mp=lambda _:1,record=Mock(),reds=lambda _:[60],
            log=lambda _:[],select_card=Mock(side_effect=StopIteration),
            footprint=lambda *_:dict(movement=[dict(u=-1,v=0,x=448,y=240)],aim=[]))
        with self.assertRaises(StopIteration):
            moves.AdaptiveTurn().act(frame,1,{(0,-2):{}},phase)
        self.assertEqual(phase.select_card.call_args.args[0].name,"Leech Seed")

    def test_dodge_allows_a_second_absorb_only_with_verified_spend(self):
        for remaining,retry in [(3,True),(6,False),(1,False)]:
            frame=board("Absorb PP 3")
            armed=frame.copy()
            miss=frame.copy()
            phase=SimpleNamespace(actor="me",own=lambda _:True,health=lambda _:1,
                pp=lambda f:remaining if f is miss else 6,mp=lambda _:2,record=Mock(),
                reds=lambda f:[60],log=lambda f:["Player used Absorb","Wild Pidgey dodged the attack!"]
                    if f is miss else [],select_card=Mock(),click_here=Mock(),rank=lambda _:0,
                confirm=lambda f,p,t:(f,p),capture=Mock(side_effect=[armed,miss]),
                footprint=lambda f,_:dict(movement=[],aim=[dict(u=1,v=0,x=512,y=272)] if f is armed else []))
            a=moves.AdaptiveTurn()
            self.assertTrue(a.act(frame,1,{(1,0):{}},phase))
            self.assertEqual(0 not in a.failed,retry)
            self.assertTrue(any(c.args[0]=="equipped move missed" for c in phase.record.call_args_list))
            self.assertFalse(a.learned)

    def test_looks_again_when_nobody_is_left_on_the_target_tile(self):
        frame=board("Absorb PP 3")
        frame.info["hud"]["combatProfile"]=True
        armed=frame.copy()
        phase=SimpleNamespace(actor="me",own=lambda _:True,health=lambda _:1,pp=lambda _:6,mp=lambda _:2,
            record=Mock(),reds=lambda _:[60],log=lambda _:[],select_card=Mock(),cancel_card=Mock(),click_here=Mock(),
            rank=lambda _:0,confirm=Mock(return_value=None),
            footprint=lambda f,_:dict(movement=[],aim=[dict(u=1,v=0,x=512,y=272)] if f is armed else []))
        action=moves.AdaptiveTurn()
        with patch.object(moves,"await_footprint",lambda phase,origin,want,*a,**k:(armed if want else frame,phase.footprint(armed if want else frame,origin))):
            for looked in (1,2):
                self.assertTrue(action.act(frame,1,{(1,0):{}},phase))
                self.assertEqual(phase.select_card.call_count,looked)      # one card for each look
                self.assertFalse(action.failed)
        phase.click_here.assert_not_called()
        self.assertEqual(action.refused[(1,0),2],2)

    def test_slow_indicator_keeps_one_selection_and_still_requires_occupied_paint(self):
        frame=board("Absorb PP 3")
        armed=frame.copy()
        hit=frame.copy()
        boundary=SimpleNamespace(plan=lambda a,f,*args:f,floor_clear=Mock(),armed=SimpleNamespace(deadline=2.5),
                                 painted=Mock(),disarm=Mock())
        phase=SimpleNamespace(boundary=boundary,actor="me",own=lambda _:True,health=lambda _:1,
            pp=lambda _:6,mp=lambda _:2,record=Mock(),reds=lambda f:[42] if f is hit else [60],
            log=lambda f:["Player used Absorb"] if f is hit else [],select_card=Mock(),click_here=Mock(),
            rank=lambda _:0,confirm=lambda f,p,t:(f,p),capture=Mock(side_effect=[frame,frame,armed,hit]),
            footprint=lambda f,_:dict(movement=[],aim=[dict(u=1,v=0,x=512,y=272)] if f is armed else []))
        clock=[0.]
        def tick():
            clock[0]+=.15
            return clock[0]
        with patch.object(moves.time,"monotonic",side_effect=tick),patch.object(moves,"finish_sample"):
            self.assertTrue(moves.AdaptiveTurn().act(frame,1,{(1,0):{}},phase))
        phase.select_card.assert_called_once()
        phase.click_here.assert_called_once_with(512,272)
        boundary.disarm.assert_not_called()
        self.assertEqual(boundary.painted.call_count,3)

    def test_rejected_select_does_not_consume_the_slot(self):
        from combat_runtime import CombatRecheck
        action=moves.AdaptiveTurn()
        frame=board("Absorb PP 3")
        phase=SimpleNamespace(actor="me",own=lambda _:True,health=lambda _:1,pp=lambda _:6,
            mp=lambda _:2,record=Mock(),reds=lambda _:[60],log=lambda _:[],
            select_card=Mock(side_effect=CombatRecheck("expired")),
            footprint=lambda *_:dict(movement=[],aim=[]))
        for _ in range(2):
            with self.assertRaises(CombatRecheck):
                action.act(frame,1,{(0,2):{}},phase)
            self.assertFalse(action.failed)
        self.assertEqual(phase.select_card.call_count,2)

    def test_absorb_approach_uses_full_shape_after_a_clipped_mask(self):
        action=moves.AdaptiveTurn()
        frame=board("Attack PP 5","Absorb PP 3","Growth PP 4","Water Sport PP 4")
        action.cards(frame,1,6,1)
        action.shapes["absorb"]={(0,-1)}
        phase=SimpleNamespace(actor="me",own=lambda _:True,health=lambda _:1,pp=lambda _:6,
            mp=lambda _:2,record=Mock(),reds=lambda _:[60],log=lambda _:[],select_card=Mock(),
            step=Mock(return_value=(1,True)),
            footprint=lambda *_:dict(movement=[dict(u=i,v=0,x=480+i*32,y=256+i*16) for i in (1,2)],aim=[]))
        self.assertTrue(action.act(frame,1,{(3,0):{}},phase))
        phase.step.assert_called_once_with(frame,(512,272),2)
        phase.select_card.assert_not_called()
        self.assertEqual(action.known_offsets(action.equipped[1]),{(0,-1)})

    def test_verified_line_shape_and_live_mask_have_priority(self):
        card=moves.loadout(board("Aerial Ace PP 4"))[0]
        action=moves.AdaptiveTurn()
        self.assertIn((3,0),action.known_offsets(card))
        self.assertNotIn((1,1),action.known_offsets(card))
        action.shapes["aerialace"]={(1,0)}
        self.assertEqual(action.known_offsets(card),{(1,0)})
        self.assertFalse(moves.projected_offsets("heatcrash"))

    def test_cooldown_cannot_follow_actor_or_block_next_turn_indefinitely(self):
        timers=UnitTimers()
        own=timers.get(1,"me","absorb")
        other=timers.get(1,"other","absorb")
        own.begin_turn(1)
        own.observe(1,rights=True,pp=6,cost=3,cooling=True)
        own.begin_turn(1)
        self.assertNotEqual(own.observe(2,rights=True,pp=6,cost=3),"ready")
        self.assertEqual(other.observe(2,rights=True,pp=6,cost=3),"ready")
        own.begin_turn(2)
        self.assertEqual(own.observe(3,rights=True,pp=6,cost=3),"ready")
        self.assertEqual(own.observe(4,rights=True,pp=2,cost=3),"blocked")

    def test_complete_masks_pass_between_roles_but_clipped_masks_never_promote(self):
        full=frozenset({(-1,0),(1,0),(0,-1),(0,1)})
        empty=Mask.read(board())
        clipped=Mask.read(paint(full-{(0,1)}))
        self.assertIsNone(clipped.bounded(full))
        self.assertIsNone(Mask(full,full,occluded=frozenset({(0,-1)})).bounded(full))
        self.assertIsNone(Mask(full|{(2,0)},full|{(2,0)}).bounded(full))
        self.assertIsNone(Mask(full,full).bounded(independent_bounds("unknown")))
        with tempfile.TemporaryDirectory() as tmp, Store(Path(tmp)/"test.sqlite3") as store:
            watcher=Watcher(store,index())
            now=1.
            tracker=SceneTracker(clock=lambda:now)
            for actor,slot,mask,expected in (("me",0,clipped,0),("me",0,Mask.read(paint(full)),1),
                                             ("ally",2,Mask.read(paint(full)),2)):
                for step in range(5):
                    now+=.033
                    scene=tracker.update(captured=now,window=1,area="Arena",mode="battle",turn=1,owner=actor,
                        units=(Detection((0,0),"friendly",actor,actor,actor,True),),
                        layout=((slot,"scratch",3,False),),resources=(6,2,30))
                    watcher.update(scene,mask if step in (2,3) else empty,slot=slot if step==2 else None,
                                   receipt="scratch" if step==4 else None,bounds=independent_bounds)
                self.assertTrue(store.flush())
                data=store.prediction("scratch","battle","aim",detector_version=DETECTOR)
                self.assertEqual(data["complete_samples"],expected)
                self.assertEqual(data["trust"],"confirmed" if expected==2 else "provisional")


if __name__=="__main__":
    unittest.main()
