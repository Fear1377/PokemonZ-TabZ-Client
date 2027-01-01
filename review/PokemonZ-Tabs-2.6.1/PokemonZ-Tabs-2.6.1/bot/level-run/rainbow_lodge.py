"""Rainbow Lodge and the water around it: find the position, walk, heal, hunt and hand in.

A login or a faint puts the character in the lodge, which has no route of its own in the world atlas.
"""
import json
import os
import re
import time
from collections import Counter
from functools import lru_cache
from pathlib import Path
import numpy as np
from PIL import Image
import world, world_routing as wr
import coast
import coral_reef as reef
import mountain
from reef_light import bright, floor_mask

LODGE = "Rainbow Lodge"
EAST = "Raging Caelum"                         # the name the game shows east of the lodge
WATERS = (reef.AREA, EAST)
GROUND = ("Azul", "UnderWater2", "UnderWater")
CHAMBER = (-35, 376)
STEP = wr.STEPS
YY, XX = np.mgrid[40:380:5, 82:821:5]
DU = np.rint((XX - 480) / 64 + (YY - 256) / 32).astype(int)
DV = np.rint((XX - 480) / 64 - (YY - 256) / 32).astype(int)
X0, Y0, X1, Y1 = -70, 325, 100, 401


@lru_cache(maxsize=1)
def planes():
    ground = np.zeros((X1 - X0 + 40, Y1 - Y0 + 40), bool)
    for x in range(X0 - 20, X1 + 20):
        for y in range(Y0 - 20, Y1 + 20):
            ground[x - X0 + 20, y - Y0 + 20] = world.area((x, y)) in GROUND
    cells = [(x, y) for x in range(-45, 71) for y in range(354, 383)
             if (world.area((x, y)) in ("Azul", "UnderWater2") or x > 28 and world.area((x, y)) == "UnderWater") and (wr.state((x, y)) in (1, 4) or (x, y) == reef.START)]
    p = np.array([ground[DU + x - X0 + 20, DV + y - Y0 + 20].ravel() for x, y in cells], np.float32)
    p -= p.mean(1, keepdims=True)
    return cells, p / np.maximum(np.sqrt((p * p).sum(1, keepdims=True)), 1e-6)


@lru_cache(maxsize=1)
def far_planes():
    """The open reef north and east of the hunting ground, up to Gyarados. Every second sample keeps it small."""
    du, dv = DU[::2, ::2], DV[::2, ::2]
    left, low, right, high = 44 - 14, 278 - 14, 150 + 15, 383 + 14
    ground = np.zeros((right - left, high - low), bool)
    for x in range(left, right):
        for y in range(low, high):
            ground[x - left, y - low] = world.area((x, y)) in GROUND
    near = set(planes()[0])
    cells = [(x, y) for x in range(44, 151) for y in range(278, 383)
             if (x, y) not in near and world.area((x, y)) == "UnderWater" and wr.state((x, y)) in (1, 4)]
    p = np.array([ground[du + x - left, dv + y - low].ravel() for x, y in cells], np.float32)
    p -= p.mean(1, keepdims=True)
    return cells, p / np.maximum(np.sqrt((p * p).sum(1, keepdims=True)), 1e-6)


def scores(frame, near=None, radius=3, only=None):
    if coast.here(frame.info.get("hud", {}).get("map")):
        return coast.scores(frame, near, radius, only)
    mask = floor_mask(frame)
    if mask is None or not .09 <= mask.mean() <= .97:
        return []
    lodge = frame.info.get("hud", {}).get("map") == LODGE
    parts = [(planes, mask)]
    if not lodge and (near is None or near[0] + radius >= 44):
        parts.append((far_planes, mask.reshape(DU.shape)[::2, ::2].ravel()))
    rows = []
    for part, seen in parts:
        cells, p = part()
        seen = seen - seen.mean()
        s = p @ seen / max(np.sqrt((seen * seen).sum()), 1e-6)
        rows += [(float(s[i]), c) for i, c in enumerate(cells)
                 if ((world.area(c) == "Azul") == lodge or near is not None) and (only is None or c in only)
                 and (near is None or max(abs(c[0] - near[0]), abs(c[1] - near[1])) <= radius)]
    return sorted(rows, reverse=True)[:3]


def sure(rows, least=.70, margin=.03):
    if len(rows) < 2 or rows[0][0] < least:
        return None
    best = rows[0][1]
    if rows[0][0] - rows[1][0] >= margin:
        return best
    # In a straight corridor neighbouring tiles look alike. For a starting tile, strong matches side by side are
    # good enough: the best is a tile off at most, and the walk corrects itself at the next corner.
    if (least, margin) == (.70, .03) and rows[0][0] >= .9 and all(
            max(abs(t[0] - best[0]), abs(t[1] - best[1])) <= 2 for _, t in rows):
        return best
    return None


# ---- crossing from the lodge
LODGE_VIEWS = tuple((Path(__file__).with_name("atlas") / f"lodge-view-{x}-{y}.png", (x, y)) for x, y in ((17, 369), (10, 375)))


@lru_cache(maxsize=4)
def lodge_view(path):
    from nav import VIEW
    full = Image.new("RGB", (960, 608))       # only the map part of the view is kept on disk
    full.paste(Image.open(path).convert("RGB"), VIEW[:2])
    return full


def lodge_tile(walker, frame):
    """Buildings hide the lodge's edges, so compare with saved views of known tiles and keep the best match."""
    offsets = [(i, j) for i in range(-9, 10) for j in range(-9, 10)]
    now, found = bright(frame), []
    for path, tile in LODGE_VIEWS:
        k, agreement = walker.shift(lodge_view(path), now, offsets)
        found.append((float(agreement), (tile[0] + k[0], tile[1] + k[1])))
    found.sort(reverse=True)
    if found[0][0] >= .72:
        return found[0][1], round(found[0][0], 3)
    return sure(scores(frame), .76, .06), round(found[0][0], 3)      # the lodge's outline, when enough is in view


def misplaced(pos, area):
    """The name the game shows cannot belong to this tile, nor to any tile within three of it."""
    if coast.here(area):
        return coast.misplaced(pos, area)
    near = {world.area((pos[0] + i, pos[1] + j)) == "Azul" for i in range(-3, 4) for j in range(-3, 4)}
    return near == {area != LODGE}


def locate(walker, frame, area):
    """The tile from the picture alone, without trusting where we thought we were."""
    if coast.here(area):
        return coast.locate(frame, sure)
    return lodge_tile(walker, frame)[0] if area == LODGE else sure(scores(frame))


def elsewhere(frame, area, pos):
    """Outside the lodge the outline is distinct: another tile fits it far better than the one we believe in."""
    if area == LODGE or coast.here(area):
        return False
    best, near = scores(frame), scores(frame, pos, 2)
    return bool(best and best[0][0] >= .85 and best[0][0] - (near[0][0] if near else 0) >= .08)


def after_step(walker, frame, area, pos, options):
    """Where a step ended that the scrolling could not confirm: (tile, whether that is certain)."""
    line = {(pos[0] + i, pos[1] + j) for i, j in options}
    tile = sure(scores(frame, pos, 5), .72, .03)
    if tile:
        return tile, True
    if area == LODGE and (tile := lodge_tile(walker, frame)[0]) in line:
        return tile, True
    rows = scores(frame, pos, 6, only=line)
    if not rows:
        return None, False
    return rows[0][1], len(rows) > 1 and rows[0][0] >= (.15 if coast.here(area) else .60) and rows[0][0] - rows[1][0] >= .05


class Lost(RuntimeError):
    pass


# Sprite colours of a hunted species in daylight, measured in fights and in the walking view.
PREY = {"Carvanha": np.array([(104, 72, 56), (184, 128, 32), (232, 184, 40), (48, 72, 152), (120, 56, 56),
                              (240, 56, 56), (184, 56, 56), (40, 40, 88)], np.int16),
        "Qwilfish": np.array([(88, 136, 200), (72, 88, 168), (56, 72, 96), (192, 176, 80), (136, 168, 232),
                              (104, 80, 48), (224, 216, 112), (208, 80, 96)], np.int16),
        "Chinchou": np.array([(96, 120, 208), (136, 152, 248), (64, 88, 168), (160, 200, 248), (0, 56, 112),
                              (136, 96, 24), (208, 176, 88), (176, 136, 56)], np.int16),
        "Gyarados": np.array([(128, 160, 224), (104, 128, 160), (72, 72, 104), (176, 200, 248), (248, 248, 144),
                              (200, 200, 128), (216, 224, 240), (168, 176, 192)], np.int16),
        "Krabby": np.array([(176, 48, 16), (216, 96, 32), (240, 120, 56), (240, 240, 160), (216, 192, 104),
                            (112, 80, 16), (248, 160, 96), (160, 136, 64)], np.int16),
        # Its brown arms and gold middle. A Starmie, which can be a boss here, shares only the gold.
        "Staryu": np.array([(160, 128, 56), (120, 88, 48), (240, 216, 176), (192, 168, 24), (240, 208, 88),
                            (248, 248, 176), (112, 96, 8), (224, 104, 72)], np.int16),
        "Corphish": np.array([(104, 72, 56), (208, 96, 16), (248, 120, 24), (168, 88, 16), (200, 168, 104),
                              (240, 232, 192), (144, 112, 72)], np.int16),
        # The two teals and the brown of its shell. Wartortle's fur is blue. Of 72 finds by day, at
        # dusk and by night that were looked at on 2026-12-26, every one was a Squirtle.
        "Squirtle": np.array([(144, 208, 200), (96, 168, 152), (72, 112, 104), (176, 232, 184), (208, 128, 64),
                              (184, 104, 8)], np.int16)}
GIRTH = {"Gyarados": (34, 90)}                 # smallest and largest side of its picture, where it is not a usual one
LEEWAY = {"Staryu": 8, "Corphish": 8, "Krabby": 8, "Squirtle": 8}          # how far a color may be off. Evening light is not evened out exactly.
_owed = []                                     # not empty: a fight in the forest is over and the journal has not been read yet
_journal = []                                  # the pages read right after the last fight, until the hunt has looked at them
_short = set()                                 # species still short of their count, on a quest that asks for several


def spot(frame, species):
    """Tile offsets of the hunted species in the walking view, nearest first."""
    from scipy import ndimage
    if species not in PREY:
        return []
    a = np.asarray(bright(frame).convert("RGB"))[:446].astype(np.int16)
    masks = [np.abs(a - c).max(2) <= LEEWAY.get(species, 3) for c in PREY[species]]
    whole = np.logical_or.reduce(masks)
    whole[:25] = whole[378:, :363] = whole[320:, :70] = whole[:90, 845:] = False      # the last one: clock and map name
    labels, _ = ndimage.label(ndimage.binary_dilation(whole, iterations=2))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        pick = labels[sl] == i
        counts = [int((m[sl] & pick).sum()) for m in masks]
        if sum(counts) < 90 or sum(n >= 4 for n in counts) < 5:
            continue
        yy, xx = np.nonzero(whole[sl] & pick)
        least, most = GIRTH.get(species, (14, 44))
        if not (least <= np.ptp(xx) <= most and least <= np.ptp(yy) <= most):
            continue
        x, y = sl[1].start + (int(xx.min()) + int(xx.max())) // 2, sl[0].start + int(yy.max())
        u, v = round((x + 4 - 480) / 64 + (y - 256) / 32), round((x + 4 - 480) / 64 - (y - 256) / 32)
        if u or v:
            out.append((u, v))
    return sorted(out, key=lambda t: abs(t[0]) + abs(t[1]))


# What else roams the reef on the way to a boss. Only used to keep away from them.
ROAMERS = {**{k: v for k, v in PREY.items() if k not in ("Gyarados", "Krabby", "Staryu", "Corphish", "Squirtle")},
           "Tentacool": np.array([(104, 176, 224), (72, 144, 192), (32, 80, 128), (152, 224, 240), (184, 56, 56),
                                  (208, 192, 144), (240, 56, 56), (80, 80, 32)], np.int16),
           "Shellos": np.array([(0, 120, 176), (8, 88, 120), (248, 216, 112), (0, 160, 224), (160, 136, 56),
                                (80, 72, 56), (72, 112, 8), (8, 48, 64)], np.int16),
           "Marill": np.array([(72, 176, 240), (40, 64, 136), (40, 112, 208), (40, 152, 232), (112, 192, 240),
                               (208, 72, 0), (240, 128, 0), (144, 24, 0)], np.int16),
           "Remoraid": np.array(reef.FISH, np.int16)}


@lru_cache(maxsize=1)
def roamer_table():
    """One bit per sprite colour for every colour within a few levels of it, so one lookup reads all species."""
    axis = np.arange(64) * 4 + 2
    table = np.zeros((64, 64, 64), np.uint64)
    for bit, color in enumerate(c for palette in ROAMERS.values() for c in palette):
        r, g, b = (np.abs(axis - int(v)) <= 7 for v in color)
        table[np.ix_(r, g, b)] |= np.uint64(1) << np.uint64(bit)
    return table


def crowd(frame):
    """Tile offsets of every wild creature in the walking view, read in one pass."""
    from scipy import ndimage
    a = np.asarray(bright(frame).convert("RGB"))[:446, :830]
    codes = a >> 2
    bits = roamer_table()[codes[..., 0], codes[..., 1], codes[..., 2]]
    for box in (np.s_[:25], np.s_[378:, :363], np.s_[320:, :70], np.s_[222:254, 462:492]):   # the last one is our own
        bits[box] = 0
    labels, _ = ndimage.label(ndimage.binary_dilation(bits > 0, iterations=1))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        tall, wide = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if not (10 <= wide <= 48 and 10 <= tall <= 48):
            continue
        own = bits[sl][(labels[sl] == i) & (bits[sl] > 0)]
        if len(own) < 60:
            continue
        first = 0
        for palette in ROAMERS.values():
            shown = [int(np.count_nonzero(own >> np.uint64(first + k) & np.uint64(1))) for k in range(len(palette))]
            first += len(palette)
            if sum(n >= 4 for n in shown) >= min(5, len(palette)) and sum(shown) >= 60:
                x, y = (sl[1].start + sl[1].stop) // 2, sl[0].stop - 2
                spot = round((x + 4 - 480) / 64 + (y - 256) / 32), round((x + 4 - 480) / 64 - (y - 256) / 32)
                if spot != (0, 0):
                    out.append(spot)
                break
    return out


def dangers(pos, found, far=2):
    """Extra cost for tiles beside creatures in sight. Groups add up, so the way around one is worth more steps."""
    risks = {}
    for u, v in found:
        for i in range(-far, far + 1):
            for j in range(-far, far + 1):
                away = abs(i) + abs(j)
                if away <= far:
                    tile = pos[0] + u + i, pos[1] + v + j
                    risks[tile] = risks.get(tile, 0) + (14, 9, 4, 2)[away]
    return risks


# These hit hardest in the forest, and a fight with one that no quest asks for only costs the way to the healer.
# Scyther's Wing Attack is strong against both of ours, and he resists Grass: on 2026-12-26 at 19:37 he came with two others,
# and Parasect fell from 50 to 22 before our first turn.
FEARED = ("Heracross", "Vigoroth", "Scyther")
# Its Nuzzle paralyzes. On 2026-12-24 at 03:10 that took effect or PP from several turns of the partner.
WARY = ("Pachirisu", "Chansey")               # one paralyzes, the other sang us to sleep for five turns on 2026-12-24


