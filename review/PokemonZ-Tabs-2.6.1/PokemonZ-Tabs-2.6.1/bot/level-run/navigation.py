"""Bounded route costs and progress on a verified route."""
from dataclasses import dataclass
import heapq
import itertools


def distance(a, b):
    return abs(a[0]-b[0]) + abs(a[1]-b[1])


def corridor_entry(tiles, position, index, back=5, ahead=24, radius=7):
    first = max(0, index-back)
    last = min(len(tiles), index+ahead+1)
    viable = [i for i in range(first,last) if distance(tiles[i],position)<=radius]
    return min(viable,key=lambda i:(distance(tiles[i],position),-i),default=None)


@dataclass
class Corridor:
    tiles: tuple
    index: int = 0
    distance_at_entry: int = 12

    def initialize(self, position):
        self.index = min(range(len(self.tiles)),key=lambda i:(distance(self.tiles[i],position),-i))

    def target(self, position, stride=5):
        entry = corridor_entry(self.tiles, position, self.index, radius=self.distance_at_entry)
        if entry is None:
            return None
        if self.tiles[entry] == position:
            self.index = max(self.index,entry)
            return self.tiles[min(len(self.tiles)-1, self.index+stride)]
        # Rejoin first. Brief drift cannot move the route checkpoint backward.
        return self.tiles[entry]


def astar(origin, goal, near, neighbors, cost, *, radius=None, limit=8500, turn_cost=1):
    """Use a consistent lower bound. The optimal open tile may require a small detour."""
    if distance(origin,goal) <= near:
        return [origin]
    tie = itertools.count()
    start = origin,None
    pending = [(distance(origin,goal), 0, next(tie), start)]
    best = {start:0}
    previous = {}
    expanded = 0
    while pending and (limit is None or expanded<limit):
        _, spent, _, node = heapq.heappop(pending)
        if best[node]!=spent:
            continue
        tile, heading = node
        expanded += 1
        if distance(tile,goal)<=near:
            out = [tile]
            while node in previous:
                node=previous[node]
                out.append(node[0])
            return out[::-1]
        for key,(dx,dy) in neighbors.items():
            nxt = tile[0]+dx,tile[1]+dy
            if radius is not None and distance(nxt,origin)>radius:
                continue
            weight = cost(tile,key,nxt)
            if weight is None:
                continue
            candidate = nxt,key if turn_cost else None
            total = spent+weight+(turn_cost if heading and key!=heading else 0)
            if total>=best.get(candidate,float('inf')):
                continue
            best[candidate] = total
            previous[candidate] = node
            lower_bound = max(0,distance(nxt,goal)-near)
            heapq.heappush(pending,(total+lower_bound,total,next(tie),candidate))
    return None


def risk_map(centers):
    penalty = {}
    for center, radius, weight in centers:
        for r in range(-radius,radius+1):
            for u in range(-radius,radius+1):
                gap = abs(r)+abs(u)
                if gap<=radius:
                    tile = center[0]+r,center[1]+u
                    penalty[tile] = min(45,penalty.get(tile,0)+weight*(radius-gap+1))
    return penalty
