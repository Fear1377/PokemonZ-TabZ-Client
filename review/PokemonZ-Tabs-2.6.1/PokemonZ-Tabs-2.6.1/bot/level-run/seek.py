"""Pursue the nearest visible field encounter, rescanning after each action."""
from functools import lru_cache
import json
import sys
import time

import numpy as np
from PIL import Image, ImageChops, ImageStat

import fast_io
import world_routing
from coast_approach import DIRECTIONS, FieldSearch, movement, tile_distance
from forest_targets import sightings
from kove_memory import ShoreMap, displacement, terrain
from lighting import normalize
from play import b, karp_vision, roster, save


def gold_dark(frame):
    upper=np.asarray(frame)[:449]
    found=karp_vision.sprite_centres(upper,[(134,115,48),(120,96,38),(106,82,34)],
                                    [(134,115,48),(34,5,0),(53,24,5)],[],minimum=24)
    return [dict(sprite,kind='meadow_gold') for sprite in found]


def field_targets(frame, name, species):
    if name in ('Bug Bite Forest','Blue Nest Pass'):
        return [(x,y-14) for kind,x,y in sightings(frame)
                if kind not in ('Beedrill','Vespiquen','Pidgeotto')
                and (not species or kind.casefold()==species.casefold()) and tile_distance((x,y-14))>.55]
    if name!='Mellow Meadow':
        return []
    visible=karp_vision.read(normalize(frame))
    dusk=np.asarray(frame)[:449]
    brown=karp_vision.sprite_centres(dusk,[(134,96,77),(115,77,38),(96,58,38)],
                                    [(134,96,77),(38,38,38),(77,58,38)],[],minimum=23)
    foes=[foe for foe in visible['wild'] if foe['kind'] in ('meadow_gold','meadow_brown','bidoof')]
    foes+=gold_dark(frame)+[dict(foe,kind='meadow_brown') for foe in brown]
    # The west-facing sprite at the tree line may lack the pale body
    # highlight. Require all four other colors from that saved field frame.
    if species in (None,'meadow_brown'):
        outlined=karp_vision.sprite_centres(dusk,[(192,128,64),(160,96,64),(128,96,64)],
                     [(64,64,64),(192,128,64),(128,96,64),(160,96,64)],[],minimum=28)
        for item in outlined:
            if all(abs(item['x']-f['x'])+abs(item['y']-f['y'])>14 for f in foes):
                foes.append(dict(item,kind='meadow_brown'))
    foes.extend(dict(foe,kind='wild_rattata') for foe in visible['rats'])
    if '--sentret' in sys.argv:
        species='meadow_gold'
    return list(dict.fromkeys((foe['x'],foe['y']) for foe in foes
                              if (species is None or foe['kind']==species)
                              and tile_distance((foe['x'],foe['y']))>.55))


def approach_order(points, prefer_isolated=False):
    ordered=sorted((point for point in points if tile_distance(point)>.55),key=tile_distance)
    if not prefer_isolated or len(ordered)<2:
        return ordered
    ordered=list(dict.fromkeys(ordered))
    nearby_limit=tile_distance(ordered[0])+1.5
    def rank(point):
        distance=tile_distance(point)
        nearby=distance<=nearby_limit
        return not nearby,ShoreMap.pack_size(ordered,point) if nearby else 0,distance
    return sorted(ordered,key=rank)


def hunt_origin(runner,frame,name):
    """Read the existing atlas without moving its saved position or performing input."""
    if runner is None or runner.scene!=name or runner.frame is None:
        return None
    matches=runner.locate(4,runner.field_picture(frame))
    if not matches or matches[0][0]<.64 or (len(matches)>1 and matches[0][0]-matches[1][0]<.075):
        return None
    tile=matches[0][1]
    if runner.labels.get(tile,name)==name and world_routing.state(tile) in (1,4):
        return tile
    return None


