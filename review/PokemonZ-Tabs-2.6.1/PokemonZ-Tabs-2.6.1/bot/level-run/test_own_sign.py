"""The bubble of a paralysis beside her is no creature, and a lasting status is worth a visit to the healer."""
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

import cave_look
import coast
import own_sign
import rainbow_lodge as lodge

HERE = Path(__file__).with_name("fixtures")


def picture():
    return Image.open(HERE / "cave-own-bubble.png").convert("RGB")


def setUpModule():
    """No game runs here, and nobody asks one whether a fight has begun."""
    import rainbow_lodge
    quiet = patch.object(rainbow_lodge, "fighting", return_value=False)
    quiet.start()
    unittest.addModuleCleanup(quiet.stop)


class Bubble(unittest.TestCase):
    def test_is_not_a_creature(self):
        self.assertTrue(own_sign.shown(picture()))
        found = [spot for spot, _ in cave_look.figures(picture())]
        self.assertNotIn((1, 0), found)
        self.assertIn((11, -1), found)

    def test_ground_alone_is_no_bubble(self):
        frame = np.asarray(picture()).copy()
        frame[own_sign.BOX] = (24, 72, 112)
        self.assertFalse(own_sign.shown(Image.fromarray(frame)))


class RagingRocks(unittest.TestCase):
    PAGE = "Raging Rocks\r\nKnock out a few Magnemites, I guess I'll be grabbing the Magnemite by the arm! \r\nKill Count: Magnemite 0/7"

    def frame(self, name="cave-magnemite"):
        frame = Image.open(HERE / f"{name}.png").convert("RGB")
        frame.info["hud"] = {"map": "Glimmering Cave"}
        return frame

    def test_the_journal_has_a_plan_only_in_the_cave(self):
        self.assertEqual(coast.plan([self.PAGE], True), "Magnemite")
        self.assertIsNone(coast.plan([self.PAGE]))
        self.assertIsNone(coast.plan(["Kill Count: Krabby 0/7"], True))

    def test_magnemite_is_told_from_the_others(self):
        self.assertEqual(lodge.prey(self.frame(), "Magnemite"), [(-3, 2)])
        self.assertEqual(lodge.prey(self.frame("cave-own-bubble"), "Magnemite"), [])
        self.assertTrue(lodge.hunting_ground("Magnemite", "Glimmering Cave"))
        self.assertFalse(lodge.hunting_ground("Magnemite", coast.BEACH))

    def test_the_one_beside_her_is_not_on_her_own_tile(self):
        """13:37:43 to 13:37:51: she stepped away from the Magnemite she was after, three times."""
        for name, spot in (("cave-magnemite-beside", (1, -1)), ("cave-magnemite-left", (0, -1))):
            self.assertEqual(cave_look.kind(self.frame(name), ("Magnemite",)), [spot], name)

    def test_the_chase_goes_on_when_it_stands_at_a_wall(self):
        way = lodge.chase((383, 192), [(-5, -2)], {})           # 13:41:07: she turned away from it here
        self.assertIsNotNone(way)
        self.assertEqual(abs(way[-1][0] - 378) + abs(way[-1][1] - 190), 1)

    def test_the_quest_is_taken_up_and_the_foreman_asked_first_afterwards(self):
        import fast_io
        pages = iter([[self.PAGE]] + [[]] * 6)
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: ["Completed Quests"] if completed else next(pages))
        shot = SimpleNamespace(info={"hud": {"map": "Glimmering Camp"}})
        with patch.object(lodge, "finish_fight"), patch.object(fast_io, "_raw_snap", return_value=shot), \
             patch.object(lodge, "hunt", return_value=True) as hunt, patch.object(lodge, "heal"), \
             patch.object(lodge, "weak", return_value=False), patch.object(lodge, "ask") as ask:
            self.assertFalse(coast.play(game))
        self.assertEqual(hunt.call_args.args[1], "Magnemite")
        self.assertEqual(ask.call_args_list[0].args[1:], ("Miner Machoke", (397, 196)))

    def test_the_round_is_open_and_near_the_healer(self):
        import world_routing as wr
        at = (401, 197)
        for corner in lodge.HUNTS["Magnemite"]["patrol"]:
            way = wr.route(at, corner, 1, verified_origin=True)
            self.assertTrue(way and len(way) <= 26, corner)
            at = corner


