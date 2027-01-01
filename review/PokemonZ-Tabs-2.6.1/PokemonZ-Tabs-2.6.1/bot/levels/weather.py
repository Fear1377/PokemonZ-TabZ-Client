"""Take the small flecks of a sandstorm, or of similar weather, out of a captured picture.

The game draws such weather as one 64x64 pixel pattern, repeated over the whole view and moving. So the flecks are found by
laying all repeats on top of each other, whatever their colors are. An even tint stays: lighting.daylight() removes that.
On 2026-12-24 from 08:38 to 08:49 a sandstorm hid the position for eleven minutes, two tiles from the healer.
"""
import time

import numpy as np
from scipy.ndimage import uniform_filter1d

SIZE = 64
TOP, BOTTOM, RIGHT = 20, 446, 960              # the game view
CHAT = 381, 362                                # rows from here on are covered by the chat, up to that column
SIDE = 270, 829                                # rows above are covered at the right, by the map name or a fight's list
ROWS, COLUMNS = -(-(BOTTOM - TOP) // SIZE), -(-RIGHT // SIZE)
SHARE = .6                                     # of the repeats must show a fleck at this place
AGAIN = 1.5                                    # seconds between two looks while the weather is fine
LASTS = 30.                                    # after the last flecks every picture is looked at for this long

_checked = -9.
_seen = None


def _view():
    use = np.ones((BOTTOM - TOP, RIGHT), bool)
    use[CHAT[0] - TOP:, :CHAT[1]] = False
    use[:SIDE[0] - TOP, SIDE[1]:] = False
    return use


_USE = _view()


def _fold(values):
    whole = np.zeros((ROWS * SIZE, COLUMNS * SIZE), values.dtype)
    whole[:values.shape[0], :values.shape[1]] = values
    return whole.reshape(ROWS, SIZE, COLUMNS, SIZE).sum((0, 2), dtype=np.int32)


_SHOWN = _fold(_USE.astype(np.int16))
_Y, _X = np.mgrid[:BOTTOM - TOP, :RIGHT]
_HIDES = np.flatnonzero(_USE)


def keep_portraits(pixels, out):
    """Puts the portraits and bars of a fight back into the changed picture, in place.

    With six or more in a fight they reach below the rows that are left alone anyway. Changed along with the weather the
    sixth looked new in every picture: on 2026-12-26 from 18:05:41 on nobody was confirmed as the one acting for turns."""
    for top in range(256, 384, 32):                       # the sixth to the ninth, each in a white frame with a black rim
        if pixels[top:top + 32, 832].max() or pixels[top + 1:top + 31, 833].min() < 255:
            break
        out[top:top + 32, 832:930] = pixels[top:top + 32, 832:930]


def flecks(pixels):
    """64x64 mask of the pattern in the game view, or None in other weather."""
    red, green, blue = (pixels[TOP:BOTTOM, :RIGHT, k].astype(np.float32) for k in range(3))
    # In brightness and in color: a fleck is as bright as a light sky, and as yellow as sand.
    parts = (red + green + blue, 14), (red - green, 9), (red + green - 2 * blue, 18)
    odd = np.zeros(_USE.shape, bool)
    # Each pixel against the mean of its row nearby. Edges of the map do this in some repeats, flecks in nearly all.
    for part, least in parts:
        apart = part - uniform_filter1d(part, 31, axis=1)
        # The flecks move that mean as well, by about the same amount everywhere.
        apart -= uniform_filter1d(np.median(apart[:, ::7], axis=1), 31)[:, None]
        odd |= np.abs(apart) > least
    mask = _fold((odd & _USE).astype(np.int16)) >= SHARE * _SHOWN
    if not .02 <= mask.mean() <= .5:
        return None
    # The game's own floor repeats as well, but every tile looks the same half a tile further on.
    if (mask & np.roll(mask, (16, 32), (0, 1))).sum() > .6 * mask.sum():
        return None
    # Once more, only against neighbors without a fleck. That leaves the flecks themselves.
    clean = (~np.tile(mask, (ROWS, COLUMNS))[:BOTTOM - TOP, :RIGHT] & _USE).astype(np.float32)
    beside = np.maximum(uniform_filter1d(clean, 31, axis=1), 1e-3)
    odd[:] = False
    for part, least in parts:
        odd |= np.abs(part - uniform_filter1d(part * clean, 31, axis=1) / beside) > least
    shown = _fold((odd & _USE).astype(np.int16))
    mask = shown >= SHARE * _SHOWN
    # Flecks show in every repeat: 1.0 of them in both storms and .93 in rain. Rows of trees in a forest came to .62.
    return mask if (shown >= .85 * _SHOWN).sum() >= .5 * mask.sum() else None


def _sources(mask):
    """For every pixel of the pattern, the offset of the closest one without a fleck."""
    from scipy import ndimage
    wide = np.tile(ndimage.binary_dilation(np.tile(mask, (3, 3)))[SIZE:2 * SIZE, SIZE:2 * SIZE], (3, 3))
    y, x = ndimage.distance_transform_edt(wide, return_distances=False, return_indices=True)
    own = np.mgrid[:3 * SIZE, :3 * SIZE]
    middle = np.s_[SIZE:2 * SIZE, SIZE:2 * SIZE]
    return (y - own[0])[middle], (x - own[1])[middle]


def _uncovered(shown, beside, place):
    """The colors below the flecks. They let part of the ground through, and the same part everywhere.

    So each place of the pattern shows part * color + fleck. Both come from the repeats, where the pixels beside the flecks
    tell what is below. Where that does not work out, a fleck gets the color beside it.
    """
    order = np.argsort(place, kind="stable")
    starts = np.flatnonzero(np.diff(place[order], prepend=-1))
    size = np.diff(np.append(starts, len(place)))
    which = np.empty(len(place), int)
    which[order] = np.repeat(np.arange(len(starts)), size)
    repeat = np.empty(len(place), int)
    repeat[order] = np.arange(len(place)) - np.repeat(starts, size)

    def usual(values):
        """The middle one of each place's repeats, per color."""
        table = np.full((len(starts), 3, size.max()), np.inf, np.float32)
        table[which, :, repeat] = values
        table.sort(axis=2)
        return table[np.arange(len(starts)), :, size // 2]
    more, less = beside - usual(beside)[which], shown - usual(shown)[which]
    covered = (np.abs(usual(shown - beside)).max(1) > 4)[which]      # the rim of a fleck shows its ground unchanged
    beside = np.where(covered[:, None], beside, shown)
    telling = (np.abs(more) >= 20) & covered[:, None]
    if telling.sum() < 300:
        return beside
    # Its edge lets more through than its middle, so every place has its own part.
    at, color = np.nonzero(telling)
    ratio, owner = less[at, color] / more[at, color], which[at]
    usual_part = float(np.median(ratio))
    count = np.bincount(owner, minlength=len(starts))
    ratio = ratio[np.lexsort((ratio, owner))]
    enough = count >= 8
    middles = (np.cumsum(count) - count + count // 2)[enough]
    part = np.full(len(starts), usual_part)
    part[enough] = ratio[middles]
    part = part[which][:, None]
    clear_enough = part >= .15
    part = np.clip(part, .15, 1)
    rest = shown - part * beside
    middle = usual(rest)[which]
    near = (np.abs(rest - middle) <= 2).all(1)              # the mean of these is finer than whole color steps
    size = np.maximum(np.bincount(which, near), 1)
    fleck = np.stack([np.bincount(which, np.where(near, rest[:, k], 0)) / size for k in range(3)], 1)[which]
    below = (shown - np.where(np.bincount(which, near)[which, None] > 0, fleck, middle)) / part
    same = (np.abs(below - beside) <= 2.5 / part).all(1)              # rounding, divided by the part
    return np.where(same[:, None] | ~clear_enough | ~covered[:, None], beside, np.clip(np.rint(below), 0, 255))


RAIN = np.array((10, 20, 51))                  # added to .8 of every color
GROUND = np.array(((88, 144, 0), (80, 184, 24)))          # of the forest, and of the Meadow and Blue Nest Pass


# A streak shows half of what is below it plus one of these. Read on 2026-12-26 beside streaks on even ground.
STREAKS = np.array(((93, 109.3, 117.5), (107, 117.3, 121.5), (116, 121.3, 123.5)), np.float32)
REACH = 14                                     # rows from one sure piece of a streak to the next


def _streaks(view, light):
    """Takes the streaks out of the view of a rainy picture, in place."""
    high, width = view.shape[:2]
    # Under a streak nothing is darker than the streak on black ground. That leaves out most of the picture.
    least = (STREAKS[0] + RAIN / 2) * light - 2
    bright = (view[..., 0] > least[0]) & (view[..., 1] > least[1]) & (view[..., 2] > least[2])
    bright[:, :2] = bright[:, -3:] = False
    bright = np.flatnonzero(bright)
    flat = view.reshape(-1, 3)
    # One color at a time, blue first: that leaves few pixels for the other two. All at once took 37 ms of each picture.
    red, green, blue = (flat[:, k].astype(np.int16) for k in range(3))
    here = blue[bright]
    kind = np.zeros(high * width, np.int8)
    ground = np.zeros_like(flat)
    peak = np.zeros(high * width, bool)
    # Sure where both sides are alike and the middle is what a streak makes of them. Streaks are one or two pixels wide.
    for before, after in ((1, 1), (1, 2), (2, 1)):
        left, right = blue[bright - before], blue[bright + after]
        high_ = bright[here - np.maximum(left, right) > 9]
        for color in (red, green):
            high_ = high_[color[high_] - np.maximum(color[high_ - before], color[high_ + after]) > 9]
        peak[high_] = True
        some = bright[(np.abs(left - right) <= 2) & (np.abs(here - left) > 3)]
        for color in (red, green):
            some = some[np.abs(color[some - before] - color[some + after]) <= 2]
        for n, streak in enumerate(STREAKS * light, 1):
            hit = some[kind[some] == 0]
            for color, much in ((blue, streak[2]), (green, streak[1]), (red, streak[0])):
                hit = hit[np.abs(color[hit - before] / 2 + much - color[hit]) <= 2]
            kind[hit] = n
            ground[hit] = flat[hit - before]
    kind = kind.reshape(high, width)
    sure = kind > 0
    rows = np.arange(high, dtype=np.int16)[:, None]
    above = np.maximum.accumulate(np.where(sure, rows, np.int16(-999)), 0)
    below = np.minimum.accumulate(np.where(sure, rows, np.int16(9999))[::-1], 0)[::-1]
    # Between two pieces of the same streak there is streak as well, whatever it covers. Past its ends only what is
    # brighter than both sides belongs to it.
    rest = bright[~sure.flat[bright]]
    y, x = np.divmod(rest, width)
    up, down = y - above[y, x], below[y, x] - y
    near = np.minimum(up, down) <= 3 * REACH
    rest, y, x, up, down = rest[near], y[near], x[near], up[near], down[near]
    first, last = kind[above[y, x].clip(0), x], kind[below[y, x].clip(0, high - 1), x]
    held = (up + down <= REACH) & (first == last) | peak[rest]
    rest, which = rest[held], np.where(up <= down, first, last)[held]
    covered = 2 * (flat[rest] - STREAKS[which - 1] * light)
    held = (covered >= RAIN * light - 4).all(1)
    flat[sure.ravel()] = ground[sure.ravel()]
    flat[rest[held]] = np.clip(np.rint(covered[held]), 0, 255)


def rain(pixels):
    """The game view without rain, or None when there is none that can be measured.

    Rain shows .8 of each color plus RAIN, and morning or evening darkens the result. So the lowest blue anywhere, that of
    the many colors without any, tells how much was added. Found by the watcher on 2026-12-26 in the fights from 18:00 on,
    in which looking took .45 s for each picture and whole turns ran out."""
    sample = pixels[24:320:4, 70:829:3].reshape(-1, 3)
    count = np.bincount(sample[:, 2], minlength=256)
    often = np.flatnonzero(count >= .04 * len(sample))
    # A little may be darker: figures in the middle of an attack are drawn over the rain.
    if not len(often) or not 20 <= often[0] <= 52 or count[:often[0]].sum() > .03 * len(sample):
        return None
    lowest = int(often[0])
    added = lowest / 51 * RAIN
    if ((sample[:, 0] < added[0] - 1.5) | (sample[:, 1] < added[1] - 1.5)).mean() > .03:
        return None
    table = np.clip(np.rint((np.arange(256)[:, None] - added) / .8), 0, 255).astype(np.uint8)
    key = sample.astype(np.uint32) @ np.array((65536, 256, 1), np.uint32)
    colors, amount = np.unique(key, return_counts=True)
    common = colors[np.argsort(amount)[-8:]]
    common = np.stack([table[common >> shift & 255, k] for k, shift in enumerate((16, 8, 0))], 1).astype(np.float32)
    light = common[:, 1:2] / GROUND[:, 1]                      # how bright each common color would be as each ground
    if not ((light > .3) & (light < 1.1) & (np.abs(common[:, None] - light[..., None] * GROUND).max(2) <= 3)).any():
        return None
    shown = np.ascontiguousarray(pixels[TOP:BOTTOM, :SIDE[1]]).copy()
    _streaks(shown, lowest / 51)
    view = np.stack([table[shown[..., k], k] for k in range(3)], 2)
    out = pixels.copy()
    out[TOP:BOTTOM, :SIDE[1]] = view
    out[CHAT[0]:, :CHAT[1]] = pixels[CHAT[0]:, :CHAT[1]]
    return out, lowest


def clear(frame, now=None):
    """The same picture without flecks. Without such weather it is the same object, and most calls cost nothing."""
    global _checked, _seen
    now = time.monotonic() if now is None else now
    recent = _seen is not None and 0 <= now - _seen < LASTS
    if frame.size != (960, 608) or "flecks" in frame.info or not recent and 0 <= now - _checked < AGAIN:
        return frame
    _checked = now
    pixels = np.asarray(frame.convert("RGB"))
    mask = flecks(pixels)
    if mask is None:
        return frame
    _seen = now
    from PIL import Image
    dy, dx = _sources(mask)
    at = _HIDES[(dy | dx)[_Y.flat[_HIDES] % SIZE, _X.flat[_HIDES] % SIZE] != 0]
    y, x = _Y.flat[at], _X.flat[at]
    source = (np.clip(y + dy[y % SIZE, x % SIZE], 0, BOTTOM - TOP - 1), np.clip(x + dx[y % SIZE, x % SIZE], 0, RIGHT - 1))
    good = _USE[source]
    out = pixels.copy()
    view = out[TOP:BOTTOM, :RIGHT]
    y, x = y[good], x[good]
    beside = view[source[0][good], source[1][good]].astype(np.float32)
    view[y, x] = _uncovered(view[y, x].astype(np.float32), beside, y % SIZE * SIZE + x % SIZE)
    keep_portraits(pixels, out)
    out = Image.fromarray(out)
    out.info.update(frame.info)
    out.info["flecks"] = round(float(mask.mean()), 3)
    return out
