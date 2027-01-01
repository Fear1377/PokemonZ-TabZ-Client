"""Train until the selected level using the nearest eligible encounter in the current training area."""
import argparse, atexit, json, os, subprocess, sys, time, traceback
from datetime import datetime
from pathlib import Path
from training_options import SPECIES_AREAS, TRAINING_AREAS
from control_priority import ManualIntervention
from training_options import EXIT_NEEDS_PLAYER, EXIT_PAUSED
from run_recovery import RecoveryBudget, ResultsLog
B = Path(__file__).resolve().parent
ap = argparse.ArgumentParser(description=__doc__)
ap.add_argument("--guest", action="store_true"); ap.add_argument("--target", type=int, default=17)
ap.add_argument("--hours", type=float, default=12); ap.add_argument("--fights", type=int, default=0)
ap.add_argument("--area", choices=TRAINING_AREAS, default="auto")
ap.add_argument("--advance-from-kove", action="store_true",
                help="start in Mellow Meadow and fall back if its recent loss rate exceeds 25%%")
ap.add_argument("--stay-in-kove-through-level", type=int,
                help="resume a prior benchmark's Kove fallback through the given level")
ap.add_argument("--species", choices=tuple(SPECIES_AREAS), help="seek this Pokémon in its known training area")
ap.add_argument("--any", action="store_true", help="use the fight code that handles every species")
a = ap.parse_args()
os.environ["PZ_CLIENT"] = "guest" if a.guest else "tabs"
sys.argv = [sys.argv[0]]
sys.path[:0] = [str(B), str(B.parent / "levels")]
import numpy as np
from PIL import Image
import eggs, play, fast_io, level_badge, recover, seek, coast_approach
from kove_memory import ShoreMap, xp_received
from meadow_trial import field_result, meadow_benchmark_area, victory_banner
CLIENT = os.environ["PZ_CLIENT"]
RESULTS, STOP, STATUS = B / "level-results.jsonl", B / ("stop-level-tab" if os.environ.get("PZ_TABS_INFO") else "stop-level"), B / "level-status.json"
FIELDS = {"kove":"Karp Kove", "meadow":"Mellow Meadow", "forest":"Bug Bite Forest", "pass":"Blue Nest Pass"}
SPAWNERS = {"meadow":"MellowMeadow", "forest":"BugBiteForest", "pass":"BlueNestPass"}
KOVE_ENTRANCE = (-34,-39)
KOVE_NEARBY_SPAWNER = (-31,-42)
# Kove atlas coordinates; the other destinations above use the world map.
KOVE_EXIT = (-11,26)
KOVE_CLIFF = (-4,19)
TIERS = ((5,"kove"),(11,"meadow"),(16,"forest"),(20,"pass"))
NOWIN = 0x08000000


class CombatStalled(RuntimeError):
    pass


class CombatProcessFailed(RuntimeError):
    pass


class KoveExitBlocked(RuntimeError):
    pass

label = lambda im: np.asarray(im.crop((855, 65, 958, 81)), dtype=float)
KOVE = label(Image.open(B / "kove-level8.png").convert("RGB"))


def log(msg, **kw):
    print(json.dumps(dict(time=datetime.now().strftime("%H:%M:%S"), msg=msg, **kw)), flush=True)


def where(im):
    if recover.applicable(im): return "healer"
    if play.roster(im): return "battle"
    name=im.info.get("hud",{}).get("map")
    for area,known in FIELDS.items():
        if name==known: return area
    if name=="Tiny Pueblo": return "town"
    if np.mean(abs(label(im) - KOVE)) < 8: return "kove"
    if seek.same_field(im): return "meadow"
    if recover.in_town(im): return "town"
    return "unknown"


def view(im): return np.asarray(im.crop((60, 90, 840, 440)).resize((195, 88)), dtype=float)


def record_stall(frame,reason,**details):
    """Keep one recent game-board sample per recovery reason without saving chat."""
    destination=B/("recovery-"+reason+".png")
    try:
        frame.crop((0,20,960,375)).save(destination)
    except OSError as error:
        log("could not save recovery frame",error=str(error))
    log("route recovery",reason=reason,**details)


def walk(keys,goal,seconds=24,hold=.6):
    """Recheck the map after every step. Return to the route planner if movement stops."""
    end=time.monotonic()+seconds
    im=fast_io.snap()
    initial=where(im)
    stalled=0
    index=0
    while time.monotonic()<end and not STOP.exists():
        if initial in (goal,"battle","healer","unknown") or where(im)!=initial:
            break
        key=keys[index%len(keys)]
        index+=1
        fast_io.move(key,hold)
        latest=fast_io.snap()
        if where(latest)==initial and np.mean(abs(view(latest)-view(im)))<=2.5:
            stalled+=1
            if stalled>=3:
                record_stall(latest,"blocked-transition",area=initial,destination=goal)
                return initial
        else:
            stalled=0
        im=latest
    return where(im)