def feared(frame, target, pos):
    """The strongest ones in sight that the hunt does not need. Also from the sand in front of the forest.

    Every walk through the forest counts, whatever its target. On 2026-12-24 at 03:22 she went to the healer with 46 of 60,
    past a Heracross at one tile, and he caught her."""
    here, hunt = frame.info.get("hud", {}).get("map"), HUNTS.get(target, {}).get("wood")
    if not (coast.wood(here) or pos[0] <= 285 and (hunt or here == coast.BEACH)):
        return []
    import forest_look
    wanted = set(prey(frame, target)) if hunt else ()
    return [spot for spot, name, _ in forest_look.creatures(frame) if name in FEARED + WARY and spot not in wanted]


def mighty(frame, spots):
    """Those of them that keep her from a creature she needs. One that only paralyzes does not."""
    import forest_look
    return [spot for spot in spots if spot not in {s for s, name, _ in forest_look.creatures(frame) if name in WARY}]


def close_by(frame, tiles):
    """The creatures of the forest within this many tiles, whatever they are."""
    import forest_look
    return [spot for spot, *_ in forest_look.creatures(frame) if abs(spot[0]) + abs(spot[1]) <= tiles]


def dread(pos, spots, bold=False):
    """Extra cost around them: four tiles, where dangers() has two. On 2026-12-24 at 00:07 she passed a Heracross at two tiles
    for ten seconds, and it caught her. bold: she got stuck between them, so only the tiles right beside them count."""
    risks = {}
    for u, v in spots:
        for i in range(-5, 6):
            for j in range(-5, 6):
                away = abs(i) + abs(j)
                if away <= (1 if bold else 5):
                    tile = pos[0] + u + i, pos[1] + v + j
                    risks[tile] = risks.get(tile, 0) + (60, 45, 30, 18, 9, 4)[away]
    return risks


def in_passing(pos, found, strong=(), bold=False, hunting=False):
    """Extra cost on every plain walk through the forest: little, and the less the farther away somebody is.

    On 2026-12-24 from 07:07:49 everybody in sight counted, up to 18 tiles away and with five tiles around the strongest. Each
    step brought another way, she turned around for eight minutes, and four fights found her. In 843 looks a fight followed
    within two tiles once in seven times, from farther away once in a hundred. They walk about one tile while she walks four.
    On the patrol it was the same: from 07:28 to 07:30 she gave up six corners and came no nearer to where Cherrim stands.
    hunting: a round has time for a wider way around the strongest.
    """
    risks = {}
    for u, v in found:
        gap = abs(u) + abs(v)
        if gap > (2 if bold else 8):
            continue
        costs = ((40, 30, 20, 10) if hunting else (28, 20, 12)) if (u, v) in strong else (14, 10, 6)
        far = len(costs) - 1
        for i in range(-far, far + 1):
            for j in range(-far + abs(i), far + 1 - abs(i)):
                tile = pos[0] + u + i, pos[1] + v + j
                risks[tile] = risks.get(tile, 0) + costs[abs(i) + abs(j)] * (1 - .12 * gap)
    return risks


class Pair:
    """A Scyther and a Heracross close together: a wide way around both, on every walk through the forest.

    In 9 fights against both up to 2026-12-30 ours lost 56 of their 120 health on average and one fell in 4 of them. Against
    one of the two it was about 24, against others 5. On 2026-12-30 at 11:53:19 the plain way led past the Heracross at one
    tile. A way 28 steps longer stayed eight tiles from both."""
    COSTS, TOGETHER, SIGHT, SECONDS = (60, 60, 50, 40, 30, 20, 10), 9, 16, 90

    def __init__(self):
        self.known, self.since = {"Scyther": Wary(), "Heracross": Wary()}, None

    def __call__(self, pos, spots, goal, now):
        """{tile: extra cost}. spots: [(offset, name)] of those to stay away from. Empty after a while, so no walk turns forever."""
        seen = {name: [(pos[0] + u, pos[1] + v) for u, v in wary(pos, [s for s, n in spots if n == name], now, coast.in_view, 40)]
                for name, wary in self.known.items()}
        gap = lambda a, b: abs(a[0] - b[0]) + abs(a[1] - b[1])
        both = {t for a in seen["Scyther"] for b in seen["Heracross"] if gap(a, b) <= self.TOGETHER for t in (a, b)}
        # Already between them, or one stands where she has to go: then only the usual costs count.
        if not both or min(gap(t, pos) for t in both) > self.SIGHT or min(min(gap(t, pos) - 3, gap(t, goal) - 6) for t in both) < 0:
            return {}
        self.since = now if self.since is None else self.since
        if now - self.since > self.SECONDS:
            return {}
        risks, far = {}, len(self.COSTS) - 1
        for x, y in both:
            for i in range(-far, far + 1):
                for j in range(-far + abs(i), far + 1 - abs(i)):
                    risks[x + i, y + j] = risks.get((x + i, y + j), 0) + self.COSTS[abs(i) + abs(j)]
        return risks


def at_the_lair(target, pos):
    """For a fight at the place of a quest's two bosses: who an opponent without a name can only be."""
    pair = HUNTS.get(target, {}).get("pair")
    near = pair and pos and abs(pos[0] - coast.WOOD_BOSS[0]) + abs(pos[1] - coast.WOOD_BOSS[1]) <= 9
    return {"expected": pair} if near else {}


def boss_ground():
    """Extra cost on every tile within 25 of Vileplume. She came as near as 17 on 2026-12-24 at 07:10:13, on the way home."""
    x, y = coast.WOOD_BOSS
    return {(x + i, y + j): 40 + 25 - abs(i) - abs(j) for i in range(-25, 26) for j in range(-25 + abs(i), 26 - abs(i))}


@lru_cache(maxsize=None)
def crowded_ground():
    """Extra cost on the walk to the forest's bosses where many creatures were seen: ten times how many stand within three tiles.

    From 2293 looks. No way leads around them, but this one meets a quarter fewer, for six to ten more steps. On 2026-12-27 two
    fights on the first half of the way took so much of Roselia's health that she had to turn back."""
    made = json.loads(Path(__file__).with_name("world-forest-crowd.json").read_text(encoding="utf-8"))
    x, y = made["at"]
    return {(x + i, y + j): cost for j, row in enumerate(made["rows"]) for i, cost in enumerate(row)}


def others(frame, wanted):
    """The usual creatures of the beach in sight, without the hunted ones."""
    apart = 0 if coast.wood(frame.info.get("hud", {}).get("map")) else 1      # in the forest a neighbor may be the wrong kind
    return [c for c in coast.crowd(frame) if all(abs(c[0] - u) + abs(c[1] - v) > apart for u, v in wanted)]


# When each hunted kind was last in sight. The beach holds only so many creatures: on 2026-12-23 she went around all of
# them for nine minutes, nobody was beaten, and no new Corphish appeared.
_sighted = {}
SCARCE = 70                                    # about one round of the patrol


def outmatched():
    """Whether the usual ones of the cave, level 8 to 20, are no danger. On 2026-12-27 she stepped away from them six times in
    two minutes at level 51 and came no nearer to her goal. A fight there cost at most 6 of 60 health."""
    return (level() or 0) >= 35 and len(_gauges) == 2 and min(_gauges) >= TIRED


def scarce(species, wanted, now):
    """True when the hunted kind has been out of sight so long that room has to be made for new ones."""
    since, last = _sighted.get(species, (now, now))
    if wanted or now - last > 30:                # a new hunt, or back from the healer
        since = now
    _sighted[species] = since, now
    return now - since > SCARCE


def in_sight(frame, pos):
    """Every creature in sight by kind, on map tiles, and how many have no name. Shows later where a kind lives."""
    import forest_look
    kinds, unnamed = {}, 0
    there = coast.mountain(frame.info.get("hud", {}).get("map"))
    for (u, v), name, *_ in mountain.creatures(frame) if there else forest_look.creatures(frame):
        if name:
            kinds.setdefault(name, []).append((pos[0] + u, pos[1] + v))
        else:
            unnamed += 1
    return dict(kinds=kinds, unnamed=unnamed)


def corners(job):
    """The patrol's corners. With forest_entrance_only in the settings file it stays where every Scyther was seen so far."""
    return job["gate"] if "gate" in job and setting("forest_entrance_only") else job["patrol"]


_taken = Counter()                             # corners of a patrol, by how often in a row somebody stood there


_shut = {}                                     # tiles of those who kept her from a corner, and until when that counts


def named(frame, pos, spots):
    """Whoever stands there, with tile and name, for the log."""
    import forest_look
    names = {spot: name for spot, name, _ in forest_look.creatures(frame)} if spots else {}
    return [[names.get((u, v)), pos[0] + u, pos[1] + v] for u, v in spots]


def shut_off(pos, tile, now):
    """Whether the way to this corner leads past those who kept her from the last one.

    On 2026-12-24 at 10:33:53 she gave up (248, -64) because of a Vigoroth. The next corner, (243, -64), lay behind him too, and
    she walked back and forth for another 40 seconds until two Heracross caught her."""
    for t in [t for t, end in _shut.items() if end <= now]:
        del _shut[t]
    way = _shut and pos and wr.route(pos, tile, 1, verified_origin=True)
    return bool(way) and any(abs(x - a) + abs(y - b) <= 3 for x, y in way[1:] for a, b in _shut)


def bar_way(pos, goal, spots, now):
    """Remember those between her and the corner. Whoever stands behind her has nothing to do with it."""
    way = wr.route(pos, goal, 1, verified_origin=True) or ()
    for u, v in spots:
        x, y = pos[0] + u, pos[1] + v
        if any(abs(x - a) + abs(y - b) <= 5 for a, b in way[1:]):
            _shut[x, y] = now + 45


def corner(job, tile):
    """The corner itself, or another place a little farther in when it was taken twice in a row. The time after it is tried again.

    On 2026-12-24 from 03:01 to 03:03 a Heracross stood at (266, -44) five times out of five, and she turned around each time."""
    if _taken[tile] < 2 or not job.get("spare"):
        return tile
    _taken[tile] = 1
    job["spare"].append(job["spare"].pop(0))
    return job["spare"][-1]


def chase(pos, wanted, risks, shut=(), far=18, fear=None):
    """The way to the hunted creature that costs least: steps, and what stands beside the way. None without one.

    Half of the first fights for Corphish on 2026-12-23 were with others that stood near the straight way.
    fear: what surrounds the strongest ones of the forest. Only they keep her from a creature she needs there.
    """
    slack = 27 if fear is None else 90
    best = None
    for u, v in wanted:
        tile = pos[0] + u, pos[1] + v
        # Between two tiles a walking creature can be named on one nobody can enter. Then the one beside it will do.
        way = wr.route(pos, tile, 0 if wr.state(tile) in (1, 4) else 1, blocked=shut, verified_origin=True, risks=risks or None)
        if not way or not 2 <= len(way) <= far:
            continue
        if fear and any(fear.get(step, 0) >= 18 for step in way[2:]):
            continue
        cost = len(way) + sum(risks.get(step, 0) for step in way[1:])
        # Beside another creature both join the fight: go to one that stands alone, or look further.
        if cost <= len(way) + slack and (best is None or cost < best[0]):
            best = cost, way
    return best and best[1]


def step_aside(pos, found, shut=(), risks=None):
    """A short way to a tile farther from every creature in sight, or None.

    They walk toward us, one tile at a time and slower than we do. Standing still let them catch up.
    """
    spots = [(pos[0] + u, pos[1] + v) for u, v in found if abs(u) + abs(v) <= 8]
    if not spots:
        return None

    def gap(tile):
        return min(abs(tile[0] - x) + abs(tile[1] - y) for x, y in spots)

    best = None
    for u in range(-4, 5):
        for v in range(-4, 5):
            tile = pos[0] + u, pos[1] + v
            if not 2 <= abs(u) + abs(v) <= 4 or wr.state(tile) != 1 or gap(tile) <= gap(pos):
                continue
            way = wr.route(pos, tile, 0, blocked=shut, verified_origin=True, radius=6, risks=risks)
            if not way or len(way) > 6 or min(map(gap, way[1:])) < min(gap(pos), 2):
                continue
            score = min(gap(tile), 6), -len(way)
            if best is None or score > best[0]:
                best = score, way
    return best and best[1]


def chosen(name):
    """What knowledge/play-settings.json says about this, or None. It is read anew each time, so it can change during a run."""
    try:
        file = Path(os.environ["LOCALAPPDATA"]) / "PokemonZFastRun" / "knowledge" / "play-settings.json"
        return json.loads(file.read_text(encoding="utf-8-sig")).get(name)
    except (KeyError, OSError, ValueError, AttributeError):
        return None


def setting(name):
    """A switch the player can flip while the client runs, for example {"scyther_now": true}."""
    return chosen(name) is True


def bosses_wanted():
    """Whether the player switched on quests against a boss."""
    return os.environ.get("PZ_BOSS_QUESTS") == "1" or setting("boss_quests")


def prey(frame, target):
    """Tiles of every species the open hunt still needs, nearest first."""
    names = HUNTS[target].get("species", (target,))
    if HUNTS[target].get("mountain"):
        # She took on Kangaskhan, Munchlax and Donphan for nothing on 2026-12-31, while a Larvitar stood ten tiles away.
        return mountain.prey(frame, _short.intersection(names) or names)
    if HUNTS[target].get("cave"):
        import cave_look
        if HUNTS[target].get("boss"):
            return []                              # coast.lair finds him
        return cave_look.kind(frame, _short.intersection(names) or names)
    if HUNTS[target].get("wood"):
        # The one she touches is in the fight, the game picks the others: at 19:04 on 2026-12-23 a Scyther came along that was
        # nowhere in sight, and at 19:45 two of three beside her stayed out. So the kind counts and not who stands near.
        import forest_look
        still = _short.intersection(names) or set(names)
        if "Heracross" in still and not setting("scyther_now"):
            still = still - {"Scyther"}                # our Grass moves do a quarter against it
        seen = forest_look.creatures(frame)
        found = [spot for spot, name, _ in seen if name in still]
        if HUNTS[target].get("training"):          # nobody has to be beaten here: rather one with little company
            found = [a for a in found if sum(abs(a[0] - b[0]) + abs(a[1] - b[1]) <= 2 for b, *_ in seen) <= 2] or found
        return found
    return sorted((t for k in names if k in _short or not _short.intersection(names) for t in spot(frame, k)),
                  key=lambda t: abs(t[0]) + abs(t[1]))


def near_home(target, pos, wanted):
    """Without those who stand farther west or east than this hunt goes."""
    west, east = HUNTS[target].get("limits", (float("-inf"), float("inf")))
    return [c for c in wanted if west <= pos[0] + c[0] <= east]


def quarry(frame, target, pos, tile):
    """Which of the species still needed stands nearest to the end of this walk."""
    import forest_look
    wanted = set(prey(frame, target))
    near = [(abs(pos[0] + spot[0] - tile[0]) + abs(pos[1] + spot[1] - tile[1]), name)
            for spot, name, _ in forest_look.creatures(frame) if spot in wanted]
    return min(near)[1] if near else None


def _store():
    folder = os.environ.get("PZ_RUN_DIRECTORY")
    return Path(folder) / "health.json" if folder else None


def _saved():
    try:
        return [int(v) for v in json.loads(_store().read_text(encoding="utf8"))][:2]
    except (AttributeError, OSError, ValueError, TypeError):
        return []


_gauges = _saved()                             # our health bars (0 to 60) as last seen, kept across restarts


_first = [0]                                   # which of them is the player's own


