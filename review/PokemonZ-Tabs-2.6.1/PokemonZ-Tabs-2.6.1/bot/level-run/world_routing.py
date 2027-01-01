"""Live overland walking over the same layer-1 tiles as World Routes."""

from collections import Counter, deque
from functools import lru_cache
from pathlib import Path
import time

import numpy as np

from navigation import astar, distance, risk_map
from world import OFF, area, spawners


STEPS={"Right":(1,0),"Left":(-1,0),"Up":(0,1),"Down":(0,-1)}
KEY_BY_STEP={delta:key for key,delta in STEPS.items()}
BAD_EDGE=((7,4),"Down")  # surveyed Tiny Pueblo Dojo entrance
# /turf/Dojo on layer 1 in the supplied World (1).dmm. Entering the
# building changes scenes even though the ground beneath it is walkable.
DOORS=frozenset((x+i,y) for x,y in ((330,-50),(9,-5),(114,152),(400,186),(10,368))
                for i in (0,1))
# Crystals in Glimmering Cave: just inside the entrance, and across the only way to the town. The map cannot tell whether
# a quest has removed them, so a route may lead through, and a walk that fails there says that one still stands.
CRYSTALS=frozenset(((405,256),(394,205),(395,205)))
OPENED=set()             # those that a walk may try. Planners for long ways treat the others as shut.
# Repeated zero-distance approaches, including the stump before the
# forest crossing. Discourage only that direction, not the whole tile.
SLOW_APPROACHES={((-10,-10),"Left"),((-32,-19),"Left"),((22,107),"Right")}
TRANSIT_AREAS={"Tiny Pueblo","Mellow Meadow","Bug Bite Forest","Blue Nest Pass"}
# Field positions before incidental Meadow and Forest encounters. Encounters
# roam, so these are preferences for long travel only, never hard walls.
TRANSIT_CONTACTS=(
    ((5,37),2,2),((8,82),3,2),((21,102),2,2),((21,111),3,2),
    ((22,107),3,2),((23,121),2,1),
    # The surveyed lane at x=30 avoids two packs and a spawn at (27,130).
    ((26,127),2,1),((26,128),3,2),((27,143),1,2),((19,144),2,1),
    # The upper choke is only three tiles wide. Four fights at y=158
    # consumed over four minutes. Keep the western lane open in both directions.
    ((16,158),3,2),((15,158),1,1),((18,161),3,2),((17,166),2,2),
)


@lru_cache(maxsize=1)
def transit_risks():
    sources=spawners()
    centers=[(tile,2,.3) for group in ("MellowMeadow","BugBiteForest")
             for tile in sources.get(group,())]
    # The direct path north from the Pass cuts through a chain of
    # spawners, including the four-bird encounter near (-7,207). A soft
    # penalty keeps the same length lane available through the pinch points.
    centers.extend((tile,5,.3) for tile in sources.get("BlueNestPass",()))
    # The repeated westward stall at the forest threshold can be bypassed
    # one tile sooner for the same walking distance.
    return risk_map([*TRANSIT_CONTACTS,*centers,((9,64),0,.5)])


def group_risks(occupied):
    """Avoid the pull radius of visible groups without sealing narrow corridors."""
    centers=[]
    for point in occupied:
        count=sum(distance(point,t)<=4 for t in occupied)
        if count>=2:
            centers.append((point,min(count,4),min(count,4)))
    return risk_map(centers)


@lru_cache(maxsize=1)
def grid():
    file=Path(__file__).with_name("world-transit.npy")
    return np.load(file,allow_pickle=False) if file.is_file() else None


def state(tile):
    if tuple(tile) in DOORS:
        return 0
    if tuple(tile) in OPENED:
        return 1
    data=grid()
    x,y=tile[0]+OFF[0]-1,tile[1]+OFF[1]-1
    return int(data[y,x]) if data is not None and 0<=y<data.shape[0] and 0<=x<data.shape[1] else 0


def on_mainland(player):
    """The north shore shares its HUD label with the separately mapped southern Kove."""
    if player.scene in TRANSIT_AREAS:
        return True
    if player.scene!="Karp Kove" or getattr(player,"name",None)!="main":
        return False
    x,y=player.pos
    return (-49<=x<=-37 and 223<=y<=226 and player.pos in player.free and
            area(player.pos)=="Beach" and state(player.pos) in (1,4))


def atlas_obstacles(player):
    """A trunk can be bumped from several sides. Old contacts are soft evidence."""
    contacts=Counter()
    for (tile,key),hits in getattr(player,"wall",{}).items():
        dx,dy=STEPS[key]
        contacts[tile[0]+dx,tile[1]+dy]+=hits
    return {tile for tile,n in contacts.items() if n>=2 and tile not in player.free}


def blocked_edges(player, now):
    """Share short-lived failures between the world and fallback planners."""
    blocked=set()
    for table in (player.edge_cooldown,getattr(player,"transit_blocks",{})):
        for edge,expiry in list(table.items()):
            if expiry>now:
                blocked.add(edge)
            else:
                del table[edge]
    return blocked


