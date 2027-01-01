"""Pinchin' Sands and Aguaverde Village: find the position, reach the village's healer and ask its quest givers.

Lapras lands on the beach at (394, -58), two tiles from where she waits herself. The picture shows three kinds of
ground: sand to walk on, the raised land behind it, and water. The tile is the one whose surroundings on the world map
split the picture's colors best. That needs no
known colors, so it works at any time of day.
"""
import json
import os
import re
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

BEACH = "Pinchin' Sands"
LANDING = (394, -58)
AREAS = ("NFBeach", "AguaVerde")
HEALER = ("Happiny", (325, -45))
GIVERS = (("Mayor Ludicolo", (325, -51)), ("Scared Starmie", (336, -52)), ("Mama Kingler", (381, -66)))
# Outside the village, 50 tiles across the beach: not visited again only to ask, once this quest is done.
AFAR = {"Mama Kingler": "Pinchin' Sands"}
X0, Y0 = 270, -110                             # the tile of the first cell in coast-ground.npy
KINDS = 6                                      # walkable sand, raised land, water, blocked, void, other
# Glimmering Cave and the town in it, from the world map. Nobody has been there yet (2026-12-23): a crystal shuts the
# entrance at (380, -68) beside Mama Kingler, probably until a quest removes it.
CAVE = 312, 146                                # the tile of the first cell in cave-ground.npy
CAVE_AREAS = ("CrystalCave", "Glimmering")
CAVE_LANDING = (405, 256)
CAVE_HEALER = ("Happiny", (400, 199))
CAVE_GIVERS = (("Miner Dunsparce", (396, 204)), ("Miner Machoke", (397, 196)))
# Wailmer waits in the water at (401, 178), three tiles from the nearest dry one, so she cannot be asked like the others.
CAVE_BOSS = (404, 249)                         # Steelix, level 30
# Aggron walked from (374, 167) to (377, 167) on 2026-12-26 at 23:18 and took all of Roselia's health in one round. There is a
# way 8 tiles from him to everywhere else.
CAVE_DANGERS = CAVE_BOSS, (375, 167)
# Happy Forest, 75 steps from Aguaverde's healer. Its boss Vileplume stands far in the west, at (219, -21).
WOOD = 192, -72                                # the tile of the first cell in wood-ground.npy
WOOD_AREAS = ("HappyForest",)
WOOD_BOSS = (219, -21)
# Gravel Mountain, from the world map. Nobody has been there yet (2026-12-29), see mountain.py.
MOUNTAIN = 280, 26                             # the tile of the first cell in mountain-ground.npy
MOUNTAIN_AREAS = ("MountainRoad",)
YY, XX = np.mgrid[40:380:5, 82:821:5]
ROW = np.repeat(np.arange(YY.shape[0]), YY.shape[1])


def here(name):
    return bool(name) and (name == BEACH or "aguaverde" in name.casefold().replace(" ", "") or cave(name) or wood(name) or mountain(name))


def cave(name):
    return bool(name) and bool(re.search("glimmering|crystal ?cave", name, re.I))


def wood(name):
    return name == "Happy Forest"


def mountain(name):
    """Also in the corridor before the entrance, by the world map's areas."""
    return bool(name) and bool(re.search("gravel|mountain", name, re.I))


def region(name, tile=None):
    """(name of the ground file, its first tile, the map's areas) for a tile, or for the name on the screen."""
    if tile[0] >= 280 and 20 <= tile[1] <= 130 if tile else mountain(name):
        return "mountain", MOUNTAIN, MOUNTAIN_AREAS
    if tile[1] > 130 if tile else cave(name):
        return "cave", CAVE, CAVE_AREAS
    if tile[0] <= 282 and -70 <= tile[1] <= -8 if tile else wood(name):
        return "wood", WOOD, WOOD_AREAS
    return "coast", (X0, Y0), AREAS


@lru_cache(maxsize=8)
def ground(name="coast"):
    return np.load(Path(__file__).with_name(name + "-ground.npy"), allow_pickle=False)


def _light_free(frame):
    """(colors, usable) of every sampled pixel, without what light and weather do to a picture.

    Evening shades it from top to bottom, night darkens it, and rain grays it and draws thin upright lines. So every row
    is only compared with itself, and the middle one of five neighbors is taken. On 2026-12-23 at 13:47, in rain at dusk,
    the best tile had 0.13 of the old measure and was wrong.
    """
    a = np.asarray(frame.convert("RGB")).astype(np.float32)
    a = np.median(np.stack([a[40:380:5, 82 + i:821 + i:5] for i in (-2, -1, 0, 1, 2)]), 0).reshape(-1, 3)
    use = ~((np.abs(XX - 480) < 30) & (np.abs(YY - 240) < 30)).ravel()                             # our own creature
    if cave(frame.info.get("hud", {}).get("map")):
        # All ground in the cave is blue or green. Houses, crystals and creatures hid it: the right tile had 0.15 to 0.25.
        ground_ = use & (a[:, 0] < .55 * a[:, 2]) & (a[:, 1] > .4 * a[:, 2])
        if ground_.mean() > .4:
            use = ground_
    return a.astype(np.float64), use


