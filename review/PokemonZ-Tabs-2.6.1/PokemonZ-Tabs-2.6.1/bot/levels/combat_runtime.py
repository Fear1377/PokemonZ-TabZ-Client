"""The worker decides. The passive observer owns writes. A prediction cannot permit input."""
from dataclasses import replace
from functools import lru_cache
import os
from pathlib import Path
import time

from action_policy import legal_aims
from control_priority import Held, ManualIntervention
from battle_roles import tree_canopy
from live_scene import move_key, snapshot
from move_index import index
from move_observer import DETECTOR, SelectionStream
from move_store import Store
from readiness import UnitTimers
from scene_state import MAX_AGE, ActionLease, SceneTracker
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


def panel_ready(frame):
    """One panel read per physical capture, never shared by PIL copies."""
    if not hasattr(frame,"_tabz_ally_ready"):
        import tabs_io
        # On a verified solo turn, binding already ignores a lingering
        # companion panel. Avoid a second trip to the window server for an
        # unrelated panel that cannot resolve or change the active slot.
        h=frame.info.get("hud",{})
        solo=False
        if (h.get("playerPartyIndex")==0 and h.get("combatProfile") and
                h.get("turnRole")!="ally" and not h.get("playerRosterMissing")):
            from precise_hit import gauges
            solo=sum(k=="green" for k,_,_ in gauges(frame))==1
        frame._tabz_ally_ready=False if solo else tabs_io.ally_ready()
    return frame._tabz_ally_ready


def panel_for(frame):
    if not hasattr(frame,"_tabz_ally_panel"):
        import tabs_io
        frame._tabz_ally_panel=tabs_io.ally_moves() if panel_ready(frame) else None
    return frame._tabz_ally_panel


class CombatRecheck(ManualIntervention):
    """A local action lost its proof. Keep the battle and recapture the arena."""


