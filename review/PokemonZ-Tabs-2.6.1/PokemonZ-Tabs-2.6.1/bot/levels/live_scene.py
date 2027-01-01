"""Translate one native capture into an ephemeral, role-bound scene."""
import hashlib
import time

import level_badge
from scene_state import Detection, Grid
from precise_hit import gauges, grid_origin
from game_view import processing
from battle_roles import centered_party_slot, hostile_appearance, portrait_name, under_a_bubble, covered_partner_main, tree_canopy, bubble_over, visible_main_tile
from adaptive_combat import CASTER, loadout, partner_loadout, partner_hud
import play


def digest(data):
    return hashlib.blake2s(data,digest_size=12).hexdigest()


PLACES={}         # "me" and "ally" -> arena tile where each of ours was last seen standing. Emptied when a fight begins.
_SIZE=[]


def center_place(frame):
    """Arena tile in the middle of the picture, where the camera keeps whoever acts. None unless it rests on a tile."""
    import numpy as np
    import any_vision
    pixels=np.asarray(frame)
    found=any_vision.arena(pixels,tuple(_SIZE)) if _SIZE else None
    if found is None or found[2]<=.8:
        found=any_vision.arena(pixels)
    if found is None or found[2]<=.8:
        return None
    ox,oy,_,size=found
    _SIZE[:]=[size]
    u,v=(480-ox)/64+(256-oy)/32-.5,(ox-480)/64+(256-oy)/32-.5
    tile=round(u),round(v)
    return tile if max(abs(u-tile[0]),abs(v-tile[1]))<=.15 and all(0<=n<size for n in tile) else None


def known_place(frame):
    """(who acts, step from there to the other one of ours) by where both were last seen, or None.

    Nobody walks except in their own turn, and no two stand on one tile. So the tile tells who acts, also when a tree
    hides both of ours or a card is open. On 2026-12-23 Parasect was forgotten as soon as Leech Life was selected."""
    if PLACES.get("me")==PLACES.get("ally"):
        return None
    here=center_place(frame)
    role=next((r for r in ("me","ally") if here is not None and PLACES.get(r)==here),None)
    if role is None:
        return None
    other=PLACES.get("ally" if role=="me" else "me")
    return role,(other[0]-here[0],other[1]-here[1]) if other else None


def binding(frame, panel, roster):
    """Explicit current role or one unique active portrait, never species alone."""
    h=frame.info.get("hud",{})
    if h.get("identityEvidence") in ("occluded partner","occluded main"):
        h.pop("identityEvidence",None)
    h.pop("occludedMainTile",None)
    h.pop("occludedPartnerTile",None)
    green=[face for side,face,_ in roster if side=="green"]
    if not green or not play.owns_turn(frame) or processing(frame):
        return "", ""
    if len(green)==1 and h.get("hp")==0 and h.get("turnRole")!="me" and h.get("playerPartyIndex") is None:
        # The player's own battler has fainted and the partner fights on alone.
        return ("ally",digest(green[0].tobytes())) if panel else ("","")
    if h.get("playerRosterMissing"):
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
    # The turns are sorted by speed. A named live partner panel can resolve
    # the pair even for an evolved player with no bundled field portrait.
    if main is None and isinstance(panel,(tuple,list)) and len(panel)==2:
        name=partner_hud(panel).get('name','').casefold().removeprefix('ally ')
        if name=='little rattie':
            name='rattata'
        partners=[i for i,g in enumerate(green) if name and portrait_name(g)==name]
        if len(partners)==1:
            main=1-partners[0]
            h['playerPartyIndex']=main
            h['identityEvidence']='named partner and matching green portrait'
    if main in (0,1) and active is None and tree_canopy(frame):
        if (not frame.info.get("game_window_active",True) or h.get("chooser") or h.get("ok")
                or any(width<=0 for side,_,width in roster if side=="green")
                or (panel and not (isinstance(panel,(tuple,list)) and len(panel)==2))):
            return "",""
        stats=partner_hud(panel) if panel else {}
        name=stats.get("name","").casefold().removeprefix("ally ")
        if name=="little rattie":
            name="rattata"
        player=portrait_name(green[main])
        partner=portrait_name(green[1-main])
        species=(h.get("playerSpecies") or "").casefold()
        # Names help where they are known. What decides is where the other one of ours stands, whatever species they are.
        if ((player and player==partner) or (player and species and species!=player)
                or (panel and player and name==player)):
            return "",""
        # The panel keeps the name a partner was caught with: our Parasect is still called Paras there. Who is covered
        # follows from the picture, so the name only must not be the player's own.
        if (not known or known=="ally") and panel and name:
            other=covered_partner_main(frame,roster,main,stats.get("mp"))
            if other is not None:
                h["identityEvidence"]="occluded partner"
                h["occludedMainTile"]=other
                return "ally",ids[1-main]
        if not known or known=="me":
            other=covered_partner_main(frame,roster,1-main,level_badge.mp_value(frame))
            if other is not None:
                h["identityEvidence"]="occluded main"
                h["occludedPartnerTile"]=other
                return "me",ids[main]
        place=known_place(frame)
        if place and known in (None,place[0]) and (place[0]=="me" or panel):
            role,other=place
            h["identityEvidence"]="occluded partner" if role=="ally" else "occluded main"
            if other:
                h["occludedMainTile" if role=="ally" else "occludedPartnerTile"]=other
            return role,ids[main if role=="me" else 1-main]
        return "",""
    look=h.get("lookRole")
    if main in (0,1) and active is None and bubble_over(frame):
        # The bubble of whoever stands beside the acting one can hide it. On 2026-12-23 at 23:43:52 a poisoned Heracross's
        # covered Roselia for a whole turn. The camera rests on whoever acts, and nobody else walks meanwhile.
        if (not frame.info.get("game_window_active",True) or h.get("chooser") or h.get("ok")
                or any(width<=0 for side,_,width in roster if side=="green")):
            return "",""
        place=known_place(frame)
        role=place[0] if place else None
        ours=[visible_main_tile(frame,roster,slot) is not None for slot in (main,1-main)]
        aside={(True,False):"ally",(False,True):"me"}.get(tuple(ours))
        if role is None:
            role=aside or look
        elif role==aside:
            # Whoever is seen elsewhere is not the one in the middle. With the noted tile that is more than colors
            # beside a bubble can tell: on 2026-12-24 at 07:44:25 Roselia's turn was lost to a wrong memory of them.
            look=None
        if not role or known not in (None,role) or look not in (None,role) or role=="ally" and not panel:
            return "",""
        return role,ids[main if role=="me" else 1-main]
    if look and active is None and not known:
        # The tables do not recognize the centered body, but the session knows both of ours.
        if main in (0,1):
            active=main if look=="me" else 1-main
        elif look=="me" or panel:
            return look,digest((look+h.get("combatSession","")).encode())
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


