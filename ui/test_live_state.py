"""Regression checks for the two observed session states and result reporting."""
from pathlib import Path
import unittest
from PIL import Image
import observe
from game_view import blank_board, connection_issue
from meadow_trial import field_result, victory_banner
from kove_memory import xp_received

class LiveStateTests(unittest.TestCase):
    def test_live_battle_and_victory_frames(self):
        for filename, won in (("turn.png", False), ("last.png", True)):
            with Image.open(Path(__file__).with_name(filename)) as frame:
                self.assertEqual(victory_banner(frame), won)

    def test_victory_without_xp_text(self):
        rows = [{"event": "victory banner"}]
        self.assertEqual(field_result("meadow", rows, None), "won")
        self.assertEqual(field_result("healer", rows, None), "lost")

    def test_field_vs_disconnected_healer(self):
        for filename, blank in (("healer-board.png",False),("game-board.png",True)):
            with Image.open(Path(__file__).with_name(filename)) as im:
                pixels=im.convert("RGB").tobytes("raw","BGRX")
                self.assertEqual(blank_board(pixels),blank)

    def test_handshake_message_has_priority_over_stale_area(self):
        self.assertIn("handshake",connection_issue([(854,64,"Tiny Pueblo"),
            (11,463,"Connection failed after handshake.\r\nReconnecting in 10 seconds...")]))

    def test_no_victory_from_a_field_label(self):
        self.assertEqual(field_result("meadow",[],None),"unresolved")
        self.assertEqual(field_result("meadow",[{"event":"turn","foes":[30]}],None),"unresolved")

    def test_healer_after_partial_reward_is_loss(self):
        self.assertEqual(field_result("healer",[{"event":"turn","foes":[30,30]}],9),"lost")

    def test_last_opponent_defeated(self):
        rows=[{"event":"turn","foes":[30]},
              {"event":"confirmed equipped move","before":[30],"after":[]},
              {"event":"scene","mode":"field"}]
        self.assertEqual(field_result("meadow",rows,None),"won")

    def test_reward_after_single_prior_line(self):
        old=["You gained 19 XP."]
        self.assertEqual(xp_received(old,old+["You gained 6 XP."]),6)
        self.assertIsNone(xp_received(old,old))

if __name__=="__main__":
    unittest.main()
