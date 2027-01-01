"""Gravel Mountain: who walks there, the way in past the boss Golem, and the way out.

Nobody has been inside yet (2026-12-30). Its ground comes from the world map, a maze of corridors and rooms 3 to 30 tiles wide.
The way in is at the western end of Happy Forest. As long as Golem stands before it, a step to the door only brings up
"That Golem is throwing rocks at me!" (2026-12-30, 11:23:25). Walking into him and clicking him started no fight that day,
and nobody knows yet what does. The game sets her down in the east of the mountain, beside the way out.
"""
import time

import numpy as np

GATE = tuple((195, y) for y in (-54, -53, -55))            # stepping onto one of these leads inside, from the east
DOOR = tuple((398, y) for y in (51, 52, 50, 53))           # and these lead back
BEFORE, INSIDE = (196, -54), (397, 51)                     # where she stands after each of them, by the map
GOLEM = (199, -54)                                         # the boss of level 40, in the middle of a corridor three tiles wide
CORRIDOR = (202, -53)                                      # the middle of the part that shows the mountain's name
# Every one of the 81 spawners is within seven steps of one of these. The round is about 550 steps long.
ROUND = ((385, 51), (381, 46), (388, 45), (369, 43), (367, 50), (370, 59), (377, 60), (381, 64), (387, 67), (394, 77), (390, 90),
         (383, 88), (373, 92), (373, 81), (367, 74), (361, 79), (355, 68), (358, 61), (355, 56), (350, 60), (350, 52), (346, 47),
         (338, 55), (339, 63), (337, 72), (335, 79), (328, 77), (330, 83), (328, 66), (323, 63), (324, 77), (324, 87), (336, 95),
         (339, 98), (341, 91), (328, 101), (322, 103), (316, 99), (312, 94), (315, 89), (314, 82), (315, 69), (314, 62), (310, 58),
         (303, 59), (304, 71), (306, 77), (307, 89), (304, 102))
FEET = 248
SCARCE = 260                                               # a color with more pixels than this in one view belongs to the ground


def within(tile):
    """Whether this tile lies inside, and not in the corridor before the entrance, which shows the same name."""
    return tile is not None and tile[0] >= 280 and 20 <= tile[1] <= 130


def figures(frame):
    """Tile offsets of whoever is in sight, nearest first, without knowing anybody's colors.

    The ground repeats its few colors all over the view. A creature is small, and most of its colors are found nowhere else."""
    from scipy import ndimage
    code = np.asarray(frame.convert("RGB"))[:446, :830].astype(np.int32) @ np.array((65536, 256, 1))
    view = code[26:378]
    names, at, n = np.unique(view, return_inverse=True, return_counts=True)
    rare = np.zeros(code.shape, bool)
    rare[26:378] = (n[at] <= SCARCE).reshape(view.shape)
    for box in (np.s_[320:, :70], np.s_[216:258, 456:498]):                    # the last one is our own
        rare[box] = False
    import own_sign
    own_sign.hide(rare, frame)
    labels, _ = ndimage.label(ndimage.binary_dilation(rare))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        tall, wide = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        body = rare[sl] & (labels[sl] == i)
        count = np.count_nonzero(body)
        if not (12 <= tall <= 64 and 12 <= wide <= 64) or count < 110 or count < .3 * tall * wide:
            continue
        # A creature has five shades or more. A stone or a step in the ground has two or three.
        shades = np.unique(code[:446, :830][sl][body], return_counts=True)[1]
        if np.count_nonzero(shades >= 6) < 5:
            continue
        x, y = (sl[1].start + sl[1].stop) // 2, sl[0].stop - 2
        spot = round((x + 4 - 480) / 64 + (y - FEET) / 32), round((x + 4 - 480) / 64 - (y - FEET) / 32)
        if spot != (0, 0):
            out.append(spot)
    return sorted(out, key=lambda s: abs(s[0]) + abs(s[1]))


