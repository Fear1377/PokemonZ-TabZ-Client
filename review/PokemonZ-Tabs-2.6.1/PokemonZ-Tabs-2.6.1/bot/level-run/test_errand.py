"""Requests from a board. The journal is the one of 2026-12-24, 14:28."""
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import campaign
import coast
import errand
import nav
from campaign_state import Stage, journal_progress

TEMPERED = "Tempered Fight\r\nDefeat the Steelix! That simple! \r\nKill Count: Steelix 0/1"


def cave_resources(paras=0, pidgey=0, diglett=0, heading="Kill Count:\r\n"):
    return ("Cave Resources\r\nThe cave is dark and in need of resources.\r\n"
            f"{heading}Paras {paras}/7\r\nPidgey {pidgey}/10\r\nDiglett {diglett}/7")


class Journal(unittest.TestCase):
    def test_each_kind_is_counted_on_its_own(self):
        for heading in ("Kill Count:\r\n", "Kill Count: "):
            pages = [TEMPERED, cave_resources(3, 4, 0, heading)]
            self.assertEqual(errand.find(pages), ("Cave Resources", {"Paras": (3, 7), "Pidgey": (4, 10), "Diglett": (0, 7)}))
            self.assertEqual(journal_progress(pages, Stage("Cave Resources", "Paras", 7, (), ())), 3)
            self.assertEqual(journal_progress(pages, Stage("Cave Resources", "Diglett", 7, (), ())), 0)
            self.assertEqual(journal_progress(pages, Stage("Cave Resources", "Pidgey", 10, (), ())), 4)

    def test_other_quests_are_left_alone(self):
        for page in (TEMPERED, "Pretty Birdy\r\nx\r\nKill Count: Pidgey 2/10", "Raging Rocks\r\nx\r\nKill Count: Magnemite 0/7", "", None):
            self.assertIsNone(errand.find([page]), page)

    def test_the_cave_is_not_searched_for_paras(self):
        import rainbow_lodge as lodge
        before = dict(lodge.HUNTS)
        self.assertEqual(coast.plan([cave_resources()], True), "Diglett")          # the only kind searched for
        self.assertIsNone(coast.plan([cave_resources(diglett=7)], True))
        self.assertIsNone(coast.plan(["Other\r\nx\r\nKill Count:\r\nParas 0/7\r\nPidgey 0/10"], True))
        self.assertEqual(lodge.HUNTS, before)


class Request(unittest.TestCase):
    def play(self, pages, objective=None, where=campaign.TOWN):
        """Every objective wins one fight, unless told otherwise. (run, kinds hunted, what the person is told)"""
        done = {"Paras": 0, "Pidgey": 0}
        hunted = []
        with tempfile.TemporaryDirectory() as folder:
            run = campaign.Campaign(Path(folder), "quests")
            def read(completed=False):
                rows = pages(done)
                if run.state:
                    run.state.observe(rows, run.stage)
                return rows
            def fight(attempts):
                self.assertTrue(run.main.strong)
                hunted.append(run.stage.species)
                done[run.stage.species] += 1
                read()
            run.read, run.restore, run.heal, run.status = read, Mock(), Mock(return_value=True), Mock()
            run.battle, run.objective = Mock(), objective or fight
            with patch.object(errand.time, "sleep"), patch.object(errand.fast_io, "_raw_snap"), \
                    patch.object(campaign, "hud", return_value=where):
                found = errand.play(run)
        return run, hunted, found

    def test_paras_then_pidgey_then_the_player(self):
        run, hunted, found = self.play(lambda done: [TEMPERED, cave_resources(done["Paras"], done["Pidgey"])])
        self.assertTrue(found)
        self.assertEqual(hunted, ["Paras"] * 7 + ["Pidgey"] * 10)
        self.assertIn("Diglett 0/7", run.status.call_args.args[0])
        self.assertIn("Please have a look", run.status.call_args.args[0])
        self.assertEqual((run.heal.call_count, run.main.strong), (1, False))

    def test_a_full_count_only_asks_to_hand_it_in(self):
        run, hunted, found = self.play(lambda done: [TEMPERED, cave_resources(7, 10, 7)])
        self.assertEqual((found, hunted, run.restore.call_count), (True, [], 0))
        self.assertIn("hand it in", run.status.call_args.args[0])

    def test_with_nothing_left_we_know_the_way_to_other_quests_go_on(self):
        """2026-12-26 17:34:55: Diglett alone was open, and every run on the mainland ended after 15 seconds."""
        for where, walks in ((campaign.TOWN, 0), (campaign.PASS, 1)):
            run, hunted, found = self.play(lambda done: [TEMPERED, cave_resources(14, 12)], where=where)
            self.assertEqual((found, hunted, run.restore.call_count, run.heal.call_count), (False, [], walks, walks), where)

    def test_nothing_is_done_for_a_boss(self):
        run, hunted, found = self.play(lambda done: [TEMPERED])
        self.assertEqual((found, hunted, run.restore.call_count), (False, [], 0))

    def test_standing_still_ends_in_a_retry(self):
        with self.assertRaises(campaign.Retry):
            self.play(lambda done: [cave_resources()], objective=lambda attempts: None)

    def test_only_a_boss_keeps_us_from_a_wanted_one(self):
        path = campaign.RunNav.__new__(campaign.RunNav)
        path.missed_contacts, path.pos, path.name, path.scene = {}, (0, 0), "elsewhere", campaign.FOREST
        x, y = next((x, y) for x in range(300, 700) for y in range(150, 400) if campaign.relative(x, y) == (2, 1))
        for other, strong, seen in (("Weedle", False, False), ("Weedle", True, True), ("Beedrill", True, False), ("Vespiquen", True, False)):
            path.strong = strong
            path.known_sightings = lambda: [("Paras", x, y), (other, x + 60, y)]
            self.assertEqual(path.target("Paras") is not None, seen, (other, strong))

    def test_one_beside_us_is_tried_again_after_a_miss(self):
        """2026-12-26 17:22:03: one missed step, and she walked off with the Pidgey still beside her."""
        from unittest.mock import Mock, patch
        for hits, tries in (([True], 1), ([False, True], 2), ([False] * 3, 3)):
            run = campaign.Campaign.__new__(campaign.Campaign)
            run.quest_patrols, run.state, run.hunt_needs_healing = {}, Mock(phase="hunt"), lambda *a: False
            run.path = Mock()
            run.path.target.return_value = (0, 1, 500, 250, (10, 188))
            run.engage_contact = Mock(side_effect=hits)
            with patch.object(campaign.nav, "nav_day", side_effect=lambda frame: frame), patch.object(campaign.time, "sleep"):
                run.patrol((1, 187), "Pidgey")
            self.assertEqual(run.engage_contact.call_count, tries)
            self.assertEqual([c.kwargs["again"] for c in run.engage_contact.call_args_list], [True, True, False][:tries])


if __name__ == "__main__":
    unittest.main()
