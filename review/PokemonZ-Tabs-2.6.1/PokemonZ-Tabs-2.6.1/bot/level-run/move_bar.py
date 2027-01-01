"""Keep the strongest move on the bar: read the Skills list beside the healer and swap one move in when it is clearly better."""
import json
import os
from pathlib import Path
import re

BUDGET = 6                                     # PP per turn
KEEP = {"growth", "swordsdance", "sworddance", "synthesis", "leechseed", "sleeppowder", "stunspore", "charm", "toxic"}
_checked = {"level": None}
# Moves that tie the user to them for turns or hit everybody around, our own partner too. The Skills window says so in words;
# the names are for the case that it doesn't: on 2026-12-26 it gave PP, power and accuracy and no description for any move.
RISKY = set("""petaldance outrage thrash ragingfury uproar rollout iceball
    hyperbeam gigaimpact blastburn frenzyplant hydrocannon rockwrecker roaroftime prismaticlaser eternabeam meteorassault
    explosion selfdestruct mistyexplosion memento finalgambit healingwish mindblown steelbeam chloroblast
    solarbeam solarblade skullbash skyattack razorwind fly dig dive bounce phantomforce shadowforce focuspunch dreameater
    lastresort fakeout futuresight doomdesire""".split())
# These hit more than one in the original games. Our data knows a shape for only some of them.
WIDE = set("""earthquake magnitude surf discharge lavaplume sludgewave bulldoze petalblizzard boomburst paraboliccharge searingshot
    sparklingswirl teeterdance corrosivegas synchronoise brutalswing aircutter blizzard bubble acid heatwave icywind hypervoice
    muddywater rockslide swift twister dazzlinggleam disarmingvoice snarl electroweb eruption waterspout powdersnow incinerate
    glaciate overdrive breakingswipe strugglebug silverwind""".split())
DRAINS = set("absorb megadrain gigadrain leechlife drainpunch hornleech drainingkiss oblivionwing bitterblade matchagotcha".split())
RISK = re.compile(r"(?:two|2)\s*(?:to|or|-)\s*(?:three|3) turns|(?:two|three|several|2|3) turns in a row|rampag"
                  r"|user (?:then |will )?(?:becomes?|is|gets?) confused|confuses the user|recharge"
                  r"|(?:everyone|everything|everybody|all (?:pok[e\u00e9]mon|targets|adjacent)) .*(?:around|near|adjacent|beside)", re.I)
SPREADING = {"self", "self square", "area of attack", "cube", "diamond", "swipe", "line", "self/line", "self/cube", "self/diamond", "self_area", "target_area"}
STRENGTH = {}                                  # move -> damage of a full turn before the target's types count, from the Skills list


def key(name):
    return re.sub(r"[^a-z0-9]", "", (name or "").casefold())


def read_row(texts):
    """{"name", "pp", "power", "accuracy", "leech"} from the texts the Skills window shows for one move, or None."""
    row = {"name": texts[0].strip()} if texts else {}
    for label, value in zip(texts, texts[1:]):
        if label in ("PP", "Power", "Accuracy") and re.fullmatch(r"\d{1,3}", value.strip()):
            row[label.lower()] = int(value)
    if not row.get("name") or not {"pp", "power"} <= set(row) or not row["pp"]:
        return None
    row["risky"] = key(row["name"]) in RISKY or bool(RISK.search(" ".join(texts[1:])))
    words = [t.strip() for t in texts[1:] if t.strip() not in ("PP", "Power", "Accuracy") and not re.fullmatch(r"[\d\s%./-]*", t.strip())]
    row["says"] = max(words, key=len, default="")[:160]          # the game's own description, for the log
    row["leech"] = key(row["name"]) in DRAINS or any("leeches" in t.casefold() and "damage dealt" in t.casefold() for t in texts)
    return row


