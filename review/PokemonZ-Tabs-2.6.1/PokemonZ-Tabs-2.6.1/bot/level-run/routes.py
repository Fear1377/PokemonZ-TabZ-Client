"""Saved routes: a fixed line of tiles from one place to another that Roselia has really walked.
She walks it run by run (the movement keys, no route planning). A fight stops her: she wins it, finds her place
again, and carries on from the nearest tile of the route.

  python routes.py make <name> r,u r,u      a route through tiles already walked (shortest line over walked ground)
  python routes.py walk <name> [back]       walk it (back: from the end to the start)
  python routes.py list
Routes are kept in routes.json and listed in routes.md."""
import sys, json, time, collections
from pathlib import Path
B = Path(__file__).resolve().parent; RJ = B / "routes.json"; MD = B / "routes.md"
STEP = dict(Right=(1, 0), Left=(-1, 0), Up=(0, 1), Down=(0, -1))

def load():
    try: return json.loads(RJ.read_text())
    except Exception: return {}

def save(r):
    RJ.write_text(json.dumps(r, indent=0))
    out = ["# Saved routes", "", "Walked by `python routes.py walk <name>`. Tiles are (r,u) on the atlas map.", "", "| Route | Tiles | From | To | Note |", "|---|---|---|---|---|"]
    for k, v in r.items(): out.append(f"| {k} | {len(v['tiles'])} | {tuple(v['tiles'][0])} | {tuple(v['tiles'][-1])} | {v.get('note', '')} |")
    MD.write_text("\n".join(out) + "\n", encoding="utf8")

def make(name, points, note=""):
    a = json.loads((B / "atlas/main.json").read_text()); free = set(map(tuple, a["free"]))
    wall = {(tuple(t), k) for t, k, c in a["wall"] if c >= 2}
    line = [tuple(points[0])]
    for g in points[1:]:
        s = line[-1]; q = collections.deque([s]); p = {s: None}
        while q:
            t = q.popleft()
            if t == tuple(g): break
            for k, d in STEP.items():
                n = (t[0] + d[0], t[1] + d[1])
                if n in free and n not in p and (t, k) not in wall: p[n] = t; q.append(n)
        if tuple(g) not in p: raise SystemExit(f"no walked ground joins {s} and {g}")
        seg = []; t = tuple(g)
        while t != s: seg.append(t); t = p[t]
        line += seg[::-1]
    r = load(); r[name] = dict(tiles=[list(t) for t in line], note=note); save(r); return line

def runs(tiles, i):
    """From tile i: the key and number of tiles of the straight run that follows (at most 4)."""
    d = (tiles[i + 1][0] - tiles[i][0], tiles[i + 1][1] - tiles[i][1]); key = next(k for k, v in STEP.items() if v == d); n = 1
    while n < 3 and i + n + 1 < len(tiles) and (tiles[i + n + 1][0] - tiles[i + n][0], tiles[i + n + 1][1] - tiles[i + n][1]) == d: n += 1
    return key, n

LOW = .35      # below this share of health she does not walk on into more fights

def low():
    import recover
    h = recover.load_hp(); return h if h < LOW else 0

