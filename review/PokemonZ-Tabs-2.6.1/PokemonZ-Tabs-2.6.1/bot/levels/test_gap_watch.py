import unittest
from unittest.mock import patch

import gap_watch


class Gap(unittest.TestCase):
    def test_a_long_gap_in_our_turn_names_the_function(self):
        now=[100.]
        gaps=gap_watch.Gaps(clock=lambda:now[0])
        with patch.object(gap_watch.threading,"Thread"):
            def busy_step(seconds):
                for _ in range(round(seconds/.2)):
                    now[0]+=.2
                    gaps.look()
            gaps.turn(True)
            self.assertIsNone(gaps.event())
            busy_step(1.)
            self.assertIsNone(gaps.event())                       # short
            busy_step(5.6)
            told=gaps.event()
            self.assertEqual(told["seconds"],5.6)
            self.assertIn("busy_step",told["where"][0][0])
            self.assertIn("test_gap_watch.py",told["where"][0][0])
            gaps.turn(False)
            busy_step(9)
            self.assertIsNone(gaps.event())                       # the opponents' turn


if __name__=="__main__":
    unittest.main()
