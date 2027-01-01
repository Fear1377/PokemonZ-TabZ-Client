"""Write down an egg when the game says that one dropped, with its species when the line names it.

The game's own messages stand in the text box at the lower left, in the same place as other players' chat. Only lines
that speak to this character, or about a wild creature, are kept: "Tester: anyone selling a Larvitar Egg?" never is.
The exact wording has not been seen yet, so any such line with an egg in it counts, and the line is logged with it.
"""
import json, re, sys
from pathlib import Path
from threading import Lock

EGG = re.compile(r"\beggs?\b", re.I)
OURS = re.compile(r"^(?:You|Your|An?|The|Wild|Boss|Ally|Partner|[A-Z][a-z]+ Egg)\b(?!\s*(?:\([^)]*\)\s*)?:)")
SAID = re.compile(r"^[^:]{1,40}:\s|\b(?:says|yells|shouts|whispers)\b")
# "Egg Bomb" and "Lucky Egg" are a move and a held item, and "egg attack" is a kind of move.
OTHER = re.compile(r"\b(?:lucky egg|egg ?bomb|egg (?:attacks?|moves?|rate|drop rate))\b", re.I)
KIND = re.compile(r"((?:[A-Z][\w.'\u2019\u2640\u2642-]*\s+){1,4})[Ee]ggs?\b")
NATURES = set("""Hardy Lonely Brave Adamant Naughty Bold Docile Relaxed Impish Lax Timid Hasty Serious Jolly Naive Modest Mild
Quiet Bashful Rash Calm Gentle Sassy Careful Quirky""".split())
FILLER = {"You", "Your", "A", "An", "The", "Found", "Got", "Received", "Obtained", "Wild", "Boss", "Shiny", "Pok\u00e9mon", "Pokemon"}

_lock = Lock()
_seen = None                                   # the egg lines in the box when it was last read
_tell = _store = None


def lines(text):
    """The lines of a text box in which the game itself speaks of an egg."""
    if "egg" not in text.casefold():
        return []
    rows = (row.strip() for row in text.splitlines())
    return [row for row in rows if EGG.search(row) and OURS.match(row) and not SAID.search(row) and not OTHER.search(row)]


def species(line):
    """Larvitar in "You found a Shiny Larvitar Egg!", or None when the game did not say."""
    found = KIND.search(line)
    words = [w for w in found[1].split() if w not in FILLER and w not in NATURES] if found else []
    return " ".join(words) or None


def added(old, new):
    """What came since. The box drops its oldest lines when it is full, so the old end is found in the new start."""
    for cut in range(len(old) + 1):
        kept = old[cut:]
        if new[:len(kept)] == kept:
            return new[len(kept):]
    return new


def listen(tell, folder=None):
    """`tell(event, **fields)` gets each new egg. `folder` belongs to one game window and keeps what was told already."""
    global _tell, _store, _seen
    with _lock:
        _tell, _seen = tell, None
        _store = Path(folder) / "eggs-seen.json" if folder else None


def read(box):
    """Take the egg lines of one picture's text box. It never raises: a note must not end a fight."""
    global _seen
    if _tell is None:
        return
    with _lock:
        if _seen is None:
            try:
                _seen = [str(row) for row in json.loads(_store.read_text(encoding="utf8"))] if _store else []
            except (OSError, ValueError, TypeError):
                _seen = []
        if box == _seen:
            return
        fresh, _seen = added(_seen, box), list(box)
        for row in fresh:
            try:
                _tell("egg dropped", species=species(row), line=row)
            except Exception as e:
                print("egg not written down:", e, file=sys.stderr, flush=True)
        try:
            if _store:
                _store.write_text(json.dumps(_seen), encoding="utf8")
        except OSError as e:
            print("egg list not saved:", e, file=sys.stderr, flush=True)