def acknowledge_beach_intro(frame):
    """Close only the recorded starter dialogue before trying to walk off the beach."""
    import talk
    if CLIENT!="tabs" or where(frame)!="kove" or not frame.info.get("hud",{}).get("ok"):
        return False
    text,buttons=talk.dialog()
    message=" ".join((text or "").casefold().replace("’","'").split())
    if (buttons!=["Ok"] or not message.startswith("ugh... my body aches all over.")
            or "i need to find a way to get back home somehow" not in message or STOP.exists()):
        return False
    if not play.press_button("Ok"):
        return False
    started=time.monotonic()
    while not STOP.exists() and time.monotonic()-started<4:
        current=fast_io.snap()
        if where(current)!="kove" or not current.info.get("hud",{}).get("ok"):
            log("dismissed verified beach introduction",seconds=round(time.monotonic()-started,3))
            return True
        time.sleep(.09)
    if STOP.exists():
        return True
    raise KoveExitBlocked("The introduction did not clear.")


def leave_kove(frame):
    """Cross the surveyed beach exit, verifying the destination by its live map label."""
    current=where(frame)
    if current!="kove" or STOP.exists():
        return current
    if CLIENT!="tabs":
        return walk(("Up","Up","Right"),"meadow")
    from campaign import KoveExit, Retry, RunNav, nav

    path=RunNav("kove",log)
    deadline=time.monotonic()+50
    for attempt in range(2):
        if STOP.exists() or time.monotonic()>=deadline:
            break
        try:
            try:
                path.fix((KOVE_CLIFF,KOVE_EXIT,(0,0)),field=frame)
            except Retry:
                if not attempt or STOP.exists() or time.monotonic()>=deadline:
                    raise
                # A fresh, daylight-normalized recovery frame matched the map
                # after the last raw retry failed. Recheck it before pausing.
                frame=fast_io.snap()
                current=where(frame)
                if current!="kove" or STOP.exists():
                    return current
                hud=frame.info.get("hud",{})
                log("checking settled Kove view",map=hud.get("map"),labelError=round(float(np.mean(abs(label(frame)-KOVE))),2))
                if not hud.get("map") and np.mean(abs(label(frame)-KOVE))<8:
                    frame=frame.copy()
                    frame.info["hud"]={**hud,"map":FIELDS["kove"]}
                path.fix((KOVE_CLIFF,KOVE_EXIT,(0,0)),field=frame)
            if path.scene==FIELDS["kove"] and not STOP.exists():
                remaining=deadline-time.monotonic()
                if remaining<=0:
                    break
                path.walk(KOVE_EXIT,0,remaining,until=lambda p:STOP.exists() or p.scene!=FIELDS["kove"])
                if (path.pos==KOVE_EXIT and path.scene==FIELDS["kove"]
                        and not STOP.exists() and time.monotonic()<deadline):
                    path.step("Up")
        except nav.Battle:
            return "battle"
        except KoveExit:
            # An area change interrupts RunNav.step before it commits a new position.
            pass
        except Retry as error:
            log("Kove position unavailable",reason=str(error),attempt=attempt+1)
            if attempt==0:
                # The starter's shore lies just beyond the atlas. Clear the rock
                # directly north of the spawn, then retry localization once.
                for key in ("Right","Up","Up"):
                    frame=fast_io.snap()
                    current=where(frame)
                    if current!="kove" or STOP.exists():
                        return current
                    if time.monotonic()>=deadline:
                        break
                    fast_io.move(key,.34)
        except RuntimeError as error:
            if "lost track" not in str(error):
                raise
            log("Kove position changed during exit",reason=str(error),attempt=attempt+1)
        frame=fast_io.snap()
        current=where(frame)
        if current!="kove" or STOP.exists():
            return current
    if STOP.exists():
        return current
    record_stall(frame,"blocked-kove-exit",destination="meadow",tile=path.pos)
    raise KoveExitBlocked("Could not verify entry into Mellow Meadow from Karp Kove.")


def travel(area):
    """Cross one area boundary at a time with a fresh map check."""
    for _ in range(3):
        im = fast_io.snap(); w = where(im)
        if STOP.exists() or w in (area, "battle"): return w
        if w == "healer":
            if not recover.heal_and_return():
                raise RuntimeError("The healer acknowledgement did not clear.")
        elif w == "town":
            recover.walk_from_town(24)
        elif w == "meadow":
            reached=walk(("Down", "Down", "Left"), "kove")
            if reached=="kove" and not STOP.exists():
                fast_io.move("Down",.45)
        elif w == "kove":
            return leave_kove(im)
        else:
            record_stall(im,"map-unreadable")
            return w
        if where(fast_io.snap())==w:
            break
    return where(fast_io.snap())


_results = ResultsLog(RESULTS, warn=lambda line: log("skipped a damaged results line", line=line[:120]))


def history(): return _results.rows()


def choose(level, results=()):
    if a.species: return SPECIES_AREAS[a.species]
    if a.area != "auto": return a.area
    if a.stay_in_kove_through_level and (level or 5)<=a.stay_in_kove_through_level:
        return "kove"
    if a.advance_from_kove and (level or 5)<16:
        return meadow_benchmark_area(level,results)
    tiers=[area for minimum,area in TIERS if minimum<=(level or 5)] or ["kove"]
    for area in reversed(tiers[1:]):
        recent=[row["result"] for row in results if row["area"]==area and row["level"]==level][-2:]
        if recent!=["lost","lost"]:
            return area
    return "kove"

