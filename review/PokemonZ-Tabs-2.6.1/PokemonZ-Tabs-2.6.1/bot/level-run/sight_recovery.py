"""Leave cover at once, and keep repositioning while no opponent is in sight."""
from random import choice
from time import monotonic

import numpy as np

NEIGHBORS = ((1, 0), (-1, 0), (0, 1), (0, -1))


def covered_sides(frame, points, ground, ignore=()):
    """For each floor point, count the neighbors where scenery would hide a body.

    Tree crowns cover the tiles behind them. An opponent beside the player can
    be attacked only while its body is in view, wherever the player stands.
    """
    pixels = np.asarray(frame)[..., :3].astype(np.int16)
    result = {}
    for tile, (x, y) in points.items():
        covered = 0
        for du, dv in NEIGHBORS:
            if (tile[0]+du, tile[1]+dv) in ignore:
                continue
            nx, ny = int(x+32*(du-dv)), int(y+16*(du+dv))
            box = pixels[max(0, ny-30):max(0, ny+2), max(0, nx-9):max(0, nx+10)]
            if not box.size:
                continue
            seen = (box.max(axis=2) <= 12)
            for color in ground:
                seen |= np.abs(box-np.asarray(color, dtype=np.int16)).max(axis=2) <= 40
            covered += float(seen.mean()) < .5
        result[tile] = covered
    return result


def ground_colors(frame, points):
    """The arena's floor and the movement paint, as drawn in this frame."""
    pixels = np.asarray(frame)[..., :3]
    areas = [pixels[60:400:3, 200:800:3].reshape(-1, 3)]
    areas += [pixels[int(y)-5:int(y)+6, int(x)-9:int(x)+10].reshape(-1, 3) for x, y in points]
    colors = []
    for area in areas:
        area = area[area.max(axis=1) > 12]
        if len(area):
            values, counts = np.unique(area, axis=0, return_counts=True)
            colors.append(tuple(map(int, values[counts.argmax()])))
    return tuple(dict.fromkeys(colors))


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
                    # Keep looking for as long as nobody is in sight. An old
                    # sighting must not hold the player away forever.
                    self.remaining = max(1, self.remaining-1)
                    if self.remaining == 1:
                        self.last_seen = ()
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

    def leave_cover(self, covered):
        """Pick the clearest reachable tile when scenery hides the player's sides.

        `covered` maps reachable offsets and (0, 0) to covered_sides counts.
        """
        here = covered.get((0, 0), 0)
        if not here or self.saw_this_turn or self.attempted_turn == self.turn:
            return None
        options = [(count, abs(tile[0])+abs(tile[1]), tile)
                   for tile, count in covered.items() if tile != (0, 0) and count < here]
        if not options:
            return None
        self.attempted_turn = self.turn
        return min(options)[2]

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
