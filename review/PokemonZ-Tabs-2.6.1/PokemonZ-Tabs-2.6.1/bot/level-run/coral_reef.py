"""Wave Rider. Register the enclosed Coral Reef entrance against the DMM."""
import time
from functools import lru_cache
import re
import numpy as np
import world
import world_routing as wr
from reef_light import bright, floor_mask, gain_of

AREA="Coral Reef"
START=(-42,379)
LAPRAS=(-42,380)
STAND=(-41,380)
OFFER="Could you come undersea with me, and help out my town?"
INTRO="I have just been sent urgent news from my town, Rainbow Lodge."
REQUEST="Here we are, the town is just ahead... But there's alot of wild Pokemons up ahead, why don't we take out a few just to be safe? 4 Remoraid should do."
FISH=((56,72,120),(176,216,208),(208,240,240),(136,168,184),(96,136,160))


def counter(pages):
    page=next((p for p in pages or () if (p or "").split()[:2]==["Wave","Rider"]),None)
    if page is None:
        return None
    text=" ".join(page.split())
    match=re.fullmatch(r"Wave Rider Shut down 4 Remoraids! Kill Count: Remoraid (\d+)/4",text)
    # Extra knockouts keep counting: 6/4 is finished, not unreadable.
    return min(4,int(match[1])) if match else None


@lru_cache(maxsize=1)
def patterns():
    # Sample the walkable sand boundary away from dialogue, portraits and HUD.
    yy,xx=np.mgrid[40:380:5,82:821:5]
    du=np.rint((xx-480)/64+(yy-256)/32).astype(int)
    dv=np.rint((xx-480)/64-(yy-256)/32).astype(int)
    terrain=np.array([[world.area((x,y)) in ("UnderWater2","UnderWater")
                        for y in range(350,401)] for x in range(-65,-9)])
    cells=[(x,y) for x in range(-45,-28) for y in range(371,383)
           if world.area((x,y))=="UnderWater2" and (wr.state((x,y)) in (1,4) or (x,y)==START)]
    planes=np.array([terrain[du+x+65,dv+y-350].ravel() for x,y in cells],np.float32)
    planes-=planes.mean(1,keepdims=True)
    return cells,planes/np.sqrt((planes*planes).sum(1,keepdims=True))


def rank(frame):
    if frame.size!=(960,608) or frame.info.get("hud",{}).get("map")!=AREA:
        return []
    cells,planes=patterns()
    # The bright floor has a higher value than the dim inaccessible margins,
    # at any time of day.
    mask=floor_mask(frame)
    if mask is None or mask.mean()<.09 or mask.mean()>.95:
        return []
    mask-=mask.mean()
    scores=np.einsum('ij,j->i',planes,mask)/np.sqrt((mask*mask).sum())
    return [(float(scores[i]),cells[i]) for i in np.argsort(scores)[-3:][::-1]]


def locate(frame):
    scores=rank(frame)
    if len(scores)<2 or scores[0][0]<.74 or scores[0][0]-scores[1][0]<.045:
        return None
    return scores[0][1]


def fish(frame):
    from scipy import ndimage
    if gain_of(frame) is None:
        return
    day=bright(frame)
    rgb=np.asarray(day.convert("RGB").crop((0,0,830,446)))
    if day is not frame:
        rgb=rgb.copy()
        for color in FISH:      # undo the rounding for the exact colour test
            rgb[np.abs(rgb.astype(np.int16)-color).max(2)<=4]=color
    code=rgb[...,0].astype(np.int32)*65536+rgb[...,1].astype(np.int32)*256+rgb[...,2]
    masks=[code==((r<<16)|(g<<8)|b) for r,g,b in FISH]
    mask=np.logical_or.reduce(masks)
    mask[:25]=False
    mask[378:,:363]=False
    mask[320:,:70]=False
    labels,n=ndimage.label(ndimage.binary_dilation(mask,iterations=2))
    for idx,sl in enumerate(ndimage.find_objects(labels),1):
        pick=labels[sl]==idx
        counts=[int((m[sl]&pick).sum()) for m in masks]
        if sum(counts)<65 or sum(v>=4 for v in counts)<4:
            continue
        yy,xx=np.nonzero(mask[sl]&pick)
        if not (8<=np.ptp(xx)<=28 and 6<=np.ptp(yy)<=26):
            continue
        x=sl[1].start+(int(xx.min())+int(xx.max()))//2
        y=sl[0].start+(int(yy.min())+int(yy.max()))//2
        u=(x+4-480)/64+(y+15-256)/32
        v=(x+4-480)/64-(y+15-256)/32
        if max(abs(u-round(u)),abs(v-round(v)))<=.37 and (round(u) or round(v)):
            yield (round(u),round(v)),(x,y)


def reef_route(origin,goal,blocked=()):
    if origin not in patterns()[0] or goal not in patterns()[0]:
        return None
    path=wr.route(origin,goal,blocked=blocked,verified_origin=(origin==START))
    if path and all(t in patterns()[0] for t in path):
        return path


def choose(frame,origin,done,patrol,blocked):
    if done:
        return reef_route(origin,STAND,blocked),None
    choices=[]
    for (u,v),point in fish(frame):
        goal=origin[0]+u,origin[1]+v
        path=reef_route(origin,goal,blocked)
        if path and len(path)>1:
            choices.append((len(path),path,point))
    if choices:
        _,path,point=min(choices)
        return path,point
    for i in range(len(patrol)):
        goal=patrol[i]
        path=reef_route(origin,goal,blocked)
        if path and len(path)>1:
            return path,None
    return None,None