def _rate(frame, cells, kinds_at, step=1, kinds=9):
    """[(share of the differences within each row that the ground explains, tile)], best first."""
    pixels, use = _light_free(frame)
    at = np.nonzero(use)[0][::step]
    pixels, row = pixels[at], ROW[at]
    rows = int(row.max()) + 1
    size = np.maximum(np.bincount(row, minlength=rows), 1).astype(float)
    pixels = pixels - np.stack([np.bincount(row, pixels[:, k], rows) / size for k in range(3)], 1)[row]
    spread = np.sqrt((pixels ** 2).mean(0))
    if spread.max() < .5:
        return []
    pixels = pixels / np.maximum(spread, .5)                               # rain takes most of one color's contrast
    total, found = (pixels ** 2).sum(), []
    for tile in cells:
        seen = kinds_at(tile, at)
        if seen is None:
            continue
        count = np.bincount(row * kinds + seen, minlength=rows * kinds).reshape(rows, kinds).astype(float)
        cross = np.diag(count.sum(0)) - (count.T / size) @ count
        sums = np.stack([np.bincount(seen, pixels[:, k], kinds) for k in range(3)], 1)
        found.append((float((sums * (np.linalg.pinv(cross, rcond=1e-6, hermitian=True) @ sums)).sum() / total),
                      (int(tile[0]), int(tile[1]))))
    return sorted(found, reverse=True)


@lru_cache(maxsize=4)
def _flat_view(rise):
    """(ground tile, tile of land raised by that many pixels) of every sampled pixel, as offsets from our own."""
    def tile(up):
        return (np.rint((XX - 480) / 64 + (YY + up - 256) / 32).astype(int).ravel(),
                np.rint((XX - 480) / 64 - (YY + up - 256) / 32).astype(int).ravel())
    return tile(0), tile(rise)


def _drawn(place, first):
    """kinds_at(tile, samples): the kind of ground that every sampled pixel shows from this tile."""
    if place == "wood":
        return _wood_kinds
    table = ground(place)
    # The mountain's raised land is taken to be as high as the coast's until somebody has seen it.
    # Raised land is drawn 28 pixels higher, above a wall, and the cave's rock 32 (measured on ten pictures of 2026-12-23).
    flat, top = _flat_view(32 if place == "cave" else 28)

    def look(offsets, tile, at):
        return table[np.clip(offsets[0][at] + tile[0] - first[0], 0, table.shape[0] - 1),
                     np.clip(offsets[1][at] + tile[1] - first[1], 0, table.shape[1] - 1)].astype(int)

    def kinds_at(tile, at):
        kinds = look(flat, tile, at)
        if place == "cave":                   # 1 and 2 are rock and the outside, 7 is their wall
            over = look(top, tile, at)
            return np.where((over == 1) | (over == 2), over, np.where((kinds == 1) | (kinds == 2), 7, kinds))
        return np.where(look(top, tile, at) == 1, 1, np.where(kinds == 1, 7, kinds))
    return kinds_at


def scores(frame, near=None, radius=3, only=None, keep=3):
    """[(share of the color differences that the ground explains, tile)], best first."""
    place, first, _ = region(frame.info.get("hud", {}).get("map"), near)
    table, kinds_at = ground(place), _drawn(place, first)
    stands = np.isin(table, {"wood": (0, 5, 8), "mountain": (0, 5), "cave": (0, 5, 6)}.get(place, (0,)))      # the cave's 5 and 6: teal floor and its rim

    def fits(tile):
        u, v = tile[0] - first[0], tile[1] - first[1]
        return (only is None or tile in only) and 0 <= u < table.shape[0] and 0 <= v < table.shape[1] and stands[u, v]
    if near is None:
        rough = _rate(frame, filter(fits, ((int(x) + first[0], int(y) + first[1]) for x, y in np.argwhere(stands))), kinds_at, 11)[:12]
        cells = {(x + i, y + j) for _, (x, y) in rough for i in (-1, 0, 1) for j in (-1, 0, 1)}
    else:
        cells = [(near[0] + i, near[1] + j) for i in range(-radius, radius + 1) for j in range(-radius, radius + 1)]
    return _rate(frame, filter(fits, cells), kinds_at)[:keep]


def plain(name, tile):
    """Nearly the whole view from this tile is one kind of ground, so a low score there means nothing."""
    place, first, _ = region(name, tile)
    return np.bincount(_drawn(place, first)(tile, np.arange(XX.size))).max() >= .8 * XX.size


def doubtful(frame, tile):
    """The ground around this tile should be recognizable in the picture, and it is not."""
    rows = scores(frame, tile, 0)
    if rows and rows[0][0] < .25:
        around = scores(frame, tile, 3)
        if _ahead(around) == tuple(tile):
            return False                      # a stall hides much of the ground, and still nothing around fits better
        # Walls and trees do the same in the forest. On 2026-12-27 at 03:10:33 she stood still for seven seconds between two
        # Cherrim and a Scyther, five steps from Vileplume, with .23 for the right tile and .06 for the next one.
        # On 2026-12-29 at 03:37:26 it was .21 against .10, and she stood on the right tile through two fights.
        if around[0][0] >= .15 and around[0][1] == tuple(tile) and all(s <= .5 * around[0][0] for s, _ in around[1:]):
            return False
    return (not rows or rows[0][0] < .25) and not plain(frame.info.get("hud", {}).get("map"), tile)


KOVE = -75, 205                                # the tile of the first cell in kove-ground.npy
KOVE_BEACH = range(-52, -37), range(220, 230)  # the strip of sand at Karp Kove where Wailmer waits


