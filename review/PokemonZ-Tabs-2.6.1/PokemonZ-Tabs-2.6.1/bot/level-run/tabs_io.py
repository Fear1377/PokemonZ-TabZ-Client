"""Client side of tabs_host.py: same calls as fast_io.py, but for the game inside PokemonZ Tabs."""
import json, re, subprocess, sys, time
from hashlib import sha256
from multiprocessing.connection import Client
from pathlib import Path
from threading import Lock
from PIL import Image
import eggs, requests_guard
from control_priority import refusal

HERE = Path(__file__).resolve().parent
import os
INFO = Path(os.environ.get("PZ_TABS_INFO") or HERE / "tabs-host.json")
_c = None; _lock = Lock(); _can_observe = False
_identity = None
_reward = re.compile(r"^You gained [\d,]+ (?:exp|xp|experience)[.!]?$", re.I)
_system = re.compile(r"^(?:You (?:found|leveled|learned)\b|.+ has joined the game!)", re.I)


def connect():
    global _can_observe, _identity
    d = json.loads(INFO.read_text())
    client = Client(d["pipe"], "AF_PIPE", authkey=bytes.fromhex(d["key"]))
    _can_observe = d.get("observe") is True
    from combat_identity import PlayerIdentity
    run = os.environ.get("PZ_RUN_DIRECTORY")
    _identity = PlayerIdentity(sha256(bytes.fromhex(d["key"])).hexdigest(),
                               Path(run) / "combat-profile.json" if run else None)
    return client


def call(name, *args):
    global _c
    with _lock:
        try:
            if _c is None: _c = connect()
            if name == "observe" and not _can_observe:
                return None
            _c.send((name, args))
            if not _c.poll(30):
                raise TimeoutError("The local game response timed out")
            ok, out = _c.recv()
        except (OSError, EOFError, FileNotFoundError, ValueError) as e:
            if _c is not None: _c.close()
            _c = None; raise RuntimeError("PokemonZ Tabs host isn't answering: " + str(e)) from None
    if not ok:
        if stop := refusal(out):
            raise stop
        raise RuntimeError(out)
    return out


def claim(allies,slot):
    if _identity is None or not _identity.saw_no_owner(allies):
        return False
    _identity.keep_roles(allies,slot)
    return True


def wrong_battler(frame):
    return bool(_identity is not None and _identity.wrong_battler(frame))


def alive():
    try: call("state"); return True
    except RuntimeError as e: return "isn't answering" not in str(e)


def launch(exe, data):
    if alive(): return
    INFO.unlink(missing_ok=True)
    log = (HERE / "tabs-host.log").open("ab")
    subprocess.Popen([sys.executable, str(HERE / "tabs_host.py"), "--exe", str(exe), "--data", str(data)], stdout=log, stderr=log,
                     stdin=subprocess.DEVNULL, creationflags=0x08000000 | 0x200)
    for _ in range(60):
        time.sleep(.5)
        if INFO.exists() and alive(): return
    raise RuntimeError("PokemonZ Tabs host did not start")


# The game's own text differs a little from PC to PC (fonts, smoothing), so it is read from its labels instead of the picture.
# The map name is then drawn the way the saved pictures have it, and the numbers travel along in image.info["hud"].
_maps = {}
def _map(name):
    ref = {"Tiny Pueblo": "locked.png", "Karp Kove": "kove-level8.png", "Mellow Meadow": "meadow-return2.png"}.get(name)
    if ref and name not in _maps: _maps[name] = Image.open(HERE / ref).convert("RGB").crop((855, 65, 958, 81))
    return _maps.get(name)
def observe():
    observed = call("observe")
    if observed is None:
        return call("labels"), None, False
    return observed[0], observed[1], len(observed) >= 3 and observed[2] is True


def snap():
    captured=time.monotonic()
    labels, pixels, ready = observe()
    if requests_guard.refuse(call, labels):
        captured=time.monotonic()
        labels, pixels, ready = observe()
    im = Image.frombytes("RGB", (960, 608), pixels if pixels is not None else call("snap"), "raw", "BGRX")
    annotate(im,labels,ready,captured)
    if _identity is not None:
        _identity.observe(im)
    return im


