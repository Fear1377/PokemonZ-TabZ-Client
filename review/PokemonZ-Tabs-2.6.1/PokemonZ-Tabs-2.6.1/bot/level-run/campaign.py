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

import eggs
import nav
import campaign_battle
from campaign_state import STAGES, QuestState, completed_names, journal_progress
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
import fieldfoes

BOSSES=("Beedrill","Vespiquen","Pidgeotto",fieldfoes.LARGE)     # nobody walks near one of these unasked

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
        self.missed_contacts={}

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

    def field_picture(self, frame):
        # Thin, vertical rain streaks dominate local contrast at night. De-rain
        # only the atlas comparison. Preserve the capture for combat and HUD.
        gray=np.asarray(frame.convert("L"),dtype=np.int16)[24:318,60:825]
        mid=gray[:,1:-1]
        streak=(mid-gray[:,2:]>18)&(mid-gray[:,:-2]>18)&(np.abs(gray[:,2:]-gray[:,:-2])<10)
        aligned=streak[5:] & streak[:-5] & streak[2:-3]
        if np.count_nonzero(aligned.sum(0)>12)>=12 and frame.size==(960,608):
            from lighting import derain
            frame=Image.fromarray(derain(np.asarray(frame)))
        return super().field_picture(frame)

    def forest_match(self, frame):
        if self.name != "main" or hud(frame,"map") not in (FOREST,PASS) or not campaign_battle.field_is_clear(frame):
            return None
        if hud(frame,"map")==PASS:
            from forest_locator import locate_pass
            return locate_pass(frame)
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

        searches=0
        crossing_began=time.monotonic()
        def locate(frame, area):
            nonlocal searches
            searches+=1
            # The HUD changes during the camera scroll. Check the landing
            # neighbourhood before paying for a full atlas correlation.
            if predicted is not None and area==FOREST:
                from forest_locator import confirm_step
                quick=confirm_step(frame,self.pos,predicted)
                if quick:
                    return quick
            forest = self.forest_match(frame)
            if forest:
                return forest
            beach = self.kove_beach(frame,(predicted,self.pos)) if area==KOVE else None
            if beach:
                return .95,beach
            picture=self.field_picture(frame)
            if predicted is not None:
                old=self.pos
                try:
                    self.pos=predicted
                    local=self.locate(1 if searches<4 else 3,picture)
                finally:
                    self.pos=old
                if confident(local) and self.labels.get(local[0][1],area)==area:
                    return local[0]
                # Two live crossings at columns 14 and 15 landed on row 169.
                # An obsolete atlas area tag must not trigger a global scan
                # for that exact, strongly matched edge. The two-frame verifier
                # still requires matching HUD and independently located tiles.
                if (area==PASS and previous_area==FOREST and predicted in ((14,169),(15,169))
                        and confident(local,.82,.12) and local[0][1]==predicted):
                    return local[0]
                if searches<4 or time.monotonic()-crossing_began<1.65:
                    return None
            if predicted is not None and area==PASS and previous_area==FOREST:
                # Restrict this crossing to the local landing area. A full-map
                # scan alone can take longer than the entire verification budget.
                return None
            matches = self.find(picture)
            matches = [(score, tile) for score, tile in matches
                       if self.labels.get(tile) in (None, area)]
            return matches[0] if confident(matches, .60, .075) else None

        verifier = TransitionVerifier(
            observe=observe, locate=locate, commit=self.commit, emit=self.emit
        )
        result = verifier.verify(previous_area, expected_area=expected_area, timeout=timeout,stable_frames=1)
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

    def kove_beach(self, frame, around):
        """The tile on the north beach of Karp Kove, where the saved pictures are one row off."""
        if self.name!="main" or hud(frame,"map")!=KOVE:
            return None
        if not any(p and distance(p,(-45,225))<=14 for p in around):
            return None
        import coast
        return coast.kove_tile(frame)

    def fix(self, expected=(), field=None, post_battle=False):
        started = time.monotonic()
        anchor = self.pos
        expected = tuple(dict.fromkeys(tuple(p) for p in expected if p is not None))
        repeats = Counter()
        tree_tile = None
        if field is not None and expected and campaign_battle.field_is_clear(field):
            # Try the last verified tile and its immediate neighbours first.
            # Require a substantially stronger margin than the full fallback.
            area=hud(field,"map")
            if area in (TOWN,MEADOW,PASS) and self.name=="main":
                candidate=expected[0]
                try:
                    self.pos=candidate
                    local=self.locate(1,self.field_picture(field))
                finally:
                    self.pos=anchor
                if (local and local[0][1]==candidate and confident(local,.89,.16)
                        and self.labels.get(candidate,area)==area
                        and world.area(candidate)=={TOWN:"Pueblito",MEADOW:"Plains1",PASS:"Plains2"}[area]):
                    self.emit("position verified",tile=candidate,score=round(local[0][0],3),
                              seconds=round(time.monotonic()-started,3),method="nearby")
                    return self.commit(field,candidate)
        for attempt in range(4):
            frame = field if attempt==0 and field is not None else self.rawlook()
            if not campaign_battle.field_is_clear(frame):
                tree_tile = None
                time.sleep(.09)
                continue
            if beach:=self.kove_beach(frame,(anchor,*expected)):
                self.emit("position verified",tile=beach,method="shore of Karp Kove",
                          seconds=round(time.monotonic()-started,3))
                return self.commit(frame,beach)
            forest = self.forest_match(frame)
            if forest:
                score, tile = forest
                if tree_tile == tile:
                    self.emit("pass position verified from trees" if hud(frame,"map")==PASS else "forest position verified from trees",tile=tile,score=round(score,3))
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
                try:
                    for p in expected[:3]:
                        self.pos = p
                        matches.extend(self.locate(4 if post_battle else 2,pic))
                finally:
                    self.pos=anchor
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
            from lighting import normalize
            decoded=normalize(self.frame)
            detected = karp_vision.field_read(decoded,area)
            if not detected["wild"] and not detected["rats"] and not np.array_equal(decoded,self.frame):
                detected=karp_vision.field_read(self.frame,area)
            rows = [("Rattata",f["x"],f["y"]+15) for f in detected["rats"]]
            rows += [(f["kind"],f["x"],f["y"]+15) for f in detected["wild"]
                     if f["kind"]!="wild_rattata"]
        elif area in (FOREST,PASS):
            rows = sightings(self.frame)+fieldfoes.large(self.frame)
        else:
            rows = []
        # The overworld camera follows our own actor at the origin, including
        # when playing as a species which also spawns here.
        rows=[row for row in rows if relative(*row[1:])!=(0,0)]
        self.recent_sightings = rows
        return rows

    def foes(self):
        out=[]
        for name,x,y in self.known_sightings():
            if name==self.species:
                continue
            dr,du=relative(x,y)
            radius=4 if name in BOSSES else 1
            out.extend((self.pos[0]+dr+a,self.pos[1]+du+b)
                       for a in range(-radius,radius+1) for b in range(-radius,radius+1)
                       if abs(a)+abs(b)<=radius)
        if self.species=="Beedrill":
            for (r,u),expires in self.patrol_hazards.items():
                if expires>time.time():
                    out.extend((r+dx,u+dy) for dx in range(-4,5) for dy in range(-4,5)
                               if abs(dx)+abs(dy)<=4)
        return out

    BERTH=4
    kept_away={}               # when a boss was last named in the log
    strong=False               # far above everybody here: only a boss keeps us from somebody we want
    berth=BERTH                # tiles kept free around a boss. A way that stays shut may be passed closer

    def transit_hazards(self):
        """Keep away from bosses even when ordinary encounters are allowed.

        If a boss moved into range, allow only tiles farther from its center.
        """
        centers=set()
        owls=set()
        owl_tiles=set()
        for name,x,y in self.known_sightings():
            if (self.scene==PASS and name.casefold()=="hoothoot" and self.species!="Hoothoot" and not self.strong):
                # Avoid Hoothoot contact while approaching a moving Pidgey.
                # Always leave a way out when the owl moves into our path.
                dx,dy=relative(x,y)
                tile=self.pos[0]+dx,self.pos[1]+dy
                if self.species is None and not self.avoid_encounters_to_heal:
                    # Keep the owl's tile blocked on a through journey.
                    # Its two-step buffer can seal the entire Pass entrance.
                    owl_tiles.add(tile)
                    continue
                owls.add(tile)
                continue
            if name in BOSSES and name!=self.species:
                dx,dy=relative(x,y)
                centers.add((self.pos[0]+dx,self.pos[1]+dy))
                if time.monotonic()>=self.kept_away.get(name,0) and getattr(self,'emit',None):
                    self.kept_away={**self.kept_away,name:time.monotonic()+20}
                    self.emit("keeping away",creature=name,tile=(self.pos[0]+dx,self.pos[1]+dy),here=self.pos)
        centers.update(tile for tile,expiry in self.patrol_hazards.items() if expiry>time.time())
        hazards=owl_tiles
        for center in centers|owls:
            radius=min(self.berth if center in centers else 2,distance(self.pos,center))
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
        if nav.Nav.first_press_lost:
            beyond=old[0]+(n+1)*nav.STEP[key][0],old[1]+(n+1)*nav.STEP[key][1]
            if world.area(beyond)!=world.area(old) or not self.clear([beyond]):
                nav.Nav.first_press_lost=False          # one tile too many would be worse than one too few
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
        if self.name=="main" and not self.survey_only and world_routing.on_mainland(self):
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
        now=time.monotonic()
        self.missed_contacts={k:v for k,v in self.missed_contacts.items() if v>now}
        for name,x,y in rows:
            if name.casefold()!=species.casefold():
                continue
            dr,du = relative(x,y)
            gap = abs(dr)+abs(du)
            if not 0<gap<=(10 if species=="Beedrill" else 7):
                continue
            tile = self.pos[0]+dr, self.pos[1]+du
            if (species,tile) in self.missed_contacts:
                continue
            if species=="Rattata" and (self.scene!=MEADOW or tile[1]>26):
                continue
            if species=="Weedle" and self.scene==FOREST and tile[1]>97:
                continue
            if self.strong:
                company = [other for other,cx,cy in rows if other!=species and other in BOSSES
                           and abs(cx-x)+2*abs(cy-y)<=170]
            elif species=="Beedrill":
                company=[other for other,cx,cy in rows if other=="Vespiquen"
                         and distance((dr,du),relative(cx,cy))<=6]
            elif species=="Pidgey":
                company=[other for other,cx,cy in rows if other.casefold()=="hoothoot"
                         and distance((dr,du),relative(cx,cy))<=2]
            elif species in ("magikarp","feebas"):
                company = []
            elif species in ROUTE_HUNTS:
                # Same-species packs can credit more than one kill. Leave a
                # wider berth for nearby bosses on a regular quest patrol.
                company = [other for other,cx,cy in rows if other!=species and
                           abs(cx-x)+2*abs(cy-y)<=(170 if other in ("Beedrill","Vespiquen",fieldfoes.LARGE) else 70)]
            else:
                company = [other for other,cx,cy in rows if
                           20<abs(cx-x)+2*abs(cy-y)<128]
            if company:
                continue
            pack = sum(name==species and 20<abs(cx-x)+2*abs(cy-y)<128 for name,cx,cy in rows)
            steps=gap
            if self.name=="main" and self.scene in world_routing.TRANSIT_AREAS:
                trail=world_routing.route(self.pos,tile,near=1,
                    blocked=world_routing.blocked_edges(self,now),hazards=self.transit_hazards(),
                    occupied=self.transit_occupants(),verified_origin=True,radius=gap+4)
                if not trail:
                    continue
                steps=len(trail)-1
            # Prefer a reachable, short approach. A small pack breaks ties.
            options.append((steps,-pack if species in ROUTE_HUNTS else 0,gap,x,y,tile))
        return min(options)[1:] if options else None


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
        eggs.listen(self.event,self.directory)

    def event(self, event, /, **details):
        if event=="battle result":
            nav.Nav.first_press_lost=True
        row = dict(event=event,at=time.time())
        # A field with the name of one of ours keeps its value under another name. Writing an event must never end a fight.
        row.update((name+"_" if name in row else name,value) for name,value in details.items())
        if self.stage:
            row["quest"]=self.stage.name
        with (self.directory/"events.jsonl").open("a",encoding="utf8") as f:
            f.write(json.dumps(row, default=str)+"\n")
        if event=="world route batch" and self.state and self.path.frame is not None:
            # Save the observed tile rather than a requested destination. An
            # interrupted long crossing should not search from the previous town.
            if self.state.tile!=list(self.path.pos):
                self.checkpoint()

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
        if not buttons:
            self.previous_dialog=None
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
                # A window handle can be reused by a different character.
                # This is a localization hint only until we see their journal.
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
            # resolve_battle already confirmed the field and registered it.
            # A second atlas search costs several seconds after a hot restart.
            if (self.path is self.main and self.path.frame is not None
                    and self.path.scene in (TOWN,MEADOW,FOREST,PASS)
                    and self.path.last_field_at is not None):
                return
            frame=fast_io._raw_snap()
        elif area==TOWN:
            words,buttons=self.prompt()
            if " ".join((words or "").casefold().split()) in recover.HEALED:
                frame=self.settle_healer(frame)
        if hud(frame,"map")==KOVE:
            # Both beaches use the same HUD. Confirm the northern landing
            # against the mainland image before taking its distinct exit.
            hint=tuple(saved_anchor) if saved_anchor else self.main.pos
            if (-49<=hint[0]<=-37 and 223<=hint[1]<=226 and world.area(hint)=="Beach"):
                old=self.main.pos
                try:
                    self.main.pos=hint
                    choices=self.main.locate(2,self.main.field_picture(frame))
                finally:
                    self.main.pos=old
                if (confident(choices,.83,.13) and world.area(choices[0][1])=="Beach"
                        and 223<=choices[0][1][1]<=226):
                    self.path=self.main
                    self.path.commit(frame,choices[0][1])
                    if world_routing.on_mainland(self.path):
                        self.event("north shore verified",tile=self.path.pos)
                        return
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
        expected=(anchor,(-34,-33),(3,2))
        if hud(frame,"map")==TOWN:
            expected=((3,-2),(0,0),(15,-1))
            if anchor and world.area(tuple(anchor))=="Pueblito":
                expected=(anchor,*expected)
        self.path.fix(expected,frame,post_battle=saved_anchor is not None)

    in_battle=False
    recent=None                # the journal pages read last, and when. A fight may change them.

    def just_read(self, completed=False, within=12):
        """The page read a moment ago, while nothing happened that could change it. Each read takes about two seconds,
        and she stands among wild creatures meanwhile."""
        at,rows=(self.recent or {}).get(completed,(0,None))
        return rows if rows is not None and time.monotonic()-at<within else self.read(completed)

    def read(self, completed=False):
        started=time.monotonic()
        if not self.in_battle and play.roster(fast_io._raw_snap()):
            # Trying the journal first took 3.4 s of an open turn at 17:29:55 on 2026-12-26, and the turn ran out with a card open.
            self.event("a fight was already going on")
            self.battle()
        rows=quest.read(completed)
        if rows is None and not self.in_battle and play.roster(fast_io._raw_snap()):
            # A fight can begin while the journal opens. On 2026-12-23 at 11:29 and 11:30 that ended the run.
            self.event("a fight began while the journal was read")
            self.battle()
            rows=quest.read(completed)
        self.recent={**(self.recent or {}),completed:(time.monotonic(),rows)}
        self.event("journal",completed=completed,readable=rows is not None,
                   seconds=round(time.monotonic()-started,3),pages=rows)
        if not completed and rows is not None:
            self.journal_at=time.monotonic()
            self.pending_quest_journal=False
            if self.state and self.state.observe(rows,self.stage):
                patrol = self.quest_patrols.get(self.stage.species)
                if patrol is not None:
                    patrol.observe_credit(self.state.progress,self.journal_at)
                self.event("quest progress",phase=self.state.phase,progress=self.state.progress,total=self.stage.total)
                self.checkpoint()
        return rows

    def battle(self, frame=None):
        from combat_runtime import CombatRecheck
        self.recent=None
        for _ in range(8):
            try:
                self.in_battle=True
                return self.resolve_battle(frame)
            except CombatRecheck as changed:
                self.event("rechecking combat view",reason=str(changed))
                frame=None
            except nav.Battle:
                self.event("new encounter before field navigation")
                frame=None
            finally:
                self.in_battle=False
        raise Retry("Eight consecutive encounters prevented field navigation.")

    healing=False              # on the way to the healer, so that a fight there does not start another trip

    def team_health(self):
        import rainbow_lodge
        return rainbow_lodge.watching(self)

    def forget_wounds(self):
        import rainbow_lodge
        rainbow_lodge.keep([])

    def resolve_battle(self, frame=None):
        frame=frame if frame is not None else fast_io._raw_snap()
        started=time.monotonic()
        pos=self.path.pos
        area=hud(frame,"map") or self.path.scene
        target=self.stage.species if self.stage else ""
        entering_health=player_health(frame,gauges)
        entering_level=level_badge.read(frame)["level"]
        damage_log=[]
        bars=self.team_health()
        def emit(event, /, **data):
            if "log" in data and isinstance(data["log"],list):
                damage_log.extend(data["log"])
            if event=="scene" and data.get("health") is not None:
                self.last_combat_health=data["health"]
            bars(event,**data)                 # keeps the health of both of ours, and writes the event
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
            confirmed_target or target=="Rattata" or
            (target in ("Weedle","Paras","Beedrill") and area==FOREST) or
            (target=="Pidgey" and area==PASS))
        if needs_journal:
            self.pending_quest_journal=True
        early_journal=needs_journal and not defeat and field_frame.info.get("game_window_active")
        if early_journal:
            self.read()
        if defeat:
            self.forget_wounds()
            self.last_combat_health=None
            self.boss_route_index=None
            self.last_beedrill_approach=None
            self.path.threats[pos]=min(8,self.path.threats.get(pos,0)+3)
            if self.state:
                self.state.loss(confirmed_target,level_badge.read(field_frame)["level"])
                self.checkpoint()
            # The acknowledgement can arrive after the first field frame.
            # Invalidate the pre-faint position even if the dialog never clears.
            self.path.frame=None
            field_frame=self.settle_healer(field_frame,after_defeat=True)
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
        return self.engage_contact("Beedrill",sighting)

    def engage_contact(self,species,sighting,again=False):
        """Reacquire a quest encounter on its tile. Never click an unmarked sprite."""
        from field_control import field_click
        _,_,x,y,tile=sighting
        navpath=self.path
        start=navpath.pos
        def points(frame):
            if hud(frame,"map")!=navpath.scene or play.roster(frame):
                return []
            navpath.frame=frame
            return [(x,y-14) for kind,x,y in navpath.known_sightings()
                    if kind.casefold()==species.casefold()]
        walk=[]
        frame=navpath.frame
        stopfile=os.environ.get("PZ_DASH_STOP")
        def stopped():
            return bool(stopfile and Path(stopfile).exists())
        if field_click(frame,(x,y-14),points(frame),points,stopped,approach=walk.append):
            self.event("confirmed wild marker",species=species,tile=tile)
            return True
        if walk and not stopped() and navpath.name=="main" and navpath.pos==start:
            # Natural encounters start by walking. Use only a single legal
            # step and rescan before following a moving target any farther.
            trail=world_routing.route(start,tile,verified_origin=True,radius=5,
                blocked=world_routing.blocked_edges(navpath,time.monotonic()),
                occupied=navpath.transit_occupants(),hazards=navpath.transit_hazards())
            if (trail and 1<len(trail)<=4 and world.area(trail[1])==world.area(start)
                    and navpath.clear(trail[1:2])):
                key,_=world_routing.movement_run(trail,1)
                self.event("approaching field contact",species=species,tile=tile,direction=key)
                try:
                    if navpath.step(key,1):
                        return True
                except RuntimeError as error:
                    if "lost track" not in str(error):
                        raise
                    navpath.fix((start,trail[1]))
        if not again:
            navpath.missed_contacts[species,tile]=time.monotonic()+3
        return False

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
                try:
                    return self.path.walk(goal,near,remaining,until,radius)
                except RuntimeError as error:
                    if "lost track" not in str(error):
                        raise
                    # A wild encounter can start while reacquiring the map.
                    # Keep both the walk and the recovery inside the battle guard.
                    self.event("reacquiring route after camera drift",tile=self.path.pos,reason=str(error))
                    self.path.fix((self.path.pos,))
                    remaining-=time.monotonic()-started
            except nav.Battle:
                remaining-=time.monotonic()-started
                self.battle()
                if self.state is None and self.hunt_needs_healing():
                    # A journey between quests. Hunts go home through their own planner below.
                    self.heal_on_the_way()
                    remaining=seconds
                    continue
                # An old patrol destination is invalid after a defeat. Re-enter
                # the objective planner before issuing any further movement.
                if self.state and (self.state.phase!=phase or self.hunt_needs_healing()
                                   or (getattr(self.path,"scene",None)==TOWN and phase=="hunt")):
                    return False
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

    def settle_healer(self, frame, after_defeat=False):
        """Hold movement until the specific respawn dialog has cleared."""
        deadline=time.monotonic()+3.5
        while True:
            if hud(frame,"map")!=TOWN or play.roster(frame):
                raise Retry("The respawn area changed during recovery.")
            words,buttons=self.prompt()
            if " ".join((words or "").casefold().split()) in recover.HEALED and buttons==["Ok"]:
                if not self.acknowledge_heal(words,buttons):
                    raise Retry("The healer acknowledgement did not clear.")
                frame=fast_io._raw_snap()
                if not recover.cleared(frame):
                    raise Retry("The town field is not ready after healing.")
                break
            if time.monotonic()>=deadline:
                # A manual acknowledgement may have already closed the prompt.
                if after_defeat and not buttons and recover.cleared(frame) and hud(frame,"health",0)>=.99:
                    break
                raise Retry("No verified healer acknowledgement. Waiting in town.")
            time.sleep(.10)
            frame=fast_io._raw_snap()
        # Commands blocked by a modal are not evidence of a real wall.
        for table in (self.main.edge_cooldown,self.main.transit_blocks):
            for edge in list(table):
                if edge[0]==(0,0):
                    del table[edge]
        self.last_combat_health=1.0
        self.forget_wounds()
        return frame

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
        self.forget_wounds()
        self.event("healed")
        return True

    def heal(self):
        self.healing,self.path.avoid_encounters_to_heal=True,True
        try:
            return self.walk_to_healer()
        finally:
            self.healing=self.path.avoid_encounters_to_heal=False

    def walk_to_healer(self):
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
        """Whether one of ours is too hurt for another fight, on any walk on the mainland.

        On 2026-12-23 at 08:21 the partner went into a fight against four with 22 of 60. The farther the healer is, the
        more fights the way back costs, so the limit falls with the distance."""
        import rainbow_lodge
        if self.healing or self.path.name!="main":
            return False
        away=distance(self.path.pos,HEALER_TILE)
        return rainbow_lodge.weak(48 if away<=60 else 36 if away<=130 else 24)

    def heal_on_the_way(self):
        import rainbow_lodge
        self.event("hurt, going back to the healer",gauges=list(rainbow_lodge._gauges),tile=self.path.pos)
        healed=self.heal()
        if not healed:
            self.event("healing on the way did not work",tile=self.path.pos)
            self.forget_wounds()               # do not turn around for it again after every step
        return healed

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
            def reacquired(path):
                current=path.target(species)
                return current is None or current[1]<=2 or current[-1]!=tile
            self.travel(tile,1,16 if species=="Beedrill" else 9,until=reacquired,
                        radius=max(9,gap+3))
            if self.state.phase!="hunt" or self.hunt_needs_healing():
                return
        try:
            # They move while we step. At 17:22:03 on 2026-12-26 one missed step was enough to leave a Pidgey beside her and walk
            # off to the next place, so a miss is followed by a fresh look and another step, three in all.
            for misses in range(3):
                self.path.frame=nav.nav_day(self.path.rawlook())
                now=self.path.target(species)
                if not now or now[1]>2:
                    return
                if species=="Beedrill":
                    if not self.engage_visible_beedrill(now):
                        self.leave_encounter_tile(now[-1])
                        return
                elif not self.engage_contact(species,now,again=misses<2):
                    if misses==2 or self.path.frame is None:
                        return
                    continue
                time.sleep(.15)
                self.path.frame=nav.nav_day(self.path.rawlook())
                return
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
        if self.path.frame is None and not recover.applicable(frame):
            # A failed boundary verification invalidated the last coordinates.
            # Never step again from the old side of the transition.
            self.path.fix((self.path.pos,),field=frame,post_battle=True)
        if hud(frame,"map")==TOWN and recover.applicable(frame):
            frame=self.settle_healer(frame)
            self.path.fix(((0,0),self.path.pos),field=frame)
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

    def completed_or_retry(self):
        for _ in range(2):
            done=completed_names(self.read(completed=True))
            if done is not None:
                return done
        raise Retry("The completed quest journal could not be verified.")

    def confirm_offer(self):
        if self.state.accepted is None:
            self.dialogue()
        if self.state.phase!="offer":
            return
        # A button press can be acknowledged while the quest is never added.
        # Retry only a freshly matched offer, never a blind repeated Yes.
        checked=False
        def active():
            nonlocal checked
            pages=self.read()
            if pages is not None:
                checked=True
            return self.state.phase!="offer"
        if not wait_for(active,3,.15):
            if checked:
                self.state.accepted=None
            raise Retry("The expected quest did not appear in the active journal.")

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
        self.pending_quest_journal=False
        self.quest_patrols.clear()
        done=None
        for stage in choices:
            self.stage=stage
            self.state=None
            self.checkpoint_path=self.directory/(re.sub("[^a-z]+","-",stage.name.lower()).strip("-")+".json")
            if done is not None and stage.name in done:
                continue
            # A live counter is sufficient to resume an individual active quest.
            # Never skip part of a range on the strength of cached JSON alone.
            if len(choices)>1 and done is None:
                done=self.completed_or_retry()
                if stage.name in done:
                    continue
            pages=self.read()
            if pages is None:
                pages=self.read()
            if pages is None:
                raise Retry("The active quest journal could not be verified.")
            count=journal_progress(pages,stage)
            if count is None:
                if done is None:
                    done=self.completed_or_retry()
                if stage.name in done:
                    continue
                if any(page.strip().splitlines()[:1]==[stage.name] for page in pages):
                    raise Retry("The selected quest has an unreadable counter.")
            self.state=QuestState.reconcile(QuestState.load(self.checkpoint_path,stage),stage,count)
            self.event("quest synchronized",phase=self.state.phase,progress=self.state.progress,total=self.stage.total)
            self.checkpoint()
            attempts=stalls=0
            while self.state.phase!="done":
                start=self.path.pos,self.state.phase,self.state.progress
                self.status(f"{stage.name} · {self.state.progress}/{stage.total} · {self.state.phase}")
                try:
                    if self.state.phase=="offer":
                        self.confirm_offer()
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
                if stalls in (3,7):
                    self.corridors.clear()
                    self.boss_route_index=None
                    self.restore(self.state.tile)
                    self.read()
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

    def event(self, event, /, **details):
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
    parser.add_argument("--continue-story",action="store_true")
    parser.add_argument("--survey-from",choices=("Snorlax","Lapras","Wailmer"))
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
    if options.mode=="quests" and not play.roster(fast_io._raw_snap()):
        from rainbow_lodge import close_leftover
        close_leftover(run)
    attempt=0
    while attempt<3:
        try:
            if (options.continue_story and options.mode=="quests" and run.stage_range[-1]==len(STAGES)-1
                    and hud(fast_io._raw_snap(),"map") in ("Rainbow Lodge","Coral Reef","Raging Caelum")):
                from rainbow_lodge import play_reef as reef_run
                from training_options import EXIT_NEEDS_PLAYER
                run.stage=run.state=None
                if reef_run(run):
                    return 0
                if hud(fast_io._raw_snap(),"map") in (None,"Rainbow Lodge","Coral Reef","Raging Caelum"):
                    return EXIT_NEEDS_PLAYER
                run.event("going on outside the reef")
            import coast
            if (options.continue_story and options.mode=="quests" and run.stage_range[-1]==len(STAGES)-1
                    and coast.here(hud(fast_io._raw_snap(),"map"))):
                from training_options import EXIT_NEEDS_PLAYER
                run.stage=run.state=None
                coast.play(run)
                return EXIT_NEEDS_PLAYER
            if options.continue_story and options.mode=="quests":
                import errand
                if errand.here() and errand.play(run):
                    from training_options import EXIT_NEEDS_PLAYER
                    return EXIT_NEEDS_PLAYER
            run.run()
            if options.continue_story and options.mode=="quests" and run.stage_range[-1]==len(STAGES)-1:
                from progression9 import continue_chain
                result=continue_chain(run,limit=20,survey_from=options.survey_from)
                if result.reason not in ("Verified follow-up limit reached.","Verified Wave Rider in the completed journal."):
                    from training_options import EXIT_NEEDS_PLAYER
                    return EXIT_NEEDS_PLAYER
            return 0
        except ManualIntervention as stop:
            run.event("reading world and journal after manual input",reason=f"{type(stop).__name__}: {stop}")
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
            if type(error).__name__=="SightLost":
                from training_options import EXIT_NEEDS_PLAYER
                run.status("The fights here cannot be read. Please have a look.")
                return EXIT_NEEDS_PLAYER
            run.status(f"Quest runner paused: {reason}")
            return 2
        run.event("paused after repeated stalls")
        run.status("Quest runner paused after repeated stalls. Progress was saved.")
        return 2


if __name__=="__main__":
    raise SystemExit(main())
