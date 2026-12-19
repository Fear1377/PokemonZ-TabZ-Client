"""Fight any wild Pokemon: wait for opponents to step up, then drain them. Prints the same events as battle_loop.py."""
import argparse,json,sys,time
import re
from pathlib import Path
from types import SimpleNamespace
root=Path(__file__).resolve().parents[1];sys.path[:0]=[str(root/"level-run"),str(root/"levels")]
import numpy as np
import play,fast_io,level_badge,any_vision as V,rare_look
from forest_priority import COLORS, beedrill_floor_targets, hostile_health, player_health, wound_rank
from forest_targets import BEEDRILL, sprite_species
from sight_recovery import SightRecovery, choose_open
from turn_policy import Turns, absorb_effect
from precise_hit import AIM, gauges, grid_origin, foot_cell, ground_lock
from lighting import STRONG, daylight, familiar_overlays
from move_footprint import analyse
import battle_loop as drain_button
from adaptive_combat import AdaptiveTurn, CASTER, damage_card, key, loadout, partner_hud, partner_loadout, turn_pp
from adaptive_combat import INTENTIONAL_HOLDS, PASS_REASONS
from battle_roles import active_actor, centered_party_slot, hostile_appearance, uniform_hostile_kind
from element_matchups import remaining_logged_opponent

def capture():
    return daylight(fast_io._raw_snap())


def field_is_clear(frame):
    return bool(frame.info.get("hud",{}).get("map") and not play.roster(frame)
                and frame.crop((250,125,710,415)).getbbox())


def record(kind,**v):
    print(json.dumps(dict(atUnix=round(time.time(),3),event=kind,**v),default=str),flush=True)
reds=lambda im:[w for t,_,w in gauges(im) if t=="red"]
FAMILIAR_AIM=tuple(AIM)+tuple(source for source,target in STRONG.items() if target in AIM)
def share(im,x,y,c):
    a=np.asarray(im)[y-11:y+12,x-22:x+23].astype(float);yy,xx=np.ogrid[-11:12,-22:23];d=np.abs(xx)/32+np.abs(yy)/16<.8
    return float((np.abs(a-c).max(2)<=5)[d].mean()) if a.shape[:2]==(23,45) else 0
def painted(im,x,y,f,familiar=False):
    """An actual red floor pixel near the middle of the tile, away from the sprite."""
    if (f is None and not familiar) or not (24 < x < 815 and 35 < y < 425):
        return None
    a=np.asarray(im)[y-10:y+11,x-20:x+21].astype(np.int16);yy,xx=np.mgrid[-10:11,-20:21]
    ok=np.zeros(a.shape[:2],dtype=bool)
    if f is not None:
        t=V.tints(f)
        ok|=(np.abs(a-t["aim"]).max(2)<=5)|(np.abs(a-t["hot"]).max(2)<=6)
    if familiar:
        for color in FAMILIAR_AIM:
            ok|=(a==color).all(2)|(a==np.rint(np.asarray(color)*.8)).all(2)
    ok&=np.abs(xx)/32+np.abs(yy)/16<.6
    if ok.sum()<40:return None
    i=np.argmin(np.where(ok,xx**2+yy**2,1e9));return x+int(xx.flat[i]),y+int(yy.flat[i])

def marked_floor(frame, floor):
    target = V.tints(floor)["aim"]
    zone = np.asarray(frame)[35:375, 40:810:2].astype(np.int16)
    return bool((np.abs(zone-target).max(2)<=5).sum()>=75)


def await_paint(frame, watch, at, candidates):
    deadline = time.monotonic()+1.15
    for attempt in range(7):
        if attempt >= 2 and time.monotonic() >= deadline:
            break
        time.sleep(.045)
        frame = capture()
        if any(painted(frame, *at(candidate), watch.floor, familiar=True) for candidate in candidates):
            break
    return frame


def same_occupant(frame, foe, player, watch, prefer_beedrill, owns=None):
    state = play.state(frame,read_level=False)
    if not (owns(frame) if owns else state['own']) or not state['battle'] or not reds(frame):
        return False
    if foe.get('kind') in (None,'wild_rattata') and any(abs(r["x"]-foe["x"])<23 and abs(r["y"]-foe["y"])<26 for r in state["rats"]):
        if len(state["rats"]) > state["redOnlyRattata"]:
            return False
    if foe.get("kind"):
        return any(item["kind"]==foe["kind"] and
                   (cell:=foot_cell(player,item)) and cell[:2]==(foe["du"],foe["dv"]) and
                   abs(item["x"]-foe["x"])<11 and abs(item["y"]-foe["y"])<11
                   for item in state["wild"])
    if prefer_beedrill and foe.get("boss"):
        candidates = list(beedrill_floor_targets(frame, grid_origin(player)))
    else:
        look = rare_look.look if foe.get("rare") or not watch.scenery else None
        candidates = look(watch,frame,player) if look else watch.look(frame,player)
    original=sprite_species(foe.get('sig',()))
    return any(item["du"]==foe["du"] and item["dv"]==foe["dv"]
               and abs(item["x"]-foe["x"])<13 and abs(item["y"]-foe["y"])<14
               and max(item.get("size",(0,)))<=35
               and (not original or sprite_species(item.get('sig',())) in (None,original))
               # Hoothoot and other unfamiliar animated sprites can change
               # most sampled colors between frames. The same occupied tile
               # and near-identical sprite center are stronger identity checks.
               for item in candidates or ())


def hover_hostile(point, frame, foe, player, watch, at, prefer_beedrill, *, snap=capture, familiar=False, owns=None):
    if foe.get("hidden"):
        return None, None
    fast_io.hover(*point)
    deadline = time.monotonic()+.75
    for attempt in range(6):
        if attempt >= 2 and time.monotonic() >= deadline:
            break
        frame = snap()
        rgb=np.array(frame.getpixel(point))
        colors=V.tints(watch.floor) if watch.floor is not None else {}
        candidates=[colors[key] for key in ('aim','hot') if key in colors]
        if familiar:
            candidates.extend(FAMILIAR_AIM)
            candidates.extend(np.rint(np.asarray(color)*.8) for color in FAMILIAR_AIM)
        highlighted=any(np.abs(rgb-color).max()<=5 for color in candidates)
        if highlighted and painted(frame,*at(foe),watch.floor,familiar):
            if same_occupant(frame,foe,player,watch,prefer_beedrill,owns):
                return frame,point
            break
        time.sleep(.025)
    return None,None


