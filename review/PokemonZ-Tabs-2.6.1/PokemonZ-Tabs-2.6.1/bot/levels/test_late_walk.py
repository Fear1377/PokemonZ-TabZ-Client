import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"level-run")]

import numpy as np
from PIL import Image

import adaptive_combat
import campaign_battle as battle


class LateWalkTests(unittest.TestCase):
    """2026-12-31 15:26:45: the game answered a walk of two tiles later than the client waited. The next plans measured the Scyther
    from the old tile and from half way, and Parasect's turn ended with all 6 PP one tile from Leech Life."""

    def game(self,answer,length=.6):
        """A game that lets the battler walk from `answer` on (seconds after the click), for `length` seconds."""
        state=SimpleNamespace(now=100.,mp=3,owner="me",events=[])
        clock=SimpleNamespace(monotonic=lambda:state.now,perf_counter=lambda:state.now,time=lambda:state.now,
                              sleep=lambda s:setattr(state,"now",state.now+max(s,.001)))
        def snap():
            state.now+=.06
            gone=state.now-100-answer
            state.mp=1 if gone>=0 else 3
            a=np.zeros((608,960,3),dtype=np.uint8)
            x=300+int(200*min(1,max(0,gone/length)))
            a[120:330,x:x+200]=220
            return Image.fromarray(a)
        state.watch=SimpleNamespace(floor=None)
        view=lambda:battle.adaptive_view(state.watch,{},lambda kind,**k:state.events.append((kind,k)),lambda _:0,snap=snap,actor="me")
        state.snap,state.view=snap,view
        for change in (patch.object(battle,"time",clock),patch.object(battle,"turn_owner",lambda f,*a,**k:state.owner),
                       patch.object(battle.level_badge,"mp_value",lambda f:state.mp),
                       patch.object(battle.play,"owns_turn",lambda f:True)):
            change.start()
            self.addCleanup(change.stop)
        return state

    def test_an_answer_in_time_is_confirmed_as_before(self):
        game=self.game(.2)
        after,moved=game.view().settle(game.snap(),3)
        self.assertEqual((after,moved),(1,True))
        self.assertIsNone(game.watch.late_walk)

    def test_a_late_answer_counts_once_the_battler_stands_still(self):
        game=self.game(1.45)
        self.assertEqual(game.view().settle(game.snap(),3),(3,False))
        view=game.view()                                        # every plan has a view of its own
        self.assertFalse(view.late_walk(game.snap()))           # no answer yet
        self.assertTrue(view.walk_pending())                    # so the turn stays open
        while game.now<101.5:
            frame=game.snap()
        self.assertTrue(view.late_walk(frame))
        self.assertGreaterEqual(game.now,100+1.45+.6)           # not before the walk was over
        self.assertLess(game.now,100+1.45+.6+.6)
        self.assertEqual(game.events[-1][0],"walk confirmed late")
        self.assertFalse(view.late_walk(game.snap()))           # only once
        self.assertFalse(view.walk_pending())

    def test_a_refused_walk_holds_the_turn_for_a_moment_only(self):
        game=self.game(99)
        view=game.view()
        self.assertEqual(view.settle(game.snap(),3),(3,False))
        self.assertTrue(view.walk_pending())
        while game.now<100+battle.WALK_ANSWER+.1:
            self.assertFalse(view.late_walk(game.snap()))
        self.assertFalse(view.walk_pending())

    def test_a_turn_that_ended_leaves_nothing_open(self):
        game=self.game(99)
        view=game.view()
        frame=game.snap()
        game.owner="ally"
        view.settle(frame,3)
        self.assertFalse(view.walk_pending())

    def test_the_plan_starts_over_from_the_new_tile(self):
        action=adaptive_combat.AdaptiveTurn()
        action.blocked.add((0,-2))
        action.partner_tile=(0,0)
        phase=SimpleNamespace(own=lambda f:True,late_walk=lambda f:True)
        self.assertTrue(action.act(None,4,{(1,-3):{}},phase))
        self.assertEqual((action.blocked,action.partner_tile),(set(),None))

    def test_no_pass_while_a_walk_waits_for_its_answer(self):
        action=SimpleNamespace(end_reason=adaptive_combat.NO_HIGHLIGHTED_TARGET,turn=4,ready_to_end=lambda *a:True,under_crown={})
        waiting=[True]
        phase=SimpleNamespace(capture=lambda:"frame",pp=lambda f:6,mp=lambda f:3,walk_pending=lambda:waiting[0])
        with patch.object(battle,"retry_attack_before_pass",return_value=False):
            self.assertIsNone(battle.finish_turn_frame(action,phase,None,None))
            waiting[0]=False
            self.assertEqual(battle.finish_turn_frame(action,phase,None,None),"frame")


if __name__=="__main__":
    unittest.main()