# Main colors of those who live there, from the pictures of the first two visits on 2026-12-31, by day.
KINDS = {
    "Larvitar": ((176, 216, 176), (120, 168, 120), (72, 96, 72), (192, 232, 192)),
    "Phanpy": ((152, 184, 232), (96, 144, 192), (168, 208, 232), (80, 80, 144), (184, 56, 48)),
    "Donphan": ((48, 88, 88), (80, 112, 112), (168, 160, 160), (120, 152, 152), (208, 200, 200), (128, 120, 120)),
    "Kangaskhan": ((152, 120, 72), (88, 72, 24), (184, 160, 104), (232, 200, 104), (208, 184, 128)),
    "Munchlax": ((72, 136, 144), (56, 104, 112), (40, 80, 80), (24, 48, 48), (136, 128, 88), (192, 176, 128)),
    "Onix": ((81, 73, 73), (131, 123, 123), (189, 180, 180), (222, 213, 213)),
    "Geodude": ((168, 176, 96), (128, 144, 56), (200, 208, 128), (104, 112, 40), (72, 80, 16)),
    # Olive like Geodude, but a boulder twice its size. Without a name it was still hunted, and so was every Numel.
    "Graveler": ((120, 128, 56), (168, 176, 104), (152, 160, 80), (88, 80, 24), (104, 104, 40), (48, 48, 24), (72, 64, 24)),
    "Numel": ((240, 216, 0), (200, 176, 56), (216, 200, 32), (104, 96, 32), (144, 216, 24), (144, 144, 80))}
FLOOR = (176, 144, 104)
WISHED = "Larvitar"                                        # the player would like its egg, so she never leaves one alone


def daylight(view):
    """How much of daylight is left, from the color of the ground, or None in a light we do not know."""
    codes, n = np.unique(view, return_counts=True)
    colors = np.stack((codes >> 16, codes >> 8 & 255, codes & 255), 1)
    # Raised land is a darker copy of the same ground, and there can be more of it in sight.
    found = [min(g, 1.) for k in np.argsort(-n)[:6] if n[k] > .04 * n.sum() and .3 < (g := colors[k][0] / FLOOR[0]) <= 1.02
             and np.abs(colors[k] - np.array(FLOOR) * g).max() <= 2]
    return max(found, default=None)


def creatures(frame):
    """[(tile offset, name or None)] of whoever is in sight, nearest first. In a strange light nobody has a name."""
    known = frame.info.get("_mountain")
    if known and known[0] == id(frame):
        return list(known[1])
    found = _named(frame)
    # The search by rare colors finds the same ones again, and pieces of the large ones.
    spots = [spot for spot in figures(frame)
             if not any(left - 14 <= 476 + 32 * (spot[0] + spot[1]) <= right + 14 and top - 8 <= FEET + 16 * (spot[0] - spot[1]) <= bottom + 22
                        for _, _, (left, top, right, bottom) in found)]
    out = sorted([(spot, name) for spot, name, _ in found] + [(spot, None) for spot in spots],
                 key=lambda c: abs(c[0][0]) + abs(c[0][1]))
    frame.info["_mountain"] = id(frame), out
    return list(out)


_table = {}


def _shades(g):
    """For every color which shades of KINDS it can be in this light, as bits. Kept until the light changes."""
    if _table.get("light") != g:
        bits = np.zeros(1 << 24, np.uint64)
        slack = range(-1, 2) if g > .99 else range(-2, 3)
        for n, c in enumerate(c for palette in KINDS.values() for c in palette):
            r, green, b = (int(v * g) for v in c)
            for i in slack:
                for j in slack:
                    for k in slack:
                        if min(r + i, green + j, b + k) >= 0:
                            bits[(r + i) << 16 | (green + j) << 8 | (b + k)] |= np.uint64(1 << n)
        _table.update(light=g, bits=bits)
    return _table["bits"]


