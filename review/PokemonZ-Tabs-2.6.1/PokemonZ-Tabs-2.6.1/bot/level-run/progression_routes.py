"""Offline, read-only mainland itineraries. All coordinates are trainer tiles on z=1.

Examples from level-run:
    python progression_routes.py --start 14 174 --npc Lapras --area Ocean
    python progression_routes.py --start -37 226 --npc Wailmer --area Ocean --tiles
    python progression_routes.py --start -42 379 --verified-origin --npc Manaphy

This tool never sends input. Stop and verify each crossing, NPC or landing
in the game. The supplied map cannot establish dialogue, permissions or fares.
"""
import argparse
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from scipy.ndimage import label

import world
import world_routing as routes


HERE=Path(__file__).resolve().parent


@lru_cache(maxsize=1)
def components():
    """Connected floor only. Doors, bosses and teleporters are separate checkpoints."""
    grid=routes.grid()
    if grid is None:
        raise ValueError("world-transit.npy is required.")
    floor=np.isin(grid,(1,4))
    for x,y in routes.DOORS:
        floor[y+world.OFF[1]-1,x+world.OFF[0]-1]=False
    return label(floor)[0]


def component(tile):
    if routes.state(tile) not in (1,4):
        return 0
    x,y=world._w(tile)
    return int(components()[y-1,x-1])


def neighbors(tile):
    for dx,dy in routes.STEPS.values():
        yield tile[0]+dx,tile[1]+dy


def normalize(name):
    return "".join(c for c in name.casefold() if c.isalnum())


@lru_cache(maxsize=1)
def npc_catalog():
    # world-poi.json is a smaller encounter survey. The source zone file
    # includes quest givers, service NPCs and the same NPC on different maps.
    data=json.loads((HERE/"world-zones.json").read_text(encoding="utf-8"))
    rows=[(p["name"],p,"quest") for p in data["questGivers"]]
    rows.extend((name,p,"service") for name,group in data["services"].items() for p in group)
    return tuple(dict(name=name,kind=kind,area=p["area"],tile=tuple(p["bot"]))
                 for name,p,kind in rows if p["z"]==1 and p.get("bot"))


def stands(tile,radius):
    for x in range(tile[0]-radius,tile[0]+radius+1):
        for y in range(tile[1]-radius,tile[1]+radius+1):
            if max(abs(x-tile[0]),abs(y-tile[1]))==radius and routes.state((x,y)) in (1,4):
                yield x,y


def batches(path):
    """Split at both map boundaries and heading changes. Never batch through a gate."""
    i=0
    while i+1<len(path):
        first=path[i]
        zone=world.area(first)
        cap=1 if zone=="Forest" else 2 if zone=="Plains2" else 5
        key,count=routes.movement_run(path[i:i+cap+1],cap)
        for j in range(1,count+1):
            if world.area(path[i+j])!=zone:
                count=j
                break
        i+=count
        landing=path[i]
        change=world.area(landing)!=zone
        yield dict(start=first,direction=key,steps=count,end=landing,area=zone,
                   verifyArea=world.area(landing) if change else None)


def itinerary(start,*,npc=None,area=None,goal=None,reach=2,blocked=(),verified_origin=False,tiles=False):
    """Prefer the closest interaction ring, then a straight-on stand and shorter walk."""
    start=tuple(start)
    if bool(npc)==(goal is not None):
        raise ValueError("Specify one NPC or one destination tile.")
    if not 1<=reach<=5:
        raise ValueError("NPC reach must be 1 to 5 tiles.")
    blocked=set(map(tuple,blocked))
    if start in blocked:
        raise ValueError("The starting tile cannot be marked blocked.")
    if component(start):
        origin_components={component(start)}
    elif verified_origin and routes.state(start)==2:
        origin_components={component(t) for t in neighbors(start)}-{0}
    else:
        raise ValueError("Start on verified ground. Use --verified-origin only for an observed spawn or landing.")
    if npc:
        destinations=[p for p in npc_catalog() if normalize(p["name"])==normalize(npc)
                      and (not area or normalize(area)==normalize(p["area"]))]
        if not destinations:
            raise ValueError("No matching layer-1 NPC in world-zones.json.")
    else:
        destinations=[dict(tile=tuple(goal),kind="tile",area=world.area(goal))]
    for ring in (range(1,reach+1) if npc else [0]):
        options=[]
        for target in destinations:
            point=target["tile"]
            for stand in stands(point,ring):
                if stand in blocked or component(stand) not in origin_components:
                    continue
                path=routes.route(start,stand,hazards=blocked,verified_origin=verified_origin)
                if path:
                    options.append((len(path),routes.distance(stand,point),stand,path,target))
        if options:
            size,delta,stand,path,target=min(options,key=lambda o:(o[1],o[0],o[2]))
            commands=list(batches(path))
            result=dict(layer=1,coordinateSystem="trainer",start=start,stand=stand,target=target,
                        steps=size-1,rangeChebyshev=ring,rangeManhattan=delta,
                        crossingChecks=[m for m in commands if m["verifyArea"]],
                        batches=commands,arrival="Verify NPC and dialogue" if npc else "Verify landing")
            if tiles:
                result["tiles"]=path
            return result
    raise ValueError("No verified walkable approach. Check terrain, interaction distance or a required transfer.")


def main():
    parser=argparse.ArgumentParser(description=__doc__,formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--start",nargs=2,type=int,required=True,metavar=("X","Y"))
    group=parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--npc")
    group.add_argument("--goal",nargs=2,type=int,metavar=("X","Y"))
    parser.add_argument("--area",help="Source area of the NPC, such as Ocean or Azul")
    parser.add_argument("--reach",type=int,default=2,help="Maximum Chebyshev distance for a candidate stand")
    parser.add_argument("--block",dest="blocked",nargs=2,type=int,action="append",default=[],metavar=("X","Y"))
    parser.add_argument("--verified-origin",action="store_true")
    parser.add_argument("--tiles",action="store_true")
    args=parser.parse_args()
    try:
        result=itinerary(**vars(args))
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result,ensure_ascii=False,indent=2))


if __name__=="__main__":
    main()
