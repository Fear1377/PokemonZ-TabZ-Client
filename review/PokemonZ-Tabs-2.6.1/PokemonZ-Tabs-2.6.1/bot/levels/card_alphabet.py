"""Decode complete native move titles using the bundled bitmap alphabet."""

from functools import lru_cache
import json
from pathlib import Path
import re

import numpy as np


WIDTH, HEIGHT = 107, 18


def _letter_key(mask):
    rows = np.flatnonzero(mask.any(axis=1))
    trimmed = mask[rows[0]:rows[-1]+1]
    return trimmed.shape, np.packbits(trimmed).tobytes()


def _index(pairs):
    """Any conflicting spelling or glyph is unusable."""
    index = {}
    for key, label in pairs:
        if key in index and index[key] != label:
            index[key] = ""
        else:
            index[key] = label
    return index


@lru_cache(maxsize=1)
def _tables():
    data = json.loads(Path(__file__).with_name("card-alphabet.json").read_text(encoding="utf-8"))
    letters = []
    for label, patterns in data["letters"].items():
        for pattern in patterns:
            mask = np.array([list(row) for row in pattern.split("/")]) == "1"
            letters.append((_letter_key(mask), label))
    titles = _index((re.sub("[^a-z0-9]", "", title.casefold()), title) for title in data["titles"])
    return _index(letters), titles


@lru_cache(maxsize=128)
def _decode(bits):
    ink = np.unpackbits(np.frombuffer(bits, dtype=np.uint8), count=WIDTH*HEIGHT).reshape(HEIGHT, WIDTH)
    occupied = ink.any(axis=0)
    rows = np.flatnonzero(ink.any(axis=1))
    if not len(rows) or rows[0] < 1 or rows[-1] >= HEIGHT-1 or rows[-1]-rows[0] < 8:
        return ""
    starts = np.flatnonzero(occupied & ~np.r_[False, occupied[:-1]])
    ends = np.flatnonzero(occupied & ~np.r_[occupied[1:], False]) + 1
    # The native titles are centered slightly left of the click point. Reject
    # clipped prefixes or suffixes even if the remaining word is a real move.
    center = (starts[0]+ends[-1]-1)/2 - WIDTH//2
    if starts[0] == 0 or ends[-1] == WIDTH or not -7 <= center <= 3:
        return ""
    alphabet, titles = _tables()
    letters = []
    for left, right in zip(starts, ends):
        run = ink[:, left:right]
        # Tight pairs such as the "ra" in Dragon Dance have no intervening gap.
        parts = (run[:, :5], run[:, 5:]) if right-left == 10 else (run,)
        for part in parts:
            label = alphabet.get(_letter_key(part))
            if not label:
                return ""
            letters.append(label)
    if not letters[0][0].isupper():
        return ""
    return titles.get("".join(letters).casefold(), "")


def decode_title(pixels, point):
    """Read a complete title at a player or partner card center, or return an empty string."""
    x, y = point
    if pixels is None or x < WIDTH//2 or y < 14:
        return ""
    pixels = np.asarray(pixels)
    if pixels.ndim != 3 or pixels.shape[2] < 3:
        return ""
    # Card titles can shift a few pixels as the client scales its UI. Try the
    # nominal center first, then a small local search. This also handles
    # centered short titles such as "Bug Buzz" without matching a neighboring
    # card (the adjacent slot is more than a card width away).
    offsets=[(0,0)]+[(dx,dy) for dy in range(-3,4) for dx in range(-8,9)
                      if dx or dy]
    for dx,dy in offsets:
        cx,cy=x+dx,y+dy
        patch = pixels[cy-14:cy+4, cx-WIDTH//2:cx+WIDTH//2+1, :3]
        if patch.shape != (HEIGHT, WIDTH, 3):
            continue
        # The native partner panel can be BGRX. Both layouts have a pale fill
        # surrounded by dark outlines against a green card background.
        a, green, b = patch.transpose(2, 0, 1)
        ink = (green >= 237) & (np.maximum(a, b) >= 240) & (np.minimum(a, b) >= 200)
        title=_decode(np.packbits(ink).tobytes())
        if title:
            return title
    return ""
