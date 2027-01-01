"""Choosing and equipping a stronger move, from the texts of a real Skills window. No game input."""
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ["PZ_CLIENT"] = "tabs"
HERE = Path(__file__).resolve().parent
sys.path[:0] = [str(HERE), str(HERE.parent / "levels")]
import move_bar
from element_matchups import move_type


def row(name, pp, power, accuracy=100, text="Deals damage."):
    return [name, "PP", str(pp), "Power", str(power), "Accuracy", str(accuracy), text]


LEECH = "Leeches 50% of the damage dealt."
SKILLS = [row("Attack", 5, 50), row("Absorb", 3, 20, text=LEECH), row("Growth", 4, 0), row("Water Sport", 4, 0),
          row("Stun Spore", 5, 0, 75), row("Mega Drain", 3, 40, text=LEECH), row("Magical Leaf", 4, 60),
          row("Giga Drain", 5, 75, text=LEECH)]
KIND = lambda name: move_type(name, None)


class MoveBar(unittest.TestCase):
    def setUp(self):
        self.known = [move_bar.read_row(r) for r in SKILLS]

    def test_stronger_drain_replaces_the_move_that_does_nothing_here(self):
        plan = move_bar.choose(["Attack", "Absorb", "Growth", "Water Sport"], self.known, {"Grass", "Poison"}, KIND)
        self.assertEqual(plan, ("Mega Drain", 4))

    def test_a_good_bar_is_left_alone(self):
        self.assertIsNone(move_bar.choose(["Attack", "Absorb", "Growth", "Mega Drain"], self.known, {"Grass", "Poison"}, KIND))

    def test_weaker_move_of_the_same_type_makes_room_when_nothing_is_idle(self):
        known = self.known + [move_bar.read_row(row("Energy Ball", 3, 90))]
        bar, why = ["Attack", "Absorb", "Growth", "Mega Drain"], {}
        go = lambda far, **more: move_bar.choose(bar, known, {"Grass"}, KIND, reach=lambda name: {"Energy Ball": far, "Attack": 1}.get(name, 2), **more)
        self.assertEqual(go(2), ("Energy Ball", 2))
        self.assertIsNone(go(1))                           # an attack only goes for one that reaches as far
        self.assertIsNone(go(None, left_out=why))
        self.assertEqual(why, {"Energy Ball": "its reach is not known"})

    def test_petal_blizzard_does_not_take_the_place_of_magical_leaf(self):
        """2026-12-26 21:02:46, level 50. Leaf was the only attack over three tiles; Blizzard hits everybody around the user."""
        known = [move_bar.read_row(r) for r in (*SKILLS, row("Toxic", 6, 0, 90), row("Petal Blizzard", 6, 90), row("Petal Dance", 5, 120))]
        for r in known:
            r["leech"] = False                             # as the window was read that evening: 120 a turn for Mega Drain
        bar, why = ["Attack", "Toxic", "Magical Leaf", "Mega Drain"], {}
        for on in ((), {"toxic"}):
            self.assertIsNone(move_bar.choose(bar, known, {"Grass", "Poison"}, KIND, off={"gigadrain"}, on=on, left_out=why))
        self.assertIn("Petal Blizzard", why)
        # On the bar already, it goes again, unless the player put it there.
        bar[2] = "Petal Blizzard"
        self.assertEqual(move_bar.choose(bar, known, {"Grass", "Poison"}, KIND, off={"gigadrain"}), ("Magical Leaf", 3))
        self.assertIsNone(move_bar.choose(bar, known, {"Grass", "Poison"}, KIND, off={"gigadrain"}, on={"petalblizzard"}))
        self.assertEqual([move_bar.reach_of(n) for n in ("Magical Leaf", "Mega Drain", "Petal Blizzard")], [3, 2, None])

    def test_moves_that_lock_or_hit_everybody_are_never_put_on(self):
        good = ["Attack", "Giga Drain", "Magical Leaf", "Mega Drain"]
        for risk in (row("Petal Dance", 3, 120), row("Outrage", 3, 120),
                     row("Wild Storm", 3, 120, text="Attacks for two to three turns. The user then becomes confused."),
                     row("Quaking", 3, 120, text="Hits everyone adjacent to the user.")):
            with self.subTest(risk=risk[0]):
                known = self.known + [move_bar.read_row(risk)]
                self.assertIsNone(move_bar.choose(good, known, {"Grass"}, KIND))
        self.assertFalse(move_bar.read_row(row("Confusion", 4, 50, text="Has a chance to confuse the target."))["risky"])
        known = self.known + [move_bar.read_row(row("Petal Dance", 5, 120))]
        bar = ["Attack", "Giga Drain", "Petal Dance", "Mega Drain"]
        self.assertEqual(move_bar.choose(bar, known, {"Grass"}, KIND), ("Magical Leaf", 3))
        self.assertIsNone(move_bar.choose(bar, known, {"Grass"}, KIND, on={"petaldance"}))      # put on by hand

    def test_without_a_description_the_names_protect_the_partner(self):
        """2026-12-26: the Skills window gave PP, power and accuracy only, for every move and so for every Pokemon."""
        bare = lambda name, pp, power: move_bar.read_row([name, "PP", str(pp), "Power", str(power), "Accuracy", "100"])
        known = [bare("Attack", 5, 50), bare("Bite", 4, 60), bare("Splash", 4, 0), bare("Tackle", 3, 40)]
        bar = [r["name"] for r in known]
        for name in ("Explosion", "Earthquake", "Discharge", "Surf", "Hyper Beam", "Petal Blizzard", "Outrage"):
            with self.subTest(move=name):
                self.assertIsNone(move_bar.choose(bar, known + [bare(name, 4, 150)], {"Normal"}, KIND))
        self.assertEqual(move_bar.choose(bar, known + [bare("Crunch", 4, 80)], {"Dark"}, KIND), ("Crunch", 3))
        self.assertEqual(bare("Bite", 4, 60)["says"], "")
        self.assertTrue(bare("Mega Drain", 3, 40)["leech"])
        self.assertEqual([move_bar.spreads(n) for n in ("Bite", "Mega Drain", "Hydro Pump", "Surf")], [False, False, True, True])

    def test_choices_made_by_hand_stand(self):
        note = dict(bar=["attack", "growth", "magicalleaf", "megadrain"], off=[], on=[])
        off, on = move_bar.by_hand(["Attack", "Growth", "Magical Leaf", "Absorb"], note)
        self.assertEqual((off, on), ({"megadrain"}, {"absorb"}))
        self.assertIsNone(move_bar.choose(["Attack", "Growth", "Magical Leaf", "Absorb"],
                                          [r for r in self.known if r["name"] != "Giga Drain"], {"Grass"}, KIND, off, on))
        later = dict(bar=["attack", "growth", "magicalleaf", "absorb"], off=sorted(off), on=sorted(on))
        self.assertEqual(move_bar.by_hand(["Attack", "Growth", "Magical Leaf", "Mega Drain"], later), ({"absorb"}, {"megadrain"}))
        self.assertEqual(move_bar.by_hand(["Attack", "Growth"], {}), (set(), set()))

    def test_a_whole_visit_reads_again_and_remembers(self):
        import tempfile
        import fast_io, tabs_io, adaptive_combat
        from PIL import Image
        view = Image.new("RGB", (960, 608)); view.info["hud"] = {"playerSpecies": "Roselia"}
        bar = ["Attack", "Giga Drain", "Magical Leaf", "Mega Drain"]
        partly = [r for r in SKILLS if r[0] != "Mega Drain"]
        with tempfile.TemporaryDirectory() as folder, patch.object(fast_io, "_raw_snap", return_value=view), \
                patch.dict(os.environ, LOCALAPPDATA=folder), \
                patch.object(adaptive_combat, "decode_title", side_effect=lambda pixels, point: bar[adaptive_combat.SLOTS.index(point)]), \
                patch.object(tabs_io, "call", side_effect=[partly, SKILLS, SKILLS]) as call:
            game = SimpleNamespace(event=Mock())
            move_bar._checked["level"] = None
            move_bar.improve(game, lambda: 44)
            self.assertEqual(call.call_count, 2)
            self.assertEqual(game.event.call_args_list[0].kwargs["unread"], [])
            bar[3] = "Absorb"
            move_bar._checked["level"] = None
            move_bar.improve(game, lambda: 44)
            self.assertEqual(game.event.call_args.kwargs["kept_off"], ["megadrain"])
            self.assertEqual(call.call_count, 3)               # nothing was equipped

    def test_unread_moves_change_nothing(self):
        self.assertIsNone(move_bar.choose(["Attack", "", "Growth", "Water Sport"], self.known, {"Grass"}, KIND))
        self.assertIsNone(move_bar.choose(["Attack", "Absorb", "Growth", "Tackle"], self.known, {"Grass"}, KIND))
        self.assertIsNone(move_bar.read_row(["Attack", "PP", "?"]))

    def test_checked_once_per_level_and_a_failure_is_only_logged(self):
        import fast_io, tabs_io
        from PIL import Image
        game = SimpleNamespace(event=Mock())
        view = Image.new("RGB", (960, 608)); view.info["hud"] = {}
        move_bar._checked["level"] = None
        with patch.object(fast_io, "_raw_snap", return_value=view), \
                patch.object(tabs_io, "call", side_effect=RuntimeError("The Skills window did not open.")) as call:
            self.assertFalse(move_bar.improve(game, lambda: 33))
            self.assertFalse(move_bar.improve(game, lambda: 33))
            self.assertFalse(move_bar.improve(game, Mock(side_effect=RuntimeError("no answer"))))
        self.assertEqual((call.call_count, game.event.call_count), (1, 1))
        self.assertEqual(game.event.call_args.args[0], "move bar not checked")


if __name__ == "__main__":
    unittest.main()
