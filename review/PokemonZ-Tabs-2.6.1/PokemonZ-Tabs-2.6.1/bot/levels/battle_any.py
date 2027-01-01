"""Fight any wild Pokemon: wait for opponents to step up, then drain them. Prints the same events as battle_loop.py."""
import re,argparse,json,sys,time
from pathlib import Path
root=Path(__file__).resolve().parents[1];sys.path[:0]=[str(root/"level-run"),str(root/"levels")]
import numpy as np
import play,fast_io,level_badge,recover,battle_loop as BL,any_vision as V,rare_look
from blue_move import step_into_view
from precise_hit import gauges,grid_origin,foot_cell
from kove_policy import approach as kove_approach, fish_in_range, flank as kove_flank, local_sand, visible_water_target
from adaptive_combat import AdaptiveTurn, PASS_REASONS, loadout
from campaign_battle import CASTER, adaptive_view, ally_filter, equipped_targets, finish_turn_frame, proven_drain_loadout, track_allies, turn_owner
from battle_roles import hostile_appearance
from forest_priority import player_health
from sight_recovery import SightRecovery
from meadow_trial import victory_banner
from control_priority import ManualIntervention
from turn_policy import Turns
if hasattr(fast_io,'_day'):fast_io.snap=lambda:fast_io._day(fast_io._raw_snap())   # real overlay colours
play.snap,play.click,play.move=fast_io.snap,fast_io.click,fast_io.move
ap=argparse.ArgumentParser();ap.add_argument("--seconds",type=int,default=400);ap.add_argument("--target",default=0);ap.add_argument("--species",nargs="*");ap.add_argument("--standby",action="store_true")
ap.add_argument("--assist-roles",choices=("player","partner","both"))
A=ap.parse_args()
T0=time.monotonic()
def record(kind,**v):
    r=dict(atUnix=round(time.time(),3),seconds=round(time.monotonic()-T0,2),event=kind,**v);print(json.dumps(r,default=str),flush=True)
    with (root/"level-run/battle-events.jsonl").open("a",encoding="utf8") as f:f.write(json.dumps(r,default=str)+"\n")
reds=lambda im:[w for t,_,w in gauges(im) if t=="red"]
_share_y,_share_x=np.ogrid[-11:12,-22:23]
_share_diamond=np.abs(_share_x)/32+np.abs(_share_y)/16<.8
_aim_y,_aim_x=np.mgrid[-10:11,-20:21]
_aim_diamond=np.abs(_aim_x)/32+np.abs(_aim_y)/16<.6
_aim_distance=_aim_x**2+_aim_y**2

def share(im,x,y,c):
    a=np.asarray(im)[y-11:y+12,x-22:x+23]
    return float((np.abs(a[_share_diamond]-c).max(1)<=5).mean()) if a.shape[:2]==(23,45) else 0
def painted(im,x,y,f):
    """An actual red floor pixel near the middle of the tile, away from the sprite."""
    t=V.tints(f);a=np.asarray(im)[y-10:y+11,x-20:x+21]
    if a.shape[:2]!=_aim_diamond.shape:return None
    ok=((np.abs(a-t["aim"]).max(2)<=5)|(np.abs(a-t["hot"]).max(2)<=6))&_aim_diamond
    if ok.sum()<40:return None
    i=np.argmin(np.where(ok,_aim_distance,1e9));return x+int(_aim_x.flat[i]),y+int(_aim_y.flat[i])
MEM=root/"level-run/move-memory.json"      # what each move did to each kind of foe, learned in fights
_ally={}
def ally_hurt(before_im,after_im,q,foe_hit):
    """A hit that lowered a green gauge below Roselia's landed on the partner: remember that look as the partner's."""
    a=[x for c,_,x in gauges(before_im) if c=="green"][1:];b=[x for c,_,x in gauges(after_im) if c=="green"][1:]
    log=" ".join((after_im.info.get("hud",{}).get("log") or [])[-6:]) if isinstance(after_im.info.get("hud",{}).get("log"),list) else str(after_im.info.get("hud",{}).get("log") or "")
    hurt=not foe_hit and ((len(b)<len(a)) or any(y<x-1 for x,y in zip(a,b)) or "defeated Ally" in log)      # no wild gauge went down, a partner gauge did
    return hurt      # only reported: learning the look from a mistaken hit once replaced the partner's colours with a tree's
def assisted_owner(scene, panel, who, selected):
    if not scene or not selected:
        return None
    if panel and who=="ally":
        return "ally" if who=="ally" and selected in ("partner","both") else None
    return "me" if who=="me" and selected in ("player","both") else None


def assist_role(im, selected):
    if not play.roster(im):
        return None
    panel=fast_io.ally_ready()
    if panel and play.TABS and im.info.get('hud',{}).get('playerPartyIndex') is None:
        panel=play.tabs_io.ally_moves()
    return assisted_owner(True,panel,turn_owner(im,panel=panel),selected)


