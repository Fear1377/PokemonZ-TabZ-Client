import time

import numpy as np

import fast_io
from play import karp_vision, roster
from lighting import normalize
from kove_memory import displacement, terrain
from navigation import astar, distance
import world_routing
from world_routing import STEPS

DIRECTIONS=("Up","Right","Down","Left")
OPPOSITE={"Up":"Down","Right":"Left","Down":"Up","Left":"Right"}


class FieldSearch:
    """Track verified movement, blocked exits and failed clicks within one field search."""
    def __init__(self, heading=None):
        self.tile=(0,0)
        self.visits={self.tile:1}
        self.heading=heading
        self.blocked={}
        self.failed_moves=0
        self.uncertain_moves=0
        self.tried=[]

    def observe(self,key,steps,previous,current,now):
        if steps is None and np.abs(current-previous).mean()<1.2:
            steps=0
        if steps:
            self.failed_moves=0
            self.uncertain_moves=0
            self.tried.clear()
            dx,dy=STEPS[key]
            for _ in range(steps):
                self.tile=(self.tile[0]+dx,self.tile[1]+dy)
                self.visits[self.tile]=self.visits.get(self.tile,0)+1
            if self.visits[self.tile]>=3:
                # Break an A-B-A-B chase even when each step succeeded.
                self.blocked[self.tile,OPPOSITE[key]]=now+3
            return
        if steps is None:
            # An animation may change pixels while the player is pinned against a tree.
            self.uncertain_moves+=1
            if self.uncertain_moves<3:
                self.tried.clear()
                return
        self.uncertain_moves=0
        self.blocked[self.tile,key]=now+3
        self.failed_moves+=1

    def available(self,now):
        return [key for key in DIRECTIONS if self.blocked.get((self.tile,key),0)<=now]

    def next_direction(self,available):
        def preference(key):
            dx,dy=STEPS[key]
            ahead=(self.tile[0]+dx,self.tile[1]+dy)
            return self.visits.get(ahead,0),key!=self.heading
        return min(available,key=preference)

    def clicked(self,x,y):
        return any(abs(x-px)+abs(y-py)<=15 for px,py in self.tried)

    def chase(self,point,available,now,*,origin=None,denied=(),obstacles=()):
        """Route to an adjacent interaction square, even if the first step goes away.

        Local coordinates survive verified camera translations. Use the world
        grid only when a separate atlas match has anchored the current frame.
        """
        x,y=point
        dx,dy=(x-476)/64,(y-241)/32
        goal=self.tile[0]+round(dx+dy),self.tile[1]+round(dx-dy)
        gap=distance(self.tile,goal)
        if not gap or not available:
            return None
        zone=world_routing.area(origin) if origin is not None else None
        # A missed step may be a moving occupant. Prefer a different tile
        # without permanently sealing it off from every approach.
        bumps={(p[0]+STEPS[k][0],p[1]+STEPS[k][1])
               for (p,k),expires in self.blocked.items() if expires>now}
        def cost(tile,key,nxt):
            if tile==self.tile and key not in available:
                return None
            if self.blocked.get((tile,key),0)>now:
                return None
            penalty=4 if nxt in bumps else 0
            if origin is not None:
                target=origin[0]+nxt[0]-self.tile[0],origin[1]+nxt[1]-self.tile[1]
                ox,oy=STEPS[key]
                edge=((target[0]-ox,target[1]-oy),key)
                if edge in denied or edge==world_routing.BAD_EDGE or world_routing.state(target) not in (1,4):
                    return None
                if zone and world_routing.area(target)!=zone:
                    return None
                if target in obstacles:
                    penalty+=8
            return 1+penalty+min(3,self.visits.get(nxt,0))
        path=astar(self.tile,goal,int(gap>1),STEPS,cost,radius=gap+4,limit=700,turn_cost=.125)
        if not path or len(path)>gap+7:
            return None
        key,count=world_routing.movement_run(path,3)
        return len(path)-1,count,key


def fish(im):
    a=np.asarray(im).astype('int16')[:448];r,g,bb=a[:,:,0],a[:,:,1],a[:,:,2]
    m=(r>75)&(r>g*2.12)&(r-bb>54)&(g>8);m[:24]=0;m[:260,830:]=0;m[320:,:69]=0;m[382:,:355]=0
    ys,xs=np.where(m); group=[]
    while len(xs):
        j=len(xs)//2;x,y=xs[j],ys[j]
        ids=(abs(xs-x)<19)&(abs(ys-y)<16)
        xx,yy=xs[ids],ys[ids]
        if 22<=len(xx)<=220 and 6<=np.ptp(xx)<=31 and 4<=np.ptp(yy)<=27:
            group.append((int(xx.mean()),int(yy.mean())))
        ys,xs=ys[~ids],xs[~ids]
    return group
def movement(x,y):
    dx,dy=x-476,y-241
    u,v=(dx/32+dy/16)/2,(dx/32-dy/16)/2
    return sorted([(abs(u),'Right' if u>0 else 'Left'),(abs(v),'Up' if v>0 else 'Down')],reverse=True)


def tile_distance(point):
    return sum(tiles for tiles,_ in movement(*point))


def target_points(frame, species):
    if species == "magikarp":
        return fish(frame)
    if species is None:
        points=fish(frame)
        for foe in karp_vision.read(normalize(frame))["wild"]:
            point=(foe["x"],foe["y"])
            if foe["kind"] in ("magikarp","feebas") and all(abs(x-point[0])+abs(y-point[1])>16 for x,y in points):
                points.append(point)
        return points
    return [(foe["x"],foe["y"]) for foe in karp_vision.read(normalize(frame))["wild"]
            if foe["kind"]==species]


