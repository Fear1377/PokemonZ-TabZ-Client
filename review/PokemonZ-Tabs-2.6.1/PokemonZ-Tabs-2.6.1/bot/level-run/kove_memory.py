"""A bounded map of observed Karp Kove landmarks and timed encounters."""
from collections import deque
import json
import math
from pathlib import Path
import re
from tempfile import NamedTemporaryFile

import numpy as np
from PIL import Image


XP_LINE = re.compile(r"^You gained ([\d,]+) (?:exp|xp|experience)[.!]?$", re.I)
STEP = {"Up": (1, -1), "Right": (1, 1), "Down": (-1, 1), "Left": (-1, -1)}
MAX_NODES = 96


def xp_received(before, after):
    """Use an overlapping system-log tail to count each new reward once."""
    before = [line.strip() for line in before if line.strip()]
    after = [line.strip() for line in after if line.strip()]
    for count in range(min(len(before), len(after)), 0, -1):
        if before[-count:] != after[:count]:
            continue
        rewards = [int(match[1].replace(",", "")) for line in after[count:]
                   if (match := XP_LINE.fullmatch(line))]
        return sum(rewards) if rewards else None
    return None


def terrain(frame):
    return np.asarray(frame.crop((160, 104, 800, 392)).convert("L").resize((160, 72), Image.Resampling.BILINEAR),
                      dtype=np.int16)


def fingerprint(view):
    reduced = view.reshape(12, 6, 16, 10).mean(axis=(1, 3))
    slopes = np.diff(reduced, axis=1)
    # The actor stays near the middle of the frame, so exclude its footprint.
    slopes[4:8, 6:9] = 0
    strong = np.abs(slopes) >= 6
    if strong.sum() < 13:
        return None
    return int.from_bytes(np.packbits(np.concatenate(((slopes >= 6).ravel(), (slopes <= -6).ravel()))).tobytes(), "big")


def displacement(before, after, direction):
    """Verify an isometric translation from terrain, independent of moving sprites."""
    x_step, y_step = STEP[direction]
    scores = []
    for steps in range(7):
        dx, dy = x_step * steps * 8, y_step * steps * 4
        height, width = before.shape
        old = before[max(0, dy):height + min(0, dy), max(0, dx):width + min(0, dx)]
        new = after[max(0, -dy):height + min(0, -dy), max(0, -dx):width + min(0, -dx)]
        gradient = np.diff(old, axis=1)
        useful = np.abs(gradient) >= 8
        if useful.sum() < 80:
            continue
        score = (np.abs(gradient - np.diff(new, axis=1))[useful] <= 8).mean()
        scores.append((float(score), steps))
    scores.sort(reverse=True)
    if scores and scores[0][0] >= .72 and (len(scores) == 1 or scores[0][0] - scores[1][0] >= .12):
        return scores[0][1]
    return None


class ShoreMap:
    def __init__(self, path):
        self.path = Path(path)
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        if not isinstance(data, dict) or data.get("version") != 1:
            data = {}
        self.nodes = data.get("nodes", {})
        self.packs = data.get("packs", {})
        self.serial = max((int(key) for key in self.nodes), default=0)
        self.dirty = False

    def locate(self, view):
        signature = fingerprint(view)
        if signature is None:
            return None
        options = sorted(((signature ^ int(node["signature"], 16)).bit_count(), key)
                         for key, node in self.nodes.items())
        if options and options[0][0] <= 14:
            if len(options) > 1 and options[1][0] - options[0][0] < 6:
                return None
            return options[0][1]
        self.serial += 1
        key = str(self.serial)
        self.nodes[key] = {"signature": hex(signature), "paths": {}, "blocks": {}, "xp": [0, 0., 0]}
        if len(self.nodes) > MAX_NODES:
            oldest = min(self.nodes, key=int)
            del self.nodes[oldest]
            for node in self.nodes.values():
                node["paths"] = {key: edge for key, edge in node["paths"].items() if edge[0] != oldest}
        self.dirty = True
        return key

    def observe(self, origin, destination, key, steps):
        if origin not in self.nodes or steps is None:
            return
        node = self.nodes[origin]
        if steps == 0:
            node["blocks"][key] = min(3, node["blocks"].get(key, 0) + 1)
        elif destination in self.nodes and origin != destination:
            node["paths"][key] = [destination, steps]
            node["blocks"].pop(key, None)
        self.dirty = True

    def mark_border(self, node, key):
        """Keep deliberate exits available to the route planner, off the fish patrol."""
        if node not in self.nodes or key not in STEP:
            return
        entry=self.nodes[node]
        entry["blocks"][key]=3
        entry["paths"].pop(key,None)
        self.dirty=True

    def blocked(self, node, key):
        return self.nodes.get(node, {}).get("blocks", {}).get(key, 0) >= 2

    def scout(self, start, visited, directions):
        if start not in self.nodes:
            return None
        seen = {start}
        queue = deque([(start, None, 0, 0)])
        options = []
        while queue:
            node, first, depth, tiles = queue.popleft()
            if first and node not in visited:
                xp, seconds, count = self.nodes[node]["xp"]
                options.append((-(xp / (seconds + 90 + 1.2 * tiles * count)) if count else 0., tiles, first))
            if depth >= 3:
                continue
            for key, (neighbor, steps) in self.nodes[node]["paths"].items():
                if neighbor in seen or self.blocked(node, key) or (first is None and key not in directions):
                    continue
                seen.add(neighbor)
                queue.append((neighbor, first or key, depth + 1, tiles + steps))
        return min(options)[2] if options else None

    def encounter_order(self, points, health=1.):
        def score(point):
            x, y = point
            steps = (abs(x - 476) + 2 * abs(y - 241)) / 64
            pack = self.pack_size(points, point)
            xp, elapsed, samples = self.packs.get(str(pack), (0, 0., 0))
            rate = xp / (elapsed + 1.2 * steps * samples) if samples >= 3 else 0.
            # A learned preference can break a close chase tie without pulling
            # the player across the beach on the strength of a sparse sample.
            risk=pack>4 if health>=.65 else pack>2
            return (risk, math.floor(steps), -rate, steps, -pack)
        return sorted(points, key=score)

    @staticmethod
    def pack_size(points, target):
        return min(6, sum(abs(x - target[0]) + 2 * abs(y - target[1]) <= 128 for x, y in points))

    def reward(self, landmark, pack, xp, elapsed):
        if xp is None or elapsed <= 0:
            return
        if pack:
            total = self.packs.setdefault(str(pack), [0, 0., 0])
            total[:] = [total[0] + xp, total[1] + elapsed, total[2] + 1]
        if landmark in self.nodes:
            total = self.nodes[landmark]["xp"]
            total[:] = [total[0] + xp, total[1] + elapsed, total[2] + 1]
        self.dirty = True

    def save(self):
        if not self.dirty:
            return
        pending = None
        try:
            with NamedTemporaryFile("w", dir=self.path.parent, prefix="kove-memory-", suffix=".pending",
                                    encoding="utf-8", delete=False) as file:
                pending = Path(file.name)
                json.dump({"version": 1, "nodes": self.nodes, "packs": self.packs}, file, separators=(",", ":"))
            pending.replace(self.path)
        except OSError:
            if pending is not None:
                try:
                    pending.unlink(missing_ok=True)
                except OSError:
                    pass
            return
        self.dirty = False