_source_navigator = None
_healer = None


def source_travel(frame, area, *, to_spawn=False, alternate=0):
    """Use the surveyed world coordinates and regular spawners for tier changes."""
    global _source_navigator
    from campaign import RunNav, Retry, TOWN, distance, nav, world
    from world_routing import movement_run, route
    start=where(frame)
    if start not in ("town","meadow","forest","pass") or (area not in SPAWNERS and area!="kove"):
        return start
    if _source_navigator is None:
        _source_navigator=RunNav("main",log)
    path=_source_navigator
    avoid_incidental=bool(a.species or (a.area=='forest' and not to_spawn) or area=="kove")
    path.allow_ordinary_encounter=not avoid_incidental
    try:
        scene=frame.info.get("hud",{}).get("map")
        anchors=(path.pos,) if scene and path.frame is not None and path.scene==scene else ()
        if not anchors and scene==TOWN:
            anchors=((3,-2),(0,-1),(3,2),(15,-1))
        path.fix(anchors,field=frame)
        if area=="kove":
            path.walk(KOVE_ENTRANCE,0,95,until=lambda runner:STOP.exists() or runner.scene==FIELDS[area])
            arrived=where(fast_io.snap())
            if arrived=="kove" and not STOP.exists():
                previous=path.pos
                for _ in range(3):
                    if STOP.exists() or path.scene!=FIELDS[area] or world.area(path.pos)!="Beach":
                        break
                    trail=route(path.pos,KOVE_NEARBY_SPAWNER,2,occupied=path.transit_occupants(),
                                verified_origin=True)
                    if not trail or len(trail)<2:
                        break
                    direction,count=movement_run(trail,2)
                    origin=path.pos
                    path.step(direction,count)
                    if path.pos==origin:
                        break
                if path.pos==previous and not STOP.exists():
                    fast_io.move("Down",.50)
                arrived=where(fast_io.snap())
            return arrived
        spawns=world.spawners(SPAWNERS[area]).get(SPAWNERS[area],())
        nearest=sorted(spawns,key=lambda tile:distance(tile,path.pos))[:10]
        occupied=path.transit_occupants() if avoid_incidental else ()
        routes=[trail for tile in nearest if (trail:=route(path.pos,tile,1,occupied=occupied,
                                  allow_encounter=path.allow_ordinary_encounter,verified_origin=True))]
        if routes and not STOP.exists():
            by_distance=sorted(routes,key=len)
            goals=list(dict.fromkeys(trail[-1] for trail in by_distance))
            if to_spawn and a.advance_from_kove and area=='meadow':
                # Prefer hunting near the healer when two sightings require a similar approach.
                reachable={trail[-1]:len(trail)-1 for trail in by_distance}
                near=[tile for tile in goals if reachable[tile]<=len(by_distance[0])+4]
                near.sort(key=lambda tile:reachable[tile]+distance(tile,(0,-1)))
                goals=near+[tile for tile in goals if tile not in near]
            goal=goals[min(alternate,len(goals)-1)]
            steps=min(len(trail)-1 for trail in by_distance if trail[-1]==goal)
            if to_spawn:
                # A spawn is a search hint. A visible encounter or the next tile is sufficient.
                def found(runner):
                    if STOP.exists():
                        return True
                    return (runner.scene==FIELDS[area] and runner.frame is not None and
                            bool(seek.field_targets(runner.frame,runner.scene,a.species)))
                if steps>1:
                    path.walk(goal,1,min(16,5+steps*1.25),until=found)
            else:
                path.walk(goal,0,min(105,max(45,12+steps*1.1)),
                          until=lambda runner:STOP.exists() or runner.scene==FIELDS[area])
    except nav.Battle:
        return "battle"
    except Retry as error:
        log("world position unavailable",area=start,why=str(error))
    return where(fast_io.snap())


def read_level(frame=None):
    for _ in range(6):
        try:
            im = frame if frame is not None else fast_io.snap()
            frame = None
            lv = level_badge.read(im)["level"]
            if lv: level_badge.KNOWN_LEVEL.write_text(str(lv)); return lv, float(level_badge.portrait_progress(im) or 0), im
        except RuntimeError: pass
        time.sleep(.5)
    return None, 0, None


def settle():
    """Get a picture of the game again after a fight; reward popups can cover it for a moment."""
    for i in range(20):
        try:
            im = fast_io.snap()
            if not play.roster(im): return im
        except RuntimeError:
            if i % 4 == 3:
                try: recover_window()
                except RuntimeError: pass
        time.sleep(.12 if i<5 else .3)
    return None


def recover_window():
    if CLIENT == "guest":
        import autolevel; autolevel.refocus()
    else: play.focus()

