"""Current visible legality is mandatory. Predictions only order legal choices."""
from dataclasses import dataclass
import time


@dataclass(frozen=True)
class Option:
    tile: tuple
    impact: tuple
    score: tuple


def legal_aims(scene, *, painted, visible, blocked=(), denied=(), policy="hostile",
               effect=((0,0),), allow_friendly=False, preferred=(), cost=0, objectives=()):
    if not scene.actor or scene.hold or not effect:
        return []
    result=[]
    center=scene.actor.unit.tile
    visible=set(visible)
    for tile in set(painted).intersection(visible).difference(blocked,denied):
        t=scene.at(tile)
        if not t and any(x.unit.tile==tile for x in scene.units):
            continue
        if policy=="hostile":
            if not t or t.unit.side!="hostile":continue
        elif policy=="self":
            if tile!=center:continue
        elif policy=="ally":
            if not t or t.unit.side!="friendly" or tile==center:continue
        elif policy=="empty":
            if t:continue
        elif policy!="area":continue
        impact={(tile[0]+du,tile[1]+dv) for du,dv in effect}
        if not impact<=visible:continue
        affected=[u for u in scene.units if u.unit.tile in impact]
        if any(not u.confirmed or u.unit.side=="unknown" for u in affected):continue
        if policy not in ("ally","self") and not allow_friendly and any(u.unit.side=="friendly" for u in affected):
            continue
        hits=sum(u.unit.side=="hostile" for u in affected)
        if policy=="area" and not hits:continue
        distance=abs(center[0]-tile[0])+abs(center[1]-tile[1])
        score=(-int(tile in objectives),-hits,cost,-int(tile in preferred),distance,tile)
        result.append(Option(tile,tuple(sorted(impact)),score))
    return sorted(result,key=lambda item:item.score)


def casting_positions(reachable,blocked,targets,offsets):
    return sorted(tile for tile in set(reachable)-set(blocked)
                  if any((tile[0]+x,tile[1]+y) in targets for x,y in offsets))


def dispatch(lease, fresh, allowed, sink, *, clock=time.monotonic):
    if not lease:return "no-lease"
    reason=lease.check(fresh,clock())
    if reason:return reason
    if not allowed:return "current-denial"
    sink()
    return "dispatched"
