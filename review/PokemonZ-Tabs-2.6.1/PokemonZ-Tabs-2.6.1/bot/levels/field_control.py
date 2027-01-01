"""Field candidates need contemporary world evidence in addition to sprite matches."""
from scene_state import ActionLease, Detection, SceneTracker, Grid
from live_scene import snapshot
from move_index import index
from action_policy import dispatch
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


def same_tile(points, tile):
    """Match a single animated sprite by its ground tile, never by scan order."""
    matches=[(x,y) for x,y in set(points) if Grid().tile((x+4,y+15),.48)==tile]
    return matches[0] if len(matches)==1 else None


def field_click(frame,point,points,scan,stop,*,approach=None):
    """Click only a confirmed wild marker. A label-free encounter can be approached on foot.

    The callback queues a path search, never a target click. A neutral, friendly,
    conflicting or moving contact invalidates the action, even on the last frame.
    """
    import fast_io, tabs_io, play
    if not play.TABS:
        fast_io.click(*point)
        return True
    tracker=SceneTracker()
    hud=frame.info.get("hud",{})
    window=hud.get("combatSession")
    tile=Grid().tile((point[0]+4,point[1]+15),.48)
    if not tile or tile==(0,0) or not window or stop():return False
    unmarked=True
    def read(im,seen):
        nonlocal unmarked
        pos=same_tile(seen,tile)
        now=im.info.get("hud",{})
        if (not pos or stop() or now.get("combatSession")!=window
                or now.get("map")!=hud.get("map") or now.get("ok") or now.get("chooser")):
            return None,None
        marks=tabs_io.call("field_markers")
        nearby=[side for x,y,side in marks if abs(pos[0]-x)<=29 and -22<=pos[1]-y<=50]
        if nearby:
            if any(side!="hostile" for side in nearby):
                return None,None
            unmarked=False
        scene=snapshot(tracker,im,index(),window=window,extra=detections(seen,marks))[0]
        if scene.mode!="field":
            return None,None
        return scene,pos

    def next_capture(previous):
        # Windows Python 3.12 can timestamp two reads in one 15.6 ms tick.
        # Wait for a real new capture without changing a recorded timestamp.
        if previous.captured>=time.monotonic():
            time.sleep(.017)
        return fast_io.snap()

    initial,_=read(frame,points)
    if initial is None:return False
    check=next_capture(initial)
    scene,_=read(check,scan(check))
    if not scene or scene.hold:return False
    target=scene.at(tile)
    marked=bool(target and target.unit.side=="hostile")
    if not marked and (approach is None or not unmarked):return False
    lease=ActionLease.issue(scene,target=tile if marked else None)
    final=next_capture(scene)
    fresh,latest=read(final,scan(final))
    if not fresh or stop():return False
    if marked:
        return dispatch(lease,fresh,True,lambda:fast_io.click(*latest))=="dispatched"
    if unmarked:
        dispatch(lease,fresh,True,lambda:approach(latest))
    return False
