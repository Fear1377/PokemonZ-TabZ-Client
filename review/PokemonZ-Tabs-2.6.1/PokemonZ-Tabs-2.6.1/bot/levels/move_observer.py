"""Passive, per-window watcher. No game input, probes or persistent screenshots."""
from collections import deque
from dataclasses import dataclass
import mmap
import struct
import time
import uuid
import numpy as np
from move_footprint import analyse
from readiness import UnitTimers

DETECTOR="3"


class SelectionStream:
    """One transient numeric selection cue shared by a window's trainer and observer."""
    layout=struct.Struct("<dii")
    def __init__(self, game):
        self.page=mmap.mmap(-1,self.layout.size,tagname="Local\\TabZ-move-"+str(int(game)))
        self.last=self.page[:]

    def send(self, role, slot):
        self.page[:]=self.layout.pack(time.monotonic(),int(role=="ally"),slot)

    def read(self, scene):
        raw=self.page[:]
        if raw!=self.last:
            at,partner,slot=self.layout.unpack(raw)
            if at>scene.captured:return None
            self.last=raw
            if scene.captured-at<.8 and int(scene.owner=="ally")==partner and 0<=slot<4:
                return slot
        return None

    def close(self):
        self.page.close()


@dataclass(frozen=True)
class Mask:
    highlighted: frozenset
    visible: frozenset
    blocked: frozenset=frozenset()
    occluded: frozenset=frozenset()
    unknown: frozenset=frozenset()

    @classmethod
    def read(cls,frame,origin=(480,256),*,blocked=(),occluded=(),tints=None):
        tiles=analyse(frame,origin,tints=tints)
        return cls(frozenset((t["u"],t["v"]) for t in tiles["aim"]),frozenset(tiles["visible"]),
                   frozenset(blocked),frozenset(occluded),frozenset(tiles["unknown"]))

    def diff(self,prior):
        return Mask(self.highlighted-prior.highlighted,self.visible,self.blocked,self.occluded,
                    self.unknown | self.highlighted.intersection(prior.highlighted))

    def relative(self,origin):
        def shift(values):
            return frozenset((x-origin[0],y-origin[1]) for x,y in values)
        return Mask(*(shift(group) for group in (self.highlighted,self.visible,self.blocked,self.occluded,self.unknown)))

    def bounded(self,expected):
        """Attest only a full independently predicted, unobstructed shape.

        Mask.read also records offscreen cells outside the move's reach. They
        cannot make a complete one-tile melee cross unknowable. Missing paint,
        a larger live shape, or any obstruction inside the bounds still can.
        """
        if (not expected or self.highlighted!=expected or not expected<=self.visible
                or expected.intersection(self.blocked|self.occluded|self.unknown)):
            return None
        return Mask(self.highlighted,frozenset(expected))


