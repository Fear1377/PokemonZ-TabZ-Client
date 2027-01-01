"""Journal-driven continuations after Pretty Birdy. The map does not encode quest order.

Only accept supported objectives from a verified named quest NPC. A separate
journal read must confirm both acceptance and completion. Never buy a ride,
hand over items or infer a quest from proximity to an NPC.
"""
from dataclasses import dataclass, replace
from functools import lru_cache
from hashlib import sha256
import json
from pathlib import Path
import re
import time

from campaign_state import STAGES, QuestState, Stage, completed_names
import world
import world_routing


@dataclass(frozen=True)
class Site:
    name: str
    tile: tuple
    stand: tuple
    area: str
    source: str


@dataclass(frozen=True)
class Mission:
    kind: str
    target: str
    total: int = 1
    count: int = 0
    title: str = ""
    giver: str = ""


@dataclass(frozen=True)
class Result:
    completed: tuple
    pending: str
    reason: str


class Hold(Exception):
    """The next action needs evidence the current UI cannot supply."""


MAYOR="Mayor Licky"
POST="Pretty Birdy"
# Display alias and a walkable stand, independent of the NPC's map tile.
STANDS={"MayorLickylicky":(MAYOR,(3,2),"Pueblito"),
        "Snorlax":("Snorlax",(1,-7),"Pueblito"),
        "Lapras":("Lapras",(-40,225),"Ocean"),
        "Wailmer":("Wailmer",(-48,223),"Ocean")}
AREAS={"Tiny Pueblo":((3,2),"Pueblito"),"Mellow Meadow":((5,11),"Plains1"),
       "Bug Bite Forest":((5,65),"Forest"),"Blue Nest Pass":((15,174),"Plains2")}
STAGE_ROUTES={s.species:s.waypoints for s in STAGES if s.species!="flower"}
for _name in ("Wurmple","Nincada","Kricketot","Ledyba"):
    STAGE_ROUTES[_name]=STAGE_ROUTES["Weedle"]
NAMES={name.casefold():name for name,_,_ in STANDS.values()}
NAMES.update({"mayor lickylicky":MAYOR})
BANNED=re.compile(r"\b(?:pay|paid|buy|sell|trade|spend|exchange|deposit|withdraw|donate|"
                  r"money|coins?|pok[eé]dollars?|fee|costs?|price|tickets?|ride|warp|"
                  r"teleport|travel with|evolve|evolution|duel|challenge|release|delete|"
                  r"replace|forget|give|bring|collect|deliver|gather|choose|select|"
                  r"consume|hand over|items?|egg|cancel|abandon|decline|daily|repeatable)\b|[$€£]",re.I)
SPEAKER=re.compile(r"^(Mayor Licky(?:licky)?|Snorlax|Lapras|Wailmer) says:\s*(.+)$",re.I)
COUNTER=re.compile(r"Kill Count:\s*([A-Za-z]+)\s+(\d+)\s*/\s*(\d+)",re.I)
TITLE=re.compile(r"[A-Za-z0-9][A-Za-z0-9 ’'!?.,()-]{0,74}")


def clean(text):
    return " ".join((text or "").split())


@lru_cache(maxsize=1)
def sites():
    """Use layer-one coordinates, never the duplicate underwater Lapras."""
    data=json.loads(Path(__file__).with_name("world-zones.json").read_bytes())
    result={}
    for row in data["questGivers"]:
        if row.get("z")!=1 or not row.get("walkableFromTown") or row.get("giver") not in STANDS:
            continue
        name,stand,source=STANDS[row["giver"]]
        tile=tuple(row.get("bot") or ())
        area="Beach" if source=="Ocean" else "Pueblito"
        if (len(tile)==2 and row.get("area")==world.area(tile)==source and
                world.area(stand)==area and world_routing.state(stand)==1 and
                world_routing.distance(stand,tile)==(3 if area=="Beach" else 1)):
            result[name]=Site(name,tile,stand,area,source)
    return result


