"""PokemonZ AutoLevel: a standalone supervisor that levels the character to a target level.

It runs on its own (no Claude/Codex session needed). Each cycle it:
  1. makes sure the silent WSL guest (private Xvfb display :87, null audio, isolated network) is up,
  2. makes sure the BYOND pager is running and signed in, and the Pokemon Z window is open,
  3. clears stray dialogs and re-focuses the game window,
  4. runs one Meadow training round (meadow_grind.py -> seek.py + levels/battle_loop.py),
  5. reads the level badge, writes autolevel-status.json, and recovers from whatever stopped the round.

Stop it any time with "Stop PokemonZ Leveling.cmd" (or create the file stop-autolevel next to this script).
"""
import argparse, json, os, random, subprocess as sp, sys, time, traceback
try:
    import numpy, PIL  # noqa: F401  (the fight code needs both)
except ImportError as e:
    sys.exit(f"{sys.executable} is missing {e.name}. Start AutoLevel with the .cmd files, which pick or build a Python that has numpy and Pillow.")
from datetime import datetime
from pathlib import Path

B = Path(__file__).resolve().parent
WORK = B.parent
sys.path.insert(0, str(B)); sys.path.insert(0, str(WORK / "levels"))
ENV = {**os.environ, "WSL_UTF8": "1"}
NOWIN = getattr(sp, "CREATE_NO_WINDOW", 0)
DISTRO = json.loads((B / "guest.json").read_text(encoding="utf-8-sig"))["name"]
assert DISTRO.startswith("Codex-PokemonZ-Silent-")
STATUS = B / "autolevel-status.json"
LOG = B / "autolevel.log"
STOP = B / "stop-autolevel"
EVENTS = B / "meadow-events.jsonl"
CONFIG = B / "autolevel-config.json"
keep = []  # helper processes that must outlive individual rounds

def now(): return datetime.now().astimezone().isoformat(timespec="seconds")
def log(msg, **extra):
    row = dict(time=now(), msg=msg, **extra)
    line = json.dumps(row)
    print(line, flush=True)
    with LOG.open("a", encoding="utf8") as f: f.write(line + "\n")
status = dict(state="starting", level=None, startLevel=None, target=None, rounds=0, recoveries=0,
              lastEvent=None, startedAt=now())
def put(**kv):
    status.update(kv, updatedAt=now())
    STATUS.write_text(json.dumps(status, indent=2), encoding="utf8")

# ---------- guest (WSL) ----------
def root(script, timeout=120):
    r = sp.run(["wsl.exe", "-d", DISTRO, "--cd", "/", "--exec", "sh", "-se"], env=ENV, input=script.encode(),
               capture_output=True, timeout=timeout, creationflags=NOWIN)
    if r.returncode: raise RuntimeError("guest root step failed: " + r.stderr.decode(errors="replace")[-600:])
    return r.stdout.decode(errors="replace")

def guest_alive():
    out = root('p=$(cat /var/lib/pz/namespace.pid 2>/dev/null || true); '
               'if test -n "$p" && kill -0 "$p" 2>/dev/null && test -f /var/lib/pz/verified && '
               'nsenter -t "$p" -m -n -- test -S /tmp/.X11-unix/X87; then echo ok; fi')
    return out.strip() == "ok"

