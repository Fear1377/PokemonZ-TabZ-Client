"""Fight any wild Pokemon: wait for opponents to step up, then drain them. Prints the same events as battle_loop.py."""
import argparse,json,os,sys,time
import traceback
from collections import Counter
import re
from pathlib import Path
from types import SimpleNamespace
root=Path(__file__).resolve().parents[1];sys.path[:0]=[str(root/"level-run"),str(root/"levels")]
import numpy as np
import fight_priority,play,fast_io,level_badge,any_vision as V,rare_look,opponents
from forest_priority import COLORS, beedrill_floor_targets, hostile_health, player_health, wound_rank
from forest_targets import BEEDRILL, sprite_species
from sight_recovery import SightRecovery, choose_open
from turn_policy import Turns, absorb_effect, changed_lines
from precise_hit import AIM, REEF_WATERS, gauges, grid_origin, foot_cell, ground_lock
from lighting import STRONG, daylight, familiar_overlays
from move_footprint import analyse, CAVE_AIM, FOREST_AIM
import battle_loop as drain_button
from adaptive_combat import AdaptiveTurn, CASTER, PARTNER_BALANCE, damage_card, key, loadout, partner_hud, partner_loadout, turn_pp
from adaptive_combat import INTENTIONAL_HOLDS, MANUAL_AIM, NO_VISIBLE_TARGET, clear_shot, whole_shape, PASS_REASONS, finish_sample
import onix
from live_scene import PLACES,center_place
from battle_roles import friendly_look,status_owners,under_a_bubble,active_actor, canopy_at,rocks, centered_party_slot, hostile_appearance, lone_body, uniform_hostile_kind
from element_matchups import remaining_logged_opponent
from rolling import Rolling
from combat_runtime import CombatRecheck, panel_for, panel_ready
from meadow_trial import victory_banner
from see_through import Behind,around_a_crown,click_through,covers_body,glass_trees,out_of_sight,shaded_step,tile_unseen,tree_pixels,trunks

def capture():
    frame=BEHIND.clear(daylight(fast_io._raw_snap()))
    WOUND.look(frame)
    return frame


class Wound:
    """The number the game writes beside whoever was hit. A weak attack does not move a health bar by a single pixel: on
    2026-12-23 at 20:39:03 Scratch took 4 points from a Scyther, which then counted as a copy."""
    INK=np.array(rare_look.INKS)

    def __init__(self):
        self.tile,self.since,self.seen=None,0,False

    def struck(self,tile):
        self.tile,self.since,self.seen=tuple(tile),time.monotonic(),False

    def look(self,frame):
        if self.tile is None or self.seen or time.monotonic()-self.since>2.5:
            return
        self.seen=self.beside(frame,self.tile)

    def beside(self,frame,tile):
        x,y=480+32*(tile[0]-tile[1]),256+16*(tile[0]+tile[1])
        box=np.asarray(frame.convert("RGB"))[max(25,y-40):max(25,y+24),max(0,x-6):max(0,x+42)].astype(np.int16)
        return sum(int((np.abs(box-ink).max(2)<=8).sum()) for ink in self.INK)>=40


WOUND=Wound()


# Trees the pointer has made see-through this turn. Every picture of a fight then shows who stands behind them.
BEHIND=Behind(lambda:daylight(fast_io._raw_snap()),lambda x,y:fast_io.hover(x,y),veiled=lambda frame:turn_banner(frame),
              pointer=lambda:rests_at())


def rests_at():
    if not play.TABS:
        return None
    import tabs_io
    return tabs_io.POINTER[0]


# Large, but no bosses. Kangaskhan and Onix walk around Gravel Mountain by the dozen.
USUAL_SIZE={"Kangaskhan","Onix","Donphan"}


def boss_sized(targets,kind,frame=None):
    """Whether one of these is a boss by its size. On 2026-12-31 at 19:29:23 Parasect seeded a usual Kangaskhan two tiles away
    as if it were one, and had 3 PP left where Leech Life would have reached.

    In a group its name can stay unknown, as at 19:57:40. On Gravel Mountain a nameless one is usual until the log says "Boss"."""
    hud=frame.info.get("hud",{}) if frame is not None else {}
    nameless=hud.get("map")!="Gravel Mountain" or any(re.match(r"\s*Boss\b",str(line)) for line in hud.get("log",()))
    names=((foe,kind(tile)) for tile,foe in targets.items())
    return any(foe.get("large") and (name not in USUAL_SIZE if name else nameless) for foe,name in names)


def status_move(name):
    from adaptive_combat import catalog,key
    return catalog().get(key(name or ""),{}).get("category")=="Status"


def look_behind(frame,emit,key,why,**where):
    """Put the pointer on the trees and look again. True when a new picture is worth taking."""
    if not play.TABS or getattr(emit,"stepped",False) or turn_banner(frame):
        # After a walk no tree answers the pointer for the rest of the turn: 0 of 17 looks on 2026-12-23, before it 8 of 16.
        return False
    started=time.monotonic()
    if getattr(emit,"attacked",None) and emit.attacked>=getattr(emit,"began",0)>0:
        where["limit"]=1           # after an attack 10 trees of 10 stayed solid, at 12:57:42 that took 3.5 s
    result=BEHIND.search(frame,key,**where)
    if result is None:
        return False
    emit("looked behind trees",reason=why,look=dict(rare_look.LAST),trees=result[0],opened=result[1],somebody=result[2],
         tries=BEHIND.log,seconds=round(time.monotonic()-started,2))
    return result[1]>0


def within_reach(frame,phase,targets):
    """Whether somebody is near enough to be attacked at once, so that the search for a missing one can wait.

    An opponent whose tile no click reaches does not count. On 2026-12-29 at 00:25:22 a Cherrim stood beside Parasect like that.
    Nobody looked for the missing Ivysaur, the walk past the tree ended somewhere else, and the turn was lost."""
    near={tile for tile in targets if abs(tile[0])+abs(tile[1])<=2}
    return bool(near and near-set(getattr(phase,"sheltered",lambda *_:())(frame,near)))


def field_is_clear(frame):
    return bool(frame.info.get("hud",{}).get("map") and not play.roster(frame)
                and frame.crop((250,125,710,415)).getbbox())


def record(kind,/,**v):
    print(json.dumps(dict(atUnix=round(time.time(),3),event=kind,**v),default=str),flush=True)
reds=lambda im:[w for t,_,w in gauges(im) if t=="red"]
def mate_health(im):
    """What the partner has left of 60 while she herself acts, or None when it is not certain whose bar is whose."""
    ours,main=[w for t,_,w in gauges(im) if t=="green"],im.info.get("hud",{}).get("playerPartyIndex")
    return ours[1-main] if len(ours)==2 and main in (0,1) else None
FAMILIAR_AIM=tuple(AIM)+FOREST_AIM+CAVE_AIM+tuple(source for source,target in STRONG.items() if target in AIM)
def familiar_aim():
    """Attack paint on the grounds we know, and on those of the board this fight is on."""
    return FAMILIAR_AIM+V.ground_paint('aim')
def share(im,x,y,c):
    a=np.asarray(im)[y-11:y+12,x-22:x+23].astype(float);yy,xx=np.ogrid[-11:12,-22:23];d=np.abs(xx)/32+np.abs(yy)/16<.8
    return float((np.abs(a-c).max(2)<=5)[d].mean()) if a.shape[:2]==(23,45) else 0
def red_floor(a,f,familiar):
    """Which pixels show the red of a tile that can be attacked."""
    ok=np.zeros(a.shape[:2],dtype=bool)
    if f is not None:
        t=V.tints(f)
        ok|=(np.abs(a-t["aim"]).max(2)<=5)|(np.abs(a-t["hot"]).max(2)<=6)
    if familiar:
        for color in familiar_aim():
            ok|=(np.abs(a-color).max(2)<=1)|(np.abs(a-np.rint(np.asarray(color)*.8)).max(2)<=1)
    return ok


def own_tile_lit(frame,origin,floor):
    """Whether a card lit nothing but our own tile while a crown hides most of it. Stun Spore's did on 2026-12-23 at 23:13:00:
    138 of 993 pixels were in sight, and the card was given up."""
    a=np.asarray(frame.convert("RGB")).astype(np.int16)
    over=np.zeros(a.shape[:2],bool); over[tree_pixels(frame)]=True
    yy,xx=np.mgrid[-16:17,-32:33]
    inside=np.abs(xx)/32+np.abs(yy)/16<=.97
    def red(u,v):
        x,y=origin[0]+32*(u-v),origin[1]+16*(u+v)
        place=np.s_[y-16:y+17,x-32:x+33]
        ground=inside&~over[place]
        return int((red_floor(a[place],floor,True)&ground).sum()),int(ground.sum())
    lit,seen=red(0,0)
    return bool(seen<.6*inside.sum() and lit>=40 and lit>=.6*seen
                and all(red(u,v)[0]<30 for u,v in ((0,1),(1,0),(0,-1),(-1,0))))


def painted(im,x,y,f,familiar=False):
    """An actual red floor pixel near the middle of the tile, away from the sprite."""
    if (f is None and not familiar) or not (24 < x < 815 and 35 < y < 425):
        return None
    a=np.asarray(im.crop((x-20,y-10,x+21,y+11)),dtype=np.int16);yy,xx=np.mgrid[-10:11,-20:21]
    ok=red_floor(a,f,familiar)&(np.abs(xx)/32+np.abs(yy)/16<.6)
    if ok.sum()<40:return sliver(im,x,y,f,familiar)
    i=np.argmin(np.where(ok,xx**2+yy**2,1e9));return x+int(xx.flat[i]),y+int(yy.flat[i])

def sliver(im,x,y,f,familiar):
    """A red pixel of a tile that a tree or a body covers almost completely, or None.

    An unpainted tile shows plain floor. A covered one shows neither, except for a little red at its rim.
    On 2026-12-23 at 04:22 such a tile counted as out of reach, and a Kricketot stood there unharmed for five turns.
    """
    yy,xx=np.mgrid[-16:17,-32:33]
    inside=np.abs(xx)/32+np.abs(yy)/16<=.88
    a=np.asarray(im.crop((x-32,y-16,x+33,y+17)).convert("RGB"),dtype=np.int16)
    lit=red_floor(a,f,familiar)&inside
    if lit.sum()<16:
        return None
    if f is None:
        view=np.asarray(im.convert("RGB"))[60:360:3,120:800:3].reshape(-1,3).astype(np.int32)
        view=view[view.max(axis=1)>40]
        if not len(view):
            return None
        codes,counts=np.unique((view[:,0]<<16)|(view[:,1]<<8)|view[:,2],return_counts=True)
        best=int(codes[counts.argmax()]); f=np.array((best>>16,best>>8&255,best&255))
    plain=(np.abs(a-np.asarray(f)).max(2)<=10)&inside
    if plain.sum()>=lit.sum()/2:
        return None
    # The pixel with the most red around it: one at the very rim could belong to the next tile.
    p=np.pad(lit.astype(np.int16),1)
    near=sum(p[1+i:p.shape[0]-1+i,1+j:p.shape[1]-1+j] for i in (-1,0,1) for j in (-1,0,1))
    i=np.argmax(np.where(lit,near*1000-(xx**2+yy**2),-10**6))
    return x+int(xx.flat[i]),y+int(yy.flat[i])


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


def combat_sprites(frame,state):
    """Include split-team rats only with both bodies visible on separate tiles."""
    yield from state['wild']
    rats=state.get('rats',())
    if not rats or len(rats)<=state.get('redOnlyRattata',0) or len(rats)<2:
        return
    measured=[]
    for sprite in rats:
        rat=dict(sprite,kind='wild_rattata')
        cell=foot_cell(CASTER,rat)
        if cell is None:
            return
        measured.append(dict(rat,du=cell[0],dv=cell[1]))
    tiles={(rat['du'],rat['dv']) for rat in measured}
    if (0,0) not in tiles or len(tiles)!=len(rats):
        return
    for rat in measured:
        if hostile_appearance(frame,rat):
            yield rat


def exact_occupant(frame,foe,player,owns):
    """Fast hover recheck for one centered, distinctly colored opponent.

    Conservative fallback to the full scan for unknown palettes, shared bodies,
    split teams, off-grid bodies or fragments. Never accept coordinates alone.
    """
    if (not play.TABS or not owns or player!=CASTER or foe.get("hidden")
            or foe.get("partner_face") or foe.get("kind")=="wild_rattata"):
        return False
    sig=foe.get("sig",())
    if len(sig)<3 or not owns(frame):
        return False
    from battle_roles import sprite_palette,exclusive,_fixed_body
    party=gauges(frame)
    friendly=[sprite_palette(face) for side,face,_ in party if side=="green"]
    enemy=[sprite_palette(face) for side,face,_ in party if side=="red"]
    if not friendly or not enemy or not hostile_appearance(frame,foe,party):return False
    allies=np.concatenate(friendly)
    x,y=foe["x"],foe["y"]
    tile=(foe["du"],foe["dv"])
    if tile==(0,0):return False
    if foe.get("lone"):
        # hostile_appearance just found this body's own colors here again.
        center=_fixed_body(frame,tile,np.array(sig,dtype=np.int16))
        # A floor ripple or a mark can join its shape, which moves the shape's middle but not the body. The body itself
        # was measured on its own tile, so it only has to lie inside that shape.
        if center and abs(center[0]-x)<=7 and abs(center[1]-y)<=max(7,foe.get("size",(0,0))[1]/2):return True
    # Require the same exact per-sprite signature AND independent palette
    # support from a current red gauge. Shared colors cannot contribute.
    original=set(map(tuple,sig))
    for palette in enemy:
        unique=exclusive(palette,allies)
        overlap=np.array([c for c in unique if tuple(c) in original],dtype=np.int16)
        if len(overlap)<3:continue
        center=_fixed_body(frame,tile,overlap,lift=6 if foe.get("hover_species")=="yanma" else 0)
        if center and abs(center[0]-x)<=7 and abs(center[1]-y)<=7:return True
    return False


def body_fits(frame,foe):
    """Wing poses can enlarge one bird without changing its foot tile."""
    size=foe.get("size",(0,0))
    count=foe.get("n",0)
    if foe.get("whole"):
        return True                        # measured against its complete picture
    if max(size)<=35 and count<=440:
        return True
    # Without a partner nothing else on the field can be friendly. Accept a
    # wide wing pose or a large species there, but not a merged tree.
    # It may keep a piece of whoever or whatever it touches: a Scyther beside Roselia had 807 pixels on 2026-12-23 at 15:33,
    # and one on a bed of flowers 844 at 19:07:55, when the turn was lost with it in plain sight.
    if frame is not None and max(size)<=46 and count<=1000 and lone_body(frame,foe):
        return True
    # A boss can be far larger.
    if frame is not None and foe.get("large") and lone_body(frame,foe):
        return True
    # The Pass detector independently projects the complete silhouette
    # and a red portrait's palette. pass_species requires both to agree.
    if (frame is None or frame.info.get("hud",{}).get("map")!="Blue Nest Pass"
            or foe.get("pass_species")!="starly" or foe.get("hidden")
            or len(size)!=2 or not (20<=size[0]<=38 and 14<=size[1]<=34 and 40<=count<=510)
            or not all(k in foe for k in ("x","y","du","dv"))):
        return False
    return exact_occupant(frame,foe,CASTER,play.owns_turn)