class AssistTurnChanged(RuntimeError):
    pass


_assist_expected=None


def assist_loop():
    global T0, _assist_expected
    if not play.TABS:
        raise RuntimeError("Combat assist requires an attached TabZ session.")
    play.tabs_io.requests_guard.refuse=lambda *_:False
    # Recheck the role immediately before anything that could affect play.
    for name in ("click","click_here","hover","move","ally_click"):
        action=getattr(fast_io,name)
        def checked(*args,_action=action):
            if not _assist_expected or assist_role(fast_io.snap(),A.assist_roles)!=_assist_expected:
                raise AssistTurnChanged()
            return _action(*args)
        setattr(fast_io,name,checked)
    play.click,play.move=fast_io.click,fast_io.move
    play.focus=lambda:None
    stops=(root/"level-run/stop-battle-loop",root/"level-run/stop-assist")
    while not any(stop.exists() for stop in stops):
        image=fast_io.snap()
        if not assist_role(image,A.assist_roles):
            time.sleep(.25)
            continue
        T0=time.monotonic()
        try:
            main()
        except ManualIntervention:
            # Keep the guard installed only once. Re-entering assist_loop
            # wraps each action again and adds another capture per click.
            _assist_expected=None
            record("reading battle after manual input")
            time.sleep(.25)
        except AssistTurnChanged:
            _assist_expected=None
        except RuntimeError as error:
            if "Input paused while another activity confines the mouse" not in str(error):
                raise
            _assist_expected=None
            time.sleep(.7)
        time.sleep(.12)


def memory():
    try:return json.loads(MEM.read_text())
    except Exception:return []
def kind_of(mem,sig):
    """Index of the remembered foe with these sprite colours."""
    a={tuple(c) for c in sig}
    for i,m in enumerate(mem):
        if len(a&{tuple(c) for c in m["sig"]})>=max(3,.6*min(len(a),len(m["sig"]))):return i
    mem.append(dict(sig=[list(c) for c in sig],attack=[],drain=[],names={}));return len(mem)-1
def better(q,hp):
    """'attack' (once a turn) or 'drain' (twice a turn, and it heals)."""
    if "sig" not in q:return "drain"
    mem=memory();m=mem[kind_of(mem,q["sig"])];av=lambda k:sum(m[k][-8:])/len(m[k][-8:]) if m[k] else None
    d,t=av("drain"),av("attack")
    if d is None:return "drain"
    if t is None:return "attack" if d<25 else "drain"
    return "attack" if t>d*(2.3 if hp>.5 else 3) else "drain"
def learn(q,move,loss,log,dead=False):
    if "sig" not in q:return
    mem=memory();m=mem[kind_of(mem,q["sig"])];old=m[move][-8:]
    if not (dead and old and loss<sum(old)/len(old)):m[move]=(m[move]+[loss])[-20:]      # a foe that was nearly gone says little
    for l in (log if isinstance(log,list) else []):
        for k_ in ('defeated Wild ','defeated Boss '):      # the game says "Boss Beedrill", not "Wild Beedrill"
            if k_ in l:n=l.split(k_)[1].strip();m['names'][n]=m['names'].get(n,0)+1
    MEM.write_text(json.dumps(mem))
def grow(im,p,w,record):
    ox,oy=grid_origin(p);play.click(743,546);time.sleep(.5);im=fast_io.snap();c=painted(im,ox,oy,w.floor)
    if not c:play.click(743,546);record("Growth not ready");return False      # (no picture: it happened 778 times)
    play.click(*c)
    for _ in range(14):
        time.sleep(.12);pp=level_badge.pp_value(fast_io.snap())
        if pp==2:record("Growth used");return True
    record("Growth not confirmed",ppAfter=pp);return pp!=6
def settled(mp,limit=1.3,quick=False):
    """Wait until a step on the arena is over: the MP went down and the picture stands still."""
    t=time.monotonic();old=None
    while time.monotonic()-t<limit:
        if old is not None or not quick:time.sleep(.04 if quick else .08)
        im=fast_io.snap();a=np.asarray(im)[40:370,100:800].astype(np.int16)
        remaining=level_badge.mp_value(im)
        if old is not None and remaining is not None and remaining<mp and np.abs(a-old).mean()<1:return remaining
        old=a


def reachable_steps(im,foes,mp,origin,floor,bad):
    blue=V.tints(floor)["move"]
    occupied={(q["du"],q["dv"]) for q in foes}
    ox,oy=origin
    points={}
    for du in range(-mp,mp+1):
        for dv in range(-mp,mp+1):
            if not 0<abs(du)+abs(dv)<=mp or (du,dv) in occupied or ("step",du,dv) in bad:
                continue
            x,y=ox+32*(du-dv),oy+16*(du+dv)
            if 30<x<800 and 40<y<370 and share(im,x,y,blue)>=.45:
                points[du,dv]=(x,y)
    return points


