"""Offline standard type reference. Live Pokémon Z outcomes take precedence."""
from functools import lru_cache
import json
from math import prod
from pathlib import Path
import re


FIELD_ALIASES = {
    "wildrattata": "rattata",
    "meadowgold": "sentret",
    "meadowbrown": "zigzagoon",
}
WILD_MOVE = re.compile(r"^\s*(?:Wild|Boss) ([\w .'-]+?) used\b", re.I)
WILD_DEFEATED = re.compile(r"\bdefeated (?:Wild|Boss) ([\w .'-]+?)[.!]?$", re.I)


def normalized(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").casefold())


@lru_cache(maxsize=1)
def reference():
    path = Path(__file__).with_name("pz-type-reference.json")
    return json.loads(path.read_text(encoding="utf-8"))


def defender_types(name):
    identifier = normalized(name)
    return tuple(reference()["species"].get(FIELD_ALIASES.get(identifier, identifier), ()))


def move_type(name, declared=None):
    if declared=="???":
        return None
    if declared:
        return declared
    return reference()["moves"].get(normalized(name))


def multiplier(attack_type, defending):
    if not attack_type or not defending:
        return None
    row = reference()["matchups"].get(attack_type)
    if row is None:
        return None
    return prod(row.get(kind, 100) / 100 for kind in defending)


def remaining_logged_opponent(lines):
    """Resolve one named survivor from the current fight's own action log."""
    living={}
    if isinstance(lines,str):
        lines=lines.splitlines()
    for line in lines:
        if match:=WILD_DEFEATED.search(line):
            living.pop(normalized(match[1]),None)
        if match:=WILD_MOVE.match(line):
            living[normalized(match[1])]=match[1].strip()
    if len(living)==1:
        name=next(iter(living.values()))
        if defender_types(name):
            return name
    return None
