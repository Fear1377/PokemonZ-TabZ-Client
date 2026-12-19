"""One calibrated guest action. Receipt requires an observed effect on the expected hostile portrait."""
from pathlib import Path
import time
import re
import subprocess
import json
from difflib import SequenceMatcher

import fast_io
import play
from precise_hit import ground_lock,enemy_fill,dark_indicator,AIM


def feed(path):
    tracker=play.b.parent/"tracker-pub/PokemonZTracker.exe"
    run=subprocess.run([str(tracker),"--log","0,384,310,61",str(path)],capture_output=True,
                       encoding="utf8",creationflags=subprocess.CREATE_NO_WINDOW,check=True)
    return json.loads(run.stdout)["logLines"] or []


def actor_line(lines):
    normalize=lambda text: re.sub("[^a-z]","",text.lower())
    # "<player> used Absorb": any character name (the shared package is played by others), never a wild or boss Pokemon
    return any(n.endswith("used"+move) and not n.startswith(("wild","boss")) for n in map(normalize,lines) for move in ("absorb","megadrain"))


def try_cast(foe,player,record):
    # Reconstruct the actual third-party game surface, never infer a valid click from a historical coordinate.
    frame=fast_io.snap()
    state=play.state(frame)
    if not state["own"] or not state["battle"] or len(state["budew"])!=1:
        return "wait"
    same=[f for f in state["wild"] if f["kind"]==foe["kind"] and
          abs(f["x"]-foe["x"])<9 and abs(f["y"]-foe["y"])<9]
    if len(same)!=1: return "wait"
    point=ground_lock(frame,state["budew"][0],same[0])
    if point is None: return "wait"
    fast_io.hover(point["x"],point["y"])
    time.sleep(.10)
    frame=fast_io.snap()
    hot=fast_io.pointer()
    if tuple(hot)!=(point["x"],point["y"]) or tuple(frame.getpixel(tuple(hot))) not in AIM:
        return "wait"
    check=play.state(frame)
    if not check["battle"] or not check["own"] or len(check["budew"])!=1: return "wait"
    foes=[f for f in check["wild"] if f["kind"]==foe["kind"] and abs(f["x"]-foe["x"])<9 and abs(f["y"]-foe["y"])<9]
    if len(foes)!=1:return "wait"
    locked=ground_lock(frame,check["budew"][0],foes[0])
    if not locked or locked["tile"]!=point["tile"]:return "wait"
    if point["kind"] not in ("magikarp","feebas") and dark_indicator(frame,point)<.28:
        return "wait"
    before=enemy_fill(frame,foe["kind"])
    if not before:return "wait"
    stamp=str(time.time_ns())
    pre=play.save(frame,stamp+"-locked")
    fast_io.click_here(*hot)
    record("one highlighted occupied floor click",point=point,pp=state["pp"],before=before)
    start=time.monotonic()
    observation=frame
    after=before
    while time.monotonic()-start<2.2:
        time.sleep(.09)
        observation=fast_io.snap()
        after=enemy_fill(observation,foe["kind"])
        if len(after)<len(before) or (len(after)==len(before) and sum(before)-sum(after)>=2):
            break
    post=play.save(observation,stamp+"-after")
    if "hud" in frame.info:   # the battle log as text: what was added since the click
        oldlog=frame.info["hud"].get("log",[])
        def added():
            log=fast_io.snap().info.get("hud",{}).get("log",[]); return log[len(oldlog):] if len(log)>len(oldlog) else log[-5:] if log!=oldlog else []
        newlog=added(); end=time.monotonic()+1.6
        while time.monotonic()<end and not (actor_line(newlog) and (len(after)==len(before) or any("defeat" in l for l in newlog))):
            time.sleep(.15); newlog=added()
    else: oldlog,newlog=feed(pre),feed(post)
    named=actor_line(newlog)
    # If identical log lines fill the feed, a stable target's observed HP loss still demonstrates contact.
    # A KO needs explicit defeat text; disappearing UI by itself is not damage.
    damage=len(after)==len(before) and sum(before)-sum(after)>=2
    defeated=len(after)<len(before) and any(re.search(r"defeat|faint|knock",line,re.I) for line in newlog)
    ok=named and (damage or defeated)
    record("confirmed hit" if ok else "UNCONFIRMED: no repeat",
           pre=pre.name,post=post.name,species=foe["kind"],before=before,after=after,
           changedLog=oldlog!=newlog,playerAction=named,
           combatLog=[line for line in newlog if re.search(r"absorb|drain|effect|defeat|faint|critical",line,re.I)])
    return "hit" if ok else "unconfirmed"
