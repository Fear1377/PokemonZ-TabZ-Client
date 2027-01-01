"""Session-local player identity from the game portrait, verified against the battle party."""
from dataclasses import dataclass, field
from functools import lru_cache
from hashlib import blake2s
import json
import re
from pathlib import Path
from tempfile import NamedTemporaryFile
import time

import numpy as np
from PIL import Image

from forest_priority import FACES, OWN_FACES
from precise_hit import gauges

ART_BOX = (391, 468, 573, 581)
# Exact bytes of the raw field panel and the single green gauge from two
# independently resolved encounters. Unknown art fails closed.
STARTER_SIGNATURES = {
    # Ninjask's field portrait appears in nav-before and return-from-healer.
    # next-real-fight supplies its matching sole green roster portrait.
    "Ninjask": ("d7b2e8608803643c72e4d0c7f2e0b0eca43b37a085cf0ba23c9042838d14175b",
                "4b86462f0a6924cb3a96a066f0a6c131530648b65afcaa515e6f701355a507d7"),
    "Chingling": ("bd931315b4c251e72aea92eb5f1a9f6029197d3dfbdd081278ffa3aef0f02411",
                  "91e635bdedb7cef4de87b56faa9be8502e8d45fb640f57a09a8e250883583302"),
    "Igglybuff": ("1657350d3f8f324c22cd7fedb1b5a6341826ef7165ab802e9ee860e39db0ea76",
                  "aabfc46ab9b1f481c22d13defe119a49d2682621e9df0ab5a2d5a75676e9bc02"),
    "Pichu": ("77d3d68d95e8486ea5b3cfba95dc443bc2eab08eb30786f99d8ad6fca5b2a643",
              "f54dc539d737b179ffbd08b18879b66af4b97bde1cb287272b93c835b26ac78f"),
}
REFERENCE = Path(__file__).with_name("combat-reference")
ROSTER = {"Budew": OWN_FACES[0], "Roselia": OWN_FACES[1], "Nincada": FACES["Nincada"]}
with Image.open(REFERENCE/'magby-roster.png') as reference:
    ROSTER['Magby']=np.asarray(reference.convert('RGB')).copy()


@lru_cache(maxsize=1)
def field_art():
    result = {}
    for species in ROSTER:
        with Image.open(REFERENCE / f"{species.lower()}-field-art.png") as img:
            result[species] = np.asarray(img.convert("RGB"), dtype=np.int16)
    return result


def field_species(frame):
    if frame.size != (960, 608):
        return None
    panel = frame.crop(ART_BOX).convert("RGB")
    signature = blake2s(panel.tobytes()).hexdigest()
    matched = [name for name,(field,_) in STARTER_SIGNATURES.items() if field==signature]
    if matched:
        return matched[0] if len(matched)==1 else None
    image = panel.resize((72,44), Image.Resampling.BILINEAR)
    pixels = np.asarray(image, dtype=np.int16)
    scores = sorted((float(np.abs(pixels - ref).mean()), name) for name, ref in field_art().items())
    score, species = scores[0]
    return species if score <= 9 and scores[1][0] - score >= 10 else None


@lru_cache(maxsize=2)
def chooser_art(species='nincada'):
    with Image.open(REFERENCE / f'{species}-chooser.png') as img:
        pixels = np.asarray(img.convert("RGB"),dtype=np.int16)
    foreground = pixels.min(axis=2)<150
    return pixels,foreground


def nincada_chooser_slot(frame):
    """Find the recorded Nincada icon on the verified character selector."""
    return chooser_slot(frame,'nincada')


def chooser_slot(frame,species):
    if frame.size != (960,608):
        return None
    reference,foreground=chooser_art(species)
    pixels=np.asarray(frame,dtype=np.int16)
    height,width=reference.shape[:2]
    scores=[]
    for index in range(3):
        top=121+184*index
        score=min(float(np.abs(pixels[top+y:top+y+height,451+x:451+x+width][foreground]
                               -reference[foreground]).mean())
                  for y in range(-22,23) for x in range(-4,5))
        scores.append((score,index+1))
    ordered=sorted(scores)
    # Slot artwork shifts within the card, and the browser stream may soften it.
    best, slot = ordered[0]
    runner_up = ordered[1][0]
    return slot if best < 26 <= runner_up and runner_up - best > 14 else None


