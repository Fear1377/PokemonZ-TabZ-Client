"""Play the timed quest chain with the attached native game client."""
import argparse
from collections import Counter
from dataclasses import dataclass
from functools import cached_property
import json
import os
from pathlib import Path
from PIL import Image
import re
import time

import numpy as np

import nav
import campaign_battle
from campaign_state import STAGES, QuestState, completed_names
from training_options import QUEST_STAGES, quest_range
from training_options import CAMPAIGN_MODES
from control_priority import ManualIntervention
import world_routing
from transition_verify import TransitionVerifier, TransitionVerificationError
import fast_io
from forest_targets import beedrill_click, sightings
import karp_vision
import level_badge
import moon_flowers
from navigation import Corridor, distance, risk_map
import play
from precise_hit import gauges
from forest_priority import hostile_health, player_health
import quest
import recover
import tabs_io
import talk
import world

B = Path(__file__).resolve().parent
TOWN = "Tiny Pueblo"
MEADOW = "Mellow Meadow"
KOVE = "Karp Kove"
HEALER_TILE = (0,-1)
FOREST = "Bug Bite Forest"
PASS = "Blue Nest Pass"
ANCHORS = ((0,0),(3,2),(-3,-9),(-18,-16),(-34,-33),(7,11),(4,69),(24,107),(27,144),(16,155),(14,164))
ROUTE = tuple(map(tuple,json.loads((B/"routes.json").read_text())["healer-to-beedrill"]["tiles"]))
PATROL_SECONDS = 90
ROUTE_HUNTS = ("Rattata", "Weedle")


class Retry(RuntimeError):
    """A verified action can be attempted again from the current checkpoint."""

class KoveExit(Exception):
    """The viewport crossed between the two separately registered atlases."""

class AreaChanged(Exception):
    """Interrupt a movement batch before its frame is added to the old atlas."""



def hud(frame, key, default=None):
    return frame.info.get("hud",{}).get(key,default)


def confident(matches, score=.60, margin=.075):
    return bool(matches and matches[0][0]>=score and
                (len(matches)==1 or matches[0][0]-matches[1][0]>=margin))


def projected(pos, x, y):
    r,u = nav.px(x-pos[0],y-pos[1])
    return 480+r,256+u


def relative(x, y):
    return round((x-480)/64+(y-256)/32), round((x-480)/64-(y-256)/32)


def wait_for(observe, seconds, pause=.09):
    end = time.monotonic()+seconds
    while time.monotonic()<end:
        result = observe()
        if result:
            return result
        time.sleep(pause)
    return None


@dataclass
class QuestPatrol:
    """Track quest credit independently of changes in map position."""
    waypoints: tuple
    progress: int
    credited_at: float
    switched_at: float
    sector: int = 0
    index: int = 0

    def observe_credit(self, progress, now):
        if progress > self.progress:
            self.progress = progress
            self.credited_at = now

    def take(self, now):
        sectors = self.waypoints[:4], self.waypoints[4:]
        area = sectors[self.sector]
        expired = now - max(self.credited_at, self.switched_at) >= PATROL_SECONDS
        reason = None
        if expired or self.index >= len(area):
            if expired or self.credited_at <= self.switched_at:
                self.sector = 1-self.sector
                reason = "quest credit timer" if expired else "patrol pass finished without credit"
                area = sectors[self.sector]
            self.switched_at = now
            self.index = 0
        point = area[self.index]
        self.index += 1
        return point, reason