def proven_drain_loadout(frame,state):
    """Retain the tuned loop only with a verified owner and its exact expected card layout."""
    hud=frame.info.get("hud",{})
    layout=tuple((c.slot,key(c.name),c.cost,c.disabled) for c in loadout(frame))
    return hud.get("playerSpecies")=="Budew" and layout==(
        (0,"attack",5,False),(1,"absorb",3,False),(2,"growth",4,False),(3,"watersport",4,False))


def adaptive_foes(foes,frame=None):
    tiles={(foe['du'],foe['dv']):foe for foe in foes
           if not foe.get('hidden') and (foe['du'],foe['dv'])!=(0,0)
           and max(foe.get('size',(0,)))<=35 and foe.get('n',0)<=440}
    if frame is None:
        return tiles
    party=gauges(frame)
    red=sum(side=='red' for side,_,_ in party)
    if not red:
        return {}
    # Require positive team evidence in a mixed party or when a terrain
    # detector has returned more candidates than there are living opponents.
    if len(party)-red>1 or len(tiles)>red:
        tiles={tile:foe for tile,foe in tiles.items() if hostile_appearance(frame,foe)}
    return tiles if len(tiles)<=red else {}


def local_foes(frame,state):
    found=[]
    for sprite in state['wild']:
        if sprite['kind']=='wild_rattata' and len(state['rats'])>state['redOnlyRattata']:
            continue
        if (cell:=foot_cell(CASTER,sprite)) and cell[:2]!=(0,0):
            found.append(dict(sprite,du=cell[0],dv=cell[1]))
    return adaptive_foes(found,frame)


def equipped_targets(watch,frame,state,foes):
    known=local_foes(frame,state)
    primary=[foe for foe in foes or () if not any(abs(foe['x']-s['x'])<20 and abs(foe['y']-s['y'])<20
                                               for s in known.values())]
    primary=list(adaptive_foes(primary,frame).values())
    if watch.scenery and len(primary)+len(known)<len(reds(frame)):
        taken={(foe['du'],foe['dv']) for foe in primary}|known.keys()
        primary.extend(dict(foe,rare=True) for foe in rare_look.look(watch,frame,CASTER) or ()
                       if (foe['du'],foe['dv']) not in taken)
    if len(state['rats'])>state['redOnlyRattata']:
        primary=[foe for foe in primary if not any(abs(foe['x']-rat['x'])<23 and abs(foe['y']-rat['y'])<26
                                                  for rat in state['rats'])]
    found=adaptive_foes([*primary,*known.values()],frame)
    return found or known


def track_allies(watch,frame,actor,positions):
    """Store camera centres in arena coordinates and return relative ally tiles."""
    count=max(0,sum(side=='green' for side,_,_ in gauges(frame))-1)
    if not count:
        positions.clear()
    if watch.origin is None or not watch.N:
        return set(),count
    coords=watch.tile(*grid_origin(CASTER),*watch.origin)
    tile=tuple(round(value) for value in coords)
    if not all(0<=n<watch.N and abs(n-v)<.25 for n,v in zip(tile,coords)):
        return set(),count
    positions[actor]=tile
    return {(u-tile[0],v-tile[1]) for role,(u,v) in positions.items()
            if role!=actor and (u,v)!=tile},count


def move_panel_owner(frame, panel):
    """Use the live move panels when party art can't identify the actor.

    The arena does not always paint movement/aim tiles at turn start. The
    countdown is checked by turn_owner; here the visible move cards identify
    which actor panel can act. The partner panel is a separate native window.
    """
    player_cards=bool(loadout(frame))
    partner_cards=bool(panel and play.TABS and
                       partner_loadout(play.tabs_io.ally_moves()))
    # Both panels can remain visible during the same battle. Their presence
    # alone does not say whose turn it is; prefer a turn-role or roster signal.
    if player_cards and partner_cards:
        return None
    if player_cards:
        return "me"
    if partner_cards:
        return "ally"
    return None


def turn_owner(frame, roster=None, panel=None):
    from game_view import processing
    if processing(frame) or not play.roster(frame):
        return None
    if panel is None:
        panel=play.TABS and fast_io.ally_ready()
    timer=play.owns_turn(frame)
    if not panel:
        if not timer:
            return None
        actor=active_actor(frame,False,roster)
        return actor or move_panel_owner(frame,False)
    # The native panel can stay visible during enemy turns and after an ally faints.
    party=gauges(frame) if roster is None else roster
    hud=frame.info.get('hud',{})
    allies=sum(side=='green' for side,_,_ in party)
    # A live countdown is the go signal (enemies do not get this counter).
    # Trust the game's explicit actor announcement first, then use the
    # highlighted active battler/roster portrait below to choose the panel.
    if timer and hud.get('turnRole')=='ally' and panel and allies>=2:
        return 'ally'
    if timer and hud.get('turnRole')=='me':
        return 'me'
    if timer and active_actor(frame,False,party)=='me':
        return 'me'
    actor=active_actor(frame,True,party)
    if allies<2:
        return None
    if actor=='ally' and (timer or hud.get('turnRole')=='ally'):
        return 'ally'
    # The game announces the player's turn and displays its countdown in the
    # main panel. That is sufficient to act even if a tree or unfamiliar
    # sprite prevents the centered-portrait check from resolving.
    if timer and hud.get('turnRole')!='ally' and actor is None:
        return 'me'
    if timer:
        # Portrait matching can fail for species absent from the bundled
        # reference art. Prefer the live move/action panels in that case.
        by_controls=move_panel_owner(frame,True)
        if by_controls:
            return by_controls
    if actor!='ally':
        return None
    if play.TABS:
        indicators=partner_hud(play.tabs_io.ally_moves())
        if indicators.get('name') and indicators.get('pp',0)>0 and indicators.get('mp') is not None:
            tiles=analyse(familiar_overlays(frame),grid_origin(CASTER))
            if tiles["movement"] or tiles["aim"]:
                return 'ally'
    return None


