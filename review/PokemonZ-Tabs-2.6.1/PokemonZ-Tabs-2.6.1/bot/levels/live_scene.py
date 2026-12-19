"""Translate one native capture into an ephemeral, role-bound scene."""
import hashlib
import time

from scene_state import Detection, Grid
from precise_hit import gauges
from game_view import processing
from battle_roles import centered_party_slot, hostile_appearance
from adaptive_combat import loadout, partner_loadout, partner_hud
import play


def digest(data):
    return hashlib.blake2s(data,digest_size=12).hexdigest()


def binding(frame, panel, roster):
    """Explicit current role or one unique active portrait, never species alone."""
    h=frame.info.get("hud",{})
    green=[face for side,face,_ in roster if side=="green"]
    if not green or not play.owns_turn(frame) or processing(frame):
        return "", ""
    known=h.get("turnRole")
    main=h.get("playerPartyIndex")
    if len(green)==1:
        if known=="ally" or (panel and known!="me" and main!=0):
            return "",""
        return "me",digest(green[0].tobytes())
    if len(green)!=2:
        return "",""
    ids=tuple(digest(g.tobytes()) for g in green)
    if len(set(ids))!=len(ids):
        return "",""
    active=centered_party_slot(frame,green)
    if main in (0,1) and active in (0,1):
        chosen="me" if active==main else "ally"
        if known and known!=chosen:
            return "",""
    elif known in ("me","ally") and (active in (0,1) or main in (0,1)):
        chosen=known
        if active is None:
            active=main if chosen=="me" else 1-main
    else:
        return "",""
    if chosen=="ally" and not panel:
        return "",""
    return chosen,ids[active]


def mode_of(frame):
    hud=frame.info.get("hud",{})
    if frame.size!=(960,608) or not frame.info.get("game_window_active",True):
        return "stale"
    if not frame.crop((95,50,815,340)).convert("RGB").getbbox():
        return "disconnected"
    if hud.get("chooser") or hud.get("ok"):
        return "chooser"
    if play.roster(frame):
        return "battle"
    return "field" if hud.get("map") else "transition"


def move_key(index, card):
    if not card.name:
        return ""
    return index.resolve(card.name) or index.provisional(card.name)


def snapshot(tracker, frame, index, *, window, turn=None, panel=None, targets=None,
             friends=(), manual=False, camera=(0,0), extra=()):
    hud=frame.info.get("hud",{})
    mode=mode_of(frame)
    roster=gauges(frame) if mode=="battle" else []
    sides=tuple((side,digest(face.tobytes())) for side,face,_ in roster)
    cursor=digest(repr(hud.get("log",())).encode())
    units=list(extra)
    role=instance=""
    zero=processing(frame)
    if mode=="field":
        # The native field camera anchors the local avatar. Party portraits
        # invalidate bindings on a switch but do not act as hostile evidence.
        if hud.get("level") and hud.get("hp",0)>0:
            role="me"
            instance=digest(frame.crop((415,478,545,563)).tobytes())
    if mode=="battle":
        role,instance=binding(frame,panel,roster)
    if role:
        units.append(Detection((0,0),"friendly",instance,role,instance,True,"actor"))
    cards=partner_loadout(panel) if role=="ally" else loadout(frame) if role=="me" else []
    details=partner_hud(panel) if role=="ally" else hud
    layout=tuple((c.slot,move_key(index,c),c.cost,bool(c.disabled)) for c in cards)
    resources=(details.get("pp"),details.get("mp"),details.get("hp"))
    for tile in friends:
        if tile!=(0,0):
            units.append(Detection(tile,"friendly","party",positive=True,kind="partner"))
    if mode=="battle":
        enemies=sum(side=="red" for side,_ in sides)
        for tile,foe in (targets or {}).items():
            if tile==(0,0) or tile in friends:
                continue
            positive=bool(enemies and hostile_appearance(frame,foe))
            cue=str(foe.get("kind") or foe.get("sig") or "opponent")
            units.append(Detection(tile,"hostile" if positive else "unknown",cue,positive=positive,kind="battler"))
    scene=tracker.update(captured=frame.info.get("captured",time.monotonic()),window=window,
        area=hud.get("map",""),mode=mode,turn=turn,owner=role,units=units,layout=layout,
        resources=resources,grid=Grid(viewport=frame.size),cursor=cursor,camera=camera,
        roster=sides,manual=manual,zero=zero)
    return scene,cards
