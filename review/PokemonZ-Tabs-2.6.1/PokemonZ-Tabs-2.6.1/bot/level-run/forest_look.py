"""Creatures in Happy Forest, found as whatever is not grass, sand, tree, flower or stone.

Nobody had a picture of Scyther, Heracross or Gloom when this was written, so no list of their colors is needed. Kinds
that are known not to count are named by their colors and can be left alone. All colors are those of daylight.
"""
from functools import lru_cache
from pathlib import Path

import numpy as np

import opponents

GROUNDS = ((80, 184, 24), (224, 200, 136), (60, 138, 18), (168, 150, 102))   # grass, sand, and both on raised land
# Measured at the forest's edge on 2026-12-23 at 07:51, when the game's night showed exactly half of every color.
SCENERY = ((168, 196, 44), (162, 150, 118), (126, 168, 44), (94, 152, 44), (112, 112, 112), (214, 192, 148),
           (76, 76, 76), (208, 224, 46), (66, 58, 46), (132, 120, 64), (102, 86, 50), (156, 132, 84), (104, 132, 58),
           (54, 52, 58), (82, 112, 62), (162, 156, 78), (82, 94, 70), (112, 216, 16), (84, 162, 12), (64, 152, 32),
           (144, 144, 128), (48, 104, 64), (128, 140, 194), (216, 176, 104), (208, 176, 112), (48, 114, 24),
           (48, 80, 72), (88, 72, 72), (56, 48, 72), (112, 112, 104), (104, 96, 88), (90, 60, 30), (108, 78, 42),
           (138, 114, 66), (136, 128, 104), (126, 96, 48), (104, 112, 72), (248, 120, 240), (72, 42, 18),
           (16, 88, 32), (184, 176, 160), (126, 96, 54), (108, 84, 36), (224, 72, 200), (168, 152, 64),
           (160, 80, 152), (248, 176, 248), (248, 200, 248), (104, 136, 80), (48, 136, 56), (118, 174, 76),
           (80, 192, 96), (144, 168, 112), (208, 168, 6), (248, 184, 64), (60, 136, 48), (128, 168, 56), (112, 104, 24))
# Kinds seen here that no quest asks for.
OTHERS = {"Pachirisu": ((120, 176, 224), (240, 240, 240), (56, 64, 80), (136, 128, 144)),
          "Krabby": ((176, 48, 16), (240, 120, 56), (216, 192, 104)),
          "Staryu": ((160, 128, 56), (192, 168, 24), (240, 216, 176)),
          "Squirtle": ((144, 208, 200), (96, 168, 152), (184, 104, 8)),
          "Corphish": ((248, 120, 24), (208, 96, 16), (104, 72, 56)),
          "Chansey": ((248, 208, 208), (248, 168, 168), (240, 112, 112), (176, 64, 48)),
          "Cherrim": ((152, 104, 144), (120, 80, 112), (0, 160, 80)),
          "Vileplume": ((248, 96, 96), (232, 32, 56), (176, 24, 16), (88, 104, 120), (136, 144, 176)),
          "Venusaur": ((32, 136, 112), (80, 200, 168), (16, 80, 48), (128, 48, 0)),
          "Meganium": ((160, 224, 64), (96, 192, 64), (224, 160, 0)),
          "Scizor": ((240, 104, 24), (200, 64, 8), (128, 40, 8))}
# These roam the forest, no larger in the picture than the usual ones. Venusaur was at (262, -24) on 2026-12-27 at 02:26. Meganium
# stood at (228, -39) on 2026-12-30 at 12:42:09, half behind a tree and without a name, and both of ours fell. Scizor met her at
# (262, -44) on 2026-12-31 at 17:28:58, in plain view for 17 seconds and without a name, and took all her health before her first turn.
RED = "large and red"                          # what a creature of the forest is called that looks like a boss nobody has a picture of
BOSSES = ("Venusaur", "Meganium", "Scizor", RED)
MOUND = ((168, 120, 56), (96, 56, 32), (200, 152, 72))     # a heap of earth. It stood for a creature until 2026-12-24
# The four of the forest, in every picture of 2026-12-23 in which they stood in the open, by day and by night.
WOOD = opponents.MARKS
BESIDE = {(1, 0): (512, 272), (0, 1): (512, 240), (-1, 0): (448, 240), (0, -1): (448, 272)}      # tiles in the walking view
SMALL, LARGE = 12, 46                          # a boss is larger than that


