"""Undo evening and sunset shading of the reef floor or the beach, so daytime colours can be compared."""
import numpy as np
from PIL import Image

FLOOR = np.array([136, 224, 160], np.float32)
SAND = np.array([224, 200, 136], np.float32)
SHADE = np.array([168, 150, 102], np.float32)     # the sand nobody can walk on
DUSK = np.array([138, 0, 170], np.float32)        # measured on the beach on 2026-12-22 between 21:54 and 21:58


def ground_of(frame):
    """The daytime color of the ground here: the sand on the beach, else the reef's floor."""
    return SAND if frame.info.get("hud", {}).get("map") in ("Pinchin' Sands", "AguaVerde Village") else FLOOR


def _gain(frame):
    """How bright the floor is compared with daytime (1.0), or None when the floor is not in view."""
    ground = ground_of(frame)
    a = np.asarray(frame.convert("RGB"))[40:380:3, 82:821:3].reshape(-1, 3)
    codes, n = np.unique((a.astype(np.int32) * (65536, 256, 1)).sum(1), return_counts=True)
    found = []                                # out-of-bounds floor is a darker copy, so keep the brightest match
    for i in np.argsort(-n)[:12]:
        c = np.array([codes[i] >> 16, codes[i] >> 8 & 255, codes[i] & 255], np.float32)
        g = float(c[1] / ground[1])
        if n[i] > len(a) * .04 and .3 < g < 1.06 and np.abs(c - ground * g).max() <= 3:
            found.append(g)
    if not found:
        return None
    return 1.0 if max(found) >= .985 else max(found)


SUNSET = np.array([255, 160, 70], np.float32)     # sunset adds this colour, more towards the bottom of the view


ROCK = .697                                   # the top of the rock is the floor's colour, this much darker