def blocked_tiles(edges):
    """Two independent, recent failed approaches identify a solid tile."""
    collisions=Counter((t[0]+STEPS[k][0],t[1]+STEPS[k][1]) for t,k in edges)
    return {tile for tile,n in collisions.items() if n>=2}


def route(origin, goal, near=0, *, blocked=(), occupied=(), allow_encounter=False, verified_origin=False,
          require_clear=False, hazards=(), radius=None, surveyed=None, discouraged=(),risks=None):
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
        step=4 if (tile,key) in SLOW_APPROACHES else 1
        if nxt in discouraged:
            step+=8
        if surveyed is not None and nxt not in surveyed:
            step+=.2
        if risks:
            step+=risks.get(nxt,0)
            # Roaming packs can move. A known spawn remains dangerous on
            # every crossing, even when its neighbours have new penalties.
            if state(nxt)==4:
                step+=10
            if area(nxt)=="area":
                # Unassigned ground at the edge of the Meadow survey is a
                # poor route when a labeled corridor is available.
                step+=6
        return step
    # Prefer straight runs through walked ground on otherwise comparable paths.
    return astar(origin,goal,near,STEPS,cost,radius=radius,limit=None,turn_cost=.125 if surveyed else 0)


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


def forest_stride(player,path,occupied,hazards,blocked,observed):
    """Group only clear surveyed straightaways, never a turn or zone crossing."""
    if len(path)<6 or not getattr(player,"verified_frames",0) or getattr(player,"survey_only",False):
        return 1
    key,span=movement_run(path,4)
    count=0
    for before,tile in zip(path[:span],path[1:span+1]):
        if (tile not in player.free or state(tile)!=1 or area(tile)!="Forest"
                or tile in observed or tile in hazards or (before,key) in blocked
                or player.wall.get((before,key),0) or any(distance(tile,other)<=1 for other in occupied)):
            break
        count+=1
    return max(1,count)


def forest_turn(player,path,occupied,hazards,blocked,observed):
    """Only offer a verified one-tile bend with a clear short continuation."""
    if (len(path)<7 or area(path[0])!="Forest" or not getattr(player,"verified_frames",0)
            or getattr(player,"survey_only",False)):
        return None
    key,first=movement_run(path,2)
    if first!=1:
        return None
    second,count=movement_run(path[1:5],3)
    dx,dy=STEPS[key]
    ex,ey=STEPS[second]
    if dx*ex+dy*ey:
        return None
    def clear(before,heading,tile):
        return (tile in player.free and state(tile)==1 and area(tile)=="Forest"
                and tile not in observed and tile not in hazards and (before,heading) not in blocked
                and not player.wall.get((before,heading),0)
                and all(distance(tile,t)>2 for t in occupied))
    if not clear(path[0],key,path[1]):
        return None
    span=0
    for before,tile in zip(path[1:count+1],path[2:count+2]):
        if not clear(before,second,tile):
            break
        span+=1
    return (second,span) if span else None