def _hunt(species,total,count=0):
    name=next((n for n in STAGE_ROUTES if species.casefold() in (n.casefold(),n.casefold()+"s")),None)
    if name and 1<=total<=100 and 0<=count<=total:
        return Mission("hunt",name,total,count)


def instruction(text):
    """One English objective only. This never infers a Yes from an NPC name."""
    text=clean(text).strip(" .!?")
    if BANNED.search(text):
        return None
    text=re.sub(r"^(?:please |(?:could|can|would|will) you (?:please )?|"
                r"i(?:'d| would) like you to |i need you to )","",text,flags=re.I)
    text=re.sub(r"^(?:go (?:and )?)?(?=(?:talk|speak|meet|visit|defeat|beat|kill)\b)","",text,flags=re.I)
    match=re.fullmatch(r"(?:defeat|beat|kill)\s+(\d+)\s+(?:wild )?([A-Za-z]+)(?: in (.+))?",text,re.I)
    if match:
        mission=_hunt(match[2],int(match[1]))
        if mission and match[3]:
            zone={"Pidgey":"Blue Nest Pass","Rattata":"Mellow Meadow"}.get(mission.target,"Bug Bite Forest")
            if match[3].casefold()!=zone.casefold():
                return None
        return mission
    match=re.fullmatch(r"(?:talk to|speak (?:to|with)|meet|visit|find|go to|return to|report to) (.+)",text,re.I)
    if match:
        who=NAMES.get(match[1].casefold())
        if who in sites():
            return Mission("meet",who)
        area=next((area for area in AREAS if area.casefold()==match[1].casefold()),None)
        if area:
            return Mission("travel",area)


def parse_page(page):
    """Use an exact active title and single counter, or a specific named meeting."""
    from coral_reef import counter as reef_counter
    credit=reef_counter([page])
    if credit is not None:
        return Mission("reef","Remoraid",4,credit,"Wave Rider","Lapras")
    rows=[clean(line) for line in page.splitlines() if clean(line)]
    if len(rows)<2 or not TITLE.fullmatch(rows[0]) or rows[0] in {s.name for s in STAGES}:
        return None
    title=rows[0]
    giver=""
    goals=[]
    counter=None
    for line in rows[1:]:
        if match:=re.fullmatch(r"(?:Quest Giver|Giver):\s*(.+)",line,re.I):
            named=NAMES.get(match[1].casefold())
            if named not in sites() or (giver and named!=giver):
                return None
            giver=named
        elif match:=COUNTER.fullmatch(line):
            if counter or not (counter:=_hunt(match[1],int(match[3]),int(match[2]))):
                return None
        elif re.search(r"Count:|\d+\s*/\s*\d+",line,re.I) or BANNED.search(line):
            return None
        elif goal:=instruction(line):
            goals.append(goal)
        elif re.search(r"\b(?:and|or|then|also|talk|speak|meet|visit|find|go to|report|return|kill|defeat)\b",line,re.I):
            return None
    if counter:
        if any((g.kind,g.target,g.total)!=(counter.kind,counter.target,counter.total) for g in goals):
            return None
        goal=counter
    elif len(goals)==1 and goals[0].kind!="hunt":
        goal=goals[0]
    else:
        return None
    return replace(goal,title=title,giver=giver)


def _same(a,b):
    return (a.kind,a.target,a.total)==(b.kind,b.target,b.total)


def _named(page,site):
    text,buttons=page
    match=SPEAKER.fullmatch(clean(text))
    if not match or NAMES[match[1].casefold()]!=site.name or not buttons:
        raise Hold("Quest speaker or controls could not be confirmed.")
    if BANNED.search(match[2]):
        raise Hold("The named NPC offered an unsupported action or transaction.")
    return match[2]


def _priced(line):
    from rainbow_lodge import PRICED
    return bool(PRICED.search(line.replace("\u2019","'")))


