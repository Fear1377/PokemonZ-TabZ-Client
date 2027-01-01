"""Rainbow Lodge travel, reef light and quest hunting on saved views. No game input."""
import os
from pathlib import Path
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

os.environ["PZ_CLIENT"] = "tabs"
import coral_reef as reef
import nav
import pink_coral
import rainbow_lodge as lodge
import reef_light
import world_routing as wr

HERE = Path(__file__).resolve().parent
SUNSET = np.array([255, 160, 70], np.float32)


def view(name, area):
    if name.startswith("lodge"):
        frame = Image.new("RGB", (960, 608))
        frame.paste(Image.open(HERE / "atlas" / f"{name}.png").convert("RGB"), nav.VIEW[:2])
    else:
        frame = Image.open(HERE / "atlas" / f"{name}.png").convert("RGB")
    frame.info["hud"] = {"map": area}
    return frame


def shaded(frame, gain, sunset=0):
    """Dim a daytime view, then add the game's sunset: none down to row 268, then steadily more."""
    a = np.asarray(frame).astype(np.float32) * gain
    mix = (np.clip((np.arange(frame.height) - 268) / 172, 0, 1) * sunset).astype(np.float32)[:, None, None]
    out = Image.fromarray(np.rint(a * (1 - mix) + SUNSET * mix).astype(np.uint8))
    out.info.update(frame.info)
    return out


def setUpModule():
    """No game runs here, and nobody asks one whether a fight has begun."""
    quiet = patch.object(lodge, "fighting", return_value=False)
    quiet.start()
    unittest.addModuleCleanup(quiet.stop)
    # Nor the settings of whoever plays on this computer: with "boss_quests" switched on for a live run, a test failed here.
    folder = tempfile.TemporaryDirectory()
    unittest.addModuleCleanup(folder.cleanup)
    own = patch.dict(os.environ, LOCALAPPDATA=folder.name)
    own.start()
    unittest.addModuleCleanup(own.stop)


class Light(unittest.TestCase):
    def test_position_is_the_same_by_day_evening_and_sunset(self):
        recorded = view("fixture-caelum", lodge.EAST)      # a real sunset
        self.assertAlmostEqual(reef_light.gain_of(recorded), .853, 2)
        self.assertEqual(lodge.sure(lodge.scores(recorded)), (37, 372))
        frame = reef_light.bright(recorded)
        for gain, sunset in ((1, 0), (.853, 0), (.7, 0), (.853, .29)):
            with self.subTest(gain=gain, sunset=sunset):
                self.assertEqual(lodge.sure(lodge.scores(shaded(frame, gain, sunset))), (37, 372))

    def test_rock_filling_the_view_is_not_taken_for_the_floor(self):
        recorded = view("fixture-rock-corner", lodge.EAST)     # sunset, the real floor is a thin strip
        self.assertEqual(lodge.sure(lodge.scores(recorded)), (92, 315))
        self.assertAlmostEqual(reef_light.gain_of(recorded), .853, 1)
        frame = reef_light.bright(recorded)
        for gain, sunset in ((1, 0), (.5, 0), (.853, .29)):
            with self.subTest(gain=gain, sunset=sunset):
                self.assertEqual(lodge.sure(lodge.scores(shaded(frame, gain, sunset))), (92, 315))

    def test_creatures_in_sight_are_found_and_walked_around(self):
        recorded = view("fixture-rock-corner", lodge.EAST)
        seen = lodge.crowd(recorded)
        self.assertEqual(len(seen), 2)                          # a Carvanha and a Tentacool, no rock or plant
        self.assertEqual(set(lodge.crowd(lodge.bright(recorded))), set(seen))
        start, goal = (104, 283), (112, 285)
        plain = lodge.wr.route(start, goal, 0, verified_origin=True)
        middle = plain[len(plain) // 2]
        risks = lodge.dangers(start, [(middle[0] - start[0], middle[1] - start[1])])
        around = lodge.wr.route(start, goal, 0, verified_origin=True, risks=risks)
        self.assertGreater(max(risks.get(t, 0) for t in plain), 9)
        self.assertLess(max(risks.get(t, 0) for t in around), 9)

    def test_steps_away_from_a_creature_that_comes_closer(self):
        # The four places where waiting ended in a fight on the way to Gyarados, with what was in sight there.
        for pos, found in (((79, 375), [(-2, 1), (1, -1), (1, -2)]), ((96, 345), [(-1, 3), (1, 2), (2, -3)]),
                           ((96, 304), [(-3, 3), (1, -3)]), ((102, 295), [(-3, 1), (1, -1), (0, -2)])):
            way = lodge.step_aside(pos, found)
            self.assertIsNotNone(way, pos)
            gap = lambda tile: min(abs(tile[0] - pos[0] - u) + abs(tile[1] - pos[1] - v) for u, v in found)
            self.assertGreater(gap(way[-1]), gap(pos))
            self.assertLessEqual(len(way), 6)
        self.assertIsNone(lodge.step_aside((96, 304), []))

    def test_picture_without_reef_floor_is_not_changed_or_located(self):
        blank = Image.new("RGB", (960, 608), (90, 90, 90))
        blank.info["hud"] = {"map": reef.AREA}
        self.assertIs(reef_light.bright(blank), blank)
        self.assertEqual(lodge.scores(blank), [])
        self.assertEqual(list(reef.fish(blank)), [])
        self.assertIsNone(reef.locate(blank))


class Lodge(unittest.TestCase):
    def test_lodge_position_from_a_shifted_and_darker_view(self):
        walker = nav.Nav("test", persist=False)
        for x, y in ((17, 369), (10, 375)):
            frame = view(f"lodge-view-{x}-{y}", lodge.LODGE)
            for du, dv in ((0, 0), (-1, 0), (0, -2)):
                dx, dy = nav.px(du, dv)
                moved = Image.fromarray(np.roll(np.asarray(frame), (-dy, -dx), (0, 1)))
                moved.info.update(frame.info)
                self.assertEqual(lodge.lodge_tile(walker, shaded(moved, .8))[0], (x + du, y + dv))

    def test_healer_giver_hunting_ground_and_wave_rider_chamber_are_connected(self):
        at = (17, 369)
        for goal in (lodge.HEALER[1], (34, 371), (37, 373), (36, 377), (19, 371), lodge.CHAMBER):
            route = wr.route(at, goal, 1, verified_origin=True)
            self.assertTrue(route, goal)
            at = route[-1]


class Quests(unittest.TestCase):
    def test_progress_reads_one_open_quest_only(self):
        page = "Perilous Waters\r\nDefeat Carvanha\r\nKill Count: Carvanha 3/7"
        self.assertEqual(lodge.progress([page]), ("Perilous Waters", 3, 7))
        for pages in (None, [], [page, page]):
            self.assertEqual(lodge.progress(pages), (None, None, None))

    def test_two_species_are_counted_together_and_only_the_missing_one_is_chased(self):
        page = "Poison & Light\r\nThe Qwilfish and Chinchou are in cahoots! \r\nKill Count:\r\nQwilfish {}/5\r\nChinchou {}/5"
        seen = {"Qwilfish": [(2, 0)], "Chinchou": [(1, 0)]}
        with patch.object(lodge, "_short", set()), patch.object(lodge, "spot", lambda f, k: seen[k]):
            self.assertEqual(lodge.progress([page.format(2, 1)]), ("Poison & Light", 3, 10))
            self.assertEqual(lodge.prey(None, "Qwilfish"), [(1, 0), (2, 0)])
            self.assertEqual(lodge.progress([page.format(2, 7)]), ("Poison & Light", 7, 10))
            self.assertEqual(lodge.prey(None, "Qwilfish"), [(2, 0)])
            self.assertEqual(next(k for k in lodge.HUNTS if k.lower() in page.lower()), "Qwilfish")

    def test_start_in_a_straight_corridor_takes_the_best_neighbour(self):
        near = [(.964, (54, 374)), (.961, (53, 374)), (.959, (55, 374))]
        self.assertEqual(lodge.sure(near), (54, 374))
        self.assertIsNone(lodge.sure(near, .72, .05))
        self.assertIsNone(lodge.sure([near[0], (.961, (3, 374))]))
        self.assertIsNone(lodge.sure([(.80, (5, 5)), (.79, (5, 6))]))

    def test_health_survives_a_restart_and_decides_when_to_heal(self):
        import os, tempfile
        from unittest.mock import Mock, patch
        import rainbow_lodge as lodge
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, PZ_RUN_DIRECTORY=folder):
            emit = lodge.watching(Mock())
            lodge.keep([])
            self.assertFalse(lodge.weak())
            emit("turn", hp=[60, 58])
            emit("scene", mode="field", health=.4)
            self.assertTrue(lodge.weak())
            self.assertEqual(lodge._saved(), [24, 58])
            emit("turn", hp=[60, 58])
            emit("own battler fainted", who="partner")
            emit("scene", mode="field", health=1.0)
            self.assertEqual(lodge._saved(), [60])
            self.assertTrue(lodge.weak())
            lodge.keep([])

    def test_only_known_hunts_and_free_healing_are_accepted(self):
        hunt = "Especially the Carvanhas around here, could you defeat 7 of them?"
        heal = "If you would like, I could heal you in a jiff!"
        for name, text, buttons, expected in (
                ("Manaphy", hunt, ["No", "Yes"], "Yes"),
                ("Manaphy", hunt.replace("Carvanha", "Gyarado"), ["No", "Yes"], None),
                ("Manaphy", hunt + " It will cost 100 gold.", ["No", "Yes"], None),
                ("Happiny", heal, ["No Thanks", "Yes"], "Yes"),
                ("Stranger", heal, ["No Thanks", "Yes"], None),
                ("Stranger", "Do you want to trade?", ["No", "Yes"], None),
                ("Tentacruel", "Let'see if we can restore some normality around the Reef.", ["No", "Yes"], "Yes"),
                ("Manaphy", "Could you find Gyarados and have him return to his senses?", ["No", "Yes"], None),
                ("Stranger", "Hello", ["Ok"], "Ok")):
            with self.subTest(name=name, text=text):
                self.assertEqual(lodge.answer(name, text, buttons), expected)

    def test_boss_offer_is_left_to_the_person_and_training_goes_on(self):
        text = "we'll have to find Gyarados and have him return to his senses."
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=[]))
        pressed = []
        import play, talk
        def press(button):
            pressed.append(button)
            return True
        with patch.object(play, "press_button", press), patch.object(talk, "dialog", lambda: (None, [])):
            offer = lambda game, name, tile: name == "Manaphy" and lodge.converse(game, name, (text, ["No", "Yes"]))
            with patch.object(lodge, "ask", offer), patch.object(lodge, "train") as train:
                self.assertTrue(lodge.next_quest(game))
        self.assertEqual(pressed, ["No"])
        self.assertIn("Gyarados", train.call_args.args[1])
        self.assertIsNone(lodge.boss_offer("Stranger", text, ["No", "Yes"]))

    def test_boss_quest_is_accepted_when_allowed_and_unknown_offers_are_declined(self):
        import play, talk
        game, pressed = SimpleNamespace(event=Mock()), []
        with patch.object(play, "press_button", lambda b: pressed.append(b) or True), \
                patch.object(talk, "dialog", lambda: (None, [])), patch.dict(os.environ, {"PZ_BOSS_QUESTS": "1"}):
            lodge._offers.clear()
            lodge.converse(game, "Manaphy", ("we'll have to find Gyarados and have him return to his senses.", ["No", "Yes"]))
            self.assertEqual((pressed, lodge._offers), (["Yes"], {}))
            lodge.converse(game, "Tentacruel", ("Give me gold?", ["Yes", "No"]))
            self.assertEqual(pressed[-1], "No")
            self.assertIn("Give me gold?", lodge._offers["Tentacruel"])
            with self.assertRaises(lodge.Choice):
                lodge.converse(game, "Happiny", ("That will cost 100 gold.", ["Yes", "No Thanks"]))
        lodge._offers.clear()

    def test_boss_hunt_trains_after_two_losses_and_reports_after_the_win(self):
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=["Calm the Sea\nFind Gyarados."]))
        walks = []
        def travel(game, tile, near=None, target=None, until=None):
            walks.append((tile, target))
            if len(walks) <= 2:
                lodge._boss["lost"]["Gyarados"] = len(walks)
            else:
                lodge._boss["won"].add("Gyarados")
        import campaign_state, fast_io
        view = SimpleNamespace(info={"hud": {"map": lodge.LODGE, "level": 32}})
        with patch.object(lodge, "travel", travel), patch.object(lodge, "train") as train, patch.object(lodge, "heal"), \
                patch.object(lodge, "ask") as ask, patch.object(fast_io, "_raw_snap", return_value=view), \
                patch.object(campaign_state, "completed_names", return_value=["Calm the Sea"]):
            self.assertTrue(lodge.hunt(game, "Gyarados", ["Calm the Sea\nFind Gyarados."]))
        self.assertEqual((len(walks), train.call_count, train.call_args.args[3]), (3, 1, 34))
        self.assertEqual(ask.call_args.args[1], "Manaphy")
        lodge._boss["won"].clear(); lodge._boss["lost"].clear()

    def test_a_hurt_team_goes_to_the_healer_before_the_journal_is_read(self):
        """2026-12-23 15:25 and 15:32: she stood among the wild ones with the journal open, and both fights were lost."""
        steps = []
        full, part = ["Oye, Chaos!\nKill Count:\nScyther 5/5"], ["Oye, Chaos!\nKill Count:\nScyther 2/5"]
        pages = [part]
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda **k: steps.append("journal") or pages[0])
        def travel(game, tile, near=None, target=None, until=None):
            steps.append("walk")
            lodge._gauges[:] = [24]
            self.assertTrue(until([]))
        def heal(game):
            steps.append("heal")
            lodge._gauges[:] = [60, 60]
            pages[0] = full
        import campaign_state, fast_io
        view = SimpleNamespace(info={"hud": {"map": "Happy Forest", "level": 42}})
        lodge._gauges[:] = [60, 60]
        with patch.object(lodge, "travel", travel), patch.object(lodge, "heal", heal), patch.object(lodge, "ask"), \
                patch.object(fast_io, "_raw_snap", return_value=view), \
                patch.object(campaign_state, "completed_names", return_value=["Oye, Chaos!"]):
            self.assertTrue(lodge.hunt(game, "Scyther", part))
        self.assertEqual(steps[:3], ["walk", "heal", "journal"])
        lodge._gauges.clear()

    def test_long_trip_to_a_boss_goes_on_with_a_slightly_hurt_partner(self):
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=["Calm the Sea\nFind Gyarados."]))
        turned_back = []
        def travel(game, tile, near=None, target=None, until=None):
            for bars in ([60, 38], [60, 20], [60]):
                lodge._gauges[:] = bars
                turned_back.append(until(game.read()))
            lodge._gauges[:] = [60, 60]
            lodge._boss["won"].add("Gyarados")
        import campaign_state, fast_io
        view = SimpleNamespace(info={"hud": {"map": lodge.LODGE, "level": 32}})
        with patch.object(lodge, "travel", travel), patch.object(lodge, "heal"), patch.object(lodge, "ask"), \
                patch.object(fast_io, "_raw_snap", return_value=view), \
                patch.object(campaign_state, "completed_names", return_value=["Calm the Sea"]):
            lodge.hunt(game, "Gyarados", ["Calm the Sea\nFind Gyarados."])
        self.assertEqual(turned_back, [False, True, True])
        lodge._gauges.clear(); lodge._boss["won"].clear()

    def test_lapras_is_visited_when_the_lodge_has_nothing_new(self):
        import fast_io, play, talk
        area, asked, pressed = ["Rainbow Lodge"], [], []
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda: ["Sea Breeze\nVisit the pier."] if area[0] != lodge.LODGE else [])
        def ask(game, name, tile):
            asked.append((name, tile))
            if name == "Lapras":
                area[0] = "Coral Reef"
            return True
        view = lambda: SimpleNamespace(info={"hud": {"map": area[0]}})
        with patch.object(lodge, "ask", ask), patch.object(fast_io, "_raw_snap", view), patch.object(lodge, "heal"), \
                patch.object(lodge.time, "sleep"), patch.object(lodge.time, "monotonic", iter(range(0, 900, 3)).__next__):
            lodge._offers.clear()
            self.assertTrue(lodge.next_quest(game))
        self.assertEqual(asked[-1], ("Lapras", (-42, 380)))
        path = wr.route((26, 378), (-42, 380), 1, verified_origin=True)
        self.assertEqual(path and path[-1], (-41, 380))
        for text, expected in (("Shall we go on to the next town?", "Yes"), ("Will you battle the boss there?", None),
                               ("That will cost 100 gold.", None)):
            self.assertEqual(lodge.answer("Lapras", text, ["No", "Yes"]), expected)

    def test_the_one_place_lapras_offers_is_taken_only_when_nothing_is_open(self):
        # 2026-12-22 21:29:34: the client stopped on these two buttons and left the box open among wild creatures.
        import play, talk
        page = ("Lapras says: I can travel almost anywhere in the sea!", ["Nowhere", "Tiny Pueblo"])
        for sailing, buttons, expected in ((True, page[1], "Tiny Pueblo"), (False, page[1], "Nowhere"),
                                           (True, ["Aguaverde Village", "Rainbow Lodge", "Tiny Pueblo", "Nowhere"], "Aguaverde Village"),
                                           (True, ["Rainbow Lodge", "Tiny Pueblo", "Nowhere"], "Tiny Pueblo"),
                                           (True, [*page[1], "Elsewhere", "Beyond"], "Nowhere")):
            pressed = []
            with patch.object(play, "press_button", lambda b: pressed.append(b) or True), \
                    patch.object(talk, "dialog", lambda: (None, [])), patch.object(lodge, "_sailing", [sailing]):
                lodge.converse(SimpleNamespace(event=Mock()), "Lapras", (page[0], buttons))
            self.assertEqual(pressed, [expected])
        lodge._offers.clear()
        with patch.object(lodge, "_sailing", [True]):
            for text, buttons, expected in ((page[0] + " Just have to make sure I got the right directions.", page[1], "Tiny Pueblo"),
                                            ("The ride costs a little.", page[1], None),
                                            ("Be careful, you can\u2019t come back!", page[1], None),
                                            (page[0], ["Nowhere", "P$10: Tiny Pueblo"], None)):
                self.assertEqual(lodge.sail("Lapras", text, buttons), expected)

    def test_a_box_that_is_still_filling_is_read_again(self):
        import talk
        early, whole = ("Where to?", ["Nowhere", "Tiny Pueblo"]), ("Where to?", ["Aguaverde Village", "Tiny Pueblo", "Nowhere"])
        with patch.object(talk, "dialog", Mock(side_effect=[whole, whole])), patch.object(lodge.time, "sleep"):
            self.assertEqual(lodge.settled(early), whole)

    def test_won_boss_fight_reaches_the_runner_as_a_win(self):
        emit = lodge.watching(Mock())
        with patch.object(lodge, "keep"):
            emit("scene", mode="field", health=1.0, result="won")
        self.assertEqual(emit.result, "won")

    def test_route_to_the_reef_boss_is_open_and_mapped(self):
        path = wr.route((60, 374), lodge.HUNTS["Gyarados"]["patrol"][0], 0, verified_origin=True)
        cells = set(lodge.planes()[0]) | set(lodge.far_planes()[0])
        self.assertTrue(path and all(tile in cells for tile in path))

    def test_boss_is_pictured_once_without_names_or_chat(self):
        import tempfile
        from pathlib import Path
        import fast_io
        view = Image.new("RGB", (960, 608), (200, 100, 50))
        with tempfile.TemporaryDirectory() as folder, patch.object(lodge, "keep"), \
                patch.object(fast_io, "_raw_snap", return_value=view):
            game = SimpleNamespace(event=Mock(), directory=Path(folder))
            emit = lodge.watching(game, view)
            emit("turn", n=1, hp=[60, 60], log=["Wild Tentacool used Water Gun"])
            self.assertFalse(list(Path(folder).iterdir()))
            for n in (3, 5):
                emit("turn", n=n, hp=[50, 42], log=["Boss Sharpedo used Aqua Jet"])
            self.assertEqual(sorted(p.name for p in Path(folder).iterdir()), ["boss-sharpedo-fight.png", "boss-sharpedo-map.png"])
            with Image.open(Path(folder) / "boss-sharpedo-map.png") as saved:
                self.assertEqual((saved.getpixel((5, 5)), saved.getpixel((10, 500)), saved.getpixel((500, 200))),
                                 ((0, 0, 0), (0, 0, 0), (200, 100, 50)))
        self.assertEqual([c.args[0] for c in game.event.call_args_list].count("boss met"), 1)

    def test_position_that_contradicts_the_area_name_is_noticed(self):
        self.assertTrue(lodge.misplaced((16, 370), "Coral Reef"))      # believed 12 tiles east of the truth
        self.assertTrue(lodge.misplaced((0, 370), lodge.LODGE))
        for tile, area in (((16, 370), lodge.LODGE), ((8, 373), "Coral Reef"), ((8, 373), lodge.LODGE),
                           ((28, 374), lodge.EAST), ((30, 373), lodge.LODGE), ((0, 375), "Coral Reef")):
            self.assertFalse(lodge.misplaced(tile, area), (tile, area))

    def test_outline_that_fits_another_tile_is_noticed(self):
        def view(best, near):
            return patch.object(lodge, "scores", lambda frame, pos=None, radius=3: near if pos else best)
        # 2:53 PM, after a fight: believed (36, 373), was at (50, 373).
        with view([(.96, (50, 373)), (.93, (51, 373))], [(.71, (36, 373))]):
            self.assertTrue(lodge.elsewhere(None, lodge.EAST, (36, 373)))
            self.assertFalse(lodge.elsewhere(None, lodge.LODGE, (36, 373)))
        with view([(.95, (51, 374)), (.93, (52, 374))], [(.95, (51, 374))]):
            self.assertFalse(lodge.elsewhere(None, lodge.EAST, (51, 374)))
        with view([(.62, (22, 373))], []):
            self.assertFalse(lodge.elsewhere(None, lodge.EAST, (22, 373)))

    def test_unconfirmed_step_moves_along_the_walked_line(self):
        options = [(-i, 0) for i in range(6)]
        rows = lambda *r: [(s, t) for s, t in r]
        def step(near, line, view=None):
            pick = lambda frame, pos, radius, only=None: near if only is None else line
            with patch.object(lodge, "scores", pick), patch.object(lodge, "lodge_tile", lambda w, f: (view, .9)):
                return lodge.after_step(None, None, lodge.LODGE, (20, 373), options)
        # The 3:08 PM trip: .716 was just short of the usual .72, and the old tile was kept.
        near = rows((.716, (16, 373)), (.623, (17, 373)))
        self.assertEqual(step(near, near), ((16, 373), True))
        poor = rows((.49, (15, 373)), (.48, (16, 373)))
        self.assertEqual(step(poor, poor), ((15, 373), False))
        self.assertEqual(step(poor, poor, view=(17, 373)), ((17, 373), True))
        self.assertEqual(step(poor, poor, view=(30, 360)), ((15, 373), False))
        self.assertEqual(step([], []), (None, False))

    @patch.object(lodge, "healer", lambda: lodge.HEALER)
    @patch.object(lodge, "_map_name", lambda: "Rainbow Lodge")
    def test_healing_counts_only_when_the_healer_answered(self):
        with patch.object(lodge, "ask", side_effect=[False, True]) as ask, patch.object(lodge, "keep") as keep:
            lodge.heal(Mock())
            self.assertEqual(ask.call_count, 2)
            keep.assert_called_once_with([])
        with patch.object(lodge, "ask", return_value=False), patch.object(lodge, "keep") as keep:
            with self.assertRaises(lodge.Lost):
                lodge.heal(Mock())
            keep.assert_not_called()

    def test_open_fight_is_finished_before_the_journal_is_read(self):
        order = []
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda **_: order.append("journal") or [])
        import campaign_battle, fast_io, play, talk
        snap = Image.new("RGB", (960, 608))
        snap.info["hud"] = {"map": lodge.LODGE}
        with patch.object(fast_io, "_raw_snap", return_value=snap), \
             patch.object(play, "roster", side_effect=[True, False, False]), \
             patch.object(campaign_battle, "fight", side_effect=lambda **_: order.append("fight") or snap), \
             patch.object(talk, "dialog", return_value=("", [])), \
             patch.object(lodge, "next_quest", return_value=False):
            self.assertFalse(lodge.play_reef(game))
        self.assertEqual(order, ["fight", "journal"])