def same_occupant(frame, foe, player, watch, prefer_beedrill, owns=None):
    if foe.get("remembered") or foe.get("trusted") or foe.get("whole") or foe.get("marked") and (foe["du"],foe["dv"]) in status_owners(frame):
        return bool((not owns or owns(frame)) and hostile_appearance(frame,foe))
    if exact_occupant(frame,foe,player,owns):
        return True
    state = play.state(frame,read_level=False)
    if not (owns(frame) if owns else state['own']) or not state['battle'] or not reds(frame):
        return False
    if foe.get('kind') in (None,'wild_rattata') and any(abs(r["x"]-foe["x"])<23 and abs(r["y"]-foe["y"])<26 for r in state["rats"]):
        if len(state["rats"]) > state["redOnlyRattata"] and not (
                foe.get('kind')=='wild_rattata' and hostile_appearance(frame,foe)):
            return False
    if foe.get("kind"):
        return any(item["kind"]==foe["kind"] and
                   (cell:=foot_cell(player,item)) and cell[:2]==(foe["du"],foe["dv"]) and
                   abs(item["x"]-foe["x"])<11 and abs(item["y"]-foe["y"])<11
                   for item in combat_sprites(frame,state))
    if prefer_beedrill and foe.get("boss"):
        candidates = list(beedrill_floor_targets(frame, grid_origin(player)))
    else:
        look = rare_look.look if foe.get("rare") or not watch.scenery else None
        candidates = look(watch,frame,player) if look else watch.look(frame,player)
    original=sprite_species(foe.get('sig',()))
    # On 2026-12-26 at 23:12:18 a Riolu stood in plain sight on the lit tile and still was not found again.
    REFUSAL["seen"]=dict(was=[foe["du"],foe["dv"],foe["x"],foe["y"]],now=[[q["du"],q["dv"],q["x"],q["y"],q.get("n")] for q in candidates or ()][:6])
    return any(item["du"]==foe["du"] and item["dv"]==foe["dv"]
               and abs(item["x"]-foe["x"])<13 and abs(item["y"]-foe["y"])<14
               and body_fits(frame,item)
               and (not original or sprite_species(item.get('sig',())) in (None,original))
               # Hoothoot and other unfamiliar animated sprites can change
               # most sampled colors between frames. The same occupied tile
               # and near-identical sprite center are stronger identity checks.
               for item in candidates or ())


DOUBTS=("colors not found","body not found again","changed after the pointer moved")


REFUSAL={}          # why the last target was refused, and the arena it was refused on


def refused(why,frame):
    REFUSAL.update(why=why,frame=frame)
    return None,None


def keep_refusal():
    """The reason for the last refusal, and its picture (arena only) for the first few of a run."""
    why,frame=REFUSAL.pop("why",None),REFUSAL.pop("frame",None)
    folder=os.environ.get("PZ_RUN_DIRECTORY")
    name=None
    if why and frame is not None and folder:
        try:
            place=Path(folder)/"refused-targets"
            place.mkdir(exist_ok=True)
            if len(list(place.iterdir()))<20:
                name=time.strftime("%H%M%S")+f"-{why.replace(' ','-')}.png"
                frame.crop((0,20,830,382)).save(place/name)
        except OSError:
            name=None
    return why,name


def hover_hostile(point, frame, foe, player, watch, at, prefer_beedrill, *, snap=capture, familiar=False, owns=None):
    if foe.get("hidden"):
        return None, None
    why="tile did not light up"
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
            candidates.extend(familiar_aim())
            candidates.extend(np.rint(np.asarray(color)*.8) for color in familiar_aim())
        highlighted=any(np.abs(rgb-color).max()<=5 for color in candidates)
        if highlighted and painted(frame,*at(foe),watch.floor,familiar):
            if (same_occupant(frame,foe,player,watch,prefer_beedrill,owns)
                    or (not owns or owns(frame)) and under_a_bubble(frame,at(foe))):
                return frame,point
            why="body not found again" if not owns or owns(frame) else "turn not confirmed"
            # One wing pose can hide an otherwise painted occupant. Retry
            # once on the same tile, with fresh ownership and body proof.
            if attempt or not owns or not owns(frame):
                break
            continue
        # A sleeper's bubble grows and drifts. On 2026-12-23 at 13:20:07 it slid over this very pixel of a lit tile.
        other=painted(frame,*at(foe),watch.floor,familiar)
        if not highlighted and other and tuple(other)!=tuple(point):
            point=tuple(other)
            fast_io.hover(*point)
        time.sleep(.025)
    return refused(why,frame)


def proven_drain_loadout(frame,state):
    """Retain the tuned loop only with a verified owner and its exact expected card layout."""
    hud=frame.info.get("hud",{})
    layout=tuple((c.slot,key(c.name),c.cost,c.disabled) for c in loadout(frame))
    return hud.get("playerSpecies")=="Budew" and layout==(
        (0,"attack",5,False),(1,"absorb",3,False),(2,"growth",4,False),(3,"watersport",4,False))


def marked_foes(foes,frame,red):
    """Opponents a status bubble belongs to. It tells the real one from Double Team's copies, also behind a tree."""
    ours,expected=frame.info.get("friends_at",((),1))
    if not play.TABS or not red or len(ours)<expected:
        return {}                          # it could belong to our own partner
    marks={tile for tile in set(status_owners(frame))-{(0,0)}-set(ours) if not friendly_look(frame,tile)}
    if not marks or len(marks)>red:
        return {}
    bodies={(q["du"],q["dv"]):q for q in foes if not q.get("hidden")}
    # A mark over plain ground with nobody to be seen could be our partner, unless the partner is in sight elsewhere.
    if not all(tile in bodies or tile_unseen(frame,tile) for tile in marks) and not all(friendly_look(frame,tile) for tile in ours):
        return {}
    others=sorted((set(bodies)|{tile for q in bodies.values() for tile in q.get("also",())})-marks-{(0,0)}-set(ours))
    return {(u,v):dict(bodies.get((u,v),{}),du=u,dv=v,x=476+32*(u-v),y=240+16*(u+v),marked=True,also=others) for u,v in marks}


def adaptive_foes(foes,frame=None):
    ill=frame.info.get("copy_marks") if frame is not None else None
    if ill:
        # Copies carry status bubbles: see Copies.marks. Those say who is no opponent, or nothing when the real one is ill as well.
        ours=frame.info.get("friends_at",((),1))[0]
        fakes=set(status_owners(frame))-{(0,0)}-set(ours) if ill=="copies" else set()
        found=unmarked_foes([q for q in foes if (q["du"],q["dv"]) not in fakes],frame)
        if not found:
            return unmarked_foes(foes,frame)
        for foe in found.values():
            foe["also"]=sorted((set(foe.get("also",()))|fakes)-set(found))          # nobody can walk there
        return found
    if frame is not None:
        red=len(reds(frame))
        marked=marked_foes(foes,frame,red)
        if marked and len(marked)<red:
            rest=[q for q in foes if (q["du"],q["dv"]) not in marked]
            looks=[set(map(tuple,q.get("sig",()))) for q in marked.values()]
            alike=lambda q:any(len(look&set(map(tuple,q.get("sig",()))))>=4 for look in looks)
            if len(rest)>red-len(marked):
                rest=[q for q in rest if not alike(q)] or rest
            others=unmarked_foes(rest,frame)
            nearest=sorted(others,key=lambda t:abs(t[0])+abs(t[1]))[:red-len(marked)]
            return {**{tile:others[tile] for tile in nearest},**marked}
        if marked:
            return marked
    return unmarked_foes(foes,frame)


def unmarked_foes(foes,frame=None):
    tiles={(foe['du'],foe['dv']):foe for foe in foes
           if not foe.get('hidden') and (foe['du'],foe['dv'])!=(0,0)
           and body_fits(frame,foe)}
    if frame is None:
        return tiles
    party=gauges(frame)
    red=sum(side=='red' for side,_,_ in party)
    if not red:
        return {}
    # Require positive team evidence in a mixed party or when a terrain
    # detector has returned more candidates than there are living opponents.
    if play.TABS or len(party)-red>1 or len(tiles)>red:
        proven={tile:foe for tile,foe in tiles.items() if hostile_appearance(frame,foe,party)}
        missing=red-len(proven)
        if missing>0 and len(party)-red in (1,2):
            # Species without a color table. Fill only the red gauges that
            # nothing accounts for, most distinctive bodies first.
            rest=[(tile,foe) for tile,foe in tiles.items() if tile not in proven and lone_body(frame,foe,party)]
            # Double Team shows more bodies than there are opponents. The nearest ones are worth an attack.
            copies=any(foe.get("crowd") for _,foe in rest)
            rest.sort(key=lambda item:(abs(item[0][0])+abs(item[0][1]) if copies else 0,-item[1].get("n",0)))
            for tile,foe in rest[:missing]:
                foe["lone"]=True
                foe["spare"]=len(rest)>missing         # one of these may be a copy or no opponent at all
                # Asked a second time about those chosen before, the bodies left out then still stand there. On 2026-12-31 at
                # 16:25:06 Parasect walked against one.
                foe["also"]=sorted(set(foe.get("also",()))|{other for other,_ in rest[missing:]})
                proven[tile]=foe
        tiles=proven
        if len(tiles)>red and any(foe.get("crowd") for foe in tiles.values()):
            # All of them have an opponent's colors. One attack shows whether it was a copy, and then the next one is tried.
            tiles={tile:tiles[tile] for tile in sorted(tiles,key=lambda t:abs(t[0])+abs(t[1]))[:red]}
    return tiles if len(tiles)<=red else {}


def local_foes(frame,state):
    found=[]
    for sprite in combat_sprites(frame,state):
        if (cell:=foot_cell(CASTER,sprite)) and cell[:2]!=(0,0):
            found.append(dict(sprite,du=cell[0],dv=cell[1]))
    return adaptive_foes(found,frame)


def recover_hovering_foes(frame,foes):
    if not play.TABS or frame.info.get("hud",{}).get("map") not in ("Bug Bite Forest",*REEF_WATERS):
        return foes
    from battle_roles import nearby_yanma,adjacent_bodies
    roster=gauges(frame)
    wings=nearby_yanma(frame,roster)
    nearby=adjacent_bodies(frame,roster)
    for tile,body in nearby.items():
        if tile not in wings:
            wings[tile]=body
    if not wings:
        return foes
    return [q for q in foes or () if (q["du"],q["dv"]) not in wings]+list(wings.values())


def equipped_targets(watch,frame,state,foes):
    foes=recover_hovering_foes(frame,foes)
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


class CameraRest:
    """Plan only from a view that has stopped sliding.

    The camera glides after every step and turn change. In between, no body
    stands on a tile: the teammate cannot be placed and the wrong battler can
    look centered. A view that is off the grid but still is accepted.
    """
    LIMIT=1.2

    def __init__(self):
        self.previous=self.since=None

    def moving(self,watch,now):
        origin=watch.origin
        if origin is None or not watch.N:
            self.previous=self.since=None
            return False
        coords=watch.tile(*grid_origin(CASTER),*origin)
        still=self.previous is not None and all(abs(a-b)<=1 for a,b in zip(origin,self.previous))
        self.previous=tuple(origin)
        if still or all(abs(v-round(v))<=.12 for v in coords):
            self.since=None
            return False
        self.since=now if self.since is None else self.since
        return now-self.since<self.LIMIT


class TargetRest:
    """Hold the next plan while a hit is still being drawn.

    For about a second after our attack an opponent can be read one tile off.
    A second attack planned from that picture aims at an empty tile. A new
    position counts once it has stayed the same for a moment, so an opponent
    that was really pushed is still followed.
    """
    WINDOW=1.5
    HOLD=.45

    def __init__(self):
        self.cast=self.turn=self.candidate=self.since=None
        self.known=(frozenset(),0)

    def unsettled(self,turn,tiles,reds,now):
        seen=frozenset(tiles),reds
        old,count=self.known
        fell=seen[0]<old and len(old-seen[0])<=count-reds
        if (turn!=self.turn or self.cast is None or not 0<=now-self.cast<self.WINDOW
                or seen[0]==old or fell):
            self.turn,self.known,self.candidate=turn,seen,None
            return False
        if self.candidate!=seen:
            self.candidate,self.since=seen,now
        if now-self.since<self.HOLD:
            return True
        self.known,self.candidate=seen,None
        return False


class OwnLosses:
    """Log when one of our own battlers is defeated, and know which one is confused."""
    DEFEAT=re.compile(r"^(?P<by>.+?) defeated (?!wild\b|boss\b)(?P<who>.+?)[.!]?$",re.I)

    BOSS_DOWN=re.compile(r"^(?P<by>.+?) defeated boss .+$",re.I)
    CONFUSED=re.compile(r"^.+? confused (?P<who>.+?)[.!]?$",re.I)
    CLEAR=re.compile(r"^(?P<who>.+?) broke out of (?:the|its|their) confusion[.!]?$",re.I)

    def __init__(self,record):
        self.record=record
        self.log=self.map=None
        self.confused=set()
        self.fell=self.won=False
        self.down=set()                # who of ours fainted by the game's text. The bars froze on 2026-12-24 from 00:08:01 on.
        self.new=()              # lines of the last look

    @staticmethod
    def side(name):
        name=name.strip().casefold()
        if name.startswith(("wild ","boss ")):
            return None
        return "ally" if name.startswith(("ally ","little rattie")) else "me"

    def read(self,frame):
        hud=frame.info.get("hud",{})
        self.map=self.map or hud.get("map")
        if getattr(frame,"size",None) and victory_banner(frame):
            self.won=True
        self.new=()
        log=hud.get("log")
        if not log:
            return
        self.new=changed_lines(self.log,log) if self.log else ()
        for line in self.new:
            line=str(line).strip()
            if match:=self.CLEAR.match(line):
                self.confused.discard(self.side(match["who"]))
            elif (match:=self.CONFUSED.match(line)) and (side:=self.side(match["who"])):
                self.confused.add(side)
            if match:=self.DEFEAT.match(line):
                who="partner" if match["who"].casefold().startswith("ally ") else "player"
                self.confused.discard("ally" if who=="partner" else "me")
                self.down.add("ally" if who=="partner" else "me")
                if who=="player":
                    self.fell,self.won=True,False
                self.record("own battler fainted",who=who,by=match["by"])
            elif (match:=self.BOSS_DOWN.match(line)) and self.side(match["by"]) and not self.fell:
                self.won=True
        self.log=list(log)

    def alone(self,phase,mode):
        """Whoever fainted leaves the field at once, also when its bar in the picture never empties."""
        if self.down-{mode}:
            phase.friendly_tiles,phase.friendly_count,phase.mate=set(),0,lambda _:None
            phase.last_stand=mode=="ally"

    def result(self,frame):
        """A defeated player wakes at a healer. Winning a quest's boss fight can also lead there, so look for the win first."""
        after=frame.info.get("hud",{}).get("map")
        if self.map and after and after!=self.map:
            if self.won:
                self.record("won and moved",area=self.map,arrived=after)
                return "won"
            self.record("own battler fainted",who="player",area=self.map,returned=after)
            return "fainted"
        return "returned to field"