def settle_respawn(limit=3.0):
    """Wait for the actual Tiny Pueblo acknowledgment before planning any steps."""
    import talk
    start=time.monotonic()
    while not STOP.exists():
        now=time.monotonic()
        frame=fast_io.snap()
        if where(frame) not in ("town","healer"):
            return False
        words,buttons=talk.dialog()
        message=" ".join((words or "").casefold().split())
        if message in recover.HEALED and buttons==["Ok"]:
            if not STOP.exists() and recover.heal_and_return():
                log("respawn acknowledged",seconds=round(time.monotonic()-start,3))
                return True
            return False
        elif buttons or now-start>=limit:
            break
        time.sleep(.09)
    return False


def heal_on_mapped_route(frame):
    """Use verified world tiles to reach the healer. Leave incidental fights to the level runner."""
    from campaign import Campaign, HEALER_TILE, TOWN, distance, nav, world_routing

    global _healer
    if _healer is None:
        _healer=Campaign(B/"healing-route","level")
    healing=_healer
    path=healing.path
    attempted=set()
    def near_door(runner):
        if STOP.exists():
            return True
        if runner.scene!=TOWN or runner.pos in attempted or distance(runner.pos,HEALER_TILE)>2:
            return False
        return recover.healer_house(runner.raw) is not None
    def confirm_recovery():
        if STOP.exists():
            return False
        attempted.add(path.pos)
        if not healing.heal_at_center():
            return False
        # The click can be acknowledged before the next captured game frame is drawn.
        deadline=time.monotonic()+2
        while recover.applicable(fast_io.snap()):
            if time.monotonic()>=deadline:
                return False
            time.sleep(.06)
        recover.save_hp(1)
        return True

    def approach_door(limit):
        path.walk(HEALER_TILE,0,limit,until=near_door)
        if STOP.exists() or path.pos==HEALER_TILE or not near_door(path):
            return False
        if confirm_recovery():
            log("healed from a nearby tile",tile=path.pos)
            return True
        path.walk(HEALER_TILE,0,12,until=lambda _:STOP.exists())
        return False

    try:
        area=frame.info.get('hud',{}).get('map') if hasattr(frame,'info') else None
        known=_source_navigator
        if area==TOWN:
            path.fix(((3,-2),(0,-1),(0,0)),field=frame)
        elif known is not None and area and known.scene==area and known.frame is not None:
            path.fix((known.pos,),field=frame,post_battle=True)
        else:
            path.fix(field=frame)
        path.avoid_encounters_to_heal=True
        if path.scene==TOWN and path.pos!=HEALER_TILE:
            if near_door(path) and confirm_recovery():
                return True
        if path.scene==TOWN and path.pos in ((3,-2),(2,-2),(1,-2)):
            # Follow the verified south-side approach around the blocked healer corner.
            path.walk((2,-3),0,16)
        if path.scene!=TOWN or path.pos!=HEALER_TILE:
            route=world_routing.route(path.pos,HEALER_TILE,0,verified_origin=True)
            if route is None:
                return False
            steps=len(route)-1
            # Budget for measured travel. The source follower exits early
            # when several consecutive moves make no progress.
            limit=min(150,max(18,8+steps*2.0))
            log("healing route selected", tile=path.pos, steps=steps)
            if approach_door(limit):
                return True
            if path.pos!=HEALER_TILE and not STOP.exists():
                record_stall(fast_io.snap(),"healer-detour",tile=path.pos)
                path.fix((path.pos,),field=fast_io.snap())
                remaining=world_routing.route(path.pos,HEALER_TILE,0,verified_origin=True)
                if remaining:
                    log("relocalized while healing",tile=path.pos,steps=len(remaining)-1)
                    # Discard only temporary movement failures. Recheck live occupancy on every batch.
                    path.transit_blocks.clear()
                    if approach_door(min(120,max(24,len(remaining)*2))):
                        return True
        if path.scene!=TOWN or path.pos!=HEALER_TILE:
            record_stall(fast_io.snap(),"healer-position",tile=path.pos)
            return False
        return confirm_recovery()
    except nav.Battle:
        return None
    except RuntimeError as error:
        log("healing route interrupted", reason=str(error))
    return False


_ready = None


def stop_standby():
    if _ready and _ready.poll() is None:
        _ready.stdin.close()
        try:
            _ready.wait(timeout=4)
        except subprocess.TimeoutExpired:
            _ready.terminate()
            _ready.wait(timeout=4)


atexit.register(stop_standby)


def prepare():
    """Keep the any-species fight code loaded, so that a fight starts without waiting for it."""
    global _ready
    if CLIENT != "tabs" or _ready and _ready.poll() is None: return
    with (B / "level-fights.log").open("ab") as out:
        _ready = subprocess.Popen([sys.executable, "-u", str(B.parent / "levels/battle_any.py"), "--target", "99", "--seconds", "400", "--standby"],
                                  stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT, creationflags=NOWIN)


def started():
    """Run the fight code that stands ready. False when there is none."""
    global _ready
    r, _ready = _ready, None
    if not r or r.poll() is not None: return False
    try: r.stdin.write(b"go\n"); r.stdin.close()
    except OSError: return False
    status=r.wait()
    if status:
        raise CombatProcessFailed(f"Combat worker exited with code {status}. See level-fights.log.")
    return True