def stationary_enemy(frame,roster,tile,foe):
    """Permit a tile-specific proof when a solo player faces identical foes.

    Require independent support from a current red-only palette at the
    projected tile on every capture. Do not associate bodies across cells.
    """
    from battle_roles import matches, sprite_palette, exclusive, _fixed_body
    green=[g for side,g,_ in roster if side=="green"]
    red=[g for side,g,_ in roster if side=="red"]
    if (len(green)!=1 or len(red)<2 or any(matches(green[0],f) for f in red)
            or any(not matches(f,red[0]) for f in red[1:])):
        return False
    palette=exclusive(sprite_palette(red[0]),sprite_palette(green[0]))
    point=_fixed_body(frame,tile,palette)
    return bool(point and abs(point[0]-foe["x"])<9 and abs(point[1]-foe["y"])<9)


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
        if role=="ally" and not (isinstance(panel,(tuple,list)) and len(panel)==2):
            # A late panel flag can revoke player control, never confer ally rights.
            role=instance=""
    if role:
        units.append(Detection((0,0),"friendly",instance,role,instance,True,"actor"))
    covered=(role=="ally" and hud.get("identityEvidence")=="occluded partner" or
             role=="me" and hud.get("identityEvidence")=="occluded main")
    cards=partner_loadout(panel) if role=="ally" else loadout(frame) if role=="me" else []
    details=partner_hud(panel) if role=="ally" else hud
    layout=tuple((c.slot,move_key(index,c),c.cost,bool(c.disabled)) for c in cards)
    resources=(details.get("pp"),details.get("mp"),details.get("hp"))
    if role=="me" and mode=="battle":
        resources=level_badge.pp_value(frame),level_badge.mp_value(frame),resources[2]
    if covered:
        # A shift of the visible teammate revokes the plan even when PP and MP happen to stay unchanged.
        other=hud.get("occludedMainTile" if role=="ally" else "occludedPartnerTile")
        if other is not None:
            resources+=("cover",other)
            friends={*friends,other}
    for tile in friends:
        if tile!=(0,0):
            units.append(Detection(tile,"friendly","party",positive=True,kind="partner"))
    if mode=="battle":
        enemies=sum(side=="red" for side,_ in sides)
        for tile,foe in (targets or {}).items():
            if tile==(0,0) or tile in friends:
                continue
            positive=bool(enemies and hostile_appearance(frame,foe,roster))
            if enemies and not positive and not foe.get("hidden"):
                x0,y0=grid_origin(CASTER)
                positive=under_a_bubble(frame,(x0+32*(tile[0]-tile[1]),y0+16*(tile[0]+tile[1])))
            cue=str(foe.get("kind") or foe.get("sig") or "opponent")
            if (positive and len(targets)>1 and enemies>=len(targets)
                    and (foe.get("partner_group") or stationary_enemy(frame,roster,tile,foe))):
                cue="verified red tile "+str(tile)
            elif positive and foe.get("lone"):
                # Animation changes which colors are most common. Appearance
                # was proven again on this capture, so the tile is the cue.
                cue="unfamiliar opponent "+str(tile)
            units.append(Detection(tile,"hostile" if positive else "unknown",cue,positive=positive,kind="battler"))
    scene=tracker.update(captured=frame.info.get("captured",time.monotonic()),window=window,
        area=hud.get("map",""),mode=mode,turn=turn,owner=role,units=units,layout=layout,
        resources=resources,grid=Grid(viewport=frame.size),cursor=cursor,camera=camera,
        roster=sides,manual=manual,zero=zero)
    return scene,cards