class Status(unittest.TestCase):
    def setUp(self):
        self.before, self.bars = dict(lodge._ill), list(lodge._gauges)
        lodge._ill.update(me=False, ally=False, healed=False)
        lodge._gauges[:] = [60, 60]

    def tearDown(self):
        lodge._ill.update(self.before)
        lodge._gauges[:] = self.bars

    def test_ours_send_us_to_the_healer(self):
        for line in ("Tester is affected by the paralysis!", "Ally Paras is hurt by the deadly poison for 3"):
            lodge._ill.update(me=False, ally=False, healed=False)
            lodge.fell_ill([line])
            self.assertTrue(lodge.weak(), line)
            self.assertFalse(lodge.weak(lodge.WORN))       # far from the healer she goes on

    def test_theirs_do_not(self):
        lodge.fell_ill(["Wild Machop is hurt by the poison for 2", "Boss Steelix is affected by the paralysis!",
                        "Ally Paras Paralyzed Wild Riolu!"])
        self.assertFalse(lodge.weak())

    def test_her_bubble_decides_about_her(self):
        lodge.ailing(picture())
        self.assertTrue(lodge.weak())
        for _ in range(7):
            lodge.ailing(Image.new("RGB", (960, 608)))
        self.assertTrue(lodge.weak())                      # a few pictures without it prove nothing
        lodge._ill["healed"] = True                        # the healer was asked: no second visit for the same one
        self.assertFalse(lodge.weak())
        lodge._ill["healed"] = False
        lodge.ailing(Image.new("RGB", (960, 608)))
        self.assertFalse(lodge.weak())


class Attached(unittest.TestCase):
    def test_what_walks_along_is_part_of_her(self):
        attached = lodge.Attached()
        left = [attached((x, 5), [(1, 0), (9 - x, 2)]) for x in range(5)]
        self.assertIn((1, 0), left[0])
        self.assertNotIn((1, 0), left[4])
        self.assertIn((5, 2), left[4])

    def test_standing_still_proves_nothing(self):
        attached = lodge.Attached()
        for _ in range(9):
            self.assertEqual(attached((3, 5), [(1, 0)]), [(1, 0)])


class CaveInfestation(unittest.TestCase):
    PAGE = ("Cave Infestation\r\nOh no! Machops And Tyrogues destroying the cave stop them please... \r\nKill Count:\r\n"
            "Machop 0/5\r\nTyrogue 0/5")

    def setUp(self):
        before = dict(lodge.HUNTS)
        self.addCleanup(lambda: (lodge.HUNTS.clear(), lodge.HUNTS.update(before), lodge._short.clear()))
        lodge._short.clear()

    def frame(self):
        frame = Image.open(HERE / "cave-tyrogue-machop.png").convert("RGB")
        frame.info["hud"] = {"map": "Glimmering Cave"}
        return frame

    def test_the_journal_alone_makes_the_hunt(self):
        self.assertEqual(coast.plan([self.PAGE], True), "Machop")
        self.assertIsNone(coast.plan([self.PAGE], False))
        self.assertEqual(lodge.HUNTS["Machop"]["species"], ("Machop", "Tyrogue"))
        self.assertEqual(lodge.progress(lodge.about([self.PAGE], "Machop")), ("Cave Infestation", 0, 10))
        self.assertEqual(lodge.prey(self.frame(), "Machop"), [(0, -3), (-3, -3), (-9, -4)])
        lodge.progress([self.PAGE.replace("Machop 0/5", "Machop 5/5")])
        self.assertEqual(lodge.prey(self.frame(), "Machop"), [(-3, -3), (-9, -4)])      # only who is still missing

    def test_somebody_who_does_not_live_in_the_cave_is_not_hunted_there(self):
        self.assertEqual(coast.plan(["Night Shift\r\nx\r\nKill Count: Geodude 2/7"], True), None)      # not a cave dweller

    def test_a_kind_without_a_picture_is_one_we_cannot_name(self):
        lodge.HUNTS["Geodude"] = dict(lodge.HUNTS["Magnemite"], species=("Geodude",))
        self.addCleanup(lodge.HUNTS.pop, "Geodude", None)
        self.assertEqual(lodge.prey(self.frame(), "Geodude"), [])
        with patch.dict(cave_look.KINDS):
            del cave_look.KINDS["Aron"]
            self.assertEqual(lodge.prey(self.frame(), "Geodude"), [(-1, -1)])

    def test_a_large_one_with_the_same_colors_is_no_machop(self):
        frame = self.frame()
        x, y = 476 + 32 * (0 - 3), 246 + 16 * (0 + 3)                       # where the Machop stands
        box = x - 20, y - 34, x + 20, y + 6
        self.assertIn((0, -3), cave_look.kind(frame, ("Machop",)))
        body = frame.crop(box).resize((50, 50), Image.Resampling.NEAREST)
        frame.paste(body, (x - 25, y - 42))
        self.assertEqual(cave_look.kind(frame, ("Machop",)), [])


