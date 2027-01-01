import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

HERE = Path(__file__).parent
sys.path.append(str(HERE.parent / "levels"))
import coast
import forest_look
import lighting
import weather

SAND = np.array((161, 140, 76.))                # a tile of sand in the storm picture, and what the storm adds to every color
ADDED = np.array((94, 80, 35.))


def picture(name, area=None, folder=HERE / "fixtures"):
    with Image.open(folder / name) as im:
        im = im.convert("RGB")
    im.info["hud"] = {"map": area}
    return im


def pattern():
    """What the storm shows over sand at each of the 64x64 places, and where that is no fleck."""
    view = np.asarray(picture("sandstorm.png"))[weather.TOP:weather.BOTTOM].astype(int)
    shown = np.zeros((64, 64, 3))
    for y in range(64):
        for x in range(64):
            colors, n = np.unique(view[y::64, x::64][weather._USE[y::64, x::64]], axis=0, return_counts=True)
            shown[y, x] = colors[n.argmax()]
    plain = (np.abs(shown - SAND).max(-1) < 3) | (np.abs(shown - (144, 125, 66)).max(-1) < 3)
    return shown, plain


def storm(frame, shift):
    shown, plain = (np.roll(part, shift, (0, 1)) for part in pattern())
    y, x = np.mgrid[:weather.BOTTOM - weather.TOP, :weather.RIGHT] % 64
    out = np.asarray(frame).astype(float).copy()
    view = out[weather.TOP:weather.BOTTOM]
    below = view * .5 + ADDED
    view[weather._USE] = np.where(plain[y, x][..., None], below, shown[y, x] + .3 * (below - SAND))[weather._USE]
    return Image.fromarray(np.clip(np.rint(out), 0, 255).astype(np.uint8))


def setUpModule():
    """No game runs here, and nobody asks one whether a fight has begun."""
    import rainbow_lodge
    quiet = patch.object(rainbow_lodge, "fighting", return_value=False)
    quiet.start()
    unittest.addModuleCleanup(quiet.stop)