def adaptive_view(watch, foes, record_event, rank, prefer_beedrill=False, snap=None, actor="me"):
    snap=snap or capture
    origin=grid_origin(CASTER)
    at=lambda q:(origin[0]+32*(q['du']-q['dv']),origin[1]+16*(q['du']+q['dv']))
    owning=lambda frame:turn_owner(frame)==actor
    def points(frame,o):
        tiles=analyse(familiar_overlays(frame),o,tints=V.tints(watch.floor) if watch.floor is not None else None)
        occupied=set(foes)|set(getattr(phase,"friendly_tiles",()))
        tiles['movement']=[p for p in tiles['movement'] if (p['u'],p['v']) not in occupied]
        return tiles
    def confirm(frame,point,tile):
        foe=foes[tile]
        if not owning(frame):
            return None
        mixed=sum(color=='green' for color,_,_ in gauges(frame))>1
        if mixed and not hostile_appearance(frame,foe):
            return None
        floor_point=painted(frame,*point,watch.floor,familiar=True)
        def by_highlight():
            if not floor_point:
                return None
            checked,hot=hover_hostile(floor_point,frame,foe,CASTER,watch,at,prefer_beedrill,
                                      snap=snap,familiar=True,owns=owning)
            if (checked is not None and owning(checked) and
                    (not mixed or hostile_appearance(checked,foe)) and
                    sum(side=='green' for side,_,_ in gauges(checked))==
                    sum(side=='green' for side,_,_ in gauges(frame))):
                return checked,hot
            return None
        if not foe.get('kind'):
            return by_highlight()
        if watch.floor is not None and (confirmed:=by_highlight()):
            return confirmed
        expected_center = at(foe)
        initial=ground_lock(familiar_overlays(frame),CASTER,foe,target_tile=tile)
        if not initial or tuple(initial['tile'])!=expected_center:
            return by_highlight() if watch.floor is None else None
        click=(initial['x'],initial['y'])
        fast_io.hover(*click)
        time.sleep(.05)
        checked=familiar_overlays(snap())
        if not owning(checked):
            return None
        if tuple(checked.getpixel(click)) not in AIM:
            return by_highlight() if watch.floor is None else None
        current=local_foes(checked,play.state(checked,read_level=False)).get(tile)
        if not current or current['kind']!=foe['kind']:
            return None
        matched=ground_lock(checked,CASTER,current,target_tile=tile)
        if matched and tuple(matched['tile'])==expected_center and (not mixed or hostile_appearance(checked,current)):
            return checked,click
        return None
    def step(before,point,mp):
        # A click on an armed card could spend PP. Check the latest board
        # after planning, including actor, remaining movement and target paint.
        current=snap()
        if not owning(current) or phase.subject(current)!=phase.subject(before) or phase.mp(current)!=mp:
            return mp,False
        current_tiles=points(current,origin)
        if current_tiles['aim']:
            return mp,False
        marker=next((tile for tile in current_tiles['movement'] if (tile['x'],tile['y'])==point),None)
        if marker is None:
            return mp,False
        phase.click(*marker['step'])
        return settle(current,mp)
    def settle(before,mp):
        def scene(frame):
            return np.asarray(frame)[42:364:3,90:812:3].astype(np.int16)
        initial=previous=scene(before)
        deadline=time.monotonic()+1.15
        moved=False
        last_change=time.monotonic()
        after=mp
        while time.monotonic()<deadline:
            time.sleep(.045)
            frame=snap()
            if not owning(frame):
                break
            current=scene(frame)
            previous_mp=after
            after=phase.mp(frame)
            if mp is not None and after is not None and after<mp:
                moved=True
            elif mp is None and np.abs(initial-current).mean()>2:
                moved=True
            now=time.monotonic()
            if after!=previous_mp or np.abs(current-previous).mean()>=1:
                last_change=now
            # Movement tiles can disappear before the sprite's movement lock
            # clears. Wait for a longer stable frame so the next move is not
            # rejected with "can't attack while you are moving".
            if moved and now-last_change>=.30:
                break
            previous=current
        return after,moved
    def partner_mp(frame):
        movement=points(frame,origin)["movement"]
        return max((abs(p["u"])+abs(p["v"]) for p in movement),default=0)
    def battler(frame):
        party=[(face,width) for side,face,width in gauges(frame) if side=='green']
        main=frame.info.get('hud',{}).get('playerPartyIndex')
        if main is None and len(party)==2:
            # The two green battlers are ordered player first, companion second
            # even when portrait OCR cannot bind the player's species.
            main=0
        if actor=='ally' and len(party)==2 and main in (0,1):
            index=1-main
        else:
            index=main if actor=='me' else None
            if index is None:
                index=centered_party_slot(frame,[face for face,_ in party])
            if actor=='ally' and index==main:
                return None
        return party[index] if index is not None and 0<=index<len(party) else None
    def health(frame):
        active=battler(frame)
        return active[1]/60 if active else None
    def subject(frame):
        active=battler(frame)
        return (actor,active[0].tobytes()) if active else None
    def solo(frame):
        return actor=='me' and bool(frame.info.get('hud',{}).get('soloSinceEntry')) and sum(
            side=='green' for side,_,_ in gauges(frame))==1
    def target_kind(tile):
        foe=foes[tile]
        if foe.get('kind'):
            return foe['kind']
        signature=set(map(tuple,foe.get('sig',())))
        if signature:
            identified=sprite_species(list(signature))
            if identified:
                return identified
            candidates=[(len(signature & colors),name) for name,colors in COLORS.items()]
            candidates.append((len(signature.intersection(BEEDRILL["sig"])),'Beedrill'))
            scores=sorted(candidates,reverse=True)
            count,name=scores[0]
            if count>=3 and count>scores[1][0] and hostile_health(typed_frame(),name):
                return name
        species=uniform_kind()
        if species:
            return species
        if len(foes)==1 and len(reds(typed_frame()))==1:
            return remaining_logged_opponent(typed_frame().info.get('hud',{}).get('log') or ())
        return None
    target_frame=None
    typed={}
    def typed_frame():
        nonlocal target_frame
        if target_frame is None:
            target_frame=snap()
        return target_frame
    roster_checked=False
    roster_kind=None
    def uniform_kind():
        nonlocal roster_checked,roster_kind
        if not roster_checked:
            roster_kind=uniform_hostile_kind(typed_frame())
            roster_checked=True
        return roster_kind
    def known_target_type(tile):
        if tile not in typed:
            typed[tile]=target_kind(tile)
        return typed[tile]
    phase=SimpleNamespace(actor=actor,own=owning,pp=lambda f:turn_pp(f.info.get('hud',{}).get('pp'),level_badge.pp_value(f)),
        mp=lambda f:turn_pp(f.info.get('hud',{}).get('mp'),level_badge.mp_value(f)),
        health=health,subject=subject,solo=solo,
        footprint=points,capture=snap,
        click=lambda *p:fast_io.click(*p),click_here=lambda *p:fast_io.click_here(*p),confirm=confirm,reds=reds,ended=field_is_clear,
        log=lambda f:f.info.get('hud',{}).get('log',[]),rank=lambda tile:rank(foes[tile]),
        target_kind=known_target_type,
        record=lambda event,**details:record_event(event,actor=actor,**details),settle=settle,step=step)
    if play.TABS:
        # Re-clicking a card can leave BYOND's target overlay armed. The
        # live client clears selection when the player right-clicks their tile.
        phase.cancel_card=lambda card:play.tabs_io.right_click(*origin)
    if actor=="ally":
        observed_frame=panel=None
        indicators={}
        def panel_at(frame):
            nonlocal observed_frame,panel,indicators
            if frame is not observed_frame:
                panel=play.tabs_io.ally_moves()
                indicators=partner_hud(panel)
                observed_frame=frame
            return panel
        def indicator(frame,name):
            panel_at(frame)
            return indicators.get(name)
        def movement_balance(frame):
            value=indicator(frame,'mp')
            return value if value is not None else partner_mp(frame)
        phase.pp=lambda f:indicator(f,'pp')
        phase.mp=movement_balance
        phase.caster=lambda f:indicator(f,'name')
        phase.subject=lambda f:('ally', key(name)) if (name:=phase.caster(f)) else subject(f)
        def centered_partner(frame):
            roster=[face for side,face,_ in gauges(frame) if side=='green']
            main=frame.info.get('hud',{}).get('playerPartyIndex')
            if main is None and len(roster)==2:
                main=0
            active=centered_party_slot(frame,roster) if main is not None and len(roster)>1 else None
            return active is not None and active!=main
        phase.centered_partner=centered_partner
        phase.read_cards=lambda f:partner_loadout(panel_at(f))
        phase.select_card=lambda card:fast_io.ally_click(card.slot)
    if play.TABS:
        from combat_runtime import Boundary
        if not hasattr(watch,"boundary"):
            watch.boundary=Boundary()
        watch.boundary.wrap(phase,foes)
    return phase