def run(game):
    """Journal-gated pursuit in the starter chamber, with no blind steps."""
    import campaign_battle, fast_io, nav, play, talk
    from campaign_state import completed_names
    from campaign import projected,wait_for
    from progression9 import Hold,clean
    patrol=[(-39,374),(-35,376),(-38,379),(-42,374)]
    blocked=set()
    last=None
    current=None
    update=True
    last_sent=None
    failures=0
    deadline=time.monotonic()+1800
    def read_field():
        frame=fast_io._raw_snap()
        if frame.info.get("hud",{}).get("map")!=AREA:
            raise Hold("Coral Reef location changed.")
        if play.roster(frame):
            raise nav.Battle()
        if not campaign_battle.field_is_clear(frame) or not frame.info.get("game_window_active"):
            return None
        return frame

    def stable(since,origin=None):
        # An animated pan sometimes still shows the origin on the first capture.
        previous=None
        while time.monotonic()-since<4:
            f=read_field()
            tile=locate(f) if f is not None else None
            if tile and tile==previous and (tile!=origin or time.monotonic()-since>1.3):
                return f,tile
            previous=tile
            time.sleep(.025)
        raise Hold("Coral Reef shoreline could not be localized twice.")

    try:
        while time.monotonic()<deadline:
            try:
                frame,pos=stable(time.monotonic(),last_sent[0] if last_sent else None)
                game.path.pos=pos
                game.path.scene=AREA
                if last_sent:
                    origin,key,n,started=last_sent
                    game.event("world route batch",source=origin,tile=pos,direction=key,steps=n,
                               seconds=round(time.monotonic()-started,3),area=AREA)
                    if pos==origin:
                        blocked.add((origin,key))
                        failures+=1
                    else:
                        failures=0
                        blocked.clear()
                    last_sent=None
                if pos!=last:
                    game.event("position verified",tile=pos,area=AREA,method="reef boundary")
                    last=pos
                if failures>=4:
                    raise Hold("Coral Reef route blocked on four approaches.")
                if talk.dialog()[1]:
                    raise Hold("A new dialogue requires review in Coral Reef.")
                if update:
                    pages=game.read()
                    count=counter(pages)
                    if count is None or (current is not None and count<current):
                        raise Hold("Wave Rider counter changed or is unreadable.")
                    current=count
                    game.event("quest progress",quest="Wave Rider",phase="turn-in" if count==4 else "hunt",
                               progress=count,total=4,area=AREA)
                    game.status(f"Wave Rider {count}/4 in Coral Reef")
                    update=False
                    continue
                if current==4 and pos==STAND:
                    x,y=projected(pos,*LAPRAS)
                    if not (400<x<565 and 190<y<315):
                        raise Hold("Lapras location not verified.")
                    # Verify the marker and the same landing before talking.
                    patch=np.asarray(frame.crop((x-19,y-52,x+20,y-7)))
                    red=(patch[...,0]>185)&(patch[...,1]<100)&(patch[...,2]<110)
                    if red.sum()<6 or not read_field() or talk.dialog()[1]:
                        raise Hold("Lapras hand-in marker is absent.")
                    fast_io.click(x,y-15)
                    page=wait_for(lambda: p if (p:=talk.dialog())[1] else None,2)
                    for _ in range(6):
                        if not page or not page[1]:
                            break
                        line=clean(page[0])
                        game.event("quest giver dialogue",giver="Lapras",statement=line[:650],options=list(page[1]))
                        if (not line.startswith("Lapras says: ") or list(page[1])!=["Ok"]
                                or re.search(r"\b(?:pay|cost|trade|buy|replace|release|forget|give me)\b",line,re.I)
                                or talk.dialog()!=page or not play.press_button("Ok")):
                            break
                        page=wait_for(lambda: p if (p:=talk.dialog())!=page else None,2)
                    if talk.dialog()[1]:
                        raise Hold("New Lapras options after the Wave Rider counter.")
                    done=completed_names(game.read(completed=True))
                    if done is None or "Wave Rider" not in done:
                        raise Hold("The completed journal has not confirmed Wave Rider.")
                    game.event("follow-up turn-in verified",title="Wave Rider",area=AREA)
                    game.read()
                    return True
                if pos==patrol[0]:
                    patrol.append(patrol.pop(0))
                path,point=choose(frame,pos,current==4,patrol,blocked)
                if not path or len(path)<2:
                    raise Hold("No safe reef path to the selected tile.")
                key,n=wr.movement_run(path,2)
                before=read_field()
                if before is None or locate(before)!=pos:
                    continue
                if point:
                    fresh,_=choose(before,pos,False,patrol,blocked)
                    if not fresh or len(fresh)<2:
                        continue
                    path=fresh
                    key,n=wr.movement_run(path,2)
                game.event("world route planned",origin=pos,goal=path[-1],steps=len(path)-1,
                           area=AREA,mode="return" if current==4 else "Remoraid" if point else "patrol")
                last_sent=(pos,key,n,time.monotonic())
                nav.Nav.move_tiles(key,n)
            except nav.Battle:
                last_sent=None
                started=time.monotonic()
                game.event("reef encounter",tile=last,area=AREA)
                field=campaign_battle.fight(emit=game.event,target="Remoraid")
                if not field:
                    raise Hold("Coral Reef battle did not return to the field.")
                returned=field.info.get("hud",{}).get("map")
                game.event("battle result",area=AREA,tile=last,target="Remoraid",confirmed=False,
                           result="returned to field" if returned==AREA else "map changed",
                           seconds=round(time.monotonic()-started,3))
                if returned!=AREA:
                    raise Hold("Map changed after the Coral Reef encounter.")
                update=True
                blocked.clear()
                failures=0
        raise Hold("Wave Rider survey time limit reached.")
    except Hold as exc:
        game.status(str(exc))
        game.event("follow-up stopped",pending="Wave Rider",reason=str(exc))
        return False