class Weather(unittest.TestCase):
    def setUp(self):
        weather._checked, weather._seen = -9., None
        self.addCleanup(setattr, lighting, "_last", lighting._last)
        lighting._last = None

    def test_the_position_in_the_thick_sandstorm(self):
        """2026-12-24 08:38 to 08:49: no starting tile for eleven minutes."""
        frame = picture("sandstorm.png", "AguaVerde Village")
        self.assertIsNone(coast.locate(frame, None))
        frame = lighting.daylight(frame)
        self.assertEqual(coast.locate(frame, None), (325, -47))
        self.assertFalse(coast.doubtful(frame, (325, -47)))

    def test_a_fight_in_a_storm_looks_as_without(self):
        for name in ("vigoroth-all-under-crown.png", "scyther-over-a-crown.png", "rock-on-sand.png", "reef-corsola.png"):
            with self.subTest(name):
                weather._checked, weather._seen, lighting._last = -9., None, None
                clear = picture(name, folder=HERE.parent / "levels" / "fixtures")
                seen = np.asarray(lighting.daylight(storm(clear, (7, 20)))).astype(int)
                off = np.abs(seen - np.asarray(clear))[weather.TOP:weather.BOTTOM][weather._USE].max(1)
                self.assertGreater((off <= 14).mean(), .97)

    def test_nothing_changes_without_such_weather(self):
        for file in sorted((HERE.parent / "levels" / "fixtures").glob("*.png"))[::4]:
            frame = picture(file.name, folder=file.parent)
            # One was taken in the rain, whose streaks are such weather. In a fight they are taken out before this.
            if frame.size == (960, 608) and file.name != "chikorita-below-flowers.png":
                self.assertIsNone(weather.rain(np.asarray(frame)), file.name)
                weather._checked = -9.
                self.assertIs(weather.clear(frame), frame, file.name)

    def test_looks_seldom_while_the_weather_is_fine_and_always_in_a_storm(self):
        fine, bad = picture("forest-by-day.png"), picture("sandstorm.png")
        self.assertIs(weather.clear(fine, 100.), fine)
        self.assertIs(weather.clear(bad, 100.5), bad)
        self.assertIsNot(weather.clear(bad, 102.), bad)
        self.assertIsNot(weather.clear(bad, 102.1), bad)
        done = weather.clear(bad, 102.2)
        self.assertIs(weather.clear(done, 102.3), done)

    def test_a_tile_that_wins_three_looks_in_the_village(self):
        """2026-12-24 09:12: half inside a stall the right tile won 36 times and counted as unknown."""
        frame, steady = picture("inside-a-stall.png", "AguaVerde Village"), coast.Steady()
        rows = coast.scores(frame)
        self.assertEqual([steady.look(rows) for _ in range(3)], [None, None, (334, -55)])
        self.assertFalse(coast.doubtful(frame, (334, -55)))
        self.assertIsNone(steady.look([(.26, (400, -60)), (.2, (380, -61))]))         # wild creatures live there

    def test_creatures_of_the_forest_at_dawn_and_dusk(self):
        day = picture("forest-by-day.png", "Happy Forest")
        known = [(spot, name) for spot, name, _ in forest_look.creatures(day)]
        self.assertGreater(len(known), 2)
        for kind, much, dark in ((0, 1, .851), (0, .6, .9), (1, 1, .6)):
            tone, slope = forest_look.TONES[kind], forest_look._slope()[kind]
            with self.subTest(tone=tone, dark=dark):
                a = np.asarray(day).astype(float).copy()
                a[:446, :830] = a[:446, :830] * dark * (1 - slope * much) + slope * much * np.array(tone)
                seen = Image.fromarray(np.rint(a).astype(np.uint8))
                self.assertEqual([(spot, name) for spot, name, _ in forest_look.creatures(seen)], known)


    def test_two_heracross_at_dawn(self):
        """2026-12-24 09:51:57: neither had a name, and she keeps away from Heracross by name."""
        frame = picture("forest-at-dawn.png", "Happy Forest")
        self.assertEqual({spot: name for spot, name, _ in forest_look.creatures(frame)},
                         {(-2, 1): "Scyther", (-5, 0): "Scyther", (-2, -6): "Heracross", (-2, -8): "Heracross", (8, -2): "Corphish"})
        day, _ = forest_look.daytime(frame, forest_look.light(frame))
        for y in range(40, 446, 15):              # grass is grass in every row, so the tone is gone
            row = day[y, 365:829].astype(int)
            off = np.stack([np.abs(row - ground).max(1) for ground in forest_look.GROUNDS[:2]]).min(0)
            self.assertLessEqual(np.median(off[off <= 9]), 2, y)


    def arrive(self, frame, goal):
        """The real walking loop from its start until it stands beside the goal, on one captured picture."""
        import campaign_battle, fast_io, nav, play, rainbow_lodge as lodge, talk
        frame.info["game_window_active"] = True
        log = []
        game = SimpleNamespace(event=lambda name, **data: log.append((name, data.get("tile"))), path=SimpleNamespace(), status=Mock(),
                               read=lambda completed=False: [])
        with patch.object(fast_io, "_raw_snap", side_effect=lambda: frame), patch.object(play, "roster", return_value=[]), \
             patch.object(campaign_battle, "field_is_clear", return_value=True), patch.object(talk, "dialog", return_value=("", [])), \
             patch.object(coast, "keep"), patch.object(coast, "_store", return_value=None), \
             patch.object(nav.Nav, "move_tiles", side_effect=AssertionError("walked from a doubtful tile")):
            return lodge.travel(game, goal, near=1), log

    def test_the_walk_knows_where_it_is_in_a_sandstorm(self):
        """The walk takes the captured picture, not the corrected one, so the storm has to be taken out there as well."""
        end, log = self.arrive(picture("sandstorm.png", "AguaVerde Village"), (325, -46))
        self.assertEqual((end, log[0]), ((325, -47), ("reef start", (325, -47))))
        self.assertNotIn("reef position doubtful", [name for name, _ in log])
        for name, area in (("paused-in-a-walk.png", "Pinchin' Sands"), ("forest-at-dawn.png", "Happy Forest")):
            with self.subTest(name):
                clear = picture(name, area)
                here = coast.locate(clear, None)
                self.assertIsNotNone(here)
                weather._checked, weather._seen, lighting._last = -9., None, None
                bad = storm(clear, (7, 20))
                bad.info["hud"] = {"map": area}
                end, log = self.arrive(bad, here)
                self.assertEqual((end, log[0]), (here, ("reef start", here)))

    def test_creatures_of_the_forest_in_a_storm(self):
        import rainbow_lodge as lodge
        clear = picture("forest-by-day.png", "Happy Forest")
        bad = storm(clear, (7, 20))
        bad.info["hud"] = {"map": "Happy Forest"}
        seen = {spot: name for spot, name, _ in forest_look.creatures(lodge.fair_weather(bad))}
        for spot, name, _ in forest_look.creatures(clear):
            if name in ("Vigoroth", "Heracross", "Scyther", "Gloom"):
                self.assertEqual(seen.get(spot), name, spot)

    def test_one_more_fight_on_the_way_home(self):
        """2026-12-24 09:54: home with 60 and 42 of 60, past a second Cherrim four tiles away."""
        import rainbow_lodge as lodge
        frame = SimpleNamespace(info={"hud": {"map": "Happy Forest"}})
        def ask(creatures, bars=(60, 42), own=0, short=("Cherrim",), hunted=()):
            lodge._more.update(until=0., tried=False)
            prey = lambda frame, target: [spot for spot, name, _ in creatures if name in (*short, *hunted)]
            with patch.object(forest_look, "creatures", return_value=creatures), patch.object(lodge, "_gauges", list(bars)), \
                 patch.object(lodge, "_first", [own]), patch.object(lodge, "_short", set(short)), patch.object(lodge, "prey", prey), \
                 patch.object(lodge, "fair_weather", side_effect=lambda frame: frame):
                spot = lodge.one_more(frame, "Pachirisu")
                self.assertIsNone(lodge.one_more(frame, "Pachirisu"))                    # once per trip
                self.assertEqual(lodge.limit_of("Pachirisu") == lodge.PARTNER_FIT, spot is not None)
                return spot
        self.addCleanup(lodge._more.update, until=0., tried=False)
        cherrim, far = ((3, 1), "Cherrim", []), ((5, 2), "Cherrim", [])
        self.assertEqual(ask([cherrim]), (3, 1))
        self.assertIsNone(ask([far]))
        self.assertIsNone(ask([cherrim], (60, 38)))                                      # the partner would faint
        self.assertIsNone(ask([cherrim], (44, 60)))
        self.assertEqual(ask([cherrim], (45, 40)), (3, 1))
        self.assertEqual(ask([cherrim], (42, 60), own=1), (3, 1))                        # hers is the second bar
        self.assertIsNone(ask([cherrim], (60,)))
        for name in lodge.FEARED + ("Chansey",):
            self.assertIsNone(ask([cherrim, ((5, 2), name, [])]), name)
            self.assertEqual(ask([cherrim, ((-9, 2), name, [])]), (3, 1), name)
        vigoroth = ((4, 1), "Vigoroth", [])
        self.assertEqual(ask([cherrim, vigoroth], hunted=("Vigoroth",)), (3, 1))         # hunted, so not in the way
        self.assertIsNone(ask([vigoroth], hunted=("Vigoroth",)))                         # and no reason either

    def test_home_after_that_fight(self):
        import campaign_state, fast_io, rainbow_lodge as lodge
        page = "Gran Final\r\nKill Count:\r\nPachirisu 7/6\r\nCherrim {}/7\r\nVigoroth 13/5"
        trips, now = [], [5]
        game = SimpleNamespace(event=Mock(), status=Mock(), read=lambda completed=False: [] if completed else [page.format(now[0])])
        def travel(game, tile, near=None, target=None, until=None):
            trips.append(lodge.limit_of("Pachirisu"))
            now[0] += 1
            lodge._owed[:] = [True]
            lodge._more["until"] = 0.
            lodge._gauges[:] = [60, 42]
        self.addCleanup(lodge._more.update, until=0., tried=False)
        lodge._more.update(until=0., tried=False)
        def heal(game):
            trips.append("home")
            lodge._gauges[:] = [60, 60]
        frame = SimpleNamespace(info={"hud": {"map": "Happy Forest"}})
        with patch.object(lodge, "travel", travel), patch.object(lodge, "heal", heal), patch.object(lodge, "ask"), \
             patch.object(lodge, "_gauges", [60, 60]), patch.object(lodge, "_short", {"Cherrim"}), \
             patch.object(lodge, "fair_weather", side_effect=lambda frame: frame), patch.object(fast_io, "_raw_snap", return_value=frame), \
             patch.object(forest_look, "creatures", return_value=[((3, 1), "Cherrim", [])]), \
             patch.object(lodge, "chosen", return_value=50), patch.object(lodge, "progress", side_effect=lambda p: ("Gran Final", now[0], 8)), \
             patch.object(lodge, "about", side_effect=lambda pages, kind: pages), \
             patch.object(campaign_state, "completed_names", return_value=["Gran Final"]):
            self.assertTrue(lodge.hunt(game, "Pachirisu", game.read()))
        # Eight are needed. After the last one she goes home, although the journal could not be read yet.
        self.assertEqual(trips, [50, 40, "home", 50, "home"])

    def test_the_portraits_of_six_stay_the_same_in_rain(self):
        """2026-12-26 18:05:41 to 18:07: the sixth changed in every picture, and nobody was confirmed as the one acting."""
        from precise_hit import gauges
        for name in ("rain-six-in-a-fight.png", "rain-six-in-a-fight-2.png"):
            frame = picture(name, "Bug Bite Forest")
            seen = lighting.daylight(frame)
            self.assertEqual([face.tobytes() for _, face, _ in gauges(seen)], [face.tobytes() for _, face, _ in gauges(frame)])
            self.assertEqual(len(gauges(seen)), 6)
            ground = (np.asarray(seen)[24:300, 70:829].reshape(-1, 3) == (88, 144, 0)).all(1).mean()
            self.assertGreater(ground, .24)
        stormy = storm(picture("rain-six-in-a-fight.png"), (7, 20))
        out = np.asarray(stormy).copy()
        out[256:288, 832:930] = np.asarray(frame)[256:288, 832:930]
        kept = np.zeros_like(out)
        weather.keep_portraits(out, kept)
        self.assertTrue((kept[256:288, 832:930] == out[256:288, 832:930]).all())
        self.assertFalse(kept[288:].any())

    def test_the_partner_behind_a_tree_in_rain(self):
        """2026-12-26 18:02:42: Parasect's turn ended because the walking color was one shade off."""
        import battle_roles
        from precise_hit import gauges
        seen = lighting.daylight(picture("rain-parasect-behind-a-tree.png", "Bug Bite Forest"))
        self.assertEqual(battle_roles.covered_partner_main(seen, gauges(seen), 0, 3), (-1, -1))

    def test_the_map_is_read_in_rain(self):
        """2026-12-26 18:05: nobody on the map had a name in rain, and Beedrill was known only three tiles away."""
        import campaign, fieldfoes, nav
        frame = picture("rain-beedrill.png", "Bug Bite Forest")
        self.assertEqual([(name, x, y) for name, x, y, *_ in campaign.sightings(nav.nav_day(frame))],
                         [("Weedle", 608, 91), ("Beedrill", 766, 106)])
        self.assertEqual(fieldfoes.large(frame), [])

    def test_rain_is_seen_only_in_rain(self):
        for name in ("forest-by-day.png", "forest-at-dawn.png", "sandstorm.png"):
            self.assertIsNone(weather.rain(np.asarray(picture(name))), name)

    def test_training_in_the_forest_without_a_quest(self):
        """Until 2026-12-26 she fought in Happy Forest for a quest only."""
        import rainbow_lodge as lodge
        said, wanted, now, trips = [], {"forest_training_to": 50}, [48], []
        game = SimpleNamespace(event=lambda name, **data: said.append(name), status=Mock(), read=Mock(side_effect=AssertionError))
        def travel(game, tile, near=None, target=None, until=None):
            self.assertEqual(target, "Cherrim")
            trips.append(tile)
            tired = sum(t != "home" for t in trips) % 2 == 0
            if tired:
                now[0] += 1
                lodge._gauges[:] = [30, 60]
            self.assertEqual(until([]), tired)
        def heal(game):
            trips.append("home")
            lodge._gauges[:] = [60, 60]
        fight = SimpleNamespace(info={"hud": {"map": "AguaVerde Village"}})
        import fast_io
        with patch.object(lodge, "travel", travel), patch.object(lodge, "heal", heal), patch.object(lodge, "_gauges", []), \
             patch.object(lodge, "_ill", {"me": False, "ally": False, "healed": False}), patch.object(lodge, "finish_fight"), \
             patch.object(lodge, "chosen", side_effect=wanted.get), patch.object(lodge, "level", side_effect=lambda: now[0]), \
             patch.object(fast_io, "_raw_snap", return_value=fight):
            self.assertFalse(coast.play(game))
            first, second = lodge.HUNTS["Cherrim"]["patrol"][:2]
            self.assertEqual(trips, ["home", first, second, "home", first, second, "home", "home"])
            self.assertEqual((said[0], said[-1]), ("training", "training ended"))
            self.assertIsNone(lodge.training_goal())
            for value in (True, "60", None, 50):
                wanted["forest_training_to"] = value
                self.assertIsNone(lodge.training_goal())
            wanted.update(forest_training_to=60, beach_training_to=55)
            self.assertEqual(lodge.training_goal(), ("beach_training_to", 55))
            del wanted["beach_training_to"]
            self.assertEqual(lodge.training_goal(), ("forest_training_to", 60))

    def test_training_on_the_beach_by_day_only(self):
        """Scyther, Heracross and Gloom beat both of ours in the forest on 2026-12-26 at 19:37. The beach is easier, but by night
        its creatures are not read as well."""
        import coast, fast_io, rainbow_lodge as lodge
        clock, trips, said = [0.], [], []
        skies = iter(["day", "day", "dusk", None, "night", "night", "day", "dawn", "day", "day", "day", "day"])
        wanted = {"beach_training_to": 60}
        def travel(game, tile, near=None, target=None, until=None):
            self.assertEqual(target, "Shore training")
            trips.append(tile)
            clock[0] += 6
            until([])
        def heal(game):
            trips.append("home")
        def sleep(seconds):
            clock[0] += seconds
        def event(name, **data):
            said.append(name)
        def status(text):
            if len([t for t in trips if t != "home"]) > 6:
                wanted.clear()
        game = SimpleNamespace(event=event, status=status)
        with patch.object(lodge, "travel", travel), patch.object(lodge, "heal", heal), patch.object(lodge, "_gauges", [60, 60]), \
             patch.object(lodge, "_ill", {"me": False, "ally": False, "healed": False}), patch.object(lodge, "chosen", side_effect=wanted.get), \
             patch.object(lodge, "level", return_value=49), patch.object(coast, "sky", side_effect=lambda frame: next(skies, "day")), \
             patch.object(fast_io, "_raw_snap", return_value=None), \
             patch.object(lodge, "time", SimpleNamespace(monotonic=lambda: clock[0], sleep=sleep)):
            lodge.train(game)
        patrol = lodge.HUNTS["Shore training"]["patrol"]
        a = patrol[0]
        self.assertEqual(trips[:5], [*patrol[:4], "home"])                  # one odd look, or rain, does not send her home
        self.assertEqual(said.count("waiting for daylight beside the healer"), 1)
        self.assertEqual(trips[5], a)
        self.assertEqual(trips[-1], "home")
        self.assertEqual(lodge.near_home("Shore training", (290, -44), [(-4, 0), (-5, 0)]), [(-4, 0)])
        self.assertEqual(lodge.near_home("Corphish", (290, -44), [(-4, 0), (-5, 0)]), [(-4, 0), (-5, 0)])

    def test_squirtle_is_hunted_and_wartortle_is_not(self):
        """2026-12-26 20:18: three Wartortles, one Squirtle by the wall, and a Corphish. The boss Blastoise may look like Wartortle."""
        import rainbow_lodge as lodge
        with Image.open(Path(__file__).with_name("fixtures") / "beach-squirtle-and-wartortles.png") as image:
            frame = image.convert("RGB")
        frame.info["hud"] = {"map": "Pinchin' Sands"}
        self.assertEqual(lodge.spot(frame, "Squirtle"), [(7, 7)])
        with patch.object(lodge, "_short", set()):
            self.assertEqual(lodge.prey(frame, "Shore training"), [(1, 1), (7, 7)])
            self.assertEqual(lodge.prey(frame, "Corphish"), [(1, 1)])            # the quests stay as they were
        self.assertNotIn("Squirtle", lodge.ROAMERS)

    def test_the_beach_round_can_be_moved(self):
        import rainbow_lodge as lodge, world, world_routing as wr
        wanted, said, job = {}, [], lodge.HUNTS["Shore training"]
        game = SimpleNamespace(event=lambda name, **data: said.append(name))
        self.addCleanup(lambda: job.update(lodge._SHORE))
        usual = lodge._SHORE["patrol"], lodge._SHORE["limits"]
        for tile in usual[0]:
            self.assertEqual((world.area(tile), wr.state(tile) in (1, 4)), ("NFBeach", True), tile)
            self.assertTrue(wr.route((325, -48), tile, 1, verified_origin=True), tile)
        with patch.object(lodge, "chosen", side_effect=wanted.get):
            for tiles, limits, patrol, border, note in (
                    (None, None, *usual, []),
                    ([[346, -51], [354, -53]], None, ((346, -51), (354, -53)), (342, 358), []),
                    ([[346, -51], [354, -53]], [340, 356], ((346, -51), (354, -53)), (340, 356), []),
                    ([[346, -51], [354, -53]], [350, 356], ((346, -51), (354, -53)), (342, 358), ["beach limits refused"]),
                    ([[250, -50]], None, *usual, ["beach round refused"]),                    # the forest
                    ([[280, -36]], None, *usual, ["beach round refused"]),                    # no way there
                    ("west", None, *usual, ["beach round refused"]),
                    ([], None, *usual, ["beach round refused"])):
                wanted.update(beach_round=tiles, beach_limits=limits)
                said.clear()
                lodge.shore(game)
                self.assertEqual((job["patrol"], job["limits"], said), (patrol, border, note))

    def test_the_sky_tells_the_time_of_day(self):
        import coast
        from PIL import Image
        for name, color in coast.SKIES.items():
            self.assertEqual(coast.sky(Image.new("RGB", (960, 608), color)), name)
        self.assertEqual(coast.sky(picture("forest-by-day.png")), "day")
        self.assertIsNone(coast.sky(Image.new("RGB", (960, 608), (184, 208, 196))))         # rain by day

    def test_training_leaves_the_strong_ones_alone(self):
        import rainbow_lodge as lodge
        frame = SimpleNamespace(info={"hud": {"map": "Happy Forest"}})
        seen = [((2, 0), "Gloom", []), ((3, 0), "Heracross", []), ((4, 0), "Pachirisu", []), ((5, 0), "Cherrim", [])]
        with patch.object(forest_look, "creatures", return_value=seen), patch.object(lodge, "_short", set()):
            self.assertEqual(lodge.feared(frame, "Cherrim", (250, -50)), [(3, 0)])
            # All of these stand in one group. Only when somebody else is in sight are they left alone.
            self.assertEqual(lodge.prey(frame, "Cherrim"), [(2, 0), (4, 0), (5, 0)])
            seen[1:] = [((3, 0), "Pachirisu", []), ((4, 0), "Pachirisu", [])]
            self.assertEqual(lodge.prey(frame, "Cherrim"), [(2, 0), (3, 0), (4, 0)])
            seen.append(((9, 0), "Pachirisu", []))
            self.assertEqual(lodge.prey(frame, "Cherrim"), [(9, 0)])
            self.assertEqual(lodge.prey(frame, "Pachirisu"), [(3, 0), (4, 0), (9, 0)])      # a quest takes them all


if __name__ == "__main__":
    unittest.main()