class Leftover(unittest.TestCase):
    def test_a_box_left_open_is_closed_but_an_evolution_is_not(self):
        import play, talk
        for page, pressed in ((("Where to?", ["Tiny Pueblo", "Nowhere"]), ["Nowhere"]), (("Hello.", ["Ok"]), ["Ok"]),
                              (("Your Pokemon can evolve.", ["Yes"]), []), (("Which one?", ["Red", "Blue"]), []), (("", []), [])):
            done = []
            with self.subTest(page=page), patch.object(lodge.time, "sleep"), \
                 patch.object(talk, "dialog", side_effect=lambda: ("", []) if done else page), \
                 patch.object(play, "press_button", side_effect=lambda b: done.append(b) or True):
                lodge.close_leftover(SimpleNamespace(event=Mock()))
            self.assertEqual(done, pressed)


class Coast(unittest.TestCase):
    @staticmethod
    def landing():
        with Image.open(HERE / "fixtures" / "coast-landing.png") as im:
            view = im.convert("RGB")
        view.info["hud"] = {"map": "Pinchin' Sands"}
        return view

    def test_landing_is_found_at_any_brightness(self):
        import coast
        view = self.landing()
        for light in (1, .6, 1.5):
            shown = view.point(lambda v: min(255, int(v * light)))
            shown.info["hud"] = view.info["hud"]
            tile, _ = coast.start(shown, lodge.sure)
            self.assertEqual(tile, coast.LANDING)
        self.assertEqual(coast.nearby(view, (394, -57)), coast.LANDING)

    def test_village_tile_is_found_from_its_saved_view_at_any_brightness(self):
        # 2026-12-22 21:52:37: "Could not find the starting tile." Tent, mats and totem hide the ground's outline.
        import coast
        view = Image.new("RGB", (960, 608))
        with Image.open(HERE / "atlas" / "village-view-321--45.png") as im:
            view.paste(im.convert("RGB"), (70, 20))
        for light in (1, .6, 1.5):
            shown = view.point(lambda v: min(255, int(v * light)))
            shown.info["hud"] = {"map": "AguaVerde Village"}
            self.assertEqual(coast.start(shown, lodge.sure)[0], (321, -45))
        # Two tiles to the right in the map's first direction moves the picture by 64 and 32 pixels.
        moved = Image.new("RGB", view.size)
        moved.paste(view, (-64, -32))
        self.assertEqual(coast.locate(moved, lodge.sure), (323, -45))
        self.assertEqual(coast.by_view(self.landing())[0][1], coast.LANDING)

    def test_a_walk_that_lost_a_step_is_put_right(self):
        # 2026-12-22 21:58:33: "no answer from quest giver" from (381, -65), while she stood at (382, -65).
        import coast
        with Image.open(HERE / "fixtures" / "beside-mama-kingler.png") as im:
            view = im.convert("RGB")
        view.info["hud"] = {"map": "Pinchin' Sands"}
        self.assertEqual(coast.nearby(view, (381, -65)), (382, -65))
        self.assertEqual(coast.locate(view, lodge.sure), (382, -65))
        self.assertEqual(coast.scores(view, (381, -65), 2)[0][1], (382, -65))    # the ground alone agrees

    def test_silence_counts_only_beside_the_quest_giver(self):
        import coast, fast_io, talk
        shot = Image.new("RGB", (960, 608)); shot.info["hud"] = {"map": "Pinchin' Sands"}
        for seen, visits in (((382, -65), 2), ((382, -66), 1), (None, 1)):
            log = []
            with patch.object(lodge, "travel", return_value=(382, -66)) as walk, patch.object(fast_io, "click"), \
                 patch.object(fast_io, "_raw_snap", return_value=shot), patch.object(talk, "dialog", return_value=("", [])), \
                 patch.object(lodge.time, "monotonic", side_effect=iter(range(0, 9000, 3)).__next__), \
                 patch.object(lodge.time, "sleep"), patch.object(coast, "keep"), patch.object(coast, "locate", return_value=seen):
                self.assertFalse(lodge.ask(SimpleNamespace(event=lambda name, **_: log.append(name)), "Mama Kingler", (381, -66)))
            self.assertEqual((walk.call_count, log[-1]), (visits, "no answer from quest giver"))

    @staticmethod
    def beach(name):
        with Image.open(HERE / "fixtures" / f"{name}.png") as im:
            view = im.convert("RGB")
        view.info["hud"] = {"map": "Pinchin' Sands"}
        return view

    def test_a_position_four_tiles_off_is_noticed(self):
        # 2026-12-23 04:50:21: believed (358, -49) after two fights. Half a minute later four steps led into the Dojo.
        import coast
        view = self.beach("beach-wall")
        self.assertIsNone(coast.nearby(view, (358, -49)))
        self.assertEqual(coast.Track().look(view, (358, -49)), (354, -48))
        track = coast.Track()
        for _ in range(4):
            self.assertEqual(track.look(view, (354, -48)), (354, -48))

    def test_a_fight_that_ends_a_tile_away_does_not_lose_the_position(self):
        # 2026-12-23 05:20:57: last known (356, -50), best of the whole beach (356, -51); five starts in a row failed.
        import coast
        view = self.beach("after-a-fight")
        with tempfile.TemporaryDirectory() as folder, patch.object(coast, "_store", return_value=Path(folder) / "tile.json"):
            self.assertEqual(coast.start(view, lodge.sure)[0], (356, -51))       # the picture alone is enough now
            with patch.object(coast, "locate", return_value=None):
                coast.keep((356, -50))
                self.assertEqual(coast.start(view, lodge.sure)[0], (356, -51))
                coast.keep((340, -50))                         # far away
                self.assertIsNone(coast.start(view, lodge.sure)[0])

    def test_whom_to_touch_in_the_forest(self):
        import forest_look
        def view(name):
            with Image.open(Path(__file__).with_name("fixtures") / name) as image:
                picture = image.convert("RGB")
            picture.info["hud"] = {"map": "Happy Forest"}
            return picture
        both, alone = view("heracross-and-two-gloom.png"), view("scyther-by-the-wood.png")
        kinds = {spot: name for spot, name, _ in forest_look.creatures(both)}
        self.assertEqual({k: v for k, v in kinds.items() if v in ("Gloom", "Heracross")},
                         {(-3, 2): "Heracross", (-6, -1): "Gloom", (-6, 2): "Gloom"})
        with patch.object(lodge, "_short", {"Scyther", "Heracross"}), patch.object(lodge, "setting", return_value=False) as now:
            self.assertEqual(lodge.prey(both, "Scyther"), [(-3, 2)])
            self.assertEqual(lodge.quarry(both, "Scyther", (10, 10), (7, 12)), "Heracross")       # the log said Scyther
            self.assertIsNone(lodge.quarry(alone, "Scyther", (10, 10), (5, 11)))
            self.assertEqual(lodge.prey(alone, "Scyther"), [])
            self.assertIn((-5, 1), lodge.others(alone, []))              # and she walks around it
            self.assertTrue({(-6, -1), (-6, 2)} <= set(lodge.others(both, [(-3, 2)])))
            now.return_value = True
            self.assertEqual(lodge.prey(alone, "Scyther"), [(-5, 1)])
        with patch.object(lodge, "_short", {"Scyther"}), patch.object(lodge, "setting", return_value=False):
            self.assertEqual(lodge.prey(alone, "Scyther"), [(-5, 1)])    # Heracross is done
            self.assertEqual(lodge.prey(both, "Scyther"), [])

    def test_a_switch_the_player_can_flip(self):
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", {"LOCALAPPDATA": folder}):
            self.assertFalse(lodge.setting("scyther_now"))
            place = Path(folder) / "PokemonZFastRun" / "knowledge"
            place.mkdir(parents=True)
            for text, wanted in (('{"scyther_now": true}', True), ('{"scyther_now": false}', False), ("{broken", False), ("[]", False)):
                (place / "play-settings.json").write_text(text, encoding="utf-8")
                self.assertIs(lodge.setting("scyther_now"), wanted)

    def test_right_after_a_fight_in_the_forest(self):
        """2026-12-23 19:46:06: three seconds went by to find the tile, then she walked into a Gloom behind a Heracross."""
        import coast, forest_look
        with Image.open(Path(__file__).with_name("fixtures") / "gloom-behind-heracross.png") as image:
            view = image.convert("RGB")
        view.info["hud"] = {"map": "Happy Forest"}
        beside = {spot for spot, *_ in forest_look.creatures(view) if abs(spot[0]) + abs(spot[1]) == 1}
        self.assertEqual(beside, {(1, 0), (0, 1)})
        with tempfile.TemporaryDirectory() as folder, patch.object(coast, "_store", return_value=Path(folder) / "tile.json"):
            coast.keep((271, -47))
            with patch.object(coast, "locate", side_effect=AssertionError("compared the whole forest")):
                self.assertEqual(coast.start(view, lodge.sure)[0], (270, -47))
            coast.keep((285, -60))                             # not where we think: compare everything
            self.assertEqual(coast.start(view, lodge.sure)[0], (270, -47))

    def test_a_strong_one_that_overlaps_another_has_a_name(self):
        """2026-12-30 12:11:13: a Scyther over a Sudowoodo, five tiles from Vileplume. The log named neither."""
        import forest_look
        for name, kind, spot in (("scyther-over-a-sudowoodo", "Scyther", (1, 1)), ("gloom-behind-heracross", "Heracross", (1, 0))):
            with Image.open(Path(__file__).with_name("fixtures") / (name + ".png")) as image:
                view = image.convert("RGB")
            view.info["hud"] = {"map": "Happy Forest"}
            found = forest_look.creatures(view)
            self.assertIn((spot, kind), [(s, n) for s, n, _ in found], name)
            self.assertEqual(len({s for s, *_ in found}), len(found))
            self.assertIn(spot, lodge.feared(view, "Vileplume", (219, -26)))
            self.assertIn((0, 1), [s for s, *_ in found])                    # the other one still counts

    def test_the_way_back_to_the_healer_leads_around_the_creatures_in_sight(self):
        import coast
        view = self.beach("beach-wall")
        found = coast.crowd(view)
        self.assertEqual(set(found), {(-5, 2), (-1, 4), (3, -3), (3, -5)})
        self.assertLessEqual({(-7, -1), (5, 0)}, set(coast.crowd(self.beach("beach-dusk"))))
        with patch.object(coast, "crowd", return_value=[(5, 0)]):
            way = wr.route((365, -52), (375, -52), 0, verified_origin=True, risks=lodge.dangers((365, -52), coast.crowd(view)))
        self.assertTrue(way and min(abs(x - 370) + abs(y + 52) for x, y in way) >= 2, way)

    def test_large_unknown_creatures_are_kept_away_from(self):
        import coast
        shy = self.beach("village-edge")                       # a Starmie, seen beside the village
        self.assertIn((-1, -4), coast.strangers(shy))
        self.assertEqual(coast.strangers(self.beach("beach-dusk")), [])       # Krabby, Corphish, Totodile, Staryu, Wartortle
        with patch.object(coast, "strangers", return_value=[(5, 0)]):
            self.assertEqual(coast.bosses(shy, (365, -52)), [(5, 0)])
            self.assertEqual(coast.bosses(shy, (376, -66)), [])               # Mama Kingler herself
            self.assertEqual(coast.bosses(shy, (324, -44)), [])               # stands in the village, seen three times
        risks = coast.wide_berth((365, -52), [(5, 0)])
        way = wr.route((365, -52), (375, -52), 0, verified_origin=True, risks=risks)
        self.assertTrue(way and min(abs(x - 370) + abs(y + 52) for x, y in way) >= 3, way)

    def test_the_shadow_side_of_a_wall_is_no_creature(self):
        import coast
        self.assertEqual(coast.strangers(self.beach("wall-in-shadow")), [])

    def test_walls_are_no_creatures_in_any_dawn_light_and_figures_still_are(self):
        import coast, reef_light
        wall, day = self.beach("wall-in-shadow"), self.beach("village-edge")
        real = reef_light.bright
        for red, green in ((-10, -5), (0, 0), (6, 3), (12, 5)):
            def tinted(frame):
                a = np.asarray(real(frame).convert("RGB")).astype(int) + (red, green, 0)
                return Image.fromarray(a.clip(0, 255).astype(np.uint8))
            with patch.object(reef_light, "bright", tinted):
                self.assertFalse({(6, 3), (5, 3)} & set(coast.strangers(wall)), red)
        self.assertIn((-1, -4), coast.strangers(day))                              # the Starmie

    def test_a_walk_ends_when_asked_on_the_way(self):
        calls = []
        def until(pages):
            calls.append(pages)
            return len(calls) > 3
        end, way, log = self.walk((376, -54), (362, -50), lambda pos: [], until=until)
        self.assertIn("walk ended as asked", log)
        self.assertEqual(end, way[-1])
        self.assertGreater(abs(end[0] - 362) + abs(end[1] + 50), 1)
        end, way, log = self.walk((376, -54), (368, -52), lambda pos: [], until=lambda pages: True)      # known before: walk
        self.assertNotIn("walk ended as asked", log)
        self.assertLessEqual(abs(end[0] - 368) + abs(end[1] + 52), 1)

    def test_a_boss_low_in_the_picture_is_seen_at_dawn(self):
        """2026-12-23 18:21:41: orange light, Boss Starmie 5 tiles away. Nothing was reported, and 3 seconds later she had us."""
        import coast
        view = self.beach("starmie-at-dawn")
        self.assertEqual(coast.strangers(view), [(4, -1)])
        low = np.asarray(reef_light.bright(view)).astype(int)[384:440, 370:700]
        self.assertGreater((np.abs(low - (224, 200, 136)).max(2) <= 8).mean(), .8)

    def test_a_patrol_leaves_a_boss_and_does_not_forget_it_at_the_corner(self):
        boss = (365, -52)
        sight = lambda pos: [(boss[0] - pos[0], boss[1] - pos[1])] if abs(boss[0] - pos[0]) + abs(boss[1] - pos[1]) <= 7 else []
        gap = lambda tile: abs(tile[0] - boss[0]) + abs(tile[1] - boss[1])
        end, way, log = self.walk((362, -54), (362, -50), sight, until=lambda pages: False, target="Corphish")
        self.assertIn("leaving a boss behind", log)
        self.assertGreaterEqual(min(map(gap, way)), gap(way[0]))
        self.assertGreater(gap(end), 7)
        self.assertEqual(lodge._wary(end, [], 0)[:1], [(boss[0] - end[0], boss[1] - end[1])])          # still known for the next walk

    def test_a_strong_one_no_quest_asks_for_is_given_a_wide_berth(self):
        """2026-12-24 00:07:21: the patrol led from (266, -45) back to a Heracross, and she read the journal beside it."""
        beetle = (269, -48)
        sight = lambda pos: [(beetle[0] - pos[0], beetle[1] - pos[1])]
        gap = lambda tile: abs(tile[0] - beetle[0]) + abs(tile[1] - beetle[1])
        end, way, log = self.walk((266, -45), (268, -52), lambda pos: [], until=lambda pages: False, target="Scyther",
                                  area="Happy Forest", fearful=sight)
        self.assertGreaterEqual(min(map(gap, way)), 4)
        self.assertLessEqual(abs(end[0] - 268) + abs(end[1] + 52), 1)
        # A little cost beside the way, and nothing to step away from.
        end, way, log = self.walk((262, -45), (256, -45), lambda pos: [], until=lambda pages: False, target="Scyther",
                                  area="Happy Forest", fearful=lambda pos: [(256 - pos[0], -39 - pos[1])], crowd=lambda pos: [(259 - pos[0], -48 - pos[1])])
        self.assertLessEqual(abs(end[0] - 256) + abs(end[1] + 45), 1)
        self.assertNotIn("stepped away from creatures", log)
        # Hunting: a Scyther beside a Heracross is left alone, one that stands apart is not.
        for prey, chased in (((268, -49), False), ((262, -45), True)):
            with patch.object(lodge, "prey", side_effect=lambda frame, target: [(prey[0] - lodge_pos[0], prey[1] - lodge_pos[1])]):
                lodge_pos = 266, -45
                try:
                    log = self.walk(lodge_pos, (264, -44), lambda pos: [], until=lambda pages: False, target="Scyther", limit=2,
                                    area="Happy Forest", fearful=sight, hunting=True)[2]
                except InterruptedError:
                    log = self.log
            self.assertIs("chasing" in log, chased)
        # Ordinary ones around it do not turn her away, as they do on the beach.
        lodge_pos = 266, -45
        with patch.object(lodge, "prey", return_value=[(-6, 0)]), patch.object(lodge, "others", return_value=[(-5, 1), (-5, -1), (-3, 1)]):
            for area, chased in (("Happy Forest", True), ("Pinchin' Sands", False)):
                with patch.object(lodge, "scarce", return_value=False):
                    try:
                        self.walk(lodge_pos, (264, -44), lambda pos: [], until=lambda pages: False, target="Scyther", limit=2,
                                  area=area, hunting=True)
                    except InterruptedError:
                        pass
                self.assertIs("chasing" in self.log, chased, area)
        # Already two tiles away from one: the first walk leads off, and in one go.
        end, way, log = self.walk((267, -48), (266, -44), lambda pos: [], until=lambda pages: False, target="Scyther",
                                  area="Happy Forest", fearful=sight)
        self.assertGreater(min(gap(way[1]), gap(way[2])), 2)
        self.assertGreater(gap(way[2]), 3)
        self.assertEqual(sorted(lodge.dread((0, 0), [(3, 0)], bold=True)), [(2, 0), (3, -1), (3, 0), (3, 1), (4, 0)])

    def test_a_pachirisu_is_avoided_but_keeps_nobody_from_a_scyther(self):
        import forest_look
        view = SimpleNamespace(info={"hud": {"map": "Happy Forest"}})
        seen = [((-5, 1), "Pachirisu", []), ((-6, 0), "Scyther", []), ((4, 0), "Heracross", [])]
        with patch.object(forest_look, "creatures", return_value=seen), patch.object(lodge, "prey", return_value=[(-6, 0)]):
            spots = lodge.feared(view, "Scyther", (266, -45))
            self.assertEqual(spots, [(-5, 1), (4, 0)])
            self.assertEqual(lodge.mighty(view, spots), [(4, 0)])
            with patch.object(lodge, "others", return_value=[(-5, 1), (4, 0)]):
                try:
                    self.walk((266, -45), (264, -44), lambda pos: [], until=lambda pages: False, target="Scyther", limit=2,
                              area="Happy Forest", fearful=lambda pos: spots, hunting=True)
                except InterruptedError:
                    pass
            self.assertIn("chasing", self.log)
        with patch.object(forest_look, "creatures", return_value=seen), patch.object(lodge, "prey", return_value=[(-5, 1)]):
            self.assertEqual(lodge.feared(view, "Pachirisu", (266, -45)), [(-6, 0), (4, 0)])      # nobody wants the Scyther

    def test_who_is_feared_in_the_forest(self):
        with Image.open(Path(__file__).with_name("fixtures") / "heracross-beside-the-patrol.png") as image:
            view = image.convert("RGB")
        view.info["hud"] = {"map": "Happy Forest"}
        with patch.object(lodge, "setting", return_value=False):
            with patch.object(lodge, "_short", {"Scyther"}):
                self.assertEqual(lodge.feared(view, "Scyther", (266, -48))[:2], [(2, 0), (2, -3)])
                self.assertEqual(lodge.feared(view, "Remoraid", (266, -48))[:2], [(2, 0), (2, -3)])      # on the way home
                view.info["hud"] = {"map": "Glimmering Cave"}
                self.assertEqual(lodge.feared(view, "Remoraid", (60, 350)), [])
                view.info["hud"] = {"map": "Pinchin' Sands"}
                self.assertEqual(lodge.feared(view, "Scyther", (340, -48)), [])         # far from the forest
                self.assertTrue(lodge.feared(view, "Scyther", (276, -45)))
            with patch.object(lodge, "_short", {"Scyther", "Heracross"}):
                self.assertEqual(lodge.feared(view, "Scyther", (276, -45)), [])

    def test_the_way_home_leads_around_a_heracross(self):
        """2026-12-24 03:22:18: he stood at (252, -48), and she walked up to him twice."""
        for start in ((249, -49), (251, -51)):
            goal, beetle = (262, -57), (252, -47)
            end, way, log = self.walk(start, goal, lambda pos: [], area="Happy Forest",
                                      fearful=lambda pos: [(beetle[0] - pos[0], beetle[1] - pos[1])])
            self.assertLessEqual(abs(end[0] - goal[0]) + abs(end[1] - goal[1]), 1)
            gaps = [abs(x - beetle[0]) + abs(y - beetle[1]) for x, y in way]
            self.assertGreaterEqual(min(gaps[2:]), 3, (start, way))

    def test_the_journal_waits_until_nobody_is_near(self):
        import forest_look
        gloom, reads = (262, -49), []
        page = ["Oye, Chaos!\nKill Count:\nScyther 5/5"]
        self.addCleanup(lodge._owed.clear); self.addCleanup(lodge._journal.clear); self.addCleanup(lodge._gauges.clear)
        for hurt in (False, True):
            lodge._owed[:] = [True]
            lodge._gauges[:] = [60, 20 if hurt else 60]
            reads.clear()
            def crowd(frame):
                at = self.at[0]
                return [((gloom[0] - at[0], gloom[1] - at[1]), "Gloom", [])]
            def read(**_):
                reads.append(self.at[0])
                return page
            with patch.object(forest_look, "creatures", side_effect=crowd):
                end, way, log = self.walk((262, -46), (272, -50), lambda pos: [], target="Scyther", area="Happy Forest",
                                          until=lambda pages: pages == page, read=read)
            if hurt:
                self.assertEqual(reads, [])
                continue
            self.assertEqual(len(reads), 1)
            self.assertGreater(abs(reads[0][0] - gloom[0]) + abs(reads[0][1] - gloom[1]), 6)
            self.assertEqual((end, lodge._owed, lodge._journal), (reads[0], [], [page]))

    def test_on_the_way_home_everybody_gets_more_room(self):
        """2026-12-24 03:20:45: past a Gloom at one tile, and the fight began."""
        import forest_look
        gloom = (253, -51)
        def crowd(frame):
            at = self.at[0]
            return [((gloom[0] - at[0], gloom[1] - at[1]), "Gloom", [])]
        with patch.object(forest_look, "creatures", side_effect=crowd):
            end, way, log = self.walk((249, -49), (262, -57), lambda pos: [], area="Happy Forest")
        self.assertLessEqual(abs(end[0] - 262) + abs(end[1] + 57), 1)
        self.assertGreaterEqual(min(abs(x - gloom[0]) + abs(y - gloom[1]) for x, y in way), 2, way)

    def test_the_way_home_is_short_among_many(self):
        """2026-12-24 07:07:49 to 07:17: with everybody of the forest around her she turned around for eight minutes."""
        import random
        import forest_look
        dice, kinds = random.Random(4), ("Scyther", "Heracross", "Vigoroth", "Chansey", "Pachirisu", "Gloom")
        ground = [(x, y) for x in range(228, 272) for y in range(-60, -15) if lodge.wr.state((x, y)) == 1]
        there = [[tile, dice.choice(kinds)] for tile in dice.sample(ground, 40)]
        def crowd(frame):
            for one in there:                      # all of them walk
                near = [t for d in lodge.STEP.values() if lodge.wr.state(t := (one[0][0] + d[0], one[0][1] + d[1])) == 1 and t != self.at[0]]
                if near and dice.random() < .3:
                    one[0] = dice.choice(near)
            at = self.at[0]
            seen = [((x - at[0], y - at[1]), kind, []) for (x, y), kind in there if abs(x - at[0]) + abs(y - at[1]) <= 13]
            return sorted(seen, key=lambda c: abs(c[0][0]) + abs(c[0][1]))
        with patch.object(forest_look, "creatures", side_effect=crowd):
            end, way, log = self.walk((237, -41), (270, -45), lambda pos: [], area="Happy Forest", limit=45)
        self.assertLessEqual(abs(end[0] - 270) + abs(end[1] + 45), 1)
        self.assertNotIn("stepped away from creatures", log)

    def test_every_walk_keeps_away_from_vileplume(self):
        """2026-12-24 07:10:13: 17 tiles from it on the way home."""
        risks = lodge.boss_ground()
        self.assertEqual(max(abs(x - 219) + abs(y + 21) for x, y in risks), 25)
        end, way, log = self.walk((237, -41), (258, -26), lambda pos: [], area="Happy Forest")
        self.assertGreater(min(abs(x - 219) + abs(y + 21) for x, y in way), 25, way)
        # Whoever is inside leaves by the shortest way.
        way = lodge.wr.route((236, -25), (270, -45), 1, verified_origin=True, risks=risks)
        self.assertLessEqual(next(i for i, (x, y) in enumerate(way) if abs(x - 219) + abs(y + 21) > 25), 9)

    def test_no_field_of_an_event_can_end_a_fight(self):
        """2026-12-24 03:32:42: emit() got multiple values for argument 'kind'. The runner ended in the middle of a fight."""
        import json
        import campaign
        import campaign_battle
        with tempfile.TemporaryDirectory() as folder:
            game = SimpleNamespace(directory=Path(folder), stage=None, state=None, path=SimpleNamespace(frame=None))
            kinds = [c for c in vars(campaign).values() if isinstance(c, type) and "event" in vars(c)]
            self.assertEqual(len(kinds), 2)
            base = next(c for c in kinds if not any("event" in vars(b) for b in c.__mro__[1:]))
            game.event = lambda *args, **fields: base.event(game, *args, **fields)
            emit = lodge.watching(game)
            for name in ("Toxic did not take hold", "turn", "scene"):
                emit(name, kind="Scyther", event="x", at=1, name="y", actor="me", self="z")
            rows = [json.loads(line) for line in (Path(folder) / "events.jsonl").read_text(encoding="utf8").splitlines()]
        self.assertEqual([r["event"] for r in rows], ["Toxic did not take hold", "turn", "scene"])
        self.assertEqual((rows[0]["kind"], rows[0]["event_"], rows[0]["at_"], rows[0]["name"]), ("Scyther", "x", 1, "y"))

    def test_gran_final(self):
        """The journal's own text of 2026-12-24 at 03:54, together with a quest that stays open."""
        import campaign_state, coast, fast_io, forest_look
        other = "Heigh-Ho!\r\nCollect 5 Pink Crystals, they look so pretty. \r\nLoot Count: 0/5"
        def journal(a, b, c):
            return [other, "Gran Final\r\nI have defeat what now?!? \r\nKill Count:\r\n"
                           f"Pachirisu {a}/6\r\nCherrim {b}/7\r\nVigoroth {c}/5"]
        view = SimpleNamespace(info={"hud": {"map": "Happy Forest", "level": 42}})
        here = [((1, 1), "Heracross"), ((3, 0), "Cherrim"), ((0, 4), "Vigoroth"), ((5, 0), "Pachirisu"), ((6, 0), "Gloom"), ((7, 0), None)]
        self.addCleanup(lodge._short.clear); self.addCleanup(lodge._gauges.clear); self.addCleanup(lodge._journal.clear)
        with patch.object(forest_look, "creatures", return_value=[(s, n, []) for s, n in here]), \
                patch.object(lodge, "setting", return_value=False):
            for pages, wanted, away in ((journal(0, 0, 0), ["Cherrim", "Vigoroth", "Pachirisu"], ["Heracross"]),
                                        (journal(6, 2, 0), ["Cherrim", "Vigoroth"], ["Heracross", "Pachirisu"]),
                                        (journal(1, 7, 5), ["Pachirisu"], ["Heracross", "Vigoroth"])):
                self.assertEqual(coast.plan(pages), "Pachirisu")
                title, count, total = lodge.progress(lodge.about(pages, "Pachirisu"))
                self.assertEqual((title, total), ("Gran Final", 18))
                spots = dict(here)
                self.assertEqual([spots[s] for s in lodge.prey(view, "Pachirisu")], wanted)
                self.assertEqual([spots[s] for s in lodge.feared(view, "Pachirisu", (266, -45))], away)
                self.assertEqual([spots[s] for s in lodge.feared(view, "Remoraid", (266, -45))], ["Heracross", "Vigoroth", "Pachirisu"])
        self.assertIsNone(coast.plan([other]))
        # From the first walk to the report: the count of every kind matters.
        steps, walks = [journal(6, 7, 4), journal(6, 7, 5)], []
        def travel(game, tile, near=None, target=None, until=None):
            walks.append(tile)
            self.assertFalse(until([]))
            lodge._journal[:] = [steps[len(walks) - 1]]
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=["unused"]))
        lodge._gauges[:] = [60, 60]
        with patch.object(lodge, "travel", travel), patch.object(lodge, "ask") as ask, patch.object(fast_io, "_raw_snap", return_value=view), \
                patch.object(campaign_state, "completed_names", return_value=["Gran Final"]):
            self.assertTrue(lodge.hunt(game, "Pachirisu", journal(0, 0, 0)))
        self.assertEqual(len(walks), 2)
        self.assertEqual(ask.call_args.args[1], "Mayor Ludicolo")

    def test_where_the_forest_is_searched(self):
        import coast
        job = lodge.HUNTS["Scyther"]
        with patch.object(lodge, "setting", return_value=False):
            self.assertEqual(lodge.corners(job), job["patrol"])
        with patch.object(lodge, "setting", return_value=True):
            self.assertEqual(lodge.corners(job), job["gate"])
            self.assertEqual(lodge.corners(lodge.HUNTS["Krabby"]), lodge.HUNTS["Krabby"]["patrol"])
        for round_ in (job["patrol"], job["gate"]):
            for here, there in zip(round_, (*round_[1:], round_[0])):
                way = lodge.wr.route(here, there, 1, verified_origin=True)
                self.assertTrue(way and len(way) <= 25, (here, there))
                self.assertGreaterEqual(min(abs(x - 219) + abs(y + 21) for x, y in way), 45)          # Vileplume

    def test_a_corner_that_is_always_taken_is_exchanged(self):
        job, tile = dict(lodge.HUNTS["Scyther"], spare=[(260, -57), (266, -58)]), (266, -44)
        self.addCleanup(lodge._taken.clear)
        lodge._taken.clear()
        beetle = (266, -45)
        def walk(goal):
            return self.walk((271, -49), goal, lambda pos: [], until=lambda pages: False, target="Scyther", area="Happy Forest",
                             fearful=lambda pos: [(beetle[0] - pos[0], beetle[1] - pos[1])])
        went = []
        for _ in range(5):
            goal = lodge.corner(job, tile)
            went.append(goal)
            end, way, log = walk(goal)
        self.assertEqual(went, [tile, tile, (260, -57), tile, (266, -58)])
        self.assertLessEqual(abs(end[0] - 266) + abs(end[1] + 58), 1)
        lodge._taken[tile] = 1
        beetle = (240, -60)                          # he left
        walk(tile)
        self.assertEqual(lodge._taken[tile], 0)
        self.assertEqual(lodge.corner(lodge.HUNTS["Krabby"], tile), tile)

    def test_how_much_health_is_enough_for_the_forest(self):
        for says, limit in ((None, 57), (45, 45), (True, 57), ("45", 57), (5, 57), (61, 57)):
            with patch.object(lodge, "chosen", return_value=says):
                self.assertEqual(lodge.limit_of("Scyther"), limit)
                self.assertEqual(lodge.limit_of("Krabby"), 48)
                self.assertEqual(lodge.limit_of("Scyther", True), lodge.WORN)

    def test_what_is_in_sight_is_written_down(self):
        import forest_look
        with Image.open(Path(__file__).with_name("fixtures") / "heracross-beside-the-patrol.png") as image:
            view = image.convert("RGB")
        view.info["hud"] = {"map": "Happy Forest"}
        with patch.object(forest_look, "_creatures", wraps=forest_look._creatures) as look:
            seen = lodge.in_sight(view, (266, -48))
            self.assertEqual(seen["kinds"]["Heracross"][:2], [(268, -48), (268, -51)])
            self.assertEqual(lodge.in_sight(view, (266, -48)), seen)
            self.assertEqual(look.call_count, 1)
            self.assertTrue(forest_look.creatures(view.copy()))           # another picture is looked at anew
            self.assertEqual(look.call_count, 2)
        with patch.object(forest_look, "creatures", return_value=[((1, 0), None, []), ((2, 0), "Gloom", [])]):
            self.assertEqual(lodge.in_sight(view, (5, 5)), {"kinds": {"Gloom": [(7, 5)]}, "unnamed": 1})

    def test_the_walk_over_gravel_mountain_goes_to_larvitar_first(self):
        import mountain
        folk = {(389, 45): "Larvitar", (387, 53): "Kangaskhan", (391, 50): "Onix"}
        def here(frame):
            if folk.get(self.at[0]) == "Larvitar":
                del folk[self.at[0]]                          # fought
            return [((x - self.at[0][0], y - self.at[0][1]), name) for (x, y), name in folk.items()]

        with patch.object(mountain, "creatures", here), patch.object(lodge, "_short", {"Kangaskhan"}):
            end, way, log = self.walk((388, 51), (369, 43), lambda pos: [], until=lambda pages: False, target="Phanpy",
                                      area="Gravel Mountain", hunting=True)
        self.assertEqual(max(abs(end[0] - 369), abs(end[1] - 43)), 1)        # past Kangaskhan's tile, where nobody fights
        self.assertIn((389, 45), way)
        self.assertIn((387, 53), way)
        self.assertNotIn((387, 53), way[:way.index((389, 45))])
        self.assertTrue("creatures in sight" in log)

    def test_only_a_strong_one_keeps_her_from_a_scyther(self):
        pos, scyther = (266, -45), (-6, 0)
        self.assertEqual(len(lodge.chase(pos, [scyther], {}, (), 26, {})), 7)
        for beetle, goes in (((-6, 3), False), ((-3, 1), False), ((-6, 8), True)):
            fear = lodge.dread(pos, [beetle])
            self.assertIs(bool(lodge.chase(pos, [scyther], fear, (), 26, fear)), goes, beetle)

    def test_the_journal_is_read_in_the_forest_only_after_a_fight(self):
        part, full = ["Oye, Chaos!\nKill Count:\nScyther 2/5"], ["Oye, Chaos!\nKill Count:\nScyther 5/5"]
        walks = []
        def travel(game, tile, near=None, target=None, until=None):
            walks.append(tile)
            self.assertEqual(game.read.call_count, 0)
            if len(walks) == 4:                 # this walk had a fight, and the walk reads the journal then
                lodge._journal[:] = [full]
        import campaign_state, fast_io
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=part))
        view = SimpleNamespace(info={"hud": {"map": "Happy Forest", "level": 42}})
        lodge._gauges[:] = [60, 60]
        lodge._journal.clear()
        with patch.object(lodge, "travel", travel), patch.object(lodge, "ask"), patch.object(fast_io, "_raw_snap", return_value=view), \
                patch.object(campaign_state, "completed_names", return_value=["Oye, Chaos!"]):
            self.assertTrue(lodge.hunt(game, "Scyther", part))
        self.assertEqual((len(walks), lodge._journal), (4, []))
        lodge._gauges.clear()

    def test_a_creature_is_remembered_after_a_step(self):
        wary = lodge.Wary()
        self.assertEqual(wary((374, -54), [(6, 3)], 100), [(6, 3)])
        self.assertEqual(wary((375, -54), [], 102), [(5, 3)])
        self.assertEqual(wary((375, -54), [(4, 3)], 103), [(4, 3)])            # the same one, not a second one
        self.assertEqual(wary((375, -54), [], 114), [])

    def test_two_roaming_bosses_are_remembered_until_their_place_is_seen_empty(self):
        """2026-12-27 01:13:37 and 01:14:45: one Magnezone at (333, 167), another at (344, 185)."""
        import coast
        wary, view = lodge.Wary(), coast.in_view
        wary((333, 176), [(0, -9)], 0, view)
        self.assertEqual(set(wary((338, 184), [(6, 1)], 20, view)), {(-5, -17), (6, 1)})        # both, the first out of sight
        self.assertEqual(wary((338, 184), [], 22, view)[-1], (6, 1))                            # covered for a moment
        self.assertEqual(wary((338, 184), [], 25, view), [(-5, -17)])                           # gone
        self.assertEqual(wary((338, 184), [], 61, view), [])

    def test_the_way_home_after_a_fight_keeps_clear_of_a_boss_seen_before_it(self):
        """2026-12-27 04:55:43 to 04:57:46: Venusaur at (261, -24), a fight of 111 seconds, then home as near as nine tiles."""
        import coast, world_routing
        boss, here = (261, -24), (245, -30)
        def way(seconds):
            wary = lodge.Wary()
            wary((256, -28), [(5, 4)], 0, coast.in_view, 300)
            risks = lodge.boss_ground()
            for tile, cost in coast.wide_berth(here, wary(here, [], seconds, coast.in_view, 300), 13).items():
                risks[tile] = risks.get(tile, 0) + cost
            path = world_routing.route(here, (267, -44), 1, verified_origin=True, risks=risks)
            return len(path), min(abs(x - boss[0]) + abs(y - boss[1]) for x, y in path)
        self.assertEqual(way(113), (38, 14))
        self.assertEqual(way(301), (38, 11))                    # forgotten by then

    def test_steps_back_and_forth_are_noticed_and_a_normal_walk_is_not(self):
        pacing = lodge.Pacing()
        for i in range(30):
            pacing.step((374 - i, -54))
            self.assertFalse(pacing.noticed(i))
        for i in range(8):
            pacing.step((374 + i % 2, -54))
        self.assertTrue(pacing.noticed(50))
        self.assertGreater(pacing.bold, 60)
        self.assertFalse(pacing.noticed(51))
        for i in range(8):
            pacing.step((374 + i % 2, -54))
        self.assertTrue(pacing.noticed(80))
        self.assertEqual(pacing.times, 2)
        for i in range(8):
            pacing.step((374, -54 + i))
        self.assertEqual(pacing.times, 0)

    def test_a_corner_that_two_strong_ones_keep_her_from_is_given_up(self):
        """2026-12-24 04:51: 45 seconds back and forth between twelve tiles, until a Heracross reached her."""
        headway = lodge.Headway()
        self.assertFalse(any(headway.held(away, True) for away in range(30, 0, -1)))       # she gets nearer
        self.assertFalse(any(headway.held(9, False) for _ in range(20)))                   # nobody near: a long way around
        self.assertEqual([headway.held(5 + i % 3, True) for i in range(10)], [False] * 9 + [True])
        self.addCleanup(lodge._taken.clear)
        with patch.object(lodge.Headway, "held", return_value=True):
            end, way, log = self.walk((262, -45), (251, -49), lambda pos: [], until=lambda pages: False, target="Pachirisu",
                                      area="Happy Forest", fearful=lambda pos: [(4, 1)])
        self.assertIn("corner given up", log)
        self.assertEqual((end, lodge._taken[251, -49]), ((262, -45), 1))

    def test_the_next_corner_behind_the_same_creature_is_skipped(self):
        """2026-12-24 10:33:53: (248, -64) was given up because of a Vigoroth, and (243, -64) lies behind him as well."""
        import fast_io, forest_look
        self.addCleanup(lodge._shut.clear)
        lodge._shut.clear()
        at, vigoroth = (258, -57), (253, -60)
        lodge.bar_way(at, (248, -64), [(vigoroth[0] - at[0], vigoroth[1] - at[1]), (6, 5)], 100.)
        self.assertEqual(list(lodge._shut), [vigoroth])                      # the one behind her has nothing to do with it
        self.assertTrue(lodge.shut_off(at, (243, -64), 101.))
        self.assertFalse(lodge.shut_off(at, (270, -48), 101.))
        self.assertFalse(lodge.shut_off(None, (243, -64), 101.))
        self.assertFalse(lodge.shut_off(at, (243, -64), 146.))               # he has had time to walk away
        self.assertFalse(lodge._shut)
        with patch.object(forest_look, "creatures", return_value=[((-5, -3), "Vigoroth", [])]):
            self.assertEqual(lodge.named(None, at, [(-5, -3), (1, 1)]), [["Vigoroth", 253, -60], [None, 259, -56]])
        # The patrol itself: the corner in the west is left out, and with nothing else left she tries again.
        page = "Gran Final\r\nKill Count:\r\nPachirisu 7/6\r\nCherrim {}/7\r\nVigoroth 13/5"
        for patrol, expected in ((((248, -64), (243, -64), (270, -48)), [(248, -64), (270, -48)]),
                                 (((248, -64), (243, -64)), [(248, -64), (243, -64)])):
            now, goals = [5], []
            game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: [] if completed else [page.format(now[0])])
            def travel(game, tile, near=None, target=None, until=None):
                goals.append(tile)
                if len(goals) == 1:
                    lodge.bar_way(at, tile, [(-5, -3)], lodge.time.monotonic())
                else:
                    now[0] = 7
                    lodge._journal[:] = [game.read()]        # the walk reads it after each fight
                return at
            with patch.object(lodge, "travel", travel), patch.object(lodge, "ask"), patch.object(lodge, "_gauges", [60, 60]), \
                 patch.dict(lodge.HUNTS["Pachirisu"], patrol=patrol), patch.object(lodge, "about", side_effect=lambda pages, kind: pages), \
                 patch.object(fast_io, "_raw_snap", return_value=SimpleNamespace(info={"hud": {"map": "Happy Forest"}})), \
                 patch.object(__import__("campaign_state"), "completed_names", return_value=["Gran Final"]):
                self.assertTrue(lodge.hunt(game, "Pachirisu", game.read()))
            self.assertEqual(goals, expected)

    def test_a_patrol_goes_around_the_strong_ones_and_reaches_its_corner(self):
        """2026-12-24 04:51:44: one tile from a Heracross. 07:28:56 to 07:30:07: six corners given up because of one near the way."""
        beetles = ((260, -62), (267, -63))
        end, way, log = self.walk((263, -65), (241, -62), lambda pos: [], until=lambda pages: False, target="Pachirisu",
                                  area="Happy Forest", fearful=lambda pos: [(x - pos[0], y - pos[1]) for x, y in beetles])
        self.assertNotIn("corner given up", log)
        self.assertLessEqual(abs(end[0] - 241) + abs(end[1] + 62), 1)
        self.assertGreaterEqual(min(abs(x - 260) + abs(y + 62) for x, y in way[1:]), 2, way)

    def test_every_corner_of_a_patrol_in_the_forest_can_be_reached(self):
        corners = lodge.HUNTS["Pachirisu"]["patrol"]
        for a, b in zip(corners, corners[1:] + corners[:1]):
            self.assertTrue(wr.route(a, b, 0, verified_origin=True), (a, b))

    def walk(self, start, goal, strangers, crowd=lambda pos: [], until=None, limit=60, target=None, area=None, fearful=None, hunting=False, read=None, shift=None, tick=.3):
        """The real walking loop on the real map. What is in sight depends on the tile, and every step succeeds."""
        import campaign_battle, coast, fast_io, nav, play, talk
        view = self.beach("wall-in-shadow")
        view.info["game_window_active"] = True
        if area:
            view.info["hud"]["map"] = area
        at, way, log = [start], [start], []
        self.at = at
        def step(key, n, careful=False):
            d = lodge.STEP[key]
            at[0] = at[0][0] + d[0] * n, at[0][1] + d[1] * n
            way.append(at[0])
            if len(way) > limit:
                raise InterruptedError
        self.log = log
        game = SimpleNamespace(event=lambda name, **data: log.append(name), path=SimpleNamespace(), status=Mock(), read=read)
        clock = iter(range(100000))
        if isinstance(lodge._wary, lodge.Wary):
            lodge._wary.seen = {}
        with patch.object(nav.Nav, "move_tiles", side_effect=step), \
             patch.object(nav.Nav, "shift", shift or (lambda self, before, after, options: (options[-2], 1.))), \
             patch.object(fast_io, "_raw_snap", return_value=view), patch.object(play, "roster", return_value=[]), \
             patch.object(campaign_battle, "field_is_clear", return_value=True), patch.object(talk, "dialog", return_value=("", [])), \
             patch.object(coast, "start", return_value=(start, [])), patch.object(coast, "nearby", side_effect=lambda frame, pos: pos), \
             patch.object(coast.Track, "look", lambda self, frame, pos: pos), patch.object(coast, "keep"), \
             patch.object(coast, "bosses", side_effect=lambda frame, pos: strangers(pos)), \
             patch.object(coast, "crowd", side_effect=lambda frame: crowd(at[0])), patch.object(lodge, "elsewhere", return_value=False), \
             patch.object(lodge, "hunting_ground", return_value=hunting), \
             patch.object(lodge, "quarry", return_value="Scyther"), patch.object(lodge, "feared", side_effect=lambda frame, target, pos: (fearful or (lambda pos: []))(pos)), patch.object(lodge.time, "sleep"), patch.object(lodge.time, "monotonic", side_effect=lambda: next(clock) * tick):
            return lodge.travel(game, goal, near=1, target=target, until=until), way, log

    def test_a_creature_seen_from_one_tile_only_does_not_stop_the_walk(self):
        """2026-12-23 17:26: 195 steps each way between (374, -54) and (375, -54)."""
        seen = lambda pos: [(380 - pos[0], -51 - pos[1])] if pos == (374, -54) else []
        end, way, log = self.walk((376, -54), (368, -52), seen)
        self.assertLessEqual(abs(end[0] - 368) + abs(end[1] + 52), 1)
        self.assertLess(way.count((374, -54)), 5)
        with patch.object(lodge, "_wary", lambda pos, offsets, now: list(offsets)):          # without its memory
            end, way, log = self.walk((376, -54), (368, -52), lambda pos: [(-6, 0)] if pos[0] % 2 == 0 else [])
        self.assertIn("walking back and forth", log)
        self.assertLessEqual(abs(end[0] - 368) + abs(end[1] + 52), 1)

    def test_a_walk_still_gliding_over_open_sand_is_not_taken_for_a_shorter_one(self):
        """2026-12-26 20:28:59, 20:42:14, 20:44:08: two tiles counted as one, and she was a tile off until four seconds later."""
        looks = [0, None]
        def shift(self_, before, after, options):
            if looks[1] is not before:
                looks[:] = 0, before
            looks[0] += 1
            return (options[1], .88) if looks[0] < 6 and len(options) > 3 else (options[-2], .99)
        end, way, log = self.walk((376, -54), (368, -54), lambda pos: [], shift=shift, tick=.03)
        self.assertEqual(end, way[-1])
        self.assertNotIn("reef step unclear", log)

    def test_a_step_over_open_sand_is_found_on_the_map(self):
        """2026-12-24 from 11:01:10: four steps in a row waited four seconds each, and the map had the tile all along."""
        never = lambda self, before, after, options: (options[0], .3)
        for doubts, expected in ((0, "step found on the map"), (2, "reef step unclear")):
            began, answers = lodge.time.monotonic(), iter([False] * doubts)
            certain = not doubts
            with patch.object(lodge, "after_step", side_effect=lambda walker, view, area, pos, options: (self.at[0], next(answers, True))):
                end, way, log = self.walk((376, -54), (372, -54), lambda pos: [], shift=never)
            self.assertIn(expected, log)
            self.assertEqual(end, way[-1])
            if certain:
                self.assertNotIn("reef step unclear", log)
                self.assertLess((lodge.time.monotonic() - began) / (len(way) - 1), 2.5)

    def test_krabby_is_seen_at_dusk_and_its_quest_is_hunted_from_the_beach(self):
        import campaign_state, coast, fast_io
        self.assertIn((-7, -1), lodge.spot(self.beach("beach-dusk"), "Krabby"))
        page = "Pinchin' Sands\r\nSo many Krabbies on the beach! \r\nKill Count: Krabby {}/6"
        counts, walks = iter([4, 5, 6]), []
        game = SimpleNamespace(event=Mock(), status=Mock())
        game.read = lambda completed=False: [] if completed else [page.format(now[0])]
        now = [3]
        def travel(game, tile, near=None, target=None, until=None):
            walks.append(target)
            now[0] = next(counts)
            lodge._gauges[:] = [60, 60 if now[0] != 4 else 30]             # the partner is hurt after the first fight
            self.assertEqual(until(game.read()), now[0] in (4, 6))
        with patch.object(lodge, "travel", travel), patch.object(lodge, "heal", side_effect=lambda g: lodge._gauges.__setitem__(slice(None), [60, 60])) as heal, \
             patch.object(lodge, "ask") as ask, patch.object(lodge, "_gauges", [60, 60]), \
             patch.object(fast_io, "_raw_snap", return_value=SimpleNamespace(info={"hud": {"map": coast.BEACH}})), \
             patch.object(campaign_state, "completed_names", return_value=["Pinchin' Sands"]):
            self.assertTrue(lodge.hunt(game, "Krabby", game.read()))
        self.assertEqual((walks, heal.call_count, ask.call_args.args[1]), (["Krabby"] * 3, 1, "Mama Kingler"))
        here = coast.HEALER[1][0], coast.HEALER[1][1] - 1
        for tile in (*lodge.HUNTS["Krabby"]["patrol"], (381, -66)):
            self.assertTrue(wr.route(here, tile, 1, verified_origin=True), tile)

    def test_open_krabby_quest_is_taken_up_and_the_giver_asked_first_afterwards(self):
        import coast, fast_io
        pages = iter([["Pinchin' Sands\nKill Count: Krabby 3/6"], [], [], [], [], [], []])
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: ["Completed Quests"] if completed else next(pages))
        shot = SimpleNamespace(info={"hud": {"map": coast.BEACH}})
        with patch.object(lodge, "finish_fight"), patch.object(fast_io, "_raw_snap", return_value=shot), \
             patch.object(lodge, "hunt", return_value=True) as hunt, patch.object(lodge, "heal"), \
             patch.object(lodge, "weak", return_value=False), patch.object(lodge, "ask") as ask:
            self.assertFalse(coast.play(game))
        self.assertEqual(hunt.call_args.args[1], "Krabby")
        self.assertEqual(ask.call_args_list[0].args[1], "Mama Kingler")

    def test_a_pause_in_the_middle_of_a_walk_keeps_the_position(self):
        # 2026-12-23 05:54:57: paused during four steps. The start looked 3 tiles around the tile from before them.
        import coast, tempfile
        view = self.beach("paused-in-a-walk")
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, PZ_RUN_DIRECTORY=str(HERE.__class__(folder) / "run")):
            self.assertEqual(coast.start(view, lodge.sure)[0], (363, -54))       # the picture alone is enough now
            with patch.object(coast, "locate", return_value=None):
                coast.keep((363, -58))
                self.assertIsNone(coast.start(view, lodge.sure)[0])
                coast.keep((363, -58), (0, 4))
                self.assertEqual(coast.start(view, lodge.sure)[0], (363, -54))
                coast.keep((363, -58), (-4, 0))                # the picture must fit the walk
                self.assertIsNone(coast.start(view, lodge.sure)[0])

    def test_rocks_at_the_forest_in_dawn_light_are_no_bosses(self):
        """2026-12-24 10:49:44: two rocks beside the grass sent her home. A Starmie in the same light must still be seen."""
        import coast, forest_look
        view = self.beach("rocks-at-dawn")
        self.assertEqual(coast.strangers(view), [])
        share = (forest_look._slope()[0]).reshape(446, -1)[:, :1, None]
        for name, tile in (("village-edge", (-1, -4)),):
            day = np.asarray(self.beach(name).convert("RGB")).astype(np.float32)
            dawn = day.copy()
            dawn[:446] = np.floor(day[:446] * .851 * (1 - share) + share * np.array(forest_look.TONES[0], np.float32))
            dawn = Image.fromarray(dawn.astype(np.uint8))
            dawn.info["hud"] = {"map": coast.BEACH}
            self.assertIn(tile, coast.strangers(dawn))
            # The same one on the sand of this very picture.
            x, y = 480 + 32 * (tile[0] + tile[1]), 256 + 16 * (tile[0] - tile[1])
            body = dawn.crop((x - 40, y - 64, x + 40, y + 16))
            mixed = view.copy()
            mixed.paste(body, (320, 290))
            mixed.info["hud"] = {"map": coast.BEACH}
            self.assertEqual(len(coast.strangers(mixed)), 1)

    def test_a_rock_in_the_dark_sand_at_dawn_is_no_boss(self):
        """2026-12-30 18:12:03: only dark sand low in the view, so its light was guessed wrong, and a rock kept her away."""
        import coast, forest_look
        view = self.beach("rock-in-the-dark-sand")
        self.assertEqual(coast.strangers(view), [])
        low = np.asarray(reef_light.bright(view)).astype(int)[390:440, 440:820]
        self.assertGreater((np.abs(low - reef_light.SHADE).max(2) <= 5).mean(), .8)
        # A Starmie on the rock's tile, put into this very light, must still be seen.
        day = np.asarray(self.beach("village-edge").crop((280, 240, 360, 320)).convert("RGB")).astype(np.float32)
        g, tone = reef_light.gain_of(view), np.array(forest_look.TONES[0], np.float32)
        share = (forest_look._slope()[0] * forest_look.toned(view, g)[1]).reshape(446, -1)[352:432, :1, None]
        lit = np.floor(day * g * (1 - share) + share * tone)
        a = np.array(view)
        body = np.abs(day - reef_light.SAND).max(2) > 12
        a[352:432, 376:456][body] = lit[body]
        mixed = Image.fromarray(a)
        mixed.info["hud"] = {"map": coast.BEACH}
        self.assertEqual(coast.strangers(mixed), [(4, -6)])

    def test_a_boss_in_the_colors_of_the_usual_ones_is_known_by_his_size(self):
        """2026-12-30 18:37:29: Feraligatr three tiles away counted as nobody, and she lost the fight against him."""
        import coast
        view = self.beach("feraligatr-at-dawn")
        self.assertEqual(coast.bosses(view, (312, -51)), [(0, -3)])
        self.assertEqual(coast.strangers(self.beach("beach-squirtle-and-wartortles")), [])

    def test_villagers_seen_from_the_beach_are_no_bosses(self):
        import coast
        frame = SimpleNamespace(info={"hud": {"map": coast.BEACH}})
        with patch.object(coast, "strangers", return_value=[(-15, 0), (0, -4)]):
            self.assertEqual(coast.bosses(frame, (345, -48)), [])
            self.assertEqual(coast.bosses(frame, (376, -53)), [(-15, 0), (0, -4)])
            self.assertEqual(coast.bosses(frame, (287, -49)), [(0, -4)])          # 2026-12-24 03:04:15: the edge of the forest

    def drawn(self, tile, place="cave", name="Glimmering Cave", noise=6):
        """Glimmering Cave as the world map draws it, in made-up colors."""
        import coast
        first = coast.region(name)[1]
        table, shade = coast.ground(place), np.array([(96, 88, 120), (40, 36, 60), (64, 58, 84), (24, 40, 72), (0, 0, 0), (0, 0, 0), (52, 60, 40)])
        if place == "cave":
            shade = np.array([(24, 72, 112), (10, 36, 58), (24, 58, 72), (56, 97, 170), (10, 36, 58), (48, 118, 140), (34, 92, 124), (80, 80, 80)])
        yy, xx = np.mgrid[:608, :960]
        def seen(x, y):
            u = np.rint((xx - x) / 64 + (yy - y) / 32).astype(int) + tile[0] - first[0]
            v = np.rint((xx - x) / 64 - (yy - y) / 32).astype(int) + tile[1] - first[1]
            inside = (u >= 0) & (v >= 0) & (u < table.shape[0]) & (v < table.shape[1])
            return np.where(inside, table[np.clip(u, 0, table.shape[0] - 1), np.clip(v, 0, table.shape[1] - 1)], 4)
        kinds, top = seen(480, 256), seen(480, 224)
        kinds = np.where(np.isin(top, (1, 2)), top, np.where(np.isin(kinds, (1, 2)), 7, kinds))
        if place == "wood":                     # raised land stands 28 pixels higher, above a wall
            kinds, top = seen(480, 256), seen(480, 228)
            kinds = np.where(np.isin(top, (1, 2)), top, np.where(np.isin(kinds, (1, 2)), 3, np.where(kinds == 6, 0, kinds)))
            for i, j in np.argwhere(table == 6):
                a, b = i + first[0] - tile[0], j + first[1] - tile[1]
                x, y = 480 + 32 * (a + b), 256 + 16 * (a - b) - 46
                if -33 <= x <= 993 and -31 <= y <= 639:            # the other thousands of trees are out of the picture
                    kinds[((xx - x) / 33) ** 2 + ((yy - y) / 31) ** 2 <= 1] = 6
        grain = np.random.default_rng(2).integers(-noise, noise + 1, (608, 960, 3))
        frame = Image.fromarray(np.clip(shade[kinds] + grain, 0, 255).astype(np.uint8))
        frame.info["hud"] = {"map": name}
        return frame

    def test_everybody_in_the_cave_is_seen_except_the_folk_of_the_camp(self):
        """2026-12-24, 11:35 and 11:39: a Riolu at one tile, then a Machop."""
        import coast, cave_look
        from PIL import Image
        for name, pos, expected in (("cave-riolu", (389, 197), [(-1, 0)]), ("cave-machop", (385, 193), [(-7, -7)])):
            with Image.open(Path(__file__).parents[1] / "levels" / "fixtures" / (name + ".png")) as image:
                frame = image.convert("RGB")
            frame.info["hud"] = {"map": "Glimmering Cave"}
            self.assertEqual(coast.wild(pos, coast.crowd(frame)), expected)
            self.assertEqual(coast.bosses(frame, pos), [])
            # The same body at twice its size is no creature that lives here.
            u, v = expected[0]
            x, y = 476 + 32 * (u + v), 256 + 16 * (u - v)
            small = frame.crop((x - 16, y - 28, x + 16, y + 4))
            frame.paste(small.resize((64, 64), Image.Resampling.NEAREST), (x - 32, y - 56))
            self.assertEqual(len(coast.bosses(frame, pos)), 1)
            self.assertIsNone(cave_look.figures(Image.new("RGB", (960, 608), (90, 60, 30))))

    def test_the_search_for_diglett_comes_first_and_ends(self):
        import coast, world_routing as wr
        pages = ["Tempered Fight\r\nDefeat the Steelix! That simple! \r\nKill Count: Steelix 0/1",
                 "Cave Resources\r\nThe cave is dark and in need of resources.\r\nKill Count:\r\nParas 16/7\r\nPidgey 12/10\r\nDiglett 0/7"]
        patrol = lodge.HUNTS["Diglett"]["patrol"]
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch.object(lodge, "_walked", set()), patch.object(lodge, "bosses_wanted", return_value=True):
            self.assertEqual(coast.plan(pages, True), "Diglett")
            self.assertIsNone(coast.plan(pages, False))
            self.assertIsNone(coast.for_a_person(pages))
            self.assertEqual(coast.plan([pages[1].replace("0/7", "7/7"), pages[0]], True), "Steelix")
            at = [(401, 197)]

            def travel(game, tile, **kw):
                way = wr.route(at[0], tile, 1, verified_origin=True)
                self.assertTrue(way, tile)
                at[0] = way[-1]
                return at[0]
            game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=pages))
            with patch.object(lodge, "travel", travel), patch.object(lodge, "heal"), patch.object(lodge, "_gauges", [60, 60]):
                self.assertTrue(lodge.hunt(game, "Diglett", pages))
            self.assertEqual(lodge._walked, set(patrol))
            self.assertEqual(lodge._round("Diglett"), set(patrol))               # kept for a restart
            with patch.object(lodge.time, "time", return_value=lodge.time.time() + 50000):
                self.assertEqual(lodge._round("Diglett"), set())                    # done: the next round begins
            for later, kept in ((50000, set(patrol[:1])), (300000, set())):         # not done: for three days
                lodge._round("Diglett", set(patrol[:1]))
                with patch.object(lodge.time, "time", return_value=lodge.time.time() + later):
                    self.assertEqual(lodge._round("Diglett"), kept)
            self.assertFalse(game.event.call_args.kwargs["found"])
            self.assertEqual(coast.plan(pages, True), "Steelix")

    def test_the_search_stays_away_from_aggron(self):
        """2026-12-26 23:18: he was in plain sight from 3 tiles on, she walked up to him and fainted in the first round."""
        import coast, cave_look, world_routing as wr
        with Image.open(HERE / "fixtures" / "cave-aggron-on-the-map.png") as im:
            frame = im.convert("RGB")
        frame.info["hud"] = {"map": "Glimmering Cave"}
        pos = 371, 166
        self.assertEqual(len(coast.bosses(frame, pos)), 1)
        self.assertNotIn(coast.bosses(frame, pos)[0], coast.crowd(frame))
        him = 375, 167
        gap = lambda way: min(abs(x - him[0]) + abs(y - him[1]) for x, y in way)
        risks = coast.wide_berth((0, 0), coast.CAVE_DANGERS)
        patrol = lodge.HUNTS["Diglett"]["patrol"]
        for here, there in zip((coast.CAVE_HEALER[1], *patrol), (*patrol, coast.CAVE_HEALER[1])):
            way = wr.route(here, there, 1, verified_origin=True, risks=risks)
            self.assertTrue(way, (here, there))
            self.assertGreaterEqual(gap(way), 8, (here, there))
        away = lodge.leave(pos, [(4, 1)])                  # once he is in sight she turns around
        self.assertTrue(away)
        self.assertGreaterEqual(gap(away[-1:]), 10)
        self.assertGreaterEqual(gap(away), 5)

    def test_a_place_in_view_is_where_a_creature_there_is_drawn(self):
        """It was mirrored until 2026-12-27: a boss was forgotten while out of sight, and kept although its place was empty."""
        import cave_look, coast
        with Image.open(Path(__file__).with_name("fixtures") / "cave-magnezone.png") as image:
            seen = [spot for spot, _ in cave_look.figures(image.convert("RGB"))]
        self.assertGreater(len(seen), 5)
        self.assertEqual([spot for spot in seen if abs(sum(spot)) < 14 and not coast.in_view(*spot)], [])
        self.assertTrue(coast.in_view(1, 8))                       # upper right, seen at 21:19:11
        self.assertFalse(coast.in_view(8, -8))                     # below the lower edge

    def test_the_blue_floor_of_the_cave_is_nobody(self):
        import cave_look
        with Image.open(Path(__file__).with_name("fixtures") / "cave-blue-floor.png") as image:
            self.assertEqual([spot for spot, large in cave_look.figures(image.convert("RGB")) if large], [])
        blue = {(48, 72, 120), (56, 96, 168)}
        self.assertFalse(blue & {color for kinds in (cave_look.KINDS, cave_look.BOSSES) for p in kinds.values() for color in p})

    def test_a_corner_in_plain_view_counts_after_the_second_try_even_after_a_restart(self):
        """2026-12-27 21:43: (353,232) seen from (350,227) again and again. A fight ended every try, and none was counted."""
        page = "Cave Resources\r\nKill Count:\r\nParas 16/7\r\nPidgey 12/10\r\nDiglett 0/7"
        corner, goals = (353, 232), []
        def travel(game, tile, **kw):
            goals.append(tile)
            if len(goals) == 1:
                raise lodge.Lost("a fight")
            return 350, 227
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=page))
        self.addCleanup(lodge._tries.clear)
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch.dict(lodge.HUNTS["Diglett"], patrol=(corner,)), patch.object(lodge.time, "sleep"), \
                patch.object(lodge, "_walked", set()), patch.object(lodge, "travel", travel), patch.object(lodge, "_gauges", [60, 60]):
            with self.assertRaises(lodge.Lost):
                lodge.search(game, "Diglett", page)
            self.assertTrue(lodge.search(game, "Diglett", page))
            self.assertEqual(lodge._round("Diglett"), {corner})
        self.assertEqual(len(goals), 2)
        self.assertNotIn("Diglett", lodge._tries)

    def test_corners_behind_a_boss_come_later(self):
        """2026-12-27 21:20: (335,167) came first, past one Magnezone to a second, and the first closed the way back."""
        b, east, west = (353, 186), (372, 181), (335, 167)
        page = "Cave Resources\r\nKill Count:\r\nParas 16/7\r\nPidgey 12/10\r\nDiglett 0/7"
        wary, goals = lodge.Wary(), []
        def travel(game, tile, **kw):
            goals.append(tile)
            if tile == b and goals.count(b) == 1:
                wary.seen = {(343, 187): lodge.time.monotonic() + 100}
            return tile
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=page))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), patch.object(lodge, "_wary", wary), \
                patch.dict(lodge.HUNTS["Diglett"], patrol=(b, west, east)), patch.object(lodge.time, "sleep"), \
                patch.object(lodge, "_walked", set()), patch.object(lodge, "travel", travel), patch.object(lodge, "_gauges", [60, 60]):
            self.assertEqual(lodge.past_a_boss(b, (west, east)), set())
            wary.seen = {(343, 187): lodge.time.monotonic() + 100}
            self.assertEqual(lodge.past_a_boss(b, (west, east)), {west})
            wary.seen = {}
            self.assertTrue(lodge.hunt(game, "Diglett", page))
        self.assertEqual(goals, [b, east, west])

    def test_magnezone_is_known_by_its_colors(self):
        """2026-12-27 21:19:43: "an unknown creature", with a Machop, a Meditite and others around."""
        import cave_look
        with Image.open(Path(__file__).with_name("fixtures") / "cave-magnezone.png") as image:
            view = image.convert("RGB")
        self.assertEqual(cave_look.boss_names(view), {(1, 3): "Magnezone"})
        self.assertEqual([spot for spot, large in cave_look.figures(view) if large], [(1, 3)])
        view.paste((24, 72, 112), (480 + 32 * 4 - 60, 200, 480 + 32 * 4 - 4, 230))                 # half of it hidden
        self.assertIn("Magnezone", cave_look.boss_names(view).values())
        for name in ("magnemite", "magnemite-beside", "magnemite-left", "tyrogue-machop"):
            with Image.open(Path(__file__).with_name("fixtures") / f"cave-{name}.png") as image:
                self.assertEqual(cave_look.boss_names(image.convert("RGB")), {})

    def test_a_boss_that_comes_closer_does_not_catch_her_at_the_turn(self):
        """2026-12-27 21:19:11 to 21:19:15: from 187 to 185 while she walked up to it. She stopped four tiles from him."""
        import coast
        looks, gaps = [], []
        def boss(pos):
            looks.append(pos)
            near = sum(p[1] >= 179 for p in looks)
            him = (343, 187 - min(2, max(0, near - 1))) if len(looks) < 40 else (333, 195)
            u, v = him[0] - pos[0], him[1] - pos[1]
            gaps.append(abs(u) + abs(v))
            return [(u, v)] if coast.in_view(u, v) else []
        end, way, log = self.walk((342, 175), (335, 167), boss, until=lambda pages: False, target="Diglett",
                                  area="Glimmering Cave", limit=90)
        self.assertLessEqual(abs(end[0] - 335) + abs(end[1] - 167), 6)
        self.assertGreaterEqual(min(gaps[:39]), 7)
        self.assertIn("waiting for a boss to move on", log)
        self.assertLess(len(way), 40)

    def test_a_boss_in_the_only_way_is_waited_for(self):
        """2026-12-27 01:04: Magnezone at the junction out of the cave's west. She walked past at two tiles, or gave up."""
        import coast
        home, corner = coast.CAVE_HEALER[1], (353, 186)
        def go(goal, until, stays):
            looks, gaps = [0], []
            def boss(pos):
                looks[0] += 1
                him = (340, 185) if looks[0] <= stays else (333, 167)
                u, v = him[0] - pos[0], him[1] - pos[1]
                if looks[0] <= stays:
                    gaps.append(abs(u) + abs(v))
                return [(u, v)] if coast.in_view(u, v) else []
            return *self.walk((328, 185), goal, boss, until=until, target=until and "Diglett", area="Glimmering Cave", limit=90), min(gaps)
        near = lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1])
        for goal, until in ((home, None), (corner, lambda pages: False)):
            end, way, log, gap = go(goal, until, 40)
            self.assertLessEqual(near(end, goal), 1)
            self.assertGreaterEqual(gap, 6)
            self.assertIn("waiting for a boss to move on", log)
        end, way, log, gap = go(corner, lambda pages: False, 10 ** 9)            # it stays: the other corners first
        self.assertIn("the boss did not move on", log)
        self.assertGreater(near(end, corner), 6)
        self.assertGreaterEqual(gap, 6)
        self.assertLessEqual(near(go(home, None, 10 ** 9)[0], home), 1)          # and home she goes past it in the end

    def test_the_walk_to_vileplume_keeps_to_the_emptier_tiles(self):
        """2026-12-27 20:09 to 20:13: two fights within thirty steps, and she had to go home."""
        import world_routing
        crowd = lodge.crowded_ground()
        way = lambda risks: world_routing.route((267, -43), (219, -24), 1, verified_origin=True, risks=risks)
        met = lambda path: sum(crowd.get(t, 0) for t in path)
        plain, quiet = way(None), way(crowd)
        self.assertLess(met(quiet), .9 * met(plain))
        self.assertLessEqual(len(quiet), len(plain) + 12)
        self.assertGreaterEqual(min(abs(x - 261) + abs(y + 24) for x, y in quiet), 13)          # Venusaur

    def test_the_way_south_leads_past_a_boss_at_the_junction(self):
        """2026-12-27, evening: Magnezone at (343, 187), 18 looks from (353, 186), and eleven corners in the south not searched."""
        import coast
        for him in ((343, 187), (344, 186)):
            for corner in ((341, 194), (338, 203), (353, 232)):
                gaps = []
                def boss(pos):
                    u, v = him[0] - pos[0], him[1] - pos[1]
                    gaps.append(abs(u) + abs(v))
                    return [(u, v)] if coast.in_view(u, v) else []
                with self.subTest(him=him, corner=corner):
                    end, way, log = self.walk((353, 186), corner, boss, until=lambda pages: False, target="Diglett",
                                              area="Glimmering Cave", limit=90)
                    self.assertLessEqual(abs(end[0] - corner[0]) + abs(end[1] - corner[1]), 6)
                    self.assertGreaterEqual(min(gaps), 4 if him[1] == 187 else 5)
                    self.assertNotIn("the boss did not move on", log)
                    self.assertNotIn("stepped away from creatures", log)
                    self.assertIn("waiting for a boss to move on", log)

    def test_a_fight_that_begins_while_somebody_is_asked_is_played_at_once(self):
        """2026-12-27 02:08:19 to 02:08:36: three clicks and two waits passed before the fight was noticed."""
        import fast_io, talk
        now, fought, asked = [0.], [], []
        fighting = lambda: now[0] >= .5 and not fought or now[0] >= 10
        view = SimpleNamespace(info={"hud": {"map": "Coral Reef"}})
        def fight(game):
            fought.append(now[0])
            return True
        page = ("Lapras says: Hello.", ["Ok"])
        with patch.object(lodge.time, "monotonic", lambda: now[0]), patch.object(lodge.time, "sleep", lambda s: now.__setitem__(0, now[0] + s)), \
                patch.object(lodge, "travel", lambda game, tile, **kw: tile), patch.object(lodge, "quest_marks", return_value=[]), \
                patch.object(fast_io, "_raw_snap", return_value=view), patch.object(fast_io, "click"), \
                patch.object(talk, "dialog", lambda: page if fought else (None, [])), patch.object(lodge, "finish_fight", fight), \
                patch.object(lodge, "converse", lambda *a: asked.append(1) or True), patch.object(lodge, "fighting", fighting):
            self.assertTrue(lodge.ask(SimpleNamespace(event=Mock()), "Lapras", (-42, 380)))
            self.assertLess(fought[0], 1)
            self.assertEqual(asked, [1])
            now[0] = 5.
            self.assertTrue(lodge.rest(20))
            self.assertLess(now[0], 10.5)
            now[0] = 5.
            self.assertFalse(lodge.rest(3))

    def test_a_corner_beside_a_boss_comes_again_later(self):
        page = ["Cave Resources\r\nKill Count:\r\nDiglett 0/7"]
        a, b, c = (353, 186), (345, 187), (344, 174)
        goals = []
        def travel(game, tile, **kw):
            goals.append(tile)
            return (330, 185) if tile == a or tile == b and goals.count(b) == 1 else tile
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=page))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch.dict(lodge.HUNTS["Diglett"], patrol=(a, b, c)), patch.object(lodge.time, "sleep"), \
                patch.object(lodge, "_walked", set()), patch.object(lodge, "travel", travel), patch.object(lodge, "_gauges", [60, 60]):
            self.assertTrue(lodge.hunt(game, "Diglett", page))
            self.assertEqual(goals, [a, b, c, a, b, a])
            self.assertEqual(lodge._round("Diglett"), {b, c})                    # never seen: a restart looks there again

    def test_the_search_stops_with_the_count_and_heals_on_the_way(self):
        page = "Cave Resources\r\nKill Count:\r\nParas 16/7\r\nPidgey 12/10\r\nDiglett {}/7"
        gauges, healed = [30, 60], []

        def heal(game):
            healed.append(1)
            gauges[:] = [60, 60]
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(side_effect=[[page.format(3)], [page.format(7)]]))
        with tempfile.TemporaryDirectory() as tmp, patch.dict(os.environ, LOCALAPPDATA=tmp), \
                patch.object(lodge, "_walked", set()), patch.object(lodge, "travel", lambda game, tile, **kw: tile), \
                patch.object(lodge, "heal", heal), patch.object(lodge, "_gauges", gauges):
            self.assertTrue(lodge.hunt(game, "Diglett", [page.format(0)]))
            self.assertEqual(len(lodge._walked), 1)
        self.assertEqual(healed, [1])
        self.assertTrue(game.event.call_args.kwargs["found"])

    def test_the_cave_boss_is_found_only_near_his_place(self):
        import coast, cave_look
        frame = SimpleNamespace(info={"hud": {"map": "Glimmering Cave"}})
        with patch.object(cave_look, "figures", lambda f, widest=84: [((1, 5), True), ((0, 1), False)]):
            self.assertEqual(coast.lair(frame, (403, 246)), (404, 251))
            self.assertIsNone(coast.lair(frame, (381, 199)))
        self.assertEqual(lodge.prey(frame, "Steelix"), [])

    def test_weak_ones_in_the_cave_do_not_turn_her_around(self):
        """2026-12-27 00:34: six steps back at level 51 in two minutes, and home three times with 54 to 60 of 60 health."""
        beside = lambda pos: [(1, 1), (-1, 2), (2, 1), (0, 4)]
        for own, gauges, steps in ((51, [54, 60], False), (12, [54, 60], True), (51, [30, 60], True)):
            with patch.object(lodge, "level", return_value=own), patch.object(lodge, "_gauges", gauges):
                try:
                    self.walk((368, 169), (370, 159), lambda pos: [], crowd=beside, target="Diglett", area="Glimmering Cave", limit=40)
                except (InterruptedError, lodge.Lost):
                    pass
                self.assertIs("stepped away from creatures" in self.log, steps, (own, gauges))
        with patch.dict(lodge._ill, me=True, ally=False, healed=False), patch.object(lodge, "_gauges", [58, 60]):
            self.assertFalse(lodge.weak(lodge.limit_of("Diglett")))
            self.assertTrue(lodge.weak(lodge.limit_of("Magnemite")))

    def test_the_boss_of_the_forest_is_met_at_its_place(self):
        import coast, forest_look
        pages = ["Forest\r\nx\r\nKill Count:\r\nVileplume 0/1\r\nBellossom 0/1"]
        for wanted, kind in ((True, "Vileplume"), (False, None)):
            with patch.object(lodge, "bosses_wanted", return_value=wanted):
                self.assertEqual(coast.plan(pages), kind)
                self.assertIs(bool(coast.for_a_person(pages)), not wanted)
        self.addCleanup(coast._nobody.update, until=0.)
        with patch.object(forest_look, "giants", return_value=[]):
            for hunted, start in (("Vileplume", (222, -29)), ("Pachirisu", (222, -29))):
                end, way, log = self.walk(start, (219, -24), lambda pos: [], until=lambda pages: False, target=hunted,
                                          area="Happy Forest", hunting=hunted == "Vileplume", limit=60)
                self.assertIs(coast.WOOD_BOSS in way, hunted == "Vileplume", hunted)
                if hunted == "Vileplume":
                    self.assertLessEqual(abs(end[0] - 219) + abs(end[1] + 24), 1)       # nobody there: she waits beside it
        coast._nobody["until"] = 0.
        frame = SimpleNamespace(info={"hud": {"map": "Happy Forest"}})
        for seen, tile in (([(1, 4)], (220, -20)), ([(9, 9)], (219, -21)), ([], (219, -21))):
            with patch.object(forest_look, "giants", return_value=seen), patch.object(forest_look, "creatures", return_value=[]):
                self.assertEqual(coast.lair(frame, (219, -24)), tile)

    def test_the_journal_page_of_the_two_bosses(self):
        """The real page of 2026-12-27 02:15, beside the quest that was open before."""
        import coast
        page = ("Mother & Father Nature\r\nI think Ludicolo was flirting with Vileplume's Bellosom...\r\n"
                "Kill Count:\r\nBellossom {}/1\r\nVileplume {}/1")
        cave = "Cave Resources\r\nx\r\nKill Count:\r\nParas 16/7\r\nPidgey 12/10\r\nDiglett 0/7"
        with patch.object(lodge, "bosses_wanted", return_value=True), patch.object(lodge, "_walked", set()):
            for counts in ((0, 0), (1, 0), (0, 1)):
                pages = [cave, page.format(*counts)]
                self.assertEqual((coast.plan(pages), coast.plan(pages, True)), ("Vileplume", "Diglett"))
                self.assertEqual(lodge.progress(lodge.about(pages, "Vileplume"))[1:], (sum(counts), 2))
        self.assertEqual(lodge.at_the_lair("Vileplume", (219, -24)), {"expected": ("Vileplume", "Bellossom")})
        for target, pos in (("Vileplume", (260, -50)), ("Vileplume", None), ("Pachirisu", (219, -24)), (None, (219, -24))):
            self.assertEqual(lodge.at_the_lair(target, pos), {})

    def test_venusaur_is_known_and_kept_away_from(self):
        """2026-12-27 02:26: he stood eight tiles away without a name, and she would have walked up to him."""
        import coast, forest_look
        view = self.wood_view("forest-venusaur")
        self.assertEqual(forest_look.bosses(view), [(8, 1)])
        self.assertEqual(forest_look.bosses(self.wood_view("heracross-beside-the-patrol")), [])
        him = (262, -30)
        gaps = []
        def seen(frame):
            u, v = him[0] - self.at[0][0], him[1] - self.at[0][1]
            gaps.append(abs(u) + abs(v))
            return [(u, v)] if coast.in_view(u, v) else []
        def go():
            gaps.clear()
            end, way, log = self.walk((263, -45), (253, -34), lambda pos: [], until=lambda pages: False, target="Vileplume", area="Happy Forest")
            self.assertLessEqual(abs(end[0] - 253) + abs(end[1] + 34), 1)
            return min(gaps), log
        with patch.object(forest_look, "bosses", side_effect=seen):
            near, log = go()
        self.assertGreaterEqual(near, 8)

    def test_vileplume_is_known_and_the_tile_beside_him_is_no_doubt(self):
        """2026-12-27 03:10:35: he had no name, and she stood still between three others because walls hid the ground."""
        import coast, forest_look
        view, here = self.wood_view("forest-vileplume"), (224, -24)
        self.assertEqual([s for s, name, _ in forest_look.creatures(view) if name == "Vileplume"], [(-5, 3)])
        self.assertEqual(coast.lair(view, here), (219, -21))
        self.assertFalse(coast.doubtful(view, here))
        for other in ((225, -24), (224, -21), (230, -24)):
            self.assertTrue(coast.doubtful(view, other), other)
        for name in ("forest-venusaur", "heracross-beside-the-patrol"):
            self.assertNotIn("Vileplume", [n for _, n, _ in forest_look.creatures(self.wood_view(name))])

    def test_she_waits_at_a_distance_until_a_scyther_has_left_the_boss(self):
        import coast
        self.addCleanup(coast._nobody.update, until=0.)
        way = [(229 - k, -24) for k in range(11)]
        wait, pos, goal = lodge.Approach(), (229, -24), (219, -21)
        self.assertTrue(wait(way, [(-11, 0)], pos, goal, 0))
        self.assertTrue(wait(way, [(-11, 0)], pos, goal, 5))
        self.assertFalse(wait(way, [(-11, -14)], pos, goal, 10))            # he has left
        self.assertFalse(wait(way, [], pos, goal, 11))
        self.assertFalse(wait(way[7:], [(-4, 0)], (222, -24), goal, 12))     # that close she goes through
        self.assertFalse(wait([(250, -24), *way], [(-31, 0)], (250, -24), goal, 13))
        self.assertTrue(all(wait(way, [(-11, 0)], pos, goal, 20 + k) for k in range(100)))
        self.assertFalse(all(wait(way, [(-11, 0)], pos, goal, 120 + k) for k in range(40)))
        self.addCleanup(lodge._gauges.__setitem__, slice(None), list(lodge._gauges))
        lodge._gauges.clear()                             # how fit they are is not known
        looks = []
        def scyther(at):                                  # he stands beside the boss for the first looks
            looks.append(at)
            him = (218, -24) if len(looks) < 25 else (205, -40)
            return [(him[0] - at[0], him[1] - at[1])]
        end, way, log = self.walk((236, -25), (219, -21), lambda pos: [], until=lambda pages: False, target="Vileplume",
                                  area="Happy Forest", fearful=scyther, hunting=True)
        self.assertLessEqual(abs(end[0] - 219) + abs(end[1] + 21), 1)
        self.assertEqual([log.count(e) for e in ("waiting for a way to the boss", "the way to the boss is free")], [1, 1])
        self.assertGreaterEqual(min(abs(x - 219) + abs(y + 21) for x, y in looks[:24]), 7)
        self.addCleanup(lodge._boss.pop, "guarded", None)
        end, way, log = self.walk((236, -25), (219, -21), lambda pos: [], until=lambda pages: False, target="Vileplume",
                                  area="Happy Forest", fearful=lambda at: [(218 - at[0], -24 - at[1])], hunting=True)
        self.assertGreaterEqual(abs(end[0] - 219) + abs(end[1] + 21), 7)             # he never leaves
        self.assertEqual(log[-1], "the boss is guarded, trying again later")
        self.assertTrue(lodge._boss["guarded"])

    def test_she_knows_her_tile_between_trees_and_walls(self):
        """2026-12-29 03:37:26: eight tiles from Vileplume she stood still for a minute, through two fights."""
        import coast
        view = self.wood_view("forest-between-trees")
        self.assertFalse(coast.doubtful(view, (220, -28)))
        for other in ((221, -28), (220, -27), (224, -28), (216, -24)):
            self.assertTrue(coast.doubtful(view, other), other)

    def test_fresh_and_close_she_goes_straight_to_the_boss(self):
        """2026-12-29 03:35:27: two Scyther stayed beside him, and she turned back twelve steps before him."""
        self.addCleanup(lodge._gauges.__setitem__, slice(None), list(lodge._gauges))
        self.addCleanup(lodge._well.__setitem__, 0, lodge._well[0])
        goal, swift = (219, -21), [(3, -1), (-1, -10)]
        lodge._gauges[:], lodge._well[0] = [60, 55], None
        for pos in ((216, -19), (214, -23), (214, -29), (220, -28)):
            steps = lodge.last_steps(pos)
            self.assertLessEqual(steps, 15)
            wait = lodge.Approach()
            self.assertFalse(wait([pos, goal], swift, pos, goal, 0, True, swift, steps))
            self.assertTrue(wait.through)
        self.assertIsNone(lodge.last_steps((231, -25)))                                 # too far, she waits as before
        lodge._gauges[:] = [60, 54]
        self.assertIsNone(lodge.last_steps((216, -19)))
        lodge._gauges[:] = []
        self.assertIsNone(lodge.last_steps((216, -19)))                                 # nothing is known
        lodge._well[0] = time.monotonic()
        self.assertEqual(lodge.last_steps((216, -19)), 13)                              # straight from the healer

    def test_a_pause_after_the_healer_does_not_send_her_back_to_him(self):
        """2026-12-29 03:28:45, two minutes on the beach."""
        self.addCleanup(lodge._gauges.__setitem__, slice(None), list(lodge._gauges))
        self.addCleanup(lodge._well.__setitem__, 0, lodge._well[0])
        lodge._gauges[:], lodge._well[0] = [], None
        self.assertTrue(lodge.unsure())
        with patch.object(lodge, "ask", return_value=True), patch.object(lodge, "keep"), patch("move_bar.improve"), \
                patch.object(lodge, "_map_name", lambda: "AguaVerde Village"):
            lodge.heal(SimpleNamespace(event=lambda *a, **k: None))
        self.assertFalse(lodge.unsure())
        lodge.watching(SimpleNamespace(event=lambda *a, **k: None))                     # a fight begins
        self.assertTrue(lodge.unsure())

    def test_a_scyther_out_of_sight_still_guards_the_boss(self):
        """2026-12-27 20:16:50: "the way is free" after two seconds, three tiles further back, four times in a row."""
        wait, goal = lodge.Approach(), (219, -21)
        way = lambda x: [(x - k, -24) for k in range(x - 218)]
        self.assertTrue(wait(way(229), [(-8, -2), (-11, 1)], (229, -24), goal, 0))
        self.assertTrue(wait(way(234), [], (234, -26), goal, 2))                    # 20 tiles from the boss
        self.assertFalse(wait(way(229), [], (229, -24), goal, 40))                  # seen empty

    def test_a_wide_way_around_scyther_and_heracross_together(self):
        """2026-12-30 11:53:19: the plain way to Vileplume led past the Heracross at one tile, and both caught her."""
        import forest_look
        scyther, beetle, start, goal = (245, -36), (244, -29), (253, -34), (218, -21)
        near = lambda way, who: min(abs(x - who[0]) + abs(y - who[1]) for x, y in way)
        def go(*who):
            spots = lambda at: [((x - at[0], y - at[1]), name) for (x, y), name in who if lodge.coast.in_view(x - at[0], y - at[1])]
            with patch.object(forest_look, "creatures", side_effect=lambda frame: [(s, n, []) for s, n in spots(self.at[0])]):
                return self.walk(start, goal, lambda pos: [], until=lambda pages: False, target="Vileplume", limit=200,
                                 area="Happy Forest", hunting=True, fearful=lambda at: [s for s, _ in spots(at)])
        self.addCleanup(lodge._gauges.__setitem__, slice(None), list(lodge._gauges))
        lodge._gauges[:] = [60, 60]
        end, way, log = go((scyther, "Scyther"), (beetle, "Heracross"))
        self.assertLessEqual(abs(end[0] - goal[0]) + abs(end[1] - goal[1]), 1)
        self.assertGreaterEqual(min(near(way, scyther), near(way, beetle)), 6)
        self.assertLessEqual(len(way), 100)
        self.assertEqual(log.count("keeping away from Scyther and Heracross together"), 1)
        for alone in ([(scyther, "Scyther")], [(beetle, "Heracross")]):
            self.assertNotIn("keeping away from Scyther and Heracross together", go(*alone)[2])

    def test_when_the_wide_way_ends(self):
        pair, goal = lodge.Pair(), (218, -21)
        two = [((-8, -2), "Scyther"), ((-9, 5), "Heracross")]
        self.assertTrue(pair((253, -34), two, goal, 0))
        self.assertTrue(pair((258, -34), [], goal, 20))                   # out of the view, not gone
        self.assertTrue(pair((253, -34), two, goal, 89))
        self.assertFalse(pair((253, -34), two, goal, 92))                 # not for ever
        self.assertFalse(lodge.Pair()((253, -34), [((-8, -2), "Scyther"), ((9, 5), "Heracross")], goal, 0))       # far apart
        self.assertFalse(lodge.Pair()((253, -34), [((-1, -1), "Scyther"), ((-2, 1), "Heracross")], goal, 0))      # beside her
        self.assertFalse(lodge.Pair()((229, -24), [((-8, 2), "Scyther"), ((-8, 5), "Heracross")], goal, 0))       # at the goal

    def test_with_full_health_she_goes_past_those_who_stay(self):
        way, pos, goal = [(229 - k, -24) for k in range(11)], (229, -24), (219, -21)
        two = [(-8, -2), (-11, 1)]
        alone = lodge.Approach()
        self.assertFalse(alone(way, two[:1], pos, goal, 0, True))                   # one: at once
        self.assertTrue(alone.through)
        self.assertFalse(alone(way, two, pos, goal, 1, True))                       # and she does not turn round again
        both = lodge.Approach()
        self.assertEqual([both(way, two, pos, goal, t, True) for t in (0, 4, 7, 9)], [True, True, True, False])
        worn = lodge.Approach()
        self.assertTrue(all(worn(way, two[:1], pos, goal, t) for t in range(0, 100, 4)))
        self.addCleanup(lodge._gauges.__setitem__, slice(None), list(lodge._gauges))
        lodge._gauges[:] = [60, 60]
        end, _, log = self.walk((236, -25), goal, lambda pos: [], until=lambda pages: False, target="Vileplume",
                                area="Happy Forest", hunting=True,
                                fearful=lambda at: [(218 - at[0], -24 - at[1]), (221 - at[0], -26 - at[1])])
        self.assertLessEqual(abs(end[0] - 219) + abs(end[1] + 21), 1)
        self.assertEqual(log.count("going past those who guard the boss"), 1)
        self.assertNotIn("the boss is guarded, trying again later", log)

    def test_she_lets_a_scyther_on_the_way_pass_first_even_when_fit(self):
        """2026-12-28 20:11: past a Scyther after three seconds, and into two of them eight seconds later."""
        goal = (219, -21)
        way = [(236, -29 + k) for k in range(5)] + [(235 - k, -25) for k in range(17)]
        seen = [(-9, 4)]                                                              # (227, -25), from (236, -29)
        wait = lodge.Approach()
        self.assertTrue(wait(way, seen, way[0], goal, 0, True, seen))
        self.assertTrue(wait(way, seen, way[0], goal, 5, True, seen))
        self.assertFalse(wait(way, [], way[0], goal, 21, True, []))                   # he has left
        self.assertFalse(wait.through)
        self.assertFalse(wait(way, [(4, -20)], way[0], goal, 22, True, [(4, -20)]))   # far from the way
        stays = lodge.Approach()
        waited = [stays(way, seen, way[0], goal, t, True, seen) for t in range(0, 120, 2)]
        self.assertEqual(waited, [t <= 90 for t in range(0, 120, 2)])                 # not for ever
        import forest_look
        looks = []
        def scyther(at):
            looks.append(at)
            him = (227, -25) if len(looks) < 25 else (205, -40)
            return [(him[0] - at[0], him[1] - at[1])]
        self.addCleanup(lodge._gauges.__setitem__, slice(None), list(lodge._gauges))
        lodge._gauges[:] = [60, 60]
        with patch.object(lodge, "named", lambda frame, pos, spots: [["Scyther", pos[0] + u, pos[1] + v] for u, v in spots]):
            end, _, log = self.walk((236, -29), goal, lambda pos: [], until=lambda pages: False, target="Vileplume",
                                    area="Happy Forest", hunting=True, fearful=scyther)
        self.assertLessEqual(abs(end[0] - 219) + abs(end[1] + 21), 1)
        self.assertEqual([log.count(e) for e in ("waiting for a way to the boss", "the way to the boss is free")], [1, 1])
        self.assertGreaterEqual(min(abs(x - 227) + abs(y + 25) for x, y in looks[:24]), 9)

    def test_turning_back_costs_extra_for_a_while(self):
        """2026-12-27 03:36:45: (252,-44) and (252,-48) in turn while Scyther and Chansey came closer."""
        trail = lodge.Trail()
        trail.step((252, -44), (252, -48), 100)
        self.assertEqual(set(trail.costs(101)), {(252, -44), (252, -45), (252, -46), (252, -47)})
        trail.step((252, -48), (248, -48), 110)
        self.assertEqual(len(trail.costs(111)), 8)
        self.assertNotIn((248, -48), trail.costs(111))
        self.assertEqual(set(trail.costs(125)), {(252, -48), (251, -48), (250, -48), (249, -48)})
        trail.step((1, 1), (3, 4), 130)                           # a corrected position is no walk
        self.assertEqual(trail.costs(131), {})
        # Where everybody stood in each look of that walk. Without the extra cost she turns around here as she did live.
        looks = [{'Scyther': [(260, -44)], 'Heracross': [(252, -50)]},
                 {'Scyther': [(259, -44)], 'Chansey': [(255, -40)], 'Heracross': [(252, -49)]},
                 {'Scyther': [(258, -44)], 'Chansey': [(255, -41)], 'Heracross': [(251, -49), (244, -43)]},
                 {'Chansey': [(255, -42)], 'Scyther': [(257, -44)], 'Heracross': [(251, -50), (244, -43), (244, -48)], 'Vigoroth': [(244, -42)]},
                 {'Heracross': [(251, -50), (244, -49), (244, -43), (240, -50)], 'Chansey': [(254, -42)], 'Scyther': [(257, -44)]},
                 {'Scyther': [(257, -43)], 'Heracross': [(244, -44), (250, -50), (245, -49)], 'Vigoroth': [(244, -42)]},
                 {'Scyther': [(256, -43)], 'Heracross': [(244, -43), (250, -50), (245, -50)], 'Vigoroth': [(244, -42)]},
                 {'Chansey': [(253, -44)], 'Heracross': [(250, -50), (244, -44), (240, -50)], 'Scyther': [(256, -43)], 'Vigoroth': [(244, -42)]},
                 {'Chansey': [(253, -45)], 'Heracross': [(249, -50), (244, -49), (245, -44), (240, -50)], 'Scyther': [(256, -44)]},
                 {'Heracross': [(248, -50), (244, -50), (245, -44), (240, -50)], 'Chansey': [(253, -46)], 'Vigoroth': [(245, -42)], 'Scyther': [(256, -45)]},
                 {'Chansey': [(253, -46)], 'Heracross': [(248, -50), (245, -45), (244, -50), (240, -49)], 'Scyther': [(256, -45)], 'Vigoroth': [(245, -42)]},
                 {'Heracross': [(248, -49), (244, -49), (245, -45), (240, -48)], 'Chansey': [(253, -47)], 'Vigoroth': [(245, -42)], 'Scyther': [(256, -45)]}]
        import forest_look
        def paces():
            n = [-1]
            def seen(frame=None):
                x, y = self.at[0]
                return sorted((((u - x, v - y), name, []) for name, spots in looks[min(max(n[0], 0), len(looks) - 1)].items() for u, v in spots),
                              key=lambda c: abs(c[0][0]) + abs(c[0][1]))
            def strong(pos):
                n[0] += 1
                return [spot for spot, name, _ in seen() if name in lodge.FEARED + lodge.WARY]
            with patch.object(forest_look, "creatures", side_effect=seen), patch.object(forest_look, "bosses", return_value=[]), \
                    patch.object(forest_look, "giants", return_value=[]):
                end, way, log = self.walk((257, -45), (225, -40), lambda pos: [], until=lambda pages: False, target="Vileplume",
                                          area="Happy Forest", fearful=strong, crowd=lambda pos: [c[0] for c in seen()], limit=60)
            return len(way) - len(set(way))
        self.assertEqual(paces(), 0)
        with patch.object(lodge.Trail, "COST", 0):
            self.assertGreaterEqual(paces(), 3)

    def test_she_goes_home_when_the_boss_stays_guarded(self):
        import fast_io
        page, did = ["Mother & Father Nature\nKill Count:\nBellossom 0/1\nVileplume 0/1"], []
        full = ["Mother & Father Nature\nKill Count:\nBellossom 1/1\nVileplume 1/1"]
        def travel(game, tile, near=None, target=None, until=None):
            did.append("walk")
            if did.count("walk") == 1:
                lodge._boss["guarded"] = True
            else:
                lodge._journal[:] = [full]
        view = SimpleNamespace(info={"hud": {"map": "Happy Forest", "level": 50}})
        lodge._gauges[:] = [60, 60]
        lodge._journal.clear()
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=page))
        with patch.object(lodge, "travel", travel), patch.object(lodge, "heal", lambda game: did.append("heal")), \
                patch.object(lodge, "under_way", return_value=False), patch.object(lodge, "ask"), patch.object(lodge, "rest"), patch.object(fast_io, "_raw_snap", return_value=view), \
                patch("campaign_state.completed_names", return_value=["Mother & Father Nature"]):
            self.assertTrue(lodge.hunt(game, "Vileplume", page))
        self.assertEqual(did, ["walk", "heal", "walk"])
        self.assertNotIn("guarded", lodge._boss)

    def test_two_uncounted_steps_beside_the_boss_are_found_at_once(self):
        """2026-12-30 12:35:59: believed at (221, -26), really at (219, -26). It took almost four minutes."""
        import coast
        view = self.wood_view("forest-beside-vileplume")
        for believed in ((221, -26), (220, -26), (219, -24)):
            self.assertEqual(coast.nearby(view, believed), (219, -26), believed)
        self.assertIsNone(coast.nearby(view, (226, -26)))                   # too far away for this
        self.assertIsNone(coast.nearby(self.wood_view("forest-vileplume"), (231, -24)))

    def test_a_restart_beside_the_boss_goes_on(self):
        """2026-12-30 12:39:38: home from five tiles away with 52 and 60 of 60."""
        import coast
        self.addCleanup(lodge._gauges.__setitem__, slice(None), list(lodge._gauges))
        view = self.wood_view("forest-beside-vileplume")
        for gauges, tile, target, goes in (([52, 60], (219, -26), "Vileplume", True), ([44, 60], (219, -26), "Vileplume", False),
                                           ([60], (219, -26), "Vileplume", False), ([52, 60], (260, -50), "Vileplume", False),
                                           ([52, 60], None, "Vileplume", False), ([52, 60], (219, -26), "Scyther", False)):
            lodge._gauges[:] = gauges
            with patch.object(coast, "start", return_value=(tile, [])):
                self.assertIs(lodge.under_way(view, target), goes, (gauges, tile, target))

    def test_meganium_half_behind_a_tree_is_a_boss(self):
        """2026-12-30 12:42:09: a fight against him and three others, the first one lost since Dec 26."""
        import forest_look
        self.assertEqual(forest_look.bosses(self.wood_view("forest-meganium")), [(1, 2)])
        for name in ("forest-by-day", "forest-beside-vileplume", "forest-vileplume"):
            self.assertEqual(forest_look.bosses(self.wood_view(name)), [], name)

    def test_scizor_in_the_open_is_a_boss(self):
        """2026-12-31 17:28:52: in plain view without a name. She walked up to him and lost all her health before her first turn."""
        import forest_look
        view = lambda: self.wood_view("forest-scizor")
        self.assertEqual(forest_look.bosses(view()), [(-3, 2)])
        self.assertIn(((-3, 2), "Scizor"), [c[:2] for c in forest_look.creatures(view())])
        # A boss nobody has a picture of: large and red is enough.
        others = {name: marks for name, marks in forest_look.OTHERS.items() if name != "Scizor"}
        with patch.object(forest_look, "OTHERS", others), patch.object(forest_look, "among", return_value=[]):
            self.assertIn(((-3, 2), forest_look.RED), [c[:2] for c in forest_look.creatures(view())])
            self.assertEqual(forest_look.bosses(view()), [(-3, 2)])
        self.assertFalse({"Scizor", forest_look.RED} & set(lodge.HUNTS))                 # nobody goes looking for him again

    def test_the_way_to_a_boss_is_not_given_up_over_ordinary_ones(self):
        """2026-12-27 02:26:48: "corner given up" at (252, -28), 37 tiles from Vileplume."""
        there = (247, -28), (248, -25), (247, -29), (241, -26)
        near = lambda pos: [(x - pos[0], y - pos[1]) for x, y in there if abs(x - pos[0]) + abs(y - pos[1]) <= 9]
        for target, goes_on in (("Vileplume", True), ("Pachirisu", False)):
            held = iter([False, False, True])
            with patch.object(lodge.Headway, "held", lambda self, away, strong: next(held, False)):
                end, way, log = self.walk((253, -36), (241, -28), lambda pos: [], until=lambda pages: False, target=target,
                                          area="Happy Forest", fearful=near, limit=60)
            self.assertIs("corner given up" in log, not goes_on)
            self.assertIs("going on between the creatures" in log, goes_on)
            self.assertIs(abs(end[0] - 241) + abs(end[1] + 28) <= 1, goes_on)

    def test_the_usual_ones_of_the_forest_are_not_large(self):
        import forest_look
        large = [name for name in ("heracross-beside-the-patrol",) if forest_look.giants(self.wood_view(name))]
        self.assertEqual(large, [])

    def wood_view(self, name):
        with Image.open(HERE / "fixtures" / f"{name}.png") as im:
            view = im.convert("RGB")
        view.info["hud"] = {"map": "Happy Forest"}
        return view

    def test_a_boss_quest_is_accepted_with_the_setting(self):
        import play, talk
        for allowed, wanted in ((True, "Yes"), (False, "No")):
            pressed, game = [], SimpleNamespace(event=Mock())
            with patch.object(play, "press_button", lambda b: pressed.append(b) or True), patch.object(lodge, "settled", lambda p: p), \
                    patch.object(talk, "dialog", lambda: (None, [])), patch.object(lodge, "setting", lambda n: allowed and n == "boss_quests"), \
                    patch.dict(os.environ, {"PZ_BOSS_QUESTS": ""}):
                try:
                    lodge.converse(game, "Miner Machoke", ("An angry Steelix! Will you deal with him?", ["Yes", "No"]), True)
                except lodge.Choice:
                    self.assertFalse(allowed)
            self.assertEqual(pressed, [wanted])

    def test_the_way_through_glimmering_cave_is_known(self):
        import coast, world_routing as wr
        opened = patch.object(wr, "OPENED", set(wr.CRYSTALS))
        opened.start()
        self.addCleanup(opened.stop)
        way = wr.route(coast.CAVE_LANDING, coast.CAVE_HEALER[1], 1, verified_origin=True,
                       risks=coast.wide_berth((0, 0), [coast.CAVE_BOSS]))
        self.assertTrue(way and len(way) < 100)
        self.assertGreaterEqual(min(abs(x - 404) + abs(y - 249) for x, y in way), 4)
        for name, tile in coast.CAVE_GIVERS:
            self.assertTrue(wr.route(way[-1], tile, 1, verified_origin=True), name)
        self.assertTrue(coast.here("Glimmering Cave") and not coast.misplaced(way[5], "Glimmering Cave"))
        self.assertTrue(coast.misplaced((394, -58), "Glimmering Cave"))
        for tile in way[::12]:
            view = self.drawn(tile)
            self.assertEqual(coast.scores(view)[0][1], tile)
            self.assertEqual(coast.scores(view, (tile[0] + 1, tile[1] - 1), 2)[0][1], tile)

    def test_others_are_fought_when_the_hunted_kind_stays_away(self):
        with patch.dict(lodge._sighted, clear=True):
            for second in range(1000, 1071, 10):                                   # the hunt begins
                self.assertFalse(lodge.scarce("Corphish", [], float(second)))
            self.assertTrue(lodge.scarce("Corphish", [], 1075.))
            self.assertFalse(lodge.scarce("Corphish", [(2, 1)], 1080.))           # one shows up
            self.assertFalse(lodge.scarce("Corphish", [], 1100.))
            self.assertFalse(lodge.scarce("Corphish", [], 1300.))                 # back from the healer

    def test_the_hunt_in_happy_forest_knows_its_place(self):
        import coast, world_routing as wr
        page = ["Oye, Chaos!\r\nThis is chaotic! The Happy Forest is mad! \r\nKill Count:\r\nScyther 5/5\r\nHeracross 1/5\r\nGloom 0/5"]
        self.addCleanup(lodge._short.clear)
        self.assertEqual(coast.plan(page), "Scyther")
        self.assertEqual(lodge.progress(page), ("Oye, Chaos!", 6, 15))
        self.assertEqual(lodge._short, {"Heracross", "Gloom"})
        job = lodge.HUNTS["Scyther"]
        self.assertTrue(lodge.hunting_ground("Scyther", "Happy Forest"))
        self.assertFalse(lodge.hunting_ground("Scyther", coast.BEACH))
        self.assertFalse(lodge.hunting_ground("Corphish", "Happy Forest"))
        self.assertTrue(lodge.hunting_ground("Corphish", coast.BEACH))
        risks = coast.wide_berth((0, 0), [coast.WOOD_BOSS])
        at = coast.HEALER[1][0], coast.HEALER[1][1] - 2
        for tile in (*job["patrol"], job["giver"][1]):
            way = wr.route(at, tile, 1, verified_origin=True, risks=risks)
            self.assertTrue(way, tile)
            self.assertGreater(min(abs(x - 219) + abs(y + 21) for x, y in way), 30)
            at = way[-1]
        for tile in ((285, -43), (279, -43), (272, -43), *job["patrol"]):
            name = "Happy Forest" if tile[0] <= 272 else coast.BEACH
            view = self.drawn(tile, "wood", "Happy Forest", 12)
            view.info["hud"] = {"map": name}
            self.assertFalse(coast.misplaced(tile, name), tile)
            best = coast.scores(view, tile, 2) if tile[0] <= 282 else [(1, tile)]
            self.assertEqual(best[0][1], tile)

    def test_a_journey_is_never_accepted_only_for_a_mark(self):
        for text in ("Want me to take you to the desert?", "Are you ready to go?", "Do you want to go to the city now?",
                     "Shall I send you there?", "Do you wish to sail?"):
            self.assertIsNone(lodge.quest_offer("Mayor Ludicolo says: " + text, ["No", "Yes"]), text)
        self.assertEqual(lodge.quest_offer("Mayor Ludicolo says: Could you help me with one more thing?", ["No", "Yes"]), "Yes")

    def test_a_plain_walk_keeps_clear_of_a_creature_on_the_way(self):
        import world_routing as wr
        pos = (374, -56)
        plain = wr.route(pos, (386, -56), 0, verified_origin=True)
        risks = lodge.dangers(pos, [(5, 0)], 3)
        way = wr.route(pos, (386, -56), 0, verified_origin=True, risks=risks)
        gap = lambda path: min(abs(x - 379) + abs(y + 56) for x, y in path)
        self.assertLess(gap(plain), 3)
        self.assertGreaterEqual(gap(way), 3)
        self.assertLessEqual(len(way), len(plain) + 8)

    def test_a_chase_goes_around_other_creatures(self):
        pos = (376, -54)
        alone, crowded = (0, -6), (4, 0)
        self.assertEqual(lodge.chase(pos, [crowded, alone], {})[-1], (380, -54))                     # the nearest one
        beside = lodge.dangers(pos, [(4, 1), (4, -1), (3, 0)])
        way = lodge.chase(pos, [crowded, alone], beside)
        self.assertEqual(way[-1], (376, -60))
        self.assertIsNone(lodge.chase(pos, [crowded], beside))                                       # not worth it
        between = lodge.dangers(pos, [(0, -3)])
        way = lodge.chase(pos, [alone], between)
        self.assertEqual(way[-1], (376, -60))
        self.assertGreaterEqual(min(abs(x - 376) + abs(y + 57) for x, y in way), 2)
        view = self.beach("beach-dusk")
        wanted = lodge.prey(view, "Corphish")
        rest = lodge.others(view, wanted)
        self.assertTrue(wanted and rest)
        self.assertFalse(set(wanted) & set(rest))

    def test_corphish_and_krabby_are_told_apart_and_the_mayors_quest_is_known(self):
        import coast
        view = self.beach("beach-dusk")
        crabs, fish = set(lodge.spot(view, "Krabby")), set(lodge.spot(view, "Corphish"))
        self.assertTrue(crabs and fish)
        self.assertFalse(crabs & fish)
        self.assertEqual(lodge.answer("Mayor Ludicolo", "Mayor Ludicolo says: Oye amigo, I'm a little busy right now.", ["No", "Yes"]), "Yes")
        self.assertEqual(coast.plan(["Sombrero Loco!\nLooks like Ludicolo wants to make a Corphish diner!\nKill Count: Corphish 0/13"]), "Corphish")
        self.assertEqual(lodge.HUNTS["Corphish"]["giver"], coast.GIVERS[0])

    def test_without_a_quest_she_stays_in_the_village(self):
        # 2026-12-23 06:10: after the last hand-in she walked 50 tiles over the beach to ask Mama Kingler again.
        import campaign_state, coast, fast_io
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: ["Completed Quests"] if completed else [])
        shot = SimpleNamespace(info={"hud": {"map": "AguaVerde Village"}})
        for done, asked in ((["Pinchin' Sands"], ["Mayor Ludicolo", "Scared Starmie"]),
                            ([], ["Mayor Ludicolo", "Scared Starmie", "Mama Kingler"])):
            with patch.object(lodge, "finish_fight"), patch.object(fast_io, "_raw_snap", return_value=shot), \
                 patch.object(campaign_state, "completed_names", return_value=done), patch.object(lodge, "heal") as heal, \
                 patch.object(lodge, "weak", return_value=False), patch.object(lodge, "ask") as ask:
                self.assertFalse(coast.play(game))
            self.assertEqual([c.args[1] for c in ask.call_args_list], asked)
            self.assertEqual(heal.call_count, 2)

    def test_a_marked_character_with_an_unknown_quest_gets_a_yes(self):
        self.assertEqual(lodge.quest_marks(self.beach("mayor-with-a-mark")), [(483, 196)])
        self.assertEqual(lodge.quest_marks(self.beach("village-edge")), [])
        busy = "Mayor Ludicolo says: Oye amigo, I'm a little busy right now."
        self.assertEqual(lodge.quest_offer(busy, ["No", "Yes"]), "Yes")
        for text in ("That will be 500 gold.", "Will you fight me?", "Could you find Gyarados?", "Give me your Oran Berry?",
                     "It is dangerous there.", "Want to swap your partner?", "Do you want to challenge the Dojo?", ""):
            self.assertIsNone(lodge.quest_offer("Somebody says: " + text if text else "", ["No", "Yes"]), text)
        self.assertIsNone(lodge.quest_offer(busy, ["Tiny Pueblo", "Nowhere"]))
        import play, talk
        for marked, pressed in ((True, "Yes"), (False, "No")):
            with patch.object(lodge, "_offers", {}), patch.object(talk, "dialog", side_effect=[(busy, ["No", "Yes"])] + [("", [])] * 40), \
                 patch.object(play, "press_button", return_value=True) as press:
                self.assertTrue(lodge.converse(SimpleNamespace(event=Mock()), "Somebody", (busy, ["No", "Yes"]), marked))
            self.assertEqual(press.call_args.args[0], pressed)

    def test_buttons_left_over_without_a_text_are_no_new_question(self):
        """2026-12-27 19:16: healed, and then "Happiny offers a choice: No Thanks, Yes"."""
        import play, talk
        offer = ("Happiny says: Would you like me to heal your pokemon?", ["No Thanks", "Yes"])
        now = [0.]
        for left, more in ((3, []), (10 ** 6, []), (3, [("Happiny says: All better!", ["Ok"])])):
            looks, pressed = [0], []
            def dialog():
                looks[0] += 1
                if not pressed:
                    return offer
                if looks[0] <= left:
                    return None, offer[1] if pressed[-1] == "Yes" else ["Ok"]
                return more[0] if more and pressed[-1] == "Yes" else (None, [])
            def press(name):
                pressed.append(name)
                looks[0] = 0
                return True
            with self.subTest(left=left, more=more), patch.object(talk, "dialog", dialog), patch.object(play, "press_button", press), \
                    patch.object(lodge, "answer", lambda name, text, buttons: buttons[-1] if text and "Yes" in buttons or buttons == ["Ok"] else None), \
                    patch.object(lodge, "fighting", lambda: False), patch.object(lodge, "please_look"), \
                    patch.object(lodge.time, "monotonic", lambda: now[0]), \
                    patch.object(lodge.time, "sleep", lambda s: now.__setitem__(0, now[0] + s)):
                self.assertTrue(lodge.converse(SimpleNamespace(event=Mock()), "Happiny", offer))
                self.assertEqual(pressed, ["Yes", "Ok"] if more else ["Yes"])

    def test_the_position_is_found_on_open_sand_in_the_evening(self):
        import coast
        view = self.beach("open-sand-evening")
        # (366, -48) until 2026-12-23. The scrolling from the village up to here, and on to Mama Kingler, says 365.
        self.assertEqual(coast.scores(view)[0][1], (365, -48))
        self.assertEqual(coast.nearby(view, (365, -48)) or (365, -48), (365, -48))

    def test_the_position_is_found_in_rain_at_dusk(self):
        # 2026-12-23 13:47:44: arrived in rain at dusk. Best tile (395, -58) with .13, and every start failed.
        import coast
        view = self.beach("landing-in-rain")
        self.assertEqual(coast.scores(view)[0][1], coast.LANDING)
        self.assertEqual(coast.start(view, lodge.sure)[0], coast.LANDING)
        self.assertEqual(coast.nearby(view, (395, -58)), coast.LANDING)
        self.assertFalse(coast.doubtful(view, coast.LANDING))
        self.assertTrue(coast.doubtful(view, (390, -60)))

    @staticmethod
    def wet(frame, dusk):
        """Rain as in landing-in-rain.png: grayer, thin upright lines, and purple towards the bottom at dusk."""
        a = np.asarray(frame).astype(float)
        a = a * .62 + a.mean(2, keepdims=True) * .12 + np.array((25, 28, 36))
        mix = np.clip((np.arange(608)[:, None, None] - 60) / 390, 0, 1) * .45 * dusk
        a = a * (1 - mix) + np.array((138, 0, 170)) * mix
        start = np.random.default_rng(1)
        for x in range(5, 960, 14):
            for y in range(start.integers(0, 40), 446, 52):
                a[y:y + 26, x] = a[y:y + 26, x] * .4 + 120
        out = Image.fromarray(a.clip(0, 255).astype(np.uint8))
        out.info.update(frame.info)
        return out

    def test_happy_forest_is_recognized_at_night_and_in_rain(self):
        import coast
        view = self.beach("forest-edge-at-night")
        view.info["hud"] = {"map": "Happy Forest"}
        for shown in (view, self.wet(view, 0), self.wet(view, 1)):
            self.assertEqual(coast.locate(shown, lodge.sure), (276, -43))
            self.assertEqual(coast.nearby(shown, (277, -44)), (276, -43))
        for name, tile in (("beach-wall", (354, -48)), ("village-edge", (337, -48)), ("beach-dusk", (369, -52))):
            self.assertEqual(coast.locate(self.wet(self.beach(name), 1), lodge.sure), tile)

    def test_nobody_walks_from_a_doubtful_tile(self):
        import campaign_battle, coast, fast_io, nav, play, talk
        view = self.beach("landing-in-rain")
        view.info["game_window_active"] = True
        for kept, found in ((None, None), ((390, -60), None), ((390, -60), coast.LANDING)):
            log = []
            game = SimpleNamespace(event=lambda name, **data: log.append((name, data)), path=SimpleNamespace())
            with patch.object(nav.Nav, "move_tiles", side_effect=InterruptedError) as step, \
                 patch.object(fast_io, "_raw_snap", return_value=view), patch.object(play, "roster", return_value=[]), \
                 patch.object(campaign_battle, "field_is_clear", return_value=True), patch.object(talk, "dialog", return_value=("", [])), \
                 patch.object(coast, "start", return_value=(kept, [])), patch.object(coast, "nearby", return_value=None), \
                 patch.object(coast, "locate", return_value=found), patch.object(coast.Track, "look", lambda self, frame, pos: pos), \
                 patch.object(coast, "bosses", return_value=[]), patch.object(coast, "crowd", return_value=[]), \
                 patch.object(coast, "keep"), patch.object(lodge.time, "sleep"):
                with self.assertRaises(InterruptedError if found else lodge.Lost):
                    lodge.travel(game, (382, -65), near=1, target=None)
            self.assertEqual(step.call_count, bool(found))
            if found:
                self.assertIn(("reef position found again", coast.LANDING), [(n, d.get("tile")) for n, d in log])

    def test_staryu_is_seen_and_a_starmie_is_not_taken_for_one(self):
        self.assertIn((0, -7), lodge.spot(self.beach("beach-dusk"), "Staryu"))
        self.assertEqual(set(lodge.spot(self.beach("coast-landing"), "Staryu")), {(-8, 0), (-9, 4)})
        self.assertEqual(lodge.spot(self.beach("village-edge"), "Staryu"), [])      # a Starmie stands there
        self.assertNotIn("Staryu", lodge.ROAMERS)
        self.assertEqual(set(lodge.spot(self.beach("two-staryu-evening"), "Staryu")), {(9, 1), (11, 0)})

    def test_scared_starmies_quest_is_accepted_and_hunted_right_away(self):
        import coast, fast_io
        offer = "Scared Starmie says: Are... you lost? I... Know someone w-who c-could help you..."
        self.assertEqual(lodge.answer("Scared Starmie", offer, ["No", "Yes"]), "Yes")
        self.assertIsNone(lodge.answer("Mayor Ludicolo", offer, ["No", "Yes"]))
        page = "Big Star, Little Star\r\nI wonder if I made a Staryu fall, do I get a wish? \r\nKill Count: Staryu 0/9"
        self.assertEqual(coast.plan([page]), "Staryu")
        self.assertIsNone(coast.plan(["Somebody\r\nTell the Staryu about it"]))      # named, but nothing to count
        # The Krabby quest is handed in, its giver has nothing more, and the next one asked has the new quest.
        pages = iter([["Pinchin' Sands\nKill Count: Krabby 6/6"], [], [], [], [page], [page], [], [], [], [], []])
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: ["Completed Quests"] if completed else next(pages))
        shot = SimpleNamespace(info={"hud": {"map": coast.BEACH}})
        with patch.object(lodge, "finish_fight"), patch.object(fast_io, "_raw_snap", return_value=shot), \
             patch.object(lodge, "hunt", return_value=True) as hunt, patch.object(lodge, "heal"), \
             patch.object(lodge, "weak", return_value=False), patch.object(lodge, "ask") as ask:
            self.assertFalse(coast.play(game))
        self.assertEqual([c.args[1] for c in hunt.call_args_list], ["Krabby", "Staryu"])
        asked = [c.args[1] for c in ask.call_args_list]
        self.assertEqual(asked[:3], ["Mama Kingler", "Mayor Ludicolo", "Scared Starmie"])
        self.assertEqual(asked[3:], ["Scared Starmie", "Mayor Ludicolo", "Mama Kingler"])        # all of them again
        for tile in lodge.HUNTS["Staryu"]["patrol"]:
            self.assertTrue(wr.route((336, -53), tile, 1, verified_origin=True), tile)

    def test_the_way_through_the_village_keeps_off_the_dojo(self):
        import coast
        for here in ((341, -51), (337, -49), (333, -50)):
            way = wr.route(here, (325, -45), 1, verified_origin=True, risks=coast.doorsteps(here))
            self.assertTrue(way)
            self.assertGreaterEqual(min(abs(x - a) + abs(y - b) for x, y in way for a, b in ((330, -50), (331, -50))), 2)

    def test_a_dojo_entered_by_mistake_is_left_again(self):
        import fast_io, nav
        maps = iter(["Dojo", "Dojo", "AguaVerde Village"])
        with patch.object(nav.Nav, "move_tiles") as step, patch.object(lodge.time, "sleep"), \
             patch.object(fast_io, "_raw_snap", side_effect=lambda: SimpleNamespace(info={"hud": {"map": next(maps)}})):
            self.assertTrue(lodge.leave_building(SimpleNamespace(event=Mock())))
        self.assertEqual([c.args for c in step.call_args_list], [("Down", 1)] * 3)

    def test_mama_kinglers_offer_is_accepted(self):
        self.assertEqual(lodge.answer("Mama Kingler", "Mama Kingler says: Oh you, yes you, could you be a dearie and help me "
                                      "teach my Krabbies some manners?", ["No", "Yes"]), "Yes")
        self.assertIsNone(lodge.answer("Mama Kingler", "Could you give me your Krabby?", ["No", "Yes"]))

    def test_open_sand_starts_from_the_last_known_tile(self):
        import coast, tempfile
        blank = Image.new("RGB", (960, 608), (134, 120, 82))
        noise = np.random.default_rng(1).integers(-3, 4, (608, 960, 3))
        blank = Image.fromarray((np.asarray(blank) + noise).astype(np.uint8))
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, PZ_RUN_DIRECTORY=str(HERE.__class__(folder) / "run")):
            self.assertIsNone(coast.start(blank, lodge.sure)[0])
            coast.keep((365, -47))
            self.assertEqual(coast.start(blank, lodge.sure)[0], (365, -47))
            coast.keep((370, -58))                             # the shore should be in view there, and is not
            self.assertIsNone(coast.start(blank, lodge.sure)[0])
            with patch.object(coast, "VIEWS", ()):
                # another place than remembered: the ground alone tells
                self.assertEqual(coast.start(self.landing(), lodge.sure)[0], coast.LANDING)

    def test_likely_tiles_beside_the_last_known_one_are_enough_to_start(self):
        import coast, tempfile
        near = [(.697, (386, -55)), (.673, (387, -55)), (.530, (388, -55))]
        far = [near[0], (.68, (340, -60))]
        with tempfile.TemporaryDirectory() as folder, patch.dict(os.environ, PZ_RUN_DIRECTORY=str(HERE.__class__(folder) / "run")):
            coast.keep((386, -56))
            for rows, tile in ((near, (386, -55)), (far, None)):
                with patch.object(coast, "scores", side_effect=lambda frame, at=None, reach=0, rows=rows: [] if at else rows), \
                     patch.object(coast, "locate", return_value=None):
                    self.assertEqual(coast.start(None, lodge.sure)[0], tile)

    def test_village_healer_and_quest_givers_can_be_reached(self):
        import coast
        here = coast.LANDING
        for tile in (coast.HEALER[1], *[t for _, t in coast.GIVERS]):
            path = wr.route(here, tile, 1, verified_origin=True)
            self.assertTrue(path and abs(path[-1][0] - tile[0]) + abs(path[-1][1] - tile[1]) <= 1)
            self.assertFalse(any(coast.misplaced(step) for step in path))
            here = path[-1]
        self.assertTrue(coast.here("Aguaverde Village") and not coast.here("Rainbow Lodge") and not coast.here(None))