def receipt(frame, before, move):
    old = frame.info.get("hud",{}).get("log",[])
    deadline = time.monotonic()+2.15
    after = before
    while time.monotonic()<deadline:
        time.sleep(.065)
        frame = capture()
        after = reds(frame)
        if absorb_effect(before,after,old,frame.info.get("hud",{}).get("log",[]),move):
            return frame,after,True
        if not play.roster(frame) and frame.info.get("hud",{}).get("map"):
            break
    return frame,after,False


def retry_attack_before_pass(action, frame, phase, watch, record_event):
    """Recheck current targets against live overlays once at this PP balance."""
    pp = action.available_pp(frame,phase)
    if not phase.own(frame) or pp is None or pp in action.end_retry_pp:
        return False
    read_cards = getattr(phase, 'read_cards', loadout)
    affordable = [card for card in read_cards(frame) if card.name and card.cost is not None
                  and card.cost <= pp and not card.disabled and damage_card(card)]
    if not affordable:
        return False
    action.end_retry_pp.add(pp)
    foes = [dict(foe,rare=True) for foe in rare_look.look(watch,frame,CASTER) or ()]
    visible = equipped_targets(watch,frame,play.state(frame,read_level=False),foes)
    if not visible:
        return False
    audit = adaptive_view(watch,visible,record_event,lambda foe:abs(foe['du'])+abs(foe['dv']),
                          snap=phase.capture,actor=phase.actor)
    audit.friendly_tiles=getattr(phase,'friendly_tiles',set())
    audit.friendly_count=getattr(phase,'friendly_count',0)
    audit.mp = lambda _: 0
    retry = AdaptiveTurn()
    retry.turn=action.turn
    retry.pp_ceiling=action.pp_ceiling
    retry.pp_ceiling_until=action.pp_ceiling_until
    retry.signature=action.signature
    retry.unavailable_turn=dict(action.unavailable_turn)
    retry.resisted=set(action.resisted)
    retry.type_effects=dict(action.type_effects)
    retry.hits_by_kind=action.hits_by_kind.copy()
    retry.misses_by_kind=action.misses_by_kind.copy()
    retry.shapes={slot:set(shape) for slot,shape in action.shapes.items()}
    retry.raining=action.raining
    acted = retry.act(frame,action.turn,visible,audit)
    if retry.last_selected is not None:
        action.last_selected = retry.last_selected
        action.selected = retry.selected
    if acted:
        if retry.pending_seed:
            action.pending_seed=retry.pending_seed
        action.pp_ceiling=retry.pp_ceiling
        action.pp_ceiling_until=retry.pp_ceiling_until
        action.unavailable_turn.update(retry.unavailable_turn)
        record_event("rechecked nearby targets before ending the turn",pp=pp,tiles=sorted(visible))
    return acted or not action.ready_to_end(phase.capture(),phase)


def finish_turn_frame(action,phase,watch,record_event):
    """Only pass from an owned, clear view after the final legal attack check."""
    if action.end_reason not in PASS_REASONS:
        return None
    frame=phase.capture()
    if not action.ready_to_end(frame,phase):
        return None
    if action.end_reason in INTENTIONAL_HOLDS:
        return frame
    subject=getattr(phase,'subject',lambda _:None)
    owner=subject(frame)
    if retry_attack_before_pass(action,frame,phase,watch,record_event):
        return None
    current=phase.capture()
    if owner is not None and subject(current)!=owner:
        return None
    return current if action.ready_to_end(current,phase) else None

_ally={}


def ally_filter(im,foes):
    if sum(side=="green" for side,_,_ in gauges(im))<=1:
        return foes
    return [foe for foe in foes if hostile_appearance(im,foe)]


def grow(im,p,w,record):
    ox,oy=grid_origin(p)
    play.click(743,546)
    im=await_paint(im,w,lambda _: (ox,oy),[None])
    c=painted(im,ox,oy,w.floor)
    if not c:
        if marked_floor(im,w.floor):
            play.click(743,546)
        record("Growth not ready")
        return False
    play.click(*c)
    pp=6
    for _ in range(12):
        time.sleep(.075);pp=level_badge.pp_value(capture())
        if pp==2:record("Growth used");return True
    record("Growth not confirmed",ppAfter=pp);return True