def panel_change(before, after):
    """Require a unique localized selection transition. An ambiguous flash is not a slot."""
    if before is None or after is None or before.shape!=after.shape:return None
    delta=np.abs(before.astype(np.int16)-after).max(axis=-1)>20
    changes=delta.reshape(2,delta.shape[0]//2,2,delta.shape[1]//2).mean((1,3)).ravel()
    candidates=np.flatnonzero(changes>.14)
    if len(candidates)==1 and sum(changes>.035)==1:
        return int(candidates[0])


def panel_pixels(frame, role, panel):
    if role=="me":
        return np.asarray(frame.crop((686,450,946,578)).convert("RGB"))
    if role=="ally" and panel and panel[1] and len(panel[1])==258*192*4:
        return np.frombuffer(panel[1],np.uint8).reshape(192,258,4)[64:,:,:3].copy()


@dataclass
class Selection:
    scene: object
    slot: int
    move_id: str
    event: str
    before: Mask
    condition: str
    previous: Mask | None=None
    saved: bool=False
    finished: bool=False


class Watcher:
    def __init__(self,store,index):
        self.store,self.index=store,index
        self.history=deque(maxlen=4)
        self.active=None
        self.timers=UnitTimers()
        self.last_seq=0
        self.written=set()
        self.status="unknown"
        self.move_id=""

    def clear(self):
        self.history.clear()
        self.active=None
        self.move_id=""
        self.status="unknown"

    def _write(self, pending, phase, mask, result, complete=False):
        key=pending.event+"-"+phase
        if key in self.written:return
        s=pending.scene
        payload=dict(event_id=key,move_id=pending.move_id,mode=s.mode,phase=phase,
                     condition_key=pending.condition,detector_version=DETECTOR,
                     transform=list(s.grid.origin+s.grid.step),complete=bool(complete),result=result)
        for name in ("highlighted","visible","blocked","occluded","unknown"):
            payload[name]=[list(tile) for tile in sorted(getattr(mask,name))]
        if self.store is not None:
            self.store.enqueue(payload)
        self.written.add(key)

    def update(self,scene,mask,*,slot=None,panel=None,receipt=None,result=None,condition="default",
               complete=False,effect=None,center=None,bounds=None):
        if scene.seq<=self.last_seq:return
        self.last_seq=scene.seq
        prior=self.history[-1] if self.history else None
        if prior and (scene.epoch!=prior[0].epoch or scene.generation!=prior[0].generation or
                      scene.hold or not scene.actor or scene.actor.track_id!=prior[0].actor.track_id):
            if self.active and not self.active.saved:
                self._write(self.active,"aim",Mask(frozenset(),frozenset()),"ambiguous")
            if scene.epoch!=prior[0].epoch:
                self.timers.remove(prior[0].epoch)
            self.clear()
            prior=None
        if scene.hold or not scene.actor:
            return
        if prior is None:
            self.history.append((scene,mask,panel))
            return
        previous,old_mask,old_panel=prior
        self.history.append((scene,mask,panel))
        if self.active and scene.captured-self.active.scene.captured>4:
            self.active=None
            self.status="unknown"
        # A clear board and a new explicit selection supersede a cancelled
        # probe that never produced a cast. Never credit its mask to the next slot.
        if slot is not None and self.active and not old_mask.highlighted and not receipt:
            if not self.active.saved:
                self._write(self.active,"aim",Mask(frozenset(),frozenset()),"ambiguous")
            self.active=None
        if receipt:
            matching=[s for s,m,_,_ in scene.layout if m==receipt]
            if len(matching)==1 and not self.active:slot=matching[0]
        if slot is None and mask.highlighted-old_mask.highlighted and not self.active:
            slot=panel_change(old_panel,panel)
        if slot is not None and not self.active:
            match=[m for s,m,_,disabled in scene.layout if s==slot and m and not disabled]
            if len(match)!=1 or old_mask.highlighted:
                return
            self.active=Selection(previous,slot,match[0],uuid.uuid4().hex,old_mask,condition)
            self.written.clear()
            self.move_id=match[0]
            self.status="selecting"
        p=self.active
        if not p:return
        if receipt and receipt!=p.move_id:
            self.clear()
            return
        timer=self.timers.get(scene.epoch,scene.actor.unit.binding,p.move_id)
        diff=mask.diff(p.before).relative(p.scene.actor.unit.tile)
        stable=p.previous is not None and p.previous==diff
        if diff.highlighted and stable and not p.saved:
            # Only the caller with an independently bounded view can attest completeness.
            whole=complete and not (diff.blocked or diff.occluded or diff.unknown)
            bounded=diff.bounded(bounds(p.move_id)) if bounds and scene.mode=="battle" else None
            self._write(p,"aim",bounded or diff,"observed",whole or bounded is not None)
            p.saved=True
        if not result and p.previous and p.previous.highlighted and not diff.highlighted:
            result="incomplete"
        if result or receipt:
            accepted=receipt==p.move_id and result not in ("blocked","denied","cancelled","ambiguous")
            if not p.saved:
                partial=diff if diff.highlighted else p.previous
                if partial and partial.highlighted:
                    self._write(p,"aim",partial,"incomplete")
            if result in ("blocked","denied"):
                timer.observe(scene.seq,rights=True,pp=scene.resources[0],cost=0,cooling=True)
            elif accepted:
                timer.receipt(scene.seq,accepted=True,duration=self.index.fact(p.move_id,"cooldown"))
            self.status=timer.status
            self._write(p,"cast",Mask(frozenset(),frozenset()),(result or "accepted") if accepted else
                        result if result in ("blocked","denied","cancelled","incomplete") else "ambiguous")
            if accepted and effect is not None and center is not None:
                self._write(p,"effect",effect.relative(center),"observed")
            self.active=None
        else:
            p.previous=diff
