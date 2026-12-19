"""Ephemeral scene and input ownership. No pixels or names are serialized here."""
from dataclasses import dataclass, replace
import itertools
import time

Tile = tuple[int,int]
MAX_AGE = .55


@dataclass(frozen=True)
class Grid:
    origin: Tile = (480,256)
    step: Tile = (32,16)
    viewport: Tile = (960,608)

    def pixel(self, tile):
        u,v=tile
        return self.origin[0]+self.step[0]*(u-v), self.origin[1]+self.step[1]*(u+v)

    def tile(self, point, tolerance=.4):
        x=(point[0]-self.origin[0])/self.step[0]
        y=(point[1]-self.origin[1])/self.step[1]
        a,b=(x+y)/2,(y-x)/2
        if max(abs(a-round(a)),abs(b-round(b)))<=tolerance:
            return round(a),round(b)

    def calibrated(self):
        return (self.viewport==(960,608) and self.step==(32,16) and
                0<=self.origin[0]<960 and 0<=self.origin[1]<448)


@dataclass(frozen=True)
class Detection:
    tile: Tile
    side: str
    cue: str                         # volatile visual/roster cue, never written
    role: str = ""
    binding: str = ""
    positive: bool = False          # positive side or control evidence
    kind: str = "unknown"


@dataclass(frozen=True)
class UnitTrack:
    epoch: int
    track_id: int
    unit: Detection
    last_seen: int
    seen: int = 1
    uncertain: bool = False

    @property
    def confirmed(self):
        return self.seen>=2 and self.unit.positive and not self.uncertain


@dataclass(frozen=True)
class Scene:
    seq: int
    captured: float
    window: object
    epoch: int
    generation: int
    area: str
    mode: str
    grid: Grid
    turn: object
    owner: str
    actor: UnitTrack | None
    units: tuple
    layout: tuple
    resources: tuple
    cursor: object
    hold: str

    def at(self, tile):
        hits=[t for t in self.units if t.unit.tile==tile]
        return hits[0] if len(hits)==1 and hits[0].confirmed else None


class SceneTracker:
    def __init__(self,clock=time.monotonic):
        self.clock=clock
        self.next_id=itertools.count(1)
        self.epoch=self.generation=self.seq=0
        self.last=None
        self.context=self.control=None

    def revoke(self):
        self.generation+=1
        self.control=None
        self.last=None

    def reset(self):
        self.revoke()
        self.context=None

    def _associate(self, detections, camera):
        # Only mutual, unambiguous correspondences survive. Distance alone is
        # insufficient. A crossing or occlusion costs two new observations.
        old=self.last.units if self.last else ()
        candidates=[]
        for u in detections:
            matches=[]
            for t in old:
                p=t.unit
                if (p.side,p.cue,p.role,p.binding)!=(u.side,u.cue,u.role,u.binding) or not u.cue:
                    continue
                dx=u.tile[0]-p.tile[0]+camera[0]
                dy=u.tile[1]-p.tile[1]+camera[1]
                if abs(dx)+abs(dy)<=1 or (u.role and u.binding and u.tile==p.tile):
                    matches.append(t)
            candidates.append(matches)
        tracks=[]
        for u,options in zip(detections,candidates):
            conflict=(sum(d.tile==u.tile for d in detections)>1 or len(options)>1 or
                      any(sum(t in group for group in candidates)>1 for t in options))
            prior=options[0] if options and not conflict else None
            tracks.append(UnitTrack(self.epoch,prior.track_id if prior else next(self.next_id),u,self.seq,
                                    prior.seen+1 if prior and prior.unit.positive and not prior.uncertain else 1,
                                    conflict or not u.cue))
        return tuple(tracks)

    def update(self, *, captured,window,area,mode,turn,owner,units=(),layout=(),resources=(),
               grid=Grid(),cursor=None,camera=(0,0),roster=(),manual=False,zero=False):
        self.seq+=1
        now=self.clock()
        if (not 0<=now-captured<=MAX_AGE or (self.last and captured<=self.last.captured)
                or not grid.calibrated()):
            mode="stale"
        if mode not in ("field","battle") or manual or zero:
            owner=""
        context=window,area,mode
        if context!=self.context:
            self.epoch+=1
            self.revoke()
            self.context=context
        if self.last and captured-self.last.captured>1.25:
            self.revoke()
        control=owner,turn,tuple(layout),tuple(roster),grid,manual,zero
        if control!=self.control:
            self.revoke()
            self.control=control
        tracks=self._associate(tuple(units),camera)
        acting=[t for t in tracks if owner and t.unit.role==owner and t.unit.side=="friendly"
                and t.unit.binding and t.confirmed]
        actor=acting[0] if len(acting)==1 else None
        if self.last and self.last.actor and (not actor or actor.track_id!=self.last.actor.track_id):
            self.generation+=1
        hold=("manual" if manual else "turn-zero" if zero else mode if mode not in ("field","battle")
              else "waiting for control confirmation" if not actor else "")
        self.last=Scene(self.seq,captured,window,self.epoch,self.generation,area,mode,grid,turn,owner,
                        actor,tracks,tuple(layout),tuple(resources),cursor,hold)
        return self.last


@dataclass(frozen=True)
class ActionLease:
    snapshot: Scene
    slot: int | None
    move_id: str
    target: Tile | None
    target_id: int | None
    deadline: float

    @classmethod
    def issue(cls, scene, slot=None, move_id="", target=None, *, ttl=1.2):
        if scene.hold or not scene.actor or not scene.actor.confirmed:
            return None
        if slot is not None and not any(c[:2]==(slot,move_id) for c in scene.layout):
            return None
        track=scene.at(target) if target is not None else None
        if target is not None and not track and any(t.unit.tile==target for t in scene.units):
            return None
        return cls(scene,slot,move_id,target,track.track_id if track else None,scene.captured+ttl)

    def check(self, current, now):
        old=self.snapshot
        if current.hold:
            return current.hold
        if now>self.deadline or not 0<=now-current.captured<=MAX_AGE or current.seq<=old.seq:
            return "expired"
        if any(getattr(old,key)!=getattr(current,key) for key in
               ("epoch","generation","window","area","mode","grid","owner","turn","layout","resources")):
            return "control-changed"
        if not current.actor or current.actor.track_id!=old.actor.track_id or current.actor.unit.tile!=old.actor.unit.tile:
            return "actor-changed"
        if self.target is not None:
            target=current.at(self.target)
            if self.target_id is not None:
                if not target or target.track_id!=self.target_id or target.unit.side!=old.at(self.target).unit.side:
                    return "target-changed"
            elif any(t.unit.tile==self.target for t in current.units):
                return "tile-occupied"
        return ""