def settled(mp,limit=1.3):
    """Wait until a step on the arena is over: the MP went down and the picture stands still."""
    t=time.monotonic();old=None
    while time.monotonic()-t<limit:
        time.sleep(.08);im=fast_io.snap();a=np.asarray(im)[40:370,100:800].astype(np.int16)
        if old is not None and level_badge.mp_value(im)!=mp and np.abs(a-old).mean()<1:return
        old=a


def act_on_known_sprites(frame, state, pp, mp, bad, record_event):
    visible_players=[player for player in state["budew"] if not player.get("hidden")]
    meadow=frame.info.get("hud",{}).get("map")=="Mellow Meadow"
    if len(visible_players)!=1 and not (meadow and state["own"]):
        return False
    player=visible_players[0] if len(visible_players)==1 else {"x":476,"y":240}
    screen=familiar_overlays(frame)
    move_tiles=analyse(screen,grid_origin(player))
    if len(visible_players)!=1 and not (move_tiles["aim"] or move_tiles["movement"]):
        return False
    candidates=[(foe,cell) for foe in state["wild"] if (cell:=foot_cell(player,foe)) and cell[:2]!=(0,0)]
    if not candidates:
        return False
    def distance(cell):
        return abs(cell[0])+abs(cell[1])
    attackable=[(foe,cell) for foe,cell in candidates if distance(cell)<=2 and ("verified sprite",*cell[:2]) not in bad]
    if pp is not None and pp>=3 and attackable:
        slot=(875,545) if all(drain_button.match(frame,ref,box,6) for ref,box in drain_button.mega_refs()) else (875,481)
        skill="Mega Drain" if slot[1]==545 else "Absorb"
        if not move_tiles["aim"]:
            play.click(*slot)
            time.sleep(.075)
            screen=familiar_overlays(capture())
        for foe,cell in sorted(attackable,key=lambda candidate:distance(candidate[1])):
            bad.add(("verified sprite",*cell[:2]))
            lock=ground_lock(screen,player,foe)
            if not lock:
                continue
            point=lock["x"],lock["y"]
            fast_io.hover(*point)
            time.sleep(.04)
            painted_frame=familiar_overlays(capture())
            fresh=play.state(painted_frame,read_level=False)
            if not fresh["own"] or tuple(painted_frame.getpixel(point)) not in AIM:
                continue
            for sprite in fresh["wild"]:
                if sprite["kind"]!=foe["kind"] or abs(sprite["x"]-foe["x"])>9 or abs(sprite["y"]-foe["y"])>9:
                    continue
                current=ground_lock(painted_frame,player,sprite)
                if not current or current["tile"]!=lock["tile"]:
                    continue
                before=reds(painted_frame)
                if not before:
                    break
                fast_io.click_here(*point)
                record_event("one highlighted occupied floor click",move=skill.casefold(),point=point,
                             tile=cell[:2],pp=pp,before=before,species=foe["kind"],view="local")
                after_frame,after,ok=receipt(painted_frame,before,skill)
                record_event("confirmed hit" if ok else "UNCONFIRMED: no repeat this turn",before=before,after=after,
                             log=after_frame.info.get("hud",{}).get("log",[])[-6:])
                if ok:
                    bad.discard(("verified sprite",*cell[:2]))
                return True
        if analyse(screen,grid_origin(player))["aim"]:
            play.click(*slot)
        return False
    if mp and pp is not None and pp>=3 and not attackable and not move_tiles["aim"]:
        occupied={cell[:2] for _,cell in candidates}
        def closest(u,v):
            return min(abs(cell[0]-u)+abs(cell[1]-v) for _,cell in candidates)
        useful=[]
        for tile in move_tiles["movement"]:
            u,v=tile["u"],tile["v"]
            if not 0<abs(u)+abs(v)<=mp or (u,v) in occupied or ("local step",u,v) in bad:
                continue
            gap=closest(u,v)
            if 0<gap<closest(0,0):
                useful.append((max(2,gap),abs(u)+abs(v),u,v,tile["x"],tile["y"]))
        if useful:
            _,_,u,v,x,y=min(useful)
            bad.add(("local step",u,v))
            fast_io.click(x,y)
            settled(mp)
            record_event("moved toward a verified sprite",to=(u,v),mpBefore=mp,mpAfter=level_badge.mp_value(capture()))
            return True
    return False