def kove_tile(frame):
    """The tile on Karp Kove's north beach from sand, water, grass and raised land, or None when it is not clear.

    The saved pictures of this strip are one row off: on 2026-12-23 they agreed to 0.93 with (-45,225), while the shore,
    the boulder at (-43,226) and the wall showed (-45,226), and the walk to Wailmer failed for half a minute."""
    table = ground("kove")
    cells = [(i, j) for i in KOVE_BEACH[0] for j in KOVE_BEACH[1] if table[i - KOVE[0], j - KOVE[1]] not in (2, 3)]
    rows = _rate(frame, cells, _drawn("kove", KOVE))
    return rows[0][1] if len(rows) > 1 and rows[0][0] >= .45 and rows[0][0] - rows[1][0] >= .025 else None


@lru_cache(maxsize=1)
def _wood_view():
    """(ground tile, tile of raised land, tiles whose tree crown covers it) for every sampled pixel, as offsets."""
    y, x = np.mgrid[40:380:5, 82:821:5].reshape(2, -1)

    def tile(x, y):
        return np.stack([np.rint((x - 480) / 64 + (y - 256) / 32), np.rint((x - 480) / 64 - (y - 256) / 32)]).astype(int)
    crowns = []
    for i in range(-20, 21):
        for j in range(-20, 21):
            over = ((x - 480 - 32 * (i + j)) / 33) ** 2 + ((y - 256 - 16 * (i - j) + 46) / 31) ** 2 <= 1
            if over.any():
                crowns.append((i, j, over))
    most = int(sum(over.astype(int) for *_, over in crowns).max())
    cover = np.full((most, 2, len(x)), 99)
    filled = np.zeros(len(x), int)
    for i, j, over in crowns:
        at = np.nonzero(over)[0]
        cover[filled[at], 0, at], cover[filled[at], 1, at] = i, j
        filled[at] += 1
    return tile(x, y), tile(x, y + 28), cover


@lru_cache(maxsize=1)
def _wood_maps():
    table, pad = ground("wood"), 24
    return np.pad(np.where(table == 6, 0, table), pad, mode="edge").astype(int), np.pad(table == 6, 128), pad


def _wood_kinds(tile, at):
    """What Happy Forest shows. Its trees stand exactly where the world map has them, and tell the tiles apart.

    Raised land is drawn 28 pixels higher, above a wall of stones."""
    wide, trees, pad = _wood_maps()
    (u0, v0), (u1, v1), cover = (part[..., at] for part in _wood_view())
    u, v = tile[0] - WOOD[0], tile[1] - WOOD[1]
    kinds, top = wide[u + u0 + pad, v + v0 + pad], wide[u + u1 + pad, v + v1 + pad]
    kinds = np.where((top == 1) | (top == 2), top, np.where((kinds == 1) | (kinds == 2), 3, kinds))
    kinds[trees[u + cover[:, 0] + 128, v + cover[:, 1] + 128].any(0)] = 6
    return kinds


def _leads(rows):
    """The best tile when it leads its neighbors and, by more, everything farther away.

    In the village tents and mats hide much of the ground: the right tile has .33 to .46 there, far ahead of the rest."""
    if len(rows) < 2 or rows[0][0] < .32 or rows[0][0] - rows[1][0] < .025:
        return None
    x, y = rows[0][1]
    far = [score for score, (a, b) in rows if max(abs(a - x), abs(b - y)) > 1]
    return rows[0][1] if not far or rows[0][0] - far[0] >= (.06 if rows[0][0] >= .45 else .11) else None


VIEW = (70, 40, 830, 380)                      # the part of the picture that is compared
VIEWS = (("village-view-321--45.png", (321, -45)), ("beach-view-394--58.png", LANDING),
         ("beach-view-382--66.png", (382, -66)))   # beside Mama Kingler


def _detail(gray):
    """Local contrast at half size: the same in morning, evening and night light."""
    from scipy.ndimage import uniform_filter
    gray = gray[::2, ::2].astype(np.float32)
    flat = gray - uniform_filter(gray, 15)
    spread = np.sqrt(np.maximum(uniform_filter(flat * flat, 41), 0))      # rounding can go a hair below zero
    flat /= np.maximum(spread, 2)
    return np.clip(flat, -2.5, 2.5)


@lru_cache(maxsize=4)
def _known(name):
    from PIL import Image
    with Image.open(Path(__file__).with_name("atlas") / name) as im:       # saved from (70, 20)
        return _detail(np.asarray(im.convert("L"))[VIEW[1] - 20:])


def by_view(frame, reach=10, near=None):
    """[(agreement, tile)] against saved views. In the village, buildings and mats hide the ground but are marks.

    near: only tiles up to 3 from this one."""
    gray = np.asarray(frame.convert("L"))[VIEW[1]:VIEW[3]]
    # Rain draws thin upright lines. The middle one of five neighbors is what they hide.
    now = _detail(np.median(np.stack([gray[:, VIEW[0] + i:VIEW[2] + i] for i in (-2, -1, 0, 1, 2)]), 0))
    now[80:116, 188:224] = 0                    # our own creature
    height, width = now.shape
    rows = []
    for name, tile in VIEWS:
        if near and max(abs(near[0] - tile[0]), abs(near[1] - tile[1])) > reach + 3:
            continue
        saved = _known(name)
        for i in range(-reach, reach + 1):
            for j in range(-reach, reach + 1):
                if near and max(abs(tile[0] + i - near[0]), abs(tile[1] + j - near[1])) > 3:
                    continue
                dx, dy = 16 * (i + j), 8 * (j - i) * -1
                if (width - abs(dx)) * (height - abs(dy)) < .4 * width * height:
                    continue
                old = saved[max(0, dy):height + min(0, dy), max(0, dx):width + min(0, dx)]
                new = now[max(0, -dy):height + min(0, -dy), max(0, -dx):width + min(0, -dx)]
                size = np.sqrt((old * old).sum() * (new * new).sum())
                rows.append((float((old * new).sum() / max(size, 1)), (tile[0] + i, tile[1] + j)))
    return sorted(rows, reverse=True)[:3]