def approach(seconds=120,species=None,*,initial=None,name='Mellow Meadow',stopped=None,scout=None,
             prefer_isolated=False,encounter=None,navigator=None):
    start=time.monotonic()
    deadline=start+seconds
    local_deadline=min(deadline,start+30)
    empty_until=start+20
    stopped=stopped or (b/'stop-level').exists
    frame=initial
    last_move=None
    attempt=(encounter or {}).get("searchAttempt",0)
    heading=DIRECTIONS[attempt%len(DIRECTIONS)]
    search=FieldSearch(heading)
    anchored=False
    origin=None
    obstacles=()
    while time.monotonic()<local_deadline and not stopped():
        if frame is None:
            frame=fast_io.snap()
        if roster(frame):
            save(frame,'next-real-fight')
            return True
        label=frame.info.get('hud',{}).get('map')
        if label!=name and (label or name!='Mellow Meadow' or not same_field(frame)):
            return False
        now=time.monotonic()
        points=approach_order(field_targets(frame,name,species),prefer_isolated)
        view=terrain(frame)
        if last_move is not None:
            key,previous=last_move
            steps=displacement(previous,view,key)
            if points and (steps==0 or (steps is None and np.abs(view-previous).mean()<1.2)) and not stopped():
                # The first frame after a press may predate the move. Verify it
                # before marking a tree, then target only from the newer frame.
                if not any(movement(*point)[0][0]<=1.8 for point in points):
                    time.sleep(.05)
                    frame=fast_io.snap()
                    if roster(frame):
                        return True
                    if frame.info.get('hud',{}).get('map')!=label:
                        return False
                    view=terrain(frame)
                    points=approach_order(field_targets(frame,name,species),prefer_isolated)
                    steps=displacement(previous,view,key)
            search.observe(key,steps,previous,view,now)
            if origin is not None:
                dx,dy=world_routing.STEPS[key]
                moved=origin[0]+dx*(steps or 0),origin[1]+dy*(steps or 0)
                if steps is None or world_routing.state(moved) not in (1,4):
                    origin=None
                    anchored=False
                else:
                    origin=moved
            last_move=None
        if points:
            empty_until=now+20
        elif now>=empty_until:
            return False
        available=search.available(now)
        if navigator is not None and not anchored:
            runner=navigator()
            origin=hunt_origin(runner,frame,name)
            anchored=True
            if origin is not None:
                obstacles=world_routing.atlas_obstacles(runner)
        # Starting training in the target zone may skip source travel entirely.
        # Reacquire the source atlas once after a verified local block.
        need_fix=(navigator is not None and origin is None and search.failed_moves and scout is not None)
        denied=()
        if origin is not None:
            denied=world_routing.blocked_edges(runner,now)
            available=[key for key in available for dx,dy in [world_routing.STEPS[key]]
                       if (origin,key) not in denied and (origin,key)!=world_routing.BAD_EDGE
                       and world_routing.area((origin[0]+dx,origin[1]+dy))==world_routing.area(origin)
                       and world_routing.state((origin[0]+dx,origin[1]+dy)) in (1,4)]
        step=None
        recheck=False
        best=None
        for x,y in points:
            directions=movement(x,y)
            if search.clicked(x,y):
                continue
            if directions[0][0]<=1.8:
                if stopped():
                    return False
                nearby=ShoreMap.pack_size(points,(x,y))
                from field_control import field_click
                walk=[]
                if not field_click(frame,(x,y),points,lambda im:field_targets(im,name,species),stopped,
                                   approach=walk.append):
                    if walk:
                        plan=search.chase(walk[0],available,now,origin=origin,denied=denied,obstacles=obstacles)
                        if plan:
                            best=(plan[0],1,plan[2])
                            break
                    # Re-rank after losing a marker or a valid approach.
                    search.tried.append((x,y))
                    time.sleep(.12)
                    frame=None
                    recheck=True
                    break
                if encounter is not None:
                    encounter["xpLog"]=frame.info.get("hud",{}).get("xpLog",())
                    encounter["point"]=(int(x),int(y))
                    print(json.dumps(dict(msg="field target selected",area=name,point=encounter["point"])),flush=True)
                search.tried.append((x,y))
                wait_until=min(local_deadline,time.monotonic()+.35)
                while time.monotonic()<wait_until and not stopped():
                    frame=fast_io.snap()
                    if roster(frame):
                        if encounter is not None:
                            encounter['visiblePack']=nearby
                        return True
                    time.sleep(.025)
                recheck=True
                break  # Re-rank the updated sightings before moving.
            if need_fix:
                continue
            if origin is not None or search.blocked:
                plan=search.chase((x,y),available,now,origin=origin,denied=denied,obstacles=obstacles)
                if plan and (best is None or plan[0]<best[0]):
                    best=plan
                if best and prefer_isolated:
                    break
                continue
            step=next(((gap,key) for gap,key in directions if gap>.30 and key in available),None)
            if step:
                break
        else:
            if best is None and (not points or origin is not None or need_fix) and scout is not None and not stopped():
                before_scout=time.monotonic()
                if scout(frame):
                    return True
                after_scout=time.monotonic()
                # Keep the caller's overall deadline and account for the separate route budget.
                local_deadline=min(deadline,local_deadline+after_scout-before_scout)
                empty_until=after_scout+20
                frame=None
                scout=None
                # The surveyed reposition invalidates the local movement origin.
                search=FieldSearch(heading)
                anchored=False
                origin=None
                continue
        if recheck:
            continue
        if stopped() or search.failed_moves>=6:
            return False
        if best is not None:
            step=best[1:]
        if step is None:
            if not available:
                if origin is not None:
                    return False
                time.sleep(.12)
                frame=None
                continue
            step=(1 if origin is not None else 2.25,search.next_direction(available))
        gap,key=step
        search.heading=key
        last_move=key,view
        fast_io.move(key,max(.09,min(.48,(gap-.25)*.14)))
        frame=None
    return False


@lru_cache(maxsize=1)
def meadow_label():
    with Image.open(b/'meadow-return2.png') as reference:
        return reference.convert('RGB').crop((855,65,958,81))


def same_field(frame):
    return max(ImageStat.Stat(ImageChops.difference(frame.crop((855,65,958,81)),meadow_label())).mean)<6


if __name__=='__main__':
    approach()
