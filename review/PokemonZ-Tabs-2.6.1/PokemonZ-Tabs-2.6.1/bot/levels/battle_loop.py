"""Single-player Karp Kove leveling run, using only the isolated game's visible UI."""
import argparse
import json
from pathlib import Path
import sys
import time
import numpy as np
from PIL import Image

root = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(root / "level-run"))
import play
import level_badge
from precise_hit import body_tile, ground_lock
from positioning import path_step


def match(frame, reference, rect, limit):
    first = np.asarray(frame.crop(rect), dtype=np.float32)
    second = np.asarray(reference.crop(rect), dtype=np.float32)
    return float(np.mean(np.abs(first-second))) <= limit


def distance(a,b):
    return max(abs(a["x"]-b["x"])/32, abs(a["y"]-b["y"])/16)


def step_for(frame, player, foe, avoid):
    """A reachable unoccupied neighbour, using the actual Meadow/Kove movement tint."""
    a=np.asarray(frame)
    choices=[]
    for key,dx,dy in [("Right",32,16),("Up",32,-16),("Left",-32,-16),("Down",-32,16)]:
        if key in avoid: continue
        x,y=player["x"]+dx,player["y"]+dy
        if not (8<x<823 and 34<y<400): continue
        patch=a[y+4:y+14,x-8:x+9]
        meadow=(patch[:,:,0]>=47)&(patch[:,:,0]<=52)&(patch[:,:,1]>=120)&(patch[:,:,1]<=134)&(patch[:,:,2]>=31)&(patch[:,:,2]<=55)
        sand=(patch[:,:,0]>=133)&(patch[:,:,0]<=154)&(patch[:,:,1]>=128)&(patch[:,:,1]<=154)&(patch[:,:,2]>=95)&(patch[:,:,2]<=125)
        coverage=float((meadow|sand).mean())
        new_dist=distance({"x":x,"y":y},foe)
        if coverage>.16 and new_dist>.45:
            choices.append((new_dist,-coverage,key,x,y))
    return min(choices) if choices else None


_drain=dict(at=(875,481))
def drain_slot(frame):
    """Identify ready Mega Drain from both its label and its ready image."""
    return (875,545) if all(match(frame,ref,box,6) for ref,box in mega_refs()) else (875,481)


def drain_click(frame,again=False):
    """Press the stronger leeching move that is ready: Mega Drain in the fourth slot, else Absorb. again=True puts it back."""
    if not again:
        _drain["at"]=drain_slot(frame)
    play.click(*_drain["at"])

def mega_refs():
    if "refs" not in _drain:
        full=Image.new("RGB",(960,608)); d=root/"level-run"
        full.paste(Image.open(d/"mega-label.png"),(822,530)); full.paste(Image.open(d/"mega-ready.png"),(816,558))
        _drain["refs"]=[(full,(840,532,912,548)),(full,(818,560,834,576))]   # its name; and no cooldown clock on it
    return _drain["refs"]


