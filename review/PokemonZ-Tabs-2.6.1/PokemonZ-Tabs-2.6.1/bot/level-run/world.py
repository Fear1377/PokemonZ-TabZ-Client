"""The game's own map (Downloads/World.dmm, z=1), in our tile numbers: our tile = world tile - (67,99).

grid: 1 walkable, 2 blocked (wall, water, NPC, boss), 0 off the map.
areas: the map's area for each tile (Pueblito = Tiny Pueblo, Plains1 = Mellow Meadow, Forest = Bug Bite Forest,
       Plains2 = Blue Nest Pass, Beach = Karp Kove and the Pass beach).
spawners: wild Pokemon come from fixed spawner tiles; our 1,000+ logged fights put 90% of them within 5 tiles of one
          (11 in the Meadow), so a route can keep clear of them or head straight for them.

Routing modes, set with set_mode() (nav.route reads cost()):
  'avoid'  - keep clear of every spawner and boss: errands, hand-ins, long trips
  'engage' - spawners of the named groups cost nothing extra; others are avoided
  None     - plain shortest path on the real walls
"""
import json,pathlib
from functools import lru_cache
import numpy as np
OFF=(67,99); HERE=pathlib.Path(__file__).parent
_W=_A=_P=None
RADIUS={'MellowMeadow':9,'default':5}
BOSS_BERTH=4
def grid():
    global _W
    if _W is None:
        f=HERE/'world-grid.npy'; _W=np.load(f) if f.exists() else False
    return _W
def _poi():
    global _P,_A
    if _P is None:
        f=HERE/'world-poi.json'; _P=json.loads(f.read_text(encoding='utf-8')) if f.exists() else {'poi':[],'areas':[]}
        f=HERE/'world-areas.npy'; _A=np.load(f) if f.exists() else False
    return _P
def _w(t): return t[0]+OFF[0],t[1]+OFF[1]
def state(t):
    W=grid()
    if W is False: return 0
    x,y=_w(t)
    return int(W[x,y]) if 0<=x<W.shape[0] and 0<=y<W.shape[1] else 0
def area(t):
    P=_poi()
    if _A is False: return None
    x,y=_w(t)
    return P['areas'][int(_A[x,y])] if 0<=x<_A.shape[0] and 0<=y<_A.shape[1] else None
def poi(kind=None):
    return [(p['kind'],tuple(p['tile']),p['area']) for p in _poi()['poi'] if kind is None or kind in p['kind']]
def spawners(group=None):
    """{group: [tiles]}; group is the map's name, e.g. BlueNestPass, BugBiteForest, MellowMeadow, KarpCove."""
    out={}
    for k,t,a in poi('/mob/Enemies/Regular/'):
        gname=k.split('/')[-1]
        if group is None or gname==group: out.setdefault(gname,[]).append(t)
    return out
def bosses(): return [(k.split('/')[-1],t) for k,t,a in poi('/mob/Enemies/') if '/Regular/' not in k]
def npc(name):
    """Tiles of an NPC by name, e.g. npc('Wailmer'), npc('MayorLickylicky'), npc('Happiny')."""
    return [t for k,t,a in poi('/NPC/') if k.split('/')[-1]==name or name in k]

@lru_cache(maxsize=1)
def source_hazards():
    file=HERE/'world-source-hazards.json'
    if not file.exists():
        return frozenset()
    return frozenset(tuple(tile) for tile in json.loads(file.read_text(encoding='utf-8')))

@lru_cache(maxsize=1)
def _resource_sites():
    file=HERE/'world-resource-sites.json'
    if not file.exists():
        return {}
    return {kind:tuple(tuple(tile) for tile in points) for kind,points in json.loads(file.read_text(encoding='utf-8')).items()}

def source_resources(area, resource):
    return _resource_sites().get(f'{area}:{resource}',())

_mode=None; _engage=set(); _cost=None
def set_mode(mode=None,engage=()):
    """'avoid', 'engage' (with groups to allow) or None."""
    global _mode,_engage,_cost
    _mode=mode; _engage=set(engage); _cost=None
def _build():
    c={}
    if _mode is None: return c
    for gname,tiles in spawners().items():
        if _mode=='engage' and gname in _engage: continue
        r=RADIUS.get(gname,RADIUS['default'])
        for (a,b) in tiles:
            for i in range(-r,r+1):
                for j in range(-r,r+1):
                    d=abs(i)+abs(j)
                    if d<=r: c[(a+i,b+j)]=max(c.get((a+i,b+j),0),(r+1-d)*2)
    for _,(a,b) in bosses():
        for i in range(-BOSS_BERTH,BOSS_BERTH+1):
            for j in range(-BOSS_BERTH,BOSS_BERTH+1):
                c[(a+i,b+j)]=max(c.get((a+i,b+j),0),40)
    return c
def cost(t):
    """Extra cost of stepping on tile t under the current mode."""
    global _cost
    if _mode is None: return 0
    if _cost is None: _cost=_build()
    return _cost.get(t,0)

import os as _os
_e=_os.environ.get('PZ_WORLD','')      # e.g. "avoid" or "engage:BugBiteForest,MellowMeadow"
if _e: set_mode(_e.split(':')[0],(_e.split(':')[1].split(',') if ':' in _e else ()))