def kove_escape_tiles(im, foes, points, grid, arena_position, size, floor):
    occupied={(q["du"],q["dv"]) for q in foes}
    ox,oy=grid
    au,av=arena_position
    blue=V.tints(floor)["move"]
    neighbors={(u+du,v+dv) for u,v in points for du,dv in ((1,0),(-1,0),(0,1),(0,-1))}
    result=set(points)
    for du,dv in neighbors-occupied-result:
        if not (0<=au+du<size and 0<=av+dv<size):
            continue
        x,y=ox+32*(du-dv),oy+16*(du+dv)
        if share(im,x,y,floor)>=.55 or share(im,x,y,blue)>=.45:
            result.add((du,dv))
    return result


def kove_aim_visible(im,floor):
    patch=np.asarray(im)[45:375,35:810:2]
    aim=V.tints(floor)["aim"]
    return np.count_nonzero(np.abs(patch-aim).max(2)<=5)>=75


def kove_hit(im,near,at,watch):
    for q in near:
        if (point:=painted(im,*at(q),watch.floor)):
            return q,point
    if watch.origin is None or watch.N is None:
        return None
    floor=V.floor_colours(np.asarray(im),(*watch.origin,watch.N))
    if floor is not None and not np.array_equal(floor,watch.floor):
        for q in near:
            if (point:=painted(im,*at(q),floor)):
                watch.floor=floor
                return q,point
    return None


def kove_aim(im,near,at,watch):
    hit=kove_hit(im,near,at,watch)
    if hit or kove_aim_visible(im,watch.floor):
        return im,hit
    BL.drain_click(im)
    deadline=time.monotonic()+1.2
    while True:
        im=fast_io.snap()
        hit=kove_hit(im,near,at,watch)
        if hit or kove_aim_visible(im,watch.floor) or time.monotonic()>=deadline:
            return im,hit
        time.sleep(.035)


def finish_equipped_turn(action,phase,watch,targets,started):
    """Recheck control before ending, then suppress all actions until the next turn."""
    if _ally.get("ended")==started or action.end_reason not in PASS_REASONS or time.monotonic()-started<1.15:
        return False
    frame=finish_turn_frame(action,phase,watch,record)
    if frame is None:
        return False
    pp=action.available_pp(frame,phase)
    mp=phase.mp(frame)
    reacquire=action.blocked_pass(frame,phase,targets)
    _ally["ended"]=started
    phase.click(480,525)
    record("ended the turn after checking the equipped cards",who=phase.actor,pp=pp,mp=mp,reason=action.end_reason)
    return reacquire


