"""Pursue the nearest visible field encounter, rescanning after each action."""
from functools import lru_cache
import json
import sys
import time

import numpy as np
from PIL import Image, ImageChops, ImageStat

import fast_io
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
        return [(x,y-14) for kind,x,y in sightings(frame) if kind not in ('Beedrill','Vespiquen','Pidgeotto')]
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
    return [(foe['x'],foe['y']) for foe in foes if species is None or foe['kind']==species]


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


def approach(seconds=120,species=None,*,initial=None,name='Mellow Meadow',stopped=None,scout=None,
             prefer_isolated=False,encounter=None):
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
            search.observe(key,steps,previous,view,now)
            last_move=None
        if points:
            empty_until=now+20
        elif now>=empty_until:
            return False
        available=search.available(now)
        step=None
        recheck=False
        for x,y in points:
            directions=movement(x,y)
            if search.clicked(x,y):
                continue
            if directions[0][0]<=1.8:
                if stopped():
                    return False
                nearby=ShoreMap.pack_size(points,(x,y))
                from field_control import field_click
                if not field_click(frame,(x,y),points,lambda im:field_targets(im,name,species),stopped):
                    # A sprite without a current hostile marker is not a
                    # confirmed opponent. Re-rank until the view moves.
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
            step=next(((gap,key) for gap,key in directions if gap>.30 and key in available),None)
            if step:
                break
        else:
            if not points and scout is not None and not stopped():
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
                continue
        if recheck:
            continue
        if stopped() or search.failed_moves>=6:
            return False
        if step is None:
            if not available:
                time.sleep(.12)
                frame=None
                continue
            step=(2.25,search.next_direction(available))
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