def _read_active(game,again=True):
    pages=game.read() if again else getattr(game,"just_read",game.read)()
    if pages is None:
        raise Hold("The active journal is unreadable.")
    rows=[s for s in pages if clean(s)]
    if not rows:
        return None
    known=[mission for row in rows if (mission:=parse_page(row))]
    if len(known)>1:
        raise Hold("The journal has an ambiguous objective.")
    if len(known)<len(rows):
        # A quest without a plan stays open and must not keep us from the others.
        titles=tuple(clean(next(line for line in row.splitlines() if clean(line)))[:60] for row in rows if not parse_page(row))
        if titles!=getattr(game,"unplanned",None):
            game.unplanned=titles
            game.event("quests without a plan",titles=titles)
    return known[0] if known else None        # several quests can be open at once (seen 2026-12-23 11:09)


WAY_OPENS=90                                  # seconds without a step before a journey is given up


def _step_off(game,origin):
    """Nothing is in sight and still no way leads on: the tile is probably not the one we think.

    On 2026-12-23 at 08:14 she stood on the next tile, one the map calls blocked, while the picture agreed with
    (-45,225) to 0.95 for half a minute. A step that really moves gives another picture, and with it the right tile."""
    from campaign import nav
    for key in ("Up","Right","Down","Left"):
        moved=game.path.step(key)
        if moved and game.path.pos!=origin:
            game.event("stepped off a doubtful tile",tile=origin,direction=key,to=game.path.pos)
            game.path.fix((game.path.pos,),post_battle=True)
            return True
    return False


def _go(game,stand,area):
    if world.area(stand)!=area or world_routing.state(stand)!=1:
        raise Hold("The requested destination is not a verified walkable tile.")
    if game.path.name!="main":
        raise Hold("The mainland position is not verified.")
    game.path.species=None
    if game.path.pos!=stand:
        if getattr(game,"hunt_needs_healing",None) and game.hunt_needs_healing() is True:
            game.heal_on_the_way()
        if not world_routing.route(game.path.pos,stand,verified_origin=game.path.pos in game.path.free):
            raise Hold("The world map has no verified route to the destination.")
        # Every travel call has a field-time and encounter budget. A long
        # survey may exceed either. Keep going on actual positional progress.
        from campaign import Retry, nav
        legs,waiting=0,None
        while legs<12:
            origin=game.path.pos
            try:
                game.travel(stand,0,240)
            except Retry as error:
                if game.path.frame is not None:
                    raise Hold(str(error)) from error
                # Preserve the active survey destination across a delayed
                # landing. Do not re-run the entire sequence from town.
                game.event("survey landing retry",tile=game.path.pos,destination=stand,reason=str(error))
                try:
                    game.path.fix((game.path.pos,),post_battle=True)
                except nav.Battle:
                    game.battle()
                except Retry as second:
                    raise Hold(str(second)) from second
            if game.path.pos==stand or game.path.frame is None:
                break
            if game.path.pos==origin:
                # A Beedrill beside the only way closes it for a while. On 2026-12-23 at 04:20 the run ended after
                # two seconds of that. Creatures wander off, so look again for a while before giving up.
                now=time.monotonic()
                if waiting is None:
                    waiting=now
                    game.event("waiting for the way to open",tile=origin,destination=stand,
                               creatures=[name for name,*_ in game.path.known_sightings()][:8])
                if now-waiting>=WAY_OPENS:
                    break
                time.sleep(1)
                seen=bool(game.path.known_sightings())
                if seen:
                    # A Vespiquen closed the crossing with four free tiles around her. Two are still no contact.
                    game.path.berth=4 if now-waiting<8 else 3 if now-waiting<16 else 2
                try:
                    if not seen and now-waiting>=2 and _step_off(game,origin):
                        legs,waiting=legs+1,None
                        continue
                    game.path.fix((origin,),post_battle=True)
                except nav.Battle:
                    game.battle()
                    legs,waiting=legs+1,None
                except Retry as error:
                    raise Hold(str(error)) from error
                continue
            legs,waiting=legs+1,None
            game.path.berth=4
            game.event("continuing mapped journey",tile=game.path.pos,destination=stand,leg=legs)
    # The north shore can share Karp Kove's HUD label. Never rely on the label alone.
    allowed={"Karp Kove","Blue Nest Pass"} if area=="Beach" else {n for n,(_,a) in AREAS.items() if a==area}
    if game.path.pos!=stand or game.path.scene not in allowed or game.path.frame is None:
        raise Hold("Arrival at the requested area and tile was not verified.")