def grow(frame,state,record):
    """Use Growth on Budew's own tile (+1 Special Attack stage, so Absorb hits and heals about half again as much)."""
    from precise_hit import grid_origin
    from move_footprint import analyse
    origin=grid_origin(state["budew"][0])
    play.click(743,546); time.sleep(.45)
    chosen=play.snap()
    if not any((q["u"],q["v"])==(0,0) for q in analyse(chosen,origin)["aim"]):
        record("Growth not ready"); return False
    play.click(*origin)
    for _ in range(14):
        time.sleep(.12); pp=level_badge.pp_value(play.snap())
        if pp==2: record("Growth used",ppAfter=pp); return True
    record("Growth not confirmed",ppAfter=pp); return pp not in (6,)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--target",type=int,required=True)
    parser.add_argument("--species",nargs="+",choices=("magikarp","feebas","meadow_gold","meadow_brown","bidoof","wild_rattata"),
                        help="Pursue and target only the named visible opponents.")
    parser.add_argument("--seconds",type=int,default=1200)
    parser.add_argument("--growth-probe",action="store_true",
                        help="Try Growth once on an otherwise empty opening turn, record the actual game response.")
    parser.add_argument("--chain",action="store_true",help="Also approach and enter additional nearby Magikarp encounters.")
    args = parser.parse_args()
    import fast_io
    from confirm_cast import try_cast
    from blue_move import attempt as move_on_floor, step_into_view
    from precise_hit import gauges
    import recover
    play.snap,play.click,play.move=fast_io.snap,fast_io.click,fast_io.move
    reference = Image.open(root / "silent-play/after-selection.png").convert("RGB")
    directory = root / "level-run"
    meadow_img=directory/"mobclose.png"
    meadow=Image.open(meadow_img).convert("RGB") if meadow_img.exists() else None
    stamp = str(int(time.time()))
    origin = time.monotonic()
    last_select = last_target = last_navigation = -10.0
    last_event = last_feedback = -10.0
    last_pp = previous_level = previous_mode = None
    own_since = None; last_view_step = -10.0; own_hp = None
    turn = 0; last_own = -10.0; boosts = 0; boost_turn = 0; blocked = None  # blocked: position with no clear shot at two tiles
    focus_kind = None  # finish the species already wounded before starting on a fresh opponent
    moves = 0
    miss_steps=set()
    previous_step=None
    last_battle_step=-10.0
    last_blue_attempt=-10.0
    aim_probe=-10.0
    field_start=None
    pursuit_started=False
    search_start=False
    stuck=0
    prior_target=None
    prior_delta=None
    last_roam=-10.0
    quadrant=0
    patrol=("Right","Right","Up","Left","Left","Down","Down","Right","Up","Up","Left","Down")
    def record(kind, **values):
        row = dict(atUnix=round(time.time(),3),seconds=round(time.monotonic()-origin,2),event=kind,**values)
        print(json.dumps(row),flush=True)
        with (directory / "battle-events.jsonl").open("a",encoding="utf8") as log:
            log.write(json.dumps(row)+"\n")
    def fresh_state():
        image = play.snap()
        return image,play.state(image)
    while time.monotonic()-origin < args.seconds and not (directory/"stop-battle-loop").exists():
        now = time.monotonic()-origin
        frame, state = fresh_state()
        level = state["level"]["level"]
        mode = "battle" if state["battle"] else "field"
        if level is not None and level != previous_level:
            play.save(frame, f"{stamp}-level-{level}")
            record("level",level=level)
            previous_level = level
        if level is not None and level >= args.target:
            record("target level displayed",level=level)
            return
        if state["pp"] != last_pp and state["pp"] is not None:
            last_feedback=now
        last_pp=state["pp"]
        if mode != previous_mode:
            if mode=="field":
                field_start=now
                pursuit_started=search_start=False
                prior_target=prior_delta=None
                stuck=0
                last_navigation=-10.0
                last_roam=-10.0
            elif field_start is not None:
                record("field to encounter",elapsedSeconds=round(now-field_start,3))
            record("scene",mode=mode,level=level)
            previous_mode=mode
            last_event=now
            miss_steps.clear()
            previous_step=None
        if not match(frame,reference,(841,466,918,485),6):
            if now-last_event>18:
                play.save(frame,f"{stamp}-inspect")
                record("move label or game layout changed")
                return
            time.sleep(.25)
            continue
        fish=[foe for foe in state["wild"] if not args.species or foe["kind"] in args.species]
        if mode == "battle":
            mine=[w for team,_,w in gauges(frame) if team=="green"]
            if len(mine)==1 and mine[0]!=own_hp:
                own_hp=mine[0]; recover.save_hp(own_hp/60)
            if not state["own"]: own_since=None
            elif own_since is None:
                own_since=now
                if now-last_own>3: turn+=1; blocked=None
            if state["own"]: last_own=now
            # A turn with points left but no action for a few seconds: something is hidden behind a tree.
            hidden=not fish or any(q.get("hidden") for q in state["budew"])
            if ((turn>2 or hidden) and own_since is not None and now-own_since>3.5 and now-max(last_target,last_battle_step,last_view_step)>3.5
                    and state["pp"] not in (0,1,2,None)):
                last_view_step=now
                play.save(frame,"turn-without-action")
                if step_into_view(frame,state,record): last_event=now; miss_steps.clear(); continue
            foes_left=[w/60 for team,_,w in gauges(frame) if team=="red"]
            if (state["own"] and turn>=2 and state["pp"]==6 and turn-boost_turn>=(4 if boosts else 1) and len(state["budew"])==1
                    and boosts<2 and sum(foes_left)>(1.2 if not boosts else 2.2) and not all(f["kind"] in ("magikarp","feebas") for f in state["wild"])):
                boost_turn=turn
                if grow(frame,state,record): boosts+=1; last_event=now; continue
            if args.growth_probe and not (directory/"growth-probe-used").exists():
                import growth_probe
                if growth_probe.eligible(state,frame):
                    (directory/"growth-probe-used").write_text("Opening-turn probe reserved.",encoding="utf8")
                    result=growth_probe.attempt(frame,state,record)
                    record("opening Growth probe",result=result)
                    continue
            # Aim indicators are transient. Use a fresh frame for the actual target; a roster and move label alone aren't enough.
            blue_timer=int(np.all(np.asarray(frame)[468:574,376:585] == [78,118,170],axis=2).sum())>4000
            if state["own"] or blue_timer:
                players=state.get("budew",[])
                player=players[0] if len(players)==1 else None
                goal=min(fish,key=lambda f:distance(f,player)) if player and fish else None
                mp=level_badge.mp_value(frame)
                cells=[(body_tile(frame,player,f),f) for f in fish] if player else []
                candidates=[(abs(c[0])+abs(c[1]),distance(player,f),c,f) for c,f in cells if c and c!=(0,0)]
                chosen_cell=None
                if candidates:
                    steps,_,chosen_cell,goal=min(candidates,key=lambda v:(v[0]-(2 if v[3]["kind"]==focus_kind else 0),v[1]))
                else:
                    steps=99
                tinted_now=[f for c,f in cells if c and 1<=abs(c[0])+abs(c[1])<=2 and ground_lock(frame,player,f)]
                if steps==2 and not tinted_now and state["pp"] not in (0,1,2) and blocked!=(player["x"],player["y"],turn) and .55<now-aim_probe<1.6:
                    blocked=(player["x"],player["y"],turn)   # Absorb is selected but something is in the way: put it back and walk
                    record("no clear shot from here",cell=list(chosen_cell))
                    drain_click(frame,again=True); time.sleep(.25); continue
                in_reach=steps==1 or (steps==2 and player and blocked!=(player["x"],player["y"],turn))
                if (player and goal and not tinted_now and in_reach and
                    state["pp"] not in (0,1,2) and now-aim_probe>2.5 and now-last_select>.5 and now-last_target>.5):
                    drain_click(frame)
                    aim_probe=last_select=now
                    time.sleep(.12)
                    continue
                if player and goal and previous_step is not None and now-last_battle_step>.30:
                    key,old_dist,old_relative=previous_step
                    relative=(goal["x"]-player["x"],goal["y"]-player["y"])
                    if max(abs(relative[0]-old_relative[0]),abs(relative[1]-old_relative[1]))>8:
                        record("Budew movement observed",key=key,distanceBefore=round(old_dist,2),distanceAfter=round(distance(player,goal),2))
                        last_event=now
                        miss_steps.clear()
                    else:
                        miss_steps.add(key)
                    previous_step=None
                hold=turn<=2 and mp is not None and steps-2>mp   # out of reach: let them come, they walk into Absorb's range
                if player and goal and chosen_cell and not in_reach and not hold and not tinted_now and mp!=0 and now-last_battle_step>.24 and now-last_select>.20:
                    if now-last_blue_attempt>.7:
                        # The floor selection must use only opponents enabled for this training route.
                        result=move_on_floor(frame,state,record,target_foes=fish)
                        last_blue_attempt=now
                        if result=="moved":
                            last_battle_step=last_event=time.monotonic()-origin
                            continue
                    key=path_step(frame,player,chosen_cell,miss_steps,mp)
                    if key:
                        previous_step=(key,distance(player,goal),(goal["x"]-player["x"],goal["y"]-player["y"]))
                        play.move(key,.11)
                        last_battle_step=now
                        record("movement input",key=key,player=[player["x"],player["y"]],foe=[goal["x"],goal["y"]])
                        time.sleep(.18)
                        continue
                if state["pp"] in (0,1,2): 
                    time.sleep(.15)
                    continue
                highlighted=tinted_now
                if highlighted and now-last_target>.65:
                    chosen=min(highlighted,key=lambda f:(f["kind"]!=focus_kind,f["x"],f["y"]))
                    if player and distance(chosen,player)<3.1:
                        verdict=try_cast(chosen,player,record)
                        if verdict=="unconfirmed":
                            return
                        if verdict=="hit":
                            focus_kind=chosen["kind"]
                            last_target=last_select=last_event=time.monotonic()-origin
                            moves+=1
                            continue
                elif fish and now-last_select>1.2 and now-last_target>.72:
                    # Select only if a fish is close enough to the player's centred sprite.
                    near=[f for c,f in cells if c and abs(c[0])+abs(c[1])==1 or (c and in_reach)]
                    if near:
                        drain_click(frame)
                        last_select=now
                        time.sleep(.21)
            else:
                miss_steps.clear()
                previous_step=None
            if now-max(last_event,last_feedback)>45:
                play.save(frame,f"{stamp}-battle-wait")
                record("battle needs review",state=state)
                last_event=now
        else:
            if not args.chain:
                record("encounter complete or outside battle")
                return
            # Recognise the named map before moving in the overworld.
            field=not state["own"] and any(match(frame,ref,(855,65,958,81),3) for ref in (reference,meadow) if ref is not None)
            if field and fish and now-last_navigation>.08:
                chosen=min(fish,key=lambda f: abs(f["x"]-476)+2*abs(f["y"]-242))
                dx,dy=chosen["x"]-476,chosen["y"]-242
                if not pursuit_started:
                    record("first pursuit",elapsedSeconds=round(now-field_start,3),foe=chosen["kind"])
                    pursuit_started=True
                if prior_target==chosen["kind"] and prior_delta:
                    if abs(prior_delta[0]-dx)+abs(prior_delta[1]-dy)<9:
                        stuck+=1
                    else:
                        stuck=0
                prior_target=chosen["kind"]
                prior_delta=(dx,dy)
                if abs(dx)<=46 and abs(dy)<=26 and stuck<2:
                    play.click(chosen["x"],chosen["y"])
                    last_navigation=time.monotonic()-origin+.09
                else:
                    se,ne=(dx/32+dy/16)/2,(dx/32-dy/16)/2
                    axes=sorted([(abs(se),"Right" if se>0 else "Left"),(abs(ne),"Up" if ne>0 else "Down")],reverse=True)
                    tiles,key=axes[1 if stuck>=1 and axes[1][0]>.5 else 0]
                    if stuck>=2:
                        key=(("Down","Up") if axes[0][1] in ("Left","Right") else ("Left","Right"))[(stuck//2)%2]
                        tiles=3
                        if stuck>3: stuck=0
                    play.move(key,max(.11,min(.78,(tiles-.4)*.145)))
                    last_navigation=time.monotonic()-origin
            elif field and not fish and now-last_roam>.15:
                prior_target=prior_delta=None
                stuck=0
                if not search_start:
                    record("search for nearby opponents",elapsedSeconds=round(now-field_start,3))
                    search_start=True
                play.move(patrol[quadrant%len(patrol)],.59)
                quadrant+=1
                last_roam=time.monotonic()-origin
            elif not field and now-last_event>12:
                play.save(frame,f"{stamp}-other-map")
                record("area changed; operator navigation needed",state=state)
                return
        time.sleep(.035)
    record("time limit or operator stop")


if __name__ == "__main__":
    main()
