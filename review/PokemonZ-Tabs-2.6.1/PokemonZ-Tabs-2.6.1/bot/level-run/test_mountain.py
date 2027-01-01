"""The search over Gravel Mountain, prepared from the world map before anybody has been inside."""
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import numpy as np
from PIL import Image

import coast
import mountain
import rainbow_lodge as lodge
import world
import world_routing as wr

PAGE = "Cave Resources\r\nThe cave is dark.\r\nKill Count:\r\nParas 16/7\r\nPidgey 12/10\r\nDiglett 0/7"
FIXTURES = Path(__file__).with_name("fixtures")
COLORS = {0: (176, 144, 112), 1: (120, 96, 80), 2: (150, 70, 50), 4: (0, 0, 0), 5: (200, 100, 70), 7: (72, 60, 52), 8: (176, 144, 112),
          3: (90, 90, 90), 6: (30, 90, 40)}


def drawn(tile, name="Gravel Mountain", place="mountain", first=coast.MOUNTAIN):
    """The view from this tile as the world map has it, in made-up colors."""
    small = coast._drawn(place, first)(tile, np.arange(coast.XX.size)).reshape(coast.XX.shape)
    a = np.zeros((608, 960, 3), np.uint8)
    paint = np.array([COLORS.get(k, (0, 0, 0)) for k in range(9)], np.uint8)[small]
    a[38:378, 80:820] = np.repeat(np.repeat(paint, 5, 0), 5, 1)[:340, :740]
    frame = Image.fromarray(a)
    frame.info["hud"] = {"map": name}
    return frame