class RunNav(nav.Nav):
    def __init__(self, name, emit):
        super().__init__(name,persist=False)
        self.emit = emit
        self.scene = None
        self.species = None
        self.threats = {}
        self.patrol_hazards = {}
        self.last_field_at = None
        self.first_input_logged = False
        self.sighting_frame = None
        self.recent_sightings = []
        self.survey_only=False
        self.allow_ordinary_encounter=False
        self.avoid_encounters_to_heal=False
        self.transit_blocks={}

    def run_cap(self):
        return 1 if self.survey_only or self.scene==FOREST else super().run_cap()

    def save(self, now=False):
        # Keep the bundled atlas immutable and keep overlay changes in memory.
        pass

    def rawlook(self):
        frame = super().rawlook()
        label=hud(frame,"map")
        moving_from=getattr(self,"_walking_area",None)
        if moving_from and not label:
            # A loading frame is not a valid translation of the previous view.
            for _ in range(10):
                time.sleep(.09)
                frame=super().rawlook()
                label=hud(frame,"map")
                if label:
                    break
            if not label:
                self.frame=None
                raise Retry("Map label unavailable after movement.")
        if self.name=="kove" and self.scene==KOVE and label==MEADOW:
            raise KoveExit
        if moving_from and label!=moving_from:
            raise AreaChanged(label)
        self.scene = label
        return frame

    def commit(self, frame, position):
        self.pos = tuple(map(int, position))
        self.raw = frame
        self.frame = nav.nav_day(frame)
        self.scene = hud(frame,"map")
        self.free.add(self.pos)
        if self.scene:
            self.labels[self.pos] = self.scene
        self.paint(self.frame)
        return True

    def forest_match(self, frame):
        if self.name != "main" or hud(frame,"map") != FOREST or not campaign_battle.field_is_clear(frame):
            return None
        from forest_locator import locate
        return locate(frame)

    def verify_transition(self, previous_area, expected_area=None, timeout=8, predicted=None):
        """Confirm a stable new HUD area and independently relocalize on its atlas.

        A scene-label change alone is not enough to resume movement. Two nearby
        visual matches must agree before the new position is committed.
        """
        def observe():
            # Bypass rawlook's Kove-specific control-flow exception: this verifier
            # is for the main shared world atlas and needs the raw HUD observation.
            frame = nav.Nav.rawlook(self)
            return frame, hud(frame, "map")

        def locate(frame, area):
            forest = self.forest_match(frame)
            if forest:
                return forest
            picture=self.field_picture(frame)
            if predicted is not None:
                old=self.pos
                try:
                    self.pos=predicted
                    local=self.locate(3,picture)
                finally:
                    self.pos=old
                if confident(local) and self.labels.get(local[0][1],area)==area:
                    return local[0]
            matches = self.find(picture)
            matches = [(score, tile) for score, tile in matches
                       if self.labels.get(tile) in (None, area)]
            return matches[0] if confident(matches, .60, .075) else None

        verifier = TransitionVerifier(
            observe=observe, locate=locate, commit=self.commit, emit=self.emit
        )
        result = verifier.verify(previous_area, expected_area=expected_area, timeout=timeout)
        return result

    @cached_property
    def crossing_reference(self):
        reference = Image.new("RGB", (960,608))
        with Image.open(B / "atlas/forest-crossing.png") as patch:
            reference.paste(patch, nav.VIEW[:2])
        return reference

    def locate_crossing(self, frame, anchor):
        if (self.name!="main" or hud(frame,"map")!=FOREST or
                not (9<=anchor[0]<=25 and 93<=anchor[1]<=106)):
            return None
        current = nav.nav_day(frame)
        offsets = [(x,y) for x in range(-9,10) for y in range(-7,8) if abs(x)+abs(y)<=9]
        offset, score = self.shift(self.crossing_reference, current, offsets)
        if score < .88:
            return None
        _, next_score = self.shift(self.crossing_reference, current,
                                   [step for step in offsets if step!=offset])
        if score-next_score >= .06:
            return float(score), (23+offset[0],99+offset[1])
        return None

    def meadow_match(self,area,matches):
        """Break a tree-line tie only when the best candidate has both map proofs."""
        if self.name!="main" or area!=MEADOW or len(matches)<2 or confident(matches):
            return False
        score,tile=matches[0]
        if (score<.95 or self.labels.get(tile)!=MEADOW or tile not in self.free
                or world.area(tile)!="Plains1" or world.state(tile)!=1):
            return False
        # An equally good surveyed or traversable Meadow candidate keeps the
        # location ambiguous. Never promote the runner-up by dropping the lead.
        return all(score-value>=.075 or
                   (other not in self.labels and other not in self.free and world.area(other)=="area")
                   for value,other in matches[1:])

    def fix(self, expected=(), field=None, post_battle=False):
        started = time.monotonic()
        anchor = self.pos
        expected = tuple(dict.fromkeys(tuple(p) for p in expected if p is not None))
        repeats = Counter()
        tree_tile = None
        for attempt in range(4):
            frame = field if attempt==0 and field is not None else self.rawlook()
            if not campaign_battle.field_is_clear(frame):
                tree_tile = None
                time.sleep(.09)
                continue
            forest = self.forest_match(frame)
            if forest:
                score, tile = forest
                if tree_tile == tile:
                    self.emit("forest position verified from trees",tile=tile,score=round(score,3))
                    return self.commit(frame,tile)
                tree_tile = tile
                time.sleep(.09)
                continue
            tree_tile = None
            crossing = self.locate_crossing(frame, anchor) if attempt in (0,2) else None
            if crossing:
                matches = [crossing]
            elif attempt<=1 and expected:
                pic = self.field_picture(frame)
                matches = []
                for p in expected[:3]:
                    self.pos = p
                    matches.extend(self.locate(4 if post_battle else 2,pic))
                scores = {}
                for score,tile in matches:
                    scores[tile]=max(score,scores.get(tile,0))
                matches=sorted(((value,tile) for tile,value in scores.items()),reverse=True)
            else:
                matches = self.find(self.field_picture(frame))
            if matches:
                score,tile = matches[0]
                repeats[tile] += 1
                local = any(distance(tile,p)<=(4 if post_battle else 2) for p in expected)
                area=hud(frame,"map")
                same_area=self.labels.get(tile,area)==area
                clustered=all(distance(other,tile)<=1 or score-value>=.10 for value,other in matches[1:])
                repeated_match=repeats[tile]>=2 and same_area and (local or clustered) and confident(matches,.62,.025)
                repeated_meadow=(area==MEADOW and repeats[tile]>=2 and same_area
                                 and confident(matches,.92,.05))
                isolated_cluster=any(distance(other,tile)<=1 for _,other in matches[1:]) and all(
                    distance(other,tile)<=1 or score-value>=.16 for value,other in matches[1:])
                repeated_crossing=(post_battle and area==FOREST and 13<=tile[0]<=25 and 96<=tile[1]<=106
                                   and repeats[tile]>=2 and same_area and isolated_cluster and confident(matches,.55,.035))
                verified_meadow=self.meadow_match(area,matches)
                if verified_meadow:
                    self.emit("Meadow location disambiguated from world map",tile=tile,alternative=matches[1][1])
                if crossing or (same_area and confident(matches)) or repeated_match or repeated_crossing or repeated_meadow or verified_meadow:
                    self.emit("position verified",tile=tile,score=round(score,3),
                              seconds=round(time.monotonic()-started,3))
                    return self.commit(frame,tile)
        self.pos=anchor
        self.frame=None
        raise Retry("Could not verify position on the current map.")

    def heat(self):
        return risk_map((tile,2,weight) for tile,weight in self.threats.items())

    def route_hint(self,tile,key,nxt):
        if self.name!="main" or self.scene not in (TOWN,MEADOW,FOREST,PASS):
            return 0
        if self.scene==FOREST and world_routing.state(nxt) not in (1,4):
            return None
        if self.scene==TOWN and tile==(7,4) and key=="Down":
            return None
        if (nxt in world.source_hazards() or world_routing.state(nxt) in (3,5)
                or self.transit_blocks.get((tile,key),0)>time.monotonic()):
            return None
        if nxt not in self.free and world.state(nxt)==2:
            return None
        return min(6,world.cost(nxt)//3) if self.species in (None,"Beedrill") else 0

    def known_sightings(self):
        if self.frame is None:
            return []
        if self.sighting_frame is self.frame:
            return self.recent_sightings
        self.sighting_frame = self.frame
        area = hud(self.frame,"map")
        if area in (MEADOW,KOVE):
            detected = karp_vision.read(self.frame)
            rows = [("Rattata",f["x"],f["y"]+15) for f in detected["rats"]]
            rows += [(f["kind"],f["x"],f["y"]+15) for f in detected["wild"]
                     if f["kind"]!="wild_rattata"]
        elif area in (FOREST,PASS):
            rows = sightings(self.frame)
        else:
            rows = []
        self.recent_sightings = rows
        return rows

    def foes(self):
        out=[]
        for name,x,y in self.known_sightings():
            if name==self.species:
                continue
            dr,du=relative(x,y)
            radius=4 if name in ("Beedrill","Vespiquen","Pidgeotto") else 1
            out.extend((self.pos[0]+dr+a,self.pos[1]+du+b)
                       for a in range(-radius,radius+1) for b in range(-radius,radius+1)
                       if abs(a)+abs(b)<=radius)
        if self.species=="Beedrill":
            for (r,u),expires in self.patrol_hazards.items():
                if expires>time.time():
                    out.extend((r+dx,u+dy) for dx in range(-4,5) for dy in range(-4,5)
                               if abs(dx)+abs(dy)<=4)
        return out

    def transit_hazards(self):
        """Keep away from bosses even when ordinary encounters are allowed.

        If a boss moved into range, allow only tiles farther from its center.
        """
        centers=set()
        for name,x,y in self.known_sightings():
            if name in ("Beedrill","Vespiquen","Pidgeotto") and name!=self.species:
                dx,dy=relative(x,y)
                centers.add((self.pos[0]+dx,self.pos[1]+dy))
        centers.update(tile for tile,expiry in self.patrol_hazards.items() if expiry>time.time())
        hazards=set()
        for center in centers:
            radius=min(4,distance(self.pos,center))
            hazards.update((center[0]+dx,center[1]+dy) for dx in range(-radius,radius+1)
                           for dy in range(-radius,radius+1) if abs(dx)+abs(dy)<=radius)
        return hazards

    def clear(self, tiles):
        if not self.transit_hazards().isdisjoint(tiles):
            return False
        if self.avoid_encounters_to_heal and self.scene!=TOWN:
            return set(self.foes()).isdisjoint(tiles)
        return self.allow_ordinary_encounter or self.transit_occupants().isdisjoint(tiles)

    def step(self, key, n=1, again=False):
        moving_after = self.last_field_at
        if moving_after is not None and not self.first_input_logged:
            self.emit("post-fight first command",seconds=round(time.monotonic()-moving_after,3))
            self.first_input_logged=True
        old=self.pos
        self._walking_area=self.scene
        try:
            moved=super().step(key,n,again)
        except AreaChanged as crossing:
            # Both the level runner and the quest runner use this same step.
            # Never let the path follower send another key using old coordinates.
            self.frame=None
            dx,dy=nav.STEP[key]
            try:
                self.verify_transition(self._walking_area,expected_area=crossing.args[0],
                                       predicted=(old[0]+n*dx,old[1]+n*dy))
            except TransitionVerificationError as error:
                self.emit("area transition could not be verified",from_area=self.scene,
                          observed_area=crossing.args[0],reason=str(error))
                raise Retry(str(error)) from error
            moved=distance(old,self.pos)
        finally:
            self._walking_area=None
        if moving_after is not None and self.pos!=old and moved:
            self.last_field_at=None
            self.emit("post-fight movement",seconds=round(time.monotonic()-moving_after,3),
                      startTile=old,endTile=self.pos,direction=key)
        return moved

    def walk(self, goal, near=0, seconds=70, until=None, radius=None):
        origin=self.pos
        started=time.monotonic()
        ok=None
        if self.name=="main" and not self.survey_only and self.scene in world_routing.TRANSIT_AREAS:
            ok=world_routing.follow(self,goal,near,seconds,until,radius)
        remaining=seconds-(time.monotonic()-started)
        if ok is not True and remaining>0:
            # A source route can be cut off by live gates or trees. Use the
            # verified atlas and live terrain while honoring the same hazards.
            ok=self.goto(goal,near,remaining,True,until,radius)
        self.emit("movement",source=origin,tile=self.pos,destination=goal,
                  seconds=round(time.monotonic()-started,3),reached=ok)
        return ok

    def transit_occupants(self):
        return { (self.pos[0]+dx,self.pos[1]+dy) for name,x,y in self.known_sightings()
                 for dx,dy in [relative(x,y)] if name!=self.species }

    def target(self, species):
        rows = self.known_sightings()
        options = []
        for name,x,y in rows:
            if name.casefold()!=species.casefold():
                continue
            dr,du = relative(x,y)
            gap = abs(dr)+abs(du)
            if not 0<gap<=(10 if species=="Beedrill" else 7):
                continue
            tile = self.pos[0]+dr, self.pos[1]+du
            if species=="Rattata" and (self.scene!=MEADOW or tile[1]>26):
                continue
            if species=="Weedle" and self.scene==FOREST and tile[1]>97:
                continue
            if species=="Beedrill":
                company=[other for other,cx,cy in rows if other=="Vespiquen"
                         and distance((dr,du),relative(cx,cy))<=6]
            elif species in ("Pidgey","magikarp","feebas"):
                company = []
            elif species in ROUTE_HUNTS:
                # Same-species packs can credit more than one kill. Leave a
                # wider berth for nearby bosses on a regular quest patrol.
                company = [other for other,cx,cy in rows if other!=species and
                           abs(cx-x)+2*abs(cy-y)<=(170 if other in ("Beedrill","Vespiquen") else 70)]
            else:
                company = [other for other,cx,cy in rows if
                           20<abs(cx-x)+2*abs(cy-y)<128]
            if company:
                continue
            pack = sum(name==species and 20<abs(cx-x)+2*abs(cy-y)<128 for name,cx,cy in rows)
            options.append((-pack if species in ROUTE_HUNTS else 0,gap,x,y,tile))
        return min(options, default=None)


class Campaign:
    def __init__(self, directory, mode):
        self.directory=directory
        self.directory.mkdir(parents=True,exist_ok=True)
        self.mode=mode
        world.set_mode("avoid")
        self.main=RunNav("main",self.event)
        self.path=self.main
        self.stage=self.state=None
        self.failed_tiles={}
        self.journal_at=0
        self.pending_quest_journal=False
        self.previous_dialog=None
        self.corridors={}
        self.last_combat_health=None
        self.boss_route_index=None
        self.last_beedrill_approach=None
        self.quest_patrols={}

    def event(self, event, **details):
        row = dict(event=event,at=time.time(),**details)
        if self.stage:
            row["quest"]=self.stage.name
        with (self.directory/"events.jsonl").open("a",encoding="utf8") as f:
            f.write(json.dumps(row, default=str)+"\n")

    def status(self, text):
        print(text,flush=True)

    def checkpoint(self):
        if self.state is not None:
            if self.path.frame is not None:
                self.state.tile=list(self.path.pos)
            self.state.save(self.checkpoint_path)

    def prompt(self):
        text,buttons=talk.dialog()
        text=text or ""
        if "evolv" in text.casefold() and any(word in text.casefold() for word in ("budew","roselia","your pokémon","your pokemon")):
            for choice in ("Yes","Ok"):
                if choice in buttons and (text,choice)!=self.previous_dialog:
                    if play.press_button(choice):
                        self.previous_dialog = text,choice
                        self.event("verified evolution dialog",choice=choice)
                        return None, []
        return text,buttons

    def load_active_stage(self, choices):
        for stage in reversed(choices):
            name=re.sub("[^a-z]+","-",stage.name.lower()).strip("-")
            file=self.directory/(name+".json")
            state=QuestState.load(file,stage)
            if state.phase in ("hunt","turn-in") and state.tile:
                self.stage,self.state,self.checkpoint_path=stage,state,file
                return state.tile
        return None

    def restore(self, saved_anchor=None):
        for _ in range(12):
            try:
                return self.restore_field(saved_anchor)
            except nav.Battle:
                self.event("new encounter before route restore completed")
        raise Retry("Consecutive encounters prevented route restore.")

    def restore_field(self, saved_anchor=None):
        frame=fast_io._raw_snap()
        area=hud(frame,"map")
        if saved_anchor is not None and area:
            anchor=tuple(saved_anchor)
            if any(label==area and distance(point,anchor)<=3 for point,label in self.main.labels.items()):
                self.path.pos=anchor
        if play.roster(frame):
            self.battle(frame)
            frame=fast_io._raw_snap()
        elif area==TOWN:
            words,buttons=self.prompt()
            if "all done! be safe from now on!" in " ".join(words.casefold().split()) and "Ok" in buttons:
                if play.press_button("Ok"):
                    self.last_combat_health=1.0
                    frame=fast_io._raw_snap()
            elif self.acknowledge_heal(words,buttons):
                frame=fast_io._raw_snap()
        if hud(frame,"map")==KOVE:
            self.path=RunNav("kove",self.event)
            self.path.fix(((0,0),(-11,26)),frame)
            try:
                for approach in ((-11,26),(-11,23),(-11,26)):
                    previous=self.path.pos
                    self.travel(approach,seconds=30,until=lambda p:p.scene!=KOVE)
                    frame=fast_io._raw_snap()
                    if hud(frame,"map")!=KOVE:
                        break
                    if self.path.pos==(-11,26):
                        self.path.step("Up")
                    elif self.path.pos==previous:
                        self.path.fix((),frame)
            except KoveExit:
                pass
            frame=fast_io._raw_snap()
            if hud(frame,"map")==KOVE:
                raise Retry("The recorded Karp Kove exit could not be reached.")
        self.path=self.main
        anchor=self.state.tile if self.state else saved_anchor
        self.path.fix((anchor,(-34,-33),(3,2)),frame,post_battle=saved_anchor is not None)

    def read(self, completed=False):
        started=time.monotonic()
        rows=quest.read(completed)
        self.event("journal",completed=completed,readable=rows is not None,
                   seconds=round(time.monotonic()-started,3),pages=rows)
        if not completed and rows is not None:
            self.journal_at=time.monotonic()
            self.pending_quest_journal=False
            if self.state and self.state.observe(rows,self.stage):
                patrol = self.quest_patrols.get(self.stage.species)
                if patrol is not None:
                    patrol.observe_credit(self.state.progress,self.journal_at)
                self.event("quest progress",phase=self.state.phase,progress=self.state.progress)
                self.checkpoint()
        return rows

    def battle(self, frame=None):
        for _ in range(8):
            try:
                return self.resolve_battle(frame)
            except nav.Battle:
                self.event("new encounter before field navigation")
                frame=None
        raise Retry("Eight consecutive encounters prevented field navigation.")

    def resolve_battle(self, frame=None):
        frame=frame if frame is not None else fast_io._raw_snap()
        started=time.monotonic()
        pos=self.path.pos
        area=hud(frame,"map") or self.path.scene
        target=self.stage.species if self.stage else ""
        entering_health=player_health(frame,gauges)
        entering_level=level_badge.read(frame)["level"]
        damage_log=[]
        def emit(event, **data):
            if "log" in data and isinstance(data["log"],list):
                damage_log.extend(data["log"])
            if event=="scene" and data.get("health") is not None:
                self.last_combat_health=data["health"]
            self.event(event,**data)
        move_on_exit=None
        if target=="Beedrill" and area==FOREST and 13<=pos[0]<=22 and 97<=pos[1]<=101:
            nearby=(("Right",(pos[0]+1,pos[1])),("Up",(pos[0],pos[1]+1)))
            direction=next((key for key,tile in nearby if tile in self.path.free),None)
            if direction:
                def move_toward_crossing():
                    fast_io.move(direction,.42)
                    self.event("movement on the first clear field frame",tile=pos,direction=direction)
                move_on_exit=move_toward_crossing
        done=campaign_battle.fight(prefer_beedrill=target=="Beedrill",emit=emit,
                                 target=target if area!=KOVE else None,move_on_exit=move_on_exit)
        if not done:
            raise Retry("The battle did not reach a verified field view.")
        def field():
            result=fast_io._raw_snap()
            return result if campaign_battle.field_is_clear(result) else None
        field_frame=done if isinstance(done,Image.Image) else wait_for(field,6)
        if field_frame is None:
            raise Retry("The battle ended before the field recovered.")
        field_at=time.monotonic()
        appeared=hud(field_frame,"map")
        target_name=re.compile(r"\b(?:wild|boss)\s+"+re.escape(target)+r"\b",re.I) if target else None
        event_log=list(hud(frame,"log",[]) or [])+damage_log
        confirmed_target=bool(hostile_health(frame,target) or
                              (target_name and any(target_name.search(line) for line in event_log)))
        vespiquen=target=="Beedrill" and any(re.search(r"\bBoss Vespiquen\b",line,re.I) for line in event_log)
        if vespiquen and area==FOREST and pos[1]<145:
            self.main.patrol_hazards[pos]=time.time()+1500
        defeat=appeared==TOWN and area not in (None,TOWN)
        if target in (*ROUTE_HUNTS,"Beedrill") and not confirmed_target and area in (MEADOW,FOREST):
            self.path.threats[pos]=min(16,self.path.threats.get(pos,0)+(12 if vespiquen else 5))
        self.event("battle result",area=area,tile=pos,target=target,confirmed=confirmed_target,
                   result="fainted" if defeat else "returned to field",
                   entryHealth=entering_health,seconds=round(field_at-started,3),
                   nearbyBoss="Vespiquen" if vespiquen else None)
        incidental_forest_fight=target=="Beedrill" and area==FOREST and not confirmed_target and not defeat
        needs_journal=self.state and self.state.phase=="hunt" and appeared!=KOVE and (
            confirmed_target or target=="Rattata")
        if needs_journal:
            self.pending_quest_journal=True
        early_journal=needs_journal and not defeat and field_frame.info.get("game_window_active")
        if early_journal:
            self.read()
        if defeat:
            self.last_combat_health=None
            self.boss_route_index=None
            self.last_beedrill_approach=None
            self.path.threats[pos]=min(8,self.path.threats.get(pos,0)+3)
            if self.state:
                self.state.loss(confirmed_target,level_badge.read(field_frame)["level"])
                self.checkpoint()
            words,buttons=self.prompt()
            if "be safe from now on" in (words or "").casefold() and "Ok" in buttons:
                play.press_button("Ok")
        if appeared!=KOVE and self.path.name=="kove":
            self.path=self.main
        if self.path.name=="main":
            expected=((0,0),(3,2)) if defeat else (pos,)
        else:
            expected=(pos,(-11,26))
        modal_pixels=np.asarray(field_frame.crop((15,382,354,439)))
        level_changed=level_badge.read(field_frame)["level"]!=entering_level
        possible_dialog=level_changed or not field_frame.info.get("game_window_active") or (modal_pixels>235).all(2).mean()>.35
        if not defeat and possible_dialog and (not incidental_forest_fight or level_changed):
            self.prompt()
        self.path.fix(expected,field=None if defeat else field_frame,post_battle=not defeat and area==appeared)
        self.path.last_field_at=field_at
        self.path.first_input_logged=False
        if needs_journal and not early_journal:
            self.read()
        self.checkpoint()
        if incidental_forest_fight and self.path.scene==FOREST:
            sighting=self.path.target("Beedrill") if self.path.pos[1]>=145 else None
            if sighting and sighting[1]<=2:
                if self.engage_visible_beedrill(sighting):
                    self.path.frame=self.path.rawlook()
                else:
                    self.leave_encounter_tile(sighting[-1])
            elif not sighting:
                self.leave_encounter_tile()

    def engage_visible_beedrill(self,sighting):
        _,_,x,y,tile=sighting
        approach=(self.path.pos,tile)
        if approach==self.last_beedrill_approach:
            return False
        point=beedrill_click(self.path.frame,x,y)
        if not point:
            return False
        self.last_beedrill_approach=approach
        self.event("engaging the visible Beedrill",tile=tile,point=point,fromTile=self.path.pos)
        fast_io.click(*point)
        return True

    def leave_encounter_tile(self, target_tile=None):
        origin=self.path.pos
        guide=next((goal for goal in ((24,107),(24,121),(29,140),(16,155),(14,164)) if goal[1]>origin[1]),(14,164))
        if origin[0]<=22 and 117<=origin[1]<=140:
            east_lane=((24,121),(25,128),(29,132),(29,140),(26,145))
            guide=min((tile for tile in east_lane if tile[1]>=origin[1]-4),key=lambda tile:distance(tile,origin))
        if target_tile is not None:
            guide=target_tile
        avoid=set(self.path.foes())
        heat=self.path.heat()
        options=[]
        for key,(dx,dy) in nav.STEP.items():
            tile=(origin[0]+dx,origin[1]+dy)
            if (tile not in self.path.free or not self.path.clear((tile,))
                    or self.path.edge_cooldown.get((origin,key),0)>time.monotonic()):
                continue
            gap=distance(tile,guide)
            options.append((gap>=distance(origin,guide),tile in avoid,heat.get(tile,0),gap,key))
        if options:
            _,_,_,_,key=min(options)
            self.path.step(key)

    def travel(self, goal, near=0, seconds=75, until=None, radius=None):
        remaining=seconds
        phase=self.state.phase if self.state else None
        for _ in range(8):
            if remaining<=0:
                break
            started=time.monotonic()
            try:
                return self.path.walk(goal,near,remaining,until,radius)
            except nav.Battle:
                remaining-=time.monotonic()-started
                self.battle()
                if self.state and (self.state.phase!=phase or self.hunt_needs_healing()):
                    return False
            except RuntimeError as error:
                elapsed=time.monotonic()-started
                if "lost track" not in str(error):
                    raise
                self.path.fix((self.path.pos,))
                remaining-=elapsed
        return False

    def interact(self, ready):
        giver=self.stage.giver
        text,buttons=self.prompt()
        if giver.casefold() in text.casefold() and buttons:
            return text,buttons
        self.path.species=None
        if self.mode!="level" and self.path.pos[1]>=48 and self.path.scene in (MEADOW,FOREST,PASS):
            self.follow_corridor(back=True)
        self.travel(self.stage.tile,1,180)
        if distance(self.path.pos,self.stage.tile)>2 or self.path.scene!=TOWN:
            raise Retry("Could not reach the verified quest giver tile.")
        frame=self.path.rawlook()
        x,y=projected(self.path.pos,*self.stage.tile)
        pixels=np.asarray(frame)[max(0,y-55):y-12,max(0,x-27):x+28]
        r,g,b=np.moveaxis(pixels,-1,0)
        red=(r>175)&(g<90)&(b<115)
        blue=(r<100)&(g>115)&(b>195)
        for mask in (red,blue) if ready else (blue,red):
            ys,xs=np.nonzero(mask)
            if len(xs)>=12:
                mx,my=x-27+int(np.median(xs)),y-55+int(np.median(ys))
                outline=np.asarray(frame)[my-9:my+10,mx-9:mx+10]
                if (outline>210).all(2).sum()>=6:
                    fast_io.click(mx,my+15)
                    break
        else:
            raise Retry("The quest giver's outlined marker is absent.")
        def answer():
            page=self.prompt()
            return page if giver.casefold() in (page[0] or "").casefold() and page[1] else None
        result=wait_for(answer,1.8)
        if result is None:
            raise Retry("The named quest giver did not respond.")
        return result

    def dialogue(self, reward=False):
        text,buttons=self.interact(reward)
        offered=[]
        if reward and "Ok" in buttons and self.state.reward is None:
            self.state.reward=time.time()
            self.event("reward dialogue",rewardAt=self.state.reward)
            self.checkpoint()
        for _ in range(8):
            if self.stage.giver.casefold() not in (text or "").casefold():
                break
            offered.append(text)
            match=any(phrase.casefold() in page.casefold() for phrase in self.stage.offer for page in offered)
            if "Yes" in buttons:
                if reward or not match or self.state.accepted is not None:
                    break
                clicked=time.time()
                if not play.press_button("Yes"):
                    raise Retry("The named quest offer did not accept the action.")
                self.state.accepted=clicked
                self.event("quest accepted",acceptedAt=clicked)
                self.checkpoint()
            elif "Ok" in buttons:
                if not play.press_button("Ok"):
                    break
            else:
                break
            previous=(text,buttons)
            new=wait_for(lambda: (page if (page:=self.prompt())!=previous else None),1.1)
            if new is None:
                break
            text,buttons=new

    def acknowledge_heal(self, text, buttons, requested=False):
        words=" ".join((text or "").casefold().split())
        known_reply=words in recover.HEALED
        if "Ok" not in buttons or not (known_reply or requested and re.search(r"heal|happiny|recover|restore",words)):
            return False
        if known_reply and recover.TABS:
            if not recover.heal_and_return():
                return False
        elif not play.press_button("Ok"):
            return False
        self.last_combat_health=1.0
        self.event("healed")
        return True

    def heal(self):
        self.path.species=None
        if self.path.pos[1]>=48 and self.path.scene in (MEADOW,FOREST,PASS):
            self.follow_corridor(back=True)
        self.travel(HEALER_TILE,0,190)
        if self.path.scene!=TOWN or self.path.pos!=HEALER_TILE:
            return False
        return self.heal_at_center()

    def heal_at_center(self):
        if self.acknowledge_heal(*self.prompt()):
            return True
        box=recover.healer_house(fast_io.snap())
        if box is None:
            return False
        fast_io.click(box[0]+30,box[1]+86)
        def answer():
            text,buttons=self.prompt()
            named=bool(re.search(r"heal|happiny|recover|restore",text or "",re.I))
            return (text,buttons) if named and "Yes" in buttons else None
        if not wait_for(answer,2.2) or not play.press_button("Yes"):
            return False
        return bool(wait_for(lambda:self.acknowledge_heal(*self.prompt(),requested=True),7))

    def hunt_needs_healing(self, frame=None):
        # Training/quest runs continue until the game knocks the party out;
        # knockout already returns the player to the healer.
        return False

    def patrol(self, point, species):
        if self.path.frame is None:
            self.path.fix((self.path.pos,), post_battle=True)
        self.path.species=species
        if not self.path.target(species):
            seconds=max(23,min(100,1.6*distance(self.path.pos,point))) if species in ROUTE_HUNTS else 45
            patrol=self.quest_patrols.get(species)
            scout_spawn=(species=='Rattata' and patrol is not None and time.monotonic()-patrol.credited_at>100
                         and not self.hunt_needs_healing())
            self.path.allow_ordinary_encounter=scout_spawn
            try:
                self.travel(point,0 if scout_spawn else 1,seconds,until=lambda p:bool(p.target(species)))
            finally:
                self.path.allow_ordinary_encounter=False
            if self.state.phase!="hunt" or self.hunt_needs_healing():
                return
        beginning = self.path.target(species)
        if beginning is None:
            return
        _,gap,x,y,tile=beginning
        if gap>2:
            self.travel(tile,1,16 if species=="Beedrill" else 9,
                        radius=max(9,gap+3) if species=="Beedrill" else 9)
            if self.state.phase!="hunt" or self.hunt_needs_healing():
                return
        try:
            self.path.frame=nav.nav_day(self.path.rawlook())
            now=self.path.target(species)
            if now and now[1]<=2:
                _,_,x,y,_=now
                if species=="Beedrill":
                    if not self.engage_visible_beedrill(now):
                        self.leave_encounter_tile(now[-1])
                        return
                else:
                    fast_io.click(x,y-7)
                time.sleep(.15)
                self.path.frame=nav.nav_day(self.path.rawlook())
        except nav.Battle:
            self.battle()

    def follow_corridor(self, back=False, stop_area=None):
        if self.path.frame is None:
            self.path.fix((self.path.pos,))
        if not back and not stop_area and self.stage.species=="Beedrill" and self.path.scene==FOREST:
            return self.follow_boss_route()
        if self.path.scene in world_routing.TRANSIT_AREAS and not self.path.survey_only:
            if world_routing.state(self.path.pos) in (1,4) or self.path.pos in self.path.free:
                if back:
                    goal,near,until=(3,6),1,lambda path:path.scene==TOWN
                elif stop_area==FOREST:
                    goal,near,until=(5,65),0,lambda path:path.scene==FOREST
                else:
                    goal,near,until=ROUTE[-1],1,None
                if world_routing.route(self.path.pos,goal,near,verified_origin=self.path.pos in self.path.free):
                    return self.travel(goal,near,150,until=until)
        line=ROUTE[::-1] if back else ROUTE
        route_key=(back,stop_area)
        index=self.corridors.get(route_key)
        if index is None:
            index=Corridor(line)
            index.initialize(self.path.pos)
            self.corridors[route_key]=index
        reached_area=(lambda path:path.scene==stop_area) if stop_area else None
        try_entry=True
        endpoint=line[-1]
        if back and self.path.pos[1]<=48:
            return True
        if back and self.path.pos[1]>endpoint[1]+145 and distance(self.path.pos,ROUTE[-1])>4:
            self.travel(ROUTE[-1],3,150)
        for _ in range(100):
            if reached_area and reached_area(self.path):
                return True
            if try_entry and stop_area==FOREST and self.path.scene==MEADOW and self.path.pos[1]>=48:
                try_entry=False
                avoid=set(self.path.foes())
                entries={(4,65),(5,65),(8,65),(2,65)}
                entries.update(tile for tile,area in self.path.labels.items()
                               if area==FOREST and self.path.labels.get((tile[0],tile[1]-1))==MEADOW)
                routes=[(sum(5 if tile in avoid else 1 for tile in route),len(route),entry)
                        for entry in entries if entry[1]<=70
                        and (route:=self.path.route(entry,avoid=avoid,radius=24))]
                if routes:
                    _,_,entry=min(routes)
                    self.travel(entry,0,36,until=reached_area,radius=24)
                    if reached_area(self.path):
                        return True
            if (back and self.path.pos[1]<=48) or (not back and distance(self.path.pos,endpoint)<=1):
                return True
            if not back and self.state.phase!="hunt":
                return False
            aim=index.target(self.path.pos)
            if aim is None:
                # Reset from a verified field position only after a genuine respawn or displacement.
                index.initialize(self.path.pos)
                aim=index.target(self.path.pos)
            if aim is None:
                avoid=set(self.path.foes())
                nearby=sorted(line,key=lambda tile:distance(tile,self.path.pos))[:12]
                routes=[(sum(5 if tile in avoid else 1 for tile in route),result)
                        for result in nearby if (route:=self.path.route(result,avoid=avoid,radius=28))]
                if not routes:
                    return False
                _,aim=min(routes)
                self.event("rejoining the surveyed route",tile=self.path.pos,goal=aim)
            old=self.path.pos
            self.travel(aim,0,18,until=reached_area,radius=14)
            if reached_area and reached_area(self.path):
                return True
            if not back and self.hunt_needs_healing():
                return False
            if self.path.pos==old:
                self.event("corridor segment obstructed",tile=old,goal=aim)
                if not self.detour_corridor(back=back, until=reached_area):
                    return False
                if reached_area and reached_area(self.path):
                    return True
                index.initialize(self.path.pos)
        return False

    def detour_corridor(self, back=False, until=None):
        path = self.path
        path.fix((),post_battle=True)
        origin = path.pos
        sign = -1 if back else 1
        avoid = set(path.foes())
        candidates = (tile for tile in ROUTE
                      if 2<=sign*(tile[1]-origin[1])<=9 and distance(tile,origin)<=17)
        routes = [(sum(5 if tile in avoid else 1 for tile in route), -sign*goal[1], goal)
                  for goal in candidates if (route:=path.route(goal,1,avoid=avoid,radius=25))]
        for _,_,goal in sorted(routes)[:2]:
            self.event("taking an alternate corridor route",tile=origin,goal=goal,returning=back)
            reached = self.travel(goal,1,22,until=until,radius=25)
            if (until and until(self.path)) or (self.path is path and (reached or path.pos!=origin)):
                return True
        return False

    def cross_boss_approach(self):
        path = self.path
        origin = path.pos
        if not (15<=origin[0]<=17 and 145<=origin[1]<155):
            return False
        path.allow_ordinary_encounter=True
        try:
            center = (16,origin[1])
            if origin[0]!=16 and world.state(center)==1 and path.clear((center,)):
                path.step("Right" if origin[0]<16 else "Left")
            if path.pos[0]==16:
                tiles = tuple((16,y) for y in range(path.pos[1]+1,min(155,path.pos[1]+3)+1))
                if tiles and all(world.state(tile)==1 for tile in tiles) and path.clear(tiles):
                    path.step("Up",len(tiles))
        finally:
            path.allow_ordinary_encounter=False
        return path.pos!=origin

    def follow_boss_route(self):
        if self.cross_boss_approach():
            return self.path.pos[1]>=155
        gates=((8,83),(8,89),(8,95),(13,100),(18,100),(23,100),(24,107),
               (24,113),(24,121),(25,128),(29,140),(26,145),(16,149),(15,156))
        if self.boss_route_index is None:
            x,y=self.path.pos
            first=next((point for point in gates if point[1]>=y),gates[-1])
            if x>=20 and 85<=y<96:
                first=(8,89)
            elif x<18 and 96<=y<117:
                first=(13,100) if x<13 else (18,100)
            elif 18<=x<23 and 103<=y<117:
                first=(24,107) if y<=107 else (24,113)
            elif x<=22 and 117<=y<=140:
                first=min((tile for tile in gates[8:11] if tile[1]>=y-4),key=lambda tile:distance(tile,self.path.pos))
            self.boss_route_index=gates.index(first)
        for _ in range(3):
            if self.path.scene!=FOREST or self.state.phase!="hunt":
                return False
            if self.path.pos[1]>=155 or self.boss_route_index>=len(gates):
                return True
            point=gates[self.boss_route_index]
            path=self.path
            old=path.pos
            path.survey_only=path.pos[1]>=83
            try:
                self.travel(point,1,32,radius=40)
                if self.path is path and path.pos==old and distance(path.pos,point)>1:
                    path.frame=nav.nav_day(path.rawlook())
                    path.allow_ordinary_encounter=True
                    self.travel(point,1,25,radius=40)
            finally:
                path.allow_ordinary_encounter=False
                path.survey_only=False
            if self.path.scene!=FOREST or self.boss_route_index is None:
                return False
            if self.hunt_needs_healing():
                return False
            if distance(self.path.pos,point)>1:
                if self.path.pos==old and self.detour_corridor():
                    self.boss_route_index=None
                return False
            self.event("surveyed Beedrill waypoint reached",tile=self.path.pos,goal=point)
            self.boss_route_index+=1
        return self.path.pos[1]>=155

    def flower_search(self, attempts):
        if self.path.scene==MEADOW:
            nearby=sorted((tile for tile in world.source_resources(MEADOW,"MoonFlower")
                           if tile not in self.failed_tiles and 1<distance(tile,self.path.pos)<=14),
                          key=lambda tile:distance(tile,self.path.pos))[:6]
            avoid=self.path.foes()
            for tile in nearby:
                if self.path.route(tile,1,avoid,radius=18):
                    return tile,True
        patrol=sorted(moon_flowers.TOUR,key=lambda tile:distance(tile,self.path.pos))
        return patrol[attempts%len(patrol)],False

    def flower(self, attempts):
        seen=lambda: moon_flowers.seen(self.path.frame,self.path.pos,self.failed_tiles) if self.path.scene==MEADOW else []
        choices=seen()
        if not choices:
            point,source_hint=self.flower_search(attempts)
            self.travel(point,1,80,until=lambda _:bool(seen()))
            choices=seen()
            if source_hint and not choices:
                self.failed_tiles[point]=time.monotonic()+45
        if not choices:
            return
        candidates = [(len(route),point) for point in choices if
                      (route:=self.path.route(point,1,self.path.foes(),radius=18))]
        if not candidates:
            return
        _,point=min(candidates)
        if not self.travel(point,1,18,radius=18):
            self.failed_tiles[point]=time.monotonic()+30
            return
        try:
            frame=self.path.rawlook()
            if not moon_flowers.present(moon_flowers.petals(nav.nav_day(frame)),self.path.pos,point):
                return
            started=time.monotonic()
            fast_io.click(*moon_flowers.point(self.path.pos,point))
            def gone():
                self.path.frame=nav.nav_day(self.path.rawlook())
                return not moon_flowers.present(moon_flowers.petals(self.path.frame),self.path.pos,point)
            if wait_for(gone,15,.15):
                self.event("flower changed",tile=point,seconds=round(time.monotonic()-started,3))
                self.failed_tiles[point]=time.monotonic()+90
                self.read()
            else:
                self.failed_tiles[point]=time.monotonic()+32
        except nav.Battle:
            self.battle()

    def train(self, attempts):
        level=level_badge.read(self.path.rawlook())["level"]
        if self.state.recovered(level):
            self.event("recovery levels reached",level=level)
            self.checkpoint()
            return
        species=self.stage.species
        if species=="Rattata":
            # Approach the original Karp Kove gate rather than farming the quest pack.
            points=tuple(sorted((p for p,a in self.main.labels.items() if a==KOVE),
                               key=lambda p:distance(p,(-34,-33)))[:8])
            points=points or ((-35,-34),(-37,-29),(-32,-33),(-37,-35))
            self.patrol(points[attempts%len(points)],"magikarp")
        elif species in ("Paras","Weedle"):
            points=((5,11),(-10,-11),(7,26),(-14,-13),(4,13))
            self.patrol(points[attempts%len(points)],"Rattata")
        else:
            points=((4,69),(6,86),(13,81),(21,79))
            self.patrol(points[attempts%len(points)],"Weedle")

    def objective(self, attempts):
        self.failed_tiles={tile:until for tile,until in self.failed_tiles.items() if until>time.monotonic()}
        frame=self.path.rawlook()
        if self.pending_quest_journal and self.read() is not None and self.state.phase!="hunt":
            return
        species=self.stage.species
        self.path.species=species
        if self.hunt_needs_healing(frame):
            if not self.heal():
                raise Retry("Could not verify a heal before the next fight.")
        if self.state.train_to is not None:
            self.train(attempts)
            return
        elif self.state.losses>=3:
            current=level_badge.read(self.path.rawlook())["level"]
            if current is None:
                raise Retry("Could not verify the starting level for recovery training.")
            self.state.loss(False,current)
            self.checkpoint()
        elif species=="flower":
            self.flower(attempts)
        else:
            self.path.species=species
            if (species=="Pidgey" and self.path.scene in (TOWN,MEADOW,FOREST)
                    and world_routing.route(self.path.pos,(14,174),1,verified_origin=self.path.pos in self.path.free)):
                self.travel((14,174),1,190,until=lambda path:path.scene==PASS)
                if self.path.scene!=PASS:
                    return
            if species in ("Paras","Weedle","Beedrill","Pidgey") and self.path.scene in (TOWN,MEADOW):
                if not self.follow_corridor(stop_area=FOREST) or self.path.scene!=FOREST:
                    return
            if species in ("Beedrill","Pidgey") and self.path.pos[1]<155:
                self.follow_corridor()
                if self.path.pos[1]<155:
                    return
            if self.state.phase!="hunt":
                return
            if species=="Pidgey" and self.path.scene!=PASS:
                self.travel((14,170),0,75,until=lambda p:p.scene==PASS)
                if self.path.scene!=PASS:
                    return
            choices=self.stage.waypoints
            if species in ROUTE_HUNTS:
                now=time.monotonic()
                patrol = self.quest_patrols.get(species)
                if patrol is None:
                    nearest=min(range(len(choices)),key=lambda index:distance(choices[index],self.path.pos))
                    sector,index=divmod(nearest,4)
                    patrol=QuestPatrol(choices,self.state.progress,now,now,sector=sector,index=index)
                    self.quest_patrols[species]=patrol
                point,reason=patrol.take(now)
                if reason:
                    self.event("switched quest patrol",reason=reason,goal=point,
                               secondsSinceCredit=round(now-patrol.credited_at,2))
            else:
                point=sorted(choices,key=lambda p:distance(p,self.path.pos))[attempts%len(choices)]
            self.patrol(point,species)
        if time.monotonic()-self.journal_at>=(20 if species in ROUTE_HUNTS else 10):
            self.read()

    def run(self):
        self.status("Waiting for the Pokémon Z field.")
        # Stop only if the selected client never reaches a verifiable field screen.
        if not wait_for(lambda: hud(fast_io._raw_snap(),"map"),30,.24):
            raise Retry("Select your character and wait for the game map.")
        if self.mode=="quests":
            first,last=getattr(self,"stage_range",None) or (0,len(STAGES)-1)
            choices=STAGES[first:last+1]
        elif self.mode=="pretty-birdy":
            choices=STAGES[-1:]
        elif self.mode=="full-campaign":
            choices=STAGES
        else:
            choices=STAGES[:-1]
        self.stage=self.state=None
        self.path=self.main
        self.restore(self.load_active_stage(choices))
        done=set()
        if self.state and self.stage in choices:
            for previous in choices[:choices.index(self.stage)]:
                name=re.sub("[^a-z]+","-",previous.name.lower()).strip("-")
                saved=QuestState.load(self.directory/(name+".json"),previous)
                if saved.phase=="done" and saved.finished is not None:
                    done.add(previous.name)
        # A single-stage run already has a saved active checkpoint. Requiring
        # the global Completed Quests page here makes transient journal OCR
        # failures restart the whole runner even though the selected quest is
        # active and can be verified from its own journal below.
        active_single_stage=(len(choices)==1 and self.state is not None
                             and self.state.phase in ("hunt","turn-in"))
        if not done and not active_single_stage:
            done=completed_names(self.read(completed=True))
            if done is None:
                raise Retry("The completed quest journal could not be verified.")
        for stage in choices:
            self.stage=stage
            self.checkpoint_path=self.directory/(re.sub("[^a-z]+","-",stage.name.lower()).strip("-")+".json")
            self.state=QuestState.load(self.checkpoint_path,stage)
            if stage.name in done:
                continue
            if self.state.phase=="done":
                raise Retry("The launcher profile and the selected character's quest journal disagree.")
            if self.read() is None and self.read() is None:
                raise Retry("The active quest journal could not be verified.")
            attempts=stalls=0
            while self.state.phase!="done":
                start=self.path.pos,self.state.phase,self.state.progress
                self.status(f"{stage.name} · {self.state.progress}/{stage.total} · {self.state.phase}")
                try:
                    if self.state.phase=="offer":
                        if self.state.accepted is None:
                            self.dialogue()
                        if self.state.phase=="offer":
                            wait_for(lambda: self.read() and self.state.phase!="offer",3,.15)
                        if self.state.phase=="offer":
                            raise Retry("The expected quest did not appear in the active journal.")
                    elif self.state.phase=="hunt":
                        self.objective(attempts)
                    else:
                        already=self.read(completed=True)
                        if self.state.name not in (completed_names(already) or ()):
                            self.dialogue(reward=True)
                            already=self.read(completed=True)
                        if not self.state.verify_reward(already,time.time()):
                            raise Retry("The completed quest journal has not confirmed turn-in.")
                        began=self.state.accepted
                        reward_at=self.state.reward
                        self.event("turn-in verified",
                                   seconds=round(reward_at-began,2) if reward_at and began else None,
                                   verifiedSeconds=round(self.state.finished-began,2) if began else None)
                except nav.Battle:
                    self.battle()
                except Retry as error:
                    self.event("checkpoint retry",reason=str(error),tile=self.path.pos)
                    time.sleep(min(1.2,.20*(stalls+1)))
                self.checkpoint()
                attempts+=1
                stalls=stalls+1 if start==(self.path.pos,self.state.phase,self.state.progress) else 0
                if stalls>=12:
                    raise Retry(f"{stage.name} stalled at {self.state.progress}/{stage.total}; checkpoint saved.")
        self.status("Quest run complete. Timings and checkpoints saved.")


class PidgeyTraining(Campaign):
    def __init__(self, directory):
        super().__init__(directory, "pidgey")
        self.stage = STAGES[-1]
        self.state = QuestState(self.stage.name, phase="hunt")
        self.wins = 0
        self.battle_result = None

    def checkpoint(self):
        # Training must never write a Pretty Birdy quest checkpoint.
        pass

    def read(self, completed=False):
        self.pending_quest_journal = False
        self.journal_at = time.monotonic()
        return []

    def event(self, event, **details):
        if event == "battle result":
            self.battle_result = details
        super().event(event, **details)

    def resolve_battle(self, frame=None):
        from kove_memory import xp_received

        frame = frame if frame is not None else fast_io._raw_snap()
        self.battle_result = None
        xp_before = hud(frame, "xpLog", [])
        super().resolve_battle(frame)
        result = self.battle_result or {}
        if result.get("area") == PASS and result.get("confirmed") and result.get("result") == "returned to field":
            if xp_received(xp_before, hud(self.path.raw, "xpLog", [])):
                self.wins += 1
                self.status(f"Pidgey wins in Blue Nest Pass: {self.wins}/3")

    def run(self):
        self.status("Heading to Blue Nest Pass for Pidgey training.")
        self.restore()
        deadline = time.monotonic() + 3600
        attempts = 0
        while self.wins < 3 and time.monotonic() < deadline:
            try:
                self.objective(attempts)
            except nav.Battle:
                self.battle()
            except Retry as error:
                self.event("training retry", reason=str(error), tile=self.path.pos)
                self.restore()
            attempts += 1
        if self.wins < 3:
            raise RuntimeError("Pidgey training timed out before three confirmed wins.")


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument("--mode",choices=CAMPAIGN_MODES,default="campaign")
    parser.add_argument("--directory",type=Path,required=True)
    parser.add_argument("--quest-from",type=int)
    parser.add_argument("--quest-to",type=int)
    options=parser.parse_args()
    if options.mode == "pidgey":
        try:
            PidgeyTraining(options.directory).run()
            return 0
        except (RuntimeError, OSError, EOFError) as error:
            print(f"Pidgey training stopped: {error}", flush=True)
            return 2
    run=Campaign(options.directory,options.mode)
    if options.mode=="quests":
        run.stage_range=quest_range(options.quest_from,options.quest_to)
        names=[stage.name for stage in STAGES[run.stage_range[0]:run.stage_range[1]+1]]
        run.event("quest range selected",quests=names)
    attempt=0
    while attempt<3:
        try:
            run.run()
            return 0
        except ManualIntervention:
            run.event("reading world and journal after manual input")
            run.corridors.clear()
            run.boss_route_index=None
            continue
        except Retry as error:
            attempt+=1
            if attempt<3:
                run.event("resuming from the saved quest checkpoint",reason=str(error))
                run.corridors.clear()
                run.boss_route_index=None
                continue
        except (RuntimeError,OSError,EOFError) as error:
            reason=str(error)
            run.event("paused",reason=reason)
            run.status(f"Quest runner paused: {reason}")
            return 2
        run.event("paused after repeated stalls")
        run.status("Quest runner paused after repeated stalls. Progress was saved.")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
