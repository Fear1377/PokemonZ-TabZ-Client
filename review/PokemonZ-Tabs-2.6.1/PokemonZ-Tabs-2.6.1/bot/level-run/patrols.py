"""Memory of where each wild Pokemon walks, so routes can avoid them (or meet them on purpose).

  record(area, seen)   seen = [(name, (r,u)), ...] from trek.seen(); at most one entry every 2 s
  load(days=7)         the sightings
  busy(area, hour)     {(r,u): weight} - tiles where Pokemon were seen, nearby tiles too, more weight for the same time of day
  summary()            writes patrols.md: for each area and Pokemon, where it walks and when
Disk: patrols.jsonl keeps its newest half when it passes 3 MB."""
import json, time, collections
from pathlib import Path
B = Path(__file__).resolve().parent
LOG = B / "patrols.jsonl"; MD = B / "patrols.md"
_t = [0.0, 0.0]

def record(area, seen):
    now = time.time()
    if not seen or now - _t[0] < 2: return
    _t[0] = now
    try:
        if LOG.exists() and LOG.stat().st_size > 3_000_000:
            lines = LOG.read_text(encoding="utf8").splitlines(); LOG.write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf8")
        with LOG.open("a", encoding="utf8") as f: f.write(json.dumps(dict(t=round(now), a=area, s=[[n, int(p[0]), int(p[1])] for n, p in seen])) + "\n")
        if now - _t[1] > 600: _t[1] = now; summary()
    except Exception: pass

def load(days=7):
    out = []; since = time.time() - days * 86400
    try:
        for l in LOG.read_text(encoding="utf8").splitlines():
            try: d = json.loads(l)
            except ValueError: continue
            if d["t"] >= since: out.append(d)
    except OSError: pass
    return out

def busy(area=None, hour=None, days=7):
    """Route cost near tiles where wild Pokemon were seen. Same hour of day (+-1) counts three times as much."""
    w = collections.Counter()
    for d in load(days):
        if area and d["a"] != area: continue
        h = time.localtime(d["t"]).tm_hour; k = 3 if hour is not None and min(abs(h - hour), 24 - abs(h - hour)) <= 1 else 1
        for n, r, u in d["s"]:
            for i in range(-1, 2):
                for j in range(-1, 2): w[(r + i, u + j)] += k * (2 if (i, j) == (0, 0) else 1)
    return w

def summary():
    rows = collections.defaultdict(list)
    for d in load(30):
        h = time.localtime(d["t"]).tm_hour
        for n, r, u in d["s"]: rows[(d["a"] or "?", n)].append((r, u, h))
    out = ["# Wild Pokemon paths", "", "Where each Pokemon was seen while walking (tiles are (r,u) on the atlas map). Built from patrols.jsonl.", ""]
    for area in sorted({a for a, _ in rows}):
        out += [f"## {area}", "", "| Pokemon | Sightings | Area it walks (r / u range) | Most seen tiles | Hours seen |", "|---|---|---|---|---|"]
        for (a, n), v in sorted(rows.items(), key=lambda x: -len(x[1])):
            if a != area: continue
            rs = [x[0] for x in v]; us = [x[1] for x in v]
            top = ", ".join(f"({r},{u})" for (r, u), _ in collections.Counter((x[0], x[1]) for x in v).most_common(4))
            hrs = ", ".join(f"{h}:00" for h, _ in collections.Counter(x[2] for x in v).most_common(3))
            out.append(f"| {n} | {len(v)} | r {min(rs)}..{max(rs)} / u {min(us)}..{max(us)} | {top} | {hrs} |")
        out.append("")
    MD.write_text("\n".join(out) + "\n", encoding="utf8")