def light(frame):
    """How much of daylight is left, from the color of the ground, or None."""
    a = np.asarray(frame.convert("RGB"))[30:376:3, 4:826:3].reshape(-1, 3).astype(np.int32)
    codes, n = np.unique(a @ (65536, 256, 1), return_counts=True)
    best = None
    for i in np.argsort(-n)[:6]:
        color = np.array([codes[i] >> 16, codes[i] >> 8 & 255, codes[i] & 255], float)
        for ground in GROUNDS[:2]:
            g = color[1] / ground[1]
            if .3 < g <= 1.02 and n[i] > .04 * len(a) and np.abs(color - np.array(ground) * g).max() <= 2:
                best = max(best or 0, min(g, 1.))   # raised land is a darker copy of the same ground
    if best is None or best == 1:
        return best
    # Every ground in sight is rounded to whole steps. Together they leave little room: .9 came out as .903 from the grass,
    # and then half of the creatures had colors nobody knows.
    low, high = best - .006, best + .006
    for i in np.argsort(-n)[:12]:
        color = np.array([codes[i] >> 16, codes[i] >> 8 & 255, codes[i] & 255], float)
        for ground in np.array(GROUNDS, float):
            if n[i] > .01 * len(a) and np.abs(color - ground * best).max() <= 2:
                lower, upper = max(low, ((color - .5) / ground).max()), min(high, ((color + .5) / ground).min())
                if lower <= upper:
                    low, high = lower, upper
    return min((low + high) / 2, 1.)


# Morning and evening blend one tone in, more toward the bottom, and always in the same shape. Measured on 2026-12-24 on one
# spot at dawn and by day: of 114 creatures read by day, only 61 were read the same at dawn.
TONES = ((255, 162, 72), (133, 11, 177))              # dusk on the beach, 2026-12-22 at 21:55


@lru_cache(maxsize=1)
def _slope():
    """The share of each tone in every row of the view. Dawn's grows a little faster, measured on 20 pictures of the forest."""
    here = Path(__file__).parent
    dawn = np.load(here / "dawn-slope.npy", allow_pickle=False)
    dusk = np.load(here.parent / "levels" / "low-gradient.npy", allow_pickle=False)[:446, 0]
    return [rows.astype(np.float32)[:, None, None] for rows in (dawn, dusk)]


def toned(frame, g):
    """(which tone, how much of it) morning or evening adds to the view, or None when it shows no more of the ground."""
    a = np.asarray(frame.convert("RGB"))[:446, :830].astype(np.float32)

    def undone(a, rows, tone, much):
        share = _slope()[tone][rows] * much
        return (a - share * np.array(TONES[tone], np.float32)) / (g * (1 - share))

    def ground(day, off=4):
        return sum(int((np.abs(day - np.array(c, np.float32)).max(-1) <= off).sum()) for c in GROUNDS)
    part = np.s_[290:446:4, 365:829:3]
    sample, rows = a[part], part[0]
    plain = ground(sample / g)
    much, tone = max(((much, tone) for tone in range(len(TONES)) for much in np.arange(.1, 1.31, .1)),
                     key=lambda fit: ground(undone(sample, rows, fit[1], fit[0])))
    if ground(undone(sample, rows, tone, much)) <= 1.15 * plain + 40:
        return None
    return tone, max((much + d for d in np.arange(-.06, .07, .02)), key=lambda m: ground(undone(sample, rows, tone, m), 1.5))


def daytime(frame, g):
    """(the view in daylight, how far its colors can be off): undo the darkness, and the tone of morning or evening."""
    a = np.asarray(frame.convert("RGB"))[:446, :830].astype(np.float32)
    fit = toned(frame, g)
    if fit:
        share = _slope()[fit[0]] * fit[1]
        day, step = (a - share * np.array(TONES[fit[0]], np.float32)) / (g * (1 - share)), 1 / (g * (1 - share))
    elif g > .995:
        return np.clip(a / g, 0, 255).astype(np.uint8), 0
    else:
        day, step = a / g, 1 / g
    return np.clip(day + .5 * step, 0, 255).astype(np.uint8), 4       # the game rounds down


@lru_cache(maxsize=1)
def _scenery():
    table, axis = np.zeros((64, 64, 64), bool), np.arange(64) * 4 + 2
    for color in GROUNDS + SCENERY:
        table[np.ix_(*(np.abs(axis - v) <= 7 for v in color))] = True
    return table


def creatures(frame):
    """[((u, v), known name or None, its main colors)], nearest first. Empty when the light cannot be told."""
    known = frame.info.get("_creatures")              # one walk step asks up to six times about the same picture
    if known and known[0] == id(frame):
        return list(known[1])
    found = _creatures(frame)
    frame.info["_creatures"] = id(frame), found
    return list(found)


def bosses(frame):
    """Tile offsets of the bosses that roam the forest."""
    return [spot for spot, name, _ in creatures(frame) if name in BOSSES]


def giants(frame):
    """Tile offsets of whatever is larger than the usual ones. Two that overlap look the same, so only a place tells a boss."""
    return [spot for spot, name, _ in _creatures(frame, giant=True) if name == "large"]