def _contact(game,site):
    import fast_io, play, talk
    from campaign import projected, wait_for
    import numpy as np
    page=talk.dialog()
    if page[1]:
        # Dialogue left over from a preceding hand-in may already be open.
        # It is valid only next to the expected giver on the same map.
        if (game.path.name!="main" or world.area(game.path.pos)!=site.area or
                world_routing.distance(game.path.pos,site.tile)>3):
            raise Hold("The open dialogue is not at the expected quest giver.")
        _named(page,site)
        return page
    _go(game,site.stand,site.area)
    expected=game.path.scene
    frame=game.path.rawlook()
    if (frame.info.get("hud",{}).get("map")!=expected or play.roster(frame)
            or not frame.info.get("game_window_active",True) or talk.dialog()[1]):
        raise Hold("The verified field changed before contacting the NPC.")
    x,y=projected(game.path.pos,*site.tile)
    # Only click a quest marker at the mapped NPC. Never sweep nearby sprites.
    pixels=np.asarray(frame.convert("RGB"))
    red,green,blue=np.moveaxis(pixels[y-55:y-12,x-25:x+26],-1,0)
    for mask in ((red>175)&(green<90)&(blue<115),(red<100)&(green>115)&(blue>195)):
        ys,xs=np.nonzero(mask)
        if len(xs)<12:
            continue
        mx,my=x-25+int(np.median(xs)),y-55+int(np.median(ys))
        if (pixels[my-9:my+10,mx-9:mx+10]>210).all(2).sum()<6:
            continue
        fast_io.click(mx,my+15)
        result=wait_for(lambda: page if (page:=talk.dialog())[1] else None,2)
        if result:
            _named(result,site)
            return result
        break
    else:
        # A known static NPC can lose its marker after a completed quest.
        # Survey mode allows one interaction at the source tile only. Unknown
        # prompts and purchases must never be accepted as part of discovery.
        if (getattr(game,"survey_next",False) is True and site.name in ("Snorlax","Lapras","Wailmer")
                and game.path.pos==site.stand and world.area(site.tile)==site.source
                and 24<=x<829 and 45<=y<400 and not talk.dialog()[1]):
            fast_io.click(x,y-14)
            result=wait_for(lambda: page if (page:=talk.dialog())[1] else None,2)
            if result:
                _named(result,site)
                return result
    raise Hold("The mapped NPC has no confirmed quest marker or response.")