class TargetBars:
    """Learn which health bar belongs to which opponent from our own hits.

    When an attack lands and exactly one opposing bar drops, the body that was
    struck owns that portrait. Its colors then find the same species on later
    turns, after it moved and on the partner's turn. No species list is used.
    Two of one species look the same, so the wounded one is followed from the
    tile where it was struck. That only orders targets, it never allows a click.
    """
    WINDOW=1.5
    SHARED=4
    REACH=4

    def __init__(self):
        self.bodies={}
        self.board=self.pending=None
        self.rows=[]
        self.assigned={}

    @staticmethod
    def colors(foe):
        return frozenset(tuple(map(int,color)) for color in foe.get("sig",()))

    def struck(self,tile,now):
        tile=tuple(tile) if tile is not None else None
        foe,place=(self.board or {}).get(tile,(None,None))
        colors=self.colors(foe) if foe else ()
        self.pending=(colors,place,now) if len(colors)>=self.SHARED else None

    def _bars(self,reds):
        """Keep each bar's history while rows change width or leave."""
        faces=[face for face,_ in reds]
        rows=list(self.rows)
        while len(rows)>len(reds):
            # The row that left is one whose removal lines up the portraits.
            fits=[i for i in range(len(rows)) if len(rows)-1>len(reds) or
                  [row["face"] for j,row in enumerate(rows) if j!=i]==faces]
            if not fits:
                break
            rows.pop(min(fits,key=lambda i:rows[i]["width"]))
        dropped=[]
        if [row["face"] for row in rows]!=faces:
            rows=[dict(face=face,width=width,tile=None) for face,width in reds]
            self.pending=None
        for row,(_,width) in zip(rows,reds):
            if width<row["width"]:
                dropped.append(row)
            row["width"]=width
        self.rows=rows
        return dropped

    def observe(self,roster,foes,now,place=lambda tile:tile):
        dropped=self._bars([(face.tobytes(),width) for side,face,width in roster if side=="red"])
        if self.pending:
            colors,tile,at=self.pending
            if now-at>self.WINDOW:
                self.pending=None
            elif dropped:
                if len(dropped)==1:
                    self.bodies[dropped[0]["face"]]=colors
                    for row in self.rows:
                        # A twin remembered here was a wrong guess.
                        if row is not dropped[0] and row["tile"]==tile:
                            row["tile"]=None
                    dropped[0]["tile"]=tile
                self.pending=None
        self.board={tuple(tile):(foe,tuple(place(tile))) for tile,foe in foes.items()}
        self._follow()

    def _owner(self,foe):
        colors=self.colors(foe)
        owners=[face for face,known in self.bodies.items() if len(colors & known)>=self.SHARED]
        return owners[0] if len(owners)==1 else None

    def _follow(self):
        """Match struck bars of a repeated species to the nearest such body."""
        self.assigned={}
        for face in {row["face"] for row in self.rows}:
            rows=[row for row in self.rows if row["face"]==face]
            bodies=[tile for tile,(foe,_) in self.board.items() if self._owner(foe)==face]
            if len(rows)==1:
                if len(bodies)==1:
                    self.assigned[bodies[0]]=rows[0]["width"]
                continue
            gap=lambda row,tile:sum(abs(a-b) for a,b in zip(row["tile"],self.board[tile][1]))
            for distance,_,row,tile in sorted(((gap(row,tile),i,row,tile) for i,row in enumerate(rows) if row["tile"]
                                             for tile in bodies),key=lambda item:item[:2]):
                if distance<=self.REACH and tile not in self.assigned and not row.get("seen"):
                    self.assigned[tile]=row["width"]
                    row.update(tile=self.board[tile][1],seen=True)
            unseen=[row for row in rows if not row.pop("seen",False)]
            for tile in bodies:
                if tile not in self.assigned and len({row["width"] for row in unseen})==1:
                    self.assigned[tile]=unseen[0]["width"]

    def remaining(self,tile):
        """Current bar of the opponent on this tile, or None when unproven."""
        return self.assigned.get(tuple(tile))


def patient_confirm(phase,attacked,resight=None):
    """Look twice at an opponent we have just struck before giving up the attack.

    A damage number over the body shifts its recorded center, so the clear
    picture no longer matches it. The second look reads the opponent afresh.
    """
    confirm=phase.confirm
    def check(frame,point,tile):
        result=confirm(frame,point,tile)
        if result is None and attacked is not None and time.monotonic()-attacked<2:
            time.sleep(.3)
            frame=phase.capture()
            if resight is not None:
                resight(frame,tile)
            result=confirm(frame,point,tile)
        return result
    return check


class SteadyOwner:
    """Ignore a one-picture change of the active battler within a turn."""
    HOLD=.3

    def __init__(self):
        self.candidate=self.since=None

    def accept(self,mode,gate,now):
        if mode is None or gate.actor in (None,mode) or gate.ended or gate.inactive is not None:
            self.candidate=None
            return True
        if self.candidate!=mode:
            self.candidate,self.since=mode,now
        return now-self.since>=self.HOLD


def track_allies(watch,frame,actor,positions):
    """Store camera centres in arena coordinates and return relative ally tiles."""
    roster=gauges(frame)
    count=max(0,sum(side=='green' for side,_,_ in roster)-1)
    if not count:
        positions.clear()
    delta=None
    if count==1:
        from battle_roles import visible_main_tile
        h=frame.info.get("hud",{})
        main=h.get("playerPartyIndex")
        delta=h.get("occludedMainTile" if actor=="ally" else "occludedPartnerTile")
        if delta is None and main in (0,1):
            delta=visible_main_tile(frame,roster,main if actor=="ally" else 1-main)
    other="me" if actor=="ally" else "ally"
    # A verified teammate is relative to the current camera. Even when
    # no arena origin can be fitted, use it only on this frame. Never save
    # that offset in the table of absolute positions.
    relative={tuple(delta)} if delta is not None else set()
    if watch.origin is None or not watch.N:
        return relative,count
    coords=watch.tile(*grid_origin(CASTER),*watch.origin)
    tile=tuple(round(value) for value in coords)
    if not all(0<=n<watch.N and abs(n-v)<.25 for n,v in zip(tile,coords)):
        return relative,count
    positions[actor]=tile
    if delta is not None:
        mate=tile[0]+delta[0],tile[1]+delta[1]
        if mate!=tile and all(0<=n<watch.N for n in mate):
            positions[other]=mate
        else:
            positions.pop(other,None)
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


def claim_the_middle(frame,roster,late=False):
    """Take whoever stands in the middle for ours when our clock runs, no partner panel is open and nothing else tells.

    A trainer started in the middle of a fight has seen neither the map nor an earlier fight. On 2026-12-24 at 11:36:01
    Roselia stood in plain sight for nine seconds, and her turn was ended unused. If this is ever wrong, the partner's
    panel says so and the bars are swapped, see wrong_battler.
    late: a partner's panel left open tells nothing, and the turn would be over soon.
    """
    ours=[face for side,face,_ in roster if side=="green"]
    if (len(ours)!=2 or frame.info.get("hud",{}).get("playerPartyIndex") is not None or not play.owns_turn(frame)
            or not frame.info.get("game_window_active",True) or not late and panel_ready(frame)):
        return False
    slot=centered_party_slot(frame,ours)
    return slot is not None and play.tabs_io.claim(ours,slot)


def turn_owner(frame, roster=None, panel=None):
    from game_view import processing
    if processing(frame) or not play.roster(frame):
        return None
    read_panel=panel is None
    if read_panel:
        panel=play.TABS and panel_ready(frame)
    if play.TABS:
        # Planning and dispatch must agree. In particular a countdown with
        # a stale partner panel cannot select the first green slot by default.
        from live_scene import binding
        party=gauges(frame) if roster is None else roster
        if (read_panel and panel and frame.info.get("hud",{}).get("playerPartyIndex") is None
                and sum(side=="green" for side,_,_ in party)==2):
            panel=panel_for(frame)
        role=binding(frame,panel,party)[0]
        if (not role and read_panel and panel is True and play.owns_turn(frame)
                and sum(side=="green" for side,_,_ in party)==2):
            role=binding(frame,panel_for(frame),party)[0]
        return role or None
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


ARROWS={"Right":(1,0),"Up":(0,-1),"Left":(-1,0),"Down":(0,1)}       # what an arrow key does in a fight


def walkable(movement,occupied,hidden=None):
    """Painted tiles that can be walked to in one go.

    The game paints every tile within the number of steps left, also one behind somebody or behind a rock. The way
    around can be longer than that, and the walk then ends somewhere else. A tile that nobody can stand on is not
    painted, so a way leads only over painted tiles. hidden(tile) tells that the paint of a tile cannot be seen: a way
    over it may be open, so the tiles behind it stay, marked as uncertain.

    A detour that takes the very last step is left out as well. On 2026-12-23 at 05:03:30 one of 4 steps around a rock
    used up all 4 and ended a tile short, out of reach of everybody.
    """
    painted={(p['u'],p['v']) for p in movement}
    limit=max((abs(u)+abs(v) for u,v in painted),default=0)
    def reach(may):
        reached,edge={(0,0)},[(0,0)]
        for steps in range(1,limit+1):
            edge=[tile for tile in {(u+du,v+dv) for u,v in edge for du,dv in ((1,0),(-1,0),(0,1),(0,-1))}
                  if tile not in reached and tile not in occupied and may(tile)
                  and (steps<limit or abs(tile[0])+abs(tile[1])==steps)]
            reached.update(edge)
        return reached
    sure=reach(painted.__contains__)
    if hidden is None or painted<=sure:
        return [p for p in movement if (p['u'],p['v']) in sure]
    known={}
    def maybe(tile):
        if tile in painted:
            return True
        if tile not in known:
            known[tile]=bool(hidden(tile))
        return known[tile]
    unsure=reach(maybe)
    for p in movement:
        if (p['u'],p['v']) in unsure-sure:
            p['covered']=True
    return [p for p in movement if (p['u'],p['v']) in unsure]


# Seconds after the click: how long a walk without an answer keeps the turn open, and how long a late answer still counts.
WALK_ANSWER,LATE_WALK=2.2,4