def keep(bars):
    _gauges[:] = bars
    try:
        if _store():
            _store().write_text(json.dumps(_gauges), encoding="utf8")
    except OSError:
        pass


TIRED = 36                                     # of 60: back to the healer during a search among far weaker ones
HURT = 45                                      # of 60. Entering a fight below this has cost the partner


def meet_boss(game, name, before):
    """A boss gives itself away only in the fight log. Keep how it looked on the map and in its fight, once per boss."""
    game.event("boss met", name=name)
    try:
        import fast_io
        folder = getattr(game, "directory", None)
        if folder is None:
            return
        for part, picture in (("map", before), ("fight", fast_io._raw_snap())):
            file = folder / f"boss-{name.lower()}-{part}.png"
            if picture is None or file.exists():
                continue
            picture = picture.convert("RGB")
            for box in ((0, 0, 960, 20), (0, 382, 362, 608)):          # names and chat stay out of it
                picture.paste((0, 0, 0), box)
            picture.save(file)
    except (OSError, RuntimeError, ValueError) as e:
        game.event("boss picture not saved", reason=str(e))


_well = [None]                                 # when the healer last healed both, until the next fight


def unsure():
    """Nothing is known about our health: a fresh start, and no healer since.

    On 2026-12-29 at 03:28:45 a pause of one second came right after the healer. She went back to him with full health."""
    return not _gauges and (_well[0] is None or time.monotonic() - _well[0] > 900)


_boss = {"won": set(), "lost": {}}             # quest bosses met by this runner


def watching(game, before=None):
    bosses = set()
    _well[0] = None

    def emit(kind, /, *args, **fields):          # an event may have a field called kind: 2026-12-24 03:32:42
        if kind == "turn":
            for name in re.findall(r"\bBoss ([A-Z][A-Za-z]+)", " ".join(fields.get("log") or ())):
                if name not in bosses:
                    bosses.add(name)
                    meet_boss(game, name, before)
        if kind == "turn":
            fell_ill(fields.get("log") or ())
        if kind == "turn" and fields.get("hp"):
            keep(fields["hp"])
            _first[0] = 1 if fields.get("own") == 1 and len(fields["hp"]) == 2 else 0
        elif kind == "own battler fainted" and fields.get("who") == "partner":
            keep(_gauges[:1])
        elif kind == "scene" and fields.get("mode") == "field" and _gauges and fields.get("health") is not None:
            shown = fields.get("hp") or []
            # The bars of the last picture count what the opponents did after our last turn. One that is fading out does not.
            now = list(shown) if len(shown) == len(_gauges) else list(_gauges)
            now[_first[0] if _first[0] < len(now) else 0] = round(60 * fields["health"])       # hers at the end of the fight
            keep(now)
        if kind == "scene" and fields.get("mode") == "field":
            emit.result = fields.get("result")
        return game.event(kind, *args, **fields)
    emit.bosses, emit.result = bosses, None
    return emit


WORN = 24                                      # the limit far from the healer, where turning back costs a dozen fights


_ill = {"me": False, "ally": False, "healed": False}      # who has a lasting status, and whether the healer was asked since
_bare = [0]                                    # pictures in a row without her bubble
ILL = re.compile(r"^(Ally |Wild |Boss )?.*?\bis (?:affected by the paralysis|hurt by the (?:deadly )?poison)", re.I)


def fell_ill(lines):
    """Read from the fight's own messages who has a paralysis or a poison. It lasts after the fight and costs turns in the next."""
    for line in lines:
        found = ILL.match(line)
        if found and (found[1] or "").strip() not in ("Wild", "Boss"):
            _ill.update({"ally" if found[1] else "me": True, "healed": False})


def ailing(frame):
    """Whether her own bubble shows on the map. Without one in many pictures, whatever the fight said about her is over."""
    import own_sign
    _bare[0] = 0 if own_sign.shown(frame) else _bare[0] + 1
    if not _bare[0]:
        _ill["me"] = True
    elif _bare[0] >= 8:
        _ill["me"] = False


def weak(limit=HURT):
    """The partner fainted in the last fight, or one of ours ended it hurt or, not far from the healer, with a lasting status."""
    if limit > WORN and (_ill["me"] or _ill["ally"]) and not _ill["healed"]:
        return True
    return bool(_gauges) and (len(_gauges) < 2 or min(_gauges) < limit)


class Pacing:
    """Notices steps back and forth between the same few tiles, whatever the cause.

    On 2026-12-23 from 17:26 on a piece of wall looked like a creature from one tile and not from the next. The way around it
    and the straight way led in opposite directions, 195 times each. First ignore whoever is in sight, then give up this goal.
    """
    STEPS = 8

    def __init__(self):
        self.tiles, self.times, self.bold = [], 0, 0

    def step(self, tile):
        self.tiles = [*self.tiles, tile][-self.STEPS:]
        if len(self.tiles) == self.STEPS and len(set(self.tiles)) >= 6:
            self.times = 0

    def noticed(self, now):
        if len(self.tiles) < self.STEPS or len(set(self.tiles)) > 3:
            return False
        self.tiles, self.times, self.bold = [], self.times + 1, now + 25
        return True


class Trail:
    """The tiles she has just walked, on the way through the forest. Going back over them costs extra.

    On 2026-12-27 from 03:36:29 the best way changed with every step of the creatures: she turned around six times in half a
    minute, and Scyther and Chansey, slower than she is, caught up."""
    COST, LASTS = 20, 20                           # for each tile, and seconds

    def __init__(self):
        self.tiles = {}

    def step(self, origin, pos, now):
        d = (pos[0] > origin[0]) - (pos[0] < origin[0]), (pos[1] > origin[1]) - (pos[1] < origin[1])
        if all(d):
            return
        while origin != pos:
            self.tiles[origin] = now
            origin = origin[0] + d[0], origin[1] + d[1]

    def costs(self, now):
        self.tiles = {tile: at for tile, at in self.tiles.items() if now - at < self.LASTS}
        return dict.fromkeys(self.tiles, self.COST)


class Headway:
    """Notices that one of the strongest keeps her from a corner of the patrol.

    On 2026-12-24 from 04:51:04 two Heracross stood between her and the next corner. The way around led left, then right again,
    for 45 seconds between twelve tiles, too many for Pacing, until one of them reached her.
    """
    WALKS = 10                # about 20 seconds. Giving up costs only this corner

    def __init__(self):
        self.nearest, self.walks = None, 0

    def held(self, away, strong):
        """away: steps to the corner. strong: one of them is near. Called once before every walk."""
        if self.nearest is None or away < self.nearest:
            self.nearest, self.walks = away, 0
        elif strong:
            self.walks += 1
        return self.walks >= self.WALKS


class Attached:
    """Notices what keeps the same distance from her while she walks over several tiles: it is part of her, not a creature."""
    TILES = 4

    def __init__(self):
        self.kept = {}

    def __call__(self, pos, offsets):
        self.kept = {spot: self.kept.get(spot, set()) | {tuple(pos)} for spot in offsets}
        return [spot for spot in offsets if len(self.kept[spot]) < self.TILES]


class Wary:
    """Creatures to keep away from, remembered for some seconds: one step must not undo the last because they left the view."""
    def __init__(self):
        self.seen = {}

    def __call__(self, pos, offsets, now, inside=None, lasts=60):
        """inside: for a boss that roams, whether an offset lies in the view. It is remembered until its place is seen empty."""
        if inside:
            self.seen = {t: end for t, end in self.seen.items() if end - now > lasts - 3 or not inside(t[0] - pos[0], t[1] - pos[1])}
        for u, v in offsets:
            tile = pos[0] + u, pos[1] + v
            self.seen = {t: end for t, end in self.seen.items() if abs(t[0] - tile[0]) + abs(t[1] - tile[1]) > 2}
            self.seen[tile] = now + (lasts if inside else 10)
        self.seen = {t: end for t, end in self.seen.items() if end > now}
        return [(x - pos[0], y - pos[1]) for x, y in self.seen]


def roamers(pos, strange):
    """Bosses of the cave that are not beside the place of one that stays there."""
    return [(u, v) for u, v in strange if all(abs(pos[0] + u - x) + abs(pos[1] + v - y) > 4 for x, y in coast.CAVE_DANGERS)]


class Approach:
    """One of the strongest stands close to the last steps to the boss of the forest: wait at a distance until it has moved off.

    On 2026-12-27 at 03:10 two Scyther stood within four tiles of Vileplume. She walked up all the same, and a Scyther with
    three others caught her five steps before him."""
    LIMIT, NEAR, FAR = 120, 7, 16                   # seconds of one walk, and the steps to the boss between which she waits
    FRESH, LAST = 55, 15                            # of 60 health, and steps really left to him, for the end of the walk
    PATIENCE = 8                                    # seconds, when both of ours are fit enough for a fight on the way
    SWIFT, SIGHT, BEFORE = 90, 14, 28               # seconds, tiles between her and a Scyther, steps to the boss

    def __init__(self):
        self.spent, self.last, self.told = 0., None, False
        self.known, self.through = Wary(), False
        self.scyther = Wary()

    def on_the_way(self, path, swift, pos, goal, now):
        """A Scyther ahead: wait where it is first seen, also when both of ours are fit.

        On 2026-12-28 at 20:11:13 one stood on the way, 13 tiles off and in full view. She walked up to four tiles from it, waited
        three seconds, went through when it had moved, and it came back with another one. Of the partner 1 of 60 was left."""
        swift = self.scyther(pos, list(swift), now, coast.in_view, 15)
        away = abs(pos[0] - goal[0]) + abs(pos[1] - goal[1])
        return (self.spent < self.SWIFT and self.NEAR <= away <= self.BEFORE
                and any(abs(u) + abs(v) <= self.SIGHT and min(gap_to(t, [(u, v)], pos) for t in (*path[1:], goal)) <= 4 for u, v in swift))

    def __call__(self, path, strong, pos, goal, now, fit=False, swift=(), steps=None):
        """Whether to wait now. path: the way she would take. strong: offsets of the strongest in sight. fit: go through soon.

        On 2026-12-27 at 20:16 she stepped back to 18 tiles from the boss, took the way for free, and came again, four times in
        fifteen seconds. The Scyther stayed where they were, and the way around them led into three fights."""
        strong = self.known(pos, list(strong), now, coast.in_view, 30)
        if steps is not None and steps <= self.LAST and (strong or swift):
            # On 2026-12-29 one or two Scyther stayed within three tiles of him for 93 seconds. She was five tiles away, twelve
            # steps by the only way, turned back, and a Scyther caught her all the same. steps: only when both are fresh.
            self.through, self.last = True, None
            return False
        if self.on_the_way(path, swift, pos, goal, now):
            self.spent += min(5, now - self.last) if self.last is not None else 0
            self.last = now
            return True
        away = abs(pos[0] - goal[0]) + abs(pos[1] - goal[1])
        near = [c for c in strong if min(gap_to(t, [c], pos) for t in (*path[1:], goal)) <= 4]
        far = self.FAR + (8 if self.last is not None else 0)        # the step back while waiting ends no wait
        if self.through or not self.NEAR <= away <= far or not near:
            self.last = None
            return False
        self.spent += min(5, now - self.last) if self.last is not None else 0
        self.last = now
        if fit and (len(near) == 1 or self.spent >= self.PATIENCE):
            self.through, self.last = True, None
            return False
        return self.spent < self.LIMIT


def last_steps(pos):
    """How many steps are left to the boss of the forest by the plain way, when both of ours are fresh, or None."""
    if len(_gauges) != 2 and _well[0] is None or _gauges and min(_gauges) < Approach.FRESH:
        return None
    if abs(pos[0] - coast.WOOD_BOSS[0]) + abs(pos[1] - coast.WOOD_BOSS[1]) > Approach.LAST:
        return None
    way = wr.route(pos, coast.WOOD_BOSS, 1, verified_origin=True)
    return len(way) if way else None


class Standoff:
    """A boss that roams stands in the only way: wait at a distance until it has moved on.

    On 2026-12-27 from 01:04 Magnezone walked about the one junction that leads out of the west of the cave. Steelix and
    Aggron keep to their places, and the routes lead around those.
    On 2026-12-27 in the evening he stood at (343, 187) for the whole three minutes. The way south turns off four tiles before
    him, and all the corners not searched yet lie there. A boss four tiles away has caught her before, so that near she only
    goes after waiting a while, and then without a stop. At 21:19 he came two tiles towards her while she walked up to the
    turn, and she was four tiles from him when she stopped. So she starts out only with more room, and with less the longer
    she has waited."""
    LIMIT = 180               # seconds of one walk
    ROOM = (0, 7), (25, 6), (50, 5), (75, 4)      # after so many seconds of waiting she walks past him at so many tiles

    def __init__(self):
        self.spent, self.last, self.told = 0., None, False

    def __call__(self, path, strange, pos, now):
        """Whether to wait now. path: the way she would take."""
        roaming = roamers(pos, strange)
        if not roaming or min(gap_to(t, roaming, pos) for t in path[1:17]) >= min(room for after, room in self.ROOM if self.spent >= after):
            self.last = None
            return False
        self.spent += min(5, now - self.last) if self.last is not None else 0
        self.last = now
        return self.spent < self.LIMIT


_wary = Wary()                                 # for all walks: a patrol is a new walk at every corner, and she forgot a boss there
REFUGES = (345, -49), (362, -50), (367, -57), (376, -56), (384, -52), (386, -57)
CAVE_REFUGES = (403, 197), (381, 199), (372, 181), (387, 161), (370, 159), (353, 186), (335, 167), (338, 203), (350, 228), (405, 232)


def gap_to(tile, strange, pos):
    """Tiles between this one and the nearest of these creatures (offsets from pos)."""
    return min((abs(tile[0] - pos[0] - u) + abs(tile[1] - pos[1] - v) for u, v in strange), default=99)


def leave(pos, strange, shut=()):
    """A way to a part of the beach at least 10 tiles from a boss that comes no closer to it on the way, or None."""
    risks, best = coast_berth(pos, strange), None
    for tile in CAVE_REFUGES if pos[1] > 100 else REFUGES:         # the cave lies south of everything else
        if gap_to(tile, strange, pos) < 10:
            continue
        way = wr.route(pos, tile, 1, blocked=set(shut), verified_origin=True, risks=risks)
        if not way or len(way) < 2:
            continue
        score = min(gap_to(t, strange, pos) for t in way[1:9]), -len(way)
        if best is None or score > best[0]:
            best = score, way
    return best and best[1]


def coast_berth(pos, strange):
    import coast
    return coast.wide_berth(pos, strange)