def converse(game,site,*,offer=False):
    """Advance named Ok pages. Accept only a supported, repeated live offer."""
    import talk, play
    from campaign import wait_for
    page=_contact(game,site)
    from coral_reef import OFFER,INTRO,REQUEST,AREA
    saw_intro=False
    requested=accepted=None
    for _ in range(9):
        if len(page[1])>1 and set(page[1])!={"Yes","No"}:
            from rainbow_lodge import settled
            page=settled(page)                # a list of places can first be read with half of its buttons
        line=_named(page,site)
        buttons=page[1]
        if hasattr(game,"event"):
            game.event("quest giver dialogue",giver=site.name,statement=line[:800],
                       options=list(buttons)[:6])
        if site.name=="Lapras" and line==INTRO:
            saw_intro=True
        objective=instruction(line)
        if objective:
            if requested and not _same(objective,requested):
                raise Hold("Multiple quest objectives require review.")
            requested=objective
        if (offer and not requested and not accepted and site.name=="Lapras"
                and site.tile==(-41,223) and game.path.pos==site.stand and game.path.scene=="Karp Kove"
                and saw_intro and line==OFFER and list(buttons)==["No","Yes"]):
            choice="Yes"
            accepted=Mission("reef","Remoraid",4,0,"Wave Rider","Lapras")
        elif accepted and accepted.kind=="reef":
            import fast_io
            frame=fast_io._raw_snap()
            if (line!=REQUEST or list(buttons)!=["Ok"] or
                    frame.info.get("hud",{}).get("map")!=AREA or play.roster(frame)):
                raise Hold("Lapras did not confirm the expected Coral Reef objective.")
            choice="Ok"
        elif list(buttons)==["Ok"]:
            choice="Ok"
        elif (offer and not accepted and requested and len(buttons)==2 and set(buttons)=={"Yes","No"}
              and (objective or re.fullmatch(r"(?:do you|will you) accept (?:this|the) quest[?]?",line,re.I))):
            choice="Yes"
            accepted=replace(requested,giver=site.name)
        elif "Nowhere" in buttons and not accepted:
            choice="Nowhere"                  # Lapras's rides. No quest here, so go on to the next one
        elif offer and site.name=="Wailmer" and set(buttons)=={"Yes","No"} and not _priced(line):
            # Its quest is not known yet. _named already refused anything to pay or hand over. The journal then says
            # what it wants.
            choice="Yes"
        else:
            raise Hold("No safe choice for the current quest page.")
        if talk.dialog()!=page or not play.press_button(choice):
            raise Hold("The named dialogue changed before acknowledgement.")
        fresh=wait_for(lambda: p if (p:=talk.dialog())!=page else None,1.4)
        if fresh is None:
            raise Hold("The dialogue did not advance.")
        if not fresh[1]:
            return accepted or (requested if offer else None)
        page=fresh
    raise Hold("Quest dialogue exceeded the safe page limit.")


def _mission_key(mission):
    # A derived filename can never embed a server-provided path or a character name.
    label=(mission.title,mission.kind,mission.target,mission.total)
    return sha256(json.dumps(label).encode()).hexdigest()[:20]


def _hunt_stage(game,mission,giver):
    from campaign import nav
    game.stage=Stage(mission.title,mission.target,mission.total,(),STAGE_ROUTES[mission.target],
                     giver.name,giver.tile)
    game.checkpoint_path=game.directory/("follow-up-"+_mission_key(mission)+".json")
    game.state=QuestState.reconcile(QuestState.load(game.checkpoint_path,game.stage),game.stage,mission.count)
    game.checkpoint()
    game.quest_patrols.clear()
    stale=0
    deadline=time.monotonic()+3600
    for step in range(100):
        if game.state.phase=="turn-in":
            return
        if time.monotonic()>deadline:
            break
        before=game.path.pos,game.state.progress
        try:
            if mission.target not in {s.species for s in STAGES} and game.path.scene!="Bug Bite Forest":
                game.travel(AREAS["Bug Bite Forest"][0],0,190,until=lambda p:p.scene=="Bug Bite Forest")
                if game.path.scene!="Bug Bite Forest":
                    raise Hold("The mapped forest approach could not be confirmed.")
            game.objective(step)
        except nav.Battle:
            game.battle()
        current=_read_active(game)
        if not current or current.title!=mission.title or not _same(mission,current):
            raise Hold("The active objective changed while hunting.")
        if current.count<game.state.progress:
            raise Hold("The active quest counter changed unexpectedly.")
        game.state.progress=current.count
        if current.count==mission.total:
            game.state.phase="turn-in"
        game.checkpoint()
        if game.state.phase=="turn-in":
            return
        stale=stale+1 if before==(game.path.pos,current.count) else 0
        if stale>=5:
            break
    raise Hold("No further confirmed quest progress. Checkpoint saved.")


def _verified(game,again=True):
    done=completed_names((game.read if again else getattr(game,"just_read",game.read))(completed=True))
    if done is None or POST not in done:
        raise Hold("Pretty Birdy has not been verified in the completed journal.")
    return done