def adaptive_view(watch, foes, record_event, rank, prefer_beedrill=False, snap=None, actor="me"):
    snap=snap or capture
    origin=grid_origin(CASTER)
    doubted=getattr(record_event,"doubted",None)
    for tile,foe in foes.items() if isinstance(doubted,set) else ():
        # The plan has found somebody on the same tile again after an attack there was held back. Holding back the next one
        # as well would cost the turn. The tile must still be lit, and none of ours may stand there.
        if tile in doubted and not foe.get("remembered"):
            foe["trusted"]=True
    at=lambda q:(origin[0]+32*(q['du']-q['dv']),origin[1]+16*(q['du']+q['dv']))
    owning=lambda frame:turn_owner(frame)==actor
    def under_pointer(x,y):
        """The picture while the tree over this tile is see-through, with the paint on the ground behind it."""
        fast_io.hover(x,y)
        time.sleep(.05)
        return snap()
    def points(frame,o):
        tiles=analyse(frame,o,tints=V.tints(watch.floor) if watch.floor is not None else None,strong=STRONG)
        occupied=set(foes)|set(getattr(phase,"friendly_tiles",()))
        plain=getattr(record_event,"plain",0)
        if not tiles['aim'] and not plain and play.TABS and own_tile_lit(frame,o,watch.floor):
            tiles['aim'].append(dict(u=0,v=0,x=o[0],y=o[1],coverage=0.,covered=True))
        if tiles['aim']:
            shown={(p['u'],p['v']) for p in tiles['aim']}
            for u,v in foes:
                x,y=o[0]+32*(u-v),o[1]+16*(u+v)
                if (u,v) in shown:
                    continue
                lit=painted(frame,x,y,watch.floor,familiar=True)
                # Whoever is in sight can still stand on a tile under a tree. With a card open no tree ever became see-through, so
                # looking behind it is no use here: on 2026-12-23 at 16:42 four looks cost a turn and 7 attacks were held back.
                if not lit and not plain and play.TABS and BEHIND.covers(x,y):
                    lit=painted(under_pointer(x,y),x,y,watch.floor,familiar=True)
                if lit:
                    tiles['aim'].append(dict(u=u,v=v,x=x,y=y,coverage=0.,covered=True))
                elif (foes[u,v].get("remembered") or tile_unseen(frame,(u,v))) and not plain and (u,v) in whole_shape(shown) and clear_shot(
                        (0,0),(u,v),(occupied|rocks(frame)|trunks(frame))-{(0,0),(u,v)}) and click_through(
                        frame,(x,y),getattr(record_event,"unheard",()),corner=True):
                    # Nothing of the tile can be seen, so it may well be lit. The other painted tiles show that it is in range.
                    tiles['aim'].append(dict(u=u,v=v,x=x,y=y,coverage=0.,covered=True,inferred=True))
        if type(plain) is int and plain:
            # Planning failed with an error this turn: only the paint itself, and on the second try no walking at all.
            tiles['movement']=[p for p in tiles['movement'] if (p['u'],p['v']) not in occupied] if plain==1 else []
            return tiles
        for p in tiles['movement']:
            if canopy_at(frame,p['x']-4,p['y']-15) or tuple(o)==(480,256) and onix.covers(frame,(p['u'],p['v'])):
                p['covered']=True             # standing there we would be out of sight
        tiles['solid']=rocks(frame)|trunks(frame)
        occupied|=tiles['solid']
        # The game paints occupied tiles as well. On 2026-12-23 at 15:33 a walk onto a Scyther's tile did nothing. Bodies
        # beyond the number of health bars are no targets, but nobody can count on walking there.
        occupied|={other for foe in foes.values() for other in foe.get("also",())}
        blue={(p['u'],p['v']) for p in tiles['movement']}
        # The edge of a crown hides the paint as well. On 2026-12-28 at 23:19:58 and 23:20:04 three tiles in a straight line
        # led past a tree, both of ours counted the way as too long, and two turns were lost.
        tiles['movement']=walkable([p for p in tiles['movement'] if (p['u'],p['v']) not in occupied],occupied,
                                   lambda t:canopy_at(frame,o[0]+32*(t[0]-t[1]),o[1]+16*(t[0]+t[1])) or
                                   tuple(o)==(480,256) and tile_unseen(frame,t))
        tiles['too_far']=blue-occupied-{(p['u'],p['v']) for p in tiles['movement']}      # for the log
        if play.TABS and tuple(o)==(480,256) and glass_trees(frame):
            # A see-through crown shows the paint, but the click goes to the tree. An arrow key still leads there.
            for p in tiles['movement']:
                p['step']=shaded_step(frame,tuple(p.get('step') or (p['x'],p['y'])),(p['x'],p['y']))
            tiles['shaded']={(p['u'],p['v']) for p in tiles['movement'] if p['step'] is None}
            tiles['movement']=[p for p in tiles['movement'] if p['step']]
        return tiles
    def confirm(frame,point,tile):
        foe=foes[tile]
        REFUSAL.clear()
        if (not owning(frame) or tile in getattr(phase,"friendly_tiles",())
                or tuple(point)!=at(foe) or tile!=(foe["du"],foe["dv"])):
            refused("one of ours there" if tile in getattr(phase,"friendly_tiles",()) else
                    "turn not confirmed" if not owning(frame) else "tile moved",frame)
            return None
        mixed=sum(color=='green' for color,_,_ in gauges(frame))>1
        still_there=lambda picture:hostile_appearance(picture,foe) or under_a_bubble(picture,at(foe))
        if mixed and not still_there(frame):
            refused("colors not found",frame)
            return None
        floor_point=painted(frame,*point,watch.floor,familiar=True)
        if not floor_point and play.TABS and BEHIND.covers(*point):
            floor_point=painted(under_pointer(*point),*point,watch.floor,familiar=True)
        def by_highlight():
            if not floor_point and any(
                    p.get("inferred") and (p["u"],p["v"])==tile for p in points(frame,origin)["aim"]):
                spot=click_through(frame,point,getattr(record_event,"unheard",()),corner=True)
                if not spot:
                    refused("nothing of the tile is free of the crown",frame)
                    return None
                fast_io.hover(*spot)
                time.sleep(.05)
                checked=snap()
                if owning(checked) and (not mixed or still_there(checked)):
                    return checked,spot
                refused("changed after the pointer moved" if owning(checked) else "turn not confirmed",checked)
                return None
            if not floor_point:
                refused("tile not highlighted",frame)
                return None
            checked,hot=hover_hostile(floor_point,frame,foe,CASTER,watch,at,prefer_beedrill,
                                      snap=snap,familiar=True,owns=owning)
            if (checked is not None and owning(checked) and
                    (not mixed or still_there(checked)) and
                    sum(side=='green' for side,_,_ in gauges(checked))==
                    sum(side=='green' for side,_,_ in gauges(frame))):
                return checked,hot
            if checked is not None:
                refused("changed after the pointer moved",checked)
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
        # One unclear picture is no answer: at 14:13:55 on 2026-12-24 the walk that opened an attack was dropped without a click,
        # its tile then counted as refused, and the turn ended without an attack. So look again for a moment.
        until=time.monotonic()+.6
        while True:
            current=snap()
            current_tiles=points(current,origin) if owning(current) else None
            marker=current_tiles and next((tile for tile in current_tiles['movement'] if (tile['x'],tile['y'])==point),None)
            why=("not our turn" if current_tiles is None else "another battler" if phase.subject(current)!=phase.subject(before)
                 else "a card is armed" if current_tiles['aim'] else "movement left differs" if phase.mp(current)!=mp
                 else "tile not offered" if marker is None else None)
            if why is None:
                break
            if why=="a card is armed" or time.monotonic()>=until:
                record_event("walk not clicked",actor=actor,point=list(point),mp=mp,reason=why)
                return mp,False
            time.sleep(.05)
        # Out from under a crown only a surely painted tile is clicked. On 2026-12-27 from 03:14:07 the same walk was refused nine
        # times, the whole plan began anew each time, and the turn ran out. Two refusals are enough, or four while there is PP
        # for an attack: go on without walking.
        enough=4 if (phase.pp(current) or 0)>=4 else 2
        refusals=getattr(record_event,"unsafe",None)
        if type(refusals) is int and refusals>=enough:
            record_event("walk not clicked",actor=actor,point=list(point),mp=mp,reason="refused under a crown")
            return mp,False
        phase.checked_step=current
        try:
            phase.click(*marker['step'])           # raises when the click is held back
        except CombatRecheck as why:
            missed=getattr(record_event,"unlit",None)
            if str(why)=="movement-not-legal" and isinstance(missed,Counter):
                # On 2026-12-31 from 16:25:08 the same walk was held back twelve times, and the turn was gone. Twice is enough:
                # this tile is out for the turn, and the plan goes on with the others.
                missed[marker['u'],marker['v']]+=1
                if missed[marker['u'],marker['v']]<2:
                    raise
                record_event("walk not clicked",actor=actor,tile=[marker['u'],marker['v']],point=list(point),mp=mp,
                             reason="its paint was gone twice")
                return mp,False
            if str(why)!="cover-exit-unsafe" or type(refusals) is not int:
                raise
            record_event.unsafe+=1
            if record_event.unsafe<enough:
                raise
            record_event("walk not clicked",actor=actor,point=list(point),mp=mp,reason="refused under a crown")
            return mp,False
        record_event("walk clicked",actor=actor,tile=[marker['u'],marker['v']],point=list(marker['step']),center=list(point),mp=mp)
        return arrived(current,(marker['u'],marker['v']),settle(current,mp))
    def hidden_steps(frame,tiles,mp):
        """{tile under a crown: its key and the clickable tile beside it, None for our own}, for tiles whose paint nobody can see.

        No click reaches these. On 2026-12-29 at 03:33:05 the only tile from which Parasect could have hit anybody was one.
        An arrow key walks one step whatever covers it (tried at 09:07:48 that day), and against a wall it costs nothing."""
        if not play.TABS or not mp or tiles["aim"] or not tiles["movement"]:
            return {}
        occupied=set(foes)|set(getattr(phase,"friendly_tiles",()))|set(tiles.get("solid",()))
        occupied|={other for foe in foes.values() for other in foe.get("also",())}
        open_tiles={(p["u"],p["v"]) for p in tiles["movement"] if not p.get("covered")}
        lit={(p["u"],p["v"]) for p in tiles["movement"]}|set(tiles.get("too_far",()))|{(0,0)}
        found={}
        # A crown lies over the tiles straight above its trunk and right beside those.
        for tile in {(u-a,v-b) for u,v in trunks(frame) for a in range(4) for b in range(4)}-lit-occupied:
            if not 0<abs(tile[0])+abs(tile[1])<=mp or not (tile in tiles.get("shaded",()) or tile_unseen(frame,tile)):
                continue
            ways=[]
            for name,(du,dv) in ARROWS.items():
                near=tile[0]-du,tile[1]-dv
                if near==(0,0):
                    ways.append((0,name,None))
                elif near in open_tiles and abs(near[0])+abs(near[1])<mp:
                    ways.append((abs(near[0])+abs(near[1]),name,near))
            if ways:
                found[tile]=min(ways,key=lambda way:way[:2])[1:]
        return found
    def key_step(before,name,mp):
        """One step with an arrow key. The same checks as before a click on a tile, except for the paint nobody can see."""
        current=snap()
        why=("not our turn" if not owning(current) else "another battler" if phase.subject(current)!=phase.subject(before)
             else "a card is armed" if points(current,origin)["aim"] else "movement left differs" if phase.mp(current)!=mp else None)
        if why:
            record_event("walk not clicked",actor=actor,key=name,mp=mp,reason=why)
            return mp,False
        phase.checked_key=current
        phase.press(name)
        record_event("walk by key",actor=actor,key=name,mp=mp)
        return arrived(current,ARROWS[name],settle(current,mp))
    def arrived(before,way,result):
        """Write down where a walk led, also when nobody is seen there afterwards.

        On 2026-12-31 at 19:32:36 Roselia walked behind an Onix with her last steps. Her old tile stayed known, and Parasect
        used Giga Drain on the new one."""
        if result[1]:
            own=_ally.setdefault("own",PLACES)
            frame=getattr(watch,"walk_end",None)
            start=center_place(before) or own.get(actor)
            place=frame is not None and center_place(frame) or start and (start[0]+way[0],start[1]+way[1])
            if place:
                own[actor]=tuple(place)
                for other in [role for role,tile in own.items() if role!=actor and tile==own[actor]]:
                    own.pop(other)
        return result
    def scene(frame):
        return np.asarray(frame)[42:364:3,90:812:3].astype(np.int16)
    def settle(before,mp):
        initial=previous=scene(before)
        began=last_change=time.monotonic()
        moved=False
        watch.late_walk=watch.walk_end=None
        ours=True
        sampled=time.perf_counter()
        after=mp
        # A walk of three tiles takes longer than 1.15 s. While the picture still moves it is not over: at 08:24:08 on
        # 2026-12-23 the turn was judged from the way, and Growth used the PP of two attacks.
        while time.monotonic()<began+1.15 or time.monotonic()<min(began+3,last_change+.30):
            # The native capture itself often takes longer than a poll.
            # Wait only for the unused portion of the sample interval.
            finish_sample(sampled,.045)
            sampled=time.perf_counter()
            frame=snap()
            owner=turn_owner(frame)
            if owner!=actor:
                # Behind a tree nobody can be matched for a moment. It stays the same turn while the countdown runs.
                if not play.TABS or owner is not None or not play.owns_turn(frame):
                    ours=False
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
        if not moved and ours and mp:
            watch.late_walk=actor,mp,began
        watch.walk_end=frame if moved and ours else None
        return after,moved
    def late_walk(frame):
        """True once a walk that got no answer in time turned out to have worked, after everybody stands still again.

        On 2026-12-31 at 15:26:45 the game took more than 1.15 s to answer. Parasect was already on its way when its next plan
        measured the Scyther from the old tile, then from half way, and the turn ended with all 6 PP one tile from an attack."""
        who,had,clicked=getattr(watch,"late_walk",None) or (None,None,0)
        if who is None:
            return False
        if who!=actor or time.monotonic()-clicked>LATE_WALK:
            watch.late_walk=None
            return False
        left=phase.mp(frame)
        if left is None or left>=had:
            return False
        watch.late_walk=None
        previous,still,until=scene(frame),time.monotonic(),time.monotonic()+1.5
        while time.monotonic()<until and time.monotonic()-still<.30:
            time.sleep(.045)
            now=scene(snap())
            if np.abs(now-previous).mean()>=1:
                still=time.monotonic()
            previous=now
        record_event("walk confirmed late",actor=actor,beforeMP=had,afterMP=left,seconds=round(time.monotonic()-clicked,2))
        return True
    def walk_pending():
        """Whether the last walk may still get its answer. Until then the turn isn't given up."""
        who,_,clicked=getattr(watch,"late_walk",None) or (None,None,0)
        return who==actor and time.monotonic()-clicked<WALK_ANSWER
    def partner_mp(frame):
        movement=points(frame,origin)["movement"]
        return max((abs(p["u"])+abs(p["v"]) for p in movement),default=0)
    def battler(frame):
        party=[(face,width) for side,face,width in gauges(frame) if side=='green']
        main=frame.info.get('hud',{}).get('playerPartyIndex')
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
    def mate(frame):
        """Health of our other battler, or None when there is none."""
        party=[(face,width) for side,face,width in gauges(frame) if side=='green']
        active=battler(frame)
        return next((width/60 for face,width in party if not np.array_equal(face,active[0])),None) if active and len(party)==2 else None
    def subject(frame):
        active=battler(frame)
        return (actor,active[0].tobytes()) if active else None
    def solo(frame):
        return actor=='me' and bool(frame.info.get('hud',{}).get('soloSinceEntry')) and sum(
            side=='green' for side,_,_ in gauges(frame))==1
    def target_kind(tile):
        """What stands there. What nobody recognizes gets the one kind of the roster that nothing else accounts for."""
        kind=own_kind(tile)
        if kind or tile not in foes or len(foes)<2 or any(foe.get("spare") for foe in foes.values()):
            return kind
        names=roster_kinds()
        kind=opponents.left_over(names,[own_kind(other) for other in foes])
        if kind and opponents.suspect_look(kind,foes[tile].get("sig",()),time.monotonic()):
            record_event("opponent colors learned",name=kind,colors=opponents.LOOKS[kind],by="exclusion")
        return kind
    def roster_kinds():
        from battle_roles import portrait_name
        return [opponents.name_of(face) or portrait_name(face) for side,face,_ in gauges(typed_frame()) if side=="red"]
    def own_kind(tile):
        """Portraits have the last word: the only opponent left on 2026-12-23 was Normal at 23:44:39 and Water at 23:44:45."""
        names=roster_kinds()
        kinds={key(name):name for name in names if name}
        if not names or None in names:
            return body_kind(tile)
        if len(kinds)==1:
            return next(iter(kinds.values()))
        kind=body_kind(tile)
        alias={'wild_rattata':'rattata','meadow_gold':'sentret','meadow_brown':'zigzagoon'}.get(kind,kind)
        return kind if kind and key(alias) in kinds else None
    def body_kind(tile):
        foe=foes.get(tile)
        if foe is None:                        # a tile from the picture before this one: 2026-12-24 12:32:16
            return None
        if foe.get('kind'):
            return foe['kind']
        if foe.get("near_species"):
            return foe["near_species"]
        if foe.get("hover_species"):
            return foe["hover_species"]
        if foe.get("pass_species"):
            return foe["pass_species"]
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
            marked=opponents.by_marks(signature,roster_kinds())
            if marked:
                return marked
            if learned:=opponents.by_look(signature):
                return learned
        species=uniform_kind()
        if species:
            return species
        if len(foes)==1 and len(reds(typed_frame()))==1:
            only=[face for side,face,_ in gauges(typed_frame()) if side=="red"]
            if only and (name:=opponents.name_of(only[0])):
                if opponents.learn_look(name,foe.get("sig",())):
                    record_event("opponent colors learned",name=name,colors=opponents.LOOKS[name])
                return name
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
    health_by_kind={}
    def bind_targets(frame):
        # Only rank from the same observation as the actor. Acquiring a
        # second frame here both costs a round trip and can mix two boards.
        nonlocal target_frame,roster_checked,roster_kind
        target_frame=frame
        roster_checked=False
        roster_kind=None
        typed.clear()
        health_by_kind.clear()
        if len(foes)>1:
            from battle_roles import portrait_name, sprite_palette
            evidence=[]
            for side,face,width in gauges(frame):
                if side!="red":
                    continue
                name=opponents.name_of(face) or portrait_name(face)
                if name:
                    health_by_kind.setdefault(key(name),[]).append(width)
                    evidence.append((name,set(map(tuple,sprite_palette(face)))))
            for tile,foe in foes.items():
                if foe.get("kind") or foe.get("pass_species"):
                    continue
                sig=set(map(tuple,foe.get("sig",())))
                scores=sorted({(len(sig&palette),name) for name,palette in evidence},reverse=True)
                if scores and scores[0][0]>=3 and (len(scores)==1 or scores[0][0]>scores[1][0]):
                    typed[tile]=scores[0][1]
    def known_target_type(tile):
        if tile not in typed:
            typed[tile]=target_kind(tile)
        return typed[tile]
    def target_bar(tile):
        values=health_by_kind.get(key(known_target_type(tile) or ""),())
        return values[0] if len(values)==1 else None
    def sheltered(frame,tiles):
        if not play.TABS or not trunks(frame):
            return set()
        spots={(u,v):(origin[0]+32*(u-v),origin[1]+16*(u+v)) for u,v in tiles}
        return {tile for tile,spot in spots.items() if tile_unseen(frame,tile)
                and not click_through(frame,spot,getattr(record_event,"unheard",()),corner=True)}
    def strike(x,y):
        # The last check reads tiles under trees with the pointer on them. On 2026-12-23 at 12:56:37 it still lay there, the
        # host refused the attack and the client stopped. So the pointer goes to the target and clicks in one request.
        fast_io.click(x,y)
    def tap(x,y):
        # A move on ourselves. The checks before it know only the middle of the tile.
        if play.TABS and (x,y)==tuple(grid_origin(CASTER)):
            x,y=around_a_crown(fast_io._raw_snap(),(x,y))
        fast_io.click(x,y)
    phase=SimpleNamespace(actor=actor,own=owning,pp=lambda f:turn_pp(f.info.get('hud',{}).get('pp'),level_badge.pp_value(f)),
        mp=lambda f:turn_pp(f.info.get('hud',{}).get('mp'),level_badge.mp_value(f)),
        health=health,mate=mate,subject=subject,solo=solo,
        footprint=points,capture=snap,
        click=tap,click_here=strike,confirm=confirm,reds=reds,mate_health=mate_health,ended=field_is_clear,
        log=lambda f:f.info.get('hud',{}).get('log',[]),rank=lambda tile:rank(foes[tile]),
        target_kind=known_target_type,bind_targets=bind_targets,target_bar=target_bar,sheltered=sheltered,afflicted=lambda f:status_owners(f) if play.TABS and f is not None else {},
        roster_kinds=roster_kinds,maybe_copy=lambda tile:bool(foes.get(tile,{}).get("spare") and not foes[tile].get("marked")),keep_refusal=keep_refusal,
        record=lambda event,/,**details:record_event(event,**{'actor':actor,**details}),settle=settle,step=step,late_walk=late_walk,walk_pending=walk_pending,
        hidden_steps=hidden_steps,key_step=key_step,press=lambda name:fast_io.move(name,.12))
    if play.TABS:
        # Re-clicking a card can leave BYOND's target overlay armed. The
        # live client clears selection when the player right-clicks their tile.
        def close_card(card):
            frame=daylight(fast_io._raw_snap())
            own_lit=any((t["u"],t["v"])==(0,0) for t in points(frame,grid_origin(CASTER))["aim"])
            spot=BEHIND.free_point(frame,lambda x,y:painted(frame,x,y,watch.floor,familiar=True),own_lit)
            record_event("closed a card",point=spot)
            play.tabs_io.right_click(*spot)
        phase.cancel_card=close_card
        def cast_here(card):
            frame=daylight(fast_io._raw_snap())
            if {(t["u"],t["v"]) for t in points(frame,grid_origin(CASTER))["aim"]}!={(0,0)}:
                raise CombatRecheck("own tile no longer lit alone")
            spot=own_spot(frame)
            if spot is None:
                raise CombatRecheck("own tile covered by a crown")
            play.tabs_io.right_click(*spot)
            return spot
        def own_spot(frame):
            """On 2026-12-23 at 20:37:49 and 20:38:13 the edge of a crown lay over (480,256), and the tree took Stun Spore's click."""
            return click_through(frame,grid_origin(CASTER),getattr(record_event,"unheard",()))
        phase.cast_here,phase.own_spot=cast_here,own_spot
    if actor=="ally":
        observed_frame=panel=None
        indicators={}
        def panel_at(frame):
            nonlocal observed_frame,panel,indicators
            if frame is not observed_frame:
                panel=panel_for(frame)
                indicators=partner_hud(panel)
                observed_frame=frame
            return panel
        def indicator(frame,name):
            panel_at(frame)
            return indicators.get(name)
        def movement_balance(frame):
            value=indicator(frame,'mp')
            if not value:
                return value if value is not None else partner_mp(frame)
            return PARTNER_BALANCE.steps(value,lambda:partner_mp(frame))
        phase.pp=lambda f:indicator(f,'pp')
        phase.mp=movement_balance
        phase.caster=lambda f:indicator(f,'name')
        phase.subject=lambda f:('ally', key(name)) if (name:=phase.caster(f)) else subject(f)
        def centered_partner(frame):
            roster=[face for side,face,_ in gauges(frame) if side=='green']
            main=frame.info.get('hud',{}).get('playerPartyIndex')
            active=centered_party_slot(frame,roster) if len(roster)>1 else None
            if active is None:
                # A crown over our own battler, or the partner alone after the player's fell. The camera rests on whoever acts, so
                # whose turn it is says who stands in the middle. Without it no walk was ever planned: on 2026-12-31 at 17:47:52
                # Parasect, one step short, opened its cards three times under a crown and passed with all its PP.
                return turn_owner(frame)=="ally"
            return active is not None and (active!=main if main is not None
                    else frame.info.get("hud",{}).get("turnRole")=="ally")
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
    foes = (watch.look(frame,CASTER) if watch.scenery else
            [dict(foe,rare=True) for foe in rare_look.look(watch,frame,CASTER) or ()])
    visible = equipped_targets(watch,frame,play.state(frame,read_level=False),foes)
    if not visible:
        if pp not in action.empty_rechecks and reds(frame):
            action.empty_rechecks.add(pp)
            record_event("rechecking obscured targets before pass",pp=pp)
            return True
        return False
    audit = adaptive_view(watch,visible,record_event,lambda foe:abs(foe['du'])+abs(foe['dv']),
                          snap=phase.capture,actor=phase.actor)
    # Look for the teammate again. The plan may have started while the camera
    # was still moving, when nobody could be placed.
    seen,count=track_allies(watch,frame,phase.actor,_ally.setdefault("own",PLACES))
    planned=getattr(phase,'friendly_tiles',set())
    audit.friendly_tiles=seen if len(seen)>=len(planned) else planned
    audit.friendly_count=max(count,getattr(phase,'friendly_count',0))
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
    retry.personal_turn=action.personal_turn
    retry.poison_turn,retry.poisoned=action.poison_turn,action.poisoned.copy()
    retry.poison_log,retry.toxic_open=action.poison_log,action.toxic_open
    # Opening a card again shows the same tiles unless we or an opponent moved.
    retry.failed|=action.out_of_reach(action.turn,getattr(phase,"mp",lambda _:None)(frame),visible)
    acted = retry.act(frame,action.turn,visible,audit)
    if not acted and retry.end_reason not in PASS_REASONS:
        # An unresolved owner never authorizes End Turn. The caller checks the owner again before the click, so a second
        # opinion that stays undecided only ends this check. On 2026-12-24 at 07:57:12 it was asked for 15 seconds.
        action.unsettled_checks[pp]=action.unsettled_checks.get(pp,0)+1
        if action.unsettled_checks[pp]<3:
            return True
        record_event("the last check stayed undecided",pp=pp,reason=retry.end_reason)
    action.end_retry_pp.add(pp)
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
    return acted


