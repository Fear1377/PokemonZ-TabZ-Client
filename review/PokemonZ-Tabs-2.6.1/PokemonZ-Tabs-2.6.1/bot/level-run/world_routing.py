"""Live overland walking over the same layer-1 tiles as World Routes."""

from functools import lru_cache
from pathlib import Path
import time

import numpy as np

from navigation import astar, distance
from world import OFF, area


STEPS={"Right":(1,0),"Left":(-1,0),"Up":(0,1),"Down":(0,-1)}
KEY_BY_STEP={delta:key for key,delta in STEPS.items()}
BAD_EDGE=((7,4),"Down")  # surveyed Tiny Pueblo Dojo entrance
# /turf/Dojo on layer 1 in the supplied World (1).dmm. Entering the
# building changes scenes even though the ground beneath it is walkable.
DOORS=frozenset((x+i,y) for x,y in ((330,-50),(9,-5),(114,152),(400,186),(10,368))
                for i in (0,1))
# Live route logs show the avatar repeatedly stopping at these two westward
# approaches. Prefer an open alternative while retaining the edge as a fallback.
SLOW_APPROACHES={((-10,-10),"Left"),((-32,-19),"Left")}
TRANSIT_AREAS={"Tiny Pueblo","Mellow Meadow","Bug Bite Forest","Blue Nest Pass"}


@lru_cache(maxsize=1)
def grid():
    file=Path(__file__).with_name("world-transit.npy")
    return np.load(file,allow_pickle=False) if file.is_file() else None


def state(tile):
    if tuple(tile) in DOORS:
        return 0
    data=grid()
    x,y=tile[0]+OFF[0]-1,tile[1]+OFF[1]-1
    return int(data[y,x]) if data is not None and 0<=y<data.shape[0] and 0<=x<data.shape[1] else 0


def route(origin, goal, near=0, *, blocked=(), occupied=(), allow_encounter=False, verified_origin=False,
          require_clear=False, hazards=(), radius=None):
    """Use known ground, permanent hazards, and exact current obstructions."""
    origin_state=state(origin)
    if origin_state not in (1,4) and not (verified_origin and origin_state==2):
        return None
    denied=set(blocked)
    forbidden=set(hazards)
    if require_clear or not allow_encounter:
        forbidden.update(occupied)

    # Do not exhaust a whole connected region for a sealed or occupied goal.
    if distance(origin,goal)>near and not any(
            (x,y) not in forbidden and state((x,y)) in (1,4)
            for x in range(goal[0]-near,goal[0]+near+1)
            for y in range(goal[1]-near,goal[1]+near+1) if distance((x,y),goal)<=near):
        return None

    def cost(tile,key,nxt):
        if (tile,key)==BAD_EDGE or (tile,key) in denied or nxt in forbidden or state(nxt) not in (1,4):
            return None
        return 4 if (tile,key) in SLOW_APPROACHES else 1
    return astar(origin,goal,near,STEPS,cost,radius=radius,limit=None,turn_cost=0)


def movement_run(path, cap):
    first,second=path[:2]
    change=(second[0]-first[0],second[1]-first[1])
    count=1
    while count<cap and count+1<len(path):
        old,new=path[count:count+2]
        if (new[0]-old[0],new[1]-old[1])!=change:
            break
        count+=1
    return KEY_BY_STEP[change],count


def follow(player, goal, near, seconds, until=None, radius=None):
    """Keep one route across verified movement batches and replan on real changes."""
    end=time.monotonic()+seconds
    path=None
    no_motion=0
    visits={}
    relocalized=False
    while time.monotonic()<end:
        if distance(player.pos,goal)<=near or (until and until(player)):
            return True
        verified_origin=player.pos in player.free
        origin_state=state(player.pos)
        if player.scene not in TRANSIT_AREAS or (origin_state not in (1,4) and not (origin_state==2 and verified_origin)):
            return None
        heal_detour=getattr(player,'avoid_encounters_to_heal',False) and player.scene!="Tiny Pueblo"
        occupied=set(player.foes()) if heal_detour else player.transit_occupants()
        hazards=player.transit_hazards()
        avoid=heal_detour or not player.allow_ordinary_encounter
        if path and (not hazards.isdisjoint(path[1:6]) or
                     (avoid and not occupied.isdisjoint(path[1:6]))):
            path=None
        if path is None:
            now=time.monotonic()
            blocked=[edge for edge,expiry in player.edge_cooldown.items() if expiry>now]
            blocked.extend(edge for edge,expiry in player.transit_blocks.items() if expiry>now)
            path=route(player.pos,goal,near,blocked=blocked,occupied=occupied,
                       allow_encounter=player.allow_ordinary_encounter,verified_origin=verified_origin,
                       require_clear=heal_detour,hazards=hazards,radius=radius)
            if path is None:
                return False
            player.emit("world route planned",origin=player.pos,goal=goal,steps=len(path)-1)
        # Stop at the first mapped area change. The new view needs to be
        # matched before another batch can use its position or sightings.
        cap=2 if (heal_detour and occupied) or player.scene=="Blue Nest Pass" else 5
        if player.scene=="Bug Bite Forest":
            # A tree line can hide the first blocked step of a longer batch.
            cap=1
        if getattr(player,"shore_travel",False) and not heal_detour and not no_motion:
            # Only batch surveyed, straight, unoccupied ground. A partial
            # batch or blocked edge triggers the same fresh route check below.
            direction,span=movement_run(path,4)
            ahead=path[1:span+1]
            if (span>1 and all(state(tile)==1 for tile in ahead) and player.clear(ahead)
                    and all(area(tile)==area(player.pos) for tile in ahead)):
                cap=span
        key,count=movement_run(path,cap)
        current_area=area(player.pos)
        for index,tile in enumerate(path[1:count+1],1):
            if area(tile)!=current_area:
                count=index
                break
        origin=player.pos
        scene=player.scene
        edge=(origin,key)
        if visits.get(edge,0)>=2:
            player.emit("repeated route edge",tile=origin,direction=key)
            player.transit_blocks[edge]=time.monotonic()+12
            path=None
            continue
        visits[edge]=visits.get(edge,0)+1
        started=time.monotonic()
        player.step(key,count)
        player.emit("world route batch",source=origin,tile=player.pos,steps=count,direction=key,
                    seconds=round(time.monotonic()-started,3))
        if player.scene!=scene:
            path=None
            no_motion=0
            continue
        if player.pos==origin:
            player.transit_blocks[edge]=time.monotonic()+12
            path=None
            no_motion+=1
            if no_motion==2 and not relocalized and hasattr(player,'fix'):
                relocalized=True
                player.fix((origin,),post_battle=True)
                player.emit("checked position after blocked steps",before=origin,after=player.pos)
                if player.pos!=origin:
                    no_motion=0
            if no_motion>=4:
                return False
        else:
            no_motion=0
            if player.pos in path[1:count+1]:
                index=path.index(player.pos,1,count+1)
                if index<count:
                    # A partial movement can finish late. Verify the last step before
                    # excluding the only safe way out of a healing corridor.
                    if not heal_detour:
                        player.transit_blocks[(player.pos,key)]=time.monotonic()+35
                    path=None
                else:
                    path=path[index:]
            else:
                path=None
    return distance(player.pos,goal)<=near or bool(until and until(player))