def follow(player, goal, near, seconds, until=None, radius=None):
    """Keep one route across verified movement batches and replan on real changes."""
    end=time.monotonic()+seconds
    path=None
    no_motion=0
    visits={}
    relocalized=False
    retried=False
    observed=atlas_obstacles(player)
    # Preserve the direct approach to local waypoints and interaction tiles.
    # On longer journeys, prefer surveyed lanes with fewer heading changes.
    # Restarting after a fight near the Pass can put us inside the normal
    # short-chase radius while still crossing the forest to another area.
    long_trip=(distance(player.pos,goal)>24 or
               (player.scene=="Bug Bite Forest" and area(goal)=="Plains2"))
    surveyed=player.free if getattr(player,"wall",None) and long_trip else None
    # Short chases and quest interaction distances keep their direct paths.
    transit=(getattr(player,"name",None)=="main" and long_trip
             and not getattr(player,"survey_only",False))
    base_risks=transit_risks() if transit else {}
    if transit and getattr(player,"threats",None):
        # The campaign records incidental fights at their actual positions.
        # Merge that session's evidence without changing the shared map or
        # charging twice for a previous encounter at the same site.
        base_risks=base_risks.copy()
        for tile,penalty in player.heat().items():
            base_risks[tile]=max(base_risks.get(tile,0),penalty)
    recent=deque(maxlen=5)
    previous_groups={}
    failed=set()
    partial=False
    while time.monotonic()<end:
        if distance(player.pos,goal)<=near or (until and until(player)):
            return True
        verified_origin=player.pos in player.free
        origin_state=state(player.pos)
        if not on_mainland(player) or (origin_state not in (1,4) and not (origin_state==2 and verified_origin)):
            return None
        heal_detour=getattr(player,'avoid_encounters_to_heal',False) and player.scene!="Tiny Pueblo"
        occupied=set(player.foes()) if heal_detour else player.transit_occupants()
        hazards=player.transit_hazards()
        avoid=heal_detour or not player.allow_ordinary_encounter
        groups=group_risks(player.transit_occupants() if heal_detour else occupied) if transit else {}
        if (transit and player.scene=="Blue Nest Pass" and not heal_detour
                and getattr(player,"species",None) is None and occupied):
            # Ordinary wandering birds can cross narrow gaps. Penalize
            # nearby tiles without ever walking directly into an occupant.
            for cell,penalty in risk_map((t,2,3) for t in occupied).items():
                groups[cell]=max(penalty,groups.get(cell,0))
        if path and groups!=previous_groups and any(groups.get(t,0)>previous_groups.get(t,0) for t in path[1:7]):
            path=None
        previous_groups=groups
        if path and (not hazards.isdisjoint(path[1:6]) or
                     (avoid and not occupied.isdisjoint(path[1:6]))):
            path=None
        if path is None:
            blocked=blocked_edges(player,time.monotonic()) | failed
            hazards=hazards.union(blocked_tiles(blocked))
            if groups:
                hazards.update(t for t in occupied if t in groups)
            risks=base_risks
            if groups or recent:
                risks=base_risks.copy()
                for tile,extra in groups.items():
                    risks[tile]=risks.get(tile,0)+extra
                # A wandering pack can briefly move across the selected lane.
                # Prefer a side step over immediately retracing the last batch,
                # but preserve a retreat when the only safe exit is behind us.
                for tile in recent:
                    risks[tile]=risks.get(tile,0)+2
            path=route(player.pos,goal,near,blocked=blocked,occupied=occupied,
                       allow_encounter=player.allow_ordinary_encounter,verified_origin=verified_origin,
                       require_clear=heal_detour,hazards=hazards,radius=radius,
                       surveyed=surveyed,discouraged=observed,risks=risks)
            if path is None:
                # A late report or short respawn input lock can close the only
                # exit. Recheck once, preserving hazards and other blocked edges.
                if no_motion and not retried and hasattr(player,"fix") and time.monotonic()+.25<end:
                    retried=True
                    time.sleep(.25)
                    if until and until(player):
                        return True
                    old=player.pos
                    if not relocalized:
                        player.fix((old,),post_battle=True)
                        relocalized=True
                    if player.pos==old:
                        for edge in list(failed):
                            if edge[0]==old and visits[edge]==1:
                                player.edge_cooldown.pop(edge,None)
                                player.transit_blocks.pop(edge,None)
                                failed.remove(edge)
                        partial=True
                    else:
                        no_motion=0
                    continue
                return False
            player.emit("world route planned",origin=player.pos,goal=goal,steps=len(path)-1)
        # Stop at the first mapped area change. The new view needs to be
        # matched before another batch can use its position or sightings.
        cap=2 if (heal_detour and occupied) or player.scene in ("Blue Nest Pass","Karp Kove") else 5
        if player.scene=="Bug Bite Forest":
            cap=(1 if no_motion or partial or heal_detour else
                 forest_stride(player,path,occupied,hazards,blocked,observed))
        if getattr(player,"shore_travel",False) and not heal_detour and not no_motion:
            # Only batch surveyed, straight, unoccupied ground. A partial
            # batch or blocked edge triggers the same fresh route check below.
            direction,span=movement_run(path,4)
            ahead=path[1:span+1]
            if (span>1 and all(state(tile)==1 for tile in ahead) and player.clear(ahead)
                    and all(area(tile)==area(player.pos) for tile in ahead)):
                cap=span
        if groups and any(t in groups for t in path[1:cap+1]):
            cap=1
        corner=None
        if (transit and player.scene=="Bug Bite Forest" and hasattr(player,"step_turn")
                and not (partial or no_motion or heal_detour)
                and not any(t in groups for t in path[1:5])):
            corner=forest_turn(player,path,occupied,hazards,blocked,observed)
        key,count=movement_run(path,1 if partial else cap)
        partial=False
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
            failed.add(edge)
            path=None
            continue
        visits[edge]=visits.get(edge,0)+1
        started=time.monotonic()
        if corner:
            sent=player.step_turn(key,*corner)
            count+=sent
            if sent:
                player.emit("world route turn",source=origin,direction=key,
                            next_direction=corner[0],next_steps=sent,tile=player.pos)
        else:
            player.step(key,count)
        player.emit("world route batch",source=origin,tile=player.pos,steps=count,direction=key,
                    seconds=round(time.monotonic()-started,3))
        if player.scene!=scene:
            recent.clear()
            path=None
            no_motion=0
            continue
        if player.pos==origin:
            player.transit_blocks[edge]=time.monotonic()+(2 if player.scene=="Tiny Pueblo" else 8)
            failed.add(edge)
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
            player.transit_blocks.pop(edge,None)
            failed.discard(edge)
            if player.pos in path[1:count+1]:
                index=path.index(player.pos,1,count+1)
                # A short batch is still progress. Probe the next tile once
                # before blacklisting an otherwise passable corridor.
                partial=index<count
                if transit:
                    recent.extend(path[:index])
                path=path[index:]
            else:
                recent.clear()
                path=None
    return distance(player.pos,goal)<=near or bool(until and until(player))
