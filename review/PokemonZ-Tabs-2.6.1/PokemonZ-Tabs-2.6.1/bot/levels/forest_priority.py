"""Prefer finishing wounded, identified forest opponents within reach."""
from pathlib import Path

import numpy as np
from PIL import Image

from forest_targets import BEEDRILL, PIDGEY, visible

def portrait(name):
    with Image.open(Path(__file__).with_name("combat-reference") / (name+".png")) as image:
        return np.asarray(image.convert("RGB")).copy()


FACES = {name: portrait(name) for name in ("Nincada", "Paras", "Weedle", "Beedrill", "Pidgey")}
OWN_FACES = [portrait(name) for name in ("budew-owned-roster", "roselia-owned-roster")]
COLORS = {
    "Pidgey": set(PIDGEY["sig"]),
    "Nincada": {(240,232,224), (120,112,96), (224,208,208), (200,184,176), (88,80,80), (128,192,104)},
    "Paras": {(96,56,8), (160,88,16), (184,136,48), (224,184,80), (184,16,16), (248,72,72)},
    "Weedle": {(232,168,64), (200,112,16), (136,40,16), (200,200,200), (200,40,0), (168,72,16)},
}


def beedrill_floor_targets(frame, origin):
    for x, y in visible(frame, "Beedrill"):
        # The airborne sprite's color boundary sits above the occupied floor.
        dx, dy = x-origin[0], y+12-origin[1]
        du, dv = round(dx/64+dy/32), round(-dx/64+dy/32)
        if (du, dv) != (0, 0):
            yield dict(du=du, dv=dv, x=x, y=y, sig=BEEDRILL["sig"])


def hostile_health(frame, species):
    if species not in FACES:
        return []
    view = np.asarray(frame)
    health = []
    for slot in range(8):
        row = 100 + slot * 32
        for top in (row, row - 1, row + 1):
            if (view[top:top+20,837:858] != FACES[species]).mean() > .12:
                continue
            bar = view[top+5:top+15,866:928]
            red = np.all(bar == (240,96,48),axis=2).sum(axis=1).max()
            if red:
                health.append(int(red))
            break
    return health


def player_health(frame, roster):
    friends = [(face,width) for color,face,width in roster(frame) if color == "green"]
    hud=frame.info.get("hud",{})
    slot=hud.get("playerPartyIndex")
    if isinstance(slot,int) and 0<=slot<len(friends):
        return friends[slot][1]/60
    if hud.get("combatProfile"):
        # An evolved player can have Budew or Roselia as a companion.
        # Never use the companion's HP to decide whether to flee or heal.
        return hud.get("health")
    found = [width for face,width in friends if any((face != ref).mean() < .12 for ref in OWN_FACES)]
    if len(found) == 1:
        return found[0] / 60
    if len(friends) == 1:
        return friends[0][1] / 60
    return frame.info.get("hud", {}).get("health")


def wound_rank(frame, foe, distance, prefer_beedrill=False):
    signature = {tuple(color) for color in foe.get("sig", [])}
    species = max(COLORS, key=lambda name: len(signature & COLORS[name]))
    health = min(hostile_health(frame, species), default=60) if len(signature & COLORS[species]) >= 2 else 60
    beedrill = prefer_beedrill and len(signature.intersection(BEEDRILL["sig"][:3])) >= 2
    return (health > 12, not beedrill, distance, health)