def focused_attack(mid,shape):
    if shape in ("single","single target","target"):
        return True
    # The move index normally hides inherited defaults. For a verified DM
    # skill, require *all* the non-splash settings, including the inherited ones.
    # An unrecognized move or a conflicting guide shape cannot qualify.
    skill=index().definitions.get(mid,{})
    if shape not in ("","normal") or not skill.get("dm",{}).get("skill"):
        return False
    fields=skill.get("fields",{})
    def certain(k,v):
        row=fields.get(k,{})
        return (row.get("state") in ("inherited","corroborated","declared","assigned")
                and row.get("value")==v)
    return certain("shape","Normal") and all(certain(k,0) for k in
               ("areaOfAttack","areaSub","squareSize","projectile","center"))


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
        self.opened=None
        self.turn=None
        self.vague=(None,None,0)     # turn, card and how often its target could not be told apart
        self.displaced=(None,None,0) # turn, card and how often the pointer was elsewhere

    def reset(self):
        self.tracker.revoke()
        self.armed=self.last_select=None

    def disarm(self,card):
        """Retire an unsuccessful selection after a verified clear floor."""
        if self.armed and self.armed.slot==card.slot and self.armed.move_id==move_key(index(),card):
            self.armed=None

    def floor_clear(self):
        """No range is painted. Paint can trail its click, so wait before forgetting."""
        if self.opened and time.monotonic()-self.opened[-1]>1.5:
            self.opened=None

    def reclaim(self,cards,turn):
        """The card this client opened itself, after its proof was reset.

        A refused click clears the selection while the range is still painted.
        Without this record that range looks like a person's own selection and
        the rest of the turn is spent waiting for them.
        """
        scene=self.tracker.last
        if not self.opened or not scene or scene.hold or not scene.actor:
            return None
        # Not the tracking epoch: one late picture starts a new one.
        place,unit,slot,mid,opened_turn,_=self.opened
        if (place,unit,opened_turn)!=((scene.window,scene.area),scene.actor.unit.binding,turn):
            return None
        card=next((c for c in cards if c.slot==slot and move_key(index(),c)==mid),None)
        lease=ActionLease.issue(scene,slot,mid,ttl=2.5) if card else None
        if not lease:
            return None
        self.armed=lease
        return card

    def wait_for_tick(self):
        """Allow the next observation to start on a distinct clock tick.

        On Windows Python 3.12 monotonic() often has 15.625 ms resolution.
        Two otherwise valid captures can be stamped identically. Do not
        fabricate a timestamp or weaken duplicate rejection in SceneTracker.
        """
        last=self.tracker.last
        if last and time.monotonic()==last.captured:
            deadline=time.perf_counter()+.025
            while time.monotonic()==last.captured and time.perf_counter()<deadline:
                time.sleep(.001)

    def next_capture(self,phase):
        self.wait_for_tick()
        for _ in range(2):
            frame=phase.capture()
            stamp=frame.info.get("captured")
            # A picture that arrived too late proves nothing either way. Used as a check, it would withdraw the
            # control already confirmed and cost two more pictures.
            if stamp is None or not self.tracker.late(time.monotonic()-stamp):
                break
        return frame

    def observe(self,frame,phase,turn,targets):
        # The player panel is already in this capture. Only the other actor
        # or an unresolved player identity needs a second native screenshot.
        main=frame.info.get("hud",{}).get("playerPartyIndex")
        panel=panel_for(frame) if (phase.actor=="ally" or main is None or
                                   getattr(phase,"cover_move",False) or tree_canopy(frame)) else panel_ready(frame)
        scene,cards=snapshot(self.tracker,frame,index(),window=frame.info.get("hud",{}).get("combatSession"),
                             turn=turn,panel=panel,targets=targets,friends=getattr(phase,"friendly_tiles",()))
        if self.armed and (self.armed.snapshot.generation!=scene.generation or not scene.actor):
            self.armed=None
        return scene,cards

    def plan(self,action,frame,phase,turn,targets):
        """Keep the expensive arena scan outside the input proof window.

        A long scan can consume most of a scene's lifetime. Start proof on
        a new capture, then collect the required second observation directly
        instead of repeating terrain analysis for an unconfirmed actor.
        """
        original=frame
        captured=frame.info.get("captured")
        if captured is not None and time.monotonic()-captured>=self.tracker.max_age-.16:
            frame=self.next_capture(phase)
        for attempt in range(2):
            if frame is not original:
                before=original.info.get("hud",{})
                after=frame.info.get("hud",{})
                # A mid-battle attachment can identify the main slot only
                # through this capture's named partner panel. Re-read it
                # before comparing, never copy the previous slot forward.
                if before.get("playerPartyIndex") is not None and after.get("playerPartyIndex") is None:
                    from live_scene import binding
                    from precise_hit import gauges
                    binding(frame,panel_for(frame),gauges(frame))
                if any(before.get(k)!=after.get(k) for k in ("combatSession","map","playerPartyIndex")):
                    self.reset()
                    return None
            ready=self.prepare(action,frame,phase,turn,targets)
            scene=self.tracker.last
            if ready:
                if frame is not original:
                    # Reacquire the board if targets no longer occupy the
                    # same tiles. A prior sighting cannot authorize pursuit.
                    if any(not (t:=scene.at(tile)) or t.unit.side!="hostile" for tile in targets):
                        self.decision(phase,scene,"target-changed")
                        return None
                return frame
            if (attempt or scene.hold!="waiting for control confirmation"
                    or scene.owner!=phase.actor):
                return None
            frame=self.next_capture(phase)

    def decision(self,phase,scene,why,mid="",status="unknown",result="hold",evidence="current",**timing):
        values=(why,mid,status,result,scene.generation)
        if self.previous==values and result=="hold":
            return
        self.previous=values
        phase.record("decision",reason=why,move_id=mid,ready=status,result=result,evidence=evidence,
                     age_ms=max(0,round((time.monotonic()-scene.captured)*1000)),**timing)

    def prepare(self,action,frame,phase,turn,targets):
        from adaptive_combat import cast_lines,cooling_message
        from turn_policy import changed_lines
        self.action=action
        s,cards=self.observe(frame,phase,turn,targets)
        if self.turn!=turn or not s.actor:
            action.selected=action.last_selected=action.selection_owner=action.pending_aim=None
            action.partner_tile=None
        self.turn=turn
        if s.hold or s.owner!=phase.actor:
            self.decision(phase,s,s.hold or "role-mismatch")
            if s.hold=="waiting for control confirmation":
                self.wait_for_tick()
            return False
        log=phase.log(frame)
        if self.last_select:
            epoch,unit,mid,card,role,selected_turn=self.last_select
            if (epoch,unit,role,selected_turn)==(s.epoch,s.actor.unit.binding,s.owner,turn):
                timer=self.timers.get(epoch,unit,mid)
                caster=getattr(phase,"caster",lambda _:None)(frame)
                if next(cast_lines(self.old_log,log,card.name,ally=role=="ally",caster=caster),None):
                    timer.receipt(s.seq,accepted=True,duration=index().fact(mid,"cooldown"))
                    self.armed=self.last_select=None
                elif cooling_message(changed_lines(self.old_log,log),card):
                    timer.observe(s.seq,rights=True,pp=s.resources[0],cost=card.cost,cooling=True)
                    action.unavailable_turn[card.slot]=turn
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

    def painted(self,frame,phase,targets):
        """In a slow turn, retain the verified overlay between select and aim."""
        old=self.tracker.last
        stamp=frame.info.get("captured")
        if not self.armed or not old or stamp is None or stamp-old.captured<.35:
            return
        # This is an extra observation, never a new grant. A stale indicator,
        # changed roster, movement, or resource change invalidates the intent.
        card=self.armed
        if self.tracker.late(time.monotonic()-stamp):
            # Too old to prove anything. It must not withdraw our own open card either: on 2026-12-26 at 17:31:37 and 17:31:45
            # Roselia's turn between two Pidgeys ran out over two cards that were closed again after one late picture each.
            frame=self.next_capture(phase)
        scene,_=self.observe(frame,phase,self.turn,targets)
        why=self.armed.check(scene,time.monotonic()) if self.armed else "selection-changed"
        if why and why!="turn-zero" and time.monotonic()-old.captured<4 and self.resume(card,old,phase,targets):
            why=""
        if why:
            self.decision(phase,scene,why)
            self.reset()
            raise CombatRecheck(why)

    def resume(self,card,old,phase,targets):
        """Take our own open card up again after a break in the pictures, once two fresh ones show that nothing has changed.

        Turn, battler, cards, points and roster must be what they were when it was opened, and its paint must still lie
        there. The click itself is checked against further pictures as always."""
        from adaptive_combat import CASTER
        def lost(why):
            phase.record("our open card was not taken up again",reason=why,move_id=card.move_id)
            return False
        for _ in range(6):
            if time.monotonic()-old.captured>=4:
                return lost("time")
            frame=self.next_capture(phase)
            scene,_=self.observe(frame,phase,self.turn,targets)
            if scene.hold=="stale":            # late as well: on 2026-12-27 at 01:01:44 and 01:01:52 two open cards of Parasect's
                continue                       # were given up on a computer at 87 %, although their paint lay there all along
            if scene.hold not in ("","waiting for control confirmation"):
                return lost(scene.hold)
            if scene.epoch!=old.epoch or not phase.own(frame):
                return lost("another turn or fight")
            if scene.actor:
                break
        else:
            return lost("no clear picture")
        if differs:=[key for key in ("window","area","mode","grid","owner","turn","layout","resources")
                     if getattr(old,key)!=getattr(scene,key)]:
            return lost(", ".join(differs))
        if old.actor is None or scene.actor.unit.binding!=old.actor.unit.binding:
            return lost("actor")
        if not phase.footprint(frame,grid_origin(CASTER))["aim"]:
            return lost("no paint")
        self.armed=ActionLease.issue(scene,card.slot,card.move_id,ttl=2.5)
        if self.armed:
            phase.record("our own card is still open",slot=card.slot+1,move_id=card.move_id)
        return bool(self.armed)

    hover_doubt=""

    def hover_plan(self,lease,checked,phase,targets):
        """Use a recent hover as the next plan while both proofs are live.
        The click still needs another capture with the same occupied paint.
        """
        from adaptive_combat import CASTER
        now=time.monotonic()
        stamp=checked.info.get("captured") if checked is not None else None
        if (not self.armed or not lease.target_id or stamp is None or
                stamp<=self.tracker.last.captured or not 0<=now-stamp<self.tracker.max_age or
                not .65<=now-lease.snapshot.captured or now>=lease.deadline or
                now>=self.armed.deadline):
            return lease
        scene,_=self.observe(checked,phase,self.turn,targets)
        if not self.armed or not phase.own(checked):
            self.hover_doubt="selection or turn"
            return None
        if not any((t["u"],t["v"])==lease.target for t in phase.footprint(checked,grid_origin(CASTER))["aim"]):
            self.hover_doubt="tile not lit"
            return None
        now=time.monotonic()
        self.hover_doubt=(lease.check(scene,now) or self.armed.check(scene,now)
                          or (self.armed.slot!=lease.slot or self.armed.move_id!=lease.move_id) and "another card" or "")
        if self.hover_doubt:
            return None
        return ActionLease.issue(scene,lease.slot,lease.move_id,lease.target)

    @staticmethod
    def known_again(lease,fresh):
        """The same plan for a board whose battlers were counted anew, or None when anything about it differs."""
        before=lease.snapshot
        if fresh.hold or not fresh.actor or fresh.actor.unit.binding!=before.actor.unit.binding:
            return None
        target=None
        if lease.target_id is not None:
            was,now=before.at(lease.target),fresh.at(lease.target)
            if not was or not now or any(getattr(was.unit,k)!=getattr(now.unit,k) for k in ("side","cue","kind")):
                return None
            target=now.track_id
        if fresh.actor.unit.tile!=before.actor.unit.tile:
            return None
        same=replace(before,generation=fresh.generation,actor=fresh.actor,units=fresh.units)
        renewed=replace(lease,snapshot=same,target_id=target,deadline=float("inf"))
        if renewed.check(fresh,time.monotonic()):
            return None
        return replace(renewed,deadline=fresh.captured+fresh.max_age)

    def wrap(self,phase,targets):
        from adaptive_combat import CASTER, SLOTS
        original_click=phase.click
        original_here=phase.click_here
        original_select=getattr(phase,"select_card",lambda card:original_click(*card.point))
        original_cancel=phase.cancel_card

        def invoke(sink,kind,card=None,point=None):
            old=self.tracker.last
            if not old or not old.actor or old.owner!=phase.actor:
                raise CombatRecheck("actor-changed")
            def reject(reason):
                self.decision(phase,old,reason,mid)
                self.reset()
                raise CombatRecheck(reason)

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
                        probe=self.next_capture(phase)
                        scene,_=self.observe(probe,phase,self.turn,targets)
                        if (not self.armed or self.armed.move_id!=mid or not phase.own(probe)
                                or self.armed.check(scene,time.monotonic())):
                            break
                        target=scene.at(tile)
                        if not target:continue
                        if target.track_id!=prior or target.unit.side!="hostile":break
                        lease=ActionLease.issue(scene,slot,mid,tile)
                        break
            if not lease:
                tries=self.vague=(self.turn,slot,(self.vague[2] if self.vague[:2]==(self.turn,slot) else 0)+1)
                if tries[2]>=2 and slot is not None and getattr(self,"action",None) is not None:
                    # Opening the same card again would end the same way. Another one may still hit.
                    self.action.unavailable_turn[slot]=self.turn
                    phase.record("card left alone after two unclear targets",slot=slot+1,move_id=mid,tile=tile)
                reject("ambiguous")
            mine=self.armed                    # a gap between two pictures makes the tracker forget it
            # A new observation taken specifically for this input can serve
            # as its final frame. It must post-date the lease, is single-use
            # and still goes through snapshot, ownership, paint and lease
            # checks below. A missing, old or repeated frame means recapture.
            field="confirmed_frame" if kind=="aim" else "checked_"+kind
            checked=getattr(phase,field,None)
            setattr(phase,field,None)
            stamp=checked.info.get("captured") if checked is not None else None
            if kind=="aim":
                planned,looks=self.hover_plan(lease,checked,phase,targets),0
                while planned is None and (self.armed or mine) and looks<2 and time.monotonic()-old.captured<4:
                    if not self.armed:
                        # A gap between two pictures, and the tracker counts everybody anew. On 2026-12-27 at 04:04:07 Leech Life
                        # lay open on a lit opponent; the card was closed, and the turn ended without an attack.
                        renewed=(self.known_again(lease,self.tracker.last)
                                 if self.resume(mine,old,phase,targets) and self.armed else None)
                        if not renewed:
                            break
                        lease=renewed
                    # The card is still open, so look at the same tile again. Closing and opening it anew takes four seconds,
                    # and on 2026-12-24 at 13:55:42 and 13:56:25 the turn ran out over that with 3 PP left. Everything is
                    # checked as before: without the tile's paint and the same opponent on it there is no click.
                    looks+=1
                    phase.record("looking at the target once more",tile=tile,move_id=mid,reason=self.hover_doubt)
                    checked=self.next_capture(phase)
                    stamp=checked.info.get("captured")
                    planned=self.hover_plan(lease,checked,phase,targets)
                lease=planned
                if not lease:reject("hover-proof-changed")
            if (stamp is not None and stamp>self.tracker.last.captured
                    and 0<=time.monotonic()-stamp<.18):
                current=checked
            else:
                current=self.next_capture(phase)
            fresh,cards=self.observe(current,phase,self.turn,targets)
            why=lease.check(fresh,time.monotonic())
            for _ in range(2):
                if why!="expired":
                    break
                # A busy computer. If turn, cards, points, own tile and target are what the plan was made for,
                # one more picture replaces planning all over again.
                current=self.next_capture(phase)
                fresh,cards=self.observe(current,phase,self.turn,targets)
                why=replace(lease,deadline=float("inf")).check(fresh,time.monotonic())
                if not why:
                    if time.monotonic()-old.captured>4:
                        why="expired"
                        break
                    # Same plan, longer limit. The checks below still compare with the board it was made for.
                    limit=fresh.captured+1.2*fresh.max_age/MAX_AGE
                    lease=replace(lease,deadline=limit)
                    if self.armed and not replace(self.armed,deadline=float("inf")).check(fresh,time.monotonic()):
                        self.armed=replace(self.armed,deadline=max(self.armed.deadline,limit))
            if (kind in ("pass","step","key","select","aim") and time.monotonic()-old.captured<4
                    and (why=="stale" or why=="waiting for control confirmation" and fresh.owner==old.owner)):
                # After a longer gap between two pictures nobody counts as known until a second one agrees. Planning all over
                # for that took three seconds on 2026-12-26 at 20:39:48, and at 20:53:27 a walk was held back after a card had
                # been closed. At 23:05:46 a busy computer lost a whole turn that way, with Leech Life open and Whismur beside
                # us on a lit tile. It is enough that turn, points, cards, the battler and the target on its tile are the same
                # as before. Everything about the paint is still read from the last picture below.
                for _ in range(3):
                    current=self.next_capture(phase)
                    fresh,cards=self.observe(current,phase,self.turn,targets)
                    if fresh.hold not in ("waiting for control confirmation","stale"):     # stale: the picture came too late
                        break
                renewed=self.known_again(lease,fresh)
                held=self.known_again(mine,fresh) if mine else None
                if renewed and (kind!="aim" or held):
                    why,lease=("",renewed)
                    if kind=="aim":
                        self.armed=replace(held,deadline=max(held.deadline,renewed.deadline))
            if why or not phase.own(current):
                reject(why or "turn-changed")
            if (kind=="aim" and self.armed and time.monotonic()-old.captured<4
                    and not replace(self.armed,deadline=float("inf")).check(fresh,time.monotonic())):
                # The card we opened has a time limit of its own. On 2026-12-27 at 00:46:30, on a busy computer, it ran out while
                # Leech Seed lay open on a lit Machop: the card was closed again, and the turn was over.
                self.armed=replace(self.armed,deadline=max(self.armed.deadline,fresh.captured+fresh.max_age))
            if time.monotonic()-old.captured<4:
                # This picture has just confirmed the whole plan. The plan's own age must not end it while the paint is read:
                # that dropped one attack in 25. How old the picture itself may be stays as it is.
                lease=replace(lease,deadline=max(lease.deadline,fresh.captured+fresh.max_age))
            paints=phase.footprint(current,grid_origin(CASTER))
            marked={(t["u"],t["v"]) for t in paints["aim"]}
            if kind=="step" and fresh.resources[3:4]==("cover",):
                clear=next((p for p in paints["movement"] if point==(p["x"],p["y"])
                            and point==tuple(p.get("step",())) and p.get("coverage",0)>=.8),None)
                if (not clear or (clear["u"],clear["v"])==fresh.resources[4]
                        or not 0<abs(clear["u"])+abs(clear["v"])<=(3 if fresh.resources[1] is None else min(3,fresh.resources[1]))):
                    reject("cover-exit-unsafe")
            status="unknown"
            if kind in ("select","aim"):
                chosen=next((c for c in cards if c.slot==slot and move_key(index(),c)==mid),None)
                if not chosen or not mid or mid not in index().definitions:reject("unknown-card")
                timer=self.timers.get(fresh.epoch,fresh.actor.unit.binding,mid)
                timer.begin_turn(self.turn)
                status=timer.observe(fresh.seq,rights=True,pp=fresh.resources[0],cost=chosen.cost,disabled=chosen.disabled)
                if status!="ready":reject("resource-"+status)
            if kind=="select":
                if marked:reject("selection-already-active")
                self.old_log=phase.log(current)
            elif kind=="aim":
                # Whether the picture grew too old while its paint was read is checked below, where one more is taken for it. Here
                # that closed the open card: seen on 2026-12-27 at 04:20 in a test on a busy computer.
                if not self.armed or replace(self.armed,deadline=float("inf")).check(fresh,fresh.captured):reject("selection-changed")
                if tile not in marked:reject("no-live-indicator")
                policy="self" if chosen.intent in ("self_boost","self_heal") else "hostile"
                options=legal_aims(fresh,painted=marked,visible=marked,policy=policy)
                if tile not in {x.tile for x in options}:reject("uncertain-target")
                if policy=="hostile":
                    from adaptive_combat import aim_shape, risks_ally
                    shape=aim_shape(chosen)
                    friends=set(getattr(phase,"friendly_tiles",()))
                    count=getattr(phase,"friendly_count",0)
                    if risks_ally(shape,tile,fresh.actor.unit.tile,friends,count):
                        reject("ally-in-range")
                    if count>len(friends) and not focused_attack(mid,shape):
                        reject("ally-location-unknown")
            elif kind in ("cancel","burst"):
                if not self.armed or self.armed.move_id!=mid or not marked or self.armed.check(fresh,time.monotonic()):
                    reject("not-owned")
            elif kind=="step":
                # Any point of a painted tile will do. Which one is free of a body changes with every beat of a wing: on 2026-12-31
                # from 16:25:08 a Scyther's covered the middle of the tile, and the same walk was held back twelve times.
                if marked or not any(point==tuple(t.get("step",())) or
                                     abs(point[0]-t["x"])/32+abs(point[1]-t["y"])/16<=.8 for t in paints["movement"]):
                    reject("movement-not-legal")
            elif kind in ("pass","key") and (marked or self.armed):
                reject("selection-still-active")
            if lease.check(fresh,time.monotonic()):
                # The picture itself grew too old while its paint was read. On 2026-12-26 at 22:51:53, on a busy computer, that
                # dropped Leech Seed against Steelix, and the turn ran out over the new plan. The paint was right for this
                # board, so one more picture of the same board is enough.
                if time.monotonic()-old.captured<4:
                    again=self.next_capture(phase)
                    fresh,_=self.observe(again,phase,self.turn,targets)
                    lease=replace(lease,deadline=fresh.captured+fresh.max_age)
                    held=self.armed
                    if held and kind=="aim" and not replace(held,deadline=float("inf")).check(fresh,time.monotonic()):
                        held=self.armed=replace(held,deadline=max(held.deadline,lease.deadline))
                    if not phase.own(again) or kind=="aim" and (not held or held.check(fresh,time.monotonic())):
                        reject("expired")
                if lease.check(fresh,time.monotonic()):reject("expired")
            # Account separately for the final validation capture, host RPC
            # and end-to-end time since the planning observation. The latter
            # includes any time spent checking movement and overlays.
            dispatch=time.monotonic()
            started=time.perf_counter()
            try:
                outcome=sink()
                elapsed=time.perf_counter()-started
            except Held as stop:
                # Nobody took over. Leaving the fight here would forget who is who and start over at turn 1.
                reject(str(stop) or "clock ran out")
            except Exception as error:
                if "Pointer hotspot no longer matches" in str(error):
                    # The host sent nothing. That costs this one attempt, never the fight.
                    self.displaced=(self.turn,slot,(self.displaced[2] if self.displaced[:2]==(self.turn,slot) else 0)+1)
                    if self.displaced[2]>=2 and slot is not None and getattr(self,"action",None) is not None:
                        self.action.unavailable_turn[slot]=self.turn
                    reject("pointer-moved")
                self.reset()
                raise
            if kind=="select":
                self.armed=ActionLease.issue(fresh,slot,mid,ttl=2.5)
                self.last_select=(fresh.epoch,fresh.actor.unit.binding,mid,chosen,fresh.owner,self.turn)
                self.opened=((fresh.window,fresh.area),fresh.actor.unit.binding,slot,mid,self.turn,time.monotonic())
                timer.select()
                game=os.getenv("PZ_MOVE_GAME")
                if game:
                    if self.stream is None:self.stream=SelectionStream(game)
                    self.stream.send(phase.actor,slot)
            else:
                self.armed=None
            lead=max(0,round(1000*(dispatch-old.captured),2))
            self.decision(phase,fresh,kind,mid,status,"dispatched",
                          validation_ms=max(0,round(1000*(dispatch-fresh.captured),2)),
                          plan_ms=lead,rpc_ms=round(1000*elapsed,2),over_budget=lead>200)
            return outcome

        def click(x,y):
            point=x,y
            if point in SLOTS:
                raise ManualIntervention("a move card was clicked outside its own step")
            kind="pass" if point==(480,525) else "aim" if self.armed else "step"
            return invoke(lambda:original_click(x,y),kind,point=point)

        phase.click=click
        if getattr(phase,"press",None):
            original_press=phase.press
            phase.press=lambda name:invoke(lambda:original_press(name),"key")
        phase.click_here=lambda x,y:invoke(lambda:original_here(x,y),"aim",point=(x,y))
        phase.select_card=lambda card:invoke(lambda:original_select(card),"select",card)
        phase.cancel_card=lambda card:invoke(lambda:original_cancel(card),"cancel",card)
        if getattr(phase,"cast_here",None):
            original_cast=phase.cast_here
            phase.cast_here=lambda card:invoke(lambda:original_cast(card),"burst",card)
        phase.boundary=self
