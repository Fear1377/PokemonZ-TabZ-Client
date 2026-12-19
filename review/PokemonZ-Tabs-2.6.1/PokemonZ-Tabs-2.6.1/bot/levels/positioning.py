from collections import deque
import numpy as np
from karp_vision import mask_for
from move_footprint import GRASS_MOVE, SAND_MOVE
from precise_hit import grid_origin


def path_step(frame, player, target, avoid, mp):
    """Choose the first key of the shortest observed path into a cardinal cast tile."""
    a=np.asarray(frame)
    x0,y0=grid_origin(player)
    moves=[("Right",1,0),("Up",0,-1),("Left",-1,0),("Down",0,1)]
    queue=deque([((0,0),[])])
    seen={(0,0)}
    candidates=[]
    start_dist=abs(target[0])+abs(target[1])
    while queue:
        (u,v),path=queue.popleft()
        if len(path)>=min(mp if mp is not None else 3,4):continue
        for key,du,dv in moves:
            if not path and key in avoid:continue
            pos=nu,nv=u+du,v+dv
            if pos in seen or pos==target:continue
            x,y=x0+32*(nu-nv),y0+16*(nu+nv)
            if not (15<=x<=813 and 40<=y<=386):continue
            zone=a[y-6:y+7,x-10:x+11]
            if mask_for(zone,GRASS_MOVE+SAND_MOVE).mean()<.20:continue
            seen.add(pos)
            new=path+[key]
            d=abs(nu-target[0])+abs(nv-target[1])
            if d<start_dist:candidates.append((d,len(new),new[0]))
            queue.append((pos,new))
    return min(candidates)[2] if candidates else None