class BossesAreForAPerson(unittest.TestCase):
    TEMPERED = "Tempered Fight\r\nDefeat the Steelix! That simple! \r\nKill Count: Steelix 0/1"
    CHOICE = ["No", "Yes"]

    def talk(self, pages):
        """Press through a conversation. (buttons pressed, what the person is told)"""
        import play, talk
        pages = [("Foreman Machoke says: " + text, buttons) for text, buttons in pages]
        now = [0]
        def press(button):
            now[0] += 1
            return True
        told = None
        with patch.object(lodge, "_offers", {}), patch.object(lodge, "settled", side_effect=lambda page: page), \
                patch.object(talk, "dialog", side_effect=lambda: pages[now[0]] if now[0] < len(pages) else ("", [])), \
                patch.object(play, "press_button", side_effect=press) as pressed:
            try:
                lodge.converse(SimpleNamespace(event=Mock()), "Miner Machoke", pages[0], True)
            except lodge.Choice as e:
                told = str(e)
        return [c.args[0] for c in pressed.call_args_list], told

    def test_steelix_named_a_page_earlier_is_turned_down(self):
        pressed, told = self.talk([
            ("Uh oh, I think we figured what's been going on here.", ["Ok"]),
            ("The Onyx that we thought we lost seemed to have evolved into an angry Steelix.", ["Ok"]),
            ("We are so close to breaking through to the end of this cave, you gotta deal with him first before we can finish.",
             self.CHOICE)])
        self.assertEqual(pressed, ["Ok", "Ok", "No"])
        self.assertIn("Steelix", told)
        self.assertIn("Please have a look", told)

    def test_a_fight_with_somebody_unnamed_is_turned_down(self):
        for text in ("You gotta deal with him first.", "Can you take him out?", "Will you take out that brute?"):
            pressed, told = self.talk([(text, self.CHOICE)])
            self.assertEqual(pressed, ["No"], text)
            self.assertIn("without a name", told)

    def test_quests_about_ordinary_ones_are_still_taken(self):
        pressed, told = self.talk([
            ("It's all these Machop and Tyrogues from the cave! They spooking the Magnemites", ["Ok"]),
            ("I think it's time to eliminate some of these pests, what cha think?", self.CHOICE),
            ("Let's see, just get rid of 5 Machops and 5 Tyrogues, the rest will get the message!", ["Ok"])])
        self.assertEqual((pressed, told), (["Ok", "Yes", "Ok"], None))
        self.assertIsNone(lodge.against("Mama Kingler", ["Mama Kingler says: Teach my Krabbies some manners"]))
        self.assertIn("Machamp", lodge.against("Miner Machoke", ["Get rid of 5 Machops and the Machamp"]))

    def setUp(self):
        switch = patch.object(lodge, "bosses_wanted", return_value=False)      # whatever this computer's settings say
        switch.start()
        self.addCleanup(switch.stop)

    def test_with_the_switch_on_she_goes_for_the_boss_she_knows(self):
        with patch.object(lodge, "bosses_wanted", return_value=True):
            self.assertEqual(coast.plan([self.TEMPERED], True), "Steelix")
            self.assertIsNone(coast.for_a_person([self.TEMPERED]))
            self.assertIsNone(coast.plan([self.TEMPERED.replace("Steelix", "Machamp")], True))

    def test_no_open_quest_leads_to_a_boss(self):
        before = dict(lodge.HUNTS)
        for page in (self.TEMPERED, self.TEMPERED.replace("Steelix", "Machamp"), "Both\r\nKill Count:\r\nMachop 0/5\r\nAggron 0/1"):
            self.assertIsNone(coast.plan([page], True), page)
            self.assertTrue(coast.for_a_person([page]), page)
        self.assertEqual(lodge.HUNTS, before)
        self.assertIsNone(coast.for_a_person([CaveInfestation.PAGE, RagingRocks.PAGE]))

    def test_with_such_a_quest_open_she_waits_beside_the_healer(self):
        import fast_io
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: [self.TEMPERED])
        shot = SimpleNamespace(info={"hud": {"map": "Glimmering Camp"}})
        with patch.object(lodge, "finish_fight"), patch.object(fast_io, "_raw_snap", return_value=shot), \
                patch.object(lodge, "hunt") as hunt, patch.object(lodge, "heal") as heal, patch.object(lodge, "ask") as ask:
            self.assertFalse(coast.play(game))
        self.assertEqual((hunt.call_count, ask.call_count, heal.call_count), (0, 0, 1))
        self.assertIn("Steelix", game.status.call_args.args[0])


if __name__ == "__main__":
    unittest.main()