class PinkCoral(unittest.TestCase):
    PAGE = "Coral Quarrel, Coral\nPick up 5 pieces of Pink Coral!\nLoot Count: {}/5"

    def run_at(self, count, walk):
        frame = SimpleNamespace(info={"hud": {"map": lodge.EAST}})
        game = SimpleNamespace(event=Mock(), status=Mock(), read=Mock(return_value=["Coral Quarrel, Coral"]))
        import fast_io
        with patch.object(fast_io, "_raw_snap", lambda: frame), patch.object(lodge, "scores", lambda f: []), \
             patch.object(lodge, "sure", lambda rows: (1, 373)), patch.object(lodge, "ask", walk), \
             patch.object(lodge, "_gauges", [60, 60]), patch("campaign_state.completed_names", lambda p: p), \
             patch.dict(os.environ):
            os.environ.pop("PZ_RELOG_FILE", None)
            return pink_coral.gather(game, [self.PAGE.format(count)]), game

    def test_complete_count_is_reported_without_a_new_login(self):
        done, game = self.run_at(5, Mock())
        self.assertTrue(done)
        self.assertNotIn("asking for a new login", [c.args[0] for c in game.event.call_args_list])

    def test_character_held_by_the_game_asks_for_a_reconnect(self):
        with self.assertRaisesRegex(lodge.Choice, "Reconnect"):
            self.run_at(5, Mock(side_effect=lodge.Lost("No open route from (1, 373).")))

    def test_every_coral_can_be_reached_from_the_healer(self):
        for site in pink_coral.SITES:
            self.assertTrue(wr.route((10, 375), site, 1, blocked=set(), verified_origin=True), site)

    def test_the_camp_is_recognized(self):
        """2026-12-23 11:07: 16 tries to find the starting tile failed, and the best of them had 0.12."""
        import coast
        for name, tile in (("arrival", (401, 180)), ("square", (401, 197)), ("north", (396, 202))):
            frame = Image.open(Path(__file__).with_name("fixtures")/f"camp-{name}.png").convert("RGB")
            for light in (1, .5):
                view = Image.fromarray((np.asarray(frame) * light).astype(np.uint8))
                view.info["hud"] = {"map": "Glimmering Camp"}
                rows = coast.scores(view)
                self.assertEqual(rows[0][1], tile)
                self.assertGreater(rows[0][0], .7)
                self.assertFalse(coast.doubtful(view, tile))

    def test_pink_crystals(self):
        import coast, nav
        frame = Image.open(Path(__file__).with_name("fixtures")/"camp-arrival.png").convert("RGB")
        self.assertEqual(pink_coral.KINDS["pink crystal"]["again"], 90)
        kind = pink_coral.KINDS["pink crystal"]
        self.assertGreaterEqual(kind["see"](frame, *nav.px(393 - 401, 175 - 180)), kind["full"])
        self.assertLess(kind["see"](frame, 450, -2), kind["full"])                 # plain ice beside Drowzee
        for site in kind["sites"]:
            way = wr.route((401, 197), site, 1, verified_origin=True)
            self.assertTrue(way and len(way) <= 47, site)
            self.assertFalse(wr.DOORS.intersection(way))
        page = "Heigh-Ho!\r\nCollect 5 Pink Crystals, they look so pretty. \r\nLoot Count: {}/5"
        # The count rises from 3 to 5 in two pickings, then she reports to the foreman.
        count, clicks, picked = [3], [], [False]
        view = SimpleNamespace(info={"hud": {"map": "Glimmering Cave"}})
        import fast_io, play
        def see(frame, dx, dy):
            return 0 if picked[0] else 32
        def click(x, y):
            self.assertFalse(close)                         # nobody beside her any more
            clicks.append((x, y)); picked[0] = True
            count[0] += len(clicks) != 1                    # the first one fails, and its spike goes all the same
        close = []
        def crowd(frame):
            near = [(1, 1), (6, 0)] if close else [(6, 0)]
            del close[:1]
            return near
        def travel(game, tile, near=None, until=None):
            picked[0] = False
            close[:] = [1, 1]
            return tile[0] - 1, tile[1]
        game = SimpleNamespace(event=Mock(), status=Mock(),
                               read=lambda completed=False: ["Heigh-Ho!"] if completed else [page.format(count[0])])
        with patch.object(coast, "crowd", crowd), patch.dict(kind, see=see), patch.object(fast_io, "_raw_snap", return_value=view), patch.object(fast_io, "click", click), \
                patch.object(lodge, "travel", travel), patch.object(lodge, "ask") as ask, patch.object(lodge, "finish_fight"), \
                patch.object(lodge, "_gauges", [60, 60]), patch.object(play, "roster", return_value=[]), \
                patch.object(pink_coral, "own_lines", return_value=[]), patch.object(pink_coral.time, "sleep"), \
                patch.object(lodge, "sure", return_value=None), patch.object(lodge, "scores", return_value=[]), \
                patch("campaign_state.completed_names", lambda p: p):
            self.assertTrue(pink_coral.gather(game, [page.format(3)], "pink crystal"))
        self.assertEqual(len(clicks), 3)
        self.assertIn("crystal pick unclear", [c.args[0] for c in game.event.call_args_list])
        self.assertEqual(ask.call_args.args[1:], kind["giver"])
        self.assertEqual([c.args[0] for c in game.event.call_args_list].count("crystal picked"), 2)

    def test_full_and_harvested_coral_are_told_apart(self):
        for size, full in ((101, True), (49, False)):
            frame = Image.new("RGB", (960, 608), (136, 224, 160))
            for i in range(size):
                frame.putpixel((500 + i % 12, 256 - 12 + i // 12), (232, 104, 128))
            self.assertEqual(pink_coral.pink(frame, 24, 0) >= pink_coral.FULL, full)

    def test_agreeing_to_collect_is_allowed_and_paying_is_not(self):
        text = "but I guess if you can get me some Coral Pieces, I might let you help"
        self.assertEqual(lodge.answer("Tentacruel", text, ["No", "Yes"]), "Yes")
        self.assertIsNone(lodge.answer("Tentacruel", "Give me gold?", ["No", "Yes"]))


class SeveralQuests(unittest.TestCase):
    """2026-12-23 11:09: the journal held "Oye, Chaos!" and "Heigh-Ho!" at the same time."""
    OYE = "Oye, Chaos!\r\nThis is chaotic! The Happy Forest is mad! \r\nKill Count:\r\nScyther 0/5\r\nHeracross 0/5\r\nGloom 2/5"
    HEIGH = "Heigh-Ho!\r\nCollect 5 Pink Crystals, they look so pretty.\r\nLoot Count: 0/5"

    def test_each_count_comes_from_its_own_page(self):
        import coral_reef
        both = [self.HEIGH, self.OYE]
        self.assertEqual(lodge.progress(lodge.about(both, "Scyther")), ("Oye, Chaos!", 2, 15))
        self.assertEqual(lodge.about(both, "pink coral"), [])
        self.assertIsNone(lodge.about(None, "Scyther"))
        self.assertEqual(lodge.newer(both, lodge.titles([self.OYE])), [self.HEIGH])
        self.assertEqual(coral_reef.counter(["Wave Rider\r\nShut down 4 Remoraids! \r\nKill Count: Remoraid 3/4", self.HEIGH]), 3)

    def play(self, area, reads, ask=None, hunt=None):
        import campaign_state, coast, fast_io
        pages = iter(reads)
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: ["Completed Quests"] if completed else next(pages))
        with patch.object(lodge, "finish_fight"), patch.object(fast_io, "_raw_snap", return_value=SimpleNamespace(info={"hud": {"map": area}})), \
             patch.object(campaign_state, "completed_names", return_value=["Pinchin' Sands"]), patch.object(lodge, "heal", side_effect=ask), \
             patch.object(lodge, "weak", return_value=False), patch.object(lodge, "ask") as asked, patch.object(coast.time, "sleep"), \
             patch.object(lodge, "hunt", side_effect=hunt or [False]) as hunted:
            self.assertFalse(coast.play(game))
        return [c.args[1] for c in asked.call_args_list], [c.args[1] for c in hunted.call_args_list], game

    def test_a_quest_without_a_plan_stays_open_while_others_are_asked(self):
        asked, hunted, game = self.play("AguaVerde Village", [[self.HEIGH]] * 4)
        self.assertEqual((asked, hunted), (["Mayor Ludicolo", "Scared Starmie"], []))
        self.assertNotIn("new quest", [c.args[0] for c in game.event.call_args_list])
        asked, hunted, _ = self.play("AguaVerde Village", [[self.HEIGH], [self.HEIGH, self.OYE], [self.HEIGH, self.OYE]])
        self.assertEqual((asked, hunted), (["Mayor Ludicolo"], ["Scyther"]))

    def test_the_camp_does_not_start_the_forest_hunt_and_gives_up_cleanly(self):
        tries = []
        def lost(game):
            tries.append(1)
            raise lodge.Lost("Could not find the starting tile.")
        asked, hunted, _ = self.play("Glimmering Camp", [[self.OYE]] * 9, ask=lost)
        self.assertEqual((asked, hunted, len(tries)), ([], [], 2))


class KarpKoveShore(unittest.TestCase):
    def test_the_shore_corrects_the_saved_pictures(self):
        """2026-12-23 08:14:51: believed (-45,225) for half a minute, one row off, and no step worked."""
        import campaign, coast
        frame = Image.open(Path(__file__).with_name("fixtures")/"kove-shore.png").convert("RGB")
        self.assertEqual(coast.kove_tile(frame), (-45, 226))
        frame.info["hud"] = {"map": "Karp Kove"}
        player = object.__new__(campaign.RunNav)
        player.name = "main"
        self.assertEqual(player.kove_beach(frame, ((-45, 225),)), (-45, 226))
        self.assertIsNone(player.kove_beach(frame, ((-11, 26),)))         # the other shore with the same name
        self.assertIsNone(coast.kove_tile(Image.new("RGB", (960, 608))))


class MainlandHealing(unittest.TestCase):
    def test_a_hurt_team_goes_home_from_any_walk(self):
        """2026-12-23 08:21: Parasect went into a fight against four with 22 of 60."""
        import campaign
        from unittest.mock import Mock, patch
        game = object.__new__(campaign.Campaign)
        game.path, game.state, game.event = Mock(), None, Mock()
        game.path.name, game.path.pos = "main", (20, 80)
        kept = list(lodge._gauges)
        try:
            with patch.object(lodge, "_store", return_value=None):
                for bars, expected in (([], False), ([60, 40], False), ([60, 30], True), ([60], True)):
                    lodge.keep(bars)
                    self.assertEqual(game.hunt_needs_healing(), expected, bars)
                lodge.keep([60, 22])
                fights = iter((campaign.nav.Battle(), True))
                def walk(*_):
                    got = next(fights)
                    if got is not True:
                        raise got
                    return True
                game.path.walk.side_effect = walk
                game.battle = Mock()
                game.heal = Mock(side_effect=lambda: (lodge.keep([]), True)[1])
                self.assertTrue(game.travel((1, 1)))
                game.heal.assert_called_once()
                lodge.keep([60, 22])
                game.healing = True
                self.assertFalse(game.hunt_needs_healing())      # already on the way there
        finally:
            lodge._gauges[:] = kept


if __name__ == "__main__":
    unittest.main()