def fight(area, level, encounter=None, memory=None, previous_fight_ended=None):
    start_xp=()
    try:
        frame=fast_io.snap()
        hud=frame.info.get("hud",{})
        name=hud.get("map")
        start_xp=hud.get("xpLog",())
        area=next((field for field,label_text in FIELDS.items() if name==label_text),area)
        if name is None and np.mean(abs(label(frame)-KOVE))<8:
            area="kove"
    except RuntimeError: pass
    start = time.time(); (B / "stop-battle-loop").unlink(missing_ok=True)
    idle=round(time.monotonic()-previous_fight_ended,3) if previous_fight_ended is not None else None
    if encounter is not None:
        encounter.setdefault("combatStarted",time.monotonic())
    species = ["--species", "magikarp", "feebas"] if area == "kove" else ["--species", "meadow_gold", "meadow_brown", "wild_rattata", "bidoof"]
    with (B / "level-fights.log").open("ab") as out:
        at = out.tell()
        if not (a.any and started()):
            worker=subprocess.run([sys.executable, "-u", str(B.parent / ("levels/battle_any.py" if a.any or CLIENT=="tabs" else "levels/battle_loop.py")), "--target", "99", "--seconds", "400", *species],
                                  stdout=out, stderr=subprocess.STDOUT, creationflags=NOWIN)
            if worker.returncode:
                raise CombatProcessFailed(f"Combat worker exited with code {worker.returncode}. See level-fights.log.")
    with (B / "level-fights.log").open("rb") as f: f.seek(at); text = f.read().decode(errors="replace")
    rows = []
    for l in text.splitlines():
        try: rows.append(json.loads(l))
        except ValueError: pass
    hits = [r for r in rows if r.get("event") in ("confirmed hit","confirmed equipped move")]
    im = settle()
    if im is None:
        if any(row.get("event")=="combat stalled" for row in rows):
            raise CombatStalled("The Kove battle made no verified progress after arena recovery.")
        log("fight still going", tail=text[-300:]); return None
    w = where(im)
    if victory_banner(im) and not any(r.get("event")=="victory banner" for r in rows):
        rows.append({"event":"victory banner"})
        log("victory banner")
    if w == "unknown" and not im.info.get("hud",{}).get("map"):
        until=time.monotonic()+2
        while w=="unknown" and time.monotonic()<until:
            time.sleep(.12); im=fast_io.snap(); w=where(im)
    lv, pr, _ = read_level(im)
    if a.any and (not a.target or not lv or lv<a.target) and not STOP.exists():
        prepare()
    final_log=im.info.get("hud",{}).get("xpLog",())
    start_xp=(encounter or {}).get("xpLog") or start_xp
    xp=xp_received(start_xp,final_log)
    r = dict(time=datetime.now().isoformat(timespec="seconds"), client=CLIENT, area=area, level=level, result=field_result(w,rows,xp),
             seconds=round(time.time() - start), targetClicks=sum("click" in r.get("event", "") or r.get("event")=="equipped move targeted" for r in rows),
             absorbHits=sum(row.get("event")=="confirmed hit" for row in hits),
             unconfirmed=sum("UNCONFIRMED" in r.get("event", "") or r.get("event")=="equipped move spent PP awaiting effect" for r in rows), boosts=sum(r.get("event") == "Growth used" for r in rows), enemies=max([len(r.get("before") or []) for r in hits] or [0]),
             hp=round(recover.load_hp(), 2), levelAfter=lv, progress=pr, after=w, xpGained=xp,
             equippedHits=sum(row.get("event")=="confirmed equipped move" for row in rows))
    partner_hp=next((row["fraction"] for row in reversed(rows) if row.get("event")=="partner health"),None)
    if partner_hp is not None:
        r["lastPartnerHealth"]=partner_hp
    if idle is not None:
        r["secondsSincePreviousFight"]=idle
    if encounter is not None and "approachSeconds" in encounter:
        elapsed=time.monotonic()-encounter["combatStarted"]+encounter.get("approachSeconds",0)
        r.update(approachSeconds=encounter["approachSeconds"],encounterSeconds=round(elapsed,3),
                 lastApproachSeconds=encounter.get("lastApproachSeconds",encounter["approachSeconds"]),
                 searchAttempts=encounter.get("searchAttempts",1))
    if encounter is not None:
        first_roster=next((len(row["foes"]) for row in rows if row.get("event")=="turn" and row.get("foes")),None)
        visible_pack=encounter.get("visiblePack")
        pack_source="field sighting" if visible_pack else "first combat roster" if first_roster else None
        r.update(visiblePack=visible_pack,observedPack=first_roster,
                 packSource=pack_source)
    if encounter is not None and area=="kove" and memory is not None:
        pack=visible_pack or (min(first_roster,6) if first_roster else None)
        memory.reward(encounter.get("landmark"),pack,xp if r["result"]=="won" else 0,
                      r.get("encounterSeconds",r["seconds"]))
        memory.save()
    _results.append(r)
    log("fight " + r["result"], **{k: v for k, v in r.items() if k not in ("time", "client", "result")})
    return r


