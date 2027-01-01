import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"level-run")]

import campaign_battle as battle


class EndAgain(unittest.TestCase):
    """2026-12-31 16:38:26: the click that ended the sleeping Parasect's turn got lost, and 17 seconds went by."""

    def run_turn(self,owner,seconds=17,turn=4):
        """The seconds of the extra clicks. owner(t): whose countdown runs at that time, "?": unknown, None: nobody's."""
        now=[0.]
        clicks=[]
        asked=battle.Unanswered()
        look=lambda:SimpleNamespace(who=owner(now[0]))
        with patch.object(battle,"capture",look),patch.object(battle,"turn_owner",lambda f:None if f.who=="?" else f.who), \
             patch.object(battle.play,"owns_turn",lambda f:f.who is not None),patch.object(battle.time,"monotonic",lambda:now[0]), \
             patch.object(battle.fast_io,"click",lambda *at:clicks.append((round(now[0],1),at))):
            while now[0]<seconds:
                frame=look()
                battle.end_again(asked,turn,"ally",frame,battle.turn_owner(frame),now[0],Mock())
                now[0]+=.25
        self.assertTrue(all(at==(480,525) for _,at in clicks))
        return [t for t,_ in clicks]

    def test_a_turn_that_goes_on_is_ended_again_twice_at_most(self):
        self.assertEqual(self.run_turn(lambda t:"ally"),[2.,4.])

    def test_an_accepted_click_is_not_repeated(self):
        self.assertEqual(self.run_turn(lambda t:"ally" if t<1 else None),[])
        self.assertEqual(self.run_turn(lambda t:"ally" if t<2.5 else None),[2.])

    def test_nobody_elses_turn_and_no_next_turn_of_ours_is_ended(self):
        self.assertEqual(self.run_turn(lambda t:"ally" if t<1 else "me"),[])
        self.assertEqual(self.run_turn(lambda t:"ally" if t<1 or t>1.4 else None),[])          # a short gap: a new turn

    def test_a_battler_hidden_for_a_moment_changes_nothing(self):
        self.assertEqual(self.run_turn(lambda t:"?" if t<3 else "ally"),[3.,5.])

    def test_the_last_look_decides(self):
        with patch.object(battle,"capture",lambda:"new"),patch.object(battle,"turn_owner",lambda f:"me"), \
             patch.object(battle.play,"owns_turn",lambda f:True),patch.object(battle.fast_io,"click") as click:
            asked=battle.Unanswered()
            asked.due(4,True,0.)
            self.assertFalse(battle.end_again(asked,4,"ally","old","ally",5.,Mock()))
        click.assert_not_called()


if __name__=="__main__":
    unittest.main()
