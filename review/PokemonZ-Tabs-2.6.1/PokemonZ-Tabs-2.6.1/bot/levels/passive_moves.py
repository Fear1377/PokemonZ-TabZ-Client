"""Read-only capture adapter and sole database writer for a live window."""
import time
import os
import re
from pathlib import Path
from hashlib import sha256
import json

from adaptive_combat import (cast_lines, cooling_message, key, partner_hud,
                             projected_offsets, COMPLETE_ATTACK_SHAPES, VERIFIED_ATTACK_OFFSETS)
from combat_identity import PlayerIdentity
from lighting import daylight, familiar_overlays
from live_scene import snapshot
from move_index import index
from move_observer import Mask, SelectionStream, Watcher, panel_pixels
from move_store import Store
from scene_state import SceneTracker
from turn_policy import changed_lines


def independent_bounds(mid):
    """Use exact replay shapes or declared source geometry, never a learned mask."""
    if mid in COMPLETE_ATTACK_SHAPES:
        return VERIFIED_ATTACK_OFFSETS[mid]
    # Absorb has an explicit two-tile DM range and a matching measured diamond.
    if mid=="absorb" and index().fact(mid,"range")==2:
        return VERIFIED_ATTACK_OFFSETS[mid]
    if (index().fact(mid,"range") and index().fact(mid,"shape") in ("Line","Diamond")
            and mid not in VERIFIED_ATTACK_OFFSETS):
        return projected_offsets(mid)
    return frozenset()


class PassiveMoves:
    def __init__(self,pair):
        self.pair=pair
        self.enabled=os.getenv("PZ_MOVE_OBSERVE","1")!="0"
        self.stream=SelectionStream(pair[1]) if self.enabled else None
        self.index=index()
        self.store=Store(index=self.index,writable=os.getenv("PZ_MOVE_WRITES","1")!="0") if self.enabled else None
        self.directory=Path(os.environ["LOCALAPPDATA"])/"PokemonZFastRun"/f"window-{pair[1]}"
        self.legacy=self.directory/"combat-footprints.json"
        self.migrated=None
        self.reset()

    def reset(self):
        self.identity=PlayerIdentity("observer")
        self.tracker=SceneTracker()
        self.watcher=Watcher(self.store,self.index) if self.enabled else None
        self.old_log=None
        self.prior_owner=None

    def close(self):
        if self.stream:self.stream.close()
        if self.store:self.store.close()

    def migrate(self,frame,scene,cards):
        # Only the original session and an unambiguous portrait tuple can
        # attribute an old file. Neither the tuple nor the session is stored.
        if not self.legacy.is_file() or not self.store.writable:
            return
        session=None
        tuples=[]
        if scene.owner=="me" and scene.mode=="battle" and scene.actor:
            from precise_hit import gauges
            greens=[face for side,face,_ in gauges(frame) if side=="green"]
            slot=frame.info["hud"].get("playerPartyIndex")
            if slot in range(len(greens)):
                try:
                    info=json.loads((self.directory/"host.json").read_bytes())
                    session=sha256(bytes.fromhex(info["key"])).hexdigest()
                    tuples=[(("me",greens[slot].tobytes()),key(c.name),c.cost) for c in cards if c.name]
                except (OSError,ValueError,KeyError,TypeError):
                    pass
        marker=self.legacy.stat().st_mtime_ns,session,scene.layout,scene.actor.track_id if scene.actor else None
        if marker!=self.migrated:
            self.migrations=self.store.migrate_legacy(self.legacy,session=session,tuples=tuples)
            self.migrated=marker

    def read(self,raw,panel):
        frame=familiar_overlays(daylight(raw))
        self.identity.observe(frame)
        s,cards=snapshot(self.tracker,frame,self.index,window=self.pair,panel=panel)
        if not self.enabled:
            return dict(actor_confirmed=bool(s.actor and not s.hold),hold_reason=s.hold)
        self.migrate(frame,s,cards)
        log=frame.info.get("hud",{}).get("log",())
        slot=self.stream.read(s)
        receipt=result=None
        owner=(s.epoch,s.generation,s.owner,s.actor.track_id) if s.actor else None
        if self.old_log is not None and self.prior_owner==owner and owner and self.old_log!=log:
            ally=s.owner=="ally"
            caster=partner_hud(panel).get("name") if ally and panel else None
            fresh=list(changed_lines(self.old_log,log))
            titles=list(cast_lines(self.old_log,log,None,ally=ally,caster=caster))
            if len(titles)==1 and (not ally or caster):
                receipt=self.index.resolve(titles[0])
                if receipt and any(re.search(r"\bmiss(?:ed|es)?\b",t,re.I) for t in fresh):
                    result="miss"
            if not receipt and self.watcher.active:
                selected=next((c for c in cards if c.slot==self.watcher.active.slot),None)
                if selected and cooling_message(fresh,selected):
                    result="blocked"
        self.old_log,self.prior_owner=log,owner
        mask=Mask.read(frame) if s.actor and cards else Mask(frozenset(),frozenset())
        self.watcher.update(s,mask,slot=slot,panel=panel_pixels(frame,s.owner,panel),
                            receipt=receipt,result=result,bounds=independent_bounds)
        mid=self.watcher.move_id
        message=" · ".join(filter(None,(s.owner,mid,self.watcher.status if mid else None,s.hold)))
        return dict(actor_confirmed=bool(s.actor and not s.hold),actor_role=s.owner,move_id=mid,
                    readiness=self.watcher.status,hold_reason=s.hold,combat=message,
                    knowledge_error=bool(self.store.warning))