def engage(area, frame=None, memory=None, encounter=None, missed_searches=0):
    if area == "kove":
        return coast_approach.run(frame,memory,encounter,species=a.species,stopped=STOP.exists)
    scout = None
    if area in SPAWNERS:
        scout = lambda current: source_travel(current,area,to_spawn=True,alternate=missed_searches)=="battle"
    return seek.approach(36,a.species,initial=frame,name=FIELDS.get(area,frame.info.get("hud",{}).get("map") if frame else None),
                         stopped=STOP.exists,scout=scout,encounter=encounter,navigator=lambda: _source_navigator,
                         prefer_isolated=a.advance_from_kove and area=="meadow" and a.species is None)


def recover_search(frame,area,attempt):
    """Leave a repeatedly empty search sector using a verified alternate route."""
    if STOP.exists():
        return False
    here=where(frame)
    record_stall(frame,"empty-search",area=area,observed=here,attempt=attempt)
    if here=="battle":
        return True
    if here!=area:
        return here in FIELDS or here in ("healer","town")
    if area=="kove":
        # Seek new beach ground, stopping immediately once a roster or target appears.
        for key in (("Down","Right","Down") if attempt%2 else ("Left","Down","Left")):
            if STOP.exists():
                return False
            if where(frame)!="kove" or coast_approach.target_points(frame,a.species):
                break
            fast_io.move(key,.38)
            frame=fast_io.snap()
        return where(frame) in ("kove","meadow","battle")
    if area in SPAWNERS:
        return source_travel(frame,area,to_spawn=True,alternate=attempt+1) in (area,"battle")
    return False


def ensure_game():
    if CLIENT == "guest":
        import autolevel
        if not autolevel.guest_alive(): autolevel.start_guest()
        autolevel.ensure_keeper(); autolevel.ensure_game("")
    else:
        import tabs_join; tabs_join.ensure()


def new_client_open():
    """the player opened PokemonZ Tabs: free the server's one character slot for it."""
    return CLIENT == "guest" and "PokemonZTabs" in subprocess.run(["tasklist", "/FI", "IMAGENAME eq PokemonZTabs.exe", "/NH"], capture_output=True, text=True, creationflags=NOWIN).stdout


def return_to_safety(reason, budget, frame=None):
    """Recover from a stuck state instead of ending the run.

    Resets the route planners and the waiting combat worker, then tries to walk to the
    Tiny Pueblo healer (a known anchor) and heal. Returns False once the recovery budget
    is spent, so a run that keeps failing in the same way still stops."""
    global _source_navigator,_healer
    if not budget.take(reason):
        log("recovery budget spent", reason=reason, recoveries=budget.used)
        return False
    log("recovering", reason=reason, attempt=budget.used, of=budget.limit)
    try:
        frame=frame if frame is not None else fast_io.snap()
        record_stall(frame,"recover-"+reason.split()[0].lower())
    except Exception as error:
        log("could not capture recovery frame", error=str(error)[-200:])
    stop_standby()
    _healer=None
    _source_navigator=None
    time.sleep(budget.pause())
    try:
        recover_window()
        frame=fast_io.snap()
        here=where(frame)
        if here=="battle" or STOP.exists():
            return True
        if here=="healer":
            recover.heal_and_return()
        elif here=="kove":
            leave_kove(frame)
        elif here in ("meadow","town","forest","pass") and CLIENT=="tabs":
            healed=heal_on_mapped_route(frame)
            log("recovery heal", ok=healed)
    except (KoveExitBlocked, RuntimeError) as error:
        log("recovery step did not finish; retrying from the field", error=str(error)[-200:])
    return True


NORTH_EDGE=(-37,227)
NORTH_SHORE=(-37,226)