def _named(frame):
    from scipy import ndimage
    a = np.asarray(frame.convert("RGB"))[:446, :830].astype(np.int32)
    code = a[..., 0] << 16 | a[..., 1] << 8 | a[..., 2]
    g = daylight(code[26:378])
    if g is None:
        return []
    shades_of, first = _shades(g)[code], 0
    out = []
    for name, palette in KINDS.items():
        marks = [np.uint64(1 << n) for n in range(first, first + len(palette))]
        first += len(palette)
        body = (shades_of & np.bitwise_or.reduce(marks)) != 0
        for box in (np.s_[:26], np.s_[378:, :363], np.s_[320:, :70], np.s_[216:258, 456:498]):
            body[box] = False
        labels, _ = ndimage.label(ndimage.binary_dilation(body, iterations=2))
        for i, sl in enumerate(ndimage.find_objects(labels), 1):
            here = body[sl] & (labels[sl] == i)
            y, x = np.nonzero(here)
            if len(y) < 100:
                continue
            own = shades_of[sl][here]
            shades = sum(np.count_nonzero(own & m) >= 5 for m in marks)
            tall, wide = np.ptp(y) + 1, np.ptp(x) + 1
            if shades < len(palette) - 1 or min(tall, wide) < 10 or max(tall, wide) > 110:
                continue
            left, top = sl[1].start + x.min(), sl[0].start + y.min()
            right, bottom = sl[1].start + x.max(), sl[0].start + y.max()
            mid, feet = (left + right + 1) // 2 + 4 - 480, bottom + 1 - FEET
            out.append(((round(mid / 64 + feet / 32), round(mid / 64 - feet / 32)), name, (left, top, right, bottom)))
    return out


def prey(frame, wanted):
    """Whom she goes for: the wanted kinds, Larvitar, and whoever has no name. Diglett is in no picture yet."""
    return [spot for spot, name in creatures(frame) if name is None or name == WISHED or name in wanted]


def wished(frame):
    return [spot for spot, name in creatures(frame) if name == WISHED]


_shut = [0.]                                               # until when nobody needs to try the entrance again


def shut():
    """Golem refused both the way in and a fight a while ago."""
    return time.monotonic() < _shut[0]


def corridor(frame):
    """The tile in the corridor before the entrance when the picture clearly shows that part, else None.

    It bears the mountain's name, but its ground belongs to the forest."""
    import coast
    rows = coast.scores(frame, CORRIDOR, 8, keep=None)
    # Its three rows run from -55 to -53. A view inside the mountain can resemble one of them too, and then its own map fits better.
    if not rows or rows[0][0] < .45 or not -55 <= rows[0][1][1] <= -53:
        return None
    within_ = coast.scores(frame)
    return coast._leads(rows) if not within_ or rows[0][0] >= within_[0][0] + .1 else None


def inside(frame, tile=None):
    """Whether the picture shows the mountain itself. tile: where she believes she is. None when it cannot be told.

    On 2026-12-30 at 11:23:33 she believed to be inside because she had meant to go there, and stood before the door."""
    import coast
    if not coast.mountain(frame.info.get("hud", {}).get("map")) or corridor(frame):
        return False
    if tile is not None:
        return within(tile)
    a, b = coast.scores(frame, INSIDE, 4), coast.scores(frame, BEFORE, 4)
    if not a or not b or abs(a[0][0] - b[0][0]) < .1:
        return None
    return a[0][0] > b[0][0]


def _refused(game):
    """Close the message that keeps her out. True when there was one."""
    import play
    import talk
    text, buttons = talk.dialog()
    if list(buttons) != ["Ok"] or "golem" not in (text or "").casefold():
        return False
    game.event("the mountain's door is closed", statement=text[:200])
    play.press_button("Ok")
    end = time.monotonic() + 2.5
    while time.monotonic() < end and talk.dialog()[1]:
        time.sleep(.1)
    return True


def _through(game, keys, wanted, stands, lands):
    """Take the last step through a door, and wait until the picture shows the other side. "refused" when Golem blocks it."""
    import coast
    import fast_io
    import nav
    import rainbow_lodge as lodge
    for key in keys:
        coast.keep(lands)
        nav.Nav.move_tiles(key, 1)
        end = time.monotonic() + 5
        while time.monotonic() < end:
            time.sleep(.4)
            if lodge.fighting():
                lodge.finish_fight(game)
                end = time.monotonic() + 5
                continue
            if wanted and _refused(game):
                coast.keep(stands)
                return "refused"
            frame = lodge.fair_weather(fast_io._raw_snap())
            if inside(frame) is wanted:
                rows = coast.scores(frame, lands, 4)
                game.event("through the mountain's door", inside=wanted, tile=rows[0][1], scores=rows)
                coast.keep(rows[0][1])
                return True
    coast.keep(stands)
    return False