def matching_party_slots(species, portraits):
    if species in STARTER_SIGNATURES:
        digest = STARTER_SIGNATURES[species][1]
        return [i for i,face in enumerate(portraits)
                if face.shape==(20,21,3) and blake2s(face.tobytes()).hexdigest()==digest]
    expected = ROSTER.get(species)
    if expected is None:
        return []
    return [i for i, face in enumerate(portraits)
            if face.shape == expected.shape and np.mean(face != expected) < .12]


def field_swatch(frame):
    """Only colors inside the stationary camera center and absent nearby."""
    crop=np.asarray(frame.crop((438,209,516,274)).convert('RGB'))
    center=crop[17:46,26:52].reshape(-1,3)
    if np.count_nonzero(center.max(axis=1)<60)<5:
        return set()
    outside=np.ones(crop.shape[:2],dtype=bool)
    outside[12:51,21:57]=False
    colors,counts=np.unique(center,axis=0,return_counts=True)
    useful=(counts>=4)&(np.ptp(colors,axis=1)>=24)&(colors.max(axis=1)>=65)
    nearby=set(map(tuple,crop[outside][::3]))
    return {tuple(map(int,c)) for c in colors[useful] if tuple(c) not in nearby}


def field_match(swatches,allies):
    """Match repeated field colors to exactly one live green portrait."""
    from battle_roles import exclusive,sprite_palette
    if len(allies)!=2 or not isinstance(swatches,(list,set)) or not 3<=len(swatches)<=20:
        return None
    if any(not isinstance(c,(tuple,list)) or len(c)!=3 or
           not all(type(t) is int and 0<=t<=255 for t in c) for c in swatches):
        return None
    colors=np.array(list(swatches),dtype=np.int16)
    palettes=[sprite_palette(face) for face in allies]
    scores=[]
    for i,palette in enumerate(palettes):
        unique=exclusive(palette,palettes[1-i])
        near=np.abs(unique[:,None,:]-colors[None,:,:]).max(axis=2)<=6
        scores.append(min(int(near.any(axis=1).sum()),int(near.any(axis=0).sum())))
    if max(scores)>=3 and min(scores)==0:
        return scores.index(max(scores))


def still_fighting(log,name,alone):
    """Does the log show that the opponent with an empty bar has not fallen? alone: no other opponent is listed."""
    fallen,last=set(),None
    for n,line in enumerate(log or ()):
        if match:=re.search(r"\bdefeated (?:wild|boss) (.+?)[.!]?\s*$|^(?:wild|boss) (.+?) fainted",str(line),re.I):
            fallen.add((match[1] or match[2]).casefold())
            last=n
    if last is None:
        return bool(log)
    if name and name.casefold() not in fallen:
        return True
    return alone and any(re.match(r"(?:wild|boss) .+ used ",str(line),re.I) for line in log[last+1:])


