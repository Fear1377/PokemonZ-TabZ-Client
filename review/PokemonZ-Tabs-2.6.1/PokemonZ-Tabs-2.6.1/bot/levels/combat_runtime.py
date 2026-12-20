"""The worker decides. The passive observer owns writes. A prediction cannot permit input."""
from functools import lru_cache
import os
from pathlib import Path
import time

from action_policy import legal_aims
from control_priority import ManualIntervention
from live_scene import move_key, snapshot
from move_index import index
from move_observer import DETECTOR, SelectionStream
from move_store import Store
from readiness import UnitTimers
from scene_state import ActionLease, SceneTracker
from precise_hit import grid_origin


@lru_cache(maxsize=1)
def knowledge():
    return Store(index=index(),writable=False)


def prediction(card,mode="battle"):
    if not card.name or not os.getenv("PZ_MOVE_DB"):
        return None
    mid=index().resolve(card.name)
    if mid:
        return knowledge().prediction(mid,mode,"aim",detector_version=DETECTOR)


class Boundary:
    """One instance per battle, shared across role-specific tactics."""
    def __init__(self):
        self.tracker=SceneTracker()
        self.timers=UnitTimers()
        self.armed=None
        self.stream=None
        self.previous=None
        self.old_log=()
        self.last_select=None
        self.turn=None

    def reset(self):
        self.tracker.revoke()
        self.armed=self.last_select=None

    def observe(self,frame,phase,turn,targets):
        import tabs_io
        panel=tabs_io.ally_moves() if tabs_io.ally_ready() else None
        scene,cards=snapshot(self.tracker,frame,index(),window=frame.info.get("hud",{}).get("combatSession"),
                             turn=turn,panel=panel,targets=targets,friends=getattr(phase,"friendly_tiles",()))
        if self.armed and (self.armed.snapshot.generation!=scene.generation or not scene.actor):
            self.armed=None
        return scene,cards

    def decision(self,phase,scene,why,mid="",status="unknown",result="hold",evidence="current"):
        values=(why,mid,status,result,scene.generation)
        if self.previous==values and result=="hold":
            return
        self.previous=values
        phase.record("decision",reason=why,move_id=mid,ready=status,result=result,evidence=evidence,
                     age_ms=max(0,round((time.monotonic()-scene.captured)*1000)))

    def prepare(self,action,frame,phase,turn,targets):
        from adaptive_combat import cast_lines,cooling_message
        from turn_policy import changed_lines
        s,cards=self.observe(frame,phase,turn,targets)
        if self.turn!=turn or not s.actor:
            action.selected=action.last_selected=action.selection_owner=action.pending_aim=None
            action.partner_tile=None
        self.turn=turn
        if s.hold or s.owner!=phase.actor:
            self.decision(phase,s,s.hold or "role-mismatch")
            return False
        log=phase.log(frame)
        if self.last_select:
            epoch,unit,mid,card,role=self.last_select
            if (epoch,unit,role)==(s.epoch,s.actor.unit.binding,s.owner):
                timer=self.timers.get(epoch,unit,mid)
                caster=getattr(phase,"caster",lambda _:None)(frame)
                if next(cast_lines(self.old_log,log,card.name,ally=role=="ally",caster=caster),None):
                    timer.receipt(s.seq,accepted=True,duration=index().fact(mid,"cooldown"))
                    self.armed=self.last_select=None
                elif cooling_message(changed_lines(self.old_log,log),card):
                    timer.observe(s.seq,rights=True,pp=s.resources[0],cost=card.cost,cooling=True)
                    self.armed=self.last_select=None
            else:
                self.last_select=None
        for card in cards:
            mid=move_key(index(),card)
            if mid:
                prior=prediction(card)
                if prior:
                    action.predictions[mid]=prior
                else:
                    action.predictions.pop(mid,None)
        return True

    def wrap(self,phase,targets):
        from adaptive_combat import CASTER, SLOTS
        original_click=phase.click
        original_here=phase.click_here
        original_select=getattr(phase,"select_card",lambda card:original_click(*card.point))
        original_cancel=phase.cancel_card

        def invoke(sink,kind,card=None,point=None):
            old=self.tracker.last
            if not old or not old.actor or old.owner!=phase.actor:
                raise ManualIntervention()
            def reject(reason):
                self.decision(phase,old,reason,mid)
                self.reset()
                raise ManualIntervention()

            mid=move_key(index(),card) if card else ""
            if card is None and self.armed and kind=="aim":
                mid=self.armed.move_id
            tile=None
            if point and kind=="aim":
                # Sprite hover can be displaced from the floor centre. Bind to
                # the tile previously confirmed by the targeting detector.
                tile=getattr(phase,"confirmed_tile",None)
                phase.confirmed_tile=None
                if tile is None:
                    tile=old.grid.tile(point)
                if tile is None:reject("uncalibrated")
            slot=card.slot if card else self.armed.slot if mid and self.armed else None
            lease=ActionLease.issue(old,slot,mid,tile)
            if not lease and kind=="aim" and tile is not None and self.armed:
                # A sprite can still be moving in the first highlighted
                # frame. Confirm the same opponent before abandoning our
                # own selection. Do not adopt a manual or expired overlay.
                candidates=[t for t in old.units if t.unit.tile==tile]
                if len(candidates)==1 and candidates[0].unit.side=="hostile":
                    prior=candidates[0].track_id
                    for _ in range(2):
                        probe=phase.capture()
                        scene,_=self.observe(probe,phase,self.turn,targets)
                        if (not self.armed or self.armed.move_id!=mid or not phase.own(probe)
                                or self.armed.check(scene,time.monotonic())):
                            break
                        target=scene.at(tile)
                        if not target:continue
                        if target.track_id!=prior or target.unit.side!="hostile":break
                        lease=ActionLease.issue(scene,slot,mid,tile)
                        break
            if not lease:reject("ambiguous")
            current=phase.capture()
            fresh,cards=self.observe(current,phase,self.turn,targets)
            why=lease.check(fresh,time.monotonic())
            if why or not phase.own(current):
                reject(why or "turn-changed")
            paints=phase.footprint(current,grid_origin(CASTER))
            marked={(t["u"],t["v"]) for t in paints["aim"]}
            status="unknown"
            if kind in ("select","aim"):
                chosen=next((c for c in cards if c.slot==slot and move_key(index(),c)==mid),None)
                if not chosen or not mid or mid not in index().definitions:reject("unknown-card")
                timer=self.timers.get(fresh.epoch,fresh.actor.unit.binding,mid)
                status=timer.observe(fresh.seq,rights=True,pp=fresh.resources[0],cost=chosen.cost,disabled=chosen.disabled)
                if status!="ready":reject("resource-"+status)
            if kind=="select":
                if marked:reject("selection-already-active")
                self.old_log=phase.log(current)
            elif kind=="aim":
                if not self.armed or self.armed.check(fresh,time.monotonic()):reject("selection-changed")
                if tile not in marked:reject("no-live-indicator")
                policy="self" if chosen.intent in ("self_boost","self_heal") else "hostile"
                options=legal_aims(fresh,painted=marked,visible=marked,policy=policy)
                if tile not in {x.tile for x in options}:reject("uncertain-target")
                if policy=="hostile" and getattr(phase,"friendly_count",0)>len(getattr(phase,"friendly_tiles",())):
                    if str(chosen.detail.get("shape","")).lower() not in ("single","single target","target"):
                        reject("ally-location-unknown")
            elif kind=="cancel":
                if not self.armed or self.armed.move_id!=mid or not marked or self.armed.check(fresh,time.monotonic()):
                    reject("not-owned")
            elif kind=="step":
                if marked or not any(point==tuple(t.get("step",())) or point==(t["x"],t["y"]) for t in paints["movement"]):
                    reject("movement-not-legal")
            elif kind=="pass" and (marked or self.armed):
                reject("selection-still-active")
            if lease.check(fresh,time.monotonic()):reject("expired")
            try:
                outcome=sink()
            except Exception:
                self.reset()
                raise
            if kind=="select":
                self.armed=ActionLease.issue(fresh,slot,mid,ttl=2.5)
                self.last_select=(fresh.epoch,fresh.actor.unit.binding,mid,chosen,fresh.owner)
                timer.select()
                game=os.getenv("PZ_MOVE_GAME")
                if game:
                    if self.stream is None:self.stream=SelectionStream(game)
                    self.stream.send(phase.actor,slot)
            else:
                self.armed=None
            self.decision(phase,fresh,kind,mid,status,"dispatched")
            return outcome

        def click(x,y):
            point=x,y
            if point in SLOTS:
                raise ManualIntervention()
            kind="pass" if point==(480,525) else "aim" if self.armed else "step"
            return invoke(lambda:original_click(x,y),kind,point=point)

        phase.click=click
        phase.click_here=lambda x,y:invoke(lambda:original_here(x,y),"aim",point=(x,y))
        phase.select_card=lambda card:invoke(lambda:original_select(card),"select",card)
        phase.cancel_card=lambda card:invoke(lambda:original_cancel(card),"cancel",card)
        phase.boundary=self
