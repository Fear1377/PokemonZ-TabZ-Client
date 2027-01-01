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


@lru_cache(maxsize=1)
def _spellings():
    """Letters the alphabet has no picture of, and every title by its length for filling them in."""
    drawn = {label for label in _tables()[0].values() if len(label) == 1}
    by_length = {}
    for title in _tables()[1].values():
        letters = re.sub("[^A-Za-z0-9]", "", title)
        if letters:
            by_length.setdefault(len(letters), []).append((letters, title))
    return drawn, by_length


def _complete(letters):
    """A title with unknown letters, when exactly one move fits and each gap is a letter we have no picture of."""
    word = "".join(letters)
    known = len(word) - word.count("?")
    if known < 3 or known * 2 < len(word):
        return ""
    drawn, by_length = _spellings()
    fits = {title for spelled, title in by_length.get(len(word), ())
            if all(b not in drawn if a == "?" else a.casefold() == b.casefold() for a, b in zip(word, spelled))}
    return fits.pop() if len(fits) == 1 else ""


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
            if not label and part.shape[1] > 8:
                return ""
            letters.append(label or "?")
    if letters[0] != "?" and not letters[0][0].isupper():
        return ""
    if "?" in letters:
        return _complete(letters)
    return titles.get("".join(letters).casefold(), "")


@lru_cache(maxsize=128)
def _scan(bits):
    # A static card is reread for actor, selection and confirmation leases.
    # Cache the complete title region only, never a prior slot or an actor.
    wide=WIDTH+16
    ink=np.unpackbits(np.frombuffer(bits,dtype=np.uint8),count=wide*(HEIGHT+6)).reshape(HEIGHT+6,wide)
    if not ink.any():
        return ""
    title=_decode(np.packbits(ink[3:3+HEIGHT,8:8+WIDTH]).tobytes())
    if title:
        return title
    found=set()
    for y in range(7):
        for x in range(17):
            if x==8 and y==3:
                continue
            name=_decode(np.packbits(ink[y:y+HEIGHT,x:x+WIDTH]).tobytes())
            if name:
                found.add(name)
                if len(found)>1:
                    return ""
    return next(iter(found),"")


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
    radius=WIDTH//2+8
    patch=pixels[y-17:y+7,x-radius:x+radius+1,:3]
    full=patch.shape==(HEIGHT+6,WIDTH+16,3)
    if not full:
        patch=pixels[y-14:y+4,x-WIDTH//2:x+WIDTH//2+1,:3]
        if patch.shape!=(HEIGHT,WIDTH,3):
            return ""
    # RGB and native partner BGRX share the same green channel.
    a,green,b=patch.transpose(2,0,1)
    ink=(green>=237)&(np.maximum(a,b)>=240)&(np.minimum(a,b)>=200)
    return (_scan if full else _decode)(np.packbits(ink).tobytes())