def start_guest():
    """Re-create the isolated namespace (after a reboot / WSL shutdown). Software is already installed in the distro."""
    log("starting silent guest")
    root('''rm -f /var/lib/pz/verified /var/lib/pz/namespace.ready /var/lib/pz/finish /var/lib/pz/extended
sed 's/^for i in $(seq 1 5400); do$/while :; do/' /var/lib/pz/namespace.sh > /var/lib/pz/namespace-forever.sh
chmod +x /var/lib/pz/namespace-forever.sh''')
    nslog = (B / "namespace.log").open("ab")
    keep.append(sp.Popen(["wsl.exe", "-d", DISTRO, "--cd", "/", "--exec", "unshare", "-m", "-n", "--",
                          "/var/lib/pz/namespace-forever.sh"], env=ENV, stdout=nslog, stderr=sp.STDOUT, creationflags=NOWIN))
    for _ in range(60):
        if root("test ! -f /var/lib/pz/namespace.ready || echo yes").strip() == "yes": break
        time.sleep(.5)
    else: raise RuntimeError("isolated namespace did not start")
    pid = root("cat /var/lib/pz/namespace.pid").strip()
    slog = (B / "slirp.log").open("ab")
    keep.append(sp.Popen(["wsl.exe", "-d", DISTRO, "--cd", "/", "--exec", "slirp4netns", "--configure",
                          "--disable-host-loopback", pid, "tap0"], env=ENV, stdout=slog, stderr=sp.STDOUT, creationflags=NOWIN))
    time.sleep(1.5)
    root("nsenter -t " + pid + " -m -n -- sh -se <<'PZSTEP'\n" + '''/var/lib/pz/setup-net.sh
su pzgame -s /bin/sh -c '/usr/local/bin/pz-user Xvfb :87 -screen 0 1200x800x24 -nolisten tcp -noreset > /home/pzgame/xvfb.log 2>&1 < /dev/null &'
for i in $(seq 1 60);do test -S /tmp/.X11-unix/X87 && break;sleep .1;done
su pzgame -s /bin/sh -c '/usr/local/bin/pz-user xset -b'
su pzgame -s /bin/sh -c '/usr/local/bin/pz-user pulseaudio -n -F /home/pzgame/guest-null.pa --disallow-module-loading=yes --disable-shm=yes --exit-idle-time=-1 --daemonize=yes --log-target=file:/home/pzgame/pulse.log'
su pzgame -s /bin/sh -c '/usr/local/bin/pz-user python3 /home/pzgame/null-proof.py'
touch /var/lib/pz/verified''' + "\nPZSTEP\n", timeout=180)
    wmlog = (B / "openbox.log").open("ab")
    keep.append(sp.Popen([sys.executable, str(B / "guest.py"), "openbox"], env=ENV, stdout=wmlog, stderr=sp.STDOUT, creationflags=NOWIN))
    time.sleep(2)
    if not guest_alive(): raise RuntimeError("guest started but display check failed")
    log("silent guest ready", namespacePid=pid)

def ensure_keeper():
    """The Codex run's keeper holds /var/lib/pz/namespace.pid for only 8 h. Hand that role to one with no time limit,
    inside the same namespace, so the display and network stay exactly as verified."""
    if root('p=$(cat /var/lib/pz/namespace.pid); test "$(cat /var/lib/pz/forever.pid 2>/dev/null || true)" != "$p" || echo yes').strip() == "yes": return
    old = root("cat /var/lib/pz/namespace.pid").strip()
    klog = (B / "keeper.log").open("ab")
    keep.append(sp.Popen(["wsl.exe", "-d", DISTRO, "--cd", "/", "--exec", "nsenter", "-t", old, "-m", "-n", "--", "sh", "-c",
                          "set -eu; test ! -e /mnt/c; test ! -e /dev/snd; test -S /tmp/.X11-unix/X87; "
                          "echo $$ > /var/lib/pz/new-pid; cp /var/lib/pz/new-pid /var/lib/pz/forever.pid; "
                          "mv /var/lib/pz/new-pid /var/lib/pz/namespace.pid; "
                          "while test ! -e /var/lib/pz/finish; do sleep 5; done"],
                         env=ENV, stdout=klog, stderr=sp.STDOUT, creationflags=NOWIN))
    for _ in range(20):
        time.sleep(.5)
        if root("cat /var/lib/pz/namespace.pid").strip() != old: break
    else: raise RuntimeError("could not extend the guest namespace")
    if not guest_alive(): raise RuntimeError("guest display check failed after extending the namespace")
    log("guest namespace extended without a time limit", was=old)

def other_clients():
    """Game clients of other seats in this distro. The server drops a second client from this connection."""
    rows = root("ps -eo user,pid,comm | awk '$3==\"dreamseeker.exe\" && $1!=\"pzgame\" {print $1\":\"$2}'").split()
    return rows

# ---------- game process ----------
def gshell(code, timeout=20):
    from guest import command
    r = command(["sh", "-c", code], timeout=timeout)
    return r.stdout.decode(errors="replace")

def running(exe): return bool(gshell(f"ps -eo user,comm | grep -E '^pzgame +{exe}$' || true").strip())

def ensure_pager():
    if running("byond.exe"): return
    log("launching BYOND pager")
    plog = (B / "pager-host.log").open("ab")
    keep.append(sp.Popen([sys.executable, str(B / "guest.py"), "sh", "-c",
                          "cd /opt/pz/byond/bin && exec wine byond.exe >/home/pzgame/pager.log 2>&1"],
                         env=ENV, stdout=plog, stderr=sp.STDOUT, creationflags=NOWIN))
    for _ in range(60):
        time.sleep(1)
        if running("byond.exe"): break
    else: raise RuntimeError("BYOND pager did not start")
    time.sleep(12)  # let the login dialog render
    r = sp.run([sys.executable, str(B / "signin.py")], capture_output=True, timeout=120, creationflags=NOWIN)
    log("pager sign-in", rc=r.returncode, out=r.stdout.decode(errors="replace")[-300:])
    time.sleep(10)