def _tints(frame, g):
    """(floor brightness, the walkable floor's colour on every screen row), or two Nones.

    Sunset shades the view from top to bottom.
    """
    if g is None:
        return None, None
    a = np.asarray(frame.convert("RGB")).astype(np.int32)
    rows, modes = list(range(28, 446, 6)), []
    for y in rows:
        c = a[y, (82 if y < 380 else 366):821]
        codes, n = np.unique(c[:, 0] * 65536 + c[:, 1] * 256 + c[:, 2], return_counts=True)
        keep = codes[n >= max(14, len(c) * .03)]
        modes.append(np.stack([keep >> 16, keep >> 8 & 255, keep & 255], 1).astype(np.float32))
    base = ground_of(frame) * g
    hits = [i for i, m in enumerate(modes) if len(m) and np.abs(m - base).max(1).min() <= 3]
    if not hits:
        return None, None
    first = hits[len(hits) // 2]
    out = np.zeros((len(rows), 3), np.float32)
    for order in (range(first, len(rows)), range(first, -1, -1)):
        now, gap = base, 0
        for i in order:                           # neighbouring rows differ by a level or two, the dark floor by 35
            m = modes[i]
            off = np.abs(m - now).max(1) if len(m) else np.array([99.])
            if off.min() <= 4 + min(gap, 5) * 1.6:
                now, gap = m[int(off.argmin())], 0
            else:
                gap += 1
            out[i] = now
    if g / ROCK <= 1.06 and ground_of(frame) is FLOOR:
        # At the edge of the map nearly all of the view is rock. A lighter partner of the tracked colour
        # on several rows shows that this is the rock, and that the partner is the floor.
        mix = np.clip((out[:, :1] - base[0]) / (SUNSET[0] - base[0]), 0, .8)
        floor = SUNSET * mix + (out - SUNSET * mix) / ROCK
        shown = [i for i, m in enumerate(modes) if len(m) and np.abs(m - floor[i]).max(1).min() <= 5]
        if len(shown) >= 3:
            g, out = min(g / ROCK, 1.0), floor
            for i in shown:
                out[i] = modes[i][int(np.abs(modes[i] - floor[i]).max(1).argmin())]
    y = np.arange(frame.height)
    return g, np.stack([np.interp(y, rows, out[:, k]) for k in range(3)], 1).astype(np.float32)


_last = [None, None, None]                    # the light of the latest picture; one check asks for it several times


def _sloped(frame):
    """(brightness, the sand's color on every row) from the measured course of dawn and dusk down the view, or None.

    Reading it row by row needs sand on every row. On 2026-12-24 at 10:49:44, at the edge of the forest, grass covered most of
    the view. Two rocks kept the color of dawn, counted as unknown creatures, and she went home because of them."""
    import forest_look
    g = forest_look.light(frame)
    fit = g and forest_look.toned(frame, g)
    if not fit:
        return None
    share = (forest_look._slope()[fit[0]] * fit[1]).reshape(446, -1)[:, :1]
    share = np.concatenate([share, np.repeat(share[-1:], frame.height - 446, 0)])
    return g, (SAND * g * (1 - share) + share * np.array(forest_look.TONES[fit[0]], np.float32)).astype(np.float32)


def _shown(frame, rows, g):
    """How much sand the view shows if it has this color on every row: walkable sand, and the darker sand behind it.

    On 2026-12-30 at 18:12 only dark sand lay at the bottom of the view. The color followed row by row stopped there, nothing
    told it from the right one, and a rock became an unknown creature."""
    if rows is None:
        return 0
    lit = SAND * g
    mixes = []
    for tone in (DUSK, SUNSET):
        way = tone - lit
        mix = np.clip((rows - lit) @ way / (way @ way), 0, .8)[:, None]
        mixes.append((float(np.abs(lit + mix * way - rows).sum()), len(mixes), mix))
    dark = rows - (SAND - SHADE) * g * (1 - min(mixes)[2])
    a = np.asarray(frame.convert("RGB"))[28:446:3, 82:821:3].astype(np.float32)
    seen = np.zeros(a.shape[:2], bool)
    for color in (rows, dark):
        seen |= np.abs(a - color[28:446:3, None]).max(2) <= 4
    seen[118:, :96] = False                       # the panel in the lower left corner
    return int(seen.sum())


def _light(frame):
    if _last[0] is not frame:
        g = _gain(frame)
        seen, rows = _tints(frame, g)
        if ground_of(frame) is SAND and (rows is None or np.abs(rows - SAND).max() > 2):
            other = _sloped(frame)
            if other and _shown(frame, other[1], other[0]) > 1.05 * _shown(frame, rows, seen or g or 1):
                seen, rows = other
        _last[:] = frame, seen or g, rows
    return _last


def gain_of(frame):
    return _light(frame)[1]


def tints(frame):
    return _light(frame)[2]


def bright(frame):
    """The frame in daytime colours (within a few levels of rounding)."""
    t = tints(frame)
    ground = ground_of(frame)
    if t is None or np.abs(t - ground).max() <= 2:
        return frame
    a = np.asarray(frame.convert("RGB")).astype(np.float32)
    if ground is SAND:
        # Dusk adds purple here and dawn the same orange as on the reef, both more towards the bottom. On 2026-12-23 at 18:21
        # orange was taken for purple, the lower third of the sand became unknown, and a Boss Starmie standing there with it.
        g = gain_of(frame)
        fits = []
        for tone in (DUSK, SUNSET):
            way = tone - SAND * g
            mix = np.clip(1 - t[:, 1] / (SAND[1] * g) if tone is DUSK else (t - SAND * g) @ way / (way @ way), 0, .8)
            fits.append((float(np.abs(SAND * g + mix[:, None] * way - t).sum()), len(fits), tone, mix))
        _, _, tone, mix = min(fits, key=lambda fit: fit[:2])
        mix = mix[:, None, None]
        a = (a - tone * mix) / (g * (1 - mix))
    else:
        g = gain_of(frame)
        mix = np.clip((t[:, 0] - FLOOR[0] * g) / (SUNSET[0] - FLOOR[0] * g), 0, .8)[:, None, None]
        a = (a - SUNSET * mix) / (g * (1 - mix))
    out = Image.fromarray(np.clip(np.rint(a), 0, 255).astype(np.uint8))
    out.info.update(frame.info)
    return out


def floor_mask(frame):
    t = tints(frame)
    if t is None:
        return None
    a = np.asarray(frame.convert("RGB"))[40:380, 82:821][::5, ::5].astype(np.float32)
    return (np.abs(a - t[40:380:5, None]).max(2) <= 7).astype(np.float32).ravel()