def finish_turn_frame(action,phase,watch,record_event):
    """Only pass from an owned, clear view after the final legal attack check."""
    if action.end_reason not in PASS_REASONS:
        return None
    frame=phase.capture()
    if not action.ready_to_end(frame,phase):
        return None
    if (action.end_reason in INTENTIONAL_HOLDS or
            (action.end_reason=="insufficient PP for an equipped attack" and phase.pp(frame)==0)):
        return frame
    if getattr(action,"under_crown",{}).get((action.turn,phase.mp(frame)),0)>=2:
        # Two looks with fresh pictures agree that a crown takes every click on it. A second opinion can't change that: on
        # 2026-12-26 at 19:27:47 it was asked for three more times, and Roselia's turn took ten seconds.
        return frame
    if getattr(phase,'walk_pending',lambda:False)() is True:
        return None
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


def affordable(action,phase,frame):
    """Whether the PP left pay for any equipped card. Unknown PP or cards count as yes."""
    pp=phase.pp(frame)
    costs=[card.cost for card in action.equipped if card.cost and not card.disabled]
    return pp is None or not costs or pp>=min(costs)


def attack_posts(action,foes,cover):
    """Free tiles from which an equipped attack reaches one of these opponents."""
    from adaptive_combat import ring
    shapes=[offsets for card in action.equipped if damage_card(card) and not card.disabled
            and (offsets:=action.approach_offsets(card))] or [ring(2)]
    return {post for shape in shapes for u,v in shape for foe in foes
            if (post:=(foe[0]-u,foe[1]-v)) not in cover and clear_shot(post,foe,cover)}


def escape_tile(paint,mp,friends=(),foes=(),posts=()):
    """Exit tree cover using the interior of a legal, unobstructed blue tile."""
    if paint["aim"] or not mp or mp<1:
        return None
    choices=[]
    for t in paint["movement"]:
        u,v=t["u"],t["v"]
        if not 0<abs(u)+abs(v)<=min(3,mp) or (u,v) in friends:
            continue
        if t["coverage"]<.8 or tuple(t["step"])!=(t["x"],t["y"]):
            continue
        # Move clear of the tree, favor a fully visible tile near our other unit.
        gap=min((abs(u-x)+abs(v-y) for x,y in friends),default=0)
        # Take as few steps as it needs and never lead away from the opponents: at 08:05:54 and 08:20:10 on 2026-12-23 all
        # three steps went into leaving cover, once away from everybody, and the attack was lost.
        near=min((abs(u-x)+abs(v-y) for x,y in foes),default=0)
        now=min((abs(x)+abs(y) for x,y in foes),default=0)
        # The steps are needed for the attack too. On 2026-12-23 at 12:32:50 and 12:56:58 leaving cover came first.
        toward=((u,v) not in posts,abs(u)+abs(v)+min(abs(u-x)+abs(v-y) for x,y in posts)) if posts else (near>now,0)
        choices.append(((*toward,abs(u)+abs(v),near,gap,t["y"]>=256,abs(abs(u)+abs(v)-2),-t["coverage"],u,v),t))
    return min(choices,key=lambda pair:pair[0])[1] if choices else None


def escape_cover(frame,watch,action,turn,emit,actor="ally"):
    phase=adaptive_view(watch,{},emit,lambda _:0,actor=actor)
    phase.cover_move=True
    checked=phase.boundary.plan(action,frame,phase,turn,{})
    title="partner" if actor=="ally" else "main"
    if checked is None or checked.info.get("hud",{}).get("identityEvidence")!="occluded "+title:
        return
    mp=phase.mp(checked)
    other=checked.info["hud"].get("occludedMainTile" if actor=="ally" else "occludedPartnerTile")
    if other is None:
        return
    here=_ally.get("own",{}).get(actor)
    began=getattr(emit,"began",0)
    began=began if isinstance(began,(int,float)) else 0
    tracked=list(_ally.get("foes",{}).values()) if here else []
    # Where they stood before their own last turn says little. On 2026-12-23 at 11:20:05 she left cover away from the only
    # opponent, who was in sight.
    seen=(watch.look(checked,CASTER) if watch.scenery else rare_look.look(watch,checked,CASTER)) or ()
    foes={spot for q in seen if (spot:=(round(q["du"]),round(q["dv"]))) not in ((0,0),tuple(other))}
    foes|={(q["tile"][0]-here[0],q["tile"][1]-here[1]) for q in tracked if not foes or q["seen"]>=began>0}
    # Discard pre-cover positions. The escape uses only the newly observed
    # visible teammate, then the normal loop will measure both positions.
    _ally.setdefault("own",PLACES).clear()
    _ally.pop("partnerFace",None)
    phase.friendly_tiles,phase.friendly_count={tuple(other)},1
    paint=phase.footprint(checked,grid_origin(CASTER))
    posts=attack_posts(action,foes,phase.friendly_tiles|foes|set(paint.get("solid",()))) if foes else ()
    tile=escape_tile(paint,mp,phase.friendly_tiles,foes,posts)
    if tile:
        after,moved=phase.step(checked,(tile["x"],tile["y"]),mp)
        emit(title+" exit from cover",tile=(tile["u"],tile["v"]),beforeMP=mp,afterMP=after,confirmed=moved)


class Unanswered:
    """Notices that the game did not take the click that ended our turn.

    On 2026-12-31 at 16:38:26 Parasect slept, the click came a second after its card had been refused, and the countdown ran on
    for 17 seconds. The same at 14:28:37 and 16:39:01. A turn that did end leaves at least a moment without our countdown before
    the next one, also when that is ours again. After such a moment nothing is clicked any more."""
    WAIT,TRIES=2.,2

    def __init__(self):
        self.turn=self.since=None
        self.tries=0

    def due(self,turn,same,now):
        """turn: the one we ended. same: its battler is still the one to act and the countdown runs, None: not to be told."""
        if turn!=self.turn:
            self.turn,self.since,self.tries=turn,now,0
        if same is False:
            self.since=None
        return bool(same) and self.since is not None and self.tries<self.TRIES and now-self.since>=self.WAIT

    def clicked(self,now):
        self.since=now
        self.tries+=1


def end_again(unanswered,turn,actor,frame,owner,now,record_event):
    """End a turn once more that the game has not ended. The last look before the click is a fresh one."""
    def still(picture,who):
        if not play.owns_turn(picture):
            return False
        return None if who is None else who==actor
    if not unanswered.due(turn,still(frame,owner),now):
        return False
    latest=capture()
    if not still(latest,turn_owner(latest)):
        return False
    fast_io.click(480,525)
    unanswered.clicked(time.monotonic())
    record_event("ended the turn once more",who=actor,n=turn,attempt=unanswered.tries)
    return True


class Copies:
    """After Double Team, bodies an attack went through without any effect. They look exactly like the real one."""
    MARK=re.compile(r"^\s*(?:wild|boss)\b.*\bused double team\b",re.I)
    ANSWER=re.compile(r"effective|affect|dodged|avoided|missed|critical|sapped|lowered|raised|asleep|poison|paraly|confus|burn|flinch",re.I)

    def __init__(self):
        self.doubled=False
        self.ill=set()                       # who the log says has a status: "copy", "real"
        self.tested=[]                       # attacks whose effect is still to be read
        self.empty={}                        # tiles: the log, and where bodies stood, when that was known

    ILL=re.compile(r"\b(?:paraly[sz]ed|poisoned|burned|froze|confused|puts)\s+(doubleteam|wild|boss)\b",re.I)
    ILL_SELF=re.compile(r"^\s*(?:wild|boss)\b.*\b(?:affected by|hurt by|fell asleep|fast asleep|confused themsel)",re.I)

    def marks(self,lines):
        """What a status bubble says after Double Team: None, it is over a real one; "copies"; or "unsure".

        Copies fall ill as well, and the log calls them DoubleTeam. On 2026-12-31 at 16:24:51 Stun Spore paralyzed two of them.
        Their bubbles were taken for the real Scyther's, two attacks went to them, and the real one stood unlisted beside
        Parasect for a whole turn."""
        for line in lines:
            if hit:=self.ILL.search(line):
                self.ill.add("copy" if hit[1].lower()=="doubleteam" else "real")
            elif self.ILL_SELF.search(line):
                self.ill.add("real")
        return None if "copy" not in self.ill else "unsure" if "real" in self.ill else "copies"

    def observe(self,lines,bodies=None):
        """bodies: the tiles of everybody in sight. While nobody has moved, an empty tile stays empty."""
        lines=list(lines)
        self.doubled=self.doubled or any(self.MARK.search(line) for line in lines)
        self.empty={tile:(log,stood) for tile,(log,stood) in self.empty.items()
                    if not acted_since(log,lines) or bodies is not None and stood==frozenset(bodies)
                    and not any(self.MARK.search(line) for line in changed_lines(log,lines))}

    def attacked(self,tile,move,bars,lines,now):
        self.tested.append((tuple(tile),move,list(bars),list(lines),now))

    def judge(self,bars,lines,now,emit,hit=False,bodies=None):
        due=[t for t in self.tested if now-t[4]>=1.2]
        self.tested=[t for t in self.tested if now-t[4]<1.2]
        for tile,move,before,old,_ in due:
            if hit:
                emit("damage number beside the target",tile=list(tile),move=move)
                continue
            fresh=changed_lines(old,list(lines))
            # The log writes "LeechLife". On 2026-12-31 at 13:59:38 it went to an empty tile, and again in the next turn.
            name=re.compile(r"\bused "+r"\s*".join(map(re.escape,re.sub(r"\s","",move)))+r"\b",re.I)
            used=next((i for i,line in enumerate(fresh) if name.search(line)),None)
            if not self.doubled or used is None or len(bars)!=len(before) or sum(bars)<sum(before):
                continue
            answer=fresh[used+1:]
            answer=answer[:next((i for i,line in enumerate(answer) if re.search(r"\bused\b",line,re.I)),len(answer))]
            if any(self.ANSWER.search(line) for line in answer):
                continue
            # An opponent has acted since: whoever stands there now may be another one.
            if acted_since(old,list(lines)) and (bodies is None or tile in bodies):
                continue
            self.empty[tile]=list(lines),frozenset(bodies or ())
            emit("attack went through a copy",tile=list(tile),move=move)

    def without(self,foes,spot):
        """The others, or everybody when nobody else is left: an attack is worth more than none."""
        if not self.doubled:
            return foes
        return [q for q in foes if q.get("marked") or q.get("hidden") or spot(q) not in self.empty] or foes


