"""Both of ours are recognized without any table entry for their species."""
from contextlib import ExitStack
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

LEVELS=Path(__file__).resolve().parent
sys.path[:0]=[str(LEVELS),str(LEVELS.parent/"level-run")]
os.environ["PZ_CLIENT"]="tabs"

import numpy as np
from PIL import Image
import battle_roles
import combat_identity
from live_scene import binding
from precise_hit import gauges
from team_look import TeamLook

UNKNOWN=np.zeros((20,21,3),np.uint8)


class AnySpecies(unittest.TestCase):
    def setUp(self):
        stack=ExitStack()
        self.addCleanup(stack.close)
        tables={name:row for name,row in battle_roles.EXTRA_PALETTES.items() if row[0]!="Parasect"}
        for context in (patch.object(battle_roles,"OWN_FACES",(UNKNOWN,UNKNOWN)),patch.object(battle_roles,"EXTRA_PALETTES",tables),
                        patch.dict(battle_roles.LEARNED,clear=True),patch.object(battle_roles,"LOOKS",None),
                        patch.object(combat_identity,"field_species",lambda frame:None),
                        patch.object(combat_identity,"matching_party_slots",lambda *_:[])):
            stack.enter_context(context)
        self.forget()
        self.addCleanup(self.forget)

    def forget(self):
        battle_roles._portrait_palette.cache_clear()
        battle_roles._center_match.cache_clear()

    def show(self,identity,name,at,**hud):
        with Image.open(LEVELS/"fixtures"/(name+".png")) as image:
            frame=image.convert("RGB")
        frame.info.update(captured=float(at),game_window_active=True,hud=dict(map="Raging Caelum",**hud))
        identity.observe(frame)
        return frame,binding(frame,True,gauges(frame))[0]

    def fight(self,identity):
        for at in (1,2):
            self.show(identity,"look-map",at)
        frame,role=self.show(identity,"look-player",10)
        self.assertEqual((role,frame.info["hud"]["playerPartyIndex"]),("me",0))
        self.show(identity,"look-partner",20)
        return self.show(identity,"look-partner",21.2)

    def test_a_covered_picture_never_spoils_the_look_of_ours(self):
        """2026-12-24 07:44: a neighbor's bubble lay over Roselia. Colors read there were kept as hers or as the partner's."""
        def picture(name):
            with Image.open(LEVELS/"fixtures"/(name+".png")) as image:
                return image.convert("RGB")
        start,part,bubble,later,partner=map(picture,("own-turn-start","own-turn-part-bubble","own-turn-neighbor-bubble",
                                                     "own-turn-neighbor-bubble-2","partner-turn-after-bubble"))
        # Roselia as the map showed her at night.
        night=np.array(((48,72,36),(60,100,48),(80,24,36),(12,36,84),(84,96,96),(100,108,104),(120,44,64),(32,68,112)),np.int16)
        for first in ((start,),(part,),(bubble,later),(later,bubble),(partner,)):
            look=TeamLook()
            look.field=night
            at=10.
            for frame in first*3:
                at+=1
                self.assertNotEqual(look.acting(frame,at),"me" if frame is partner else "ally")
            for frame,who in ((start,"me"),(partner,"ally"),(bubble,"me"),(later,"me"))*2:
                answers=[]
                for _ in range(3):
                    at+=1
                    answers.append(look.acting(frame,at))
                self.assertNotIn("ally" if who=="me" else "me",answers)
                if frame in (start,partner):
                    self.assertEqual(answers[-1],who)
            self.assertGreaterEqual(len(look.player),8)

    def test_a_first_look_while_the_arena_fades_in_is_corrected(self):
        """2026-12-24 08:04 to 08:27: the player's battler was recognized in 1 of 48 looks, the partner in 43 of 46."""
        def picture(name):
            with Image.open(LEVELS/"fixtures"/(name+".png")) as image:
                return image.convert("RGB")
        start,partner=picture("own-turn-start"),picture("partner-turn-after-bubble")
        night=np.array(((48,72,36),(60,100,48),(80,24,36),(12,36,84),(84,96,96),(100,108,104),(120,44,64),(32,68,112)),np.int16)
        for light in (1,.95,.9,.8,.7,.6):
            for darker in (1,.8):              # the map at two times of the evening
                look=TeamLook()
                look.field=np.rint(night*darker).astype(np.int16)
                look.acting(Image.fromarray(np.rint(np.asarray(start)*light).astype(np.uint8)),10.)
                at=11.
                for frame,who in ((start,"me"),(partner,"ally"))*3:
                    for _ in range(3):
                        at+=1
                        answer=look.acting(frame,at)
                    self.assertEqual(answer,who,(light,darker))

    def test_two_species_no_table_knows(self):
        frame,role=self.fight(combat_identity.PlayerIdentity("s"))
        self.assertEqual((role,frame.info["hud"]["playerPartyIndex"]),("ally",0))
        ours=[face for side,face,_ in gauges(frame) if side=="green"]
        self.assertTrue(all(map(battle_roles.known_species,ours)))
        self.assertIsNotNone(battle_roles.visible_main_tile(frame,gauges(frame),0))

    def test_looks_are_kept_for_the_next_session(self):
        with tempfile.TemporaryDirectory() as folder:
            run=Path(folder)/"window-1"
            run.mkdir()
            frame,_=self.fight(combat_identity.PlayerIdentity("s",run/"combat-profile.json"))
            ours=[face for side,face,_ in gauges(frame) if side=="green"]
            self.assertTrue((Path(folder)/"battler-looks.json").is_file())
            battle_roles.LEARNED.clear()
            battle_roles.LOOKS=None
            self.forget()
            self.assertFalse(any(map(battle_roles.known_species,ours)))
            self.show(combat_identity.PlayerIdentity("t",run/"combat-profile.json"),"look-map",1)
            self.assertTrue(all(map(battle_roles.known_species,ours)))

    def test_a_wrong_saved_look_is_replaced(self):
        frame,_=self.fight(combat_identity.PlayerIdentity("s"))
        partner=[face for side,face,_ in gauges(frame) if side=="green"][1]
        name=battle_roles.sha256(partner.tobytes()).hexdigest()
        right=battle_roles.LEARNED[name].tolist()
        battle_roles.LEARNED[name]=np.array([[1,200,9],[200,1,200],[9,9,200],[90,200,1]],np.int16)
        self.forget()
        self.fight(combat_identity.PlayerIdentity("t"))
        self.assertGreaterEqual(sum(color in right for color in battle_roles.LEARNED[name].tolist()),4)

    def test_bar_follows_health_before_turn_order(self):
        look=TeamLook()
        at=[0]
        def slot(names,widths,role,hp,wait=2):
            look.slot(names,widths,role,hp,34,at[0])
            at[0]+=wait
            return look.slot(names,widths,role,hp,34,at[0])
        look._turns_from=0
        self.assertIsNone(slot(["a","b"],[60,60],None,78))
        self.assertEqual(slot(["a","b"],[60,60],"ally",78),1)
        # Her bar drops first and the number follows. For that moment the other bar seems to fit.
        self.assertEqual(slot(["a","b"],[52,60],"me",78,wait=.4),1)
        self.assertEqual(slot(["a","b"],[52,60],"me",71),0)           # the order was wrong, the health number is not
        self.assertEqual(slot(["b","a"],[60,60],None,78),1)
        self.assertEqual(slot(["c","a"],[60,60],None,78),1)           # another partner
        self.assertIsNone(TeamLook().slot(["a","a"],[60,30],"me",78,34,1))

    def test_the_last_one_standing_plays_on(self):
        with Image.open(LEVELS/"fixtures"/"look-player.png") as image:
            picture=image.convert("RGB")
        bars=gauges(picture)
        only=[bar for index,bar in enumerate(bars) if index!=max(i for i,bar in enumerate(bars) if bar[0]=="green")]
        import live_scene
        for hp,role in ((80,"me"),(0,"ally")):
            self.forget()
            identity=combat_identity.PlayerIdentity("s")
            with patch.object(combat_identity,"gauges",lambda _:only),patch.object(battle_roles,"gauges",lambda _:only), \
                    patch.object(live_scene,"partner_hud",lambda _:{}):
                for at in (1,3):
                    frame=picture.copy()
                    frame.info.update(captured=float(at),game_window_active=True,hud=dict(map="Raging Caelum",hp=hp,level=34))
                    identity.observe(frame)
                # The partner's move panel stays open after it has fainted.
                self.assertEqual(binding(frame,True,only)[0],role)

    def test_a_short_mismatch_never_swaps_the_bars(self):
        look=TeamLook()
        look._turns_from=0
        self.assertEqual(look.slot(["a","b"],[60,60],"me",78,34,1),0)
        for at in np.arange(2,3.1,.1):
            self.assertEqual(look.slot(["a","b"],[52,60],"me",78,34,at),0)
        self.assertEqual(look.slot(["a","b"],[52,60],"me",71,34,3.2),0)

    def test_one_late_number_does_not_outweigh_the_portraits(self):
        # 2026-12-22 20:49: Roselia's bar fell to 52 while her number still read 80, which fits the partner's full bar.
        look=TeamLook()
        look._turns_from=0
        pair=frozenset("ab")
        def watch(widths,hp,start,seconds):
            for at in np.arange(start,start+seconds,.2):
                found=look.slot(["a","b"],widths,None,hp,35,at)
            return found
        look.slot(["a","b"],[60,60],"me",80,35,0)
        self.assertEqual(watch([52,60],80,1,3),0)
        watch([52,60],80,4,8)                                          # even when the number stays late for long
        self.assertNotIn(pair,look.proved)
        watch([52,52],73,13,3)
        self.assertNotIn(pair,look.proved)
        self.assertEqual(watch([40,52],57,17,3),0)
        self.assertEqual(watch([33,52],46,21,3),0)
        self.assertIn(pair,look.proved)

    def test_refused_turn_swaps_ours(self):
        look=TeamLook()
        look._turns_from=0
        self.assertEqual(look.slot(["a","b"],[52,52],"ally",73,35,0),1)
        self.assertEqual(look.refute(["a","b"],1),0)
        self.assertEqual(look.slot(["a","b"],[52,52],"ally",73,35,5),0)
        self.assertEqual(look.slot(["b","a"],[52,52],"ally",73,35,6),1)

    def test_refusals_count_only_within_the_turn(self):
        import campaign_battle
        no="It is not your turn!"
        journal=campaign_battle.EncounterBoundary(lambda *a,**k:None)
        self.assertFalse(journal.denied(3,"me",[no,no,no]))
        self.assertFalse(journal.denied(3,"me",[no]*4))
        self.assertTrue(journal.denied(3,"me",[no]*5))
        self.assertFalse(journal.denied(3,"ally",[no]*5))
        self.assertFalse(journal.denied(4,"me",[no,no,"Wild Carvanha used Bite"]))
        self.assertFalse(journal.denied(4,"me",["Wild Carvanha used Bite",no]))
        self.assertTrue(journal.denied(4,"me",["Wild Carvanha used Bite",no,no]))

    def test_late_recognition_says_nothing_about_the_order(self):
        look=TeamLook()
        look._turns_from=0
        self.assertIsNone(look.slot(["a","b"],[60,60],"ally",None,34,12))

    def test_health_is_measured_and_not_assumed(self):
        look=TeamLook()
        for at in (0,2):
            look.slot(["a","b"],[60,60],None,50,20,at)                # full at 50 here
        for at in (3,5):
            found=look.slot(["a","b"],[60,28],None,26,20,at)
        self.assertEqual(found,1)
        other=TeamLook()
        for at in (0,2):
            self.assertIsNone(other.slot(["a","b"],[60,28],None,26,20,at))       # nothing says how much it can have


if __name__=="__main__":
    unittest.main()