def annotate(im,labels,ready,captured):
    """Decode labels from the same capture without requests, input or identity writes."""
    im.info["captured"]=captured
    hud = {}
    for x, y, t in labels:
        t = t.strip()
        role_text=t.casefold()
        # Chat and older battle messages cannot grant control of a unit.
        if x<32 and y>=370:
            role_text=""
        if re.match(r"^(?:choose|select|switch to) (?:your |a |another )?(?:partner|pok[e\u00e9]mon)\b",role_text):
            hud["chooser"]=True
        if re.search(r"\b(?:ally|partner)\b.*\bturn\b|\bturn\b.*\b(?:ally|partner)\b",role_text):
            hud["turnRole"]="ally"
        elif re.search(r"\b(?:player|main pok[eé]mon)\b.*\bturn\b|\bturn\b.*\b(?:player|main pok[eé]mon)\b",role_text):
            hud["turnRole"]="me"
        if 687 <= x <= 948 and 455 <= y <= 574 and t:
            hud.setdefault("moveLabels",[]).append((x,y,t))
        if 365<=x<=590 and 467<=y<=575:
            if re.fullmatch(r"(?:partner|ally)(?:'s)? turn[!.]?",t,re.I):
                hud["turnRole"]="ally"
            elif re.fullmatch(r"(?:main Pok[eé]mon|player)(?:'s)? turn[!.]?",t,re.I):
                hud["turnRole"]="me"
        if x < 20 and 380 <= y <= 392: hud["log"] = t.splitlines()
        if 0 <= x < 32 and 445 <= y <= 590 and t:
            eggs.read(eggs.lines(t))
        if 0 <= x < 32 and 445 <= y <= 590 and "\n" in t:
            lines = t.splitlines()
            if any(_reward.fullmatch(line.strip()) or _system.match(line.strip()) for line in lines):
                if len(lines) > len(hud.get("xpLog", ())):
                    hud["xpLog"] = lines
        if t == "Ok" and 0 <= x < 400 and 370 <= y <= 445: hud["ok"] = True
        if 845 <= x <= 880 and 58 <= y <= 72 and t: hud["map"] = t
        if 845 <= x <= 880 and 58 <= y <= 72 and _map(t): im.paste(_map(t), (855, 65))
        elif 590 <= x <= 625 and 570 <= y <= 600 and t.startswith("Lv.") and t[3:].isdigit(): hud["level"] = int(t[3:])
        elif t.isdigit() and 635 <= x <= 655 and 503 <= y <= 518: hud["pp"] = int(t)
        elif t.isdigit() and 605 <= x <= 630 and 468 <= y <= 484: hud["hp"] = int(t)
        elif t.isdigit() and 608 <= x <= 628 and 540 <= y <= 555: hud["mp"] = int(t)
    if "hp" in hud and "level" in hud: hud["health"] = min(1, hud["hp"] / (2 * hud["level"] + 10))   # 46, 48, 50 at levels 18, 19, 20
    im.info["hud"] = hud
    im.info["game_window_active"] = ready
    return im
def pointer(): return tuple(call("pointer"))
def snap_pointer(): return snap(), pointer()
POINTER = [None]                              # where the last of these put the game's pointer

def hover(x, y): POINTER[0] = int(x), int(y); call("hover", int(x), int(y))
def click_here(x, y): POINTER[0] = int(x), int(y); call("click_here", int(x), int(y))
def click(x, y): POINTER[0] = int(x), int(y); call("click", int(x), int(y))
def right_click(x, y): POINTER[0] = int(x), int(y); call("right_click", int(x), int(y))
def move(key, seconds): call("move", key, float(seconds))

def try_move_tiles(key, tiles):
    try:
        supports_batches=json.loads(INFO.read_text()).get("move_tiles") is True
    except (OSError, ValueError):
        return False
    if not supports_batches:
        return False
    call("move_tiles",key,int(tiles))
    return True
def ally_ready(): return call("ally_ready")
def ally_click(slot): return call("ally_click", int(slot))
def ally_moves():
    try:
        available=json.loads(INFO.read_text()).get("ally_moves") is True
    except (OSError, ValueError):
        return None
    return call("ally_moves") if available else None
def ally_shot(path): return call("ally_shot", str(path))
def close():
    global _c
    if _c: _c.close(); _c = None