def worth(row, kind, types):
    """Damage a full turn of this move can do, with the bonus for our own type and for healing."""
    return (row["power"] * row.get("accuracy", 100) / 100 * (BUDGET // row["pp"])
            * (1.5 if kind and kind in types else 1) * (1.25 if row["leech"] else 1))


def by_hand(bar, note):
    """(moves taken off by the player, moves put on by the player), from the bar this module saw or made last.

    On 2026-12-23 at 19:32 Petal Dance came back on its own although the player had just taken it off.
    """
    names = [key(name) for name in bar]
    last, off, on = (set(note.get(k, ())) for k in ("bar", "off", "on"))
    if last:
        off |= last - set(names)
        on |= set(names) - last
    return off - set(names), on & set(names)


def notes():
    return Path(os.environ["LOCALAPPDATA"]) / "PokemonZFastRun" / "knowledge" / "move-bar.json"


def recall(bar, level):
    """What was noted at the last check, if it was about this Pokemon: never a lower level, at least two moves alike."""
    try:
        note = json.loads(notes().read_text(encoding="utf8"))
        same = note["level"] <= level and len(set(note["bar"]) & {key(name) for name in bar}) >= 2
        return note if same else {}
    except (OSError, ValueError, KeyError, TypeError):
        return {}


def remember(bar, level, off, on):
    try:
        path = notes()
        path.parent.mkdir(parents=True, exist_ok=True)
        fresh = path.with_suffix(".new")
        fresh.write_text(json.dumps(dict(level=level, bar=[key(n) for n in bar], off=sorted(off), on=sorted(on))), encoding="utf8")
        fresh.replace(path)
    except OSError:
        pass


def risky(name):
    """Also what the fights have shown about a move."""
    import sys
    fights = sys.modules.get("adaptive_combat")
    return key(name) in RISKY | set(getattr(fights, "BURSTS", ())) | set(getattr(fights, "LOCKING", ()))


def spreads(name):
    """Does any of our sources say that this move reaches more than the one aimed at? Then it can hit our own partner."""
    from adaptive_combat import SINGLE_TARGET, catalog
    from move_index import index
    move = index().resolve(name) or key(name)
    if move in SINGLE_TARGET:
        return False
    if move in WIDE:
        return True
    fields = index().definitions.get(move, {}).get("fields", {})
    said = [catalog().get(move, {}).get("shape")]
    said += [e.get("value") for part in ("shape", "intent") for e in fields.get(part, {}).get("evidence", ())]
    said = {str(s or "").strip().casefold() for s in said} & SPREADING
    # A line that ends on the next tile has nobody else in it.
    return bool(said) and not (said == {"line"} and catalog().get(move, {}).get("range") == 1)


def reach_of(name):
    """How many tiles away this move hits, as far as fights have measured it, or None."""
    from adaptive_combat import MAX_KNOWN_RANGE, VERIFIED_ATTACK_OFFSETS
    from move_index import index
    move = index().resolve(name) or key(name)
    return MAX_KNOWN_RANGE.get(move) or max((abs(u) + abs(v) for u, v in VERIFIED_ATTACK_OFFSETS.get(move, ())), default=None)


def choose(bar, known, types, kind_of, off=(), on=(), reach=reach_of, spread=spreads, left_out=None):
    """(move, slot 1 to 4) for a swap worth making, or None. bar holds the four names now equipped.

    A move taken off by hand stays off until it is put on by hand, and one put on by hand keeps its place. Damage is not all:
    on 2026-12-26 at 21:02:46 Magical Leaf, the only attack over three tiles, went for Petal Blizzard, which hits everybody
    around the user and which the fights therefore never use beside a partner. So a move that may hit more than one stays off,
    and an attack only goes for one that is known to reach as far. left_out collects why stronger moves were passed over.
    """
    left_out = {} if left_out is None else left_out
    if len(bar) != 4 or not all(bar) or not types:
        return None
    rows = {key(r["name"]): r for r in known}
    if any(key(name) not in rows for name in bar):
        return None                           # part of the list was not read: change nothing
    value = lambda r: worth(r, kind_of(r["name"]), types)
    now = [value(rows[key(name)]) for name in bar]
    wild = lambda name: bool(rows[key(name)].get("risky") or risky(name) or spread(name))
    # A risky move on the bar is no measure: it is used last.
    measure = 1.1 * max([n for n, name in zip(now, bar) if not wild(name)], default=0)
    others = sorted((r for k, r in rows.items() if k not in {key(n) for n in bar} | set(off) and r["power"]), key=value, reverse=True)
    for r in others:
        if value(r) > measure and wild(r["name"]):
            left_out[r["name"]] = "can hit our own partner or ties us to it"
    others = [r for r in others if not wild(r["name"])]
    unsafe = [i for i, name in enumerate(bar) if key(name) not in on and wild(name)]
    if others and unsafe:
        return others[0]["name"], unsafe[0] + 1
    free = [i for i, name in enumerate(bar) if key(name) not in on]
    idle = [i for i, name in enumerate(bar) if i in free and rows[key(name)]["power"] == 0 and key(name) not in KEEP]
    for best in others:
        if value(best) <= measure:
            break
        if idle:
            return best["name"], idle[0] + 1
        same = [i for i, name in enumerate(bar) if i in free and now[i] and kind_of(name) == kind_of(best["name"])]
        far = reach(best["name"])
        fits = [i for i in same if far is not None and far >= (reach(bar[i]) or 1)]
        if fits:
            return best["name"], min(fits, key=lambda i: now[i]) + 1
        if same:
            left_out[best["name"]] = "its reach is not known" if far is None else "it reaches less far"
    return None


def improve(game, level):
    """Once per level. Every failure leaves the bar as it is and is logged."""
    try:
        level = level()
    except (OSError, RuntimeError, ValueError, TypeError):
        return False
    if level is None or _checked["level"] == level:
        return False
    _checked["level"] = level
    import fast_io, tabs_io
    from adaptive_combat import SLOTS, decode_title
    from element_matchups import defender_types, move_type
    import numpy as np
    def equipped():
        pixels = np.asarray(fast_io._raw_snap().convert("RGB"))
        return [decode_title(pixels, point) for point in SLOTS]
    try:
        bar = equipped()
        species = fast_io._raw_snap().info.get("hud", {}).get("playerSpecies")
        known = [row for texts in tabs_io.call("skills") if (row := read_row(texts))]
        have = lambda: {key(r["name"]) for r in known}
        if any(name and key(name) not in have() for name in bar):
            # A move on the bar is known for certain, so the list was not read completely.
            known += [row for texts in tabs_io.call("skills") if (row := read_row(texts)) and key(row["name"]) not in have()]
        kind_of = lambda name: move_type(name, None)
        attacks = {key(r["name"]) for r in known if r["power"]}
        types = set(defender_types(species) or ()) if species else set()
        types = types or {kind_of(name) for name in bar if key(name) in attacks} - {None, "Normal"}
        STRENGTH.clear()
        STRENGTH.update({key(r["name"]): worth(r, kind_of(r["name"]), types) for r in known if r["power"]})
        whole = all(bar) and len(bar) == 4
        off, on = by_hand(bar, recall(bar, level)) if whole else (set(), set())
        left_out = {}
        plan = choose(bar, known, types, kind_of, off, on, left_out=left_out)
        game.event("move bar checked", level=level, bar=bar, known=[r["name"] for r in known], change=plan,
                   damage_a_turn={r["name"]: round(worth(r, kind_of(r["name"]), types)) for r in known if r["power"]},
                   left_out=left_out, says={r["name"]: r["says"] for r in known}, kept_off=sorted(off), risky=[r["name"] for r in known if r["risky"]], unread=[n for n in bar if key(n) not in {key(r["name"]) for r in known}])
        if whole:
            remember(bar, level, off, on)
        if not plan:
            return False
        move, slot = plan
        tabs_io.call("equip_move", move, slot)
        after = equipped()
        done = key(after[slot - 1]) == key(move)
        if all(after):
            remember(after, level, off, on)
        game.event("move equipped" if done else "move not equipped", move=move, slot=slot, before=bar, after=after)
        return done
    except (OSError, RuntimeError, ValueError, TypeError) as e:
        game.event("move bar not checked", reason=str(e)[:200])
        return False
