"""Who stands in Glimmering Cave, in the walking view.

The cave shows few colors, and always the same: dark blue and teal ground, gray walls, and crystals. Whatever has other
colors is somebody. Learned from the pictures of the first visit on 2026-12-24.
"""
import numpy as np

# Where the lowest pixel of a creature is drawn that stands on our own tile. In 550 pictures the walking ones had it at 248
# and the floating Magnemite at 240. With 256 it was a coin toss which of two tiles was named, and on 2026-12-24 at 13:37:43
# the Magnemite right beside her counted as standing on her own tile.
FEET = 246

GROUND = ((24,72,112), (24,64,96), (48,120,144), (48,112,136), (40,104,128), (48,114,138))
SCENERY = (
    (0,0,0), (12,32,48), (12,36,56), (16,16,16), (16,56,80), (20,48,60), (20,52,64), (21,50,62), (24,56,68),
    (24,57,69), (24,60,72), (24,64,96), (24,72,112), (32,88,112), (40,96,120), (40,97,121), (40,104,128),
    (40,160,184), (42,100,124), (42,101,125), (48,112,136), (48,114,138), (48,120,144), (48,128,136), (51,51,49),
    (56,128,144), (63,208,216), (64,112,136), (64,160,168), (68,68,68), (72,136,152), (72,144,152), (72,160,160),
    (72,160,176), (74,61,66), (80,120,136), (80,128,144), (80,152,160), (80,152,168), (80,176,192), (88,64,120),
    (88,160,168), (88,176,192), (96,168,176), (96,184,200), (96,192,200), (100,100,100), (104,192,200),
    (112,176,176), (112,184,192), (112,200,208), (112,200,216), (118,121,130), (120,184,184), (128,192,200),
    (128,208,208), (128,216,216), (136,192,208), (136,200,200), (136,200,208), (136,224,216), (144,120,176),
    (144,200,208), (144,208,208), (144,216,216), (152,158,171), (152,224,216), (154,151,135), (155,232,251),
    (160,200,216), (160,216,216), (168,208,216), (168,232,232), (176,216,216), (181,119,150), (184,168,216),
    (184,216,216), (193,125,152), (199,136,166), (200,176,168), (200,216,224), (200,232,232), (208,216,224),
    (216,166,195), (216,216,176), (216,224,224), (224,224,224), (224,224,232), (224,232,232), (227,183,209),
    (228,147,182), (228,172,205), (232,226,229), (232,232,232), (240,240,184),
    # The blue floor in the south. On 2026-12-27 at 21:43 a corner of it in view was "an unknown creature" that never moved.
    (48,72,120), (56,96,168))
_CODES = np.sort([(r << 16) | (g << 8) | b for r, g, b in {*SCENERY, *GROUND}])
_FLOOR = np.sort([(r << 16) | (g << 8) | b for r, g, b in GROUND])


def _among(code, colors):
    return colors[np.minimum(np.searchsorted(colors, code), len(colors) - 1)] == code


# What only this kind shows, of all that was seen in the cave. A quarter of the colors is enough: they turn as they walk.
KINDS = {
    "Magnemite": ((208,240,216), (176,208,184), (144,184,152), (96,128,104), (232,32,8), (152,0,16), (48,0,168), (48,128,168)),
    "Machop": ((184,224,192), (152,192,160), (112,152,120), (32,80,48), (96,104,16), (232,240,112), (160,168,40), (248,56,56)),
    "Tyrogue": ((239,173,255), (206,132,206), (132,49,90), (206,99,41), (173,99,156), (238,238,238), (115,0,0), (181,49,0)),
    "Meditite": ((200,192,192), (232,224,224), (144,120,120), (96,144,200), (72,88,112), (72,112,168), (136,184,240)),
    "Riolu": ((72,152,232), (24,80,120), (40,112,176), (56,56,56), (16,40,64), (128,128,128)),
    "Cleffa": ((248,192,168), (240,152,136), (96,32,24), (208,104,88), (160,72,64), (80,48,0), (104,72,48), (160,104,0)),
    "Aron": ((216,200,200), (8,8,8), (64,64,72), (184,168,168), (152,136,136), (112,112,112), (112,184,240)),
    "Whismur": ((224,160,192), (128,64,64), (224,96,192), (192,96,128), (128,96,0), (224,160,64), (192,128,0), (96,32,64))}