def _clear(rows):
    return rows[0][1] if len(rows) > 1 and rows[0][0] >= .5 and rows[0][0] - rows[1][0] >= .15 else None


def locate(frame, sure):
    """The tile from the picture alone, or None."""
    if mountain(frame.info.get("hud", {}).get("map")):
        import mountain as mountain_
        if tile := mountain_.corridor(frame):
            return tile
    if region(frame.info.get("hud", {}).get("map"))[0] == "coast" and (tile := _clear(by_view(frame))):
        return tile
    return _leads(scores(frame, keep=None))


def nearby(frame, pos):
    """The tile, when the picture clearly shows one within a few tiles of where we think we are, else None."""
    if region("", pos)[0] == "wood":
        rows = scores(frame, pos, 3, keep=None)
        if (tile := _leads(rows)) or not rows or rows[0][1] == tuple(pos):
            return tile
        # Around Vileplume even the right tile has only .20 to .23. On 2026-12-30 from 12:35:59 she stood two tiles from where
        # the client believed, between his guards, and three more fights came before the walk was given up. The tile counts
        # when nothing around it and nothing in the whole forest comes close: right in all 18 such pictures.
        best, tile = rows[0]
        if best < .15 or any(s > .5 * best for s, _ in rows[1:]):
            return None
        every = scores(frame, keep=None)
        return tile if every and every[0][1] == tile and all(s <= .6 * best for s, _ in every[1:]) else None
    if tile := _clear(by_view(frame, near=pos)):
        return tile
    rows = scores(frame, pos, 2)
    return rows[0][1] if len(rows) > 1 and rows[0][0] >= .3 and rows[0][0] - rows[1][0] >= .04 else None


class Track:
    """Notice that we are several tiles from where we think we are.

    A fight can end tiles away from where it began. On 2026-12-23 at 04:50 the believed tile was 4 off for a minute:
    nearby() looks 2 tiles around, so nothing disagreed, and four steps led into the Dojo. A single picture often leaves
    neighbors tied, but the error stays the same while we walk, so the agreement of several pictures adds up.
    """
    REACH = 6

    def __init__(self):
        self.forget()

    def forget(self):
        self.total, self.weight, self.views = None, 0., 0

    def look(self, frame, pos):
        """The tile the pictures agree on when it is 2 or more from pos, else pos."""
        size = 2 * self.REACH + 1
        now = np.zeros((size, size))
        for score, (x, y) in scores(frame, pos, self.REACH, keep=None):
            now[x - pos[0] + self.REACH, y - pos[1] + self.REACH] = max(score, 0)
        if not now.any():
            return pos
        self.total = now if self.total is None else self.total * .7 + now
        self.weight, self.views = self.weight * .7 + 1, self.views + 1
        mean = self.total / self.weight
        i, j = np.unravel_index(int(mean.argmax()), mean.shape)
        off = int(i) - self.REACH, int(j) - self.REACH
        gain = mean[i, j] - mean[self.REACH, self.REACH]
        if max(map(abs, off)) < 2 or mean[i, j] < .3 or gain < (.15 if self.views > 1 else .22):
            return pos
        self.forget()
        return pos[0] + off[0], pos[1] + off[1]


# Daytime colors of the ground, cliffs, rocks and water, and of the creatures that live on the beach.
TERRAIN = ((224,200,136),(168,150,102),(76,76,76),(162,150,118),(112,112,112),(54,53,59),(214,192,148),(208,176,112),
           (216,176,104),(156,132,84),(129,140,195),(152,120,72),(144,144,128),(48,104,64),(176,120,64),(48,80,72),
           (208,152,80),(88,72,72),(184,160,104),(112,112,104),(56,48,72),(136,144,104),(104,96,88),(104,64,34),
           (184,152,88),(160,168,120),(136,128,104),(138,114,66),(104,112,72),(108,78,42),(90,60,30),(168,128,64),
           (126,96,48),(104,104,88),(76,188,219),(72,42,18),(126,96,54),(51,32,47),(108,84,36),
           (86,81,76),(62,57,60),(121,116,111))                                                              # a wall's shadow side