def walk_north_shore():
    """Follow verified terrain through Blue Nest Pass. Never seek encounters."""
    from campaign import RunNav, PASS, nav, world_routing, world
    if CLIENT!="tabs" or not os.environ.get("PZ_TABS_INFO"):
        log("Open a character in the dashboard before starting this route.")
        return EXIT_NEEDS_PLAYER
    if world.area(NORTH_EDGE)!="Plains2" or world.area(NORTH_SHORE)!="Beach":
        log("North shore tiles unavailable in this world map.")
        return EXIT_NEEDS_PLAYER

    path=RunNav("main",log)
    path.allow_ordinary_encounter=False
    path.shore_travel=True
    deadline=time.monotonic()+min(1200,a.hours*3600)
    failures=0
    crossing=False
    anchor=None
    while time.monotonic()<deadline and not STOP.exists():
        try:
            frame=fast_io.snap()
            scene=frame.info.get("hud",{}).get("map")
            if play.roster(frame):
                level=level_badge.read(frame)["level"]
                result=fight("pass",level)
                if not result or result.get("result")!="won":
                    log("Travel paused after an unconfirmed battle or defeat.")
                    return EXIT_NEEDS_PLAYER
                # The next encounter can start on the very next tile.
                if result.get("hp",1)<2/3:
                    log("Travel paused after victory. Heal before continuing to the north shore.")
                    return EXIT_NEEDS_PLAYER
                log("Incidental battle won. Checking the route again.")
                continue

            if crossing and scene and scene not in world_routing.TRANSIT_AREAS:
                # The beach shares a map name with the southern Kove. Require
                # a local image match at the exact landing before stopping.
                path.fix((NORTH_SHORE,),field=frame,post_battle=True)
                if path.pos==NORTH_SHORE and path.scene==scene:
                    log("North shore reached",tile=path.pos,area=scene)
                    return 0
                log("Unexpected landing after leaving Blue Nest Pass.")
                return EXIT_NEEDS_PLAYER
            if scene not in world_routing.TRANSIT_AREAS:
                log("Start on the mainland between Tiny Pueblo and Blue Nest Pass.")
                return EXIT_NEEDS_PLAYER
            crossing=False
            # RunNav paints each verified move into its in-memory atlas. Keep
            # that same atlas beyond the bundled survey and across fights.
            path.fix((anchor,) if anchor else (),field=frame,post_battle=bool(anchor))
            # A late movement can miss the scroll comparison but pass the
            # independent map check. Count repeated failures at one position.
            if anchor is not None and path.pos!=anchor:
                failures=0
            anchor=path.pos
            if STOP.exists():break
            if path.pos==NORTH_EDGE and path.scene==PASS:
                if not path.clear([NORTH_SHORE]):
                    raise RuntimeError("The landing is occupied.")
                crossing=True
                path.step("Down",1)
                if path.pos==NORTH_EDGE:
                    raise RuntimeError("Shore crossing blocked.")
            else:
                reached=world_routing.follow(path,NORTH_EDGE,0,min(90,deadline-time.monotonic()),
                                             until=lambda p:STOP.exists() or p.scene not in world_routing.TRANSIT_AREAS)
                if not reached and path.pos==anchor:
                    # A moving boss can cover the only forest passage for
                    # several seconds. Recheck fresh frames before giving up.
                    if path.transit_hazards() or path.transit_occupants():
                        log("Waiting for a clear path",tile=path.pos)
                        for _ in range(10):
                            if STOP.exists():return 0
                            time.sleep(.35)
                    raise RuntimeError("No clear route from this tile.")
            anchor=path.pos
            failures=0
        except nav.Battle:
            anchor=path.pos
            continue
        except ManualIntervention:
            return EXIT_NEEDS_PLAYER
        except RuntimeError as error:
            if path.frame is not None and anchor!=path.pos:
                failures=0
                anchor=path.pos
            failures+=1
            log("Rechecking north shore route",attempt=failures,reason=str(error)[:160])
            if failures>=3:
                log("Travel paused. Check the map before resuming.")
                return EXIT_NEEDS_PLAYER
            time.sleep(.6)
    if STOP.exists():return 0
    log("North shore travel time limit reached.")
    return EXIT_NEEDS_PLAYER


