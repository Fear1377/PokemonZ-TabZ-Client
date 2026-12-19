"""Locate ready Moon Flowers on the current Mellow Meadow tile grid."""
from pathlib import Path

import numpy as np
from PIL import Image

import nav

REFERENCE = Path(__file__).resolve().parent.parent / "level-run" / "flower-later.png"
# Start near the village, then use confirmed meadow harvest areas in both directions.
TOUR = [(4, 12), (7, 16), (5, 23), (7, 30), (3, 39), (6, 47), (3, 51),
        (-23, -14), (-25, -16), (-28, -18), (-30, -16), (-33, -19), (-34, -22)]


def petals(pixels):
    rgb = np.asarray(pixels, dtype=np.int16)
    red, green, blue = np.moveaxis(rgb, -1, 0)
    return (blue > red + 16) & (blue > green + 5) & (blue > 95) & (red > 40)


with Image.open(REFERENCE) as reference:
    CORE = petals(reference.convert("RGB").crop((661, 151, 684, 169)))


def point(position, tile):
    dx, dy = nav.px(tile[0] - position[0], tile[1] - position[1])
    return 480 + dx, 256 + dy


def present(mask, position, tile):
    x, y = point(position, tile)
    if not (55 < x < 816 and 88 < y < 373):
        return False
    patch = mask[y-9:y+9, x-11:x+12]
    return np.count_nonzero(patch & CORE) >= 65 and np.count_nonzero(patch ^ CORE) < 77


def seen(frame, position, ignore):
    mask = petals(frame)
    r, u = position
    return [
        tile for dr in range(-10, 11) for du in range(-10, 11)
        if (tile := (r+dr, u+du)) not in ignore and present(mask, position, tile)
    ]