def main():
    global _assist_expected
    _ally.clear();w=None;turn=0;noted=moved=False;boosts=0;boost_turn=0;bad=set();fails=0;armed=False;missed={};acted=0;lastloss=0
    kove_hits=0
    setup_moved=False
    wounded_tile=None
    saved_health=None
    last_hit_at=time.monotonic()
    tried_arena_recovery=False
    cleaned_turn=0
    flanked=False
    move_palette_due=0.
    approach_steps=0
    approach_closed=False
    adaptive=AdaptiveTurn()
    partner=AdaptiveTurn()
    equipped_sight=SightRecovery()
    equipped_turn=None
    tracked_sight=SightRecovery()
    tracked_turn=None
    turns=Turns()
    checked_blocked_turn=None
    last_profile=None
    previous_enemy_health=None
    while time.monotonic()-T0<A.seconds and not (root/"level-run/stop-battle-loop").exists():
        im=fast_io.snap();now=time.monotonic()
        if victory_banner(im):
            record("victory banner")
            record("scene",mode="field")
            return
        if not play.roster(im):record("scene",mode="field");return
        if A.assist_roles:
            _assist_expected=assist_role(im,A.assist_roles)
            if not _assist_expected:
                turns.observe(False,None,now)
                time.sleep(.12)
                continue
        roster=gauges(im)
        mine=[q for t,_,q in roster if t=="green"]
        enemy_health=tuple(reds(im))
        adaptive.check_delayed_seed(im,enemy_health,record)
        partner.check_delayed_seed(im,enemy_health,record)
        if enemy_health!=previous_enemy_health:
            last_hit_at=now
            previous_enemy_health=enemy_health
        health=im.info.get('hud',{}).get('health')
        tracked_health=health if health is not None else player_health(im,lambda _:roster)
        kove=im.info.get("hud",{}).get("map")=="Karp Kove"
        if kove and now-last_hit_at>=80:
            record("combat stalled",turn=turn,idleSeconds=round(now-last_hit_at,2))
            return
        mode=_assist_expected if A.assist_roles else turn_owner(im)
        shown_pp=im.info.get("hud",{}).get("pp") if mode=="me" else None
        if not mode:
            # A sprite can vanish briefly during a movement animation. The
            # running countdown rules out an intervening enemy turn.
            if not play.owns_turn(im):
                turns.observe(False,None,now)
            time.sleep(.055)
            continue
        handoff=turns.observe(True,shown_pp,now,variable=True,actor=mode)
        if mode=="me":
            hud=im.info.get("hud",{})
            slots=tuple((card.slot+1, card.name, card.cost, card.disabled) for card in loadout(im))
            profile=(hud.get("playerSpecies"),slots)
            if profile!=last_profile:
                record("combat profile",species=profile[0],identity=hud.get("identityEvidence"),slots=slots)
                last_profile=profile
        if mode=="me" and tracked_health is not None and tracked_health!=saved_health:
            recover.save_hp(tracked_health)
            saved_health=tracked_health
        if handoff:
            turn=turns.number;bad=set();armed=False;acted=0;own0=now;noted=moved=False
            kove_hits=0;wounded_tile=None;setup_moved=False
            flanked=False;move_palette_due=0.
            approach_steps=0;approach_closed=False
            record("turn",n=turn,actor=mode,health=health,hp=mine,foes=reds(im),
                   logEntries=len(im.info.get("hud",{}).get("log") or ()))
        if _ally.get("ended")==own0:
            time.sleep(.05)
            continue
        s=play.state(im,read_level=False,battle_turn=(True,True))
        p=s["budew"][0] if len(s["budew"])==1 else dict(x=476,y=241);pp,mp=s["pp"],level_badge.mp_value(im);ox,oy=grid_origin(p)
        at=lambda q:(ox+32*(q["du"]-q["dv"]),oy+16*(q["du"]+q["dv"]))
        if w is None:w=V.Watch({'Bug Bite Forest':V.FOREST,'Mellow Meadow':V.MEADOW}.get(im.info.get('hud',{}).get('map')),arena_floor=kove)
        dynamic=play.TABS or mode=="ally" or not proven_drain_loadout(im,s)
        if dynamic:
            p=CASTER;ox,oy=grid_origin(p)
        foes=w.look(im,p) if w.scenery else rare_look.look(w,im,p)      # other maps (Blue Nest Pass...): sprites by their rare colours
        if dynamic:
            targets=equipped_targets(w,im,s,foes)
            if reds(im) and not targets:
                record("empty hostile scan",actor=mode,redBars=len(reds(im)),
                       arenaCandidates=[{k:q.get(k) for k in ('du','dv','x','y','kind','sig')}
                                        for q in (foes or ())[:8]],
                       localSprites=[{k:q.get(k) for k in ('x','y','kind')}
                                     for q in s.get('wild',())[:8]])
            phase=adaptive_view(w,targets,record,lambda q:abs(q["du"])+abs(q["dv"]),snap=fast_io.snap,actor=mode)
            # Keep the other allied battler's last known tile relative to this
            # actor so splash attacks can avoid friendly fire without disabling
            # safe single-target attacks.
            phase.friendly_tiles,phase.friendly_count=track_allies(w,im,mode,_ally.setdefault("own",{}))
            for tile in phase.friendly_tiles:
                targets.pop(tile,None)
            action=partner if mode=="ally" else adaptive
            if handoff and mode=="ally":
                partner_health=phase.health(im)
                if partner_health is not None and phase.caster(im):
                    record("partner health",fraction=round(partner_health,3))
            if mode=='me':
                equipped_sight.observe(True,targets,pp,new_turn=turn!=equipped_turn)
                equipped_turn=turn
            if action.act(im,turn,targets,phase):
                continue
            if action.end_reason not in PASS_REASONS:
                if checked_blocked_turn!=turn and time.monotonic()-own0>=2:
                    checked_blocked_turn=turn
                    action.trace_stall(im,phase,action.end_reason,pp=phase.pp(im),mp=phase.mp(im),
                                       visible=sorted(targets))
                    # Rebuild the terrain mask from fresh pixels without touching a user's selection.
                    w=None
                time.sleep(.06)
                continue
            if mode=='me' and enemy_health and action.refresh_after_flank(im,phase,turn,targets):
                w=None
                continue
            if mode=='me' and not targets and enemy_health and action.reposition(im,phase,equipped_sight):
                continue
            if action.try_support(turn,phase):
                continue
            if finish_equipped_turn(action,phase,w,targets,own0):
                w=None
                record("reacquiring arena after blocked attack turns",who=mode,turn=turn)
            time.sleep(.055)
            continue
        if kove and not tried_arena_recovery and now-last_hit_at>=22 and (foes is None or now-last_hit_at>=45):
            tried_arena_recovery=True
            if play.TABS and not A.assist_roles:play.tabs_io.call("close_popups")
            w=None
            _ally.pop("foes",None)
            record("arena reacquisition",turn=turn)
            continue
        partial_arena=foes is None and kove
        if partial_arena:
            if cleaned_turn!=turn and play.TABS and not A.assist_roles:
                cleaned_turn=turn
                if play.tabs_io.call("close_popups"):
                    continue
            w.floor=local_sand(im,(ox,oy))
            if w.floor is None:
                if time.monotonic()-own0>=1.1 and _ally.get("ended")!=own0:
                    _ally["ended"]=own0
                    fast_io.click(480,525)
                    record("ended the turn early",who=mode,why="arena view unavailable",pp=pp,mp=mp)
                continue
            w.origin=None
            _ally.pop("foes",None)
            foes=[]
        elif foes is None:
            time.sleep(.08)
            continue
        if w.scenery and len(foes)<len(reds(im)):      # fewer seen than red gauges: someone half hidden (a Sentret's head over a tree). Add the rare-colour finds
            try:
                seen_={(q.get("du"),q.get("dv")) for q in foes};foes=foes+[q for q in (rare_look.look(w,im,p) or []) if (q["du"],q["dv"]) not in seen_]
            except Exception as e_:record("rare look",error=str(e_))
        known=[(c[0],c[1],f) for f in s["wild"] for c in [foot_cell(p,f)] if c]   # species with measured feet: their tile is certain
        foes=[q for q in foes if not any(abs(q["x"]-f["x"])<20 and abs(q["y"]-f["y"])<20 for f in s["wild"])]+[dict(du=u,dv=v,x=f["x"],y=f["y"],kind=f["kind"]) for u,v,f in known if (u,v)!=(0,0)]
        if kove:
            foes=[q for q in foes if visible_water_target(q)]
        if w.scenery is V.FOREST:foes=[q for q in foes if not any(abs(q["x"]-f["x"])<20 and abs(q["y"]-f["y"])<24 for f in s["rats"])]   # Little Rattie fights for us
        if mode!=_ally.get("mode"):
            _ally["mode"]=mode;bad=set();armed=False;acted=0;own0=now;noted=moved=False;_ally["tries"]=0
            record("partner's turn" if mode=="ally" else "player's turn",n=turn,
                   species=im.info.get("hud",{}).get("playerSpecies") if mode=="me" else None,
                   picture=play.save(im,f"{mode}-turn-{int(time.time())}").name if mode=="ally" else None)
        au,av=(0,0) if partial_arena else [round(z) for z in w.tile(p['x']+4,p['y']+16,*w.origin)]
        spot=lambda q:(au+q['du'],av+q['dv'])   # relative to Budew when the far boundary is covered
        # the player's rule: our Pokemon look like any other, so they are told apart by where they stand. The camera centres on
        # whoever's turn it is: that tile is written down each turn, and nobody standing on one of our tiles is a target.
        own=_ally.setdefault("own",{})
        if not [1 for c,_,_ in gauges(im) if c=="green"][1:]:own.pop("ally",None)      # no partner gauge: no partner (fainted, or none)
        if own.get(mode)!=(au,av):
            own[mode]=(au,av);record("own tile",who=mode,tile=[au,av],turn=turn)
            try:(root/"level-run/own-tiles.json").write_text(json.dumps({k:list(v) for k,v in own.items()}))
            except Exception:pass
        mates={t for k,t in own.items() if k!=mode}
        if mates:
            kept=[q for q in foes if spot(q) not in mates]
            if len(kept)<len(foes):record("left our own Pokemon alone",tiles=[list(spot(q)) for q in foes if spot(q) in mates])
            foes=kept
        if "ally" not in own:foes=ally_filter(im,foes)
        # the player: track every opponent's tile from its first sighting and follow it as it moves, so a foe that goes behind
        # a tree is still known to stand there, and that tile can be struck.
        trk=_ally.setdefault("foes",{});nred=len(reds(im));used=set()
        for q in foes:
            t_=spot(q);best_=None
            for k_,v_ in trk.items():
                if k_ in used:continue
                d_=abs(v_["tile"][0]-t_[0])+abs(v_["tile"][1]-t_[1])
                if (d_<=3 or len(trk)>=nred) and (best_ is None or d_<best_[0]):best_=(d_,k_)      # every red gauge already tracked: it must be one of them that moved
            if best_:
                k_=best_[1]
                if best_[0]:record("foe moved",id=k_,frm=list(trk[k_]["tile"]),to=list(t_))
            else:k_=_ally.get("nid",0)+1;_ally["nid"]=k_;record("foe first seen",id=k_,tile=list(t_))
            trk[k_]=dict(tile=t_,seen=now);used.add(k_)
        while len(trk)>nred:k_=min(trk,key=lambda k:trk[k]["seen"]);trk.pop(k_);record("foe gone",id=k_)      # a red gauge went: the longest unseen one is the one that fell
        for k_,v_ in trk.items():
            a_,b_=v_["tile"]
            if k_ in used or (a_,b_) in mates or (a_,b_)==(au,av):continue
            du_,dv_=a_-au,b_-av;foes.append(dict(du=du_,dv=dv_,x=ox+32*(du_-dv_),y=oy+16*(du_+dv_),hidden=True,id=k_))      # not in sight now: where it was last seen
        dist=lambda q:abs(q["du"])+abs(q["dv"])
        near=sorted([q for q in foes if 1<=dist(q)<=2 and (q["du"],q["dv"]) not in bad and turn-missed.get(spot(q),-9)>2 and not q.get("hidden")],key=dist)      # never strike a tile where nobody can be seen
        if kove:
            near=sorted((q for q in near if visible_water_target(q)),key=lambda q:(spot(q)!=wounded_tile,dist(q)))
        if mode=="me":
            visible=[spot(foe) for foe in foes if not foe.get("hidden")]
            tracked_sight.observe(True,visible,pp,new_turn=turn!=tracked_turn)
            tracked_turn=turn
            if not visible and tracked_sight.remaining and enemy_health and mp and not moved and not armed and not partial_arena:
                points=reachable_steps(im,foes,mp,(ox,oy),w.floor,bad)
                retreat=tracked_sight.choose(points,position=(au,av),arena=w.N)
                if retreat is not None:
                    moved=True
                    bad.add(("step",*retreat))
                    fast_io.click(*points[retreat])
                    after=settled(mp)
                    record("two-turn sight recovery",to=list(retreat),beforeMP=mp,afterMP=after,
                           confirmed=after is not None and after<mp)
                    continue
        tough=w.scenery and lastloss and sum(reds(im))>3.2*lastloss      # at least four more hits: make them harder first
        free=w.scenery and turn>=2 and not near and pp==6 and boosts<4 and boost_turn!=turn      # nobody in reach: the PP would be wasted otherwise
        if free and mp and not moved:free=False      # first try to walk up to somebody
        # Growth (the player's rule): once at the start of the fight, then only in a long fight: from turn 11, every 5 turns
        start=boosts==0 and turn<=3 and boost_turn!=turn and _ally.get("grow_tries",0)<2
        if not kove and mode=="me" and pp==6 and start:
            _ally["grow_tries"]=_ally.get("grow_tries",0)+1
        late=turn>10 and turn-boost_turn>=5 and (health is None or health>=.6) and (not kove or not near)
        growth_due=(mode=="me" and pp==6 and ((start and not near and (health is None or health>=.5)) or late)
                    and turn>=_ally.get("grow_ok",0) and (not kove or turn>=2))
        attack_spent=kove and (kove_hits>=2 or (kove_hits and pp is not None and pp<3))
        opening_step=kove and not near and not approach_closed and pp is not None and pp>=3 and kove_hits<2
        setup_step=attack_spent and not setup_moved and not partial_arena
        blocked=[q for q in foes if (q["du"],q["dv"]) in bad] if kove else []
        flank_step=bool(blocked and not near and not flanked and not partial_arena and not attack_spent and pp is not None and pp>=3)
        if mp and (opening_step or setup_step or flank_step):
            points=reachable_steps(im,foes,mp,(ox,oy),w.floor,bad)
            if not points and time.monotonic()<move_palette_due:
                time.sleep(.035)
                continue
            escapes=kove_escape_tiles(im,foes,points,(ox,oy),(au,av),w.N,w.floor) if not partial_arena else None
            step=kove_flank(blocked,points,escapes) if flank_step else None
            sidestep=step is not None
            if step is None:
                step=kove_approach(foes,points,prepare_next_turn=setup_step,escape_tiles=escapes)
            if flank_step:flanked=True
            if setup_step:setup_moved=True
            else:moved=True
            if step is not None and (not growth_due or setup_step or fish_in_range(foes,step)):
                fast_io.click(*points[step]);remaining=settled(mp,quick=True)
                if remaining is None or partial_arena:
                    wounded_tile=None
                if not setup_step:
                    approach_steps+=1
                    approach_closed=remaining is None or remaining==0 or approach_steps>=2
                if remaining is not None:
                    bad.clear()
                reason="next turn setup" if setup_step else "flank blocked fish" if sidestep else "walk"
                record(reason,to=list(step),mpBefore=mp,mpAfter=remaining)
                continue
            if not setup_step:
                approach_closed=True
        if growth_due:
            if kove and start:
                _ally["grow_tries"]=_ally.get("grow_tries",0)+1
            boost_turn=turn
            if grow(im,p,w,record):boosts+=1;acted=1;continue
            m_=re.findall(r"can't use Growth until (\d+) more turn",' '.join((fast_io.snap().info.get("hud",{}).get("log") or [])[-4:]))
            _ally["grow_ok"]=turn+(int(m_[-1]) if m_ else 1)
        if near and pp is not None and pp>=3 and (not kove or kove_hits<2):
            hit1=w.scenery and pp>=5 and dist(near[0])==1 and not armed and better(near[0],health if health is not None else 1)=='attack'   # bugs resist grass: the plain Attack when one stands right here
            if hit1:move='attack'
            else:move='mega-drain' if BL.drain_slot(im)==(875,545) else 'absorb'
            if kove:
                im,hit=kove_aim(im,near,at,w)
                if hit is None:
                    bad.update((q["du"],q["dv"]) for q in near)
                    if kove_aim_visible(im,w.floor):
                        BL.drain_click(im,again=True)
                        move_palette_due=time.monotonic()+.65
                    armed=False
                    record("no verified fish tile in range",near=[(q["du"],q["dv"]) for q in near])
                    continue
            else:
                if hit1:play.click(750,483);armed=True;time.sleep(.35);im=fast_io.snap()
                elif not any(painted(im,*at(q),w.floor) for q in near):
                    BL.drain_click(im);armed=True;time.sleep(.35);im=fast_io.snap()
                hit=next(((q,c) for q in near for c in [painted(im,*at(q),w.floor)] if c),None)
            if not hit and mp:
                # still hidden (a tree in front): step onto another blue tile next to that foe and attack from there
                mv=V.tints(w.floor)["move"];blue=lambda im:sum(share(im,ox+32*(a-b),oy+16*(a+b),mv)>=.3 for a,b in ((1,0),(-1,0),(0,1),(0,-1),(1,1),(-1,-1),(2,0),(0,2)))
                for _ in range(3):      # back to the blue walking tiles: the move button toggles, so look before pressing
                    im=fast_io.snap()
                    if blue(im):break
                    BL.drain_click(im,again=True);time.sleep(.35)
                armed=False
                q=near[0];occ={(f["du"],f["dv"]) for f in foes};opts=[]
                for du in range(-3,4):
                    for dv in range(-3,4):
                        n=abs(du)+abs(dv)
                        if not 0<n<=mp or (du,dv) in occ or ("step",du,dv) in bad:continue
                        if abs(q["du"]-du)+abs(q["dv"]-dv)!=1:continue
                        x,y=ox+32*(du-dv),oy+16*(du+dv)
                        if 30<x<800 and 40<y<370 and share(im,x,y,mv)>=.3:opts.append((n,-(du+dv),du,dv,x,y))      # the front side (lower on screen) first
                if opts:
                    _,_,du,dv,x,y=min(opts);bad.add(("step",du,dv))
                    fast_io.click(x,y);settled(mp);record("side step",to=[du,dv],foe=[q["du"],q["dv"]]);continue
                record("no side tile",mp=mp,foe=[q["du"],q["dv"]]);play.save(im,"no-side-tile")
            if not hit:
                for q in near:bad.add((q["du"],q["dv"]))
                play.save(im,"no-clear-shot");record("no clear shot from here",near=[(q["du"],q["dv"]) for q in near]);BL.drain_click(im,again=True);armed=False;time.sleep(.2);continue
            q,c=hit;before=reds(im);fast_io.hover(*c)
            if not kove:time.sleep(.12)
            pre_im=fast_io.snap()
            if kove:
                before=reds(pre_im)
                fresh=play.karp_vision.read(pre_im)
                heroes=fresh["budew"]
                if turn_owner(pre_im)!=mode or (level_badge.pp_value(pre_im) or 0)<3:
                    time.sleep(.04)
                    continue
                if len(heroes)==1 and grid_origin(heroes[0])!=(ox,oy):
                    continue
                present=any(
                    foe["kind"]==q["kind"] and (cell:=foot_cell(p,foe)) and cell[:2]==(q["du"],q["dv"])
                    and (len(mine)==1 or hostile_appearance(pre_im,foe))
                    for foe in fresh["wild"]
                )
                if not present or not painted(pre_im,*at(q),w.floor):
                    bad.add((q["du"],q["dv"]))
                    if kove_aim_visible(pre_im,w.floor):
                        BL.drain_click(pre_im,again=True)
                        move_palette_due=time.monotonic()+.65
                    record("target lock withheld",tile=[q["du"],q["dv"]])
                    continue
                kove_hits+=1
            pre=None if kove else play.save(pre_im,f"{time.time_ns()}-locked").name
            fast_io.click_here(*c);record("one highlighted occupied floor click",move=move,tile=[q["du"],q["dv"]],foe={k:v for k,v in q.items() if k!="sig"},point=c,pp=pp,before=before)
            t=time.monotonic();after=before
            while time.monotonic()-t<2.4:
                time.sleep(.04 if kove else .1);im=fast_io.snap();after=reds(im)
                if len(after)<len(before) or sum(after)<=sum(before)-1:break
            ok=len(after)<len(before) or sum(after)<sum(before);armed=False
            if ally_hurt(pre_im,im,q,ok):record("partner gauge went down after this click",tile=[q["du"],q["dv"]]);ok=False
            if ok:
                last_hit_at=time.monotonic()
                tried_arena_recovery=False
                if kove:
                    move_palette_due=last_hit_at+.55
            if kove and not ok:
                pre=play.save(pre_im,f"{time.time_ns()}-locked").name
            post=None if kove and ok else play.save(im,f"{time.time_ns()}-after").name
            wounded_tile=spot(q) if kove and ok and len(after)==len(before) else None
            record("confirmed hit" if ok else "UNCONFIRMED",actor=mode,move=move,
                   before=before,after=after,pre=pre,post=post,log=(im.info.get("hud",{}).get("log") or "")[-160:])
            if not ok:
                bad.add((q["du"],q["dv"]))
                if before and min(before)<=3:record("sliver left: keep striking that tile",tile=[q["du"],q["dv"]])      # a 1-3 px gauge cannot be seen to drop: a miss can't be told from a hit
                else:fails+=1;missed[spot(q)]=turn
                if fails>5:record("stopping: clicks have no effect");return
            acted=1
            if not kove:time.sleep(.8)
            if w.scenery and ok:late=reds(fast_io.snap());lastloss=max(1,sum(before)-sum(late));learn(q,"attack" if hit1 else "drain",min(60,max(0,sum(before)-sum(late if sum(late)<sum(after) else after))),None)
            continue
        if not kove and mp and turn>(0 if w.scenery else 2) and not near:
            vis_=[q for q in foes if not q.get("hidden")]
            goal=vis_ or [q for q in foes if q.get("hidden")] or [dict(du=round(w.N/2-.5)-au,dv=round(w.N/2-.5)-av)]      # in sight but out of reach: go to it (after the wait-and-Growth turns: to where it was last seen)
            # Nobody in reach after two turns: walk onto the blue tile closest to an opponent.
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
                _,du,dv,x,y=best;bad.add(("step",du,dv));moved=True;fast_io.click(x,y);settled(mp);record("walk",to=[du,dv],mpBefore=mp,mpAfter=level_badge.mp_value(fast_io.snap()));continue
        if w.scenery and not moved:moved=True;continue      # no better tile: use the turn another way
        if not kove and turn>(0 if w.scenery else 2) and not acted and not near and now-own0>3.2 and pp not in (0,1,2,None) and ("out",) not in bad:
            bad.add(("out",))   # nobody visible in reach: step out from behind the trees once, then look again and attack (the step used to end the turn unspent)
            if step_into_view(im,s,record):time.sleep(.6);continue
        if now-own0>4 and not acted and pp==6 and not noted:
            noted=True;record("nothing done yet",n=turn,foes=[(q["du"],q["dv"]) for q in foes],near=len(near),pp=pp,mp=mp,boosts=boosts,picture=play.save(im,f"idle-{int(time.time())}").name)
        # Finished for this turn: click the countdown to end it early (the player's tip) instead of waiting it out.
        spent=mode=="me" and acted and (pp is None or pp<3 or not near)      # out of PP for another move, or nobody left in reach
        idle=now-own0>2.5 and not near and (not mp or moved) and not (mode=="me" and pp==6 and boosts==0 and turn<=3)
        if kove and pp is not None:
            idle=time.monotonic()-own0>=.5 and (pp<3 or kove_hits>=2 or (not near and (not mp or moved)))
        if (spent or idle) and _ally.get("ended")!=own0:
            _ally["ended"]=own0;fast_io.click(480,525);record("ended the turn early",who=mode,why="spent" if spent else "nothing more to do",pp=pp,mp=mp);time.sleep(.5);continue
        time.sleep(.06)
def standby():
    """Loaded and warmed up, waiting for the word to start. False when the walking code has ended."""
    global T0
    from PIL import Image
    blank=Image.new("RGB",(960,608));V.scenery_mask(np.asarray(blank),V.FOREST);play.state(blank,read_level=False);V.arena(np.asarray(blank))
    go=sys.stdin.readline().strip()=="go";T0=time.monotonic();return go
if __name__=="__main__":
    fight = assist_loop if A.assist_roles else main
    if A.assist_roles or not A.standby or standby():
        while True:
            try:
                fight()
                break
            except ManualIntervention:
                record("reading battle after manual input")