def continue_chain(game, *,limit=3, survey_from=None):
    """Run only a bounded, explicitly requested continuation. Return verified titles."""
    from campaign import wait_for
    if not 1<=limit<=20:
        raise ValueError("Follow-up limit must be between 1 and 20.")
    finished=[]
    pending=""
    source=MAYOR
    pending_sites=[]
    offered=False
    if survey_from is not None:
        sequence=["Snorlax","Lapras","Wailmer"]
        if survey_from not in sequence:
            raise ValueError("Unknown mainland survey start.")
        source=survey_from
        pending_sites=sequence[sequence.index(source)+1:]
    previous_survey=getattr(game,"survey_next",False)
    game.survey_next=survey_from is not None
    previous=(game.stage,game.state,getattr(game,"checkpoint_path",None))
    game.stage=game.state=None
    try:
        for _ in range(limit):
            done=_verified(game,again=bool(finished) or offered)
            mission=_read_active(game,again=bool(finished) or offered)
            offered=False
            offer=None
            if not mission:
                site=sites().get(source)
                if not site:
                    raise Hold("No known quest giver in this map version.")
                game.status(f"Checking the next quest with {source}")
                game.event("follow-up inquiry",giver=source,tile=site.tile)
                offered=True                  # the pages read before may be out of date now
                offer=converse(game,site,offer=True)
                mission=wait_for(lambda:_read_active(game),3,.15)
                if not mission:
                    if pending_sites and not offer:
                        source=pending_sites.pop(0)
                        continue
                    raise Hold("No supported follow-up entered the active journal.")
                if (offer and not _same(offer,mission)) or (mission.giver and mission.giver!=source):
                    raise Hold("The active objective did not match the named offer.")
            if mission.title in done:
                raise Hold("The active and completed journals disagree.")
            pending_sites.clear()
            pending=mission.title
            # Already-active hunts need an explicit giver or a recorded exact
            # objective from this profile. A fresh named offer supplies both.
            proof=game.directory/("follow-up-"+_mission_key(mission)+".giver")
            giver=source if offer else mission.giver
            if not giver and proof.is_file():
                giver=proof.read_text(encoding="utf8").strip()
            if giver in sites():
                proof.write_text(giver,encoding="utf8")
            if mission.kind=="hunt" and giver not in sites():
                raise Hold("The active hunt does not identify its quest giver.")
            game.event("follow-up verified",title=pending,kind=mission.kind,target=mission.target,
                       total=mission.total,progress=mission.count,giver=giver or None)
            game.status(f"{pending} · {mission.kind} · {mission.target}")
            if mission.kind=="reef":
                from coral_reef import run as reef_run
                if reef_run(game):
                    finished.append(pending)
                    pending=""
                    reason="Verified Wave Rider in the completed journal."
                    break
                raise Hold("Wave Rider pending in Coral Reef.")
            if mission.kind=="hunt":
                _hunt_stage(game,mission,sites()[giver])
            elif mission.kind=="travel":
                _go(game,*AREAS[mission.target])
            else:
                converse(game,sites()[mission.target])
            if pending not in _verified(game):
                same=_read_active(game)
                if (not same or same.title!=pending or not _same(same,mission)
                        or (same.giver and same.giver!=giver)):
                    raise Hold("The journal changed without confirming completion.")
                if same.kind=="hunt" and same.count!=same.total:
                    raise Hold("The required kill count is incomplete.")
                if giver not in sites() or (same.kind=="meet" and same.target==giver):
                    raise Hold("The next hand-in is not identified in the journal.")
                converse(game,sites()[giver])
                if not wait_for(lambda:pending in _verified(game),3,.15):
                    raise Hold("The completed journal did not confirm a reward.")
            finished.append(pending)
            if game.state:
                game.state.phase="done"
                game.state.finished=time.time()
                game.checkpoint()
            game.event("follow-up turn-in verified",title=pending)
            source=mission.target if mission.kind=="meet" else giver or MAYOR
            pending=""
            game.stage=game.state=None
        else:
            reason="Verified follow-up limit reached."
    except Hold as error:
        reason=str(error)
        from rainbow_lodge import close_leftover
        close_leftover(game)                  # an unanswered box must not stay open over the map
    finally:
        game.survey_next=previous_survey
        game.stage,game.state,game.checkpoint_path=previous
    game.event("follow-up stopped",reason=reason,verified=len(finished),pending=pending)
    game.status(reason)
    return Result(tuple(finished),pending,reason)
