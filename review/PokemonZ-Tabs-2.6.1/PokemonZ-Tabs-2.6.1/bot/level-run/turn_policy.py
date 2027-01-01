"""Recognize player turns and confirm that the intended attack had an effect."""
from dataclasses import dataclass
import re


@dataclass
class Turns:
    number: int = 0
    started: float = 0
    inactive: float | None = None
    previous_pp: int | None = None
    ended: bool = False
    actor: str | None = None

    def observe(self, own, pp, now, *, variable=False, actor=None):
        if not own:
            if self.inactive is None:
                self.inactive = now
            return False
        refill = (pp is not None and self.previous_pp is not None and pp>self.previous_pp
                  if variable else pp == 6 and self.previous_pp not in (None, 6))
        handoff=actor is not None and self.actor is not None and actor!=self.actor
        new = (not self.number or handoff or refill or
               (self.inactive is not None and now-self.inactive >= .65 and (variable or pp == 6)))
        self.inactive = None
        self.previous_pp = pp
        if actor is not None:
            self.actor=actor
        if new:
            self.number += 1
            self.started = now
            self.ended = False
        return new

    def should_end(self, pp, now, settled, blocked):
        if self.ended or self.inactive is not None or not settled:
            return False
        return pp in (0, 1, 2) or (blocked and now-self.started >= 1.15)


def changed_lines(before, after):
    if not isinstance(before, list) or not isinstance(after, list):
        return []
    for size in range(min(len(before), len(after)), 0, -1):
        if before[-size:] == after[:size]:
            return after[size:]
    # No common line: all of it came after `before`. Without anything to compare, older lines may be among them.
    return list(after) if before else after[-6:]


def absorb_effect(before, after, old_log, new_log, move="Absorb"):
    lines = changed_lines(old_log, new_log)
    cast = any(re.search(r"\bused " + re.escape(move) + r"\b", line, re.I)
               and not re.match(r"\s*(wild|boss|ally)\b", line, re.I) for line in lines)
    damage = len(after) == len(before) and sum(after) < sum(before)
    defeated = len(after) < len(before) and any(
        re.search(r"defeated (wild|boss)|(?:wild|boss).*fainted", line, re.I) for line in lines)
    return bool(cast and (damage or defeated))