def main():
    eggs.listen(log,os.environ.get("PZ_RUN_DIRECTORY"))
    global _source_navigator,_healer
    STOP.unlink(missing_ok=True); end = time.time() + a.hours * 3600; errors = misses = n = 0
    if a.area=="north-shore":
        return walk_north_shore()
    prepared_window = False
    battle_stalls=0
    route_retries=0
    search_retries=0
    memory=ShoreMap(B/"kove-memory.json")
    prior=[]
    if a.advance_from_kove and (B/"starter-trial.json").is_file():
        # Resume the authenticated QA character's recent decision window.
        # Do not double-count these fights in status, rewards or trial totals.
        prior=json.loads((B/"starter-trial.json").read_text(encoding="utf-8")).get("previous",[])[-16:]
    encounter=None
    previous_fight_ended=None
    partner_needs_heal=False
    search_started=None
    search_attempts=0
    respawn_checked=None
    budget=RecoveryBudget()
    while time.time() < end and not STOP.exists():
        try:
            if new_client_open():
                import autolevel; log("PokemonZ Tabs was opened; leaving the old client"); autolevel.kill_game(); return 3
            if not prepared_window or errors:
                ensure_game()
                prepared_window = True
            lv, pr, im = read_level()
            if im is None:
                raise RuntimeError("Could not read the game level from a fresh frame.")
            done = [r for r in history() if r["client"] == CLIENT]
            STATUS.write_text(json.dumps(dict(updated=datetime.now().isoformat(timespec="seconds"), client=CLIENT, level=lv, progress=pr, won=sum(r["result"] == "won" for r in done), lost=sum(r["result"] == "lost" for r in done)), indent=1))
            if a.target and lv and lv >= a.target: im.save(B / f"level-{lv}-{CLIENT}.png"); log("target reached", level=lv); return 0
            if a.fights and n >= a.fights: return 0
            area = choose(lv,prior+done); current = where(im)
            if current=="kove" and acknowledge_beach_intro(im):
                continue
            if current != "battle":
                encounter=None
                if a.any: prepare()
                respawn=False
                if (CLIENT=="tabs" and current in ("healer","town") and done and
                        done[-1].get("result")=="lost" and done[-1].get("after") in ("healer","town")
                        and respawn_checked!=len(done)):
                    respawn_checked=len(done)
                    respawn=settle_respawn()
                    if STOP.exists():
                        break
                    if respawn:
                        partner_needs_heal=False
                        route_retries=0
                    im=fast_io.snap()
                    current=where(im)
                if current=="healer":
                    if not recover.heal_and_return():
                        log("Paused at the town dialog. Check the connection and finish the conversation.")
                        return EXIT_NEEDS_PLAYER
                    log("healer dialogue cleared")
                    im=fast_io.snap()
                    current=where(im)
                    partner_needs_heal=False
                here = (im.info.get("hud") or {}).get("map")
                if current == "unknown" and here:
                    if a.species or a.area!="auto":
                        log("species training needs a known starting area", map=here)
                        print("Move the character to the selected training area, then start again.",flush=True)
                        return EXIT_NEEDS_PLAYER
                    w=area="unknown"
                elif current in (area,"battle"):
                    w=current
                elif CLIENT=="tabs" and area in ("meadow","kove") and current in ("town","meadow"):
                    w=source_travel(im,area)
                    if not STOP.exists() and w not in (area,"battle"):
                        w=travel(area)
                    im=None
                elif area in ("forest","pass") or current in ("forest","pass"):
                    if current=="kove":
                        current=travel("meadow")
                        im=fast_io.snap()
                    destination="meadow" if area=="kove" else area
                    w=current if current in (destination,"battle") else source_travel(im,destination)
                    if w=="meadow" and area=="kove":
                        w=travel("kove")
                    if a.area=='auto' and w in FIELDS and w!=area:
                        area=w  # Keep training if localization or a map gate prevents the transition.
                    im=None
                else:
                    w=travel(area)
                    im=None
                if w != "battle":
                    if STOP.exists():
                        break
                    if w != area: raise RuntimeError(f"could not reach {area}; at {w}")
                    encounter={"recentCoastEntry":area=="kove" and current!="kove","searchAttempt":misses}
                    log("searching for a wild opponent",area=FIELDS.get(area,area))
                    approaching=time.monotonic()
                    if search_started is None:
                        search_started=approaching
                    search_attempts+=1
                    if not engage(area,im,memory,encounter,misses):
                        if STOP.exists():
                            break
                        misses += 1
                        latest=fast_io.snap()
                        play.save(latest,"level-nothing")
                        log("nothing to fight found",area=area,observed_area=where(latest),searches=misses,
                            attemptSeconds=round(time.monotonic()-approaching,3))
                        if area=="kove":memory.save()
                        if misses>=3:
                            if search_retries<2 and recover_search(latest,area,search_retries+1):
                                search_retries+=1
                                misses=0
                                continue
                            if return_to_safety("search found no target",budget,latest):
                                misses=search_retries=0
                                continue
                            log("search paused without a target", area=area, searches=misses)
                            return EXIT_PAUSED
                        continue
                    encounter['lastApproachSeconds']=round(time.monotonic()-approaching,3)
                    encounter['approachSeconds']=round(time.monotonic()-search_started,3)
                    encounter['searchAttempts']=search_attempts
            misses = 0
            search_retries=0
            outcome=fight(area,lv,encounter,memory,previous_fight_ended)
            if outcome:
                # Only a reading from this fight counts. A partner that was not seen
                # (swapped out, or no partner) must not keep an old low reading alive.
                partner_needs_heal=False
                if outcome.get("result")=="won":
                    budget.success()
                search_started=None
                search_attempts=0
                previous_fight_ended=time.monotonic()
                n += 1
                encounter=None
                battle_stalls=0
            errors = 0
        except ManualIntervention as stop:
            log("reading field after manual input",reason=f"{type(stop).__name__}: {stop}")
            errors = 0
            encounter = None
            search_started=None
            search_attempts=0
            misses=search_retries=0
        except KoveExitBlocked as error:
            log("Kove exit blocked",error=str(error))
            if not return_to_safety("Kove exit blocked",budget):
                return EXIT_PAUSED
        except CombatProcessFailed as error:
            log("combat worker failed",error=str(error))
            if not return_to_safety("combat worker failed",budget):
                return EXIT_PAUSED
        except CombatStalled as error:
            battle_stalls+=1
            log("combat recovery", attempt=battle_stalls, error=str(error))
            if battle_stalls>=2:
                battle_stalls=0
                if not return_to_safety("combat stalled",budget):
                    return EXIT_PAUSED
            else:
                recover_window()
        except Exception as e:
            errors += 1; log("problem", error=str(e)[-300:], trace=traceback.format_exc()[-500:] if errors > 1 else "")
            if errors >= 12:
                if return_to_safety("repeated problems",budget):
                    errors=0
                    prepared_window=False
                    continue
                log("stopping after repeated problems"); return EXIT_PAUSED
            time.sleep(min(3, .25 * errors))
            try: recover_window()
            except Exception: pass
    return 0


if __name__ == "__main__": sys.exit(main())