def among(day, mask, corner):
    """[(tile offset, name)] of the strong ones in a patch where several creatures overlap. corner: its (left, top) in the view.

    On 2026-12-30 at 12:11:13 a Scyther reached over a Sudowoodo beside Vileplume. Neither got a name, and the fight that
    followed cost 50 health. In 218 pictures nobody else had even one spot of all these colors."""
    out = []
    for name in ("Heracross", "Vigoroth", "Scyther", "Scizor"):
        marks = [(np.abs(day.astype(np.int16) - color).max(-1) <= 7) & mask for color in WOOD.get(name) or OTHERS[name]]
        if min(m.sum() for m in marks) < 25:
            continue
        rows, cols = np.nonzero(np.any(marks, 0))
        # Wider than one of them: two of a kind side by side.
        halves = [cols < cols.mean(), cols >= cols.mean()] if cols.max() - cols.min() > LARGE else [slice(None)]
        for half in halves:
            x = (cols[half].min() + cols[half].max() + 1) // 2 + corner[0]
            y = rows[half].max() + 2 + corner[1]
            out.append(((round((x + 4 - 480) / 64 + (y - 256) / 32), round((x + 4 - 480) / 64 - (y - 256) / 32)), name))
    return out


def _creatures(frame, giant=False):
    from scipy import ndimage
    g = light(frame)
    if g is None:
        return []
    day, off = daytime(frame, g)
    if "flecks" in frame.info:                    # a storm was taken out, and that leaves colors a little off as well
        off = 4
    codes = day >> 2
    body = ~_scenery()[codes[..., 0], codes[..., 1], codes[..., 2]]
    for box in (np.s_[:25], np.s_[376:, :363], np.s_[320:, :70], np.s_[218:256, 458:500]):      # the last one is our own
        body[box] = False
    import own_sign
    own_sign.hide(body, frame)
    labels, _ = ndimage.label(ndimage.binary_dilation(body, iterations=1))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        tall, wide = (s.stop - s.start - 2 for s in sl)
        if not giant and max(wide, tall) > LARGE and max(wide, tall) <= 2 * LARGE and min(wide, tall) >= SMALL:
            # Two that overlap. Which of the tiles beside us they stand on is all that matters: on 2026-12-23 at 19:46:09,
            # right after a fight, the way home led into a Gloom behind a Heracross.
            strong = [(spot, name) for spot, name in among(day[sl], (labels[sl] == i) & body[sl], (sl[1].start, sl[0].start))
                      if spot != (0, 0)]
            out += [(spot, name, list(WOOD.get(name) or OTHERS[name])) for spot, name in strong]
            for spot, (x, y) in BESIDE.items():
                if spot not in dict(strong) and (labels[y - 14:y - 1, x - 9:x + 10] == i).mean() >= .3:
                    out.append((spot, None, []))
        if giant:
            if LARGE < max(wide, tall) <= 100 and min(wide, tall) >= 2 * SMALL and (body[sl] & (labels[sl] == i)).sum() >= 600:
                x, y = (sl[1].start + sl[1].stop) // 2, sl[0].stop - 2
                out.append(((round((x + 4 - 480) / 64 + (y - 256) / 32), round((x + 4 - 480) / 64 - (y - 256) / 32)), "large", []))
            continue
        if not (SMALL <= wide <= LARGE and SMALL <= tall <= LARGE):
            continue
        own = day[sl][(labels[sl] == i) & body[sl]]
        # Creatures have multiples of 8 as colors, so what darkness and tone leave of them goes to the nearest one. On
        # 2026-12-24 at 09:51 half of 120 came back as 119, a step lower, and Heracross had no name at dawn.
        colors, n = np.unique(np.minimum(own.astype(np.int16) + off, 255) & 248, axis=0, return_counts=True)
        vivid = colors.max(1) >= 40
        if n.sum() < 90 or (n[vivid] >= 5).sum() < 3:
            continue
        top = np.argsort(-n * vivid)[:8]
        name = next((k for k, marks in OTHERS.items()
                     if all((np.abs(own.astype(int) - c).max(1) <= 7).sum() >= 4 for c in marks)), None) or opponents.by_look([colors[k] for k in top])
        if name is None:
            seen = {tuple(map(int, colors[k])) for k in top[:6]}
            name = next((k for k, marks in WOOD.items() if seen.issuperset(marks)), None)
            if name is None and seen.issuperset(MOUND):
                continue
            red = (own[:, 0] >= 144) & (own[:, 1] <= own[:, 0] // 2) & (own[:, 2] <= own[:, 0] // 2)
            # Scizor covers 590 to 909 of these pixels in the open, a third of them red. No other red one covers more than 431.
            if name is None and len(own) >= 500 and red.mean() >= .3:
                name = RED
        x, y = (sl[1].start + sl[1].stop) // 2, sl[0].stop - 2
        spot = round((x + 4 - 480) / 64 + (y - 256) / 32), round((x + 4 - 480) / 64 - (y - 256) / 32)
        if spot != (0, 0):
            out.append((spot, name, [tuple(map(int, colors[k])) for k in top[:6]]))
    return sorted(out, key=lambda c: abs(c[0][0]) + abs(c[0][1]))
