"""Read-only, versioned move identities. No actor, cost or slot forms part of a key."""
from functools import lru_cache
import hashlib
import json
from pathlib import Path
import re
import unicodedata

PATH = Path(__file__).with_name("pz-move-index.json")
SCHEMA = 1


def exact_alias(title):
    """Preserve punctuation for the first pass, including colliding compact keys."""
    return " ".join(unicodedata.normalize("NFKC", title or "").casefold().split())


def normalize(title):
    """ASCII compact keys are compatible with adaptive_combat.key on known titles."""
    decomposed = unicodedata.normalize("NFKD", exact_alias(title))
    # Do not silently drop letters in unrecognized scripts from the middle of a title.
    if any(not ch.isascii() and ch.isalnum() for ch in decomposed):
        return ""
    return re.sub("[^a-z0-9]", "", decomposed)


def alias_index(definitions):
    exact, compact = {}, {}
    for mid, definition in sorted(definitions.items()):
        for title in definition["aliases"]:
            for table, key in ((exact, exact_alias(title)), (compact, normalize(title))):
                if key and mid not in table.setdefault(key, []):
                    table[key].append(mid)
    return exact, compact


class MoveIndex:
    def __init__(self, data):
        if data.get("schema") != SCHEMA:
            raise ValueError("Unsupported move index. Rebuild the matching client.")
        self.ruleset = data["ruleset"]
        self.definitions = data["definitions"]
        self.sources = data["sources"]
        self._exact, self.aliases = alias_index(self.definitions)

    def resolve(self, title, *, receipt=None, glyph=None):
        keys = self._exact.get(exact_alias(title)) or self.aliases.get(normalize(title), ())
        if len(keys) == 1:
            return keys[0]
        if keys and receipt:
            matched = self._exact.get(exact_alias(receipt), ())
            if len(matched) == 1 and matched[0] in keys:
                return matched[0]
        if keys and glyph:
            known = [self.definitions[key].get("glyph") for key in keys]
            if all(known) and known.count(list(glyph)) == 1:
                return keys[known.index(list(glyph))]
        return None

    @staticmethod
    def provisional(title):
        return "provisional-" + hashlib.sha256(exact_alias(title).encode()).hexdigest()[:24]

    def fact(self, move_id, field):
        """Source-backed prediction only. A live target or readiness denial wins."""
        row = self.definitions.get(move_id, {}).get("fields", {}).get(field)
        if row and row["state"] in {"corroborated", "declared", "assigned"}:
            return row["value"]
        return None


@lru_cache(maxsize=1)
def index():
    return MoveIndex(json.loads(PATH.read_bytes()))