def close_stray_windows():
    """Close untitled 400x400 popups (BYOND notices) that steal focus from the game - the cause of the 1:52 PM stop."""
    gshell('''for w in $(xdotool search --onlyvisible --name '.*' 2>/dev/null); do
  n=$(xdotool getwindowname "$w" 2>/dev/null || true)
  if test -z "$n" && xwininfo -id "$w" | grep -q 'Width: 400' && xwininfo -id "$w" | grep -q 'Height: 400'; then xdotool windowclose "$w"; fi
done; true''')

def screen(tag):
    """Save the whole private :87 display so a failure can be diagnosed afterwards."""
    try:
        from guest import command
        r = command(["sh", "-c", "xwd -root -silent | magick xwd:- png:-"], timeout=30)
        if r.returncode == 0 and r.stdout:
            (B / f"autolevel-screen-{tag}.png").write_bytes(r.stdout)
        names = gshell("for w in $(xdotool search --onlyvisible --name '.*' 2>/dev/null); do "
                       "echo \"$w|$(xdotool getwindowname $w 2>/dev/null)|$(xwininfo -id $w | grep -E 'Width|Height' | tr -s ' ' | tr '\\n' ' ')\"; done; true")
        log("display snapshot", tag=tag, windows=names.strip().splitlines()[:25])
    except Exception as e:
        log("display snapshot failed", error=str(e)[-200:])

focus_fail = [0]
def refocus():
    import play
    close_stray_windows()
    try:
        play.focus(); focus_fail[0] = 0; ok = True
    except Exception as e:
        log("focus failed", error=str(e)[-200:]); focus_fail[0] += 1; ok = False
    time.sleep(.6)
    return ok

def ensure_game(server):
    ensure_pager()
    if running("dreamseeker.exe"):
        if refocus(): return
        if focus_fail[0] < 3: raise RuntimeError("game process running but no 960x608 Pokemon Z window yet")
        screen("no-window"); log("restarting stuck game process"); kill_game(); focus_fail[0] = 0
    others = other_clients()
    if others:
        raise RuntimeError("another game client holds this connection's one server slot: " + ", ".join(others))
    log("game window missing; rejoining saved character")
    import rejoin
    if server:
        src = (B / "rejoin.py").read_text()
        if "207.180.218.157:55290" in src and server != "207.180.218.157:55290":
            rejoin_code = src.replace("207.180.218.157:55290", server)
            exec(compile(rejoin_code, "rejoin.py", "exec"), rejoin.__dict__)
    rejoin.relaunch()
    status["recoveries"] += 1
    refocus()

def kill_game():
    gshell("kill $(ps -eo pid,comm | awk '/dreamseek/{print $1}') 2>/dev/null || true; sleep 3; kill -9 $(ps -eo pid,comm | awk '/dreamseek/{print $1}') 2>/dev/null || true; true"); time.sleep(4)

def read_level():
    import level_badge, fast_io
    for _ in range(8):
        try:
            im = fast_io.snap(); lv = level_badge.read(im)["level"]
            if lv: level_badge.KNOWN_LEVEL.write_text(str(lv)); return lv, im
        except Exception: pass
        time.sleep(.5)
    return None, None

def wiggle():
    import fast_io
    for k in random.sample(["Left", "Right", "Up", "Down"], 4):
        try: fast_io.move(k, random.uniform(.3, .8))
        except Exception: break

def last_event(since):
    if not EVENTS.exists(): return None
    with EVENTS.open("rb") as f:
        f.seek(since); rows = [l for l in f.read().decode(errors="replace").splitlines() if l.strip()]
    return json.loads(rows[-1]) if rows else None

def round_once(target):
    """One meadow_grind round, run as its own process so a crash never kills the supervisor."""
    for p in (B / "stop-battle-loop", B / "meadow-checkpoint"):
        if p.exists() and not STOP.exists(): p.unlink()
    start = EVENTS.stat().st_size if EVENTS.exists() else 0
    code = f"import meadow_grind; meadow_grind.meadow_trial({int(target)})"
    with (B / "autolevel-rounds.log").open("ab") as out:
        sp.run([sys.executable, "-u", "-c", code], cwd=str(B), stdout=out, stderr=sp.STDOUT, creationflags=NOWIN)
    ev = last_event(start)
    return (ev or {}).get("event", "no event"), ev