def off_the_trunks(frame,foes):
    """Nobody stands on a tree's own tile. On 2026-12-26 at 19:27:10 the trunk of an open tree was read as the missing
    opponent, three cards were opened for it, and the turn ran out. In 130 recorded pictures nobody stood on one."""
    if not play.TABS or not foes:
        return foes
    taken=trunks(frame)
    return [foe for foe in foes if (foe["du"],foe["dv"]) not in taken]


def note_found(frame,seen,targets,memory,here,living,emit,size=None):
    """Enter opponents seen behind an open tree at once. True when nobody is missing any more."""
    tracked=memory["foes"]
    for tile,foe in seen.items():
        place=here[0]+tile[0],here[1]+tile[1]
        if size and not all(0<=n<size for n in place):
            continue                 # a half open crown over the border was taken for a Chansey on 2026-12-31 at 04:11:35
        if tile in targets or any(v["tile"]==place and v["seen"]>=emit.began for v in tracked.values()):
            continue
        # It is one of those we lost sight of, or a new one.
        lost=[k for k,v in tracked.items() if (v["tile"][0]-here[0],v["tile"][1]-here[1]) not in {**targets,**seen}]
        same=next((k for k,v in tracked.items() if v["tile"]==place),None)
        if same is None and len(tracked)>=living and lost:
            same=min(lost,key=lambda k:sum(abs(a-b) for a,b in zip(tracked[k]["tile"],place)))
        if same is None:
            same=memory["nid"]=memory.get("nid",0)+1
        tracked[same]=dict(tile=place,seen=time.monotonic(),foe=foe,log=tuple(frame.info.get("hud",{}).get("log",())))
        emit("found behind a tree",id=same,tile=list(place))
    return len(set(targets)|{t for t in seen if not size or all(0<=a+b<size for a,b in zip(here,t))})>=living


def acted_since(old,new):
    """Whether an opponent made a move after these lines were read. Without lines nobody knows."""
    return old is None or not old or any(re.match(r"^\s*(?:wild|boss)\b.*\bused\b",line,re.I) for line in changed_lines(list(old),list(new)))


def remembered_foes(frame,targets,tracked,used,emit,key,here,living):
    """Opponents a look behind the trees has found this turn, and that a tree covers again.

    They don't move while it is our turn, and after a walk no tree opens any more. On 2026-12-23 at 12:24:53 and 12:31:15
    both of ours stood exactly in range of such a tile and passed.
    One of our two turns often follows the other directly. Then they still stand where the first one saw them: at 19:07:55
    the client looked behind five trees twice instead of trying that tile. The check before the click stays the same.
    """
    log=frame.info.get("hud",{}).get("log",())
    spots=[(entry["seen"],entry["tile"],entry.get("foe") or {}) for k,entry in tracked.items()
           if k not in used and (entry["seen"]>=emit.began or not acted_since(entry.get("log"),log))]
    guess=emit.guess if emit.guess and emit.guess[0]==key else None
    if guess and (guess[2:] or not spots and not targets):
        # Whoever refused us the step can be one more than there are opponents, after Double Team.
        spots=[(0,guess[1],dict(bumped=True) if guess[2:] else {})]+(spots if guess[2:] else [])
    out={}
    for _,place,foe in sorted(spots,key=lambda s:-s[0]):
        tile=place[0]-here[0],place[1]-here[1]
        if tile==(0,0) or tile in targets or len(targets)+len(out)>=living and not foe.get("bumped"):
            continue
        known={k:foe[k] for k in ("sig","n","near_species","hover_species","pass_species") if k in foe}
        if foe.get("kind"):
            known["hover_species"]=foe["kind"]
        entry=dict(known,du=tile[0],dv=tile[1],x=476+32*(tile[0]-tile[1]),y=240+16*(tile[0]+tile[1]),remembered=True)
        plain=None
        if foe.get("sig") and all(k in foe for k in ("du","dv","x","y")):
            u,v=tile[0]-foe["du"],tile[1]-foe["dv"]                    # the same body, seen from here
            plain=dict(foe,du=tile[0],dv=tile[1],x=foe["x"]+32*(u-v),y=foe["y"]+16*(u+v))
        if plain and hostile_appearance(frame,plain):
            entry=plain                    # in plain sight: its colors have to be there again before the click
        elif foe.get("bumped"):
            entry["bumped"]=True
        elif not covers_body(frame,tile):
            continue
        out[tile]=entry
    return out


def strike_refused(action,frame,phase,spot,turn,emit,mode,tiles=None):
    """Aim at a tile the game offered for a step and then refused, once in a turn. Somebody stands there.

    On 2026-12-24 at 07:57:12 it was one of four Scythers after Double Team, diagonally beside Parasect. Both opponents
    were matched to bodies elsewhere and out of reach, and the turn ran out with 6 PP left."""
    if emit.guess or not phase.own(frame) or not phase.pp(frame) or not affordable(action,phase,frame):
        return False
    pp=action.available_pp(frame,phase)
    shapes=[action.approach_offsets(card) or {(1,0),(-1,0),(0,1),(0,-1)} for card in action.equipped
            if damage_card(card) and not card.disabled and (pp is None or card.cost is None or card.cost<=pp)
            and action.unavailable_turn.get(card.slot)!=turn]
    if not action.equipped:
        shapes=[{(1,0),(-1,0),(0,1),(0,-1)}]          # the cards are not read yet, and every attack reaches the next tile
    friends=set(getattr(phase,"friendly_tiles",()))|{(0,0)}
    reach=sorted((abs(tile[0])+abs(tile[1]),tile) for tile in set(action.blocked if tiles is None else tiles)-friends
                 if any(tile in shape for shape in shapes))
    if not reach:
        return False
    tile=reach[0][1]
    place=spot(dict(du=tile[0],dv=tile[1]))
    emit.guess=(turn,mode),place,True
    emit("trying the tile that could not be entered",tile=tile,arena=place)
    return True


def seek_hidden(action,frame,phase,foes,spot,size,turn,emit,mode=None):
    """Nobody is in sight and a bar shows that an opponent lives: walk to where a tree can hide one.

    On 2026-12-23 at 11:56 and 11:58 both of ours passed with all their steps left. The opponent had stood behind a tree
    since the fight began. Works for any opponent, because it asks only which tiles cannot be seen.
    """
    mp=phase.mp(frame)
    if action.end_reason!=NO_VISIBLE_TARGET or not phase.own(frame):
        return False
    tiles=phase.footprint(frame,grid_origin(CASTER))
    if tiles["aim"]:
        return False
    friends=set(getattr(phase,"friendly_tiles",()))|{(0,0)}
    inside=lambda tile:all(0<=n<size for n in spot(dict(du=tile[0],dv=tile[1])))
    covered={tile for tile in out_of_sight(frame) if inside(tile)}-friends-set(tiles.get("solid",()))
    clickable=lambda tile:click_through(frame,(480+32*(tile[0]-tile[1]),256+16*(tile[0]+tile[1])),
                                        getattr(emit,"unheard",()))
    seen=[(q["du"],q["dv"]) for q in foes if q.get("hidden") and inside((q["du"],q["dv"])) and (q["du"],q["dv"]) not in friends]
    away=lambda a,b=(0,0):abs(a[0]-b[0])+abs(a[1]-b[1])
    def order(tile):
        # Close to where one was last seen. Before their first turn all stand on their own side of the arena.
        side=spot(dict(du=tile[0],dv=tile[1]))
        return (min((away(tile,last) for last in seen),default=0),
                not seen and turn<=2 and not (side[0]>=1 and 1<=side[1]<=3),away(tile))
    # Where an attack on a guess hit nobody, nobody stands. A body that is really seen there is attacked without a guess.
    empty=getattr(emit,"disproved",None)
    empty=empty if isinstance(empty,set) else ()
    covered={tile for tile in covered if spot(dict(du=tile[0],dv=tile[1])) not in empty}
    places=sorted(covered,key=order) or sorted(seen,key=away)
    if not places:
        return False
    shapes=[offsets for card in action.equipped if damage_card(card) and not card.disabled
            and (offsets:=action.approach_offsets(card))] or [{(1,0),(-1,0),(0,1),(0,-1)}]
    phase.target_bar=lambda tile:None              # nobody is known to stand there
    before=set(action.blocked)
    walked=mp and action.walk_to_range(frame,phase,tiles,{places[0]},shapes)
    # The game offered this step and then refused it. On 2026-12-24 at 07:21:42 the missing Pachirisu stood on that very tile.
    if strike_refused(action,frame,phase,spot,turn,emit,mode,action.blocked-before):
        return True
    if not walked:
        # The PP would be lost with the turn, so try the place itself when a move reaches it.
        near=next((tile for tile in places if tile in covered and any(tile in shape for shape in shapes)
                   and clickable(tile)),None)
        if near is None or emit.guess or not phase.pp(frame) or not affordable(action,phase,frame):
            return False
        place=spot(dict(du=near[0],dv=near[1]))
        emit.guess=(turn,mode),place
        emit.guess_tile=near
        emit("trying the tile a tree covers",tile=near,arena=place)
        return True
    emit("walked toward a hidden opponent",place=places[0],others=places[1:4],lastSeen=seen,beforeMP=mp)
    return True


def split_twins(action,phase,turn,seen,record_event):
    # A partner with no PP sometimes remains immediately beside an identical
    # wild unit for the entire fight. Use one verified blue step to restore a
    # clear line to the enemy. No speculative casts or movement on red paint.
    if (phase.actor!="ally" or getattr(action,"last_split",None)==turn or
            action.end_reason!="insufficient PP for an equipped attack" or len(seen)!=1):
        return False
    enemy=next(iter(seen))
    if sum(map(abs,enemy))!=1:
        return False
    frame=phase.capture()
    if not phase.own(frame) or phase.pp(frame)!=0:
        return False
    from battle_roles import matches
    party=gauges(frame)
    green=[f for side,f,_ in party if side=="green"]
    red=[f for side,f,_ in party if side=="red"]
    main=frame.info.get("hud",{}).get("playerPartyIndex")
    if not (len(green)==2 and main in (0,1) and len(red)==1 and
            matches(green[1-main],red[0]) and not matches(green[main],red[0])
            and hostile_appearance(frame,seen[enemy],party)):
        return False
    mp=phase.mp(frame)
    if not mp:return False
    floor=phase.footprint(frame,grid_origin(CASTER))
    if floor["aim"]:return False
    def gap(t,p):
        return abs(t["u"]-p[0])+abs(t["v"]-p[1])
    choices=[t for t in floor["movement"] if t["coverage"]>=.90 and 0<gap(t,(0,0))<=min(2,mp)
             and gap(t,enemy)>=3 and (t["u"],t["v"]) not in phase.friendly_tiles]
    if not choices:return False
    best=min(choices,key=lambda t:(min((gap(t,f) for f in phase.friendly_tiles),default=0),-t["coverage"]))
    action.last_split=turn
    after,moved=phase.step(frame,(best["x"],best["y"]),mp)
    record_event("partner spacing",tile=(best["u"],best["v"]),beforeMP=mp,afterMP=after,confirmed=moved)
    return moved


def turn_banner(frame):
    """Whether the TURN START banner lies across the arena. It covers everyone standing beneath it."""
    strip=np.asarray(frame)[168:200,380:640,:3]
    return bool((strip.min(axis=2)>=225).mean()>=.12)


def walk_can_wait(frame,phase,targets,mp,spent):
    """Whether the TURN START banner still hides part of the arena while only a walk could open an attack.

    On 2026-12-30 at 11:01:36 a large rock lay under it. Roselia walked three tiles to shoot past it, and the turn was lost.
    spent: seconds since the turn began. The banner is gone after two."""
    return bool(mp and targets and spent<3 and turn_banner(frame) and not within_reach(frame,phase,targets))


def clear_of_banner(frame,foes):
    """Without the bodies the TURN START banner touches. A look a moment later shows who really stands there.

    On 2026-12-23 at 21:27:08 its left end counted as an opponent, at 21:19:43 the top of a rock that it cut in two. Roselia
    walked toward the first one and lost her attack.
    """
    if not foes or not turn_banner(frame):
        return foes
    return [q for q in foes if not (316<=q["x"]<=700 and 136<=q["y"]<=210)]


# What a mistake in our own code raises. The window, the connection and a person taking over raise other kinds.
PLAN_ERRORS=(RecursionError,ArithmeticError,AssertionError,AttributeError,LookupError,TypeError,ValueError)


class SightLost(RuntimeError):
    """A whole fight passed without anybody to attack being recognized. Going on would only repeat it."""


