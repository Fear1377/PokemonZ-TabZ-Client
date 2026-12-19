"""Field candidates need contemporary world evidence in addition to sprite matches."""
from scene_state import ActionLease, Detection, SceneTracker, Grid
from live_scene import snapshot
from move_index import index
from action_policy import dispatch
import os
import time


def detections(points,markers):
    # A marker has to identify exactly one nearby sprite. A name, palette,
    # similarity to a stored party member or an old click is never enough.
    grid=Grid()
    candidates=list(dict.fromkeys(points))
    result=[]
    for x,y in candidates:
        tile=grid.tile((x+4,y+15),.48)
        if tile is None or tile==(0,0):continue
        sides=set()
        for mx,my,side in markers:
            near=[p for p in candidates if abs(p[0]-mx)<=29 and -22<=p[1]-my<=50]
            if near==[(x,y)]:sides.add(side)
        side=next(iter(sides)) if len(sides)==1 else "unknown"
        result.append(Detection(tile,side,"marker-"+side,positive=side!="unknown",
                                kind={"hostile":"wild","friendly":"party","neutral":"npc"}.get(side,"unknown")))
    return result


def field_click(frame,point,points,scan,stop):
    import fast_io, tabs_io, play
    if not play.TABS:
        fast_io.click(*point)
        return True
    tracker=SceneTracker()
    window=frame.info.get("hud",{}).get("combatSession")
    tile=Grid().tile((point[0]+4,point[1]+15),.48)
    if not tile or tile==(0,0) or not window or stop():return False
    def read(im,seen):
        marks=tabs_io.call("field_markers")
        return snapshot(tracker,im,index(),window=im.info.get("hud",{}).get("combatSession"),
                        extra=detections(seen,marks))[0]
    read(frame,points)
    check=fast_io.snap()
    current=scan(check)
    if stop() or point not in current:return False
    scene=read(check,current)
    target=scene.at(tile)
    if not target or target.unit.side!="hostile" or scene.mode!="field":return False
    lease=ActionLease.issue(scene,target=tile)
    final=fast_io.snap()
    candidates=scan(final)
    fresh=read(final,candidates)
    allowed=point in candidates and fresh.mode=="field" and not stop()
    return dispatch(lease,fresh,allowed,lambda:fast_io.click(*point))=="dispatched"
