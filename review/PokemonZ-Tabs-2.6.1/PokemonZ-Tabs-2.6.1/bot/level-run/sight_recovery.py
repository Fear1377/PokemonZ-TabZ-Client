"""Wait through two unseen turns, then reposition for up to two turns."""
from random import choice
from time import monotonic

NEIGHBORS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def separation(cells, tile):
    return min(abs(r-tile[0])+abs(u-tile[1]) for r,u in cells)


def choose_open(available, opponents=(), position=(0, 0), arena=None, away=True, rng=choice):
    """Choose a reachable tile with exits, avoiding the arena perimeter when possible."""
    available = set(available) - {(0, 0)}
    if not available:
        return None
    if opponents and away:
        distance = separation(opponents, position)
        allowed = {
            offset for offset in available
            if separation(opponents, (position[0]+offset[0], position[1]+offset[1])) >= distance
        }
        if not allowed:
            return None
        candidates = allowed
    else:
        candidates = available

    def safety(offset):
        u,v = offset
        exits = sum((u+du,v+dv) in available or (u+du,v+dv) == (0,0) for du,dv in NEIGHBORS)
        edge = 1
        if arena:
            x,y = position[0]+u,position[1]+v
            edge = min(x,y,arena-1-x,arena-1-y)
        farther = (away and opponents and
                   separation(opponents, (position[0]+u, position[1]+v)) > distance)
        return (edge > 0, exits >= 2, bool(farther), exits, min(edge, 2))

    best = max(map(safety, candidates))
    if away and not best[1]:
        return None
    return rng(sorted(tile for tile in candidates if safety(tile) == best))


class SightRecovery:
    def __init__(self):
        self.turn = 0
        self.unseen_turns = 0
        self.remaining = 0
        self.last_seen = ()
        self.inactive_at = None
        self.turn_at = None
        self.saw_this_turn = False
        self.attempted_turn = None

    def observe(self, own, opponents=(), pp=None, now=None, visible=None, new_turn=None):
        now = monotonic() if now is None else now
        if not own:
            if self.inactive_at is None:
                self.inactive_at = now
            return
        if new_turn is None:
            new_turn = self.turn_at is None or (
                self.inactive_at is not None and now-self.inactive_at >= 2
                and now-self.turn_at >= 3 and pp == 6
            )
        self.inactive_at = None
        if new_turn:
            if self.turn:
                if self.remaining:
                    self.remaining -= 1
                    if self.remaining == 0:
                        self.unseen_turns = 0
                elif not self.saw_this_turn:
                    self.unseen_turns += 1
                    if self.unseen_turns >= 2:
                        self.remaining = 2
            self.turn_at = now
            self.turn += 1
            self.saw_this_turn = False
        if opponents or visible:
            if opponents:
                self.last_seen = tuple(opponents)
            self.saw_this_turn = True
            self.unseen_turns = 0
            self.remaining = 0

    def choose(self, offsets, position=(0, 0), arena=None):
        if not self.remaining or self.attempted_turn == self.turn:
            return None
        picked = choose_open(offsets, self.last_seen, position, arena)
        if picked is not None:
            self.attempted_turn = self.turn
        return picked

    def moved_relative(self, offset):
        du,dv = offset
        self.last_seen = tuple((u-du,v-dv) for u,v in self.last_seen)