def travel(game, goal=CHAMBER, seconds=1800, near=None, target="Remoraid", until=None):
    """Walk to the hunting chamber (or within `near` tiles of a goal), fighting what interrupts. Returns the tile."""
    reach = near or 1
    import campaign_battle, fast_io, nav, play, talk
    from combat_runtime import CombatRecheck
    walker = nav.Nav("reef-crossing", persist=False)
    track = coast.Track()
    coastal = bool(HUNTS.get(target, {}).get("coast"))
    blocked, tries = {}, {}
    pos = last_view = None
    still = doubt = searches = unlike = 0
    steady = coast.Steady()
    patience = 12
    touching = 0
    pacing, wary, headway, attached, standoff = Pacing(), _wary, Headway(), Attached(), Standoff()
    approach, trail, pair, told_pair = Approach(), Trail(), Pair(), False
    pages = []
    asked = bool(until) and not until(pages)           # a reason to stop that comes up on the way, not one known before
    end = time.monotonic() + seconds

    def field():
        nonlocal last_view
        until = time.monotonic() + 12
        while time.monotonic() < until:
            f = fast_io._raw_snap()
            if play.roster(f):
                raise nav.Battle()
            if campaign_battle.field_is_clear(f) and f.info.get("game_window_active"):
                last_view = f = fair_weather(f)
                return f
            time.sleep(.05)
        raise Lost("The field view did not become ready.")

    while time.monotonic() < end:
        try:
            frame = field()
            area = frame.info["hud"].get("map")
            if area == "Dojo" and pos and world.area(pos) in coast.AREAS and leave_building(game):
                door = min((d for d in wr.DOORS), key=lambda d: abs(d[0] - pos[0]) + abs(d[1] - pos[1]))
                pos, doubt = (door[0], door[1] - 1), 1
                track.forget()
                continue
            if coast.cave(area):
                wr.OPENED.update(wr.CRYSTALS)
            if area not in (LODGE, *WATERS) and not coast.here(area):
                raise Lost(f"Left the reef for {area}.")
            page = talk.dialog()
            if page[1]:
                # After a faint the lodge's healer waits for an Ok. Anything with a real choice is left alone.
                game.event("dialogue on the way", statement=(page[0] or "")[:400], options=list(page[1]))
                speaker = re.match(r"(\w+) says:", page[0] or "")
                if speaker and speaker[1] in [n for n, _ in ((*GIVERS, HEALER) if area == LODGE else (FERRY,))]:
                    converse(game, speaker[1], page)
                    continue
                press = "Ok" if list(page[1]) == ["Ok"] else decline(page[1])
                if not press or not play.press_button(press):
                    raise Lost("A dialogue is open.")
                closing = time.monotonic() + 2.5
                while time.monotonic() < closing and talk.dialog() == page:
                    time.sleep(.1)
                continue
            if pos is None:
                if area == LODGE:
                    pos, first = lodge_tile(walker, frame)
                elif coast.here(area):
                    pos, first = coast.start(frame, sure)
                    if pos is None and (pos := steady.look(first)):
                        game.event("starting tile won several looks", tile=pos, scores=first)
                else:
                    first = scores(frame)
                    pos = sure(first)
                game.event("reef start", area=area, tile=pos, scores=first)
                if pos is None:
                    # Never walk from a doubtful tile. Rain, creatures or a view that still glides look different soon.
                    searches += 1
                    if searches >= 8:
                        raise Lost("Could not find the starting tile.")
                    time.sleep(.6)
                    continue
                searches = 0
            if doubt or misplaced(pos, area) or elsewhere(frame, area, pos):
                # A wrong position turns every wall into a maze: settle it from the picture before walking on.
                tile = locate(walker, frame, area)
                if tile:
                    if tile != pos:
                        game.event("reef position found again", before=pos, tile=tile, area=area)
                        blocked, tries = {}, {}
                    pos, doubt = tile, 0
                elif misplaced(pos, area) or doubt > 4:
                    doubt += 1
                    if doubt > 9:
                        raise Lost("Lost track of the position.")
                    time.sleep(.4)
                    continue
            seen = coast.nearby(frame, pos) if coast.here(area) else sure(scores(frame, pos, 2), .72, .05)
            if seen and seen != pos:
                game.event("reef position corrected", before=pos, tile=seen)
                pos = seen
                track.forget()
            elif coast.here(area) and (agreed := track.look(frame, pos)) != pos:
                game.event("reef position corrected", before=pos, tile=agreed, method="several pictures")
                pos, blocked, tries = agreed, {}, {}
            if coast.here(area):
                unlike = 0 if seen or not coast.doubtful(frame, pos) else unlike + 1
                if unlike == 1:
                    time.sleep(.3)            # a view that still glides: look once more
                    continue
                if unlike:
                    # The picture does not show the ground around this tile. Look over the whole map, and do not walk.
                    if tile := locate(walker, frame, area):
                        game.event("reef position found again", before=pos, tile=tile, area=area, method="unlike")
                        pos, unlike, blocked, tries = tile, 0, {}, {}
                        track.forget()
                    elif unlike >= 9:
                        raise Lost("Lost track of the position.")
                    else:
                        if unlike == 2:
                            game.event("reef position doubtful", tile=pos, scores=scores(frame, pos, 3))
                        time.sleep(.6)
                    continue
            game.path.pos, game.path.scene = pos, area
            if coast.here(area):
                coast.keep(pos)
            if asked and (area in WATERS or coast.here(area)) and until(pages):
                game.event("walk ended as asked", tile=pos, goal=goal)
                return pos
            hunted = None
            risks = {}
            now = time.monotonic()
            stay_off = feared(frame, target, pos) if coastal and coast.here(area) else []
            if pacing.noticed(now):
                game.event("walking back and forth", tile=pos, goal=goal, times=pacing.times, creatures=named(frame, pos, stay_off[:4]))
                if HUNTS.get(target, {}).get("boss") and until and coast.wood(area):
                    pacing.times = 1          # on the way to a boss there is no other corner to go to
                elif pacing.times > 1:
                    if until and coastal:
                        bar_way(pos, goal, stay_off, now)
                        return pos                    # on patrol: go on to the next corner
                    raise Lost("Walked back and forth between the same tiles.")
            bold = now < pacing.bold
            ailing(frame)
            fear = dread(pos, stay_off, bold)
            if bold and HUNTS.get(target, {}).get("boss"):
                fear = {tile: cost // 10 for tile, cost in fear.items()}       # rather a fight on the way than no way
            wood = coast.wood(area)
            if coast.mountain(area) and mountain.within(pos):
                game.event("creatures in sight", tile=pos, **in_sight(frame, pos))
            if coast.wood(area):
                game.event("creatures in sight", tile=pos, **in_sight(frame, pos))
                if until and _owed and not weak(limit_of(target)) and not close_by(frame, 6):
                    # On 2026-12-24 at 03:22:10 it was read right after a fight with others near, and they came closer.
                    _owed.clear()
                    pages = game.read()
                    _journal[:] = [pages]
                    title, count, total = progress(target and about(pages, target) or pages)
                    game.event("quest progress", quest=title, progress=count, total=total, area=area)
                    if until(pages):
                        return pos
                    continue
            bossy = area == coast.BEACH or coast.cave(area)          # where a boss is only known by its size
            strange = attached(pos, coast.bosses(frame, pos)) if bossy else []
            if bold:
                strange = [c for c in strange if abs(c[0]) + abs(c[1]) <= 5]      # that close it counts, whatever it is
            if strange:
                import cave_look
                who = cave_look.boss_names(frame) if coast.cave(area) else {}
                game.event("keeping away from an unknown creature", tile=pos, creatures=strange[:4],
                           names=[who.get(tuple(c)) for c in strange[:4]])
            # The other way round takes up to a hundred steps in the cave. Once he is forgotten she turns back to him.
            strange = strange if bold else wary(pos, strange, now, *((coast.in_view, 180) if coast.cave(area) else ())) if bossy else []
            lair = (hunting_ground(target, area) and (coast.cave(area) or coast.wood(area)) and HUNTS[target].get("boss")
                    and until and not weak(limit_of(target, True)))
            if lair and coast.cave(area) and abs(pos[0] - coast.CAVE_BOSS[0]) + abs(pos[1] - coast.CAVE_BOSS[1]) <= 20:
                strange = []                      # this time he is the one she looks for
            shunned = []
            if coast.wood(area):
                import forest_look
                # A fight takes minutes. On 2026-12-27 at 04:57:36 she had forgotten Venusaur after one, and went home close by.
                shunned = wary(pos, forest_look.bosses(frame), now, coast.in_view, 300)
                if shunned:
                    game.event("keeping away from a boss", tile=pos, creatures=shunned[:4])
            flight = None
            if strange and until and coastal:
                near_by = [c for c in strange if not coast.cave(area) or c not in roamers(pos, strange)]     # those: Standoff
                if gap_to(pos, near_by, pos) <= 7:
                    flight = leave(pos, strange, {e for e, t in blocked.items() if t > now})
                    if flight:
                        game.event("leaving a boss behind", tile=pos, to=flight[-1], creatures=strange[:4])
                elif near == 1 and gap_to(goal, strange, pos) <= 8:
                    game.event("reef goal reached", tile=pos, goal=goal, occupied=True)
                    _taken[goal] += 1
                    return pos
            if strange:
                risks = coast.wide_berth(pos, strange)
            if coast.wood(area):
                risks = {**(({} if approach.through else crowded_ground()) if lair else boss_ground())}
                for tile, cost in coast.wide_berth(pos, shunned, 13).items():
                    risks[tile] = risks.get(tile, 0) + cost
            if hunting_ground(target, area) and not bold and not weak(limit_of(target, HUNTS[target].get("boss"))):
                now = time.monotonic()
                shut = {e for e, t in blocked.items() if t > now}
                if lair:
                    # Routes keep off a boss's own tile: walk up to him and step onto it.
                    if tile := coast.lair(frame, pos):
                        around = in_passing(pos, [c for c in close_by(frame, 8) if (pos[0] + c[0], pos[1] + c[1]) != tile],
                                            set(mighty(frame, stay_off)), approach.through, True) if wood else None
                        way = wr.route(pos, tile, 1, blocked=shut, verified_origin=True, risks=around)
                        hunted = [*way, tile] if way and len(way) <= 24 and way[-1] != tile else way
                    elif pos == coast.WOOD_BOSS:
                        hunted = [pos, (pos[0], pos[1] - 1)]      # no route begins on a boss's own tile
                elif coastal:
                    wanted = still_short(frame, target) if now < _more["until"] and not HUNTS[target].get("cave") else prey(frame, target)
                    wanted = near_home(target, pos, wanted)
                    if HUNTS[target].get("mountain") and not mountain.within(pos):
                        wanted = []                                    # in the corridor there is nobody but Golem
                    if HUNTS[target].get("cave"):
                        wanted = coast.wild(pos, wanted)               # the folk of the camp are nobody to hunt
                    if HUNTS[target].get("search") or HUNTS[target].get("mountain"):
                        keep_look(game, frame, pos)
                        wanted = [c for c in wanted if _mute[pos[0] + c[0], pos[1] + c[1]] < 2]
                    if (0, 0) in wanted and touching < 4 and not strange:
                        # It is on its way through her tile. Touching it starts the fight, so she waits for it.
                        touching += 1
                        time.sleep(.4)
                        continue
                    if touching >= 4 and HUNTS[target].get("mountain"):
                        _mute[pos] += 2               # she stood in the middle of it, and nothing happened: not a creature
                    touching = 0
                    # In the forest she goes straight to it: the game chooses there who joins the fight, not who stands near.
                    # One that only paralyzes is no reason for a long way around either.
                    strong = dread(pos, mighty(frame, stay_off), bold)
                    for more in (dangers(pos, others(frame, wanted) if wanted and not coast.wood(area) else ()), strong):
                        for tile, cost in more.items():
                            risks[tile] = risks.get(tile, 0) + cost
                    # On the mountain Onix and Donphan beside a wanted one make it dearer, and she still goes there.
                    limits = (26, strong) if coast.wood(area) or coast.mountain(area) else ()
                    rare = [c for c in wanted if c in mountain.wished(frame)] if coast.mountain(area) else ()
                    hunted = rare and chase(pos, rare, risks, shut, *limits) or chase(pos, wanted, risks, shut, *limits)
                    if scarce(target, wanted, now) and not HUNTS[target].get("search") and not HUNTS[target].get("mountain") and not weak(48) and not strange and not coast.wood(area):
                        hunted = chase(pos, coast.wild(pos, coast.crowd(frame)), {}, shut)
                        if hunted:
                            game.event("making room for new ones", target=target, tile=hunted[-1], steps=len(hunted) - 1)
                if hunted and len(hunted) == 2 and (HUNTS[target].get("search") or HUNTS[target].get("mountain")):
                    _mute[hunted[-1]] += 1        # a fight clears it again
                for u, v in () if coastal else prey(frame, target):
                    tile = pos[0] + u, pos[1] + v
                    way = wr.route(pos, tile, 0, blocked=shut, verified_origin=True) if wr.state(tile) in (1, 4) else None
                    if wr.state(tile) == 5 and HUNTS[target].get("boss"):
                        # Routes keep off a boss's own tile. This quest is about him: walk up and step onto it.
                        way = wr.route(pos, tile, 1, blocked=shut, verified_origin=True)
                        way = way and [*way, tile]
                    if risks and way and any(risks.get(t, 0) >= 9 for t in way):
                        continue
                    if way and 2 <= len(way) <= 18 and (hunted is None or len(way) < len(hunted)):
                        hunted = way
                if hunted and (lair or not (coastal and not wanted)):
                    # "target" is the first species of the quest, whoever she is after.
                    game.event("chasing", target=target, tile=hunted[-1], steps=len(hunted) - 1,
                               **({"kind": quarry(frame, target, pos, hunted[-1])} if HUNTS[target].get("wood") else {}))
            if flight:
                hunted = flight
            away = abs(pos[0] - goal[0]) + abs(pos[1] - goal[1])
            if not hunted and (away <= near if near else away <= 3 and area == reef.AREA):
                game.event("reef goal reached", tile=pos, goal=goal)
                _taken.pop(goal, None)
                return pos
            now = time.monotonic()
            blocked = {e: t for e, t in blocked.items() if t > now}
            found = strange
            if not hunted and not bold and area in WATERS and (HUNTS.get(target, {}).get("boss") or weak(WORN)):
                # On the long way to a boss, and on the way home hurt, every fight counts: go around what is in sight.
                found = crowd(frame)
                risks = dangers(pos, found)
            if not hunted and coast.here(area):
                # On 2026-12-23 five of six fights on a plain walk were with somebody in sight 2 to 6 tiles away for
                # seconds. They cost 40 seconds each and none counted for the quest.
                nearby_ = [] if bold or coast.cave(area) and outmatched() else [c for c in coast.wild(pos, coast.crowd(frame)) if c not in strange]
                if (coast.cave(area) or coast.mountain(area) or HUNTS.get(target, {}).get("training")) and hunting_ground(target, area) and not weak(limit_of(target)):
                    nearby_ = [c for c in nearby_ if c not in prey(frame, target)]       # never step away from what she hunts
                found = [*strange, *nearby_, *(c for c in stay_off if c not in nearby_)]
                risks = coast.wide_berth(pos, strange)
                if coast.cave(area) and not lair:
                    for tile, cost in coast.wide_berth((0, 0), coast.CAVE_DANGERS).items():
                        risks[tile] = risks.get(tile, 0) + cost
                if coast.wood(area):
                    risks = {**(({} if approach.through else crowded_ground()) if lair else boss_ground())}
                    for tile, cost in coast.wide_berth(pos, shunned, 13).items():
                        risks[tile] = risks.get(tile, 0) + cost
                    if not bold and not approach.through:
                        import forest_look
                        names = {spot: name for spot, name, _ in forest_look.creatures(frame)}
                        around = pair(pos, [(s, names.get(s)) for s in stay_off], goal, now)
                        for tile, cost in around.items():
                            risks[tile] = risks.get(tile, 0) + cost
                        if around and not told_pair:
                            told_pair = True
                            game.event("keeping away from Scyther and Heracross together", tile=pos,
                                       creatures=named(frame, pos, stay_off[:4]))
                # In the forest she only takes small detours, and does not step aside.
                for more in ((in_passing(pos, {*close_by(frame, 8), *nearby_, *stay_off}, set(mighty(frame, stay_off)), bold or approach.through, bool(until)),) if wood
                             else (dangers(pos, nearby_, 3), fear)) + ((trail.costs(now),) if wood else ()):
                    for tile, cost in more.items():
                        risks[tile] = risks.get(tile, 0) + cost
                if until and coastal and near == 1 and not (wood and HUNTS[target].get("boss")) and (away <= 6 and risks.get(goal, 0) >= 9 or away <= (6 if wood else 16) and fear.get(goal, 0) >= 9):
                    # Somebody stands on this corner of the patrol. From here it is in full view already.
                    game.event("reef goal reached", tile=pos, goal=goal, occupied=True)
                    _taken[goal] += 1
                    return pos
            if until and near == 1 and coast.wood(area) and not hunted and headway.held(
                    away, any(abs(u) + abs(v) <= 6 for u, v in stay_off)):
                if HUNTS.get(target, {}).get("boss"):
                    # 2026-12-27 02:26:48: the walk to Vileplume was given up over a Scyther. An ordinary fight costs less.
                    game.event("going on between the creatures", tile=pos, goal=goal, creatures=named(frame, pos, stay_off[:4]))
                    headway, pacing.bold = Headway(), now + 25
                    continue
                game.event("corner given up", tile=pos, goal=goal, creatures=named(frame, pos, stay_off[:4]))
                bar_way(pos, goal, stay_off, now)
                _taken[goal] += 1
                return pos
            if coast.here(area):              # the position can still be a tile off: pass a door at a distance
                risks = {**coast.doorsteps(pos), **risks}
            path = hunted or wr.route(pos, goal, reach, blocked=set(blocked), verified_origin=True, risks=risks or None)
            if not path or len(path) < 2:
                raise Lost(f"No open route from {pos}.")
            aside = None
            pressing = approach.through
            waits = wood and lair and approach(path, mighty(frame, stay_off), pos, coast.WOOD_BOSS, now,
                                               len(_gauges) == 2 and min(_gauges) >= FIT,
                                               [s for s in stay_off if named(frame, pos, [s])[0][0] == "Scyther"],
                                               last_steps(pos))
            if approach.through and not pressing:
                game.event("going past those who guard the boss", tile=pos, waited=round(approach.spent),
                           creatures=named(frame, pos, stay_off[:4]))
                approach.told, headway = False, Headway()
                continue                          # the way was chosen around them
            if waits:
                if not approach.told:
                    game.event("waiting for a way to the boss", tile=pos, creatures=named(frame, pos, stay_off[:4]))
                approach.told = True
                headway, pacing.tiles, pacing.times = Headway(), [], 0
                close_ = close_by(frame, 4)
                aside = close_ and step_aside(pos, close_, set(blocked))
                if not aside:
                    time.sleep(.7)
                    continue
                path = aside
            elif approach.told and approach.last is not None:
                # At 03:15:25 on 2026-12-27 four Scyther stood there, two of them side by side on the way.
                game.event("the boss is guarded, trying again later", tile=pos, waited=round(approach.spent),
                           creatures=named(frame, pos, stay_off[:4]))
                _boss["guarded"] = True
                return pos
            elif approach.told:
                approach.told = False
                game.event("the way to the boss is free", tile=pos, waited=round(approach.spent))
            past = False                          # on the way past a boss: no step back, that only keeps her near him
            if coast.cave(area) and not hunted and strange:
                if standoff(path, strange, pos, now):
                    if not standoff.told:
                        game.event("waiting for a boss to move on", tile=pos, goal=goal, creatures=strange[:4])
                    standoff.told = True
                    pacing.tiles, pacing.times = [], 0
                    way = gap_to(pos, strange, pos) <= 7 and leave(pos, strange, set(blocked))
                    if not way:
                        time.sleep(1)
                        continue
                    path = way
                    found = []                    # this is the way out already
                elif standoff.last is not None and standoff.spent >= standoff.LIMIT:
                    game.event("the boss did not move on", tile=pos, goal=goal, creatures=strange[:4])
                    if until:
                        return pos                # the other corners first
                    found = []                    # past it, as far away as the way allows
                    patience = 0
                else:
                    past = bool(roamers(pos, strange))
            if any(risks.get(tile, 0) >= 9 for tile in path[1:4]) and patience > 0 and not past and (found or not coastal) and not wood:
                # No way around. Lead them off a few tiles, then look for the way again.
                # The strongest first: a step away from a Krabby must not end beside a Heracross.
                near_ = [c for c in stay_off if abs(c[0]) + abs(c[1]) <= 5]
                aside = near_ and step_aside(pos, near_, set(blocked), risks) or step_aside(pos, found, set(blocked), risks)
                patience -= 2 if aside else 12
                if aside:
                    game.event("stepped away from creatures", tile=pos, to=aside[-1], creatures=found[:6])
                    path = aside
            if not any(risks.get(tile, 0) >= 9 for tile in path[1:4]):
                patience = 12
            close = any(risks.get(tile, 0) for tile in path[1:6])
            door = coast.here(area) and any(abs(pos[0] - x) + abs(pos[1] - y) <= 7 for x, y in wr.DOORS)      # one wrong step leads inside
            # Four steps take no longer than two, so a way out is taken in one go.
            # In the forest whoever walks fast is met by fewer.
            key, n = wr.movement_run(path, 2 if door or standoff.told or (hunted or close and not wood) and not (aside and stay_off) else 4)
            before = bright(frame)
            began = time.monotonic()
            d = STEP[key]
            if coast.here(area):
                coast.keep(pos, (d[0] * n, d[1] * n))
            nav.Nav.move_tiles(key, n, careful=door)
            options = [(d[0] * i, d[1] * i) for i in range(n + 2)]
            last = moved = None
            steady = calm = began
            prior, looked = None, False
            # A walk usually takes 2 s but can take 3. A view that is still gliding matches no tile.
            while time.monotonic() - began < 4:
                after = field()
                k, agreement = walker.shift(before, bright(after), options)
                if agreement < .80 or k != last:
                    steady = time.monotonic()
                age = time.monotonic() - began
                # A shorter walk than asked counts only once the camera rests: it glides past every tile on the way.
                rests = time.monotonic() - steady >= .3
                # Gliding over open sand still agrees by up to .89, at rest by .94 and more. On 2026-12-26 three walks of two
                # tiles counted as one that way, and the step after each took four seconds.
                if agreement >= .80 and k == last and (k == (d[0] * n, d[1] * n) or (k != (0, 0) and age > .6 and rests and agreement >= .92)
                                                       or (age > 1.1 and rests)):
                    moved = k
                    break
                last = k if agreement >= .80 else None
                view = np.asarray(after.convert("L"))[60:318:4, 60:825:4].astype(np.int16)
                if prior is None or (np.abs(view - prior) <= 3).mean() < .95:
                    calm = time.monotonic()
                prior = view
                if coast.here(area) and not looked and age > 1.3 and time.monotonic() - calm >= .3:
                    # Open sand shows little but creatures that walk about, so two pictures of it seldom agree. On 2026-12-24
                    # one step in nine waited the full four seconds for that, and then the map gave the tile at once.
                    looked = True
                    tile, certain = after_step(walker, after, after.info["hud"].get("map"), pos, options)
                    if certain and tile != pos and (tile[0] - pos[0], tile[1] - pos[1]) in options:
                        moved = tile[0] - pos[0], tile[1] - pos[1]
                        game.event("step found on the map", tile=tile, seconds=round(age, 2))
                        break
                time.sleep(.04)
            if moved is None:
                view = field()
                tile, certain = after_step(walker, view, view.info["hud"].get("map"), pos, options)
                game.event("reef step unclear", tile=pos, direction=key, steps=n, scores=scores(view, pos, 5),
                           found=tile, certain=certain)
                doubt = 0 if certain else doubt + 1
                if tile is None:
                    still += 1
                    if still >= 5:
                        raise Lost("Lost track of the position.")
                    pos = None if still >= 3 else pos
                    continue
                moved = (tile[0] - pos[0], tile[1] - pos[1])
            origin, pos = pos, (pos[0] + moved[0], pos[1] + moved[1])
            if moved != (0, 0):
                pacing.step(pos)
                trail.step(origin, pos, time.monotonic())
            game.event("world route batch", source=origin, tile=pos, direction=key, steps=n,
                       seconds=round(time.monotonic() - began, 3), area=area)
            if moved == (0, 0):
                still += 1
                if hunted and len(hunted) == 2 and HUNTS[target].get("boss"):
                    game.event("boss did not start the fight on contact", tile=hunted[-1], standing=pos)
                    r, u = nav.px(hunted[-1][0] - pos[0], hunted[-1][1] - pos[1])
                    fast_io.click(480 + r, 256 + u - 24)
                    time.sleep(1.5)
                tries[origin, key] = tries.get((origin, key), 0) + 1
                blocked[origin, key] = time.monotonic() + 8 * tries[origin, key]
                if tries[origin, key] >= 2:
                    doubt = max(doubt, 1)     # the same wall twice: is this really where we are?
                if still >= 8:
                    raise Lost(f"Blocked on every side at {pos}.")
            else:
                still = 0
        except nav.Battle:
            began = time.monotonic()
            _mute.clear()
            game.event("reef encounter", tile=pos, area="crossing")
            emit = watching(game, last_view)
            for _ in range(8):
                try:
                    f = campaign_battle.fight(emit=emit, target=target, **at_the_lair(target, pos))
                    break
                except CombatRecheck as e:
                    game.event("rechecking combat view", reason=str(e))
            else:
                raise Lost("The fight view stayed unclear.")
            if not f:
                raise Lost("The fight did not return to the field.")
            back = f.info.get("hud", {}).get("map")
            moved = bool(back == LODGE and pos and world.area(pos) != "Azul") or (
                bool(pos) and world.area(pos) in (*coast.AREAS, *coast.CAVE_AREAS, *coast.WOOD_AREAS, *coast.MOUNTAIN_AREAS) and emit.result in ("fainted", "won"))
            fainted = moved and emit.result != "won"        # winning a quest's boss fight also leads back to the lodge
            game.event("battle result", area=back, tile=pos, target=target, confirmed=False,
                       result="fainted" if fainted else "won" if moved else "returned to field",
                       seconds=round(time.monotonic() - began, 3))
            if fainted:
                game.event("reef faint", tile=pos)
                keep([60, 60])                # the respawn heals both
            if moved:
                pos = None
            doubt = 1                         # a fight can end many tiles from where it began
            track.forget()
            # Hurt: be off to the healer first. On 2026-12-23 both lost fights began while the journal was open or just after.
            hurry = bool(until and coastal and not moved and weak(limit_of(target)))
            _more["until"] = 0.               # that was the one more fight
            if coast.wood(back) and not moved:
                _owed[:] = [True]
                hurry = True
            pages = [] if hurry else game.read()
            title, count, total = progress(target and about(pages, target) or pages)
            if hurry:
                game.event("journal left for later", gauges=list(_gauges))
            else:
                _owed.clear()
                _journal[:] = [pages]
                game.event("quest progress", quest=title, progress=count, total=total, area=back)
            for name in emit.bosses:
                if fainted:
                    _boss["lost"][name] = _boss["lost"].get(name, 0) + 1
                else:
                    _boss["won"].add(name)
                game.event("boss fight over", name=name, won=not fainted, losses=_boss["lost"].get(name, 0))
            if moved and until and target in emit.bosses:
                return None                   # the hunt reports, or decides whether to train before the next try
            if until and (back in WATERS or coast.here(back)) and until(pages):
                return pos
    raise Lost("The crossing took too long.")


GIVERS = (("Manaphy", (19, 371)), ("Tentacruel", (26, 379)))
HEALER = ("Happiny", (11, 375))
FERRY = ("Lapras", reef.LAPRAS)               # waits in the Coral Reef, where she brought us. "Now go, Lapras is waiting for you."
# Fixed spawner tiles next to the lodge's east exit, nearest first (world map data). Guide level range 12 to 20.
HUNTS = {"Carvanha": dict(giver=("Manaphy", (19, 371)),
                          patrol=((37, 373), (41, 366), (46, 375), (51, 375), (60, 374), (64, 377), (51, 375))),
         "Qwilfish": dict(giver=("Tentacruel", (26, 379)), species=("Qwilfish", "Chinchou"),
                          patrol=((37, 373), (41, 366), (46, 375), (51, 375), (46, 375), (41, 366))),
         # The world map's own boss tile. It may roam, so the patrol circles it.
         "Gyarados": dict(giver=("Manaphy", (19, 371)), boss=True,
                          patrol=((108, 281), (104, 284), (108, 288), (112, 284))),
         # Level 27 to 29, and the healer is 40 to 60 tiles away, so turn back a little later than at the lodge.
         "Krabby": dict(giver=("Mama Kingler", (381, -66)), coast=True, hurt=48,
                        patrol=((362, -50), (368, -53), (376, -56), (381, -60), (376, -53), (368, -52))),
         "Staryu": dict(giver=("Scared Starmie", (336, -52)), coast=True, hurt=48,
                        patrol=((362, -50), (367, -57), (376, -56), (384, -52), (386, -57), (376, -53))),
         "Corphish": dict(giver=("Mayor Ludicolo", (325, -51)), coast=True, hurt=48,
                          patrol=((362, -50), (367, -57), (376, -56), (384, -52), (386, -57), (376, -53))),
         # Happy Forest, 75 steps from the healer and level 30 to 35. The world map lists 64 spawners for eight kinds. All
         # Scyther of 2026-12-23 were seen by the entrance, in ten visits between 15:07 and 20:37 and in none of the four after
         # 23:00, and she had hardly been elsewhere. So a round begins there and goes on through the south. The boss
         # Vileplume, a close relative of Gloom, stays 50 tiles away.
         "Scyther": dict(giver=("Mayor Ludicolo", (325, -51)), coast=True, wood=True, hurt=57,
                         species=("Scyther", "Heracross", "Gloom"),
                         gate=((266, -44), (268, -52), (274, -48)), spare=[(260, -57), (266, -58)],
                         patrol=((266, -44), (268, -52), (266, -58), (259, -64), (249, -64), (241, -62), (241, -55),
                                 (242, -49), (251, -49), (259, -41)))}
# "Gran Final", the next quest of the same giver in the same forest. The kinds and counts come from the journal.
# From 03:01 to 04:55 on 2026-12-24 there were 142 sightings of Pachirisu, 49 of them in the west (x 232 to 247, y -56 to -41), where
# she looked around 28 times of 665. Cherrim: 80 of 127 around (248, -64) and (256, -64). So the round leads there and back.
HUNTS["Pachirisu"] = dict(HUNTS["Scyther"], species=("Pachirisu", "Cherrim", "Vigoroth"),
                          patrol=((266, -44), (251, -49), (242, -49), (241, -55), (241, -62), (249, -64), (259, -64),
                                  (249, -64), (241, -62), (241, -55), (242, -49), (251, -49)))
# The world map gives the forest one place for a boss, "level 45, Vileplume & Bellossom". Nobody has been there yet (2026-12-27).
for _boss_of_the_wood in ("Vileplume", "Bellossom"):
    HUNTS[_boss_of_the_wood] = dict(giver=("Mayor Ludicolo", (325, -51)), coast=True, wood=True, boss=True, patrol=((219, -24),),
                                    pair=("Vileplume", "Bellossom"))
# "Roadblock", the next quest of the same giver, 2026-12-30: "That Golem is rude!", one Golem. He stands before Gravel Mountain.
HUNTS["Golem"] = dict(giver=("Mayor Ludicolo", (325, -51)), coast=True, mountain=True, boss=True, hurt=57, patrol=(mountain.GOLEM,))
# His next one, 2026-12-31: "I know they're no match for you! Defeat 3 Phanpy, 5 Munchlax 6 Geodudes, 7 Gravelers, and 5
# Kangaskhans." All of them live inside, level 38 to 41.
HUNTS["Phanpy"] = dict(giver=("Mayor Ludicolo", (325, -51)), coast=True, mountain=True, hurt=45,
                       species=("Phanpy", "Munchlax", "Geodude", "Graveler", "Kangaskhan"), patrol=mountain.ROUND)
# "Raging Rocks" from the camp's foreman, 2026-12-24. The kinds of the cave are level 8 to 20, and five of its first
# fourteen fights brought a Magnemite along. The round stays within 25 steps of the healer.
HUNTS["Magnemite"] = dict(giver=("Miner Machoke", (397, 196)), coast=True, cave=True,
                          patrol=((383, 197), (385, 190), (379, 187), (382, 182), (379, 187), (385, 190)))


# "Tempered Fight" from the camp's foreman. The player allowed it on 2026-12-26. The map gives Steelix a chamber of his own in the
# north, level 30, 70 steps from the healer and without any spawner on the way.
HUNTS["Steelix"] = dict(giver=("Miner Machoke", (397, 196)), coast=True, cave=True, boss=True, patrol=((403, 246),))
# "Cave Resources" asks for 7 Diglett, and nobody knows where they live. By 2026-12-26 she had seen a third of the cave. All 63
# spawners there are of one kind, so the search leads past every one of them once.
HUNTS["Diglett"] = dict(giver=("Miner Machoke", (397, 196)), coast=True, cave=True, search=True, hurt=WORN,
                        patrol=((381, 199), (372, 196), (366, 198), (372, 181), (378, 156), (387, 161), (385, 157),
                                (370, 159), (356, 162), (354, 169), (353, 186), (345, 187), (344, 174), (335, 167), (329, 164),
                                (327, 176), (328, 185), (338, 184), (341, 194), (338, 203), (336, 208), (325, 208), (324, 219),
                                (330, 211), (344, 210), (350, 216), (349, 224), (350, 228), (353, 232)))
# Or over Gravel Mountain, see coast.seek_diglett. Whoever stands in the open there is worth a fight: Grass is strong against
# nearly all of them.
SEARCHES = {"cave": dict(HUNTS["Diglett"]),
            "mountain": dict(giver=("Mayor Ludicolo", (325, -51)), coast=True, mountain=True, search=True, hurt=45,
                             round="Diglett on Gravel Mountain", patrol=mountain.ROUND)}
HUNTS["Diglett"], HUNTS["Steelix"] = HUNTS.pop("Diglett"), HUNTS.pop("Steelix")      # the search comes first
_walked = set()                                # corners of the search that were visited
_mute = Counter()                              # tiles where something unnamed stood and no fight began: not a creature


# Plain training there, without a quest: the round of "Gran Final", but not those that hit hardest. Pachirisu paralyzes, but on
# 2026-12-26 one alone brought about twice as much experience a minute as three others together.
HUNTS["Cherrim"] = dict(HUNTS["Pachirisu"], species=("Pachirisu", "Cherrim", "Gloom"), training=True)


def hunting_ground(target, area):
    """True where the hunted kind lives, by the name on the screen."""
    job = HUNTS.get(target)
    if not job:
        return False
    if job.get("cave"):
        return coast.cave(area)
    if job.get("mountain"):
        return coast.mountain(area)
    if job.get("coast"):
        return coast.wood(area) if job.get("wood") else area == coast.BEACH
    return area in WATERS


FIT, PARTNER_FIT = 45, 40                      # of 60. One forest fight takes up to 36 of them from one of ours
_more = {"until": 0., "tried": False}          # the time for one more fight on the way home, and whether it was used


def fair_weather(frame):
    import lighting
    return lighting.fair_weather(frame)


def still_short(frame, species):
    """Where the kinds stand whose count is still open. Hurt, only they are worth a fight, not whoever else she hunts."""
    import forest_look
    kinds = HUNTS[species].get("species", (species,))
    kinds = _short.intersection(kinds) or set(kinds)
    return [spot for spot, name, _ in forest_look.creatures(frame) if name in kinds]


def one_more(frame, species):
    """Before turning home from the forest: a creature the quest needs stands close by, and nobody dangerous beside it.

    On 2026-12-24 at 09:54 she went home with 60 and 42 of 60, past a second Cherrim four tiles away. The way there and back
    takes two minutes. It happens once per trip, and only that fight: the time runs out while it lasts."""
    own = _first[0] if _first[0] < len(_gauges) else 0
    if _more["tried"] or len(_gauges) < 2 or _gauges[own] < FIT or _gauges[1 - own] < PARTNER_FIT:
        return None
    if not HUNTS.get(species, {}).get("wood") or not coast.wood(frame.info.get("hud", {}).get("map")):
        return None
    frame = fair_weather(frame)
    wanted = still_short(frame, species)
    bad = [spot for spot in feared(frame, species, (0, 0)) if spot not in wanted]
    near = [spot for spot in wanted if abs(spot[0]) + abs(spot[1]) <= 5
            and all(abs(spot[0] - u) + abs(spot[1] - v) > 4 and abs(u) + abs(v) > 3 for u, v in bad)]
    if not near:
        return None
    _more.update(until=time.monotonic() + 20, tried=True)
    return min(near, key=lambda spot: abs(spot[0]) + abs(spot[1]))


def limit_of(species, away=False):
    """Below which health (of 60) a hunt turns back to the healer."""
    if time.monotonic() < _more["until"]:
        return PARTNER_FIT
    if away:
        return WORN
    job = HUNTS.get(species, {})
    own = chosen("forest_heal_below") if job.get("wood") else None
    if isinstance(own, (int, float)) and not isinstance(own, bool) and WORN <= own <= 60:
        return own
    return job.get("hurt", HURT)


def leave_building(game):
    """Walk back out of the Dojo, whose entrance lies above its exit. True when we are outside again."""
    import fast_io, nav
    game.event("leaving a building entered by mistake", area="Dojo")
    for _ in range(8):
        nav.Nav.move_tiles("Down", 1)
        time.sleep(1.2)
        area = fast_io._raw_snap().info.get("hud", {}).get("map")
        if area and area != "Dojo":
            return True
    return False


def counts(pages):
    """{"Qwilfish": (2, 5), "Chinchou": (0, 5)} for one journal page that asks for several species, else {}."""
    if not pages or len(pages) != 1:
        return {}
    found = {k: (int(n), int(m)) for k, n, m in
             re.findall(r"^\s*([A-Z][a-z]+)\s+(\d{1,3})\s*/\s*(\d{1,3})\s*$", pages[0] or "", re.M)}
    return found if len(found) > 1 else {}


def about(pages, what):
    """The journal pages that name this creature or thing. Several quests can be open at once (seen 2026-12-23 11:09)."""
    return pages and [p for p in pages if what.lower() in " ".join((p or "").split()).lower()]


def titles(pages):
    return {p.strip().splitlines()[0].strip() for p in pages or () if (p or "").strip()}


def newer(pages, before):
    """The journal pages whose quest was not open before."""
    return [p for p in pages or () if titles([p]) - before]


def progress(pages):
    """(title, count, total) of the single open quest, for example ("Wave Rider", 4, 4). Several counts are added up."""
    if not pages or len(pages) != 1:
        return None, None, None
    text = pages[0] or ""
    several = counts(pages)
    if several:
        _short.clear()
        _short.update(k for k, (n, m) in several.items() if n < m)
        return (text.strip().splitlines()[0].strip(), sum(min(n, m) for n, m in several.values()),
                sum(m for _, m in several.values()))
    m = re.search(r"(\d{1,4})\s*/\s*(\d{1,4})\s*$", " ".join(text.split()))
    title = text.strip().splitlines()[0].strip() if text.strip() else None
    return title, int(m[1]) if m else None, int(m[2]) if m else None


def answer(name, text, buttons):
    """The button to press, or None when the choice is not one this runner may make."""
    if list(buttons) == ["Ok"]:
        return "Ok"
    if set(buttons) not in ({"Yes", "No"}, {"Yes", "No Thanks"}) or re.search(r"\b(?:pay|cost|gold|trade|buy|replace|release|forget|give me)\b", text, re.I):
        return None
    if re.search(r"could you defeat \d+ of them", text, re.I) and any(k.lower() in text.lower() for k in HUNTS if not HUNTS[k].get("boss")):
        return "Yes"                          # a hunt this runner has a plan for, below the character's level
    if name == "Tentacruel" and re.search(r"if you can get me some Coral Pieces", text, re.I):
        return "Yes"                          # agreeing to collect; nothing is handed over
    if name == "Tentacruel" and re.search(r"restore some normality around the Reef", text, re.I):
        return "Yes"                          # defeat 5 Qwilfish and 5 Chinchou, level 12 to 20
    if name == "Scared Starmie" and re.search(r"Know someone w-who c-could help you", text, re.I):
        return "Yes"                          # defeat 9 Staryu on the beach (read on 2026-12-23)
    if name == "Mayor Ludicolo" and re.search(r"I'm a little busy right now", text.replace("\u2019", "'"), re.I):
        return "Yes"                          # defeat 13 Corphish on the beach (read on 2026-12-23)
    if name == "Mayor Ludicolo" and re.search(r"no match for you.{0,20}Defeat \d+ Phanpy", text, re.I | re.S):
        return "Yes"                          # defeat those of Gravel Mountain, level 38 to 41 (read on 2026-12-31)
    if name == "Mama Kingler" and re.search(r"teach my Krabbies some manners", text, re.I):
        return "Yes"                          # her only condition; the journal then says what she wants done
    if name == HEALER[0] and re.search(r"\bheal|\brest|recover", text, re.I):
        return "Yes"
    if name == FERRY[0] and not PRICED.search(text.replace("\u2019", "'")) and not re.search(r"\b(?:fight|battle|defeat|beat|boss|duel|price|fee|money|coins?|items?|bring|egg)\b|[$]", text, re.I):
        return "Yes"                          # the story goes on with her. A fight or a price is left for a decision
    return None


def decline(buttons):
    """The button that turns an offer down, or None."""
    return next((b for b in buttons if b.strip().casefold() in ("no", "no thanks", "cancel", "decline", "nowhere")), None)


PAID = re.compile(r"[$\u20ac\u00a3]|\b(?:pay|paid|costs?|price|fee|fare|gold|money|coins?|tickets?|charge|give me|trade)\b", re.I)
PRICED = re.compile(r"[$\u20ac\u00a3]|\b(?:pay|paid|costs?|price|fee|fare|gold|money|coins?|tickets?|charge|give me|trade|"
                    r"warn(?:ing|ed)?|careful|beware|danger(?:ous|s)?|risky?|sure you|no way back|one[- ]way|"
                    r"(?:can't|cannot|can not|won't|not be able to|never) (?:\w+ )?(?:return|come back|go back)|lose|lost)\b", re.I)


def sail(name, text, buttons):
    """Lapras asks where to go. With no quest open and nothing new here, take the one place we have not been to, or else
    the mainland. Never when a price or a warning is named."""
    if PRICED.search(" ".join([text or "", *buttons]).replace("\u2019", "'")):
        return None
    if name != FERRY[0] or not _sailing[0] or "nowhere" not in [b.strip().casefold() for b in buttons]:
        return None
    new = [b for b in buttons if b.strip().casefold() not in ("nowhere", "rainbow lodge", "tiny pueblo")]
    if new:
        return new[0] if len(new) == 1 else None
    return next((b for b in buttons if b.strip().casefold() == "tiny pueblo"), None)


_sailing = [False]                             # leaving is allowed: no open quest, and the lodge has nothing new
_offers = {}                                   # offers left open for the person, by quest giver


def settled(page, patience=3):
    """A box with a choice, once two looks agree. On 2026-12-22 a box of four buttons was first read with two."""
    import talk
    end = time.monotonic() + patience
    while page[1] and list(page[1]) != ["Ok"] and time.monotonic() < end:
        time.sleep(.4)
        fresh = talk.dialog()
        if fresh == page or not fresh[1]:
            break
        page = fresh
    return page


def close_leftover(game):
    """Close a box that an earlier run left open. It covers the map, so no position can be found behind it.

    2026-12-23 04:34: Lapras's list of places stayed open, and five starts in a row ended after seconds.
    """
    import play, talk
    for _ in range(6):
        page = talk.dialog()
        if not page[1] or re.search(r"evol", page[0] or "", re.I):
            return
        page = settled(page)
        press = "Ok" if list(page[1]) == ["Ok"] else decline(page[1])
        game.event("closing a box left open", statement=(page[0] or "")[:300], options=list(page[1]), pressed=press)
        if press is None or not play.press_button(press):
            return
        end = time.monotonic() + 2
        while time.monotonic() < end and talk.dialog() == page:
            time.sleep(.1)
        if talk.dialog() == page:
            return


def quest_marks(frame):
    """Pixels of the blue exclamation marks over characters that have a new quest. No time of day changes them."""
    from scipy import ndimage
    a = np.asarray(frame.convert("RGB"))[21:446].astype(np.int16)
    blue = np.abs(a - (0, 162, 232)).max(2) <= 3
    labels, _ = ndimage.label(ndimage.binary_dilation(blue))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        tall, wide = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if 13 <= tall <= 17 and 7 <= wide <= 11 and 50 <= np.count_nonzero(blue[sl] & (labels[sl] == i)) <= 75:
            out.append(((sl[1].start + sl[1].stop) // 2, (sl[0].start + sl[0].stop) // 2 + 21))
    return out


RISKY = re.compile(r"\b(?:fight|battles?|duel|boss(?:es)?|challenge|attack|hand over|give (?:me|us)|sell|buy|swap|exchange|"
                   r"replace|release|forget|evolv\w*|teleport|arena|dojo|tournament|gym|"
                   r"(?:defeat|beat|find|catch|stop) (?!\d)(?:the |that |a )?[A-Z]\w+)\b")


# A place without a plan: no healer, map or way back is known there yet.
GOING = re.compile(r"\b(?:tak(?:e|ing) (?:you|us)|bring(?:ing)? (?:you|us)|carry you|send you|fly|sail|ride|travel|journey|trip|leave|"
                   r"leaving|depart|ready to go|(?:want|like|wish|need|ready) to (?:go|head|visit|get)|go (?:to|there|now|with)|"
                   r"head (?:to|out|over)|off to|across|let's go|(?:lead|guide) you|show you the way|follow me|"
                   r"where (?:to|do you|would you)|directions?)\b", re.I)


FOE = re.compile(r"\b(?:deal(?:ing|t)? with|tak(?:e|ing) (?:\w+ )?(?:out|down)|get(?:ting)? rid of|eliminate|knock (?:\w+ )?out|defeat|beat|fight|"
                 r"battle|face|stop) (?:him|her|it|them|that|this|the|a|an)\b|"
                 r"\b(?:tak(?:e|ing)|knock) (?:him|her|it|them|that|this) (?:out|down)\b", re.I)


@lru_cache(maxsize=1)
def creatures():
    """(bosses, everybody met as an ordinary wild one, every name there is), from the world map and the game's own lists."""
    from pathlib import Path
    here = Path(__file__).parent
    zones = json.loads((here / "world-zones.json").read_text(encoding="utf8"))
    learn = json.loads((here.parent / "levels" / "pz-learnsets.json").read_text(encoding="utf8"))
    bosses = {b["name"].split()[-1] for b in zones["bosses"]}
    ordinary = set()
    for zone in zones["zones"]:
        bosses.update(zone.get("bossSpawns") or ())
        ordinary.update(zone.get("spawns") or ())
        ordinary.update(zone.get("rare") or ())
    everybody = {v["name"] for v in learn.get("species", learn).values() if isinstance(v, dict) and v.get("name")}
    return frozenset(bosses), frozenset(ordinary - bosses), frozenset(everybody | bosses | ordinary)


def named_in(text):
    """The Pokemon a text names, also in the plural."""
    words = {w.strip(".") for w in re.findall(r"[a-z.]+", (text or "").lower())}
    words |= {w[:-1] for w in words if w.endswith("s")} | {w[:-3] + "y" for w in words if w.endswith("ies")}
    return {k for k in creatures()[2] if k.lower() in words}


def against(name, pages):
    """Whom a conversation wants us to fight when that is not for this runner to decide, or None.

    pages: everything said so far. On 2026-12-24 at 14:17:09 a quest against Steelix was accepted: the page with the buttons only
    said "deal with him", and his name was on the page before."""
    said = " ".join(p.split(" says:", 1)[-1] for p in pages if p)
    named = {k for k in named_in(said) if k.lower() not in name.lower()}
    bosses, ordinary, _ = creatures()
    strangers = sorted(named & bosses) or sorted(named - ordinary)
    if strangers:
        return " and ".join(strangers)
    return "somebody without a name" if not named and FOE.search(said) else None


def quest_offer(text, buttons):
    """Yes to a character with a new quest, unless the text names a price, a trade, a fight, a danger or a journey.

    Both quests of 2026-12-23 were first turned down, because their words were not known yet.
    """
    if set(buttons) != {"Yes", "No"} or not (text or "").strip():
        return None
    said = text.replace("\u2019", "'")
    said = said.split(" says:", 1)[-1]
    return None if GOING.search(said) or PRICED.search(said) or RISKY.search(said) or RISKY.search(said.lower()) else "Yes"


def please_look(name, foe):
    if foe:
        raise Choice(f"{name} offers a quest against {foe}. It was turned down. Please have a look.")


def converse(game, name, page, marked=False):
    """Read a conversation to its end. marked: a new quest was shown over the character's head."""
    import play, talk
    heard, refused = [], None
    for _ in range(14):
        page = settled(page)
        text, buttons = page
        heard.append(text or "")
        press = answer(name, text or "", buttons) or sail(name, text, buttons)
        bold = bosses_wanted()
        if boss := boss_offer(name, text, buttons):
            press = "Yes" if bold else "No"
            if press == "No":
                _offers[name] = "a quest against " + boss
        elif (press is None and marked and bold and set(buttons) == {"Yes", "No"} and (foe := against(name, heard))
              and not PAID.search(" ".join(heard))):
            press = "Yes"                     # the person allowed bosses
            game.event("boss quest accepted", giver=name, statement=" / ".join(heard)[-900:], against=foe)
        elif press is None and marked and "Yes" in buttons and (foe := against(name, heard)) and decline(buttons):
            press, refused = decline(buttons), foe
            _offers[name] = "a quest against " + foe
            game.event("offer declined", giver=name, statement=" / ".join(heard)[-900:], options=list(buttons), against=foe)
        elif press is None and marked and (press := quest_offer(text, buttons)):
            game.event("new quest accepted", giver=name, statement=(text or "")[:900], options=list(buttons))
        elif press is None and name != HEALER[0] and (press := decline(buttons)):
            # Not one of the offers this runner knows. Turning it down keeps the run going and gives nothing away.
            _offers[name] = f"something new ({' '.join((text or '').split())[:160]})"
            game.event("offer declined", giver=name, statement=(text or "")[:900], options=list(buttons))
        game.event("quest giver dialogue", giver=name, statement=(text or "")[:900], options=list(buttons), pressed=press)
        if press is None:
            raise Choice(f"{name} offers a choice: {', '.join(buttons)}")
        if not play.press_button(press):
            if not talk.dialog()[1]:
                please_look(name, refused)
                return True                   # it was already closing when it was read
            raise Lost(f"The {press} button did not respond.")
        end = time.monotonic() + 2.5
        fresh = page
        # The text goes before the buttons do. On 2026-12-27 at 19:16, on a busy computer, Happiny had healed already, and her
        # old buttons without a text were taken for a new question.
        closing = lambda: not fresh[0] and bool(fresh[1]) and set(fresh[1]) <= set(buttons) and bool(text)
        while time.monotonic() < end + 6 * closing() and (fresh == page or not fresh[1] or closing()):
            time.sleep(.1)
            fresh = talk.dialog()
            if not fresh[1] and fighting():
                break                         # the caller reads the journal next, and that plays the fight
        if not fresh[1] or closing():
            please_look(name, refused)
            return True
        page = fresh
    raise Choice(f"{name} kept talking.")


def fighting():
    import fast_io, play
    return play.roster(fast_io._raw_snap())


def rest(seconds):
    """Wait, but no longer than until a fight begins. True when one did: its turn timer is running."""
    end = time.monotonic() + seconds
    while (left := end - time.monotonic()) > 0:
        if fighting():
            return True
        time.sleep(min(.4, left))
    return False


def ask(game, name, tile, again=True):
    """Walk to a lodge character and talk."""
    import fast_io, nav, talk
    pos = travel(game, tile, near=1) or travel(game, tile, near=1)
    r, u = nav.px(tile[0] - pos[0], tile[1] - pos[1])
    marks = quest_marks(fast_io._raw_snap())
    marked = any(abs(x - 480 - r) <= 16 and 14 <= 256 + u - y <= 70 for x, y in marks)
    if marks:
        game.event("new quest shown", giver=name, over_giver=marked, tile=pos,
                   near=[(pos[0] + i, pos[1] + j) for x, y in marks
                         for i, j in [(round((x - 480) / 64 + (y - 226) / 32), round((x - 480) / 64 - (y - 226) / 32))]][:4])
    for lift in (15, 8, 24):
        fast_io.click(480 + r, 256 + u - lift)
        end = time.monotonic() + 2.5
        looks = 0
        while time.monotonic() < end:
            time.sleep(.1)
            page = talk.dialog()
            if page[1]:
                return converse(game, name, page, marked)
            looks += 1
            if looks % 3 == 0 and fighting() and finish_fight(game):
                # 2026-12-27 02:08:25: a fight began while Lapras was asked, was noticed 11 seconds later, and a turn was lost.
                return ask(game, name, tile, again)
    frame = fair_weather(fast_io._raw_snap())
    if again and coast.here(frame.info.get("hud", {}).get("map")):
        # Silence proves nothing when we stand a tile off. Look where we really are, and ask once more from there.
        if (seen := coast.locate(frame, sure)) and seen != pos:
            game.event("reef position found again", before=pos, tile=seen, giver=name)
            coast.keep(seen)
            return ask(game, name, tile, again=False)
    game.event("no answer from quest giver", giver=name, tile=pos)
    return False


def _map_name():
    import fast_io
    return fast_io._raw_snap().info.get("hud", {}).get("map")


def healer():
    area = _map_name()
    return coast.CAVE_HEALER if coast.cave(area) else coast.HEALER if coast.here(area) else HEALER


def heal(game):
    if coast.mountain(_map_name()):
        mountain.leave(game, "Diglett")
    for _ in range(3):                        # each visit finds its way from the picture again
        if ask(game, *healer()):
            keep([])
            _well[0] = time.monotonic()
            _ill.update(ally=False, healed=True)      # one the healer cannot cure is no reason to ask again before the next fight
            import move_bar
            move_bar.improve(game, level)
            return
    raise Lost("The healer did not answer.")


def keep_look(game, frame, pos):
    """Save pictures of those in the cave that we cannot name, so that their looks can be learned."""
    import cave_look
    folder = getattr(game, "directory", None)
    there = coast.mountain(frame.info.get("hud", {}).get("map"))
    spots = [spot for spot, name in mountain.creatures(frame) if not name] if there else coast.wild(pos, cave_look.unnamed(frame))
    if not spots or folder is None:
        return
    fresh = [s for s in spots if (pos[0] + s[0], pos[1] + s[1]) not in _pictured]
    if not fresh or len(_pictured) >= 60:
        return
    _pictured.update((pos[0] + u, pos[1] + v) for u, v in fresh)
    game.event("unnamed creature", tile=pos, creatures=fresh[:6])
    try:
        frame.convert("RGB").crop((0, 26, 830, 378)).save(Path(folder) / f"unnamed-{len(_pictured):02}-{pos[0]}-{pos[1]}.png")
    except (OSError, ValueError) as e:
        game.event("picture not saved", reason=str(e))


_pictured = set()


def _round(species, walked=None):
    """The corners of a search that were visited, kept across restarts. walked: note these instead.

    A search not done yet is kept for three days: the cave takes several evenings. A finished one starts anew after 12 hours."""
    try:
        file = Path(os.environ["LOCALAPPDATA"]) / "PokemonZFastRun" / "knowledge" / "searches.json"
        kept = json.loads(file.read_text(encoding="utf-8")) if file.exists() else {}
        if walked is None:
            mine = kept.get(species, {})
            corners = {tuple(c) for c in mine.get("walked", ())}
            patrol = next((j["patrol"] for j in SEARCHES.values() if j.get("round", "Diglett") == species), ())
            lasts = 43200 if set(patrol) <= corners else 259200
            return corners if 0 <= time.time() - mine.get("at", 0) < lasts else set()
        kept[species] = {"at": time.time(), "walked": sorted(walked)}
        file.parent.mkdir(parents=True, exist_ok=True)
        file.write_text(json.dumps(kept), encoding="utf-8")
    except (KeyError, OSError, ValueError, TypeError, AttributeError):
        pass
    return set()


_tries = {}                                    # how often each corner of a search was tried


def past_a_boss(pos, corners):
    """Those of these corners whose way from here leads past a boss seen in the last minutes."""
    now = time.monotonic()
    seen = [t for t, end in getattr(_wary, "seen", {}).items() if end > now]
    seen = [(pos[0] + u, pos[1] + v) for u, v in roamers(pos, [(x - pos[0], y - pos[1]) for x, y in seen])] if pos else []
    out = set()
    for corner in corners if seen else ():
        way = wr.route(pos, corner, 1, verified_origin=True, risks=coast.wide_berth((0, 0), seen)) or [corner]
        if min(abs(x - a) + abs(y - b) for x, y in (*way[1:], corner) for a, b in seen) < Standoff.ROOM[0][1]:
            out.add(corner)
    return out


def search(game, species, pages):
    """Visit every corner once, looking for a creature whose home nobody knows. True when that is done or the count is full."""
    job = HUNTS[species]

    def full(p):
        shown = re.search(rf"\b{species} (\d+)\s*/\s*(\d+)", " ".join(" ".join(p or ()).split()))
        return bool(shown) and int(shown[1]) >= int(shown[2])

    mark = job.get("round", species)

    def tired():                                  # a lasting status alone is no reason: three trips home on 2026-12-27 for that
        return bool(_gauges) and (len(_gauges) < 2 or min(_gauges) < max(TIRED, job.get("hurt", 0) if job.get("mountain") else 0))

    if unsure():
        heal(game)
    _walked.update(_round(mark) & set(job["patrol"]))
    tries = _tries.setdefault(species, Counter())             # a fight can end this search in the middle, and it starts again
    unseen, end = set(), time.monotonic() + 14400
    last = at = None
    while not full(pages):
        left = [c for c in job["patrol"] if c not in _walked]
        if not left:
            break
        if time.monotonic() > end:
            raise Lost(f"The search for {species} took too long. {len(left)} places are left.")
        if tired():
            game.event("healing before the next fight", gauges=list(_gauges), lasting=dict(_ill))
            heal(game)
            _owed.clear()
            pages = game.read() or pages
            at = coast.CAVE_HEALER[1] if job.get("cave") else None
            continue
        if job.get("mountain") and not mountain.enter(game, species, tired):
            if not tired():
                heal(game)                            # too weak for Golem
            continue
        # A corner with a boss beside it comes again after the others. On 2026-12-27 at 21:20 the next one on the list led past
        # one Magnezone to a second, and the first came after her and closed the way back.
        least = min(tries[c] for c in left)
        rest_ = [c for c in left if tries[c] == least]
        guarded = past_a_boss(at, rest_)
        tile = next((c for c in rest_ if c not in guarded), rest_[0])
        if tile != rest_[0]:
            game.event("another corner first, a boss is on the way", tile=at, corner=rest_[0], instead=tile)
        if tries[tile] and tile == last:
            rest(20)
        tries[tile] += 1
        game.status(f"Looking for {species}: {len(_walked)} of {len(job['patrol'])} places visited")
        at = travel(game, tile, near=1, target=species, until=lambda p: full(p) or tired())
        if tired():
            continue
        pages = game.read() or pages
        away = abs(at[0] - tile[0]) + abs(at[1] - tile[1]) if at else 99
        # Whoever keeps her from the last steps does so again. Then it is enough that the corner is in plain view.
        there = away <= 6 or away <= 12 and tries[tile] > 1 and coast.in_view(tile[0] - at[0], tile[1] - at[1])
        last = None if there else tile
        if there or tries[tile] >= 3:
            _walked.add(tile)
            if not there:
                unseen.add(tile)                  # done for this round, but not for one after a restart
            _round(mark, (_walked - unseen) & set(job["patrol"]))
            game.event("search corner", tile=tile, at=at, visited=len(_walked), left=len(left) - 1)
    _tries.pop(species, None)
    if job.get("mountain"):
        heal(game)
    found = full(pages)
    game.event("search over", species=species, found=found, visited=len(_walked), pages=pages)
    game.status(f"{species}: the count is full. Please hand the quest in." if found else
                f"The whole {'mountain' if job.get('mountain') else 'cave'} was searched, and the {species} count is still open.")
    return True


def under_way(frame, species):
    """Whether a hunt starts close to the forest's boss with both fit: a restart there, and no new trip.

    On 2026-12-30 at 12:39:38 she stood five tiles from Vileplume with 52 and 60 of 60. The limit for setting out is 57, so she
    went home, and Meganium caught her on the way."""
    if not HUNTS[species].get("wood") or not HUNTS[species].get("boss") or len(_gauges) != 2 or min(_gauges) < FIT:
        return False
    if frame is None or not coast.wood(frame.info.get("hud", {}).get("map")):
        return False
    tile = coast.start(frame, sure)[0]
    return bool(tile) and abs(tile[0] - coast.WOOD_BOSS[0]) + abs(tile[1] - coast.WOOD_BOSS[1]) <= 25


def hunt(game, species, pages):
    """Patrol the nearest spawners until the journal's count is reached, then report to the giver."""
    from campaign_state import completed_names
    job = HUNTS[species]
    if job.get("search"):
        return search(game, species, pages)
    pages = about(pages, species)
    title, count, total = progress(pages)
    if count is None and not job.get("boss"):
        game.event("quest without a plan", pages=pages)
        return False
    import fast_io
    if job.get("boss"):
        game.event("boss quest", name=species, pages=pages)
        count, total = count or 0, total or 1
        tried = _boss["lost"].get(species, 0)
    if count < total and unsure() and (job.get("coast") or fast_io._raw_snap().info.get("hud", {}).get("map") == LODGE):
        # A fresh start next to the healer: the partner may have fainted earlier.
        heal(game)
    count_in = lambda p: progress(about(p, species))[1]
    enough = lambda p: (count_in(p) or 0) >= total or bool(job.get("boss") and count_in(p) is None and species in _boss["won"])
    end, away = time.monotonic() + (7200 if job.get("boss") or job.get("mountain") else 2400), False
    if job.get("boss") and count < total and under_way(fast_io._raw_snap(), species):
        away = True
        game.event("going on to the boss after a restart", gauges=list(_gauges))
    at, skipped = None, 0
    _shut.clear()
    if job.get("mountain") and job.get("boss") and not enough(pages):
        pages = mountain.roadblock(game, species, pages, enough)
    while not enough(pages):
        if time.monotonic() > end:
            raise Lost(f"{species} hunt: {progress(pages)[1]}/{total} when the time ran out.")
        if job.get("boss") and _boss["lost"].get(species, 0) >= tried + 2:
            if job.get("coast"):
                raise Choice(f"Lost to {species} twice. Please have a look.")
            tried = _boss["lost"][species]
            goal = (level() or 0) + 2
            train(game, f"Lost to {species} twice, next try at level {goal}.", 7200, goal)
            end = time.monotonic() + 7200
        for tile in corners(job):
            # The journal is not read hurt among the wild ones. With one missing, the last fight may have been the one.
            missing = total - (progress(pages)[1] or 0) if _owed else total
            if weak(limit_of(species, away)) and job.get("wood") and missing > 1 and (spot := one_more(fast_io._raw_snap(), species)):
                game.event("one more fight before going home", gauges=list(_gauges), creature=spot)
            if weak(limit_of(species, away)):
                game.event("healing before the next fight", gauges=list(_gauges), lasting=dict(_ill))
                heal(game)
                _more.update(until=0., tried=False)
                away, at = False, None
                _owed.clear()
                fresh = about(game.read(), species)      # fights on the way count too
                pages = fresh or pages
                break
            if job.get("wood") and _shut and shut_off(at, tile, time.monotonic()):
                game.event("corner behind the same creatures skipped", goal=tile, tile=at)
                skipped += 1
                if skipped >= len(corners(job)):
                    _shut.clear()                 # nothing else is left, so try again
                continue
            skipped = 0
            game.status(f"{title}: {progress(pages)[1] or 0}/{total} {species}")
            if job.get("mountain") and not job.get("boss"):
                hurt = lambda: weak(limit_of(species))
                if not mountain.enter(game, species, hurt):
                    heal(game)                    # Golem stood in the way, or somebody in the forest
                    pages = about(game.read(), species) or pages
                    break
            away = bool(job.get("boss"))      # a long trip: start it healthy, then turn back only when it is needed
            import adaptive_combat
            adaptive_combat.LONG_WALK[0] = away
            try:
                at = travel(game, corner(job, tile), near=1, target=species, until=lambda p: enough(p) or weak(limit_of(species, away)))
            finally:
                adaptive_combat.LONG_WALK[0] = False
            if job.get("coast") and weak(limit_of(species, away)):
                _boss.pop("guarded", None)
                continue                      # the way to the healer comes first, the journal is read there
            if _boss.pop("guarded", None):
                heal(game)                    # by the time she is back they have moved on
                away, at = False, None
                _owed.clear()
                pages = about(game.read(), species) or pages
                break
            if job.get("wood"):
                # The count changes only in a fight, and travel() reads it after each. On 2026-12-24 at 00:07:22 the journal
                # was opened at a corner of the patrol with a Heracross two tiles away, and the fight began a second later.
                fresh = about(_journal.pop(), species) if _journal else None
            else:
                fresh = about(game.read(), species)
            if fresh:
                pages = fresh
            if job.get("coast") and job.get("boss") and not enough(pages):
                rest(3)                           # he is not back yet
            if enough(pages) or job.get("boss") and _boss["lost"].get(species, 0) >= tried + 2:
                break
    game.status(f"{title}: reporting to {job['giver'][0]}")
    if job.get("mountain") and not job.get("boss"):
        heal(game)                            # this also leads out of the mountain
    ask(game, *job["giver"])
    done = completed_names(game.read(completed=True))
    if not done or title not in done:
        raise Lost(f"The completed journal has not confirmed {title}.")
    game.event("follow-up turn-in verified", title=title, area=fast_io._raw_snap().info.get("hud", {}).get("map"))
    return True


class Choice(RuntimeError):
    pass


# Offers that lead to a boss. The person decides; "No" closes the box, and the giver has made the offer again each time.
BOSS_OFFERS = (("Manaphy", r"find Gyarados and have him return to his senses", "Gyarados, a boss near level 30"),)


def boss_offer(name, text, buttons):
    if set(buttons) == {"Yes", "No"}:
        for giver, words, what in BOSS_OFFERS:
            if name == giver and re.search(words, text or "", re.I):
                return what
    return None


def level():
    import fast_io
    value = fast_io._raw_snap().info.get("hud", {}).get("level")
    return int(value) if value else None


def train(game, why, seconds=3600, until_level=None):
    """While an offer waits for the person, fight the level 12 to 20 species east of the lodge, healing when needed."""
    end = time.monotonic() + seconds
    _short.clear()
    if unsure():
        heal(game)
    while time.monotonic() < end and not (until_level and (level() or 0) >= until_level):
        for tile in HUNTS["Qwilfish"]["patrol"]:
            if weak():
                game.event("healing before the next fight", gauges=list(_gauges), lasting=dict(_ill))
                heal(game)
                break
            game.status(f"{why} Training east of the lodge meanwhile, level {level()}.")
            travel(game, tile, near=1, target="Qwilfish", until=lambda p: weak())
            if time.monotonic() >= end:
                break
    heal(game)


# Plain training on the sand west of the village. Everybody there is a Water type of level 27 to 29, and Grass is strong against
# them. The boss Starmie was met around (361, -50), about 50 tiles away. A Heracross often stands at the edge of the forest, so
# she follows nobody west of 286. East of the village, x 346 to 354, nobody was in reach for four minutes on 2026-12-26. No quest
# page contains this name. Squirtle is in sight more often than the other three together. Wartortle is left out: the boss Blastoise
# may look like it, and there is no picture of him.
HUNTS["Shore training"] = dict(HUNTS["Corphish"], species=("Squirtle", "Corphish", "Krabby", "Staryu"), hurt=48, training=True, limits=(286, 316),
                               patrol=((312, -55), (309, -46), (300, -39), (290, -44), (300, -39), (309, -46)))
_SHORE = dict(HUNTS["Shore training"])
TRAINING = {"beach_training_to": ("Shore training", "on the beach"),
            "forest_training_to": ("Cherrim", "in Happy Forest")}


def training_goal():
    """(setting, level) of the plain training the settings file asks for, or None. The beach comes first."""
    for name in TRAINING:
        goal = chosen(name)
        if isinstance(goal, int) and not isinstance(goal, bool) and (level() or 99) < goal:
            return name, goal
    return None


def shore(game):
    """Takes another round from the settings file: "beach_round": [[x, y], ...], and if wanted "beach_limits": [west, east].

    Without limits she follows creatures up to four tiles beyond the round. Tiles that are not free sand are refused."""
    job, tiles, limits = dict(_SHORE), chosen("beach_round"), chosen("beach_limits")
    pair = lambda p: isinstance(p, list) and len(p) == 2 and all(isinstance(n, int) and not isinstance(n, bool) for n in p)
    if tiles is not None:
        if (isinstance(tiles, list) and tiles and all(map(pair, tiles)) and
                all(world.area(tuple(t)) in coast.region(coast.BEACH)[2] and wr.state(tuple(t)) in (1, 4) for t in tiles)):
            job.update(patrol=tuple(map(tuple, tiles)), limits=(min(x for x, _ in tiles) - 4, max(x for x, _ in tiles) + 4))
        else:
            game.event("beach round refused", tiles=tiles)
    if pair(limits) and limits[0] <= min(x for x, _ in job["patrol"]) and limits[1] >= max(x for x, _ in job["patrol"]):
        job["limits"] = tuple(limits)
    elif limits is not None:
        game.event("beach limits refused", limits=limits)
    HUNTS["Shore training"].clear()
    HUNTS["Shore training"].update(job)


def nightfall():
    """nightfall()() tells whether it is dark in the game. Two looks must agree, and in rain the last answer stays."""
    import fast_io
    state = dict(dark=None, same=0, at=float("-inf"))

    def dark():
        if time.monotonic() - state["at"] >= 5:
            state["at"] = time.monotonic()
            now = coast.sky(fast_io._raw_snap())
            if now is not None and state["dark"] is None:
                state["dark"] = now in ("dusk", "night")          # the first look decides alone
            elif now is not None:
                state["same"] = state["same"] + 1 if (now in ("dusk", "night")) != state["dark"] else 0
                if state["same"] >= 2:
                    state.update(dark=not state["dark"], same=0)
        return bool(state["dark"])
    return dark


def train(game, seconds=7200):
    """Fights without a quest, healing in the village, until the level is reached or the setting is changed.

    On the beach she fights by day only and waits beside the healer from dusk to dawn."""
    wanted = training_goal()
    target, place = TRAINING[wanted[0]]
    game.event("training", place=place, goal=wanted[1], level=level())
    end, job = time.monotonic() + seconds, HUNTS[target]
    going = lambda: (training_goal() or (None,))[0] == wanted[0]
    _short.clear()
    _shut.clear()
    if unsure():
        heal(game)                            # a fresh start: the partner may have fainted earlier
    dark = (lambda: False) if job.get("wood") else nightfall()
    done = lambda p=None: weak(limit_of(target)) or not going() or time.monotonic() >= end or dark()
    while going() and time.monotonic() < end:
        if dark():
            heal(game)
            game.event("waiting for daylight beside the healer")
            game.status("Night in the game: waiting beside the healer")
            while dark() and going():
                if rest(5):
                    finish_fight(game)
                end += 5
            continue
        if not job.get("wood"):
            shore(game)                       # the file may have changed since the last round
        for tile in corners(job):
            if done():
                break
            game.status(f"Training {place}, level {level()} of {wanted[1]}")
            travel(game, corner(job, tile), near=1, target=target, until=done)
        if weak(limit_of(target)):
            game.event("healing before the next fight", gauges=list(_gauges), lasting=dict(_ill))
            heal(game)
            _more.update(until=0., tried=False)
            _owed.clear()
    heal(game)                                # wait beside the healer, not among wild creatures
    game.event("training ended", place=place, level=level())


def visit_lapras(game, known=frozenset()):
    """Manaphy's last quest ends with "Now go, Lapras is waiting for you.". True when the journal shows a new quest."""
    import fast_io
    game.status("Going to Lapras in the Coral Reef")
    if weak():
        heal(game)
    _sailing[0] = True
    try:
        answered = ask(game, *FERRY)
    finally:
        _sailing[0] = False
    area = None
    end = time.monotonic() + (8 if answered else 0)      # she may take us somewhere: wait until the map's name has settled
    while time.monotonic() < end:
        before, area = area, fast_io._raw_snap().info.get("hud", {}).get("map")
        if area and area == before and area != reef.AREA:
            break
        if rest(1):
            area = None                       # the journal below plays the fight first
            break
    if area and area not in (LODGE, *WATERS):
        game.event("Lapras took us somewhere new", area=area)
        game.status(f"Lapras took us to {area}")
    pages = newer(game.read(), known)
    if pages:
        game.event("new quest", giver=FERRY[0], pages=pages)
        game.status("New quest: " + " ".join(pages[0].split())[:200])
        return area in (LODGE, *WATERS)       # elsewhere this runner has no map, the general one goes on
    if area in WATERS:
        heal(game)                            # do not stop among wild creatures
    return False


def next_quest(game, before=frozenset()):
    """After Wave Rider: ask the lodge's quest givers what is next, and record any new journal page."""
    _offers.clear()
    for name, tile in GIVERS:
        game.status(f"Asking {name} about the next quest")
        ask(game, name, tile)
        pages = newer(game.read(), before)
        if pages:
            game.event("new quest", giver=name, pages=pages)
            game.status("New quest: " + " ".join(pages[0].split())[:200])
            return True
    if not _offers and visit_lapras(game, before):
        return True
    if _offers:
        giver, what = next(iter(_offers.items()))
        why = f"{giver} offers {what}. Accept it yourself if you want it."
        game.event("decision needed", reason=why)
        train(game, why)
        return True                           # then look again: the person may have accepted it
    game.event("no new quest from the lodge")
    return False


def finish_fight(game, **known):
    """Play out a fight that is already open. The journal cannot be read during one, and its turn timer is running."""
    import campaign_battle, fast_io, play
    from combat_runtime import CombatRecheck
    opening = fast_io._raw_snap()
    if not play.roster(opening):
        return False
    began, area = time.monotonic(), opening.info.get("hud", {}).get("map")
    game.event("reef encounter", tile=None, area="open fight")
    for _ in range(8):
        try:
            emit = watching(game)
            f = campaign_battle.fight(emit=emit, target="Remoraid", **known)
            if not f:
                break
            back = f.info.get("hud", {}).get("map")
            fainted = emit.result == "fainted" or back == LODGE and area not in (None, LODGE) and emit.result != "won"
            game.event("battle result", area=back, tile=None, target=None, confirmed=False,
                       result="fainted" if fainted else "returned to field", seconds=round(time.monotonic() - began, 3))
            if fainted:
                keep([60, 60])                # the respawn heals both
            return True
        except CombatRecheck as e:
            game.event("rechecking combat view", reason=str(e))
    raise Lost("The open fight did not return to the field.")


def play_reef(game, attempts=12):
    """Cross, hunt, hand in, then ask for the next quest. Starts over after a faint or a lost position."""
    import fast_io, talk
    for attempt in range(attempts):
        try:
            finish_fight(game)
            page = talk.dialog()
            speaker = re.match(r"(\w+) says:|Welcome to (Happiny)", page[0] or "")
            name = speaker and (speaker[1] or speaker[2])
            if page[1] and name in [n for n, _ in (*GIVERS, HEALER, FERRY)]:
                converse(game, name, page)
            area = fast_io._raw_snap().info.get("hud", {}).get("map")
            pages = game.read()
            if pages is None and finish_fight(game):       # a fight began while the journal was opening
                continue
            if pages is None:
                raise Lost("The quest journal could not be read.")
            if not pages:
                if next_quest(game):
                    continue
                return False
            if "pink coral" in " ".join(pages).lower():
                import pink_coral
                if not pink_coral.gather(game, pages):
                    return False
                continue
            wanted = next((k for k in HUNTS if not HUNTS[k].get("coast") and about(pages, k)), None)
            if wanted:
                if not hunt(game, wanted, pages):
                    return False
                continue
            if reef.counter(pages) is None:
                game.event("quest without a plan", pages=pages)
                game.status("No plan yet for: " + " ".join(pages[0].split())[:200])
                if next_quest(game, titles(pages)):
                    continue
                return False
            game.status(f"Wave Rider: starting from {area}")
            travel(game)
            if reef.run(game):
                continue
        except Choice as e:
            game.event("decision needed", reason=str(e))
            game.status(str(e))
            return False
        except Lost as e:
            game.event("reef crossing stopped", reason=str(e), attempt=attempt + 1)
            game.status(str(e))
        rest(4)
    return False