class EncounterBoundary:
    """Detect a new opposing team even when the field frame went by unseen."""
    def __init__(self,emit):
        self.emit=emit
        self.cleared=False
        self.engaged=False
        self.empty=self.walks=0
        self.unheard=[]         # points where a click did nothing since the last walk
        self.disproved=set()    # arena tiles where an attack on a guess hit nobody in this fight
        self.doubted=set()      # tiles whose opponent this turn was seen, but not recognized again before the click
        self.attacked=self.struck=self.cleared_at=self.headed=self._denials=None

    def __call__(self,event,/,**data):
        if event=="equipped move targeted":
            self.attacked=time.monotonic()
            self.aimed=data.get("tile")
            self.struck=data.get("tile")
            # A status move tells later or never whether it worked.
            if self.struck and not data.get("around"):
                WOUND.struck(self.struck)
            self.struck_with=None if data.get("around") or status_move(data.get("move")) else data.get("move")
        if (event in ("confirmed equipped move","confirmed delayed seed effect","confirmed hit")
                and data.get("before") and data.get("after")==[]):
            self.cleared=True
            self.cleared_at=time.monotonic()
        board=self._board
        if data.get("ppAfter") is not None and board and board["last"] and data.get("actor")==board["key"][1]:
            # The turn can end before the next look. A turn spent on Synthesis was reported as 6 PP left over on 2026-12-28.
            board["last"]=dict(board["last"],pp=data["ppAfter"])
        if event=="scene":
            self.close_board()
        if event=="turn":
            self.plain=0
        if event=="decision" and data.get("result")=="dispatched":
            self.clicked=time.monotonic()
            if data.get("reason")=="step":
                self.walks+=1
        if event=="attack withheld" and data.get("check") in DOUBTS:
            self.doubted.update(map(tuple,data["occupied"]))
        elif event in ("walk clicked","turn"):
            self.doubted.clear()
        self.weigh_attacks(event,data)
        if event=="click without effect":
            self.unheard.append(tuple(data["point"]))
            self.doubted.discard(tuple(data["tile"]))
        elif event=="walk clicked":
            self.unheard.clear()
        if event=="walk clicked":
            self.headed=tuple(data["tile"])
            self.stepped=True
        elif event=="turn":
            self.stepped,self.guess,self.began=False,None,time.monotonic()
            self.unsafe=0
            self.unlit=Counter()
        from gap_watch import GAPS
        if gap:=GAPS.event():
            self.emit("long gap",before=event,**gap)
        if event in ("player's turn","partner's turn"):
            GAPS.turn(True)
        elif event in ("turn","scene","battle result","ended the turn after checking the equipped cards"):
            GAPS.turn(False)
        self.emit(event,**data)
        self.watch_passes(event,data)

    def weigh_attacks(self,event,data):
        """Count turns in a row whose attacks hit nobody, and remember the guessed tiles that turned out empty.

        On 2026-12-24 from 13:11:16 about ten turns went into an empty tile without an alarm, because attacks were aimed."""
        if event=="equipped move targeted" and not data.get("around") and not status_move(data.get("move")):
            self.tried=True
            if self.guess and data.get("tile") is not None and tuple(data["tile"])==self.guess_tile:
                self.guessed=tuple(self.guess[1])
        elif event.startswith("confirmed"):
            self.vain,self.vain_guess,self.tried,self.guessed=0,False,False,None
            self.disproved.discard(self.last_guess)
        elif event=="turn" and self.tried:
            self.vain+=1
            self.last_guess=self.guessed
            if self.guessed:
                self.disproved.add(self.guessed)
                self.vain_guess=True
            self.tried,self.guessed=False,None
            if self.vain==2 and self.vain_guess or self.vain%4==0:
                self.emit("ALARM: turns in a row whose attacks hit nobody",turns=self.vain,empty=sorted(self.disproved))

    vain=0                  # turns in a row whose attacks moved no bar
    vain_guess=tried=False
    guessed=last_guess=None
    guess_tile=None         # the guessed tile, counted from the attacker

    def lost(self,health):
        """Nobody has been hit for several turns and she is weak: a person can still save the fight, more guesses can't."""
        return self.vain+self.blind>=4 and health is not None and health<=.4

    blind=passed=0          # turns in a row that ended without a look at any opponent, and without an attack for whatever reason

    def watch_passes(self,event,data):
        """Raise an alarm when turn after turn goes by unused. On 2026-12-24 in Glimmering Cave 44 did before somebody looked."""
        if event=="equipped move targeted":
            self.blind=self.passed=0
            return
        unseen=event in ("ended turn without a reliable arena view","ended a turn nobody could be matched to")
        if not unseen and not (event=="ended the turn after checking the equipped cards" and (data.get("pp") or 0)>=6):
            return
        self.passed+=1
        self.blind=self.blind+1 if unseen else 0
        if self.passed%4==0:
            self.emit("ALARM: turns in a row without an attack",turns=self.passed,without_a_view=self.blind,
                      grounds=list(V.GROUNDS),reason=data.get("reason") or event)

    struck_with=None        # the attack of the last target, for telling copies
    bars_before=log_before=()
    aimed=None              # tile of the last attack, counted from the attacker
    began=0                 # when this turn was first seen
    guess=None              # turn, actor and arena tile where a hidden opponent is suspected
    stepped=False           # whether a walk was clicked this turn
    unsafe=0                # how many walks out from under a crown were refused this turn
    unlit=Counter()         # tiles whose paint was gone at the click this turn
    plain=0                 # how many times planning failed with an error this turn

    def started_over(self,turn,mode,why):
        """Say why a plan was dropped. On 2026-12-26 at 19:14:19 Parasect's turn began three times over in 7.5 seconds, and
        nothing in the log told the reason."""
        steps=traceback.extract_tb(why.__traceback__)[-4:]
        self("plan started over",n=turn,who=mode,reason=str(why)[:120],step=self.step,
             where=[f"{os.path.basename(s.filename)}:{s.lineno} {s.name}" for s in steps])

    def plan_failed(self,turn,mode,error,watch):
        """An error in our own planning must not cost the fight: note where it came from and plan more simply."""
        self.plain+=1
        lines=traceback.format_exception(type(error),error,error.__traceback__)
        self("planning failed",n=turn,who=mode,attempt=self.plain,reason=f"{type(error).__name__}: {error}"[:200],
             where="".join(lines)[-1800:])
        if self.plain>3:
            return False
        if getattr(watch,"boundary",None) is not None:
            watch.boundary.reset()
        return True

    def closing(self,roster,log,now):
        """The last opponent just fell and the game is closing the fight, so there is no turn to play or to end.

        Without the game's own defeat message a foe may still stand with an
        empty-looking bar, so that wait is short.
        """
        if self.cleared_at is None or any(hp>2 for team,_,hp in roster if team=="red"):
            return False
        defeated=bool(log) and re.search(r" defeated (?:wild|boss) ",str(log[-1]),re.I)
        return now-self.cleared_at<(8 if defeated else 1.5)

    turn_seen=0
    turn_key=None
    _board=None
    walks=0
    clicked=told=0          # when this turn began or last had a click of ours, and when the log last said there was none
    step=""

    def hidden(self,turn,mode,frame,targets):
        """Whether an opponent is out of sight for a moment, so that no walk or boost should be chosen yet."""
        now=time.monotonic()
        if self.turn_key!=(turn,mode):
            self.turn_key,self.turn_seen=(turn,mode),now
        if len(targets)>=len(reds(frame)) or any(abs(q["du"])+abs(q["dv"])<=2 for q in targets.values()):
            return False
        spent=now-self.turn_seen
        return spent<(2.5 if turn==1 else .9) or spent<5 and turn_banner(frame)

    def board(self,turn,mode,frame,targets,phase,spot,here,own):
        """Keep what the client saw this turn. It is written once, when the next turn starts or the fight ends."""
        if self._board is None or self._board["key"]!=(turn,mode):
            self.close_board()
            self._board=dict(key=(turn,mode),first=None,last=None)
            self.walks,self.headed=0,None
        hud=frame.info.get("hud",{})
        party=gauges(frame)
        main=hud.get("playerPartyIndex")
        ours=[width for side,_,width in party if side=="green"]
        gaps=sorted(abs(q["du"])+abs(q["dv"]) for q in targets.values())
        view=dict(foes=[list(spot(q)) for q in targets.values()],gaps=gaps,living=sum(side=="red" for side,_,_ in party),
                  here=list(here),mate=next((list(tile) for who,tile in own.items() if who!=mode),None),
                  mine=ours[main] if main in (0,1) and main<len(ours) else ours[0] if len(ours)==1 and mode=="me" else None,
                  partner=ours[1-main] if main in (0,1) and len(ours)==2 else ours[0] if len(ours)==1 and mode=="ally" else None,
                  hp=hud.get("hp"),by=hud.get("identityEvidence"),look=hud.get("lookRole"),conflict=bool(hud.get("lookConflict")),
                  pp=phase.pp(frame),mp=phase.mp(frame))
        if self._board["first"] is None:
            self._board["first"]=view
        elif self._board["last"]["here"]!=view["here"]:
            was,headed=self._board["last"]["here"],self.headed
            self.headed=None
            due=[was[0]+headed[0],was[1]+headed[1]] if headed else None
            if view["here"]!=due:              # a walk that ends where it was clicked is nothing to report
                self("own battler on another tile",who=mode,source=was,tile=view["here"],clicked=due,mp=view["mp"])
        self._board["last"]=view

    def denied(self,turn,mode,lines):
        """The game answered two of this turn's clicks with "It is not your turn!" although our countdown runs."""
        from adaptive_combat import TURN_REJECTED
        tail=0
        for line in reversed(lines):
            if not TURN_REJECTED.search(line):
                break
            tail+=1
        key=turn,mode
        if self._denials is None or self._denials[0]!=key:
            self._denials=key,tail                # answers from before this turn do not count
        self._denials=key,min(self._denials[1],tail)
        if tail-self._denials[1]<2:
            return False
        self._denials=key,tail
        return True

    def idle(self,now,action,mode,pp,mp):
        """Name the step the client is held up at when a turn goes by without a click."""
        if now-max(self.clicked,self.told)<2.5:
            return
        self.told=now
        if mode=="ally":            # the panel shows her points, not the partner's
            view=self._board["last"] if self._board and self._board["key"][1]=="ally" else None
            pp,mp=(view.get("pp"),view.get("mp")) if view else (None,None)
        self("no click yet",who=mode,seconds=round(now-self.clicked,1),step=self.step,reason=action.end_reason,
             selected=getattr(action.selected,"name",None),pp=pp,mp=mp)

    def close_board(self):
        board,self._board=self._board,None
        if board and board["last"]:
            start,end=board["first"]["here"],board["last"]["here"]
            if start!=end and not self.walks:
                # A person's own click or key, or input the client has lost track of.
                self("walked without a click of ours",who=board["key"][1],turn=board["key"][0],source=start,tile=end)
            self("turn account",n=board["key"][0],who=board["key"][1],start=board["first"],end=board["last"])

    def advance(self,roster):
        current=[hp for team,face,hp in roster if team=="red" and hp>0]
        if not current:
            if self.engaged:
                self.empty+=1
            return False
        if self.cleared and max(current)<=2:
            return False                      # a sliver of the fallen team's bar, not a new team
        restart=self.cleared or (self.empty>=2 and min(current)>=58)
        self.engaged=True
        self.empty=0
        self.cleared=False
        return restart


def need_spacing(action,turn,mp,health,enemies):
    if not mp or not enemies or action.retreated_turn==turn:
        return False
    return (enemies>=2 or (health is not None and health<=max(.40,action.last_volley_loss)))


def spent_turn(frame,action,watch,turn,mode,record_event):
    """A confirmed spent player can skip target segmentation for this pass.

    Never use the partner panel (can be stale), inferred PP, the opening
    frame of a turn, or an unverified handoff to end control early.
    """
    if (mode!="me" or not play.TABS or action.turn!=turn or action.selected is not None
            or getattr(watch,"boundary",None) is None or watch.boundary.armed
            or level_badge.pp_value(frame)!=0 or action.end_reason==MANUAL_AIM):
        return False
    cards=loadout(frame)
    if not cards or any(not c.name or c.cost is None or c.cost<=0 for c in cards):
        return False
    phase=adaptive_view(watch,{},record_event,lambda _:0,actor=mode)
    ready=phase.boundary.plan(action,frame,phase,turn,{})
    if (ready is None or phase.pp(ready)!=0 or not action.ready_to_end(ready,phase)
            or not phase.boundary.tracker.last or phase.boundary.tracker.last.resources[0]!=0):
        return False
    if getattr(action,"pending_cast_receipt",None):
        action.resolve_pending_hit(ready,phase,turn,phase.subject(ready),False)
    # The pass handler still takes a newer capture. It checks the actor,
    # resources, layout, control and any pending aim before dispatch.
    phase.click(480,525)
    record_event("ended a verified spent turn",who=mode,pp=0,mp=phase.mp(ready))
    return True


LONGEST_FIGHT=2400