@dataclass
class PlayerIdentity:
    session: str
    path: Path | None = None
    species: str | None = None
    unrecognized_field_frames: int = 0
    saw_field: bool = False
    solo_portrait: object = None
    last_colors: set | None = None
    field_colors: set | None = None

    bar_bindings: dict = field(default_factory=dict)
    bar_log: object = None
    defeats: list = field(default_factory=list)
    fainted: dict = field(default_factory=dict)
    party: set | None = None
    roles: dict | None = None         # portrait -> "me" or "ally", as last told apart in this game session
    look: object = None

    # The game removes a fainted battler's row within ten seconds. An empty
    # bar that stays longer belongs to one that is still fighting.
    BAR_MEMORY = 20
    DEFEAT_WAIT = 3
    FAINTED_ROW = 12

    @staticmethod
    def outlined(bars,slot):
        return bool(np.all(bars[32*slot+11,28,:3]==74) and np.all(bars[32*slot+11,89,:3]==74))

    def role_of(self,face,name=None):
        """"me", "ally" or None, by the portraits last told apart in this session."""
        role=self.known_roles().get(blake2s(face.tobytes()).hexdigest())
        return role or ("me" if name and name==str(self.saved().get("species") or self.species or "").casefold() else None)

    def observe_bars(self,frame,hud):
        """Keep the team of a battler whose bar is too short to show a color.

        At about 1 HP the bar is empty while the battler still fights. The
        color was seen earlier on the same portrait, and the game's log names
        every battler that faints. No list of species is needed.
        """
        frame.info.pop("_critical_bars",None)
        if hud.get("chooser"):
            self.party=set()
            return
        if not hud.get("map") or not frame.info.get("game_window_active",True):
            return
        if self.party is None:
            saved=self.saved().get("party")
            self.party={name for name in saved if isinstance(name,str)} if isinstance(saved,list) else set()
        from battle_roles import portrait_name
        from turn_policy import changed_lines
        now=frame.info.get("captured")
        if now is None:
            now=time.monotonic()
        log=hud.get("log")
        if log:
            for line in changed_lines(self.bar_log,log) if self.bar_log else ():
                if match:=re.search(r"\bdefeated ((?:wild|boss|ally) )?(.+?)[.!]?\s*$",str(line),re.I):
                    side="red" if (match[1] or "").casefold().strip() in ("wild","boss") else "green"
                    self.defeats.append((now,side,match[2].casefold(),(match[1] or '').casefold().strip()=='ally'))
            self.bar_log=list(log)
        self.defeats=[row for row in self.defeats if now-row[0]<=self.DEFEAT_WAIT]
        self.bar_bindings={key:row for key,row in self.bar_bindings.items() if now-row[1]<=self.BAR_MEMORY}
        self.fainted={key:at for key,at in self.fainted.items() if now-at<=self.FAINTED_ROW}
        bars=np.asarray(frame.crop((837,100,928,376)))
        carry={}
        filled=(bars[:,29:91,:3]==(173,239,74)).all(axis=2).any(axis=1)
        ours=[slot for slot in range(9) if filled[32*slot+6:32*slot+12].any()]
        for slot in range(9):
            y=slot*32
            # Both vertical outline edges must still be present.
            if not self.outlined(bars,slot):
                continue
            face=bars[y:y+20,:21,:3]
            stamp=(hud["map"],slot,face.tobytes())
            area=bars[y+6:y+12,29:91,:3]
            sides=[team for team,color in (("green",(173,239,74)),("red",(240,96,48)))
                   if (area==color).all(axis=2).any()]
            if len(sides)==1:
                self.bar_bindings[stamp]=sides[0],now
                self.fainted.pop(stamp,None)
                if sides[0]=="green" and (name:=blake2s(stamp[2]).hexdigest()) not in self.party:
                    self.party.add(name)
                    self.publish(self.saved() or {"species":self.species})
                continue
            if sides:
                continue
            if stamp in self.bar_bindings:
                side=self.bar_bindings[stamp][0]
            else:
                # Rows move up when another battler leaves. The same portrait
                # on both teams stays unresolved.
                known={row[0] for key,row in self.bar_bindings.items() if (key[0],key[2])==(stamp[0],stamp[2])}
                twin=any(bars[32*other:32*other+20,:21,:3].tobytes()==stamp[2] for other in ours)
                if known=={"red"} or (known=={"green"} and not twin):
                    side=known.pop()
                elif not known and len(ours)<2 and not twin and blake2s(stamp[2]).hexdigest() in self.party:
                    # Our own partner can enter a fight with almost no health.
                    side="green"
                elif not known and len(ours)==2:
                    # Started in the middle of a fight. Both of our own bars
                    # are visible, so this one is an opponent's. If the log
                    # cannot tell that it still fights, it may have just
                    # fainted: wait until its row would be gone.
                    side="red"
                    others=[s for s in range(9) if s not in ours and s!=slot
                            and np.all(bars[32*s+11,28,:3]==74) and np.all(bars[32*s+11,89,:3]==74)]
                    if not still_fighting(log,portrait_name(face),not others):
                        self.fainted[stamp]=now
                else:
                    continue
            self.bar_bindings[stamp]=side,now
            name,role=portrait_name(face),None
            if side=="green":
                role=self.role_of(face,name)
                # On 2026-12-31 at 11:59:04 Parasect fell while Roselia's bar was empty at 2 HP. The line about Parasect was taken
                # for hers, and her turn passed. The number in the panel is hers: above 0 she fights on.
                alone=not ours and not any(self.outlined(bars,other) and
                                           self.bar_bindings.get((stamp[0],other,bars[32*other:32*other+20,:21,:3].tobytes()),("",))[0]!="red"
                                           for other in range(9) if other!=slot)
                if hud.get("hp") and (role=="me" or role is None and alone):
                    self.fainted.pop(stamp,None)
                    if log:
                        carry[slot]=(side,stamp[2])
                    continue
            if stamp in self.fainted or side=="green" and hud.get("hp")==0 and role!="ally":
                continue
            defeat=next((row for row in self.defeats if row[1]==side and
                         not (role=="ally" and not row[3]) and
                         (side=="green" or name is None or row[2]==name)),None)
            if defeat:
                self.defeats.remove(defeat)
                self.fainted[stamp]=now
                continue
            if log:
                carry[slot]=(side,stamp[2])
        if carry:
            frame.info["_critical_bars"]=carry

    def observe_team(self,frame,hud):
        """Tell the player's battler and the partner apart by what the game shows, whatever species they are."""
        import battle_roles
        import play
        from team_look import TeamLook
        if self.look is None:
            self.look=TeamLook()
            if self.path is not None:
                battle_roles.remember_looks(self.path.parent.parent/"battler-looks.json")
        if hud.get("chooser"):
            self.look.reset()
            return
        if not hud.get("map") or not frame.info.get("game_window_active",True) or hud.get("ok"):
            return
        now=frame.info.get("captured")
        if now is None:
            now=time.monotonic()
        party=gauges(frame)
        if not party:
            if not play.roster(frame):
                self.look.walk(frame,now)
            return
        ours=[(face,width) for side,face,width in party if side=="green"]
        if len(ours)==1:
            # The other one fainted. This must not depend on ever having seen either of them before.
            alone=self.look.last_one(battle_roles.sha256(ours[0][0].tobytes()).hexdigest(),hud.get("hp"),now)
            if alone:
                hud["lookRole"]=alone
            if alone=="me":
                hud["lookIndex"]=0
            return
        if len(ours)!=2:
            return
        role=self.look.acting(frame,now) if play.owns_turn(frame) else None
        names=[battle_roles.sha256(face.tobytes()).hexdigest() for face,_ in ours]
        slot=self.look.slot(names,[width for _,width in ours],role,hud.get("hp"),hud.get("level"),now)
        if role:
            hud["lookRole"]=role
        if slot is not None:
            hud["lookIndex"]=slot
            hud["lookProved"]=frozenset(names) in self.look.proved
            if role:
                battle_roles.forget_wrong_look(frame,ours[slot if role=="me" else 1-slot][0])
            for index,colors in ((slot,self.look.player if self.look.sharp else None),(1-slot,self.look.partner)):
                if colors is not None and len(colors)>=4:
                    battle_roles.learn(ours[index][0],colors)

    def wrong_battler(self,frame):
        """The game says the turn belongs to the other one of ours. Swap the two for the rest of the session."""
        import battle_roles
        main=frame.info.get("hud",{}).get("playerPartyIndex")
        ours=[battle_roles.sha256(face.tobytes()).hexdigest() for side,face,_ in gauges(frame) if side=="green"]
        if self.look is None or main not in (0,1) or len(ours)!=2 or ours[0]==ours[1]:
            return False
        self.look.refute(ours,main)
        self.keep_roles([face for side,face,_ in gauges(frame) if side=="green"],1-main)
        return True

    def known_roles(self):
        if not self.roles:
            roles=self.kept_roles()
            self.roles=roles if isinstance(roles,dict) and sorted(roles.values(),key=str)==["ally","me"] else None
        return self.roles or {}

    def kept_roles(self):
        """Roles from the file, whichever trainer start wrote them.

        Every start has a new session. On 2026-12-24 at 12:53:23 one joined a fight on Roselia's turn, threw away what the
        fight before had shown, and the turn was lost. They count only for exactly the same two portraits.
        """
        try:
            kept=json.loads(self.path.read_text(encoding="utf-8")) if self.path is not None else None
        except (OSError,ValueError):
            kept=None
        return kept.get("roles") if isinstance(kept,dict) else None

    def keep_roles(self,allies,main):
        """A restart of the trainer in the middle of a fight shows neither the map nor the start of the fight."""
        names=[blake2s(face.tobytes()).hexdigest() for face in allies]
        roles={names[main]:"me",names[1-main]:"ally"}
        if len(roles)==2 and roles!=self.known_roles():
            self.roles=roles
            self.publish(self.saved() or {"species":self.species})

    def saw_no_owner(self,allies):
        return len(allies)==2 and self.role_slot(allies) is None and allies[0].tobytes()!=allies[1].tobytes()

    def role_slot(self,allies):
        """Index of the player's bar by the portraits of the last fight. On 2026-12-23 at 15:09:59 a turn was lost without."""
        seen=[self.known_roles().get(blake2s(face.tobytes()).hexdigest()) for face in allies]
        return seen.index("me") if sorted(seen,key=str)==["ally","me"] else None

    def remember(self, species):
        if species==self.species and (species is not None or self.saved().get('species') is None):
            return
        self.species = species
        self.publish({'species':species})

    def publish(self, profile, forget=False):
        if self.path is None:
            return
        roles={} if forget else self.known_roles()       # read before the file is replaced
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.path.parent, delete=False) as stream:
                temporary = Path(stream.name)
                if self.party:
                    # Survives a restart of the trainer in the same game session.
                    profile={**profile,'party':sorted(self.party)[:12]}
                profile={k:v for k,v in profile.items() if k!='roles'}
                if roles:
                    profile['roles']=roles
                json.dump({**profile,'session':self.session},stream)
            temporary.replace(self.path)
        except OSError:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def saved(self):
        if self.path is None:
            return {}
        try:
            saved = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(saved,dict) or saved.get("session") != self.session:
            return {}
        if not isinstance(saved.get('species'),(str,type(None))):
            saved.pop('species',None)
        return saved

    def remembered(self):
        return self.saved().get('species',self.species)

    def share_solo_entry(self, portrait):
        profile=self.saved()
        if portrait is None:
            if 'soloEntry' in profile:
                profile.pop('soloEntry')
                self.publish(profile)
        else:
            profile['soloEntry']={'portrait':blake2s(portrait.tobytes()).hexdigest(),'at':time.monotonic()}
            self.publish(profile)

    def observe(self, frame):
        hud = frame.info.setdefault("hud", {})
        hud["combatProfile"] = True
        hud['combatSession']=self.session
        self.observe_bars(frame,hud)
        self.observe_team(frame,hud)
        if hud.get('chooser'):
            # The same host pipe survives character/party selection. Revoke
            # the outgoing binding before the next worker can inherit it.
            self.saw_field=False
            self.unrecognized_field_frames=0
            self.species=self.solo_portrait=self.last_colors=self.field_colors=None
            for key in ("playerPartyIndex","identityEvidence","playerSpecies",
                        "soloSinceEntry","playerRosterMissing"):
                hud.pop(key,None)
            saved=self.saved()
            self.roles=None
            if any(saved.get(k) for k in ('species','fieldColors','soloEntry','roles')):
                self.publish({'species':None},forget=True)
            return
        party = gauges(frame)
        if not party and hud.get("map") and not hud.get("log"):
            if not self.saw_field:
                self.share_solo_entry(None)
                if 'fieldColors' in self.saved():
                    self.publish({'species':None})
                self.last_colors=self.field_colors=None
            self.saw_field = True
            self.solo_portrait = None
            species = field_species(frame)
            if species:
                self.last_colors=self.field_colors=None
                self.unrecognized_field_frames = 0
                self.remember(species)
                hud["playerSpecies"] = species
                hud["identityEvidence"] = "field portrait"
            else:
                self.unrecognized_field_frames += 1
                if self.unrecognized_field_frames == 3:
                    # One odd picture as a fight or a window opens says nothing about who she is.
                    self.remember(None)
                if self.field_colors is None and self.unrecognized_field_frames<=8:
                    current=field_swatch(frame)
                    common=(self.last_colors or set()) & current
                    self.last_colors=current
                    if 3<=len(common)<=20:
                        self.field_colors=common
                        self.publish({'species':None,'fieldColors':sorted(common)})
            return
        self.unrecognized_field_frames = 0
        allies = [face for side, face, _ in party if side == "green"]
        if party and self.saw_field:
            self.saw_field = False
            self.solo_portrait = allies[0] if len(allies)==1 else None
            self.share_solo_entry(self.solo_portrait)
        saved=self.saved()
        if len(allies)>1:
            self.solo_portrait = None
            if 'soloEntry' in saved:
                self.share_solo_entry(None)
        if len(allies)==1 and self.solo_portrait is None:
            entry=saved.get('soloEntry')
            if (isinstance(entry,dict) and isinstance(entry.get('at'),(float,int))
                    and 0<=time.monotonic()-entry['at']<=20
                    and entry.get('portrait')==blake2s(allies[0].tobytes()).hexdigest()):
                self.solo_portrait=allies[0]
        if (len(allies)==1 and self.solo_portrait is not None
                and np.mean(allies[0]!=self.solo_portrait)<.12):
            hud['playerPartyIndex']=0
            hud['soloSinceEntry']=True
            hud['identityEvidence']='sole battler since field entry'
        species = saved.get('species',self.species)
        slots = matching_party_slots(species, allies)
        # Attaching during an existing battle can skip field entry. The
        # player portrait is still visible between countdowns. Require a
        # unique green portrait match before binding a mid-battle identity.
        if allies and not slots:
            candidate=field_species(frame)
            matching=matching_party_slots(candidate,allies)
            if len(matching)==1:
                species,slots=candidate,matching
                self.remember(species)
        if len(slots) != 1 and hud.get("turnRole") == "me" and len(allies) == 1:
            possible = [name for name in (*ROSTER, *STARTER_SIGNATURES) if matching_party_slots(name, allies)]
            if species is None and len(possible) == 1:
                species, slots = possible[0], [0]
        if len(slots) == 1:
            hud["playerSpecies"] = species
            hud["playerPartyIndex"] = slots[0]
            hud["identityEvidence"] = "verified green roster portrait"
        elif species and allies and not slots and not hud.get("soloSinceEntry"):
            hud["playerRosterMissing"]=True
        elif species is None and len(allies)==2:
            index=field_match(saved.get('fieldColors',self.field_colors),allies)
            if index is not None:
                hud["playerPartyIndex"]=index
                hud["identityEvidence"]="repeated field colors on one green portrait"
        if len(allies)==1 and hud.get("lookIndex")==0 and hud.get("playerPartyIndex") is None:
            hud["playerPartyIndex"]=0
            hud["identityEvidence"]="the only one left"
            hud.pop("playerRosterMissing",None)
        if len(allies)==2 and hud.get("playerPartyIndex") is None and (index:=self.role_slot(allies)) is not None:
            hud["playerPartyIndex"]=index
            hud["identityEvidence"]="same portraits as in the last fight"
            hud.pop("playerRosterMissing",None)
        if len(allies)==2 and hud.get("lookIndex") is not None:
            if hud.get("playerPartyIndex") is None:
                hud["playerPartyIndex"]=hud["lookIndex"]
                hud["identityEvidence"]="own body learned on the map"
                hud.pop("playerRosterMissing",None)
            elif hud["playerPartyIndex"]!=hud["lookIndex"]:
                hud["lookConflict"]=True
                if hud.get("lookProved"):
                    # The health number fits one bar only. Colors that repeat in scenery and opponents do not outweigh that.
                    hud["playerPartyIndex"]=hud["lookIndex"]
                    hud["identityEvidence"]="health number"
        if (len(allies)==2 and hud.get("playerPartyIndex") in (0,1) and frame.info.get("game_window_active",True)
                and hud.get("identityEvidence") in ("verified green roster portrait","health number")):
            self.keep_roles(allies,hud["playerPartyIndex"])