def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    cfg = json.loads(CONFIG.read_text()) if CONFIG.exists() else {}
    ap.add_argument("--target", type=int, default=cfg.get("target", 30))
    ap.add_argument("--hours", type=float, default=cfg.get("maxHours", 12), help="stop after this many hours")
    ap.add_argument("--server", default=cfg.get("server", ""), help="override game address host:port")
    ap.add_argument("--check", action="store_true", help="only bring up guest + game, read the level, and exit")
    a = ap.parse_args()
    # single instance: an old window left running would fight this one for the game
    lock = B / "autolevel.lock"
    try:
        if lock.exists():
            old = int(lock.read_text().strip() or 0)
            alive = sp.run(["tasklist", "/FI", f"PID eq {old}", "/NH"], capture_output=True, text=True,
                           creationflags=NOWIN).stdout
            if str(old) in alive and old != os.getpid():
                sys.exit(f"AutoLevel is already running (process {old}). Close that window or run Stop first.")
    except ValueError: pass
    lock.write_text(str(os.getpid()))
    if STOP.exists(): STOP.unlink()
    put(state="starting", target=a.target)
    deadline = time.time() + a.hours * 3600
    strikes = {}; events_from = EVENTS.stat().st_size if EVENTS.exists() else 0
    while not STOP.exists() and time.time() < deadline:
        try:
            if not guest_alive(): start_guest()
            ensure_keeper()
            if not a.check and not running("dreamseeker.exe"):
                others = other_clients()
                if others:  # never touch another seat's client; start by itself once that client is gone
                    if status["state"] != "waiting for slot": log("waiting: another game client holds the server slot", clients=others)
                    put(state="waiting for slot", lastError="other game client connected: " + ", ".join(others))
                    time.sleep(20); continue
            ensure_game(a.server)
            lv, im = read_level()
            if status["startLevel"] is None and lv: status["startLevel"] = lv
            put(state="running", level=lv)
            if lv and lv >= a.target:
                if im is not None: im.save(B / f"autolevel-goal-{lv}.png")
                put(state="done"); log("target reached", level=lv); return 0
            if a.check:
                screen("check")
                if not lv: log("check failed: no level badge visible"); put(state="check failed"); return 1
                log("check ok", level=lv); put(state="checked"); return 0
            kind, ev = round_once(a.target)
            status["rounds"] += 1
            with EVENTS.open(encoding="utf8") as f: f.seek(events_from); status["wins"] = f.read().count('"fight won"')
            lv2, _ = read_level()
            put(level=lv2 or lv, lastEvent=kind)
            log("round finished", event=kind, level=lv2)
            if kind == "goal": continue
            if lv2 and lv and lv2 > lv: strikes.clear()
            strikes[kind] = strikes.get(kind, 0) + 1
            if kind in ("needs visible game", "controller error", "no event"):
                refocus()
                import recover, play
                try: lost = recover.applicable(play.snap())
                except Exception: lost = False
                if lost:   # a lost fight opens the healer dialog; that is normal play, not a broken game window
                    status["losses"] = status.get("losses", 0) + 1; strikes[kind] = 0
                    log("fight lost; healing and going back", losses=status["losses"], level=lv2 or lv)
                elif strikes[kind] >= 3: kill_game(); strikes[kind] = 0
            elif kind == "search needs review":
                wiggle()
                if strikes[kind] >= 4: kill_game(); strikes[kind] = 0   # rejoin resets the field
            elif kind == "route review":
                import recover, fast_io
                try:
                    if recover.applicable(fast_io.snap()): recover.heal_and_return()
                    if recover.in_town(fast_io.snap()):
                        back = recover.walk_from_town(); log("walked from town to the meadow", ok=back)
                        if back: strikes[kind] = 0
                except Exception as e: log("return to meadow failed", error=str(e)[-200:])
                if strikes[kind] >= 3:
                    put(state="needs attention", reason="character is outside Mellow Meadow and could not walk back")
                    log("stopping: outside Mellow Meadow"); return 2
            elif kind == "unconfirmed attack; review":
                if strikes[kind] >= 6:
                    put(state="needs attention", reason="attacks keep going unconfirmed"); return 2
            status["recoveries"] += 1
        except Exception as e:
            status["recoveries"] += 1
            log("cycle error", error=str(e)[-400:], trace=traceback.format_exc()[-800:])
            put(state="recovering", lastError=str(e)[-300:])
            screen("error")
            if a.check: put(state="check failed"); return 1
            time.sleep(20)
    put(state="stopped" if STOP.exists() else "time limit")
    log("supervisor exit", state=status["state"])
    return 0

if __name__ == "__main__":
    sys.exit(main())
