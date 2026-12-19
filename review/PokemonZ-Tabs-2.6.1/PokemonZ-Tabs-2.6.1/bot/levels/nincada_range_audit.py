"""Live private-seat verification of the real equipped-move and input path."""
import json
import os
from pathlib import Path
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(ROOT / "level-run"), str(ROOT / "levels")]

import any_vision
import coast_approach
import fast_io
AREA = sys.argv.pop(1) if len(sys.argv)>1 else "kove"
import level
import play
import rare_look
import seek
from adaptive_combat import AdaptiveTurn, CASTER, await_footprint, grid_origin, key, loadout
from campaign_battle import adaptive_view, equipped_targets, turn_owner

EVIDENCE = Path(os.environ["PZ_RUN_DIRECTORY"]) / "range-audit"
ORIGIN = grid_origin(CASTER)
REQUIRED = {"Scratch": 1, "Leech Life": 2}


def emit(event, **details):
    with (EVIDENCE/"events.jsonl").open("a", encoding="utf-8") as stream:
        print(json.dumps({"event":event,"at":time.time(),**details}),file=stream)


def targets(watch, frame):
    state=play.state(frame,read_level=False)
    foes=watch.look(frame,CASTER) if watch.scenery else rare_look.look(watch,frame,CASTER)
    return equipped_targets(watch,frame,state,foes)


def card_at(frame, name):
    return next((card for card in loadout(frame) if card.name==name and not card.disabled),None)


def cardinal(distance):
    return {(-distance,0),(0,-distance),(0,distance),(distance,0)}


def matches_hit(name, distance, selected, details):
    return (key(details.get("move") or "")==key(name) and selected in cardinal(distance)
            and selected==tuple(details.get("tile") or ()))


def next_probe(watch,frame,checks):
    visible=targets(watch,frame)
    pending=[name for name in REQUIRED if not checks[name]]
    return next((name for name in pending if set(visible)&cardinal(REQUIRED[name])),
                pending[0] if pending else "Scratch")


def check_cancel(watch, frame, trial):
    phase=adaptive_view(watch,{},emit,lambda _:0,snap=fast_io.snap)
    card=card_at(frame,"Scratch")
    pp=phase.pp(frame)
    if card is None or pp is None or pp<3 or phase.footprint(frame,ORIGIN)["aim"]:
        return False
    phase.click(*card.point)
    armed,tiles=await_footprint(phase,ORIGIN,True,.85)
    if not tiles or not tiles["aim"]:
        return False
    armed.save(EVIDENCE/f"cancel-{trial}-armed.png")
    policy=AdaptiveTurn()
    policy.selected=policy.last_selected=card
    for _ in range(2):
        cleared,after=policy.clear_selection(phase,ORIGIN,phase.cancel_card)
        if after is None:
            break
        if not after["aim"] and phase.pp(cleared)==pp:
            confirmation=phase.capture()
            if phase.own(confirmation) and not phase.footprint(confirmation,ORIGIN)["aim"]:
                confirmation.save(EVIDENCE/"cancellation-cleared.png")
                emit("verified cancellation",move=card.name,pp=pp)
                return True
    emit("cancellation unverified",move=card.name)
    return False


def wait_for_own_turn(limit):
    end=min(limit,time.monotonic()+58)
    while time.monotonic()<end:
        frame=fast_io.snap()
        if not play.roster(frame) and frame.info.get("hud",{}).get("map"):
            return None
        if turn_owner(frame)=="me" and frame.info.get("hud",{}).get("playerSpecies")=="Nincada":
            return frame
        time.sleep(.14)
    return None


def approach(watch,frame,phase,foes,name,distance,trial,blocked):
    if phase.footprint(frame,ORIGIN)["aim"]:
        return False
    before=phase.mp(frame)
    observed=[]
    original=phase.record
    def record(event,**details):
        original(event,**details)
        if event=="equipped move approach":
            observed.append(details)
    phase.record=record
    policy=AdaptiveTurn()
    policy.blocked.update(blocked)
    did=policy.walk_to_range(frame,phase,phase.footprint(frame,ORIGIN),set(foes),[cardinal(distance)])
    blocked.clear()
    blocked.update(policy.blocked)
    if did and observed and observed[-1]["confirmed"] and isinstance(before,int):
        latest=phase.capture()
        after=phase.mp(latest)
        current=sorted(targets(watch,latest))
        if phase.own(latest) and isinstance(after,int) and after<before and current and current!=sorted(foes):
            frame.save(EVIDENCE/f"move-{trial}-before.png")
            latest.save(EVIDENCE/f"move-{trial}-after.png")
            emit("verified settled movement",move=name,requested=observed[-1]["tile"],
                 mp_before=before,mp_after=after,targets_before=sorted(foes),targets_after=current)
            return True
    return False