OUTLINE = ((24,24,24),(16,16,16),(8,8,8),(0,0,0))
REGULARS = ((176,48,16),(216,96,32),(240,120,56),(216,192,104),(240,240,160),(248,160,96),(112,80,16),        # Krabby
            (104,176,224),(56,128,192),(80,80,128),(144,208,248),(120,8,8),(200,48,24),(248,96,40),           # Totodile
            (240,232,248),(192,184,224),(96,96,96),(216,208,248),(136,136,136),(112,160,248),(48,80,136),     # Wingull
            (80,112,224),(136,88,16),(216,128,0),(248,168,48),
            (104,168,224),(72,128,192),(184,104,8),(192,232,192),(104,48,8),(128,208,248),(224,168,96),       # Wartortle
            (144,200,152),(248,216,112),(184,136,64),
            (160,128,56),(120,88,48),(240,216,176),(192,168,24),(240,208,88),(248,248,176),                   # Staryu
            (144,208,200),(96,168,152),(72,112,104),(176,232,184),(208,128,64),                               # Squirtle
            (104,72,56),(208,96,16),(248,120,24),(168,88,16),(200,168,104),(240,232,192),(144,112,72),        # Corphish
            (248,248,248))


@lru_cache(maxsize=1)
def _kinds():
    """1 for the ground, 2 for an outline, 3 for a creature that lives here, 0 for anything else."""
    table = np.zeros((64, 64, 64), np.uint8)
    axis = np.arange(64) * 4 + 2
    for kind, colors in ((3, REGULARS), (2, OUTLINE), (1, TERRAIN)):
        for color in colors:
            near = [np.abs(axis - v) <= 6 for v in color]
            table[np.ix_(*near)] = kind
    return table


def strangers(frame):
    """Tile offsets of large creatures that are none of the usual ones on the beach.

    Blastoise, Feraligatr and Starmie are bosses here. Whatever is large and not known, or far larger than the usual ones, is
    left alone. Characters count too, which only costs a small detour.
    """
    from scipy import ndimage
    from reef_light import bright
    colors = np.asarray(bright(frame).convert("RGB"))[:446, :830]
    a = colors >> 2
    kinds = _kinds()[a[..., 0], a[..., 1], a[..., 2]]
    body = kinds != 1
    for box in (np.s_[:25], np.s_[378:, :363], np.s_[320:, :70], np.s_[218:258, 456:498]):    # the last one is our own
        body[box] = False
    import own_sign
    own_sign.hide(body, frame)
    labels, _ = ndimage.label(ndimage.binary_opening(ndimage.binary_dilation(body), iterations=2))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        tall, wide = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if not (22 <= tall <= 80 and 22 <= wide <= 80):
            continue
        own = kinds[sl][(labels[sl] == i) & body[sl]]
        # Feraligatr shares most of his colors with Totodile and Wartortle. On 2026-12-30 at 18:37 he stood in the open for 15
        # seconds, only 11 to 16 % of him was unknown, and she walked up to him. He covers 1270 pixels, a Wartortle 450.
        huge = len(own) >= 850 and min(tall, wide) >= 38
        if len(own) < 330 or np.count_nonzero(own == 0) < .3 * np.count_nonzero(own != 2) and not huge:
            continue
        # Walls are gray in any light, and the bosses are not. At dawn on 2026-12-23 four wall corners counted as creatures:
        # 86 to 90 % of their unknown pixels were gray, against 34 % at most in anything that stood on the beach by day.
        new = colors[sl][(labels[sl] == i) & body[sl] & (kinds[sl] == 0)].astype(int)
        if len(new) and (new.max(axis=1) - new.min(axis=1) <= 22).mean() > .6:
            continue
        x, y = (sl[1].start + sl[1].stop) // 2, sl[0].stop - 2
        out.append((round((x + 4 - 480) / 64 + (y - 256) / 32), round((x + 4 - 480) / 64 - (y - 256) / 32)))
    return out


def crowd(frame):
    """Tile offsets of the usual creatures of the beach in the walking view."""
    if cave(frame.info.get("hud", {}).get("map")):
        import cave_look
        return [spot for spot, large in cave_look.figures(frame) or () if not large]
    if wood(frame.info.get("hud", {}).get("map")):
        import forest_look
        return [spot for spot, *_ in forest_look.creatures(frame)]
    if mountain(frame.info.get("hud", {}).get("map")):
        import mountain as mountain_
        return [spot for spot, _ in mountain_.creatures(frame)]
    from scipy import ndimage
    from reef_light import bright
    a = np.asarray(bright(frame).convert("RGB"))[:446, :830] >> 2
    body = _kinds()[a[..., 0], a[..., 1], a[..., 2]] == 3
    for box in (np.s_[:25], np.s_[378:, :363], np.s_[320:, :70], np.s_[218:258, 456:498]):    # the last one is our own
        body[box] = False
    import own_sign
    own_sign.hide(body, frame)
    labels, _ = ndimage.label(ndimage.binary_dilation(body))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        tall, wide = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        if 10 <= tall <= 48 and 10 <= wide <= 48 and np.count_nonzero(body[sl] & (labels[sl] == i)) >= 90:
            x, y = (sl[1].start + sl[1].stop) // 2, sl[0].stop - 2
            out.append((round((x + 4 - 480) / 64 + (y - 256) / 32), round((x + 4 - 480) / 64 - (y - 256) / 32)))
    return out


def in_view(u, v):
    """Whether somebody standing there would be drawn where creatures are looked for: not under the panels nor beyond the edge."""
    x, y = 480 + 32 * (u + v), 256 + 16 * (u - v)
    return 20 < x < 810 and 50 < y < (370 if x < 390 else 430)


def wild(pos, found):
    """Without the folk and the houses of Glimmering Camp. They are no danger, and some of them have to be visited."""
    import world
    return [(u, v) for u, v in found if world.area((pos[0] + u, pos[1] + v)) != CAVE_AREAS[1]]