def fight_golem(game, target, tired):
    """Step onto his tile, as with the other bosses, then click him. True when that started a fight.

    The walk ends up to three tiles from him. On 2026-12-31 at 04:41:58 that was not straight beside him, no step was taken, and
    clicking did nothing. At 04:43:10 one step down onto his tile from (199,-53) opened the fight at once."""
    import coast
    import fast_io
    import nav
    import rainbow_lodge as lodge
    from world_routing import STEPS
    game.status("Fighting the boss Golem, who blocks the way into Gravel Mountain")
    for _ in range(2):
        at = lodge.travel(game, GOLEM, near=1, target=target, until=lambda p: tired())
        if tired() or not at:
            return False
        frame = lodge.fair_weather(fast_io._raw_snap())
        # He may have moved a little.
        seen = [(at[0] + u, at[1] + v) for u, v in figures(frame)]
        him = min((t for t in seen if abs(t[0] - GOLEM[0]) + abs(t[1] - GOLEM[1]) <= 3),
                  key=lambda t: abs(t[0] - GOLEM[0]) + abs(t[1] - GOLEM[1]), default=GOLEM)
        game.event("stepping up to Golem", tile=at, golem=him, seen=him in seen)
        # Along her own row first, then up or down onto him. In his row that is straight into him.
        for axis in (0, 1):
            n = him[axis] - at[axis]
            if not n or lodge.fighting():
                continue
            key = next(k for k, d in STEPS.items() if d[axis] == (n > 0) - (n < 0) and not d[1 - axis])
            onto = axis == 1 or him[1] == at[1]
            coast.keep(at)
            nav.Nav.move_tiles(key, abs(n), careful=True)
            if not onto:
                at = (him[0], at[1])
                coast.keep(at)
        if lodge.rest(2.5) or _spoken(game) and lodge.rest(2.5):
            return lodge.finish_fight(game, expected=("Golem",))
        r, u = nav.px(him[0] - at[0], him[1] - at[1])
        fast_io.click(480 + r, 256 + u - 24)
        if lodge.rest(2.5) or _spoken(game) and lodge.rest(2.5):
            return lodge.finish_fight(game, expected=("Golem",))
    return False


def _spoken(game):
    """Answer whatever he says when she touches or clicks him: nobody has seen yet how his quest's fight begins. True when he spoke."""
    import re
    import play
    import talk
    text, buttons = talk.dialog()
    if not buttons:
        return False
    button = "Ok" if list(buttons) == ["Ok"] else "Yes" if "Yes" in buttons and not re.search(
        r"\b(?:pay|cost|gold|trade|buy|replace|release|forget|give me)\b", text or "", re.I) else None
    game.event("Golem says", statement=(text or "")[:300], options=list(buttons), pressed=button)
    if button:
        play.press_button(button)
    return bool(button)


READY = (40, 24)                               # of 60, Roselia and her partner: his first Rollout took 59 of her 126 (28 of 60)


def _fit():
    """Healthy enough for him. Poison or paralysis from the forest alone is no reason to walk ten minutes back to the healer."""
    import rainbow_lodge as lodge
    bars = lodge._gauges
    return not bars or len(bars) > 1 and all(have >= need for have, need in zip(bars, READY))


def roadblock(game, species, pages, enough):
    """The quest against him: walk there, fight him, and try the door too if he does not take it up. The journal's pages after it.

    On 2026-12-31 at 04:03 she stood nine tiles from him with 33 of 60 and had not healed once on the way: only the walk to
    Vileplume counted as a long one, on which she heals before she finishes the last weak opponent."""
    import adaptive_combat
    adaptive_combat.LONG_WALK[0] = True
    try:
        return _roadblock(game, species, pages, enough)
    finally:
        adaptive_combat.LONG_WALK[0] = False