def probe(watch,frame,name,distance,trial,blocked):
    foes=targets(watch,frame)
    phase=adaptive_view(watch,foes,emit,lambda foe:abs(foe["du"])+abs(foe["dv"]),snap=fast_io.snap)
    adjacent={offset:foe for offset,foe in foes.items() if offset in cardinal(distance)}
    if not adjacent:
        return False,approach(watch,frame,phase,foes,name,distance,trial,blocked) if foes else False

    verified=False
    selected=None
    last_frame=None
    phase=adaptive_view(watch,adjacent,emit,lambda foe:abs(foe["du"])+abs(foe["dv"]),snap=fast_io.snap)
    phase.read_cards=lambda f:[card for card in loadout(f) if card.name==name]
    emit("checking live attack",move=name,distance=distance,targets=sorted(adjacent),pp=phase.pp(frame))
    original_record=phase.record
    original_confirm=phase.confirm
    original_capture=phase.capture
    def capture():
        nonlocal last_frame
        last_frame=original_capture()
        return last_frame
    def confirm(*args):
        receipt=original_confirm(*args)
        if receipt is not None:
            receipt[0].save(EVIDENCE/f"{name.casefold().replace(' ','-')}-{trial}-target.png")
        return receipt
    def record(event,**details):
        nonlocal verified,selected
        original_record(event,**details)
        if event=="equipped move targeted":
            selected=details.get("tile")
        if event=="confirmed equipped move" and matches_hit(name,distance,selected,details):
            if last_frame is not None:
                last_frame.save(EVIDENCE/f"{key(name)}-{trial}-result.png")
            emit("verified live hit",move=name,distance=distance,tile=selected,
                 enemy_gauge_before=details.get("before"),enemy_gauge_after=details.get("after"))
            verified=True
    phase.record,phase.confirm,phase.capture=record,confirm,capture
    policy=AdaptiveTurn()
    policy.act(frame,trial,adjacent,phase)
    if not verified:
        emit("attack not confirmed in this check",move=name,reason=policy.end_reason or "no cast receipt")
    latest=phase.capture()
    if policy.selected is not None and phase.own(latest) and phase.footprint(latest,ORIGIN)["aim"]:
        policy.clear_selection(phase,ORIGIN,phase.cancel_card)
    return verified,False


def main():
    EVIDENCE.mkdir(exist_ok=False)
    checks={"Scratch":False,"Leech Life":False,"cancellation":False,"movement":False}
    deadline=time.monotonic()+470
    turn=0
    try:
        initial=fast_io.snap()
        if initial.info.get("hud",{}).get("playerSpecies")!="Nincada":
            raise RuntimeError("The selected character did not independently verify as Nincada.")
        for _ in range(9):
            if time.monotonic()>=deadline or all(checks.values()):
                break
            frame=fast_io.snap()
            zone=level.where(frame)
            if zone not in (AREA,'battle'):
                destination=level.travel(AREA)
                emit('routed back to the audit area',from_area=zone,result=destination)
                if destination not in (AREA,'battle'):
                    break
                frame=fast_io.snap()
            if not play.roster(frame):
                if AREA=="kove":
                    entered=coast_approach.run(initial=frame,species="magikarp")
                else:
                    entered=seek.approach(65,initial=frame,name="Mellow Meadow")
                if not entered:
                    emit("no encounter reached",area=frame.info.get("hud",{}).get("map"))
                    continue
            watch=any_vision.Watch(any_vision.MEADOW if AREA=="meadow" else None,arena_floor=AREA=="kove")
            blocked=set()
            for _ in range(13):
                frame=wait_for_own_turn(deadline)
                if frame is None or all(checks.values()):
                    break
                turn+=1
                if turn==1:
                    cards={card.slot:card for card in loadout(frame)}
                    frame.crop((685,448,946,575)).save(EVIDENCE/'equipped-cards.png')
                    emit('observed full Nincada loadout',slots=[
                        {'slot':i+1,'name':cards[i].name or None,'pp':cards[i].cost,'intent':cards[i].intent}
                        if i in cards else {'slot':i+1,'state':'empty or unreadable'} for i in range(4)])
                if not checks["cancellation"]:
                    checks["cancellation"]=check_cancel(watch,frame,turn)
                    frame=fast_io.snap()
                if turn_owner(frame)=="me":
                    name=next_probe(watch,frame,checks)
                    confirmed,moved=probe(watch,frame,name,REQUIRED[name],turn,blocked)
                    checks[name]|=confirmed
                    checks["movement"]|=moved
                    updated=fast_io.snap()
                    if moved and not confirmed and turn_owner(updated)=="me":
                        name=next_probe(watch,updated,checks)
                        confirmed,_=probe(watch,updated,name,REQUIRED[name],turn,blocked)
                        checks[name]|=confirmed
                updated=fast_io.snap()
                if turn_owner(updated)=="me":
                    phase=adaptive_view(watch,{},emit,lambda _:0,snap=fast_io.snap)
                    if not phase.footprint(updated,ORIGIN)["aim"]:
                        fast_io.click(480,525)
                until=time.monotonic()+10
                while time.monotonic()<until and turn_owner(fast_io.snap())=="me":
                    time.sleep(.18)
    finally:
        (EVIDENCE/"result.json").write_text(json.dumps(checks,indent=2),encoding="utf-8")
        print(json.dumps(checks),flush=True)
    return 0 if all(checks.values()) else 2


if __name__=="__main__":
    raise SystemExit(main())