def bosses(frame, pos):
    """Strangers standing where a wild creature can stand. The village's own characters are left out."""
    import world, world_routing
    if cave(frame.info.get("hud", {}).get("map")):
        # Steelix, Machamp, Aggron and Magnezone. We have no picture of them, but they are larger than those that live here.
        import cave_look
        return wild(pos, [spot for spot, large in cave_look.figures(frame) or () if large])
    if frame.info.get("hud", {}).get("map") != BEACH:
        return []
    known = [*(tile for _, tile in (*GIVERS, HEALER)), (329, -44), (382, -68), (394, -56)]      # something that always stands there, a crystal, the ferry
    found = []
    for u, v in strangers(frame):
        tile = pos[0] + u, pos[1] + v
        if world.area(tile) in ("AguaVerde", "HappyForest"):
            continue                          # villagers and buildings, or creatures of the forest, seen from the beach
        if world_routing.state(tile) in (1, 4) and all(abs(tile[0] - x) + abs(tile[1] - y) > 2 for x, y in known):
            found.append((u, v))
    return found


def wide_berth(pos, found, far=7):
    """Extra cost around a possible boss: walk 7 tiles around it where there is room. One 4 tiles away has caught us.

    far: up to that distance a tile costs a little more, so that of two ways as long as each other she takes the farther one."""
    risks = {}
    for u, v in found:
        for i in range(-far, far + 1):
            for j in range(-far, far + 1):
                away = abs(i) + abs(j)
                if away <= far:
                    tile = pos[0] + u + i, pos[1] + v + j
                    risks[tile] = risks.get(tile, 0) + ((60, 50, 40, 30, 20, 12, 6, 3)[away] if away <= 7 else 3)
    return risks


def doorsteps(pos):
    """A little extra cost right beside a building's entrance."""
    import world_routing
    return {(x + i, y + j): 8 for x, y in world_routing.DOORS if abs(x - pos[0]) + abs(y - pos[1]) <= 40
            for i in range(-2, 3) for j in range(-2, 3) if abs(i) + abs(j) <= 2}


def _store():
    folder = os.environ.get("PZ_RUN_DIRECTORY")
    return Path(folder).parent / "coast-tile.json" if folder else None


def keep(tile, walk=(0, 0)):
    """On open sand every tile looks alike, so a restart needs the last known one.

    walk: the steps about to be taken. The trainer can be paused before it sees where they ended.
    """
    try:
        if _store():
            _store().write_text(json.dumps([*tile, time.time(), *walk]), encoding="utf-8")
    except OSError:
        pass


def kept():
    """The last known tile of the last five minutes, or None."""
    try:
        x, y, at, *_ = json.loads(_store().read_text(encoding="utf-8"))
        return (x, y) if time.time() - at < 300 else None
    except (AttributeError, OSError, ValueError, TypeError):
        return None