def _roadblock(game, species, pages, enough):
    import coast
    import fast_io
    import rainbow_lodge as lodge
    tired = lambda: lodge.weak(lodge.limit_of(species, True))
    lost = idle = 0
    end = time.monotonic() + 7200
    ready = False
    while not enough(pages):
        if lost >= 2 or idle >= 2 or time.monotonic() > end:
            lodge.heal(game)                                   # she waits beside the healer, not among the wild ones
            raise lodge.Choice("Lost to Golem twice. Please have a look." if lost >= 2 else
                               "Golem did not take up the fight. Please have a look." if idle >= 2 else
                               "Golem was not reached within two hours. Please have a look.")
        if not ready and lodge.weak(lodge.limit_of(species)):
            game.event("healing before the next fight", gauges=list(lodge._gauges), lasting=dict(lodge._ill))
            lodge.heal(game)
        game.status("Roadblock: on the way to the boss Golem")
        lodge.travel(game, (207, -54), near=2, target=species, until=lambda p: tired())
        ready = _fit()
        if not ready:
            continue
        fought = fight_golem(game, species, tired)
        if not fought and not tired():
            at = lodge.travel(game, BEFORE, near=1, target=species, until=lambda p: tired())
            if at and at[0] <= 197 and not tired() and _through(game, ["Left"] * (at[0] - GATE[0][0] + 1), True, at, INSIDE) is True:
                leave(game, species)
        for _ in range(4):                                     # after a boss the game may move her, and the journal is not open yet
            fresh = game.read()
            if fresh is not None:
                pages = lodge.about(fresh, species) or pages
                break
            time.sleep(2)
        if enough(pages):
            break
        ready = _fit()
        if fast_io._raw_snap().info.get("hud", {}).get("map") == "AguaVerde Village":
            lost, ready = lost + 1, False
        elif not tired() and not fought:
            idle += 1
        game.event("Golem is still there", fought=bool(fought), lost=lost, idle=idle, gauges=list(lodge._gauges))
    return pages


def enter(game, target, tired):
    """From wherever she is to the first room of the mountain. False when she was hurt on the way."""
    import coast
    import fast_io
    import rainbow_lodge as lodge
    fights = 0
    for _ in range(6):
        if inside(lodge.fair_weather(fast_io._raw_snap()), coast.kept()):
            return True
        # Golem stands in the corridor and may well start a fight. She only goes there healthy.
        lodge.travel(game, (207, -54), near=2, target=target, until=lambda p: tired())
        if tired() or lodge.weak(lodge.FIT):
            return False
        game.status("Going past the boss Golem into Gravel Mountain")
        at = lodge.travel(game, BEFORE, near=1, target=target, until=lambda p: tired())
        if tired():
            return False
        if not at or at[0] > 197:
            continue
        got = _through(game, ["Left"] * (at[0] - GATE[0][0] + 1), True, at, INSIDE)
        if got is True:
            return True
        if got == "refused":
            if fights >= 2:
                raise lodge.Lost("Golem still blocks the entrance of Gravel Mountain after two fights.")
            if not fight_golem(game, target, tired):
                if tired():
                    return False
                _shut[0] = time.monotonic() + 43200
                game.event("the mountain stays closed", reason="Golem did not take up the fight")
                raise lodge.Lost("Golem blocks the entrance of Gravel Mountain and did not take up the fight.")
            fights += 1
            if tired():
                return False
            # Straight to the door: he may come back after a while.
            at = lodge.travel(game, BEFORE, near=1, target=target, until=lambda p: tired())
            if at and at[0] <= 197 and not tired() and _through(game, ["Left"] * (at[0] - GATE[0][0] + 1), True, at, INSIDE) is True:
                return True
    raise lodge.Lost("The entrance of Gravel Mountain did not open.")


def leave(game, target):
    """Back to the corridor before the entrance. Nothing to do when she is not inside."""
    import coast
    import fast_io
    import rainbow_lodge as lodge
    for _ in range(3):
        if not inside(lodge.fair_weather(fast_io._raw_snap()), coast.kept()):
            return
        game.status("Leaving Gravel Mountain")
        at = lodge.travel(game, INSIDE, near=1, target=target)
        if at and at[0] >= 396 and _through(game, ["Right"] * (DOOR[0][0] - at[0] + 1), False, at, BEFORE):
            return
    raise lodge.Lost("The way out of Gravel Mountain was not found.")