@fight_priority.first
def fight(seconds=400, prefer_beedrill=False, emit=None, target=None, move_on_exit=None, expected=()):
    import adaptive_combat
    adaptive_combat.EXPECTED=tuple(expected)
    adaptive=AdaptiveTurn()
    partner=AdaptiveTurn()
    T0 = time.monotonic()
    sight = SightRecovery()
    gate = Turns()
    unanswered = Unanswered()
    record_event = EncounterBoundary(emit or record)
    _ally.clear()
    PLACES.clear()
    PARTNER_BALANCE.reset()
    w = None
    boost_turn = -1
    drain_slot = (875, 481)
    bad = set()
    missed = set()
    last_health = None
    last_progress = T0
    previous_gauges = None
    rest,steady,impact = CameraRest(),SteadyOwner(),TargetRest()
    bars = TargetBars()
    losses = OwnLosses(record_event)
    names = opponents.Watch(record_event)
    if folder:=os.environ.get("PZ_RUN_DIRECTORY"):
        opponents.remember(Path(folder).parent/"opponents.json")
        adaptive_combat.remember_hits(Path(folder).parent/"hits.json")
    unclaimed = left_cover = None
    reported = False
    last_ours = []
    BEHIND.reset()
    # The limit counts from the last turn or change of a bar. On 2026-12-23 at 15:32:13 a fight was given up after 400
    # seconds although it went on, with the last opponent at 3 of 60.
    while (time.monotonic()-max(T0,last_progress)<seconds and time.monotonic()-T0<LONGEST_FIGHT
           and not (root/"level-run/stop-battle-loop").exists()):
        im=capture()
        if not play.roster(im):
            if field_is_clear(im) and not reds(im):
                if move_on_exit:
                    move_on_exit()
                    latest=capture()
                    if field_is_clear(latest) and not reds(latest):
                        im=latest
                losses.read(im)
                record_event("scene",mode="field",health=last_health,hp=last_ours,result=losses.result(im))
                if record_event.blind>=4:
                    raise SightLost(f"The last {record_event.blind} turns of this fight passed without recognizing anybody.")
                return im
            time.sleep(.045)
            continue
        now=time.monotonic()
        losses.read(im)
        roster=gauges(im)
        names.read(roster,losses.new)
        if record_event.advance(roster):
            # A field transition may be shorter than one capture. A fresh
            # arena needs a new tile origin, role proofs and move selection.
            # No stale target or pending click carries into the next wave.
            record_event("new encounter before field recovery",priorTurns=gate.number,
                         previousSize=getattr(w,"N",None),foes=reds(im))
            _ally.clear()
            PLACES.clear()
            PARTNER_BALANCE.reset()
            w=None
            bars=TargetBars()
            adaptive,partner=AdaptiveTurn(),AdaptiveTurn()
            sight,gate,unanswered=SightRecovery(),Turns(),Unanswered()
            previous_gauges=None
            boost_turn=-1
            drain_slot=(875,481)
            bad.clear()
            missed.clear()
            last_progress=now
        last_ours=[width for side,_,width in roster if side=="green"] or last_ours
        if play.TABS and record_event.closing(roster,im.info.get("hud",{}).get("log"),now):
            # A knockout can raise the game's Evolution box, which holds the fight open.
            if now-record_event.cleared_at>1 and play.tabs_io.call("settle_evolution")=="answered":
                record_event("evolution accepted")
            time.sleep(.06)
            continue
        mode=turn_owner(im,roster)
        if play.TABS and gate.ended and end_again(unanswered,gate.number,gate.actor,im,mode,now,record_event):
            continue
        if mode is not None or not play.TABS or not play.owns_turn(im):
            unclaimed=None
        elif unclaimed is None:
            unclaimed,reported=now,False
        elif now-unclaimed>1 and not reported:
            reported=True
            record_event("waiting to learn whose turn it is",panel=bool(panel_ready(im)),allies=sum(side=="green" for side,_,_ in roster),
                         index=im.info.get("hud",{}).get("playerPartyIndex"),
                         slot=centered_party_slot(im,ours) if (ours:=[face for side,face,_ in roster if side=="green"]) else None)
            continue
        elif now-unclaimed>2.5 and claim_the_middle(im,roster,late=now-unclaimed>4):
            record_event("took the one in the middle for ours",seconds=round(now-unclaimed,1))
            unclaimed=None
            continue
        elif now-unclaimed>9:
            # The game closes a fight after two unused turns. Whoever's turn this is, end it properly.
            fast_io.click(480,525)
            record_event("ended a turn nobody could be matched to",roster=[(side,width) for side,_,width in roster],
                         hud={k:im.info.get("hud",{}).get(k) for k in ("hp","turnRole","lookRole","playerPartyIndex","playerRosterMissing")})
            unclaimed=None
        if (mode is None and unclaimed is not None and now-unclaimed>.3 and
                look_behind(im,record_event,("owner",gate.number),"nobody to be seen in the middle",near=(476,225),limit=1,radius=48)):
            continue
        if play.TABS and not steady.accept(mode,gate,now):
            time.sleep(.04)
            continue
        s=play.state(im,read_level=False) if mode or not play.TABS else None
        variable=play.TABS or mode=="ally" or not proven_drain_loadout(im,s)
        # While our countdown runs and only the battler cannot be matched, the turn goes on. On 2026-12-23 at 11:13:11
        # one turn beside a tree was counted as four.
        before = gate.started if gate.number else None
        new_turn = unclaimed is None and gate.observe(mode is not None,s["pp"] if mode=="me" else None,now,
                                                      variable=variable,actor=mode)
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
            if mode=="ally":
                PARTNER_BALANCE.begin_turn()
            bad.clear()
            missed.clear()
            for ours in (adaptive,partner):
                ours.hear(im.info.get("hud",{}).get("log"))
            record_event("turn",n=turn,health=health,hp=mine,own=im.info.get("hud",{}).get("playerPartyIndex"),foes=reds(im),log=im.info.get("hud",{}).get("log",[])[-8:],
                         # Under a second after the previous one, that one was only the end of the turn before it: the camera
                         # still rested on the battler who had just finished (2026-12-23 at 16:18:55).
                         **({"previousWasNone":True} if before is not None and now-before<1 else {}))
            if play.TABS and record_event.lost(health):
                raise SightLost(f"The attacks of the last {record_event.vain+record_event.blind} turns hit nobody, and her health is low.")
        if gate.ended:
            time.sleep(.055)
            continue
        if new_turn:
            record_event.clicked,record_event.step=now,"start of the turn"
        record_event.idle(now,partner if mode=="ally" else adaptive,mode,s["pp"],level_badge.mp_value(im))
        p=s["budew"][0] if len(s["budew"])==1 else dict(x=476,y=241);pp,mp=s["pp"],level_badge.mp_value(im);ox,oy=grid_origin(p)
        at=lambda q:(ox+32*(q["du"]-q["dv"]),oy+16*(q["du"]+q["dv"]))
        if w is None:w=V.Watch({'Bug Bite Forest':V.FOREST,'Mellow Meadow':V.MEADOW}.get(im.info.get('hud',{}).get('map')))
        roselia=[]
        dynamic=variable
        action=partner if mode=="ally" else adaptive
        if (play.TABS and im.info.get("hud",{}).get("identityEvidence") in
                ("occluded partner","occluded main")):
            if turn_banner(im) and record_event.began and now-record_event.began<5:
                time.sleep(.05)            # no tree can be looked at yet, and a step out of cover would be wasted
                continue
            if look_behind(im,record_event,("cover",turn,mode),"our own battler is covered",near=(476,225),limit=1,radius=48):
                continue
        # No PP does not imply no movement. Keep the normal geometry and
        # retreat planner available under pressure until it has considered
        # the remaining blue tiles. A safe, spent turn can still end early.
        if (not new_turn and play.TABS and mode=="me" and pp==0
                and not need_spacing(action,turn,mp,health,len(progress[1]))):
            try:
                if spent_turn(im,action,w,turn,mode,record_event):
                    gate.ended=True
                    continue
            except CombatRecheck as why:
                record_event.started_over(turn,mode,why)
                continue
        if dynamic:p=CASTER;ox,oy=grid_origin(p)
        if mode=="ally":roselia=[q for q in s["budew"] if not q.get("hidden")]
        foes=w.look(im,p) if w.scenery else rare_look.look(w,im,p)      # other maps (Blue Nest Pass...): sprites by their rare colours
        if play.TABS:foes=clear_of_banner(im,foes)
        if dynamic and play.TABS and rest.moving(w,now):
            record_event.step="camera moving"
            time.sleep(.03)
            continue
        if foes is None or w.floor is None or w.N is None:
            try:
                sight.observe(mode=="me",visible=bool(s["wild"]),pp=pp,now=now,
                              new_turn=new_turn or (mode=="me" and sight.turn==0))
                if dynamic:
                    local=local_foes(im,s)
                    phase=adaptive_view(w,local,record_event,lambda foe:abs(foe['du'])+abs(foe['dv']),actor=mode)
                    phase.friendly_tiles,phase.friendly_count=track_allies(w,im,mode,_ally.setdefault("own",PLACES))
                    if play.TABS and record_event.hidden(turn,mode,im,local):
                        time.sleep(.055)
                        continue
                    if action.act(im,turn,local,phase):
                        continue
                    if action.end_reason not in PASS_REASONS:
                        time.sleep(.055)
                        continue
                    if action.still_looking(reds(im),len(local)):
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
                        if dynamic:
                            phase.checked_pass=latest
                        (phase.click if dynamic else fast_io.click)(480,525)
                        gate.ended=True
                        record_event("ended turn without a reliable arena view",pp=pp,mp=mp)
                time.sleep(.065)
                continue
            except CombatRecheck as why:
                # Lost proof is a local retry. Keep arena, allies, turn and
                # timers. Real manual intervention still exits the fight.
                record_event.started_over(turn,mode,why)
                continue
            except PLAN_ERRORS as error:
                if not record_event.plan_failed(turn,mode,error,w):
                    raise
                continue
        if w.scenery and len(foes)<len(reds(im)):      # fewer seen than red gauges: someone half hidden (a Sentret's head over a tree). Add the rare-colour finds
            try:
                known_tiles={(q["du"],q["dv"]) for q in foes}
                foes.extend(dict(q,rare=True) for q in rare_look.look(w,im,p) or ()
                            if (q["du"],q["dv"]) not in known_tiles)
            except Exception as e_:record_event("rare look",error=str(e_))
        known=[(c[0],c[1],f) for f in combat_sprites(im,s) for c in [foot_cell(p,f)] if c]
        foes=[q for q in foes if not any(abs(q["x"]-f["x"])<20 and abs(q["y"]-f["y"])<20 for f in s["wild"])]+[dict(du=u,dv=v,x=f["x"],y=f["y"],kind=f["kind"]) for u,v,f in known if (u,v)!=(0,0)]
        foes = [q for q in recover_hovering_foes(im,foes) if body_fits(im,q)]
        if len(s["rats"]) > s.get("redOnlyRattata",0):
            foes = [q for q in foes if q.get('kind') is not None or
                    not any(abs(q["x"]-rat["x"])<23 and abs(q["y"]-rat["y"])<26 for rat in s["rats"])]
        if dynamic:
            if play.TABS:
                from battle_roles import bind_partner_position,partner_face
                relatives,expected=track_allies(w,im,mode,_ally.setdefault("own",PLACES))
                im.info["friends_at"]=tuple(relatives),expected
                im.info["copy_marks"]=_ally.setdefault("copies",Copies()).marks(im.info.get("hud",{}).get("log",()))
                if mode=="ally":
                    main=im.info.get("hud",{}).get("playerPartyIndex")
                    _ally["partnerFace"]=partner_face(im,main) if main in (0,1) else None
                elif expected==1 and len(relatives)==1 and _ally.get("partnerFace"):
                    bind_partner_position(im,foes,next(iter(relatives)),_ally["partnerFace"])
                elif not expected:
                    _ally.pop("partnerFace",None)
                if expected==1 and len(relatives)==1:
                    # Our own partner must not use up the place of an opponent.
                    foes=[q for q in foes if (q["du"],q["dv"]) not in relatives]
            foes=list(adaptive_foes(off_the_trunks(im,foes),im).values())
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
        own=_ally.setdefault("own",PLACES)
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
        if dynamic and play.TABS:
            copies=_ally.setdefault("copies",Copies())
            lines=im.info.get("hud",{}).get("log",())
            standing={spot(q) for q in foes if not q.get("hidden")}
            copies.observe(lines,standing)
            copies.judge(reds(im),lines,now,record_event,WOUND.seen,standing)
            foes=copies.without(foes,spot)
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
            trk[k_]=dict(tile=t_,seen=now,foe=q,log=tuple(im.info.get("hud",{}).get("log",())));used.add(k_)
        aimed=record_event.aimed if record_event.attacked and now-record_event.attacked<8 else None
        aimed=(au+aimed[0],av+aimed[1]) if aimed else None
        while len(trk)>nred:k_=min(trk,key=lambda k:(trk[k]["tile"]!=aimed,trk[k]["seen"]));trk.pop(k_);record_event("foe gone",id=k_)      # a red gauge went: the one we attacked fell, else the longest unseen one
        for k_,v_ in trk.items():
            a_,b_=v_["tile"]
            if k_ in used or (a_,b_) in mates or (a_,b_)==(au,av):continue
            du_,dv_=a_-au,b_-av;foes.append(dict(du=du_,dv=dv_,x=ox+32*(du_-dv_),y=oy+16*(du_+dv_),hidden=True,id=k_))      # not in sight now: where it was last seen
        visible_foes = [q for q in foes if not q.get("hidden")]
        targets=adaptive_foes(visible_foes,im) if dynamic else {}
        if dynamic and play.TABS and (len(targets)<nred or record_event.guess and record_event.guess[2:]):
            recalled=remembered_foes(im,targets,trk,used,record_event,(turn,mode),(au,av),nred)
            if copies.doubled:recalled={t:q for t,q in recalled.items() if (au+t[0],av+t[1]) not in copies.empty}
            targets.update(recalled)
        # A scenery candidate that fails team identification must not reset
        # the two-turn lost-sight counter.
        sightings=targets.values() if dynamic else visible_foes
        sight.observe(mode == "me", [spot(q) for q in sightings], pp,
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
            try:
                phase=adaptive_view(w,targets,record_event,target_rank,prefer_beedrill,actor=mode)
                phase.friendly_tiles,phase.friendly_count=track_allies(w,im,mode,own)
                phase.strong=boss_sized(targets,phase.target_kind,im)
                impact.cast=record_event.attacked
                if record_event.struck is not None and record_event.struck_with and play.TABS:
                    copies.attacked(spot(dict(du=record_event.struck[0],dv=record_event.struck[1])),record_event.struck_with,
                                    record_event.bars_before,record_event.log_before,record_event.attacked)
                if record_event.struck is not None:
                    bars.struck(record_event.struck,record_event.attacked)
                    record_event.struck=None
                bars.observe(roster,targets,now,lambda tile:(au+tile[0],av+tile[1]))
                def resight(frame,tile):
                    fresh=w.look(frame,p) if w.scenery else rare_look.look(w,frame,p)
                    if play.TABS:fresh=copies.without(fresh or (),spot)
                    seen=adaptive_foes(fresh or (),frame).get(tile)
                    if seen is not None and tile not in phase.friendly_tiles:
                        targets[tile]=seen
                phase.confirm=patient_confirm(phase,record_event.attacked,resight)
                phase.confused=lambda:mode in losses.confused
                losses.alone(phase,mode)
                named=phase.target_bar
                phase.target_bar=lambda tile:(named(tile) if named(tile) is not None else
                                              bars.remaining(tile))
                if play.TABS and impact.unsettled((turn,mode),[spot(q) for q in targets.values()],len(reds(im)),now):
                    record_event.step="opponents still moving"
                    time.sleep(.045)
                    continue
                rolling=_ally.setdefault("rolling",Rolling())
                alone=len(reds(im))==1
                rolling.observe(im.info.get("hud",{}).get("log",()),turn,spot(next(iter(targets.values()))) if alone and len(targets)==1 else None)
                phase.rolling=rolling.line((au,av),w.N) if play.TABS and alone else None
                record_event.board(turn,mode,im,targets,phase,spot,(au,av),own)
                if play.TABS and record_event.denied(turn,mode,im.info.get("hud",{}).get("log",())):
                    import tabs_io
                    if tabs_io.wrong_battler(im):
                        record_event("the turn belongs to the other one of ours",n=turn,taken_for=mode)
                        continue
                missing=play.TABS and len(targets)<len(reds(im))
                lost=next(((q["x"],q["y"]-20) for q in foes if q.get("hidden")),(480,256)) if missing else None
                able=affordable(action,phase,im)
                def found(frame):
                    """While a tree is open: note whoever stands behind it. True once nobody is missing any more."""
                    ours={(t[0]-au,t[1]-av) for t in own.values()}|set(phase.friendly_tiles)|{(0,0)}
                    frame.info["friends_at"]=im.info.get("friends_at",((),1))
                    frame.info["copy_marks"]=im.info.get("copy_marks")
                    seen={tile:q for tile,q in adaptive_foes(off_the_trunks(frame,rare_look.look(w,frame,CASTER) or ()),frame).items()
                          if tile not in ours}
                    return note_found(frame,seen,targets,_ally,(au,av),nred,record_event,w.N)
                if (missing and able and not within_reach(im,phase,targets) and not turn_banner(im) and
                        look_behind(im,record_event,(turn,mode),"an opponent is missing",near=lost,times=1,found=found)):
                    continue
                if play.TABS and record_event.hidden(turn,mode,im,targets):
                    record_event.step="an opponent out of sight"
                    # The arena is still fading in, the banner covers somebody, or somebody just moved.
                    time.sleep(.055)
                    continue
                if play.TABS and record_event.began and walk_can_wait(im,phase,targets,mp,now-record_event.began):
                    record_event.step="the banner hides part of the arena"
                    time.sleep(.055)
                    continue
                record_event.bars_before,record_event.log_before=reds(im),list(im.info.get("hud",{}).get("log",()))
                for ours in (adaptive,partner):
                    ours.hear(record_event.log_before)
                if action.act(im,turn,targets,phase):
                    record_event.step="trying an action"
                    continue
                if action.end_reason not in PASS_REASONS:
                    record_event.step="undecided"
                    time.sleep(.055)
                    continue
                if (missing and able and
                        look_behind(im,record_event,(turn,mode),"nothing to attack and an opponent is missing",near=lost,
                                    times=1,found=found)):
                    continue
                if mode=="ally" and play.TABS and split_twins(action,phase,turn,targets,record_event):
                    _ally.pop("partnerFace",None)
                    continue
                if (mode=='me' and not targets and reds(im) and not (play.TABS and out_of_sight(im)) and
                        action.reposition(im,phase,sight,(au,av),w.N)):
                    continue
                if play.TABS and strike_refused(action,im,phase,spot,turn,record_event,mode):
                    continue
                if phase.pp(im)!=0 and action.still_looking(reds(im),len(targets),getattr(phase,"last_stand",False)):
                    record_event.step="looking for the missing opponent"
                    time.sleep(.055)
                    continue
                if missing and not targets and not turn_banner(im) and seek_hidden(action,im,phase,foes,spot,w.N,turn,record_event,mode):
                    continue
                if phase.pp(im)!=0 and action.try_support(turn,phase):
                    continue
                if (not targets and mp and left_cover!=(turn,mode) and
                        str(im.info.get("hud",{}).get("identityEvidence","")).startswith("occluded")):
                    # From behind a tree an attack is possible, but with nobody in sight a step out of cover helps.
                    left_cover=(turn,mode)
                    escape_cover(im,w,action,turn,record_event,actor=mode)
                    continue
                if gate.should_end(phase.pp(im),now,settled=True,blocked=True):
                    latest=finish_turn_frame(action,phase,w,record_event)
                    if latest is None:
                        record_event.step="last check before ending the turn"
                        continue
                    if action.blocked_pass(latest,phase,targets):
                        w=None
                        record_event("reacquiring arena after blocked attack turns",who=mode,turn=turn)
                    phase.checked_pass=latest
                    phase.click(480,525)
                    gate.ended=True
                    record_event("ended the turn after checking the equipped cards",who=mode,
                                 pp=action.available_pp(latest,phase),mp=phase.mp(latest),reason=action.ending(turn))
                time.sleep(.045)
                continue
            except CombatRecheck as why:
                # Lost proof is a local retry. Keep arena, allies, turn and
                # timers. Real manual intervention still exits the fight.
                record_event.started_over(turn,mode,why)
                continue
            except PLAN_ERRORS as error:
                if not record_event.plan_failed(turn,mode,error,w):
                    raise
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