def fight(seconds=400, prefer_beedrill=False, emit=None, target=None, move_on_exit=None):
    adaptive=AdaptiveTurn()
    partner=AdaptiveTurn()
    T0 = time.monotonic()
    sight = SightRecovery()
    gate = Turns()
    record_event = emit or record
    _ally.clear()
    w = None
    boost_turn = -1
    drain_slot = (875, 481)
    bad = set()
    missed = set()
    last_health = None
    last_progress = T0
    previous_gauges = None
    while time.monotonic()-T0<seconds and not (root/"level-run/stop-battle-loop").exists():
        im=capture()
        if not play.roster(im):
            if field_is_clear(im) and not reds(im):
                if move_on_exit:
                    move_on_exit()
                    latest=capture()
                    if field_is_clear(latest) and not reds(latest):
                        im=latest
                record_event("scene",mode="field",health=last_health)
                return im
            time.sleep(.045)
            continue
        s=play.state(im,read_level=False)
        now=time.monotonic()
        roster=gauges(im)
        mode=turn_owner(im,roster)
        variable=play.TABS or mode=="ally" or not proven_drain_loadout(im,s)
        new_turn = gate.observe(mode is not None, s["pp"] if mode=="me" else None, now,variable=variable,actor=mode)
        mine=[q for t,_,q in roster if t=="green"]
        progress=(tuple(mine),tuple(q for t,_,q in roster if t=="red"))
        adaptive.check_delayed_seed(im,progress[1],record_event)
        partner.check_delayed_seed(im,progress[1],record_event)
        if new_turn or progress!=previous_gauges:
            last_progress=now
            previous_gauges=progress
        elif now-last_progress>=120:
            record_event("combat stalled",seconds=round(now-last_progress,1))
            return False
        health=player_health(im, gauges)
        if health is not None:
            last_health = health
        if mode is None:
            sight.observe(False)
            time.sleep(.05)
            continue
        turn=gate.number
        if new_turn:
            bad.clear()
            missed.clear()
            record_event("turn",n=turn,health=health,hp=mine,foes=reds(im),log=im.info.get("hud",{}).get("log",[])[-8:])
        if gate.ended:
            time.sleep(.055)
            continue
        p=s["budew"][0] if len(s["budew"])==1 else dict(x=476,y=241);pp,mp=s["pp"],level_badge.mp_value(im);ox,oy=grid_origin(p)
        at=lambda q:(ox+32*(q["du"]-q["dv"]),oy+16*(q["du"]+q["dv"]))
        if w is None:w=V.Watch({'Bug Bite Forest':V.FOREST,'Mellow Meadow':V.MEADOW}.get(im.info.get('hud',{}).get('map')))
        roselia=[]
        dynamic=variable
        action=partner if mode=="ally" else adaptive
        if dynamic:p=CASTER;ox,oy=grid_origin(p)
        if mode=="ally":roselia=[q for q in s["budew"] if not q.get("hidden")]
        foes=w.look(im,p) if w.scenery else rare_look.look(w,im,p)      # other maps (Blue Nest Pass...): sprites by their rare colours
        if foes is None or w.floor is None or w.N is None:
            sight.observe(mode=="me",visible=bool(s["wild"]),pp=pp,now=now,
                          new_turn=new_turn or (mode=="me" and sight.turn==0))
            if dynamic:
                local=local_foes(im,s)
                phase=adaptive_view(w,local,record_event,lambda foe:abs(foe['du'])+abs(foe['dv']),actor=mode)
                if action.act(im,turn,local,phase):
                    continue
                if action.end_reason not in PASS_REASONS:
                    time.sleep(.055)
                    continue
                if action.try_support(turn,phase):
                    continue
            if mode=="me" and not dynamic and act_on_known_sprites(im,s,pp,mp,bad,record_event):
                continue
            if mode=="me" and mp and sight.remaining and not s["wild"]:
                tiles=analyse(familiar_overlays(im),grid_origin(p))["movement"]
                reachable={(tile["u"],tile["v"]):(tile["x"],tile["y"]) for tile in tiles
                           if 0<abs(tile["u"])+abs(tile["v"])<=mp}
                position=_ally.get("own",{}).get("me",(0,0))
                step=sight.choose(reachable,position,w.N if "me" in _ally.get("own",{}) else None)
                if step is not None:
                    (phase.click if dynamic else fast_io.click)(*reachable[step])
                    settled(mp)
                    remaining=level_badge.mp_value(capture())
                    record_event("two-turn sight recovery",point=reachable[step],beforeMP=mp,afterMP=remaining,
                                 confirmed=remaining is not None and remaining<mp,turnsRemaining=sight.remaining)
                    continue
            if gate.should_end(pp if mode=="me" else None,now,settled=True,blocked=True):
                latest=finish_turn_frame(action,phase,w,record_event) if dynamic else capture()
                clear=latest is not None if dynamic else turn_owner(latest)==mode
                if clear:
                    if dynamic and action.blocked_pass(latest,phase,local):
                        w=None
                        record_event("reacquiring arena after blocked attack turns",who=mode,turn=turn)
                    gate.ended=True
                    (phase.click if dynamic else fast_io.click)(480,525)
                    record_event("ended turn without a reliable arena view",pp=pp,mp=mp)
            time.sleep(.065)
            continue
        if w.scenery and len(foes)<len(reds(im)):      # fewer seen than red gauges: someone half hidden (a Sentret's head over a tree). Add the rare-colour finds
            try:
                known_tiles={(q["du"],q["dv"]) for q in foes}
                foes.extend(dict(q,rare=True) for q in rare_look.look(w,im,p) or ()
                            if (q["du"],q["dv"]) not in known_tiles)
            except Exception as e_:record_event("rare look",error=str(e_))
        known=[(c[0],c[1],f) for f in s["wild"] for c in [foot_cell(p,f)] if c]   # species with measured feet: their tile is certain
        foes=[q for q in foes if not any(abs(q["x"]-f["x"])<20 and abs(q["y"]-f["y"])<20 for f in s["wild"])]+[dict(du=u,dv=v,x=f["x"],y=f["y"],kind=f["kind"]) for u,v,f in known if (u,v)!=(0,0)]
        foes = [q for q in foes if "size" not in q or (max(q["size"]) <= 35 and q.get("n", 0) <= 440)]
        if len(s["rats"]) > s.get("redOnlyRattata",0):
            foes = [q for q in foes if q.get('kind') not in (None,'wild_rattata') or
                    not any(abs(q["x"]-rat["x"])<23 and abs(q["y"]-rat["y"])<26 for rat in s["rats"])]
        if w.scenery is V.FOREST:foes=[q for q in foes if q.get('kind') not in (None,'wild_rattata') or not any(abs(q["x"]-f["x"])<20 and abs(q["y"]-f["y"])<24 for f in s["rats"])]
        if prefer_beedrill:
            for boss in beedrill_floor_targets(im, (ox, oy)):
                foes = [q for q in foes if (q["du"], q["dv"]) != (boss["du"], boss["dv"])]
                foes.append(dict(boss,boss=True))
        if mode!=_ally.get("mode"):
            _ally["mode"]=mode
            if mode=="me":
                bad.clear()
            record_event("partner's turn" if mode=="ally" else "player's turn",n=turn,picture=None)
        au,av=[round(z) for z in w.tile(p['x']+4,p['y']+16,*(w.origin or V.arena(np.asarray(im),(w.N,))[:2]))];spot=lambda q:(au+q['du'],av+q['dv'])   # arena tile
        # the player's rule: our Pokemon look like any other, so they are told apart by where they stand. The camera centres on
        # whoever's turn it is: that tile is written down each turn, and nobody standing on one of our tiles is a target.
        own=_ally.setdefault("own",{})
        if not [1 for c,_,_ in gauges(im) if c=="green"][1:]:own.pop("ally",None)      # no partner gauge: no partner (fainted, or none)
        if own.get(mode)!=(au,av):
            own[mode]=(au,av);record_event("own tile",who=mode,tile=[au,av],turn=turn)
        mates={t for k,t in own.items() if k!=mode}
        if mates:
            kept=[q for q in foes if spot(q) not in mates]
            if len(kept)<len(foes):record_event("left our own Pokemon alone",tiles=[list(spot(q)) for q in foes if spot(q) in mates])
            foes=kept
        if mode=="ally":foes=[q for q in foes if not any(abs(q["x"]-r["x"])<20 and abs(q["y"]-r["y"])<22 for r in roselia)]      # Roselia is not a target
        elif "ally" not in own:foes=ally_filter(im,foes)
        # Retain last sightings for movement safety only.
        trk=_ally.setdefault("foes",{});nred=len(reds(im));used=set()
        for q in foes:
            t_=spot(q);best_=None
            for k_,v_ in trk.items():
                if k_ in used:continue
                d_=abs(v_["tile"][0]-t_[0])+abs(v_["tile"][1]-t_[1])
                if (d_<=3 or len(trk)>=nred) and (best_ is None or d_<best_[0]):best_=(d_,k_)      # every red gauge already tracked: it must be one of them that moved
            if best_:
                k_=best_[1]
                if best_[0]:record_event("foe moved",id=k_,frm=list(trk[k_]["tile"]),to=list(t_))
            else:k_=_ally.get("nid",0)+1;_ally["nid"]=k_;record_event("foe first seen",id=k_,tile=list(t_))
            trk[k_]=dict(tile=t_,seen=now);used.add(k_)
        while len(trk)>nred:k_=min(trk,key=lambda k:trk[k]["seen"]);trk.pop(k_);record_event("foe gone",id=k_)      # a red gauge went: the longest unseen one is the one that fell
        for k_,v_ in trk.items():
            a_,b_=v_["tile"]
            if k_ in used or (a_,b_) in mates or (a_,b_)==(au,av):continue
            du_,dv_=a_-au,b_-av;foes.append(dict(du=du_,dv=dv_,x=ox+32*(du_-dv_),y=oy+16*(du_+dv_),hidden=True,id=k_))      # not in sight now: where it was last seen
        visible_foes = [q for q in foes if not q.get("hidden")]
        sight.observe(mode == "me", [spot(q) for q in visible_foes], pp,
                      now=now,new_turn=new_turn or (mode=="me" and sight.turn==0))
        dist=lambda q:abs(q["du"])+abs(q["dv"])
        forest_target = target in COLORS and bool(hostile_health(im, target))
        def matches_objective(foe):
            if target == "Rattata":
                return foe.get("kind") == "wild_rattata"
            if not forest_target:
                return False
            signature = set(map(tuple,foe.get("sig",())))
            scores = {species:len(signature & colors) for species,colors in COLORS.items()}
            return scores[target]>=3 and all(scores[target]>score for species,score in scores.items() if species!=target)
        def target_rank(foe):
            rank = wound_rank(im, foe, dist(foe), prefer_beedrill)
            if target == "Rattata":
                return (not matches_objective(foe), *rank)
            if forest_target:
                return (rank[0],not matches_objective(foe),*rank[1:])
            return rank
        if dynamic:
            targets=adaptive_foes(visible_foes,im)
            phase=adaptive_view(w,targets,record_event,target_rank,prefer_beedrill,actor=mode)
            phase.friendly_tiles,phase.friendly_count=track_allies(w,im,mode,own)
            if action.act(im,turn,targets,phase):
                continue
            if action.end_reason not in PASS_REASONS:
                time.sleep(.055)
                continue
            if mode=='me' and not targets and reds(im) and action.reposition(im,phase,sight,(au,av),w.N):
                continue
            if action.try_support(turn,phase):
                continue
            if gate.should_end(phase.pp(im),now,settled=True,blocked=True):
                latest=finish_turn_frame(action,phase,w,record_event)
                if latest is None:
                    continue
                if action.blocked_pass(latest,phase,targets):
                    w=None
                    record_event("reacquiring arena after blocked attack turns",who=mode,turn=turn)
                gate.ended=True
                phase.click(480,525)
                record_event("ended the turn after checking the equipped cards",who=mode,
                             pp=action.available_pp(latest,phase),mp=phase.mp(latest),reason=action.end_reason)
            time.sleep(.045)
            continue
        near=sorted([q for q in visible_foes if 1<=dist(q)<=2 and spot(q) not in bad and spot(q) not in missed],key=target_rank)
        can_grow = mode == 'me' and pp == 6 and turn != boost_turn
        if near and pp is not None and pp>=3:
            if not any(painted(im,*at(q),w.floor,familiar=True) for q in near):
                drain_slot = (875,545) if all(drain_button.match(im,ref,box,6) for ref,box in drain_button.mega_refs()) else (875,481)
                if not marked_floor(im,w.floor):
                    play.click(*drain_slot)
                im = await_paint(im,w,at,near)
            hit=next(((q,c) for q in near if not q.get("hidden") for c in [painted(im,*at(q),w.floor,familiar=True)] if c),None)
            if not hit and mp:
                # still hidden (a tree in front): step onto another blue tile next to that foe and attack from there
                mv=V.tints(w.floor)["move"];blue=lambda im:sum(share(im,ox+32*(a-b),oy+16*(a+b),mv)>=.3 for a,b in ((1,0),(-1,0),(0,1),(0,-1),(1,1),(-1,-1),(2,0),(0,2)))
                if not blue(im) and marked_floor(im,w.floor):
                    play.click(*drain_slot)
                    time.sleep(.04)
                    im=capture()
                q=near[0];occ={(f["du"],f["dv"]) for f in foes};opts=[]
                for du in range(-3,4):
                    for dv in range(-3,4):
                        n=abs(du)+abs(dv)
                        if not 0<n<=mp or (du,dv) in occ or ("step",du,dv) in bad:continue
                        if not 1 <= abs(q["du"]-du)+abs(q["dv"]-dv) <= 2:continue
                        x,y=ox+32*(du-dv),oy+16*(du+dv)
                        if 30<x<800 and 40<y<370 and share(im,x,y,mv)>=.3:opts.append((n,-(du+dv),du,dv,x,y))      # the front side (lower on screen) first
                if opts:
                    _,_,du,dv,x,y=min(opts);bad.add(("step",du,dv))
                    fast_io.click(x,y);settled(mp)
                    remaining = level_badge.mp_value(capture())
                    if remaining is not None and remaining < mp:
                        bad.difference_update(spot(enemy) for enemy in near)
                    record_event("side step",to=[du,dv],foe=[q["du"],q["dv"]],mpBefore=mp,mpAfter=remaining)
                    continue
                record_event("no side tile",mp=mp,foe=[q["du"],q["dv"]])
            if not hit:
                for q in near:bad.add(spot(q))
                record_event("no clear shot from here",near=[(q["du"],q["dv"]) for q in near])
                if marked_floor(im,w.floor):
                    play.click(*drain_slot)
                continue
            q,c=hit
            pre, hot = hover_hostile(c, im, q, p, w, at, prefer_beedrill, familiar=True)
            if pre is None:
                bad.add(spot(q))
                if marked_floor(im, w.floor):
                    play.click(*drain_slot)
                record_event("target lock withheld", tile=[q["du"],q["dv"]])
                continue
            before = reds(pre)
            skill = "Mega Drain" if drain_slot[1]==545 else "Absorb"
            fast_io.click_here(*hot)
            record_event("one highlighted occupied floor click", move=skill.casefold(), tile=[q["du"],q["dv"]], point=hot, pp=pp, before=before, species=q.get("kind"))
            im, after, ok = receipt(pre, before, skill)
            record_event("confirmed hit" if ok else "UNCONFIRMED: no repeat this turn",
                         before=before, after=after, log=im.info.get("hud",{}).get("log",[])[-6:])
            if not ok:
                bad.add(spot(q))
                missed.add(spot(q))
            continue
        if mode == "me" and mp and sight.remaining and not visible_foes and ("sight",) not in bad:
            blue = V.tints(w.floor)["move"]
            tiles = {}
            for du in range(-mp, mp+1):
                for dv in range(-mp, mp+1):
                    if not 0 < abs(du)+abs(dv) <= mp or (au+du,av+dv) in mates:
                        continue
                    tx,ty = ox+32*(du-dv),oy+16*(du+dv)
                    if 30 < tx < 800 and 40 < ty < 370 and share(im,tx,ty,blue) >= .55:
                        tiles[du,dv] = (tx,ty)
            chosen = sight.choose(tiles, (au,av), w.N)
            if chosen is not None:
                bad.add(("sight",))
                tx,ty = tiles[chosen]
                fast_io.click(tx,ty)
                settled(mp)
                after = level_badge.mp_value(fast_io.snap())
                record_event("two-turn sight recovery", point=[tx,ty], beforeMP=mp, afterMP=after,
                       confirmed=after is not None and after < mp, turnsRemaining=sight.remaining)
                continue
        should_retreat = pp in (0,1,2) or (not near and health is not None and health < .45)
        if (mode == "me" and should_retreat and mp and visible_foes and ("retreat",) not in bad
                and (len(visible_foes) >= 2 or health is not None and health < .65)):
            bad.add(("retreat",))
            gap = lambda du, dv: min(abs(du-q["du"])+abs(dv-q["dv"]) for q in visible_foes)
            if gap(0,0) <= 2:
                blue = V.tints(w.floor)["move"]
                safe = {}
                for du in range(-mp,mp+1):
                    for dv in range(-mp,mp+1):
                        if not 0 < abs(du)+abs(dv) <= mp or gap(du,dv) <= gap(0,0):
                            continue
                        tx,ty = ox+32*(du-dv),oy+16*(du+dv)
                        if 30 < tx < 800 and 40 < ty < 370 and share(im,tx,ty,blue) >= .55:
                            safe[du,dv] = (tx,ty)
                chosen = choose_open(safe, [spot(q) for q in visible_foes], (au,av), w.N)
                if chosen is not None:
                    tx,ty = safe[chosen]
                    fast_io.click(tx,ty)
                    settled(mp)
                    record_event("retreated after Absorb", point=[tx,ty])
                    continue
        can_approach = pp not in (0,1,2) or (
            len(visible_foes) == 1 and health is not None and health >= .65
        )
        eligible = [foe for foe in visible_foes if spot(foe) not in missed]
        quests = [foe for foe in eligible if matches_objective(foe)]
        goal = quests or eligible
        if mp and can_approach and goal and not near:
            f=w.floor;mv=V.tints(f)["move"];occ={(q["du"],q["dv"]) for q in foes};best=None;want=(1 if any(dist(q)==2 for q in foes) else 2) if foes else 0   # close by but hidden: step right up to it
            for du in range(-3,4):
                for dv in range(-3,4):
                    n=abs(du)+abs(dv)
                    if not 0<n<=mp or (du,dv) in occ or ("step",du,dv) in bad:continue
                    x,y=ox+32*(du-dv),oy+16*(du+dv)
                    if not(30<x<800 and 40<y<370) or share(im,x,y,mv)<.3:continue
                    g=min(abs(q["du"]-du)+abs(q["dv"]-dv) for q in goal);k=(max(g,want),n)
                    if best is None or k<best[0]:best=(k,du,dv,x,y)
            if best and best[0][0]<min(map(dist,goal)):
                _,du,dv,x,y=best;bad.add(("step",du,dv));fast_io.click(x,y);settled(mp)
                remaining = level_badge.mp_value(capture())
                if remaining is not None and remaining < mp:
                    bad.difference_update(spot(enemy) for enemy in goal)
                record_event("walk",to=[du,dv],mpBefore=mp,mpAfter=remaining)
                continue
        if can_grow and not any(1 <= dist(q) <= 2 for q in visible_foes):
            boost_turn = turn
            if grow(im, p, w, record_event):
                continue
        # The gesture is sent once per observed active turn, after feasible movement.
        if gate.should_end(pp, now, settled=True, blocked=True):
            gate.ended = True
            fast_io.click(480,525)
            record_event("ended the turn early", who=mode, pp=pp, mp=mp,
                         decisionSeconds=round(now-gate.started,3))
            continue
        time.sleep(.045)
    return False
def standby():
    """Loaded and warmed up, waiting for the word to start. False when the walking code has ended."""
    from PIL import Image
    blank=Image.new("RGB",(960,608));V.scenery_mask(np.asarray(blank),V.FOREST);play.state(blank);V.arena(np.asarray(blank))
    return sys.stdin.readline().strip()=="go"
if __name__=="__main__":
    ap=argparse.ArgumentParser();ap.add_argument("--seconds",type=int,default=400);ap.add_argument("--target",default=0);ap.add_argument("--species",nargs="*");ap.add_argument("--standby",action="store_true")
    settings=ap.parse_args()
    if not settings.standby or standby():fight(settings.seconds)