def start(frame, sure):
    """(tile, what it is based on) for a fresh start."""
    try:
        x, y, at, *walk = json.loads(_store().read_text(encoding="utf-8"))
        du, dv = walk or (0, 0)
    except (AttributeError, OSError, ValueError, TypeError):
        x = None
    if x is not None and time.time() - at < 300 and frame is not None and wood(frame.info.get("hud", {}).get("map")):
        # A fight ends where it began or close by. The whole forest takes two to three seconds to compare, and on 2026-12-23
        # at 19:46 the next group had caught us 9 seconds after a fight.
        rows = scores(frame, (x + du, y + dv), 4, keep=None)
        if rows and rows[0][0] >= .5 and (tile := _leads(rows)):
            return tile, rows[:3]
    if frame is not None and mountain(frame.info.get("hud", {}).get("map")):
        import mountain as mountain_
        if tile := mountain_.corridor(frame):          # whatever was remembered: on 2026-12-30 it was the wrong side of the door
            return tile, scores(frame, tile, 1)
    if x is not None and time.time() - at < 300 and frame is not None and mountain(frame.info.get("hud", {}).get("map")):
        # The corridor before the entrance shows the same name, and its ground is that of the forest.
        rows = scores(frame, (x + du, y + dv), 5, keep=None)
        if rows and rows[0][0] >= .3 and rows[0][0] - next((s for s, t in rows if t != rows[0][1]), 0) >= .02:
            return rows[0][1], rows[:3]
    rows = scores(frame)
    if tile := locate(frame, sure):
        return tile, rows
    if x is None:
        return None, rows
    far = max(abs(du), abs(dv), 1)
    line = [(x + du * i // far, y + dv * i // far) for i in range(max(abs(du), abs(dv)) + 1)]      # a walk is straight
    if (time.time() - at < 3600 and len(rows) > 1 and rows[0][0] >= .15 and rows[0][0] - rows[1][0] >= .03
            and min(max(abs(rows[0][1][0] - a), abs(rows[0][1][1] - b)) for a, b in line) <= 3):
        # The best of all tiles on the beach lies beside the last known one: a fight or a step moved us that far.
        return rows[0][1], rows
    # On open sand neighbors score alike. When all the likely ones lie beside the last known tile, a wrong choice is
    # one tile off and gets corrected on the way. On 2026-12-23 at 06:38 she stood among wild creatures instead.
    likely = [tile for score, tile, *_ in rows if score >= rows[0][0] - .03]
    if (time.time() - at < 3600 and rows and rows[0][0] >= .3
            and all(min(max(abs(p - a), abs(q - b)) for a, b in line) <= 3 for p, q in likely)):
        return rows[0][1], rows
    fits = sorted((row for tile in line for row in scores(frame, tile, 0)), reverse=True)
    if (time.time() - at < 3600 and fits and rows and fits[0][0] >= rows[0][0] - .08
            and not doubtful(frame, fits[0][1])):         # a weak score proves nothing where there is something to see
        return fits[0][1], fits
    return None, rows


def _ahead(rows):
    """The best tile in the village, when it leads the next one by a fair part of its score, however low that is."""
    import world
    if len(rows) < 2 or rows[0][0] < .06 or rows[0][0] - rows[1][0] < max(.025, .12 * rows[0][0]):
        return None
    return rows[0][1] if world.area(rows[0][1]) == "AguaVerde" else None


class Steady:
    """The same tile was the best of the whole map in several looks in a row, but never by enough for a single look.

    On 2026-12-24 at 09:12 she stood half inside a stall. The right tile won 36 times with .26 to .21, and each time that
    counted as unknown. No wild creature lives in the village, so a wrong tile only costs a few steps there."""
    LOOKS = 3

    def __init__(self):
        self.tile, self.count = None, 0

    def look(self, rows):
        tile = _ahead(rows)
        self.count = self.count + 1 if tile and tile == self.tile else int(tile is not None)
        self.tile = tile
        return tile if self.count >= self.LOOKS else None


# The mean color of the small picture of the sky at the upper right, in 500 recorded pictures. Rain by day has another one.
SKIES = {"day": (188, 222, 164), "dusk": (211, 169, 133), "night": (141, 153, 116), "dawn": (241, 196, 97)}


def sky(frame):
    """day, dusk, night or dawn in the game, or None when the picture shows something else, such as rain."""
    seen = np.asarray(frame.convert("RGB"))[24:62, 857:956].reshape(-1, 3).mean(0)
    gap, name = min((float(np.abs(seen - color).sum()), name) for name, color in SKIES.items())
    return name if gap < 25 else None


def misplaced(tile, name=BEACH):
    import world
    areas = region(name)[2]
    return not any(world.area((tile[0] + i, tile[1] + j)) in areas for i in range(-3, 4) for j in range(-3, 4))


def cave_kinds():
    """Everybody met in Glimmering Cave. A quest about others is not for a round down there."""
    import cave_look
    from pathlib import Path
    zones = json.loads(Path(__file__).with_name("world-zones.json").read_text(encoding="utf8"))["zones"]
    cave = next(z for z in zones if z["name"] == "Glimmering Cave")
    return {*cave["spawns"], *cave["rare"], *cave_look.KINDS}


def for_a_person(pages):
    """The boss an open quest is about, unless a plan of its own exists for him, or None."""
    from rainbow_lodge import HUNTS, bosses_wanted, creatures, named_in
    return next((k for page in pages or () if "kill count" in (page or "").lower()
                 for k in sorted(named_in((page or "").lower().split("kill count")[-1]) & creatures()[0])
                 if k not in HUNTS or HUNTS[k].get("coast") and not bosses_wanted()), None)


def searched(kind):
    from rainbow_lodge import _walked, HUNTS
    return set(HUNTS[kind]["patrol"]) <= _walked


_nobody = {"until": 0.}                         # nobody was on Vileplume's place, so wait beside it until then


def lair(frame, pos):
    """The tile of the cave's or the forest's boss when he is near his place, or None. He is larger than the usual creatures.

    Vileplume is known by its looks since 2026-12-27, by day. Without it in sight she steps onto its place."""
    if wood(frame.info.get("hud", {}).get("map")):
        import forest_look
        far = lambda t: abs(t[0] - WOOD_BOSS[0]) + abs(t[1] - WOOD_BOSS[1])
        him = [spot for spot, name, _ in forest_look.creatures(frame) if name == "Vileplume"]
        near = [t for t in ((pos[0] + u, pos[1] + v) for u, v in him or forest_look.giants(frame)) if far(t) <= 6]
        if near:
            return min(near, key=far)
        if far(pos) == 0:
            _nobody["until"] = time.monotonic() + 60       # beaten a moment ago, or away
        return WOOD_BOSS if 0 < far(pos) <= 5 and time.monotonic() >= _nobody["until"] else None
    import cave_look
    near = [(pos[0] + u, pos[1] + v) for u, v in (spot for spot, large in cave_look.figures(frame, 200) or () if large)]
    near = [t for t in near if abs(t[0] - CAVE_BOSS[0]) + abs(t[1] - CAVE_BOSS[1]) <= 9]
    return min(near, key=lambda t: abs(t[0] - pos[0]) + abs(t[1] - pos[1]), default=None)


def seek_diglett(below):
    """Where the search for Diglett goes: through the cave when she is down there, else over Gravel Mountain. True for that one.

    By 2026-12-29 none was seen in 196 fights in the cave. The mountain is a guess and level 38 to 41, so the player has to
    switch it on: {"search_gravel_mountain": true} in the settings file."""
    import mountain as mountain_
    from rainbow_lodge import HUNTS, SEARCHES, setting
    there = not below and setting("search_gravel_mountain") and not mountain_.shut()
    HUNTS["Diglett"].clear()
    HUNTS["Diglett"].update(SEARCHES["mountain" if there else "cave"])
    return there


def plan(pages, below=False):
    """The creature to hunt for the quest in the journal, or None when we have no plan for it. below: in Glimmering Cave."""
    from rainbow_lodge import HUNTS, bosses_wanted, creatures
    text = " ".join(pages).lower()
    if "Diglett" in HUNTS:
        diglett = seek_diglett(below)
        if diglett and re.search(r"\bphanpy \d+\s*/", text):
            return "Phanpy"                       # the same round, and whoever has no name is looked at there as well
        if diglett and (shown := re.search(r"\bdiglett (\d+)\s*/\s*(\d+)", text)) and int(shown[1]) < int(shown[2]) and not searched("Diglett"):
            return "Diglett"
    if below:
        for page in pages:
            # Any "defeat so many of these" from the camp: same round, same healer. The journal names the kinds. "Cave
            # Infestation" with 5 Machop and 5 Tyrogue was the first, on 2026-12-24.
            kinds = re.findall(r"^\s*(?:Kill Count:\s*)?([A-Z][a-z]+)\s+\d{1,3}\s*/\s*\d{1,3}\s*$", page or "", re.M)
            # Never a boss, nor anybody we don't know as an ordinary wild one.
            if "kill count" in (page or "").lower() and kinds and kinds[0] not in HUNTS and set(kinds) <= creatures()[1] & cave_kinds():
                HUNTS[kinds[0]] = dict(HUNTS["Magnemite"], species=tuple(kinds))
    import mountain as mountain_
    for k, job in HUNTS.items():
        if job.get("mountain") and not job.get("boss") and mountain_.shut():
            continue
        if not job.get("coast") or bool(job.get("cave")) != below or job.get("boss") and not bosses_wanted():
            continue
        shown = re.search(rf"\b{k.lower()} (\d+)\s*/\s*(\d+)", text)
        # A search ends with its count, or when every corner was visited. The quest is handed in somewhere else.
        if shown and not (job.get("search") and (int(shown[1]) >= int(shown[2]) or searched(k))):
            return k
    return None


def play(game, attempts=24):
    """Heal in the village, then ask its quest givers. Ends in the village, with any new quest recorded."""
    import fast_io
    import rainbow_lodge as lodge
    from campaign_state import completed_names
    last = None                               # who gave the quest just finished: ask there first for the next one
    for attempt in range(attempts):
        try:
            lodge.finish_fight(game)
            if not here(fast_io._raw_snap().info.get("hud", {}).get("map")):
                return False                  # a lost fight led back to another healer
            if lodge.training_goal() and not cave(fast_io._raw_snap().info.get("hud", {}).get("map")):
                lodge.train(game)
                if lodge.training_goal():
                    continue                  # the settings file now asks for the other place, or two hours are over
                return False
            pages = game.read()
            if pages is None:
                raise lodge.Lost("The quest journal could not be read.")
            below = cave(fast_io._raw_snap().info.get("hud", {}).get("map"))
            wanted = plan(pages, below)
            if below and lodge.about(pages, "pink crystal"):
                import pink_coral
                if not pink_coral.gather(game, pages, "pink crystal"):
                    return False
                last = pink_coral.KINDS["pink crystal"]["giver"][0]
                continue
            if not wanted and (boss := for_a_person(pages)):
                # Bosses are for the person to decide. She waits beside the healer, and nobody is asked for more.
                lodge.heal(game)
                raise lodge.Choice(f"The open quest is against the boss {boss}. Please have a look.")
            if wanted:
                if lodge.hunt(game, wanted, pages):
                    last = lodge.HUNTS[wanted]["giver"][0]
                    continue
                return False
            if not last or lodge.weak():
                game.status(f"Walking to the healer in {'Glimmering' if below else 'Aguaverde Village'}")
                lodge.heal(game)
            open_ = lodge.titles(pages)
            if pages:                         # it stays open while we look for others
                game.event("quest without a plan", pages=pages)
                game.status("No plan yet for: " + " ".join(pages[0].split())[:200])
            fresh = []
            done = completed_names(game.read(completed=True) or []) or []
            for name, tile in sorted(CAVE_GIVERS if below else GIVERS, key=lambda g: g[0] != last):
                if AFAR.get(name) in done and name != last:
                    continue
                game.status(f"Asking {name} about a quest")
                lodge.ask(game, name, tile)
                fresh = lodge.newer(game.read(), open_)
                if fresh:
                    game.event("new quest", giver=name, pages=fresh)
                    game.status("New quest: " + " ".join(fresh[0].split())[:200])
                    break
            if fresh and not below and plan(fresh):
                continue                      # we know how to do this one: start right away
            if fresh:
                return False
            lodge.heal(game)                  # wait beside the healer, not among wild creatures
            for giver, what in lodge._offers.items():
                game.event("decision needed", reason=f"{giver} offers {what}")
            game.event("no new quest from the village")
            return False
        except lodge.Choice as e:
            game.event("decision needed", reason=str(e))
            game.status(str(e))
            return False
        except lodge.Lost as e:
            game.event("coast walk stopped", reason=str(e), attempt=attempt + 1)
            game.status(str(e))
            if attempt and "starting tile" in str(e) and cave(fast_io._raw_snap().info.get("hud", {}).get("map")):
                return False                  # the view does not change while she stands there
        lodge.rest(4)
    return False