# The bosses we have pictures of. Magnezone's are from 2026-12-27, 21:19: 557 to 616 pixels, and the same colors from all sides.
BOSSES = {
    "Magnezone": ((240,200,64), (160,136,40), (80,64,16), (80,88,112), (120,128,160), (152,168,200), (200,200,208), (48,56,72))}
# The bodies of those kinds have 92 to 295 pixels, Machop and Tyrogue at most 211. Whoever has more is somebody else, such
# as the boss Machamp, who may well have a Machop's colors.
LARGEST = {"Machop": 240, "Tyrogue": 240}


def figures(frame, widest=84):
    """[(tile offset, whether it is large)] of everybody in sight, or None when the picture has another light than ours."""
    found = _seen(frame, widest)
    return found if found is None else [(spot, large) for spot, large, _ in found]


def boss_names(frame):
    """{tile offset: name} of the bosses in sight that we have pictures of."""
    return {spot: name for spot, large, colors in _seen(frame) or () if large and (name := _name(colors, BOSSES))}


def _name(colors, kinds=KINDS):
    """Which kind these pixels belong to, or None."""
    best = None
    for name, palette in kinds.items():
        here = [int((colors == ((r << 16) | (g << 8) | b)).sum()) for r, g, b in palette]
        if sum(n > 0 for n in here) >= 5 and sum(here) >= 25 and (best is None or sum(here) > best[0]):
            best = sum(here), name
    return best and best[1]


def kind(frame, names):
    """Tile offsets of everybody of these kinds, nearest first."""
    out = []
    for spot, large, colors in _seen(frame) or ():
        if large:
            continue                               # the boss Magnezone may well have the same colors
        who = _name(colors)
        # A kind nobody has a picture of yet can only be one of those we cannot name.
        if len(colors) <= LARGEST.get(who, 300) and (who in names if who else set(names) - set(KINDS)):
            out.append(spot)
    return sorted(out, key=lambda spot: abs(spot[0]) + abs(spot[1]))


def unnamed(frame):
    """Tile offsets of the usual-sized ones that nobody has taught us yet."""
    return [spot for spot, large, colors in _seen(frame) or () if not large and _name(colors) is None]


def _seen(frame, widest=84):
    from scipy import ndimage
    code = np.asarray(frame.convert("RGB"))[:446, :830].astype(np.int32) @ np.array((65536, 256, 1))
    if _among(code[26:320, 70:], _FLOOR).mean() < .15:
        return None
    body = ~_among(code, _CODES)
    for box in (np.s_[:26], np.s_[378:, :363], np.s_[320:, :70], np.s_[216:258, 456:498]):      # the last one is our own
        body[box] = False
    import own_sign
    own_sign.hide(body, frame)
    labels, _ = ndimage.label(ndimage.binary_dilation(body))
    out = []
    for i, sl in enumerate(ndimage.find_objects(labels), 1):
        tall, wide = sl[0].stop - sl[0].start, sl[1].stop - sl[1].start
        count = np.count_nonzero(body[sl] & (labels[sl] == i))
        # Those that live here have 180 to 250 pixels. Buildings and carpets of the camp are far larger than any creature.
        if count < 90 or min(tall, wide) < 10 or max(tall, wide) > widest:
            continue
        x, y = (sl[1].start + sl[1].stop) // 2, sl[0].stop - 2
        colors = code[:446, :830][sl][body[sl] & (labels[sl] == i)]
        # A boss half behind a wall or the edge of the view is no larger than the others.
        out.append(((round((x + 4 - 480) / 64 + (y - FEET) / 32), round((x + 4 - 480) / 64 - (y - FEET) / 32)),
                    bool(count >= 330 or max(tall, wide) > 32 or _name(colors, BOSSES)), colors))
    return out