class Mountain(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lodge.HUNTS["Diglett"].update, dict(lodge.SEARCHES["cave"]))
        self.addCleanup(lodge.HUNTS["Diglett"].clear)
        self.addCleanup(lodge._walked.clear)
        self.addCleanup(lodge._well.__setitem__, 0, lodge._well[0])

    def test_numel_and_graveler_have_names(self):
        """2026-12-31, 19:20:47: a Numel nobody knew by name was chased, and then she ran into it on the way to a Larvitar."""
        with Image.open(FIXTURES / "gravel-mountain-numel-and-graveler.png") as image:
            frame = image.convert("RGB")
        frame.info["hud"] = {"map": "Gravel Mountain"}
        seen = mountain.creatures(frame)
        self.assertEqual([c for c in seen if c[1] in ("Numel", "Graveler")], [((1, -1), "Graveler"), ((4, 7), "Numel"), ((-13, 0), "Numel")])
        self.assertNotIn(None, [name for _, name in seen])
        self.assertEqual(mountain.prey(frame, {"Graveler"}), [(1, -1), (1, 4)])           # with the Larvitar
        self.assertIn((4, 7), lodge.others(frame, mountain.prey(frame, {"Graveler"})))      # she goes around it

    def test_the_round_passes_every_spawner_and_can_be_walked(self):
        self.assertEqual(len(set(mountain.ROUND)), 49)
        at = mountain.INSIDE
        for tile in mountain.ROUND:
            way = wr.route(at, tile, 1, verified_origin=True)
            self.assertTrue(way, tile)
            at = way[-1]
        self.assertTrue(wr.route(at, mountain.INSIDE, 1, verified_origin=True))
        self.assertTrue(wr.route((339, -58), mountain.BEFORE, 1, verified_origin=True))
        self.assertNotIn(mountain.GOLEM, wr.route((207, -54), mountain.BEFORE, 1, verified_origin=True))

    def test_the_position_is_found_from_the_shape_of_the_ground(self):
        for tile in (mountain.INSIDE, (389, 47), (369, 60), (337, 75), (310, 60), (305, 100)):
            frame = drawn(tile)
            self.assertEqual(coast.scores(frame, tile, 3)[0][1], tile)
            self.assertTrue(mountain.inside(drawn(mountain.INSIDE)))
        self.assertEqual(coast.scores(drawn((385, 51)))[0][1], (385, 51))              # without any idea where she is
        self.assertIs(mountain.inside(drawn(mountain.BEFORE, place="wood", first=coast.WOOD)), False)
        self.assertEqual(coast.region("Gravel Mountain", mountain.BEFORE)[0], "wood")
        self.assertEqual(coast.region("Glimmering Cave", (381, 159))[0], "cave")

    def test_diglett_is_searched_there_only_when_the_player_wants_it(self):
        with patch.object(lodge, "setting", lambda name: False), patch.object(lodge, "bosses_wanted", lambda: False):
            self.assertIsNone(coast.plan([PAGE], False))
            self.assertEqual(coast.plan([PAGE], True), "Diglett")
            self.assertTrue(lodge.HUNTS["Diglett"].get("cave"))
        with patch.object(lodge, "setting", lambda name: name == "search_gravel_mountain"), patch.object(lodge, "bosses_wanted", lambda: True):
            self.assertEqual(coast.plan(["Mother\r\nKill Count:\r\nVileplume 0/1", PAGE], False), "Diglett")
            self.assertEqual(lodge.HUNTS["Diglett"]["patrol"], mountain.ROUND)
            self.assertTrue(lodge.hunting_ground("Diglett", "Gravel Mountain"))
            self.assertIsNone(coast.plan([PAGE.replace("0/7", "7/7")], False))
            lodge._walked.update(mountain.ROUND)
            self.assertIsNone(coast.plan([PAGE], False))
            self.assertEqual(coast.plan([PAGE], True), "Diglett")                      # the cave's round is another one
            self.assertTrue(lodge.HUNTS["Diglett"].get("cave"))

    MAYOR = ("Mayor Ludicolo says: I know they're no match for you! Defeat 3 Phanpy, 5 Munchlax 6 Geodudes, 7 Gravelers, and 5 "
             "Kangaskhans.")
    CROWD = ("Rocky Highway\r\nI hate going up mountains!\r\nKill Count:\r\nPhanpy 0/3\r\nMunchlax 2/5\r\nGeodude 0/6\r\nGraveler 0/7\r\n"
             "Kangaskhan 5/5")

    def seen(self, name="gravel-mountain-larvitar", light=1.):
        with Image.open(FIXTURES / f"{name}.png") as im:
            view = np.asarray(im.convert("RGB"))
        a = np.zeros((608, 960, 3), np.uint8)
        a[26:378, :830] = np.floor(view * light)
        frame = Image.fromarray(a)
        frame.info["hud"] = {"map": "Gravel Mountain"}
        return frame

    def test_everybody_inside_has_a_name(self):
        """2026-12-31 at 12:43: the first room. She fought Kangaskhan and Munchlax while Larvitar stood by."""
        everybody = {(-1, 0): "Donphan", (0, 2): "Kangaskhan", (3, -1): "Onix", (1, -6): "Larvitar", (-1, 11): "Geodude", (-7, -6): "Phanpy"}
        self.assertEqual(dict(mountain.creatures(self.seen())), everybody)
        self.assertEqual(sorted(filter(None, dict(mountain.creatures(self.seen(light=.8))).values())), sorted(everybody.values()))
        self.assertEqual(set(coast.crowd(self.seen())), set(everybody))

    def test_only_larvitar_and_what_a_quest_needs_are_hunted(self):
        frame = self.seen()
        lodge.HUNTS["Diglett"].update(lodge.SEARCHES["mountain"])
        with patch.object(lodge, "_short", set()):
            self.assertEqual(lodge.prey(frame, "Diglett"), [(1, -6)])
        with patch.object(lodge, "_short", set()):
            lodge.progress([self.CROWD])
            self.assertEqual(lodge._short, {"Phanpy", "Munchlax", "Geodude", "Graveler"})
            self.assertEqual(set(lodge.prey(frame, "Phanpy")), {(1, -6), (-1, 11), (-7, -6)})      # there are enough Kangaskhan
        stranger = [((2, 2), None), ((3, 3), "Onix"), ((4, 4), "Donphan")]             # Diglett and Graveler have no picture yet
        with patch.object(mountain, "creatures", lambda f: stranger):
            self.assertEqual(mountain.prey(frame, ("Diglett",)), [(2, 2)])
            self.assertEqual(mountain.prey(frame, ("Phanpy",)), [(2, 2)])

    def test_the_mayors_quest_is_accepted_and_goes_before_the_search(self):
        self.assertEqual(lodge.answer("Mayor Ludicolo", self.MAYOR, ["No", "Yes"]), "Yes")
        self.assertIsNone(lodge.answer("Mama Kingler", self.MAYOR, ["No", "Yes"]))
        for on in (True, False):
            with patch.object(lodge, "setting", lambda name: on and name == "search_gravel_mountain"), \
                    patch.object(lodge, "bosses_wanted", lambda: True), patch.object(mountain, "_shut", [0.]):
                self.assertEqual(coast.plan([PAGE, self.CROWD]), "Phanpy")
                with patch.object(mountain, "_shut", [float("inf")]):
                    self.assertIsNone(coast.plan([self.CROWD]))

    def test_she_goes_to_larvitar_first_even_past_onix(self):
        """The whole walk, up to the first step, with everybody where they stood on 2026-12-31."""
        frame, at = self.seen(), (388, 51)
        with patch.object(lodge, "_short", {"Phanpy", "Kangaskhan"}):
            wanted = lodge.prey(frame, "Phanpy")
            risks = lodge.dangers(at, lodge.others(frame, wanted))
            self.assertEqual(lodge.chase(at, mountain.wished(frame), risks, (), 26, {})[-1], (389, 45))
            self.assertEqual(lodge.chase(at, wanted, risks, (), 26, {})[-1], (388, 53))            # Kangaskhan beside Donphan and Onix

    def test_the_mayors_quest_goes_through_the_door_for_every_corner(self):
        done = self.CROWD.replace("0/3", "3/3").replace("2/5", "5/5").replace("0/6", "6/6").replace("0/7", "7/7")
        pages = [[self.CROWD], [done]]
        game = Mock(read=lambda completed=False: ["Rocky Highway"] if completed else pages.pop(0))
        import campaign_state
        with patch.object(mountain, "enter", side_effect=[False, True, True]) as enter, patch.object(mountain, "roadblock") as golem, \
                patch.object(lodge, "heal") as heal, patch.object(lodge, "unsure", return_value=False), \
                patch.object(lodge, "weak", return_value=False), patch.object(lodge, "travel", return_value=(385, 51)) as travel, \
                patch.object(lodge, "ask") as ask, patch.object(campaign_state, "completed_names", lambda pages: pages), \
                patch("fast_io._raw_snap", return_value=self.seen()):
            pages.insert(0, [self.CROWD])                              # read after the healer, when Golem stood in the way
            self.assertTrue(lodge.hunt(game, "Phanpy", [self.CROWD]))
        self.assertEqual((enter.call_count, travel.call_count, heal.call_count), (3, 2, 2))
        golem.assert_not_called()
        self.assertEqual(ask.call_args.args[1:], ("Mayor Ludicolo", (325, -51)))

    def test_creatures_are_seen_without_knowing_their_colors(self):
        import cave_look
        for name in ("cave-tyrogue-machop.png", "cave-magnemite.png", "cave-magnezone.png"):
            frame = Image.open(FIXTURES / name).convert("RGB")
            frame.info["hud"] = {"map": "Glimmering Cave"}
            seen = mountain.figures(frame)
            for spot, _ in cave_look.figures(frame):
                self.assertTrue(any(abs(spot[0] - u) + abs(spot[1] - v) <= 1 for u, v in seen), (name, spot, seen))
        self.assertEqual(mountain.figures(drawn(mountain.INSIDE)), [])                 # bare ground and walls are nobody

    def game(self):
        return Mock(event=Mock(), status=Mock())

    def test_she_goes_past_golem_only_healthy_and_steps_through_the_door(self):
        views = iter([False, True])
        with patch.object(lodge, "travel", side_effect=[(207, -54), (197, -54)]) as walk, patch.object(coast, "keep") as keep, \
                patch.object(lodge, "weak", lambda limit: False), patch.object(coast, "kept", lambda: None), \
                patch.object(lodge, "fair_weather", lambda f: f), patch.object(lodge, "fighting", lambda: False), \
                patch("fast_io._raw_snap", lambda: drawn(mountain.INSIDE)), patch("nav.Nav.move_tiles") as step, \
                patch.object(mountain, "inside", lambda *a: next(views)), patch.object(mountain.time, "sleep"), \
                patch.object(mountain, "_refused", lambda game: False):
            self.assertTrue(mountain.enter(self.game(), "Diglett", lambda: False))
        step.assert_called_once_with("Left", 1)
        self.assertEqual(walk.call_args_list[1].args[1], mountain.BEFORE)
        self.assertEqual(keep.call_args.args[0], mountain.INSIDE)
        with patch.object(lodge, "travel", return_value=(207, -54)) as walk, patch.object(lodge, "weak", lambda limit: True), \
                patch.object(coast, "kept", lambda: None), patch.object(lodge, "fair_weather", lambda f: f), \
                patch("fast_io._raw_snap", lambda: drawn(mountain.INSIDE)), patch.object(mountain, "inside", lambda *a: False):
            self.assertFalse(mountain.enter(self.game(), "Diglett", lambda: False))
        self.assertEqual(walk.call_count, 1)

    def door(self):
        with Image.open(FIXTURES / "gravel-mountain-door.png") as im:
            frame = im.convert("RGB")
        frame.info["hud"] = {"map": "Gravel Mountain"}
        return frame

    def test_the_picture_before_the_door_beats_what_she_remembers(self):
        frame = self.door()
        self.assertEqual(mountain.corridor(frame), (196, -53))
        self.assertIs(mountain.inside(frame, mountain.INSIDE), False)          # 2026-12-30 11:23:33: she had meant to go in
        self.assertEqual(coast.start(frame, None)[0], (196, -53))
        self.assertEqual(coast.locate(frame, None), (196, -53))
        self.assertEqual([(196 + u, -53 + v) for u, v in mountain.figures(frame)], [mountain.GOLEM])
        for tile in (mountain.INSIDE, *mountain.ROUND):
            self.assertIsNone(mountain.corridor(drawn(tile)), tile)

    def test_golem_blocks_the_door_until_he_is_beaten(self):
        said, beaten = ["That Golem is throwing rocks at me!"], []
        def move(key, tiles, careful=False):
            if key == "Down":
                beaten.append(True)
            elif not beaten:
                said[:] = ["That Golem is throwing rocks at me!"]
        frame, places = self.door(), []
        def walk(game, goal, **_):
            places.append(goal)
            return (199, -53) if goal == mountain.GOLEM else (196, -53)
        game = self.game()
        inside = lambda f, tile=None: bool(beaten) and tile is None
        fight = Mock(return_value=True)
        said.clear()
        with patch.object(lodge, "travel", side_effect=walk), patch.object(coast, "keep") as keep, patch.object(coast, "kept", lambda: (196, -53)), \
                patch.object(lodge, "weak", lambda limit: False), patch.object(lodge, "fair_weather", lambda f: f), \
                patch.object(lodge, "fighting", lambda: False), patch.object(lodge, "rest", lambda s: True), \
                patch.object(lodge, "finish_fight", fight), patch("fast_io._raw_snap", lambda: frame), \
                patch("nav.Nav.move_tiles", side_effect=move), patch.object(mountain, "inside", inside), \
                patch.object(mountain, "figures", lambda f: [(0, -1)]), \
                patch.object(mountain.time, "sleep"), patch("play.press_button", side_effect=lambda name: said.clear()) as press, \
                patch("talk.dialog", lambda: (said[0], ["Ok"]) if said else (None, [])):
            self.assertTrue(mountain.enter(game, "Diglett", lambda: False))
        press.assert_called_once_with("Ok")
        fight.assert_called_once_with(game, expected=("Golem",))
        self.assertIn(mountain.GOLEM, places)
        self.assertIn(((196, -53),), [c.args for c in keep.call_args_list])    # the refused step is not remembered as an entry

    def quest(self, fights, reads, place="Gravel Mountain", weak=lambda limit: False):
        """The journal's pages after the quest against Golem, and what happened on the way."""
        game = self.game()
        game.read = Mock(side_effect=reads)
        frame = Image.new("RGB", (960, 608))
        frame.info["hud"] = {"map": place}
        enough = lambda p: (lodge.progress(lodge.about(p, "Golem"))[1] or 0) >= 1
        with patch.object(lodge, "travel", return_value=(196, -53)), patch.object(lodge, "weak", weak), patch.object(lodge, "heal") as heal, \
                patch("fast_io._raw_snap", lambda: frame), patch.object(mountain, "fight_golem", Mock(side_effect=fights)), \
                patch.object(mountain, "_through", return_value="refused") as door, patch.object(mountain.time, "sleep"):
            try:
                return mountain.roadblock(game, "Golem", self.ROADBLOCK, enough), heal, door
            except lodge.Choice as e:
                return str(e), heal, door

    ROADBLOCK = ["Roadblock\r\nThat Golem is rude!\r\nKill Count: Golem 0/1"]

    def test_the_quest_against_golem_is_fought_without_the_search_for_diglett(self):
        both = ["Cave Resources\r\nKill Count:\r\nParas 16/7\r\nPidgey 12/10\r\nDiglett 0/7", *self.ROADBLOCK]
        with patch.object(lodge, "setting", lambda name: False), patch.object(lodge, "bosses_wanted", lambda: True), \
                patch.object(mountain, "_shut", [0.]):
            self.assertEqual(coast.plan(both), "Golem")
        done = ["Roadblock\r\nThat Golem is rude!\r\nKill Count: Golem 1/1"]
        self.assertEqual(self.quest([True], [None, done])[0], done)
        pages, heal, door = self.quest([False, True], [self.ROADBLOCK, done])       # he did nothing, so the door is tried as well
        self.assertEqual((pages, door.call_count, heal.call_count), (done, 1, 0))

    def test_she_steps_onto_golem_from_where_the_walk_ends(self):
        """2026-12-31 04:41:58: she stood at (202,-53), and he at (199,-54)."""
        for at, keys in (((202, -53), [("Left", 3), ("Down", 1)]), ((202, -54), [("Left", 3)]), ((199, -53), [("Down", 1)])):
            with patch.object(lodge, "travel", return_value=at), patch("fast_io._raw_snap"), patch.object(lodge, "fair_weather"), \
                    patch.object(mountain, "figures", lambda f: [(199 - at[0], -54 - at[1])]), patch.object(coast, "keep"), \
                    patch.object(lodge, "fighting", lambda: False), patch.object(lodge, "rest", lambda s: True), \
                    patch.object(lodge, "finish_fight", return_value=True), patch("nav.Nav.move_tiles") as step:
                self.assertTrue(mountain.fight_golem(self.game(), "Golem", lambda: False))
            self.assertEqual([c.args for c in step.call_args_list], keys)

    def test_the_walk_to_golem_is_a_long_one(self):
        import adaptive_combat
        seen = []
        done = ["Roadblock\r\nThat Golem is rude!\r\nKill Count: Golem 1/1"]
        def fight(*_): seen.append(adaptive_combat.LONG_WALK[0]); return True
        self.quest(fight, [done])
        self.assertEqual((seen, adaptive_combat.LONG_WALK[0]), ([True], False))

    def test_a_golem_who_never_fights_or_wins_twice_is_left_to_the_player(self):
        text, heal, _ = self.quest([False, False], [self.ROADBLOCK] * 2)
        self.assertIn("did not take up", text)
        self.assertEqual(heal.call_count, 1)
        self.assertIn("Lost to Golem twice", self.quest([True, True], [self.ROADBLOCK] * 2, "AguaVerde Village")[0])

    def test_a_poisoned_partner_does_not_turn_her_back_in_front_of_golem(self):
        """2026-12-31 03:37: Parasect was poisoned in the forest, thirty tiles before Golem."""
        import rainbow_lodge as lodge
        with patch.dict(lodge._ill, me=False, ally=True, healed=False):
            for bars, fit in (([40, 30], True), ([39, 60], False), ([60, 23], False), ([60], False), ([], True)):
                with patch.object(lodge, "_gauges", bars):
                    self.assertEqual(mountain._fit(), fit, bars)

    def test_whatever_golem_says_is_answered_and_noted(self):
        for text, buttons, pressed in (("Want to fight me?", ["Yes", "No"], "Yes"), ("Go away!", ["Ok"], "Ok"),
                                       ("Pay me 500 gold.", ["Yes", "No"], None)):
            game = self.game()
            with patch("talk.dialog", lambda: (text, buttons)), patch("play.press_button") as press:
                self.assertEqual(mountain._spoken(game), bool(pressed))
            self.assertEqual([c.args[0] for c in press.call_args_list], [pressed] if pressed else [])
            self.assertEqual(game.event.call_args.kwargs["statement"], text)

    def test_a_golem_who_does_not_fight_closes_the_mountain_for_the_day(self):
        with patch.object(lodge, "travel", return_value=(196, -53)), patch.object(coast, "kept", lambda: None), \
                patch.object(lodge, "weak", lambda limit: False), patch.object(lodge, "fair_weather", lambda f: f), \
                patch("fast_io._raw_snap", self.door), patch.object(mountain, "_through", lambda *a: "refused"), \
                patch.object(mountain, "fight_golem", lambda *a: False), patch.object(mountain, "_shut", [0.]), \
                patch.object(lodge, "setting", lambda name: name == "search_gravel_mountain"), \
                patch.object(lodge, "bosses_wanted", lambda: True):
            self.assertTrue(coast.seek_diglett(False))
            self.assertRaises(lodge.Lost, mountain.enter, self.game(), "Diglett", lambda: False)
            self.assertFalse(coast.seek_diglett(False))                       # the cave again, not the door for ever

    def test_she_leaves_the_mountain_before_she_walks_to_the_healer(self):
        order = []
        with patch.object(lodge, "_map_name", lambda: "Gravel Mountain"), \
                patch.object(mountain, "leave", lambda *a: order.append("leave")), \
                patch.object(lodge, "ask", lambda game, *who: order.append(who) or True), patch.object(lodge, "keep"), \
                patch("move_bar.improve"):
            lodge.heal(self.game())
        self.assertEqual(order, ["leave", coast.HEALER])

    def test_a_finished_round_is_kept_apart_from_the_cave(self):
        import tempfile
        with tempfile.TemporaryDirectory() as folder, patch.dict("os.environ", LOCALAPPDATA=folder):
            lodge._round("Diglett", {(381, 199)})
            lodge._round(lodge.SEARCHES["mountain"]["round"], {(385, 51)})
            self.assertEqual(lodge._round("Diglett"), {(381, 199)})
            self.assertEqual(lodge._round("Diglett on Gravel Mountain"), {(385, 51)})


if __name__ == "__main__":
    unittest.main()