def walk(name, back=False, s=None, log=print):
    import trek, nav
    tiles = [tuple(t) for t in load()[name]["tiles"]]
    if back: tiles = tiles[::-1]
    if s is None: s = trek.Trek(); s.settle()
    far = lambda j: abs(tiles[j][0] - s.pos[0]) + abs(tiles[j][1] - s.pos[1])
    done = [0]      # how far along the route she has got: never searched backwards more than 3 tiles
    def nearest(lo=0):
        lo = max(0, done[0] - 3); win = range(lo, min(len(tiles), done[0] + 16))
        j = min(win, key=lambda j: (far(j), -j))
        if far(j) > 3: j = min(range(len(tiles)), key=lambda j: (far(j), -j))      # far off: anywhere on the route
        done[0] = max(done[0], j) if far(j) == 0 else done[0]
        return j
    def toward(t):
        """Step straight at a nearby route tile with the movement keys (no planner, which wandered back and forth)."""
        dr, du = t[0] - s.pos[0], t[1] - s.pos[1]
        for key, d in ((("Right" if dr > 0 else "Left"), abs(dr)), (("Up" if du > 0 else "Down"), abs(du))):
            if d: s.step(key, min(d, 3))
    done[0] = min(range(len(tiles)), key=lambda j: (far(j), -j)); i = nearest(); fails = 0
    if abs(tiles[i][0] - s.pos[0]) + abs(tiles[i][1] - s.pos[1]) > 0:
        log("to the route at", tiles[i], "from", s.pos); s.go(tiles[i], 0, 90)
    while True:
        open(B / "quest-mode", "w").close()
        i = nearest()
        if i >= len(tiles) - 1 and s.pos == tiles[-1]: log("route", name, "done at", s.pos); return True
        if s.pos != tiles[i]:      # off the line (pushed, overshot, or a fight moved her): back onto it
            before = s.pos
            try:
                if far(i) <= 4: toward(tiles[i])
                elif not s.go(tiles[i], 0, 45): fails += 1
            except nav.Battle:
                log("fight near the route at", s.pos); r = s.fight(); log("fight", r)
                if r == "lost": return False
                if low(): log("health", round(low(), 2), "- going back to heal first"); return "heal"
                continue
            except RuntimeError as e:
                if "lost track" not in str(e): raise
                s.relocate()
            if s.pos == before: fails += 1
            if fails in (3, 5): s.unstick(); s.relocate()
            if fails > 6: log("cannot get back onto the route at", s.pos); return False
            continue
        if i >= len(tiles) - 1: return True
        key, n = runs(tiles, i); want = tiles[i + n]; before = s.pos
        if getattr(s, "_same", 0) >= 3:      # the same step keeps going nowhere: something stands in the way. Plan round it to a tile further on
            s._same = 0; log("blocked at", s.pos, "- going round to", tiles[min(i + 4, len(tiles) - 1)])
            try: s.go(tiles[min(i + 4, len(tiles) - 1)], 0, 40)
            except Exception as e: log("going round:", e)
            continue
        try: m = s.step(key, n)
        except nav.Battle:
            log("fight on the route at", s.pos); r = s.fight(); log("fight", r, "- back on the route")
            if r == "lost": return False
            if low(): log("health", round(low(), 2), "- going back to heal first"); return "heal"
            continue
        except RuntimeError as e:
            if "lost track" not in str(e): raise
            log(str(e), "- finding the place again"); s.relocate(); continue
        log(time.strftime("%H:%M:%S"), "route", key, n, "->", s.pos, "want", want)
        s._same = getattr(s, "_same", 0) + 1 if s.pos == before else 0
        if s.pos in tiles: fails = 0
        else:
            fails += 1
            if fails >= 3: log("off the route three times: finding the place again"); s.relocate(); fails = 0
        if m == 0:      # blocked here: a wild Pokemon stands in the way, or the picture misled the step
            s._still = getattr(s, "_still", 0) + 1
            if s._still >= 3: s._still = 0; s.unstick(); s.relocate()

if __name__ == "__main__":
    a = sys.argv[1:]
    if a[0] == "make": print(len(make(a[1], [tuple(map(int, p.split(","))) for p in a[2:]])), "tiles")
    elif a[0] == "list": print("\n".join(f"{k}: {len(v['tiles'])} tiles {v['tiles'][0]} -> {v['tiles'][-1]}" for k, v in load().items()))
    elif a[0] == "walk":
        sys.argv = ['x', 'x', '0,0']      # as explore.py: trek reads a start tile from here
        ok = walk(a[1], len(a) > 2 and a[2] == "back"); sys.exit(0 if ok else 1)