def run(initial=None,memory=None,context=None,species=None,*,stopped=lambda:False):
    start=time.monotonic()
    limit=start+30
    empty_until=start+20
    frame=initial
    recent_entry=bool(context and context.get("recentCoastEntry"))
    attempt=(context or {}).get("searchAttempt",0)
    search=FieldSearch(("Down","Left","Right")[attempt%3])
    avoid_north_until=start+5 if recent_entry else start
    last_step=None
    visited=set()
    landmark=None
    visible_pack=None
    xp_log=()
    border_recoveries=0

    def entered_battle():
        if context is not None:
            context.update(approachSeconds=round(time.monotonic()-start,3),landmark=landmark,
                           visiblePack=visible_pack,xpLog=xp_log)
        print('entered live battle',flush=True)
        return True

    while time.monotonic()<limit and not stopped():
        if frame is None:
            frame=fast_io.snap()
        if roster(frame):
            return entered_battle()
        hud=frame.info.get("hud",{})
        area=hud.get("map")
        if area and area!="Karp Kove":
            if area!='Mellow Meadow' or last_step is None or border_recoveries>=2 or stopped():
                return False
            key,_,origin,forward_hold=last_step
            if memory is not None:
                memory.mark_border(origin,key)
            border_recoveries+=1
            last_step=None
            fast_io.move(OPPOSITE[key],min(.66,max(.24,forward_hold+.10)))
            until=min(limit,time.monotonic()+1.5)
            while time.monotonic()<until and not stopped():
                frame=fast_io.snap()
                if roster(frame):
                    return entered_battle()
                if frame.info.get('hud',{}).get('map')=='Karp Kove':
                    search=FieldSearch("Down")
                    search.blocked[search.tile,key]=time.monotonic()+3
                    avoid_north_until=time.monotonic()+10
                    break
                time.sleep(.08)
            else:
                return False
            continue
        if hud.get("xpLog"):
            xp_log=hud["xpLog"]
        now=time.monotonic()
        view=terrain(frame)
        landmark=memory.locate(view) if memory is not None and area=="Karp Kove" else None
        visited.add(landmark)
        if last_step is not None:
            key,previous,origin,_=last_step
            steps=displacement(previous,view,key)
            if (steps==0 or (steps is None and np.abs(view-previous).mean()<1.2)) and not stopped():
                # The first image after a posted key can still show the old position.
                # Confirm a failure once before banning an edge or changing direction.
                updated=fast_io.snap()
                if roster(updated):
                    return entered_battle()
                if updated.info.get("hud",{}).get("map")!=area:
                    frame=updated
                    continue
                frame=updated
                view=terrain(frame)
                steps=displacement(previous,view,key)
                if memory is not None and area=="Karp Kove":
                    landmark=memory.locate(view)
                    visited.add(landmark)
            search.observe(key,steps,previous,view,now)
            if memory is not None:
                memory.observe(origin,landmark,key,steps)
            last_step=None
        points=target_points(frame,species)
        sightings=sorted((point for point in points if tile_distance(point)>.55),key=tile_distance)
        if sightings:
            empty_until=now+20
        elif now>=empty_until:
            return False
        available=search.available(now)
        if now<avoid_north_until and "Up" in available:
            available.remove("Up")
        if memory is not None:
            # Past landmarks can be stale. Always honor current blocked-step evidence.
            available=[key for key in available if not memory.blocked(landmark,key)] or available
        step=None
        recheck=False
        for x,y in sightings:
            if search.clicked(x,y):
                continue
            if abs(x-476)<64 and abs(y-241)<37:
                if stopped():
                    return False
                if memory is not None:
                    visible_pack=memory.pack_size(sightings,(x,y))
                from field_control import field_click
                walk=[]
                if not field_click(frame,(x,y),points,lambda im:target_points(im,species),stopped,
                                   approach=walk.append):
                    if walk:
                        plan=search.chase(walk[0],available,now)
                        if plan:
                            step=(1,plan[2])
                            break
                    search.tried.append((x,y))
                    time.sleep(.12)
                    frame=None
                    recheck=True
                    break
                search.tried.append((x,y))
                until=min(limit,time.monotonic()+.35)
                while time.monotonic()<until and not stopped():
                    frame=fast_io.snap()
                    if roster(frame):return entered_battle()
                    time.sleep(.025)
                visible_pack=None
                recheck=True
                break
            if search.blocked:
                plan=search.chase((x,y),available,now)
                step=plan[1:] if plan else None
            else:
                step=next(((tiles,key) for tiles,key in movement(x,y)
                           if tiles>.35 and key in available),None)
            if step:
                break
        if recheck:
            continue
        if stopped() or search.failed_moves>=6:
            return False
        if step is None:
            if not available:
                frame=None
                time.sleep(.08)
                continue
            key=memory.scout(landmark,visited,available) if memory is not None else None
            if key not in available:
                key=search.next_direction(available)
            step=(2.5,key)
        tiles,key=step
        search.heading=key
        hold=max(.09,min(.60,(tiles-.25)*.14))
        last_step=key,view,landmark,hold
        fast_io.move(key,hold)
        frame=None
    return False
if __name__=='__main__':print('outcome:',run())
