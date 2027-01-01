"""Act on the active battler's current cards and the game's tile overlays."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import sys
from tempfile import NamedTemporaryFile
import time

import numpy as np

from card_alphabet import decode_title
from element_matchups import defender_types, move_type, multiplier
from level_badge import ORB_GLYPHS
from move_index import index
import opponents
from precise_hit import gauges, grid_origin
from sight_recovery import covered_sides, ground_colors
from turn_policy import changed_lines


SLOTS=((750,481),(875,481),(750,545),(875,545))
PARTNER_SLOTS=((65,95),(193,95),(65,159),(193,159))
CASTER={"x":476,"y":240}
PP=re.compile(r"\bPP\s*[:.]?\s*(\d+)(?:\s*/\s*\d+)?\b",re.I)
SUFFIX_PP=re.compile(r"\b(\d+)\s*PP\b",re.I)
PP_REJECTED=re.compile(r"\b(?:don['’]t|doesn['’]t|do not|does not) have enough PP\b",re.I)
CAST=re.compile(r"\bused ([A-Za-z][\w .'-]+?)(?:[!\r\n]|$)",re.I)
TURN_REJECTED=re.compile(r"\bit(?:['’]s| is) not your turn\b",re.I)
MOVING_REJECTED=re.compile(r"\bcan['’]?t attack while you are moving\b",re.I)
OPENING_LOCK={"petaldance":3}      # own turn from which the game allows a move. More are learned when it refuses one.
CARD_LOCKED=re.compile(r"\b(?:can['’]t|cannot) use (.+?) until (\d+) more turns?\b",re.I)
# A verified Growth in Blue Nest Pass was followed by three personal turns
# of rejection. Avoid those retries without guessing at other boost durations.
# Synthesis: on 2026-12-29 from 03:09:23 the game still refused it on her third and fourth turn after the cast.
BOOST_SKIP_TURNS={"growth":3,"synthesis":4}
LONG_WALK=[False]                       # set by the runner: far from the healer, with more fights ahead
CARD_COOLING=re.compile(r"\b([A-Za-z][\w .'-]+?) is cooling down[!.]?\s*$",re.I)
OPPONENT=re.compile(r"^\s*(?:wild|boss|ally)\b",re.I)
ELEMENT_NAMES={"normal","fire","water","electric","grass","ice","fighting","poison","ground","flying",
               "psychic","bug","rock","ghost","dragon","dark","steel","fairy"}
NON_NAME={"attack type","physical","special","status","disabled","cooldown","learn","locked"}|ELEMENT_NAMES
NO_VISIBLE_TARGET = "no visible hostile tile could be verified"
NO_HIGHLIGHTED_TARGET = "no verified hostile on a highlighted attack tile"
NO_SAFE_CARDS = "no readable, safe equipped attack for this party"
HOLD_FOR_APPROACH = "holding position to see whether the opponent approaches"
WEAK = .3            # share of health at which a battler no longer walks toward opponents it cannot hit yet
LOOK_AGAIN = 3.5     # seconds without any opponent in sight before a turn is given up
HOLD_AT_RANGE = "holding a firing position outside immediate melee range"
HOLD_AFTER_RETREAT = "holding the space gained by retreating"
MANUAL_AIM = "manual targeting overlay is active"
HOLD_NO_EXIT = "holding because no safer movement tile was verified"
ASLEEP = "active battler reported asleep"
FROZEN = "active battler reported frozen"
HOLD_CONFUSED = "waiting out confusion with too little health for a self-hit"
HOLD_PROTECT = "keeping out of reach with little health while the other one fights"
HOLD_OUT_OF_REACH = "staying out of a strong opponent's reach until an attack is possible"
WEAK = .34           # Share of full health. On 2026-12-23 at 06:40 Parasect fell from 18 to 4 of 60 while still attacking.
SELF_HURT = re.compile(r"^(?!wild\b|boss\b).+ hurt (?:themselves|itself|himself|herself) in (?:its |their )?confusion[.!]?$",re.I)
SELF_HIT = .24      # Share of full health. Level 27 self-hits took 13 to 15 of 66.
# The game answers a click on a card of a sleeping battler. The partner has a wording of its own.
SLEEP_DENIED=dict(me=re.compile(r"^You are asleep[!.]?$",re.I),ally=re.compile(r"^How cute, Ally .+ is asleep[!.]?$",re.I))


def sleep_answer(line,actor="me"):
    return bool(SLEEP_DENIED["ally" if actor=="ally" else "me"].fullmatch(line.strip()))


# "You are Frozen! Brrrr...", 2026-12-29 at 10:02:37. The partner's wording has not been seen yet.
FROZEN_DENIED=dict(me=re.compile(r"^You are frozen\b.*$",re.I),ally=re.compile(r"^(?:.*, )?Ally .+ is frozen\b.*$",re.I))
FROZEN_TRIES=3       # clicks a turn. No click has thawed anybody so far, but only one frozen turn has been seen.


def frozen_answer(line,actor="me"):
    return bool(FROZEN_DENIED["ally" if actor=="ally" else "me"].fullmatch(line.strip()))


def fresh_sleep(lines,actor="me"):
    for line in reversed(lines):
        if re.search(r"\bwoke up\b",line,re.I):
            return False
        if sleep_answer(line,actor):
            return True
    return False


def clear_shot(start,target,cover):
    """The game offers no straight shot past an occupied tile or a rock. Diagonal ones are not affected.

    Our own partner blocks it as well: in 28 of 29 painted ranges up to 2026-12-31 the tile right behind them was not lit."""
    u,v=target[0]-start[0],target[1]-start[1]
    if u and v:
        return True
    far=abs(u)+abs(v)
    return not any((start[0]+u*i//far,start[1]+v*i//far) in cover for i in range(1,far))


HOLD_LOCKED = "the game allows only one move, and nobody can be hit with it from here"
# Moves that hit everybody beside the user and take no target. Only the user's own tile lights up. Others are learned from that.
BURSTS = {"petaldance"}
LOCKING = {"petaldance"}       # after the first use the game allows nothing else for some turns
ONLY_USE = re.compile(r"\byou can only use (.+?)[!.]?$",re.I)
# After Encore only the move used last works. On 2026-12-23 from 20:25:06 two refused drains cost five seconds in each of two
# own turns, and in the one after that everything worked again.
ENCORE_USED = re.compile(r"^(?:Wild|Boss) .+ used Encore\b",re.I)
ENCORED = re.compile(r"\bcrowd is booing (?!wild\b|boss\b).+? as they notice (.+?)(?:\s*:c)?[!.]?$",re.I)
# Our attacks took 8 to 10 of 60 from these on 2026-12-23. Toxic takes about a sixteenth of the bar in the first round and two
# in the second, so it goes out at once.
STURDY = {"Scyther","Heracross"}
# Measured in 22 of our turns against a single one up to 2026-12-24: at most 3 steps, then a hit from the tile beside us. How far
# Pin Missile or Bullet Seed carry is not known, so two tiles are allowed for. From FAR on we could not answer in the next turn.
THREAT, FAR = 5, 8
# Waiting for him is for a fight against strong ones only, or for one of ours that is hurt. On 2026-12-31 at 12:38:58 Roselia waited
# twice at full health while a Vigoroth and a Pachirisu stood beside the Heracross, and Parasect had all three to itself. Up to
# then a walk towards one cost her 12 of 60 on average and mostly under 24 (11 of our turns), which her drains bring back.
HEALTHY = .65
# Golem has Rollout, Stone Edge, Bulldoze and Earthquake: no place within reach of her attacks is safe. In three fights up to
# 2026-12-31 at 11:50 he took about 70 of her 126 a round and was left with 20 to 24 of 60, so every turn goes into damage.
RACERS = {"Golem"}
def race(kind):
    return kind in RACERS or not kind and bool(EXPECTED) and set(EXPECTED)<=RACERS
BADLY_POISONED = re.compile(r"\bbadly poisoned (?:wild|boss) ([A-Za-z][\w.'-]*)",re.I)
POISON_HURTS = re.compile(r"^\s*(?:wild|boss) ([A-Za-z][\w.'-]*) is hurt by the (?:deadly )?poison\b",re.I)
DEFEATED = re.compile(r"\bdefeated (?:wild|boss) ([A-Za-z][\w.'-]*)",re.I)
SELF_CONFUSED = re.compile(r"\bhas confused themsel(?:f|ves)\b",re.I)
INTENTIONAL_HOLDS = {ASLEEP, FROZEN, HOLD_LOCKED, HOLD_FOR_APPROACH, HOLD_AT_RANGE, HOLD_AFTER_RETREAT, HOLD_NO_EXIT, HOLD_CONFUSED, HOLD_PROTECT, HOLD_OUT_OF_REACH}
PASS_REASONS = INTENTIONAL_HOLDS | {NO_VISIBLE_TARGET, NO_HIGHLIGHTED_TARGET, NO_SAFE_CARDS, "insufficient PP for an equipped attack"}
MEADOW_MELEE = {"wild_rattata","meadow_gold","meadow_brown","bidoof","rattata","sentret","zigzagoon"}
STATUS_EFFECT = re.compile(r'\b(?:lowered|fell asleep|poisoned|paraly[sz]ed|burned|confused|flinched|seeded)\b',re.I)
BOOST_EFFECT = re.compile(r'\b(?:raised|increased)\b',re.I)
RESISTED_EFFECT = re.compile(r"\bnot very effective\b",re.I)
IMMUNE_EFFECT = re.compile(r"\bdoesn['’]t affect\b|\bhad no effect\b|\bhas no effect\b",re.I)
SUPER_EFFECT = re.compile(r"\bsuper effective\b",re.I)
PARALYZED = re.compile(r"\bparaly[sz]ed (?:the )?boss\b|^boss .+ (?:is|was) paraly[sz]ed",re.I|re.M)
NUMBED = re.compile(r"\bparaly[sz]ed (?:the )?wild\b|^wild .+ (?:is|was) paraly[sz]ed",re.I|re.M)
SAP_EFFECT = re.compile(r"^(?:Wild|Boss) (.+?) has (?:its|their) life sapped[!.]?$",re.I)
MISSED_EFFECT = re.compile(r'\b(?:dodged the attack|avoided the attack|the attack missed)\b',re.I)
RAIN_START = re.compile(r'\b(?:begins to rain|started to rain|rain continues)\b',re.I)
RAIN_END = re.compile(r'\b(?:rain stopped|rain ended|begins to (?:snow|hail)|sunlight turned harsh)\b',re.I)
SUPPORT_MOVES = {"growth", "watersport"}
# These offsets came from captured move overlays. They help
# order probes only. A cast always requires a fresh painted target.
VERIFIED_ATTACK_OFFSETS = {
    "attack": frozenset(((-1,0),(0,-1),(0,1),(1,0))),
    "scratch": frozenset(((-1,0),(0,-1),(0,1),(1,0))),
    "wrap": frozenset(((-1,0),(0,-1),(0,1),(1,0))),
    "bugbite": frozenset(((-1,0),(0,-1),(0,1),(1,0))),
    "smog": frozenset(((-1,0),(0,-1),(0,1),(1,0))),
    "strugglebug": frozenset(((-1,0),(0,-1),(0,1),(1,0))),
    "ember": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2),
    "thundershock": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2),
    "absorb": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2),
    "megadrain": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2),
    # Opened 18 times on 2026-12-23, never farther than 2 tiles, 17 times with nobody in reach.
    "gigadrain": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2),
    "leer": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2 and not u*v),
    "leechlife": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2),
    "magicalleaf": frozenset((u,v) for u in range(-3,4) for v in range(-3,4) if 0<abs(u)+abs(v)<=3),
}


def ring(reach):
    return {(u,v) for u in range(-reach,reach+1) for v in range(-reach,reach+1) if 0<abs(u)+abs(v)<=reach}


def whole_shape(seen):
    """The full range of a move of which trees, bodies and the edge of the arena may have hidden a part.

    Only for choosing where to walk. On 2026-12-23 at 11:53 the tile straight ahead was missing in the last picture of
    Magical Leaf, so the one place to attack from was passed by and the turn was lost.
    """
    seen=set(seen)
    reach=max((abs(u)+abs(v) for u,v in seen),default=0)
    if reach<2:
        return seen|ring(1) if len(seen&ring(1))>=2 else seen
    full=ring(reach) if any(u and v for u,v in seen) else {(u,v) for u,v in ring(reach) if not u*v}
    # A move of another form shows far less than half of this.
    return seen|full if len(seen&full)>=.5*len(full) else seen
# Each range measured in all directions: from a tile outside it the card is not even opened.
MEASURED_ATTACKS={"absorb","megadrain","gigadrain","attack","scratch","bugbite","leechlife","magicalleaf"}
COMPLETE_ATTACK_SHAPES={"attack","scratch","bugbite","strugglebug","thundershock","wrap"}
# Conservative movement estimates only. A move is still used only when the
# game paints a fresh target tile; these estimates never authorize a cast.
MAX_KNOWN_RANGE={"attack":1,"scratch":1,"bugbite":1,"smog":1,"leechlife":2,"ember":2,"absorb":2,"megadrain":2,"gigadrain":2,"leer":2,
                 "bugbuzz":3,"silverwind":3,"leechseed":3,"toxic":2,"magicalleaf":3}
# Broadest observed reach, including partially shifted paint during camera
# motion. Only avoid redundant probes, never use this to authorize an aim.
PROBE_LIMIT={"attack":2,"scratch":1,"bugbite":2,"leechseed":3,"absorb":3,"megadrain":3}
ESTIMATED_AOE_RANGE={"bugbuzz":3,"silverwind":3}

# Match rendered titles and costs independently when native labels are absent.
TITLE_GLYPHS = {
    ((11, 40), "47bd4f339e38aea2"): "Attack",
    ((11, 47), "bea0fe22c3496441"): "Scratch",
    ((10, 57), "2638346b29a13ec4"): "Leech Life",
    ((11, 41), "584ff29fefd920d8"): "Growth",
    ((11, 42), "4d04e8fe870ce61e"): "Absorb",
    ((12, 70), "94ee980e63209ac6"): "Water Sport",
    ((10, 73), "a98f3343f5562d94"): "Sword Dance",
}
PP_GLYPHS = {
    ((9, 19), "3ed88203bfe96487"): 3,
    ((9, 19), "5fe15c818a94475e"): 5,
    ((9, 19), "79f9781570b61d32"): 4,
    ((9, 19), "b77d5a8649740d24"): 6,
}
TYPE_GLYPHS = {
    ((7,14),"34cf4988c3d9d221"): "???",
    ((7,14),"0e9dc7f6191fef40"): "Bug",
    ((7,18),"9f76fef54106ff74"): "Fire",
    ((7,24),"cca90e1f1420b54e"): "Grass",
    ((7,28),"6f63c26fe82169a4"): "Poison",
    ((7,29),"caa18cbe1a3da715"): "Normal",
    ((7,24),"064991fcc3a55abb"): "Fairy",
    ((7,28),"153200d5b6620ab4"): "Electric",
}


# What the standard status moves do. The guide lists them without an effect, so their cards were never used.
# Only the game's own paint and log decide whether a cast worked.
STANDARD_STATUS={
    **dict.fromkeys(("stunspore","poisonpowder","sleeppowder","spore","thunderwave","willowisp","confuseray","supersonic",
                     "sweetkiss","yawn","sandattack","smokescreen","screech","scaryface","faketears","tickle"),"enemy_status"),
    **dict.fromkeys(("amnesia","barrier","cosmicpower","doubleteam","focusenergy","irondefense","meditate","minimize",
                     "nastyplot","quiverdance"),"self_boost"),
    **dict.fromkeys(("milkdrink","moonlight","morningsun","roost","slackoff","softboiled","synthesis"),"self_heal"),
}


def key(text):
    return re.sub(r"[^a-z0-9]","",text.casefold())


@lru_cache(maxsize=1)
def mechanics():
    return json.loads(Path(__file__).with_name("pz-move-mechanics.json").read_text(encoding="utf-8"))

@lru_cache(maxsize=1)
def targeted_hints():
    """Standard targeting hints, subordinate to the game's own rules and fresh paint."""
    path=Path(__file__).with_name("targeted-move-hints.json")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def catalog():
    """Every move the game guide describes (power, accuracy, PP, type, shape, range), built by
    tools/build_source_data.py. Lowest precedence: source-verified and live-observed data win."""
    path=Path(__file__).with_name("pz-move-catalog.json")
    if not path.is_file():
        return {}
    fields=("name","type","category","power","accuracy","pp","shape","range","lineOfSight","cooldown",
            "implemented","certain")
    return {name:{field:entry[field] for field in fields if field in entry}
            for name,entry in json.loads(path.read_text(encoding="utf-8")).items()}


@lru_cache(maxsize=1)
def source_titles():
    return {((item['glyph'][0],item['glyph'][1]),item['glyph'][2]):item['name']
            for item in mechanics().values() if 'glyph' in item}


@lru_cache(maxsize=1)
def level_moves():
    """Guide levels annotate a real unlock. They cannot supply missing cards or PP."""
    path=Path(__file__).with_name("pz-learnsets.json")
    if not path.is_file():
        return {}
    return {species:{key(m['move']):m['level'] for m in row['moves'] if m['level'] is not None}
            for species,row in json.loads(path.read_bytes()).items()}


FRAIL={}     # kind: the largest part of its bar (of 60) that one attack of ours took, kept from fight to fight


DRAINS={"absorb","megadrain","gigadrain","drainingkiss","leechlife"}
# (who, move, kind or None): [hits, part of the bar they took]. None: every kind, before its types count. who is the partner's name,
# or "me" with our own kind. Kept in a file from run to run.
MATE_HITS={}
HITS_FILE=None


def remember_hits(path):
    """Read what our attacks took from opponents in earlier runs, and keep it there from now on."""
    global HITS_FILE
    if HITS_FILE==path:
        return
    HITS_FILE=path
    try:
        for who,move,kind,hits,lost in json.loads(path.read_text(encoding="utf-8")):
            if isinstance(hits,(int,float)) and isinstance(lost,(int,float)) and hits>0 and lost>0:
                MATE_HITS.setdefault((who,move,kind),[hits,lost])
    except (OSError,ValueError,TypeError):
        pass


def save_hits():
    if HITS_FILE is None:
        return
    try:
        fresh=HITS_FILE.with_suffix(".new")
        fresh.write_text(json.dumps([[*entry,*row] for entry,row in MATE_HITS.items()]),encoding="utf-8")
        fresh.replace(HITS_FILE)
    except OSError:
        pass


EXPECTED=()        # who an opponent without a name can only be, where a quest's bosses stand. fight() sets it


def own_strength():
    """What the Skills window told about our own moves this session, or {}."""
    return getattr(sys.modules.get('move_bar'),'STRENGTH',{})


def mate_strength(name,cards,kind,pp,factor):
    """What each attack of the partner does with this PP to this kind, its types counted. For any partner.

    On 2026-12-24 from 03:50 Parasect only scratched a Heracross, 5 a hit, though Leech Life takes three times that and heals.
    Best is what the game showed: on this kind, then on all. Without that for a card, the guide's power tells."""
    own=defender_types(re.sub(r"^Ally ","",name or "")) or ()
    guess={key(c.name):c.detail['power']*(1.5 if c.element in own else 1)*factor(c) for c in cards if c.detail.get('power')}
    return per_turn(name,cards,kind,pp,factor,guess)


def one_use(name,card,kind,factor):
    """Part of the bar one use takes from this kind, by what the game showed on it or on all others. None: too little seen."""
    for least,which,times in ((2,kind,1),(3,None,factor(card))):
        hit=MATE_HITS.get((name,key(card.name),which))
        if (which or least==3) and hit and hit[0]>=least:
            return hit[1]/hit[0]*times
    return None


def per_turn(name,cards,kind,pp,factor,guess):
    """Part of the bar each card takes in a turn with this PP. guess: what one use should do by its power and the types.

    What the game showed counts first. On 2026-12-31 the table put plain Attack before Mega Drain and Magical Leaf against
    Scyther and Gloom, though a turn of it took 9 to 11, and one of the others 12 to 14. A card nobody has measured is
    compared by its power, on the scale of those that were."""
    shown={key(c.name):part for c in cards if (part:=one_use(name,c,kind,factor)) is not None}
    rest={key(c.name) for c in cards}-shown.keys()
    if rest-guess.keys():
        return {}
    ratios=sorted(shown[move]/guess[move] for move in shown if shown[move] and guess.get(move))
    if rest and shown and not ratios:
        return {}
    scale=ratios[len(ratios)//2] if ratios else 1
    return {key(c.name):shown.get(key(c.name),guess.get(key(c.name),0)*scale)*max(1,(pp or 6)//max(1,c.cost or 6)) for c in cards}


@dataclass(frozen=True)
class Card:
    slot:int
    point:tuple
    name:str=""
    cost:int|None=None
    disabled:bool=False
    face:str=""
    visible_type:str|None=None

    @property
    def detail(self):
        name=key(self.name)
        guide=catalog().get(name,{})
        if name in mechanics():
            return {**guide,**mechanics()[name]}
        if name in targeted_hints():
            # Franchise-wide hints must not override Pokémon Z's own data.
            return {**targeted_hints()[name],**guide,'intent':'target_probe'}
        if name in STANDARD_STATUS and guide.get('implemented'):
            return {**guide,'intent':STANDARD_STATUS[name]}
        return dict(guide)

    @property
    def intent(self):
        return self.detail.get('intent','unverified')

    @property
    def element(self):
        return move_type(self.name,self.visible_type or self.detail.get('type'))


def card_messages(rows):
    grouped={}
    for x,y,text in rows:
        if not 687<=x<=948 or not 455<=y<=574:
            continue
        slot=(y>=518)*2+(x>=816)
        grouped.setdefault(slot,[]).extend(str(text).splitlines())
    return grouped


def visible_card(image,point):
    x,y=point
    patch=np.asarray(image)[y-16:y+28,x-45:x+48,:3]
    if patch.shape!=(44,93,3):
        return False
    light=patch.mean(axis=2)
    return bool((light>145).mean()>.45 and np.quantile(light,.88)-np.quantile(light,.20)>14)


def cooling_message(lines,card):
    return any((match:=CARD_COOLING.search(str(line).strip())) and
               key(match[1])==key(card.name) for line in lines)


def parse_card(i,point,rows,face=""):
    label=" ".join(rows)
    costs={int(value) for value in (PP.findall(label) or SUFFIX_PP.findall(label))}
    # Clock artwork and cooldown labels can survive the turn boundary. Only
    # the game's response to our own selection can lock a move for this turn.
    disabled=False
    names=[]
    types=set()
    for line in rows:
        name=SUFFIX_PP.sub("",PP.sub("",line)).strip(" :–-.~")
        type_label=re.sub(r"^type\s*:\s*","",name,flags=re.I).casefold()
        if type_label in ELEMENT_NAMES or type_label=="???":
            types.add(type_label.capitalize())
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{1,38}",name) and name.casefold() not in NON_NAME:
            names.append(name)
    matches={key(row):row for row in names if key(row) in mechanics() or key(row) in catalog()}
    if len(matches)>1 or len(costs)>1:
        return Card(i,point,disabled=True,face=face)
    name=next(iter(matches.values()),names[0] if names else "")
    # Psychic is both a type badge and a move. A title with its own PP
    # disambiguates the name when a bitmap isn't available.
    if not name and any((PP.search(line) or SUFFIX_PP.search(line)) and
                        key(SUFFIX_PP.sub("",PP.sub("",line)))=="psychic" for line in rows):
        name="Psychic"
    visible_type=next(iter(types)) if len(types)==1 else "???" if types else None
    return Card(i,point,name,next(iter(costs),None),disabled,face if not name else "",visible_type)


def ink_signature(ink):
    rows, cols = np.nonzero(ink)
    if not len(rows):
        return None
    mask = ink[rows.min():rows.max()+1, cols.min():cols.max()+1]
    return mask.shape, sha256(np.packbits(mask).tobytes()).hexdigest()[:16]


def glyph_key(patch, darkness):
    return ink_signature(patch.max(axis=2) < darkness)


def read_card(i,point,rows,pixels,face="",*,partner=False):
    card = parse_card(i,point,rows,face)
    if pixels is None:
        return card
    x,y=point
    wide=glyph_key(pixels[y-12:y,x-50:x+44,:3],125)
    narrow=glyph_key(pixels[y-11:y+1,x-38:x+38,:3],125)
    bitmap=(source_titles().get(wide) or TITLE_GLYPHS.get(wide) or
            TITLE_GLYPHS.get(narrow) or source_titles().get(narrow))
    if not bitmap:
        bitmap=decode_title(pixels,point)
    balance=PP_GLYPHS.get(glyph_key(pixels[y+5:y+20,x-13:x+23,:3],130))
    shifted=PP_GLYPHS.get(glyph_key(pixels[y+3:y+16,x-10:x+23,:3],130)) if partner else None
    if balance is not None and shifted is not None and balance!=shifted:
        return Card(i,point,disabled=True,face=face)
    cost_bitmap=balance if balance is not None else shifted
    if (card.name and bitmap and key(card.name)!=key(bitmap) or
            card.cost is not None and cost_bitmap is not None and card.cost!=cost_bitmap):
        return Card(i,point,disabled=True,face=face)
    name=card.name or bitmap or ""
    cost=card.cost if card.cost is not None else cost_bitmap
    disabled=card.disabled
    badge=pixels[y+(4 if partner else 6):y+14,x-53:x-13,:3]
    badge_type=TYPE_GLYPHS.get(ink_signature(badge.min(axis=2)>=242))
    visible_type=card.visible_type or badge_type
    if card.visible_type and badge_type and card.visible_type!=badge_type:
        visible_type="???"
    return Card(i,point,name,cost,disabled,face if not name else "",visible_type)


def keep_unread(cards, picture, record):
    """A move card whose name cannot be read is never used. Say so, and keep its picture (no other part of the screen)."""
    unread=[card for card in cards if not card.name and not card.disabled]
    if not unread:
        return
    folder=os.environ.get("PZ_RUN_DIRECTORY")
    for card in unread:
        if picture is None:                       # the partner's own panel
            record("move card not readable",slot=card.slot+1,picture=None)
            continue
        x,y=card.point
        patch=np.ascontiguousarray(np.asarray(picture)[max(0,y-20):y+32,max(0,x-62):x+63,:3])
        name=f"slot{card.slot+1}-{sha256(patch.tobytes()).hexdigest()[:10]}.png"
        try:
            if folder:
                place=Path(folder)/"unread-cards"
                place.mkdir(exist_ok=True)
                if not (place/name).exists() and len(list(place.iterdir()))<12:
                    from PIL import Image
                    Image.fromarray(patch.astype(np.uint8)).save(place/name)
        except OSError:
            pass
        record("move card not readable",slot=card.slot+1,picture=name)


def loadout(image):
    grouped=card_messages(image.info.get("hud",{}).get("moveLabels",()))
    pixels = np.asarray(image)
    cards = []
    for i, (x, y) in enumerate(SLOTS):
        rows = grouped.get(i, [])
        card=read_card(i,(x,y),rows,pixels)
        # A pale badge (notably Charm) can fail the contrast heuristic
        # even when both the complete title and cost are readable.
        if rows or (card.name and card.cost is not None) or visible_card(pixels,(x,y)):
            cards.append(card)
    return cards


def partner_loadout(panel):
    if not panel:
        return []
    labels,pixels=panel
    grouped={}
    for x,y,text in labels:
        if 0<=x<258 and 64<=y<192:
            slot=(y>=128)*2+(x>=129)
            grouped.setdefault(slot,[]).extend(str(text).splitlines())
    if pixels and len(pixels)==258*192*4:
        panel_rgb=np.frombuffer(pixels,dtype=np.uint8).reshape(192,258,4)[:,:,:3]
    else:
        panel_rgb=None
    cards=[]
    for i,point in enumerate(PARTNER_SLOTS):
        rows=grouped.get(i,[])
        face=""
        if panel_rgb is not None:
            x,y=point
            patch=panel_rgb[y-15:y+20,x-45:x+45]
            light=patch.mean(axis=2)
            if (light>145).mean()>.42 and np.quantile(light,.90)-np.quantile(light,.10)>14:
                face=sha256((light[:14]<125).tobytes()).hexdigest()[:16]
        card=read_card(i,point,rows,panel_rgb,face,partner=True)
        if rows or face or (card.name and card.cost is not None):
            cards.append(card)
    return cards


class PartnerBalance:
    """Correct the partner panel until it shows this turn's PP and movement.

    The game redraws that panel after the partner's first action, not when its
    turn starts. Until then it shows what was left over from its last turn.
    PP is full at the start of every turn. The painted tiles give movement.
    """
    FULL=6

    def __init__(self):
        self.reset()

    def reset(self):
        self.waiting=False
        self.leftover=None
        self.shown_as={}

    def begin_turn(self):
        self.waiting=True
        self.leftover=None
        self.shown_as={}

    def steps(self,shown,painted):
        """Steps the partner really has. painted() gives how far the painted tiles reach.

        The panel shows one more than Parasect has at the start of his turn: 264 of 270 walks in the logs of
        2026-12-23 cost one more than their length, and none was four tiles long.
        """
        if shown in self.shown_as:
            return self.shown_as[shown]
        reach=painted()
        if not reach:
            return shown
        self.shown_as[shown]=min(shown,reach)
        return self.shown_as[shown]

    def correct(self,data):
        if not self.waiting or data.get('pp') is None:
            return data
        shown=data['pp'],data.get('mp')
        if self.leftover is None:
            self.leftover=shown
        # Parasect can end a turn with all his PP, after a walk alone. On 2026-12-23 at 23:21:07 the panel still said 6 PP and
        # 1 step from the turn before, and three turns in a row passed without the walk that the painted tiles offered.
        if shown!=self.leftover or shown[0]>=self.FULL and (shown[1] or 0)>=3:
            self.waiting=False
            return data
        fresh=dict(data,pp=self.FULL)
        fresh.pop('mp',None)
        return fresh


PARTNER_BALANCE=PartnerBalance()


def partner_hud(panel):
    return PARTNER_BALANCE.correct(read_partner_hud(panel))


def read_partner_hud(panel):
    """Read only the partner panel's own indicators, whose positions are in the game skin."""
    if not panel:
        return {}
    labels,pixels=panel
    data={}
    if pixels and len(pixels)==258*192*4:
        image=np.frombuffer(pixels,dtype=np.uint8).reshape(192,258,4)[:,:,:3]
    else:
        image=None
    for name,x,y in (('pp',181,28),('mp',227,45)):
        text={int(value.strip()) for left,top,value in labels
              if abs(left-x)<=2 and abs(top-y)<=2 and re.fullmatch(r'[0-9]{1,2}',value.strip())}
        if len(text)==1:
            data[name]=text.pop()
        elif not text and image is not None:
            ink=image[y:y+13,x+3:x+15].max(axis=2)<90
            seen=set()
            for start in range(6):
                rows=ink[start:start+8]
                columns=np.flatnonzero(rows.any(axis=0))
                if not len(columns):
                    continue
                exact=';'.join(''.join('1' if pixel else '0' for pixel in row)
                               for row in rows[:,columns[0]:columns[-1]+1])
                if exact in ORB_GLYPHS:
                    seen.add(ORB_GLYPHS[exact])
            if len(seen)==1:
                data[name]=seen.pop()
    names={value.strip() for x,y,value in labels if 8<=x<=12 and 4<=y<=8
           and re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{1,38}",value.strip())}
    if len(names)==1:
        name=names.pop()
        if name.casefold()!='name':
            data['name']=name
    return data


def damage_card(card):
    if card.intent=="attack":
        return True
    return (card.intent in {"target_probe","unverified","target_area"}
            and card.detail.get("power",0)>0 and card.detail.get("category")!="Status")


# Some franchise single-target hints have a different area or special
# activation in the Pokémon Z guide. Never extend them to team play.
SPECIAL_TARGETS={"eggbomb","fireblast","vinewhip","flameburst","focuspunch","suckerpunch",
                 "highjumpkick","jumpkick","gigaimpact","snore","dreameater","rollout"}


def guided_attack(card):
    """Additional aimed moves that can be tried under the live target checks."""
    detail=card.detail
    if (card.intent not in {"target_probe","unverified"} or not detail.get("implemented")
            or detail.get("category") not in {"Physical","Special"} or detail.get("power",0)<=0
            or detail.get("solo_probe") or key(card.name) in SPECIAL_TARGETS):
        return False
    shape=(detail.get("shape") or "").casefold()
    if shape in {"line","projectile","diamond"}:
        return (key(card.name) in targeted_hints() or
                (detail.get("range",0)>0 and (detail.get("certain") or key(card.name)=="bubble")))
    return not shape and key(card.name) in targeted_hints()


def untested_attack(card):
    """A damaging move the guide describes but nobody has used here yet. Better than an unused turn."""
    detail=card.detail
    return bool(detail.get("implemented") and detail.get("category") in {"Physical","Special"}
                and card.intent in {"unverified","target_probe","target_area"}
                and not (detail.get("shape") or "").casefold().startswith("self")
                and key(card.name) not in {"counter","mirrorcoat","metalburst"})


def can_select(card,solo,room=False):
    """The card must actually be equipped and identified. Never infer a slot from level."""
    if (card.disabled or not card.name or not index().resolve(card.name)
            or card.cost is None or (card.detail.get("solo_probe") and not solo)):
        return False
    if card.intent in {"attack","enemy_status"} or guided_attack(card):
        return True
    return bool(solo and card.intent in {"target_area","target_probe"} and damage_card(card)
                or room and untested_attack(card))


# Ranged moves that hit nobody but the opponent aimed at, seen in many fights with both of ours on the field.
SINGLE_TARGET = {"absorb", "megadrain", "gigadrain", "leechseed", "leechlife", "magicalleaf"}


def aim_shape(card):
    """Use the local move definition before guide hints for friendly-fire checks."""
    mid=index().resolve(card.name)
    shape=str(index().fact(mid,"shape") or card.detail.get("shape") or "").strip().casefold()
    if shape in {"","normal"} and mid in SINGLE_TARGET:
        return "single"
    reach=projected_offsets(mid) if mid and shape in {"","normal","line","projectile"} else ()
    if reach and max(abs(u)+abs(v) for u,v in reach)==1:
        return "single"                       # a move for the next tile has no room to hit anyone else
    # Assume that an attack of unknown size spreads.
    return shape or ("diamond" if untested_attack(card) and not guided_attack(card) else "")


def location_safe(card,friends,expected):
    """Mirror the input guard before arming and again on the painted board."""
    if len(friends)>=expected:
        return True
    from combat_runtime import focused_attack
    return focused_attack(index().resolve(card.name),aim_shape(card))


@lru_cache(maxsize=256)
def projected_offsets(mid):
    """Predict geometry for positioning only. Never use it as cast evidence."""
    if mid in VERIFIED_ATTACK_OFFSETS:
        return VERIFIED_ATTACK_OFFSETS[mid]
    guide=catalog().get(mid,{})
    facts=index().definitions.get(mid,{}).get("fields",{})
    if any(facts.get(k,{}).get("state")=="disputed" for k in ("shape","range")):
        return frozenset()
    reach=index().fact(mid,"range")
    if reach is None and guide.get("certain") and guide.get("implemented"):
        reach=guide.get("range")
    shape=str(index().fact(mid,"shape") or guide.get("shape") or "").casefold()
    if not isinstance(reach,int) or not 1<=reach<=7 or shape not in {"line","diamond","projectile"}:
        return frozenset()
    return frozenset((u,v) for u in range(-reach,reach+1) for v in range(-reach,reach+1)
                     if 0<abs(u)+abs(v)<=reach and (shape=="diamond" or not u*v))


def cast_lines(old,new,expected,*,ally=False,caster=None):
    for text in changed_lines(old,new):
        match=CAST.search(text)
        if not match or expected and key(expected)!=key(match[1]):
            continue
        prefix=text[:match.start()].strip()
        partner=re.match(r'^(?:ally\b|little rattie\b)',prefix,re.I) is not None
        if caster and ally:
            # Some native labels omit the "Ally" prefix shown in the battle log.
            clean=lambda value:key(re.sub(r"^ally\s+","",value.strip(),flags=re.I))
            owned=not re.match(r'^(wild|boss)\b',prefix,re.I) and clean(prefix)==clean(caster)
        else:
            owned=key(prefix)==key(caster) if caster else partner==ally and (partner or not OPPONENT.match(text))
        if owned:
            yield match[1].strip()


def boost_receipt(lines,expected,*,ally=False,caster=None):
    """Only a new, matching caster's own increase confirms a boost."""
    owner=None
    for line in lines:
        match=CAST.search(line)
        if match:
            owner=None
            if next(cast_lines([], [line],expected,ally=ally,caster=caster),None):
                owner=key(line[:match.start()])
        elif owner and BOOST_EFFECT.search(line):
            recipient=re.match(r"^\s*(.+)['’]s\s+",line,re.I)
            if (recipient and key(recipient[1])==owner) or (owner=="you" and re.match(r"^Your\s",line,re.I)):
                return line
    return None


def sleep_receipt(lines,expected,caster=None):
    """Require the same named player to cast and to put an enemy to sleep."""
    if key(expected)!='sing':
        return None
    for cast,effect in zip(lines,lines[1:]):
        actor=re.fullmatch(r"(.+?) used Sing[!.]?",cast.strip(),re.I)
        if not actor:
            continue
        who=actor[1]
        if (caster and key(caster)!=key(who)) or (not caster and OPPONENT.match(who)):
            continue
        if re.fullmatch(re.escape(who)+r" puts (?:Wild|Boss) .+ to Sleep[!.]?",effect.strip(),re.I):
            return effect
    return None


def observed_partner_name(old,new,expected):
    names=set()
    for line in changed_lines(old,new):
        match=CAST.search(line)
        if match and not OPPONENT.match(line) and key(match[1])==key(expected):
            prefix=line[:match.start()].strip()
            if prefix and prefix[-1].isalnum():
                names.add(prefix)
    return names.pop() if len(names)==1 else None


def receipts(before,after,old,new,expected,*,ally=False,caster=None):
    lines=changed_lines(old,new)
    eligible=list(cast_lines(old,new,expected,ally=ally,caster=caster))
    fell=len(after)<len(before) and any(re.search(r"defeated (wild|boss)|(?:wild|boss).*fainted",line,re.I) for line in lines)
    damaged=len(after)==len(before) and sum(after)<sum(before)
    return eligible[-1] if eligible and (fell or damaged) else None


def turn_pp(pp,fallback):
    return pp if pp is not None else fallback


def distance(one,two):
    return abs(one[0]-two[0])+abs(one[1]-two[1])


def risks_ally(shape, target, caster, allies, expected):
    if target in allies:
        return True
    if shape not in {'area of attack','cube','diamond','swipe','line','self/line','self/cube'}:
        return False
    if len(allies)<expected:
        return True
    if not allies:
        return False
    if shape in {'line','self/line'}:
        if caster is None:
            return True
        # Project from the caster, not the target. The previous dot product
        # was negative for every friendly tile between the two.
        u,v=target[0]-caster[0],target[1]-caster[1]
        for x,y in allies:
            du,dv=x-caster[0],y-caster[1]
            if du*v==dv*u and 0 < du*u+dv*v < u*u+v*v:
                return True
        return False
    radius=2 if shape in {'cube','diamond','self/cube'} else 1
    return any(distance(tile,target)<=radius for tile in allies)


def caster_from_highlight(move,marked):
    """Recover a unique caster tile from a verified move shape in the current arena."""
    name=key(move)
    if name not in COMPLETE_ATTACK_SHAPES or len(marked)<3:
        return None
    expected=VERIFIED_ATTACK_OFFSETS[name]
    possible=None
    for u,v in marked:
        centers={(u-du,v-dv) for du,dv in expected}
        possible=centers if possible is None else possible&centers
    return next(iter(possible)) if len(possible)==1 else None


def finish_sample(start,interval):
    """Bound capture frequency without adding the full interval after a slow read."""
    remaining=interval-(time.perf_counter()-start)
    if remaining>0:
        time.sleep(remaining)


def await_footprint(phase,origin,aim,limit,*,reject=None):
    deadline=time.monotonic()+limit
    while True:
        sample=time.perf_counter()
        frame=phase.capture()
        if not phase.own(frame):
            return frame,None
        tiles=phase.footprint(frame,origin)
        if bool(tiles['aim'])==aim or time.monotonic()>=deadline or (reject and reject(frame)):
            return frame,tiles
        finish_sample(sample,.025)


def steps_to(posts,start,movement,cover,mp):
    """{tile: steps to the nearest post around what stands in the way}, or {} when no way is known.

    On 2026-12-23 at 07:50 Parasect stopped in front of a rock with two steps left. The straight distance grew on both
    sides of it, although the way around was open. The painted tiles tell what is shut: a tile beside one we can reach
    with a step to spare is painted too, unless something stands on it."""
    around=((1,0),(-1,0),(0,1),(0,-1))
    painted={(e['u'],e['v']) for e in movement}|{start}
    spent,queue={start:0},[start]
    for tile in queue:
        for du,dv in around:
            near=tile[0]+du,tile[1]+dv
            if near in painted and near not in spent:
                spent[near]=spent[tile]+1
                queue.append(near)
    shut=set(cover)
    if mp is not None and len(painted)>1:
        shut|={(x+du,y+dv) for (x,y),n in spent.items() if n<mp for du,dv in around if (x+du,y+dv) not in painted}
    limit=max((distance(start,post) for post in posts),default=0)+6
    steps={post:0 for post in posts if post not in shut}
    queue=list(steps)
    for tile in queue:
        for du,dv in around:
            near=tile[0]+du,tile[1]+dv
            if near not in steps and near not in shut and distance(start,near)<=limit:
                steps[near]=steps[tile]+1
                queue.append(near)
    return steps if start in steps else {}


class AdaptiveTurn:
    def __init__(self):
        self.signature=()
        self.turn=None
        self.failed=set()
        self.seen_paint={}           # slot: (turn, steps left, opponents, painted tiles) when the card was last open
        self.last_used=None          # our last move, the only one that works after an opponent's Encore
        self.encore_heard=None       # own turn in which the text named an opponent's Encore. It doesn't say whom it hit
        self.encored=None            # (that move, own turn in which another one was first refused)
        self.shielding=set()         # opponents no click reaches. They are no targets now, but still stand in the way of a shot
        self.dead=set()              # tiles where a click did nothing, for as long as an opponent is seen on them
        self.refused=Counter()       # (tile, steps left) of targets that were gone when the click was due
        self.unavailable_turn={}
        self.learned={}
        self.shapes={}
        self.resisted=set()
        self.type_effects={}
        self.hits_by_kind=Counter()
        self.misses_by_kind=Counter()
        self.last_cast=None
        self.blocked=set()
        self.selected=None
        self.last_selected=None
        self.end_cancel_sent=False
        self.end_retry_pp=set()
        self.empty_rechecks=set()
        self.unsettled_checks={}
        self.fired_at_crown=None
        self.dusted=set()         # our turns with a status move for one under a crown
        self.sleep_block=None
        self.held_by=ASLEEP
        self.frozen=None,0          # (turn, how many cards the game refused in it for that)
        self.cancel_attempts=0
        self.end_reason=""
        self.support_turn=None
        self.heals=[]                          # our health before each heal of heal_up, in this fight
        self.personal_turn=0
        self.kept_back=set()           # own turns spent out of a strong opponent's reach
        self.locked_until={}
        self.forced=None               # (move, own turn it was last seen in, own turn the game said so): the only one allowed
        self.forced_log=None           # lines from before the first look may belong to another fight
        self.personal_turn_id=None
        self.support_ready={}
        self.reported_slots=None
        self.predictions={}
        self.partner_tile=None
        self.wounds={}
        self.dealt=Counter()      # (kind, bar): what Parasect took from it since Roselia fainted
        self.alone_since=None     # Parasect's first own turn without her
        self.health_turn=None
        self.last_health=None
        self.last_volley_loss=0
        self.raining=False
        self.equipped=[]
        self.bait_attempts=0
        self.bait_position=None
        self.enemy_closed_gap=False
        self.distance_damaged_while_holding=0
        self.retreated_turn=None
        self.support_cause=None
        self.flank_turn=None
        self.pending_seed=None
        self.seeded_turn=None
        self.poison_turn=None
        self.poisoned=Counter()      # how many of each kind have our poison now
        self.poison_log=None         # the battle log as last read for that
        self.seed_heard=None         # own turn in which one of ours used Leech Seed
        self.sapped=Counter()        # kind: how many of them carry Leech Seed, by what the game writes
        self.toxic_open=None         # (kind, own turn) of a Toxic whose answer is not in yet
        self.poison_targets=set()
        self.softer_turn=None        # the game turn in which we already stepped to one that does not resist us
        self.unseen=None
        self.ranged_now=False
        self.skipped=set()
        self.missing=None
        self.weakened=set()
        self.pp_ceiling=None
        self.pp_ceiling_until=0
        self.selection_owner=None
        self.manual_turn=None
        self.pending_aim=None
        self.pending_cast_receipt=None
        self.stalled_passes=0
        self.under_crown={}         # (turn, steps left): how often no click could reach anybody because of a crown
        self.last_pass_turn=None
        self.traced_turn=None
        self.failed_probe=None
        self.failed_flank_refresh=None
        self.unpainted_probes=Counter()
        self.dead_selects=0
        self.self_hurt=None      # Turn and health left after hurting ourselves in confusion.
        self.turn_started=None
        self.partner_probe_turn=None

    def trace_stall(self,frame,phase,reason,**details):
        """Keep at most two board-only captures per actor in this trainer's profile."""
        if self.traced_turn==self.turn or not phase.own(frame):
            return
        self.traced_turn=self.turn
        directory=os.environ.get('PZ_RUN_DIRECTORY')
        if os.getenv("PZ_SAVE_STALL_FRAMES")=="1" and directory and frame.size==(960,608):
            actor='partner' if getattr(phase,'actor',None)=='ally' else 'player'
            paths=[Path(directory)/f'combat-stall-{actor}-{i}.png' for i in (1,2)]
            temp=None
            try:
                path=min(paths,key=lambda file:file.stat().st_mtime_ns if file.exists() else 0)
                board=frame.crop((70,32,812,370))
                board.info.clear()
                with NamedTemporaryFile(dir=directory,delete=False) as stream:
                    temp=Path(stream.name)
                    board.save(stream,format='PNG')
                temp.replace(path)
                details['board']=path.name
            except OSError:
                if temp is not None:
                    temp.unlink(missing_ok=True)
        phase.record('combat stall evidence',turn=self.turn,reason=reason,**details)

    def out_of_reach(self,turn,mp,visible):
        """Cards already opened from this tile whose painted tiles held none of the same opponents."""
        now=frozenset(tile for tile in visible if tile!=(0,0))
        return {slot for slot,(when,left,foes,paint) in self.seen_paint.items()
                if mp is not None and (when,left,foes)==(turn,mp,now) and paint and not paint&now}

    def blocked_pass(self,frame,phase,targets):
        """Reacquire the arena after two turns where known attacks could not lock a visible target."""
        if self.last_pass_turn==self.turn or not phase.own(frame):
            return False
        self.last_pass_turn=self.turn
        pp=self.available_pp(frame,phase)
        if (self.end_reason!=NO_HIGHLIGHTED_TARGET or not targets or self.failed_probe is None
                or pp is None or self.pp_ceiling is not None):
            self.stalled_passes=0
            return False
        self.stalled_passes+=1
        if self.stalled_passes<2:
            return False
        self.stalled_passes=0
        self.trace_stall(frame,phase,self.end_reason,pp=pp,mp=phase.mp(frame),
                         visible=sorted(targets),probe=self.failed_probe)
        return True

    def still_frozen(self,frame,phase,turn,identity,replies):
        """None: nothing about it in the answer. False: try another card. True: enough, end the turn.

        The six clicks of 2026-12-29 at 10:02:37 took two seconds each, waiting for paint that never came."""
        if not any(frozen_answer(line,getattr(phase,"actor","me")) for line in replies):
            return None
        tries=self.frozen=(turn,(self.frozen[1] if self.frozen[0]==turn else 0)+1)
        phase.record("card refused, frozen",turn=turn,tries=tries[1])
        self.dead_selects=0
        self.selected=self.last_selected=self.pending_aim=None
        return tries[1]>=FROZEN_TRIES and self.sleep_denied(frame,phase,turn,identity,phase.log(frame),FROZEN)

    def sleep_denied(self,frame,phase,turn,identity,log,reason=ASLEEP):
        if identity is None or not phase.own(frame) or phase.subject(frame)!=identity:
            return False
        self.sleep_block=(turn,identity,list(log))
        self.end_reason=self.held_by=reason
        self.selected=self.last_selected=self.pending_aim=None
        phase.record("attack blocked by sleep" if reason==ASLEEP else "attack blocked, frozen",turn=turn)
        return True

    def sleeping(self,frame,phase,turn):
        if not self.sleep_block:
            return False
        old,owner,log=self.sleep_block
        if (old!=turn or phase.subject(frame)!=owner or
                any(re.search(r"\b(?:woke up|thawed out)\b",line,re.I) for line in changed_lines(log,phase.log(frame)))):
            self.sleep_block=None
            return False
        return True

    def available_pp(self,frame,phase):
        shown=phase.pp(frame)
        if self.pp_ceiling is None or time.monotonic()>=self.pp_ceiling_until:
            return shown
        return self.pp_ceiling if shown is None else min(shown,self.pp_ceiling)

    def remember_pp_spend(self,balance,cost):
        PARTNER_BALANCE.waiting=False      # an accepted move also redraws the partner's panel
        if balance is not None and cost is not None:
            self.pp_ceiling=max(0,balance-cost)
            self.pp_ceiling_until=time.monotonic()+1

    def check_delayed_seed(self,frame,enemy_hp,record):
        if self.pending_seed is None:
            return
        original,before,actor,caster,slot,tile,started=self.pending_seed
        lines=frame.info.get('hud',{}).get('log',[])
        if time.monotonic()-started>45 or len(before)!=len(enemy_hp):
            self.pending_seed=None
            return
        delta=changed_lines(original,lines)
        if any(key(match[1])=='leechseed' for line in delta if (match:=CAST.search(line))):
            self.pending_seed=None
            return
        effect=next((line for line in delta if SAP_EFFECT.match(line)),None)
        if effect and sum(enemy_hp)<sum(before):
            self.pending_seed=None
            record('confirmed delayed seed effect',actor=actor,move='Leech Seed',slot=slot,
                   caster=caster,tile=tile,effect=effect,before=before,after=enemy_hp)

    def reject_unaffordable(self,card,turn,phase):
        self.unavailable_turn[card.slot]=turn
        if card.cost is not None:
            available=max(0,card.cost-1)
            self.pp_ceiling=available if self.pp_ceiling is None else min(available,self.pp_ceiling)
            self.pp_ceiling_until=float("inf")
        phase.record('game rejected the move for insufficient PP',slot=card.slot+1,move=card.name)

    def status_on_selection(self,frame,phase,card,prior,turn,pp):
        """Recognize a status receipt that arrives before a target click."""
        if card.intent!='enemy_status':
            return False
        ally=getattr(phase,'actor',None)=='ally'
        caster=getattr(phase,'caster',lambda _:None)(frame)
        if ally and not caster:
            return False
        updated=phase.log(frame)
        if not next(cast_lines(prior,updated,card.name,ally=ally,caster=caster),None):
            return False
        self.unavailable_turn[card.slot]=turn
        self.remember_pp_spend(pp,card.cost)
        lines=changed_lines(prior,updated)
        enemy=next((line for line in lines if re.match(r'^(Wild|Boss)\s',line,re.I) and STATUS_EFFECT.search(line)),None)
        enemy=enemy or sleep_receipt(lines,card.name,caster)
        event='confirmed hostile status move' if enemy else 'status cast awaiting an effect'
        phase.record(event,slot=card.slot+1,move=card.name,caster=caster,effect=enemy)
        return True

    def check_adjacent_effect(self,frame,phase,card,prior,turn,pp,before):
        if before is None:
            return False
        ally=getattr(phase,'actor',None)=='ally'
        caster=getattr(phase,'caster',lambda _:None)(frame)
        if ally and not caster:
            return False
        log=phase.log(frame)
        if not next(cast_lines(prior,log,card.name,ally=ally,caster=caster),None):
            return False
        after=phase.reds(frame)
        actual=receipts(before,after,prior,log,card.name,ally=ally,caster=caster)
        self.unavailable_turn[card.slot]=turn
        self.remember_pp_spend(pp,card.cost)
        phase.record("confirmed equipped move" if actual else "adjacent attack without damage evidence",
                     slot=card.slot+1,move=card.name,caster=caster,before=before,after=after)
        return True

    def clear_selection(self, phase, origin, cancel):
        self.pending_aim=None
        if self.cancel_attempts>=3:
            self.end_reason = "waiting for the game's targeting overlay to clear"
            return None, None
        if self.cancel_attempts==2:
            # A delayed close can arrive after either input. Recheck actor, card
            # and overlay before the last native cancellation, then yield.
            if not getattr(phase,'cancel_card',None):
                self.end_reason="waiting for the game's targeting overlay to clear"
                return None,None
            frame=phase.capture()
            if not phase.own(frame):
                self.end_reason="turn handed off while cancelling the card"
                return None,None
            tiles=phase.footprint(frame,origin)
            if not tiles['aim']:
                self.selected=None
                self.cancel_attempts=0
                return frame,tiles
            subject=getattr(phase,'subject',lambda _:None)(frame)
            cards=getattr(phase,'read_cards',loadout)(frame)
            if self.selection_owner is None or subject!=self.selection_owner or self.selected not in cards:
                self.selected=self.last_selected=None
                self.end_reason=MANUAL_AIM
                return None,None
        alternate = getattr(phase,"select_card",None)
        if self.cancel_attempts==1 and alternate is not None:
            alternate(self.selected)
        else:
            cancel(self.selected)
        frame, tiles = await_footprint(phase, origin, False, .55)
        if tiles is None:
            self.end_reason = "turn handed off while cancelling the card"
        elif not tiles['aim']:
            self.selected = None
            self.last_selected = None
            self.cancel_attempts = 0
        else:
            self.cancel_attempts += 1
            self.end_reason = "selected card overlay remained active"
            phase.record('waiting for the selected card to close', move=self.selected.name or None,
                         attempt=self.cancel_attempts)
            if self.cancel_attempts>=3:
                self.trace_stall(frame,phase,self.end_reason,slot=self.selected.slot+1,
                                 aim=sorted((p['u'],p['v']) for p in tiles['aim']))
        return frame, tiles

    def ready_to_end(self, frame, phase):
        if self.end_reason==MANUAL_AIM or not phase.own(frame):
            return False
        if self.end_reason in (ASLEEP,FROZEN) and not self.sleeping(frame,phase,self.turn):
            self.failed.clear()
            return False
        if not phase.footprint(frame, grid_origin(CASTER))["aim"]:
            return True
        if self.selection_owner is not None and getattr(phase,'subject',lambda _:None)(frame)!=self.selection_owner:
            return False
        cancel = getattr(phase, "cancel_card", None)
        if self.last_selected is not None and cancel is not None and not self.end_cancel_sent and self.cancel_attempts<2:
            self.end_cancel_sent = True
            cancel(self.last_selected)
            phase.record("turn end deferred while targeting closes", move=self.last_selected.name or None)
        return False

    def reposition(self,frame,phase,sight,position=(0,0),arena=None):
        if not phase.own(frame):
            return False
        tiles=phase.footprint(frame,grid_origin(CASTER))
        mp=phase.mp(frame)
        if tiles['aim'] or mp==0:
            return False
        reachable={(tile['u'],tile['v']):(tile['x'],tile['y']) for tile in tiles['movement']
                   if mp is None or abs(tile['u'])+abs(tile['v'])<=mp}
        if not reachable:
            return False
        points={**reachable,(0,0):grid_origin(CASTER)}
        covered=covered_sides(frame,points,ground_colors(frame,list(reachable.values())[:4]),ignore={(0,0)})
        step=sight.leave_cover(covered)
        reason='left cover'
        if step is None and sight.remaining:
            clearest=min(covered[tile] for tile in reachable)
            clear={tile:point for tile,point in reachable.items() if covered[tile]==clearest}
            step=sight.choose(clear,position,arena) or sight.choose(reachable,position,arena)
            reason='searched for the opponent'
        if step is None:
            return False
        after,moved=phase.step(frame,reachable[step],mp)
        phase.record('two-turn sight recovery',reason=reason,coveredBefore=covered[0,0],coveredAfter=covered[step],tile=step,beforeMP=mp,afterMP=after,confirmed=moved)
        if moved:
            self.wounds.clear()
        if moved and arena is None:
            if mp is not None and after is not None and mp-after==distance((0,0),step):
                sight.moved_relative(step)
            else:
                # A partial move changes the camera without verifying its
                # full displacement. Do not project an old enemy's tile.
                sight.last_seen=()
        return True

    def open_ranged_move(self,frame,phase,tiles,visible,cards,direct_shapes):
        """No direct attack opens this turn: stand where a longer move has a clear line instead of walking behind a friend.

        Sets ranged_now when such a move already reaches from here.
        """
        self.ranged_now=False
        mp=phase.mp(frame)
        longer=[self.known_offsets(card) or {(u,v) for u in range(-reach,reach+1) for v in range(-reach,reach+1)
                                             if 0<abs(u)+abs(v)<=reach}
                for card in cards if not damage_card(card) and (reach:=MAX_KNOWN_RANGE.get(key(card.name)))]
        if not longer:
            return False
        cover=set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',()))
        def opens(tile,shapes):
            return any((foe[0]-tile[0],foe[1]-tile[1]) in shape and clear_shot(tile,foe,cover-{(0,0)})
                       for shape in shapes for foe in visible)
        steps=[(entry['u'],entry['v']) for entry in tiles['movement'] if not entry.get('covered')
               and (mp is None or abs(entry['u'])+abs(entry['v'])<=mp) and (entry['u'],entry['v']) not in self.blocked]
        if any(opens(tile,direct_shapes) for tile in steps) or self.opens_under_a_crown(frame,phase,tiles,visible,direct_shapes,mp):
            return False                      # a direct attack is one walk away
        if opens((0,0),longer):
            self.ranged_now=True
            return False
        reachable=[entry for entry in tiles['movement'] if (entry['u'],entry['v']) in steps
                   and opens((entry['u'],entry['v']),longer)]
        return bool(reachable) and self.walk_to_range(frame,phase,dict(tiles,movement=reachable),visible,longer)

    def opens_under_a_crown(self,frame,phase,tiles,visible,shapes,mp):
        """Tiles under a crown from which one of these attacks has a clear line to somebody.

        Nobody used to walk there to attack. On 2026-12-31 at 18:28:17 those were the only tiles for Leech Life, a seed went out
        instead, and 3 PP were left over. In the log of that day all 47 turns that began under a crown with somebody in range had
        their attack, Parasect's 32 and Roselia's 15."""
        cover=(set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',())))-{(0,0)}
        under={(t['u'],t['v']) for t in tiles['movement'] if t.get('covered') and (mp is None or abs(t['u'])+abs(t['v'])<=mp)}
        look=getattr(phase,'hidden_steps',None)
        if look and mp:
            under|=set(look(frame,tiles,mp) or ())
        return {tile for tile in under-self.blocked-cover
                if any((foe[0]-tile[0],foe[1]-tile[1]) in shape and clear_shot(tile,foe,cover) for shape in shapes for foe in visible)}

    def next_turn_reach(self,phase,tiles,visible):
        """(the shapes of the partner's attacks, whether one of them already reaches somebody from its tile).

        With its points spent it used to walk right up to somebody: on 2026-12-26 at 20:39:43 Parasect took a step and four
        seconds to stand beside a Wartortle that Leech Life reached from where it was."""
        here=self.partner_tile
        shapes=[shape for card in self.equipped if damage_card(card) and (shape:=self.approach_offsets(card))]
        cover=(set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',())))-{here}
        return shapes,any((foe[0]-here[0],foe[1]-here[1]) in shape and clear_shot(here,foe,cover)
                          for shape in shapes for foe in visible)

    def walk_to_range(self,frame,phase,tiles,visible,shapes,*,actor_tile=(0,0),minimum_gap=1,attack=False):
        """attack: the points for one of these attacks are there, so a tile under a crown is better than none that opens it."""
        mp=phase.mp(frame)
        if mp==0 or actor_tile is None:
            return False
        if len(self.blocked)>=2:
            # Repeated unchanged MP at a sealed corner is not evidence that
            # distant blue tiles are reachable. Stop spending this turn on walks.
            return False
        cover=(set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',())))-{actor_tile}
        # Free tiles from which an attack reaches somebody with nobody in the line. A tile behind a friend is not one.
        posts={post for shape in shapes for u,v in shape for foe in visible
               if (post:=(foe[0]-u,foe[1]-v)) not in cover and clear_shot(post,foe,cover)}
        walk=steps_to(posts,actor_tile,tiles['movement'],cover,mp)
        def position_rank(tile):
            gap=min(distance(tile,foe) for foe in visible)
            if posts:
                straight=min(distance(tile,post) for post in posts)
                return walk.get(tile,straight+20) if walk else straight,gap
            setup=min((distance((tile[0]+u,tile[1]+v),foe) or 1
                       for shape in shapes for u,v in shape for foe in visible),default=gap)
            return setup,gap
        current=position_rank(actor_tile)
        preserve_range=current[0]>0 and any(distance((0,0),offset)>1 for shape in shapes for offset in shape)
        # Nearly fainted, only a step that opens an attack is worth being nearer to them.
        left=getattr(phase,'health',lambda _:None)(frame)
        weak=isinstance(left,(int,float)) and left<=WEAK
        choices=[]
        # Among otherwise equal steps, stay with an opponent already wounded.
        bar=getattr(phase,'target_bar',None)
        wounded=sorted((left,foe) for foe in visible if bar and isinstance(left:=bar(foe),int) and left<60)
        if not wounded and len(visible)>1:
            # Nobody is hurt yet: start with one whose moves take turns away from us.
            wounded=sorted((60,foe) for foe in visible if opponents.troublesome(getattr(phase,'target_kind',lambda _:None)(foe)))
        def leaves_wounded(tile):
            return bool(wounded) and (not any(
                distance((tile[0]+u,tile[1]+v),wounded[0][1])==0 for shape in shapes for u,v in shape
            ) or not clear_shot(tile,wounded[0][1],cover))
        friends=set(getattr(phase,'friendly_tiles',()))-{actor_tile}
        def in_the_way(tile):
            """Whether the other one of ours would have to walk around us. On 2026-12-29 at 02:27:53 Roselia stopped right before
            Parasect, with two tiles just as near to the opponent, and Parasect could not get into range."""
            return any(distance(friend,tile)+distance(tile,foe)==distance(friend,foe)
                       for friend in friends for foe in visible)
        for entry in tiles['movement']:
            tile=(entry['u'],entry['v'])
            travel=distance(actor_tile,tile)
            rank=position_rank(tile)
            if entry.get('covered'):          # harder to tell apart there: only after every open tile that does as much
                rank=rank[0]+(.5 if attack and tile in posts else 1),rank[1]
            if (rank[1]<minimum_gap or tile in self.blocked or not travel or
                    (mp is not None and travel>mp) or rank>=current or weak and rank[0]>0 and rank[1]<current[1]):
                continue
            if preserve_range and rank[0]==0:
                adjacent=sum(distance(tile,foe)==1 for foe in visible)
                priority=(0,adjacent,leaves_wounded(tile),travel,-rank[1])
            else:
                priority=(rank[0],rank[1],leaves_wounded(tile),rank[0]>0 and in_the_way(tile),travel)
            choices.append((priority,tile,(entry['x'],entry['y'])))
        if roll:=getattr(phase,'rolling',None):
            # An attack from his line is only worth it with a step left to leave it again, unless damage is all that counts.
            racing=any(race(getattr(phase,'target_kind',lambda _:None)(foe)) for foe in visible)
            choices=[(roll.exposed(tile),*choice) for choice in choices if position_rank(tile:=choice[1])[0]==0
                     and (racing or not (roll.exposed(tile) and (mp is None or distance(actor_tile,tile)>=mp)))]
            if not choices:
                return self.off_the_line(frame,phase,tiles)
            choices=[min(choices)[1:]]
        missed=posts&set(tiles.get('too_far',()))
        if missed and current[0]>0 and not any(position_rank(tile)[0]==0 for _,tile,_ in choices):
            # Without this line a turn without an attack looked lost on 2026-12-26 at 19:14:18: the tile was blue, but a tree
            # stood in the way, and the way around it took five steps of three.
            phase.record('attack tiles out of reach',tiles=sorted(missed),mp=mp,reason='the way around takes more steps than are left')
        if (posts and current[0]>0 and actor_tile==(0,0) and not any(tile in posts for _,tile,_ in choices)
                and self.step_under_a_crown(frame,phase,tiles,posts,mp)):
            return True
        if not choices or not phase.own(frame):
            return False
        if position_rank(min(choices)[1])[0]>0 and (back:=self.stay_back(frame,phase,tiles,visible,actor_tile,mp,getattr(phase,'health',lambda _:None)(frame))) is not None:
            return back
        _,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        opens_attack=position_rank(tile)[0]==0 and (attack and tile in posts or not any(e.get('covered') for e in tiles['movement'] if (e['u'],e['v'])==tile))
        reason='reduces distance to attack range'
        if opens_attack:
            reason='opens a known attack'
            if moved and after is not None and after>0:
                reason='opens a known attack with movement left'
        phase.record('equipped move approach',tile=tile,beforeMP=mp,afterMP=after,confirmed=moved,
                     adjacentBefore=sum(distance(actor_tile,foe)==1 for foe in visible),
                     adjacentAtDestination=sum(distance(tile,foe)==1 for foe in visible),reason=reason)
        if moved:
            self.failed.clear()
            self.blocked.clear()
            self.wounds.clear()
            if getattr(phase,'actor',None)=='ally':
                self.partner_tile=tile if mp is not None and after is not None and mp-after==distance(actor_tile,tile) else None
        else:
            self.blocked.add(tile)
        return True

    def off_the_line(self,frame,phase,tiles):
        """Nothing left to attack: out of the line of somebody who rolls, to where the next attack is in reach. True when a step was tried."""
        roll,mp=getattr(phase,'rolling',None),phase.mp(frame)
        if not roll or not mp or len(self.blocked)>=2 or not phase.own(frame):
            return False
        reach=max((distance((0,0),offset) for card in self.equipped if damage_card(card) for offset in self.approach_offsets(card)),default=1)
        taken=set(getattr(phase,'friendly_tiles',()))|{roll.foe}|self.blocked
        def rank(tile):
            return roll.exposed(tile),sum(max(0,distance(tile,end)-3-reach) for end in (roll.ahead,roll.foe))
        choices=[(rank(tile),distance((0,0),tile),tile,(entry['x'],entry['y'])) for entry in tiles['movement']
                 if (tile:=(entry['u'],entry['v'])) not in taken and not entry.get('covered') and 0<distance((0,0),tile)<=mp]
        if not choices or min(choices)[0]>=rank((0,0)):
            return False
        _,_,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        phase.record('out of the rolling line',tile=tile,opponent=roll.foe,axis=roll.axis,exposedBefore=roll.exposed((0,0)),
                     exposedAfter=roll.exposed(tile),beforeMP=mp,afterMP=after,confirmed=moved)
        if moved:
            self.failed.clear(); self.blocked.clear(); self.wounds.clear()
        else:
            self.blocked.add(tile)
        return True

    def step_under_a_crown(self,frame,phase,tiles,posts,mp):
        """The only tiles that open an attack lie under a crown, where no click goes: walk beside one, then one step by key."""
        look=getattr(phase,'hidden_steps',None)
        ways=look(frame,tiles,mp) if look and mp else {}
        ways={tile:way for tile,way in ways.items() if tile in posts and tile not in self.blocked and way[1] not in self.blocked}
        if not ways or not phase.own(frame):
            return False
        tile=min(ways,key=lambda t:(distance((0,0),t),t))
        name,near=ways[tile]
        if near is None:
            after,moved=phase.key_step(frame,name,mp)
            target,reason=tile,'opens a known attack under a crown'
        else:
            target,reason=near,'leads beside an attack tile under a crown'
            after,moved=phase.step(frame,next((t['x'],t['y']) for t in tiles['movement'] if (t['u'],t['v'])==near),mp)
        phase.record('equipped move approach',tile=target,beforeMP=mp,afterMP=after,confirmed=moved,hidden=tile,reason=reason)
        if moved:
            self.failed.clear();self.blocked.clear();self.wounds.clear()
            if getattr(phase,'actor',None)=='ally':
                self.partner_tile=target if after is not None and mp-after==distance((0,0),target) else None
        else:
            self.blocked.add(target)
        return True

    def stay_back(self,frame,phase,tiles,visible,here,mp,health=None):
        """No attack is possible this turn: end it where a strong opponent cannot hit us, and let it come.

        On 2026-12-24 at 00:07:25 Roselia walked from 7 to 4 tiles away from a Heracross, and his turn took 60 of her 102 health.
        None: does not apply, walk up as usual. False: stay here. True: walked."""
        if len(self.kept_back-{self.personal_turn})>=2 or not self.personal_turn:
            return None
        kind=getattr(phase,'target_kind',lambda _:None)
        strong=[foe for foe in visible if kind(foe) in STURDY]
        if not strong:
            return None
        pp=self.available_pp(frame,phase)
        cards=[card for card in self.equipped if damage_card(card) and not card.disabled and card.cost is not None
               and (pp is None or card.cost<=pp) and self.unavailable_turn.get(card.slot)!=self.turn]
        if not cards:
            return None
        friends=set(getattr(phase,'friendly_tiles',()))
        if friends and len(strong)<len(visible) and health is not None and health>=HEALTHY:
            return None                       # the others would go for our partner alone in the meantime
        if getattr(phase,'actor',None)=='ally':
            # Roselia is not left alone with one that can reach her, and without her the fight is nearly over.
            if not friends or any(distance(friend,foe)<THREAT for friend in friends for foe in strong):
                return None
        elif any(distance(friend,foe)==1 for friend in friends for foe in strong):
            return None                       # busy with Parasect
        cover=(friends|set(visible)|self.shielding|set(tiles.get('solid',())))-{here}
        spots={here:None}
        for t in tiles['movement']:
            tile=t['u'],t['v']
            if not t.get('covered') and tile not in self.blocked|cover and 0<distance(here,tile)<=mp:
                spots[tile]=t['x'],t['y']
        shapes=[self.approach_offsets(card) for card in cards]
        if any((foe[0]-u,foe[1]-v) in shape and clear_shot((u,v),foe,cover) for u,v in spots for shape in shapes for foe in visible):
            return None
        def rank(tile):
            gap=min(distance(tile,foe) for foe in strong)
            return max(0,THREAT+1-gap),max(0,gap-FAR),distance(here,tile),-gap
        best=min(spots,key=rank)
        gap=min(distance(best,foe) for foe in strong)
        if gap<THREAT:
            return None                       # no way out of its reach
        self.kept_back.add(self.personal_turn)
        after,moved=(mp,False) if best==here else phase.step(frame,spots[best],mp)
        phase.record("stayed out of a strong opponent's reach",tile=best,gap=gap,beforeMP=mp,afterMP=after,confirmed=moved,
                     turns=len(self.kept_back))
        if best==here:
            return False
        if moved:
            self.failed.clear();self.blocked.clear();self.wounds.clear()
            if getattr(phase,'actor',None)=='ally':
                self.partner_tile=best if after is not None and mp-after==distance(here,best) else None
        else:
            self.blocked.add(best)
        return True

    def change_angle(self,frame,phase,tiles,visible,offsets,turn):
        """Try one verified side step when range is adequate but aim is obstructed."""
        mp=phase.mp(frame)
        nearby=visible & offsets
        if not mp or not nearby or self.flank_turn==turn or tiles['aim']:
            return False
        blue={(row['u'],row['v']):(row['x'],row['y']) for row in tiles['movement']}
        free=(blue.keys()-visible)|{(0,0)}
        cover=(set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',())))-{(0,0)}
        options=[]
        for (u,v),point in blue.items():
            pos=(u,v)
            cost=abs(u)+abs(v)
            if pos not in free or pos in self.blocked or not 0<cost<=mp:
                continue
            exits=sum(distance(pos,other)==1 for other in free)
            if exits<2:
                continue
            gap=min(distance(pos,foe) for foe in visible)
            for x,y in nearby:
                if u*y==v*x:
                    continue
                shot=(x-u,y-v) in offsets and clear_shot(pos,(x,y),cover)
                if not shot and gap<=distance((0,0),(x,y)):
                    continue
                options.append((not shot,gap<=1,cost,-exits,pos,point))
        if not options or not phase.own(frame):
            return False
        _,_,_,_,pos,point=min(options)
        self.flank_turn=turn
        after,moved=phase.step(frame,point,mp)
        if moved:
            self.failed.clear()
            self.wounds.clear()
            self.blocked.clear()
            self.end_retry_pp.clear()
        else:
            self.blocked.add(pos)
            self.failed_flank_refresh=turn
        phase.record('changed angle after obstructed attack',tile=pos,nearby=sorted(nearby),
                     beforeMP=mp,afterMP=after,confirmed=moved)
        return True

    def refresh_after_flank(self,frame,phase,turn,targets):
        """After one blocked sidestep, rebuild the terrain mask once before passing."""
        if self.failed_flank_refresh!=turn:
            return False
        self.failed_flank_refresh=None
        if targets or self.end_reason!=NO_VISIBLE_TARGET or not phase.own(frame):
            return False
        pp=self.available_pp(frame,phase)
        if pp is None or not any(damage_card(card) and card.cost is not None and card.cost<=pp
                                  and not card.disabled and self.unavailable_turn.get(card.slot)!=turn
                                  for card in self.equipped):
            return False
        self.failed.clear()
        self.end_retry_pp.discard(pp)
        phase.record('rechecking vanished enemy after blocked sidestep',pp=pp)
        return True

    def ending(self,turn):
        """Why the turn ends, for the log. A support move spends the PP only after no attack was possible."""
        if self.end_reason=="insufficient PP for an equipped attack" and self.support_cause and self.support_cause[0]==turn:
            cause=self.support_cause[1]
            if cause and cause!=self.end_reason:
                return cause+", then a support move used the PP"
        return self.end_reason

    def retreat(self,frame,phase,tiles,visible,health,mp,*,group_pressure=False,protect=False):
        """Spend remaining movement to get away from adjacent enemies at low HP."""
        if getattr(phase,'rolling',None):
            return self.off_the_line(frame,phase,tiles)
        if (not mp or not visible or not phase.own(frame) or
                (not group_pressure and not protect and (health is None or health>max(.40,self.last_volley_loss)))):
            return False
        if len(self.blocked)>=2:
            # The game paints tiles it then refuses, such as while held in
            # place. More tries only use up the turn's time.
            return False
        origin=(0,0)
        friends=set(getattr(phase,'friendly_tiles',()))
        if (group_pressure and health is not None and health>.6 and self.last_volley_loss<health/2
                and any(distance(friend,foe)<=1 for friend in friends for foe in visible)):
            # Leaving now would turn every opponent on a partner who cannot follow.
            return False
        gap=min(distance(origin,foe) for foe in visible)
        if gap>max(3 if protect else 2 if group_pressure else 1,self.distance_damaged_while_holding):
            return False
        shots=self.ranged_offsets()
        unsafe_distance=max(4 if protect else 2 if group_pressure else 1,self.distance_damaged_while_holding)
        reachable={(entry['u'],entry['v']):(entry['x'],entry['y']) for entry in tiles['movement']}
        # Not farther than one walk back into range. On 2026-12-23 at 04:49 a step too many cost the next attack.
        comeback=max(3,mp)+max((distance(origin,shot) for shot in shots),default=1)
        choices=[]
        for tile,point in reachable.items():
            cost=distance(origin,tile)
            spacing=min(distance(tile,foe) for foe in visible)
            if not 0<cost<=mp or tile in self.blocked or spacing<=gap:
                continue
            exits=sum(distance(tile,other)==1 for other in reachable)
            if exits:
                retains_range=any((foe[0]-tile[0],foe[1]-tile[1]) in shots for foe in visible)
                choices.append((spacing>comeback,spacing<=unsafe_distance,not retains_range,-spacing,-exits,cost,tile,point))
        if not choices:
            return False
        _,_,_,_,_,_,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        if not moved:
            self.blocked.add(tile)
        else:
            self.wounds.clear()
            self.retreated_turn=self.turn
        phase.record('protective retreat' if protect else 'group-spacing retreat after attacks' if group_pressure else 'low-health retreat after attacks',
                     tile=tile,beforeMP=mp,afterMP=after,confirmed=moved,
                     health=round(health,3) if health is not None else None,lastVolleyLoss=round(self.last_volley_loss,3))
        return True

    def around_a_crown(self,frame,phase,tiles,visible,crowned,pp):
        """No attack reaches anybody this turn, and one stands under a crown where no click goes: use a move without a target.

        On 2026-12-24 at 08:34:45 Parasect walked three tiles toward a Gloom out of reach. Two steps away he could have stood
        beside the Vigoroth under the crown, and a move like Stun Spore fires without a click on anybody.

        Which moves these are follows from their kind and measured range, not from their names. Damage comes before status."""
        mp=phase.mp(frame)
        kind=getattr(phase,'target_kind',lambda _:None)
        ill=set(getattr(phase,'afflicted',lambda _:{})(frame))
        options=[]
        for c in self.equipped:
            if (c.disabled or c.cost is None or pp is None or c.cost>pp or self.unavailable_turn.get(c.slot)==self.turn
                    or c.slot in self.failed):
                continue
            if self.bursts(c):
                able={foe for foe in crowned if self.effectiveness(c,kind(foe))!=0}
            elif self.around_caster(c) and len(self.dusted-{self.personal_turn})<2:
                able=crowned-ill
            else:
                continue
            if able:
                options.append((not self.bursts(c),c.slot,c,able))
        if not options or not phase.own(frame):
            return None
        _,_,card,foes=min(options)
        friends=set(getattr(phase,'friendly_tiles',()))
        if len(friends)<getattr(phase,'friendly_count',0):
            return None                       # our other one could stand right beside us, unseen
        cover=friends|visible|crowned|self.shielding|set(tiles.get('solid',()))
        steps={(t['u'],t['v']):t for t in tiles['movement']
               if mp and 0<abs(t['u'])+abs(t['v'])<=mp and (t['u'],t['v']) not in self.blocked|cover}
        shapes=[self.approach_offsets(c) for c in self.equipped if damage_card(c) and not self.bursts(c) and not c.disabled and c.cost is not None
                and c.cost<=pp and self.unavailable_turn.get(c.slot)!=self.turn]
        if any((foe[0]-u,foe[1]-v) in shape and clear_shot((u,v),foe,cover-{(u,v)})
               for u,v in {(0,0),*steps} for shape in shapes for foe in visible):
            return None                       # a real attack comes first
        def beside(tile):
            return any(distance(tile,foe)==1 for foe in foes) and all(
                distance(tile,friend)>1 for friend in friends) and (not self.bursts(card) or self.burst_safe(tile,friends))
        if beside((0,0)):
            self.fired_at_crown=self.personal_turn
            if not self.bursts(card):
                self.dusted.add(self.personal_turn)
            return card
        if len(self.blocked)>=2:
            return None
        shut=set(getattr(phase,'sheltered',lambda *_:())(frame,set(steps)))      # there no click would reach our own tile
        spots=[(distance((0,0),tile),tile) for tile in steps if beside(tile) and tile not in shut]
        if not spots:
            return None
        tile=min(spots)[1]
        after,moved=phase.step(frame,(steps[tile]['x'],steps[tile]['y']),mp)
        phase.record("stepped beside an opponent under a crown",tile=tile,foes=sorted(foes),move=card.name,beforeMP=mp,afterMP=after,confirmed=moved)
        if moved:
            self.failed.clear();self.blocked.clear();self.wounds.clear()
        else:
            self.blocked.add(tile)
        return "walked"

    def get_away(self,frame,phase,tiles,visible,health):
        """Nearly fainted, and the one under the crown cannot be hit: walk as far away as the steps allow.

        On 2026-12-30 at 11:54:52 Parasect had 6 of 60 and three steps left, stayed four tiles from a Heracross, and fell."""
        mp,gap=phase.mp(frame),min(distance((0,0),foe) for foe in visible)
        if not mp or health is None or health>WEAK or gap>=FAR or len(self.blocked)>=2 or not phase.own(frame):
            return False
        choices=[]
        for t in tiles['movement']:
            tile=(t['u'],t['v']);away=min(distance(tile,foe) for foe in visible)
            if 0<distance((0,0),tile)<=mp and tile not in self.blocked and away>gap:
                choices.append((-away,distance((0,0),tile),tile,(t['x'],t['y'])))
        if not choices:
            return False
        *_,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        phase.record("stepped out of reach of an opponent under a crown",tile=tile,beforeMP=mp,afterMP=after,confirmed=moved,
                     health=round(health,3))
        if moved:
            self.blocked.clear();self.wounds.clear()
        else:
            self.blocked.add(tile)
        return True

    def lure_out(self,frame,phase,tiles,visible):
        """It can hit us from under the crown, and we can't hit it there. Three or four tiles away it has to come out."""
        mp,gap=phase.mp(frame),min(distance((0,0),foe) for foe in visible)
        if not mp or gap>=3 or len(self.blocked)>=2:
            return False
        choices=[]
        for t in tiles['movement']:
            tile=(t['u'],t['v']);away=min(distance(tile,foe) for foe in visible)
            if 0<distance((0,0),tile)<=mp and tile not in self.blocked and away>gap and not t.get('covered'):
                choices.append((-min(away,4),distance((0,0),tile),tile,(t['x'],t['y'])))
        if not choices:
            return False
        *_,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        phase.record("stepped away to draw the opponent out from under a crown",tile=tile,beforeMP=mp,afterMP=after,confirmed=moved)
        if moved:
            self.blocked.clear();self.wounds.clear()
        else:
            self.blocked.add(tile)
        return True

    def observe_bait(self,turn,phase,visible,health):
        if self.bait_position is None:
            return
        held_turn,old_gap,old_health,old_count=self.bait_position
        if turn==held_turn:
            return
        gap=min((distance((0,0),foe) for foe in visible),default=None)
        self.enemy_closed_gap=(gap is not None and health is not None and len(visible)==old_count
                               and old_health==health and gap<old_gap)
        if gap is not None and health is not None and old_health is not None and health<old_health:
            # The starting gap was unsafe even if the enemy had to walk before hitting.
            self.distance_damaged_while_holding=max(self.distance_damaged_while_holding,old_gap)
        self.bait_position=None
        phase.record('opponent approach after holding',beforeDistance=old_gap,afterDistance=gap,
                     gapReduced=gap is not None and gap<old_gap,advancedWithoutDamage=self.enemy_closed_gap,
                     unsafeDistance=self.distance_damaged_while_holding or None)

    def ranged_offsets(self):
        return {offset for card in self.equipped if damage_card(card) and not card.disabled
                for offset in self.known_offsets(card) if distance((0,0),offset)>1}

    def wait_at_range(self,frame,turn,phase,tiles,visible,health,pp,target_kind):
        """Hold a firing position, or test whether a nearby melee enemy closes the gap."""
        if not visible or not phase.own(frame) or not all(target_kind(tile) in MEADOW_MELEE for tile in visible):
            return False
        closest=min(distance((0,0),tile) for tile in visible)
        enemy_count=len(getattr(phase,'reds',lambda _:visible)(frame))
        if enemy_count!=len(visible) or (enemy_count>2 and closest<3):
            return False
        offsets=self.ranged_offsets()
        if closest<2 or not offsets or closest<=self.distance_damaged_while_holding:
            return False
        can_attack=pp is not None and any(damage_card(card) and not card.disabled and
                                           self.unavailable_turn.get(card.slot)!=turn and
                                           card.cost is not None and card.cost<=pp for card in self.equipped)
        if pp is not None and not can_attack and offsets&visible:
            self.end_reason=HOLD_AT_RANGE
            if self.bait_position is None:
                self.bait_position=(turn,closest,health,len(visible))
                phase.record('held ranged position after spending PP',enemyDistance=closest,mp=phase.mp(frame))
            return True
        if self.bait_position is not None and self.bait_position[0]==turn:
            self.end_reason=HOLD_FOR_APPROACH
            return True
        if (enemy_count>2 or not can_attack or self.bait_attempts>=2 or
                (self.bait_attempts and not self.enemy_closed_gap) or
                closest>max(distance((0,0),tile) for tile in offsets)+2 or offsets&visible):
            return False
        mp=phase.mp(frame)
        if not mp:
            return False
        for entry in tiles['movement']:
            tile=(entry['u'],entry['v'])
            cost=distance((0,0),tile)
            if tile in self.blocked or not 0<cost<=mp or min(distance(tile,foe) for foe in visible)<=1:
                continue
            if any((foe[0]-tile[0],foe[1]-tile[1]) in offsets for foe in visible):
                return False
        self.bait_attempts+=1
        self.bait_position=(turn,closest,health,len(visible))
        self.end_reason=HOLD_FOR_APPROACH
        phase.record('held to test enemy approach',enemyDistance=closest,mp=mp,pp=pp)
        return True

    def cards(self,frame,turn,pp,health,read_cards=loadout,*,subject=None,record=None):
        cards=read_cards(frame)
        self.equipped=cards
        # XP messages can scroll off or refer to the other actor. Only the
        # current actor and actual equipped cards determine slot ownership.
        hud=frame.info.get("hud",{})
        species=hud.get("playerSpecies")
        layout=tuple((c.slot,key(c.name),c.cost,c.face,c.element) for c in cards)
        signature=(subject if subject is not None else species,layout,hud.get('combatSession'))
        if signature!=self.signature:
            self.pending_cast_receipt=None
            self.failed_probe=None
            self.end_retry_pp.clear()
            self.signature=signature
            self.learned.clear()
            self.resisted.clear()
            self.type_effects.clear()
            self.hits_by_kind.clear()
            self.misses_by_kind.clear()
            self.last_cast=None
            self.failed.clear()
            self.unavailable_turn.clear()
            self.unpainted_probes.clear()
            self.shapes.clear()
        report=(signature,tuple(c.disabled for c in cards))
        if record and report!=self.reported_slots:
            self.reported_slots=report
            slots={card.slot:card for card in cards}
            is_ally=isinstance(subject,tuple) and subject[0]=="ally"
            name=(subject[1] if is_ally and isinstance(subject[1],str) else "" if is_ally else species)
            guides=level_moves().get(key(name or "").removeprefix("ally"),{})
            learned=set()
            for line in hud.get("xpLog") or ():
                match=re.fullmatch(r"You (?:learned|unlocked) (.+?)[.!]?",line.strip(),re.I)
                if not is_ally and match and (mid:=index().resolve(match[1])):
                    learned.add(mid)
            record('equipped loadout',slots=[dict(slot=i+1,name=card.name or None,pp=card.cost,
                   intent=card.intent,unavailable=card.disabled,guideLevel=guides.get(key(card.name)),
                   guideAttack=guided_attack(card)) if (card:=slots.get(i)) is not None
                   else dict(slot=i+1,state='empty or unreadable') for i in range(4)],
                   learnedUnequipped=sorted(learned-{key(c.name) for c in cards}))
            keep_unread(cards,None if is_ally else frame,record)
        if turn!=self.turn:
            self.turn=turn
            self.failed.clear()
            self.blocked.clear()
        usable=[card for card in cards if card.slot not in self.failed and not card.disabled
                and self.unavailable_turn.get(card.slot)!=turn and not self.still_locked(card)
                and (pp is None or card.cost is None or card.cost<=pp)]
        def rank(card):
            known=card.detail
            drain=key(card.name) in {"absorb","megadrain","gigadrain","drainingkiss"}
            healing=health is not None and health<.68 and (drain or known.get('leech',0)>0 or known.get('healing_priority'))
            observed=self.learned.get(card.slot)
            efficiency=observed[1]/max(1,card.cost or 1) if observed else 0
            power=known.get('power',0)*known.get('accuracy',100)/100
            # A newly equipped attack must be able to outrank a weaker old
            # slot. A confirmed hit breaks ties, it never locks in that slot.
            repeats=2 if pp and card.cost and pp>=2*card.cost and not known.get("cooldown") else 1
            return (card.intent=='enemy_status',not healing,not drain,-power*repeats,
                    observed is None,-efficiency,-power,card.slot)
        return sorted(usable,key=rank)

    def still_locked(self,card):
        """The game names the turns a move stays shut. Asking again each time cost half a second, and it did so in every fight."""
        return self.personal_turn<max(OPENING_LOCK.get(key(card.name),0),self.locked_until.get(key(card.name),0))

    def note_lock(self,card,remaining):
        ready=self.personal_turn+remaining
        self.locked_until[key(card.name)]=ready
        if self.personal_turn==1:
            OPENING_LOCK[key(card.name)]=ready

    def observe_personal_turn(self, turn):
        # One AdaptiveTurn per role. The shared turn ID also advances on
        # partner turns, and a single turn may have multiple actions/rechecks.
        if self.personal_turn_id!=turn:
            self.personal_turn_id=turn
            self.personal_turn+=1

    def still_looking(self,reds,seen=0,frozen=False):
        """One unclear picture is no reason to give up a turn.

        A hit, a damage number or a turning sprite hides an opponent for a
        moment. Look for a few seconds before boosting or passing instead.
        The same goes when only some are in sight and none of those can be hit.

        frozen: the player has fainted. The game then no longer updates the health bars, so a defeated opponent keeps its bar.
        On 2026-12-30 at 18:39:13 a turn waited 4 seconds for a Wingull that was gone.
        """
        if frozen and seen:
            return False
        if self.end_reason==NO_HIGHLIGHTED_TARGET and len(reds)>seen:
            if self.missing is None or self.missing[0]!=self.personal_turn:
                self.missing=self.personal_turn,time.monotonic()
            return time.monotonic()-self.missing[1]<LOOK_AGAIN
        return bool(self.end_reason==NO_VISIBLE_TARGET and reds and self.unseen
                    and time.monotonic()-self.unseen[1]<LOOK_AGAIN)

    def heal_up(self,phase,frame,health):
        """On a long walk: the health up to which she heals now, because only one weak opponent is left. None otherwise.

        On 2026-12-27 at 20:13 the walk to Vileplume ended after two won fights, with 38 of 60. The partner goes on attacking."""
        if not LONG_WALK[0] or health is None or getattr(phase,'rolling',None) or getattr(phase,'actor',None)=='ally' or getattr(phase,'strong',False):
            return None
        left=getattr(phase,'reds',lambda _:())(frame)
        if len(left)!=1 or left[0]>24 or health>.8:
            return None
        # On 2026-12-28 at 20:13 she healed while the partner stood beside the last Scyther with 6 of 60. It hit him down to 1, and
        # that ended the walk. One more Magical Leaf would have beaten it. Below 40 the walk is over anyway, so she attacks.
        mate=getattr(phase,'mate_health',lambda _:None)(frame)
        if mate is not None and mate<40:
            return None
        # A heal that does not outrun what the opponent does is no use, and a fight must come to an end.
        if len(self.heals)>=4 or len(self.heals)>=2 and health<=self.heals[0]:
            return None
        return .8

    def try_support(self, turn, phase, *, emergency=False, trial_slot=None, upto=None):
        """Use source-backed self effects when affordable attacks cannot make progress."""
        if self.forced and self.forced[2]==self.personal_turn:
            return False                       # the game would refuse it
        if (self.sleep_block and self.sleep_block[0]==turn) or self.support_turn == turn or (trial_slot is None and not emergency and self.end_reason not in
                (NO_VISIBLE_TARGET, NO_HIGHLIGHTED_TARGET, NO_SAFE_CARDS, HOLD_FOR_APPROACH, HOLD_AFTER_RETREAT, HOLD_OUT_OF_REACH,
                 'insufficient PP for an equipped attack')):
            return False
        frame = phase.capture()
        if not phase.own(frame):
            return False
        self.observe_personal_turn(turn)
        pp = self.available_pp(frame,phase)
        ally=getattr(phase,'actor',None)=='ally'
        subject=getattr(phase,'subject',lambda _:None)
        identity=subject(frame)
        caster=getattr(phase,'caster',lambda _:None)(frame)
        hud=frame.info.get("hud",{})
        owner=(hud.get('combatSession'),ally,identity or caster or hud.get('playerSpecies'))
        def ready_key(item):
            return owner,key(item.name)
        def confirmed_boost():
            skip=BOOST_SKIP_TURNS.get(key(card.name))
            if skip:
                self.support_ready[ready_key(card)]=self.personal_turn+skip+1
        if pp is None and not ally:
            return False
        origin = grid_origin(CASTER)
        if phase.footprint(frame, origin)["aim"]:
            return False
        read_cards=getattr(phase,'read_cards',loadout)
        usable=[card for card in read_cards(frame) if not card.disabled and card.cost is not None
                and self.unavailable_turn.get(card.slot)!=turn
                and self.support_ready.get(ready_key(card),0)<=self.personal_turn
                and (pp is None or card.cost<=pp)]
        health=getattr(phase,'health',lambda _:None)(frame)
        # Beside the line of somebody who rolls, a turn without an attack costs nothing, and his next hit may take 83 of 126.
        limit=upto or (.34 if emergency else .8 if getattr(phase,'rolling',None) else .55)
        card=next((item for item in usable if item.intent=='self_heal' and health is not None and health<=limit),None)
        if card is None and not emergency:
            card=next((item for item in usable if item.intent=='self_boost'),None)
        if trial_slot is not None:
            card=next((item for item in usable if item.intent=='self_boost' and item.slot==trial_slot),None)
        if card is None:
            return False
        solo_trial=card.detail.get('solo_probe') or trial_slot is not None
        if solo_trial and (ally or not getattr(phase,'solo',lambda _:False)(frame)):
            return False

        logs = phase.log(frame)
        select = getattr(phase, "select_card", lambda move: phase.click(*move.point))
        cancel = getattr(phase, "cancel_card", select)
        phase.checked_select=frame
        select(card)
        self.support_turn=turn
        self.support_cause=turn,self.end_reason       # why no attack was made, before this move took the PP
        def rejected(current):
            replies=changed_lines(logs,phase.log(current))
            return fresh_sleep(replies,getattr(phase,"actor","me")) or any(
                frozen_answer(line,getattr(phase,"actor","me")) for line in replies) or cooling_message(replies,card) or any(
                PP_REJECTED.search(line) or TURN_REJECTED.search(line) or
                ((lock:=CARD_LOCKED.search(line) or ENCORED.search(line)) and key(lock[1])==key(card.name)) for line in replies)
        marked, tiles = await_footprint(phase, origin, True, .75, reject=rejected)
        if tiles is None:
            return False
        if not tiles["aim"]:
            updated=phase.log(marked)
            replies=changed_lines(logs,updated)
            if getattr(phase,'boundary',None):
                phase.boundary.disarm(card)
            if fresh_sleep(replies,getattr(phase,"actor","me")) and self.sleep_denied(marked,phase,turn,identity,updated):
                return False
            if self.still_frozen(marked,phase,turn,identity,replies) is not None:
                return False
            if any(PP_REJECTED.search(line) for line in replies):
                self.reject_unaffordable(card,turn,phase)
                return False
            lock=next((m for line in replies if (m:=CARD_LOCKED.search(line))
                       and key(m[1])==key(card.name)),None)
            if lock:
                self.unavailable_turn[card.slot]=turn
                remaining=int(lock[2])
                self.support_ready[ready_key(card)]=self.personal_turn+remaining
                phase.record('game reports card unavailable for this turn',slot=card.slot+1,move=card.name,
                             remaining=remaining)
                return False
            if cooling_message(replies,card):
                self.unavailable_turn[card.slot]=turn
                phase.record('game reports move cooling down',slot=card.slot+1,move=card.name)
                return False
            named=next(cast_lines(logs,updated,card.name,ally=ally,caster=caster),None)
            if (named and (not ally or caster) and card.intent=='self_boost' and phase.own(marked)
                    and (identity is None or subject(marked)==identity)):
                after=phase.pp(marked)
                self.remember_pp_spend(pp,card.cost)
                effect=boost_receipt(replies,card.name,ally=ally,caster=caster)
                if effect:
                    confirmed_boost()
                event='confirmed self move' if effect else 'self move cast awaiting an effect'
                phase.record(event,move=card.name,slot=card.slot+1,ppBefore=pp,ppAfter=after,effect=effect)
                return True
            if named and card.intent=='self_heal' and phase.own(marked) and (identity is None or subject(marked)==identity):
                self.remember_pp_spend(pp,card.cost)
                confirmed_boost()
                phase.record('confirmed self move',move=card.name,ppBefore=pp,ppAfter=phase.pp(marked))
                return True
            phase.record('self move has no targeting overlay',move=card.name)
            return False
        self.selected = card
        self.last_selected = card
        self.selection_owner = identity
        self.end_cancel_sent = False
        if ally:
            # A source-backed self move paints only its caster's tile. The
            # partner can be elsewhere in the view, which centers the player.
            target=tiles['aim'][0] if len(tiles['aim'])==1 else None
        else:
            target=next((tile for tile in tiles['aim'] if (tile['u'],tile['v'])==(0,0)),None)
        current=next((item for item in read_cards(marked) if item.slot==card.slot),None)
        available=self.available_pp(marked,phase)
        if not phase.own(marked) or (identity is not None and subject(marked)!=identity):
            self.selected=self.last_selected=None
            self.end_reason="active battler changed while targeting"
            return False
        if (target is None or current is None or current.disabled
                or (solo_trial and (not phase.solo(marked) or len(tiles['aim'])!=1))
                or (key(current.name),current.cost)!=(key(card.name),card.cost)
                or (available is None and not ally) or (available is not None and available<card.cost)):
            self.clear_selection(phase, origin, cancel)
            return False
        phase.confirmed_frame=marked
        phase.confirmed_tile=target["u"],target["v"]
        phase.click(target["x"], target["y"])
        if getattr(phase,"boundary",None):
            self.selected=self.last_selected=self.selection_owner=None
        until = time.monotonic() + 1.15
        spent=None
        while time.monotonic() < until:
            sample=time.perf_counter()
            current = phase.capture()
            own = phase.own(current) and (identity is None or subject(current)==identity)
            after = phase.pp(current) if own else None
            hp=getattr(phase,'health',lambda _:None)(current) if own else None
            latest_log=phase.log(current)
            named=next(cast_lines(logs,latest_log,card.name,ally=ally,caster=caster),None)
            exact_spend=pp is not None and after==pp-card.cost
            healed=card.intent=='self_heal' and hp is not None and hp>health and (named or exact_spend)
            boosted=own and card.intent=='self_boost' and named and boost_receipt(
                changed_lines(logs,latest_log),card.name,ally=ally,caster=caster)
            if healed or boosted:
                confirmed_boost()
                self.selected = None
                self.remember_pp_spend(pp,card.cost)
                phase.record('confirmed self move',move=card.name,ppBefore=pp,ppAfter=after,
                             **({'caster':caster} if ally and caster else {}))
                return True
            if exact_spend:
                spent=after
            if not own:
                break
            finish_sample(sample,.055)
        if spent is not None:
            self.selected=None
            self.remember_pp_spend(pp,card.cost)
            phase.record('self move consumed PP without an effect receipt',move=card.name,ppBefore=pp,ppAfter=spent)
            return True
        phase.record('self move unconfirmed',move=card.name)
        return True  # Recheck the resulting overlay before ending the turn.

    def bursts(self,card):
        """An attack without a target. It hits everybody beside the user, our own partner too."""
        if not card.name or not damage_card(card):
            return False
        mid=index().resolve(card.name)
        prior=self.predictions.get(mid) or {}
        return (key(card.name) in BURSTS or self.shapes.get(mid)=={(0,0)}
                or prior.get("trust")=="confirmed" and set(map(tuple,prior["offsets"]))=={(0,0)})

    @staticmethod
    def burst_safe(tile,friends):
        """On 2026-12-23 Petal Dance hit whoever stood beside Roselia and nobody three tiles away. Diagonal is unknown."""
        return all(max(abs(tile[0]-u),abs(tile[1]-v))>1 for u,v in friends)

    def burst_ready(self,visible,friends,expected):
        return (len(friends)>=expected and self.burst_safe((0,0),friends)
                and any(distance((0,0),foe)==1 for foe in visible))

    def note_forced(self,phase,log):
        """Which move the game insists on, from the lines that are new since the last look."""
        fresh=[] if self.forced_log is None else changed_lines(self.forced_log,list(log))
        self.forced_log=list(log)
        if any(ENCORE_USED.search(line) for line in fresh):
            self.encore_heard=self.personal_turn
        ally=getattr(phase,'actor',None)=='ally'
        for line in fresh:
            if match:=ONLY_USE.search(line):
                self.forced=key(match[1]),self.personal_turn,self.personal_turn
            elif re.match(r"^\s*(?:wild|boss)\b",line,re.I) or bool(re.match(r"^\s*ally\b",line,re.I))!=ally:
                continue
            elif SELF_CONFUSED.search(line):
                self.forced=None
            elif self.forced and (match:=CAST.search(line)) and key(match[1])==self.forced[0]:
                self.forced=self.forced[0],self.personal_turn,self.forced[2]
        if self.forced and self.personal_turn>self.forced[1]+1:
            self.forced=None
        return self.forced

    def burst_step(self,frame,phase,tiles,visible,friends):
        """Walk to where a move that hits everybody beside us reaches an opponent and not our partner."""
        mp=phase.mp(frame)
        if not mp or len(self.blocked)>=2:
            return False
        steps=[t for t in tiles['movement'] if self.burst_safe((t['u'],t['v']),friends) and not t.get('covered')]
        taken=set(friends)|set(visible)|self.shielding|set(tiles.get('solid',()))
        good=[t for t in steps if 0<distance((0,0),(t['u'],t['v']))<=mp and (t['u'],t['v']) not in taken|self.blocked]
        beside=[t for t in good if any(distance((t['u'],t['v']),foe)==1 for foe in visible)]
        if not beside:
            if self.walk_to_range(frame,phase,dict(tiles,movement=steps),visible,[ring(1)]):
                return True
            if self.burst_safe((0,0),friends) or not good:
                return False
        # The game uses the move by itself when the turn ends: on 2026-12-23 at 19:07:54 it hit the partner that way.
        near=lambda t:min((distance((t['u'],t['v']),foe) for foe in visible),default=0)
        t=min(beside or good,key=lambda t:(distance((0,0),(t['u'],t['v'])) if beside else 0,near(t),t['u'],t['v']))
        after,moved=phase.step(frame,(t['x'],t['y']),mp)
        phase.record('stepped away from the partner before a move that hits everybody near',tile=(t['u'],t['v']),
                     beforeMP=mp,afterMP=after,confirmed=moved,reachesOpponent=bool(beside))
        if moved:
            self.failed.clear();self.blocked.clear();self.wounds.clear()
        else:
            self.blocked.add((t['u'],t['v']))
        return True

    def cast_around(self,phase,card,prior,turn,pp,visible):
        """The card lit only our own tile. A right click there uses the move, which is why such a card must never be closed so."""
        cast=getattr(phase,'cast_here',None)
        if cast is None:
            return False
        frame=phase.capture()
        if getattr(phase,'own_spot',lambda _:True)(frame) is None:
            # Close it and plan again without it.
            self.unavailable_turn[card.slot]=turn
            phase.record("no click reaches our own tile under a crown",slot=card.slot+1,move=card.name)
            phase.cancel_card(card)
            self.selected=self.last_selected=self.selection_owner=None
            return True
        before=phase.reds(frame) if damage_card(card) else None
        tile=min(visible,key=lambda foe:distance((0,0),foe))
        point=cast(card)
        phase.record("equipped move targeted",slot=card.slot+1,move=card.name,tile=tile,pp=pp,around=True,
                     **({'point':point} if isinstance(point,tuple) else {}))
        self.selected=self.last_selected=self.selection_owner=None
        self.unavailable_turn[card.slot]=turn
        if key(card.name) in LOCKING:
            self.forced=key(card.name),self.personal_turn,None
        until,seen=time.monotonic()+2.25,None
        while time.monotonic()<until:
            sample=time.perf_counter()
            frame=phase.capture()
            log=phase.log(frame)
            ally=getattr(phase,'actor',None)=='ally'
            caster=getattr(phase,'caster',lambda _:None)(frame)
            if next(cast_lines(prior,log,card.name,ally=ally,caster=caster),None):
                seen=seen or time.monotonic()
                if before is None:
                    if self.status_on_selection(frame,phase,card,prior,turn,pp):
                        return True
                elif phase.reds(frame)!=before or time.monotonic()-seen>.8:
                    if self.check_adjacent_effect(frame,phase,card,prior,turn,pp,before):
                        return True
            if not phase.own(frame):
                break
            finish_sample(sample,.07)
        phase.record("equipped move pending delayed confirmation",slot=card.slot+1,move=card.name,tile=tile)
        return True

    def known_offsets(self, card):
        name=key(card.name)
        if self.bursts(card):
            return ring(1)
        mid=index().resolve(card.name) if card.name else None
        observed=self.shapes.get(mid)
        if observed:
            return set(observed)
        prior=self.predictions.get(mid)
        if prior and prior["trust"]=="confirmed" and os.getenv("PZ_SHARED_ACTIONS","1")=="1":
            return set(map(tuple,prior["offsets"]))
        if mid and (shape:=projected_offsets(mid)):
            return set(shape)
        # A rough AoE radius helps choose approach/flank tiles when the game
        # has not painted a target yet. Never use it as permission to attack.
        reach=ESTIMATED_AOE_RANGE.get(name)
        if reach:
            return {(u,v) for u in range(-reach,reach+1) for v in range(-reach,reach+1)
                    if 0<abs(u)+abs(v)<=reach}
        return set()

    def approach_offsets(self, card):
        """A tree can hide one edge of today's mask. Re-plan from the full
        measured footprint after moving. This is never used to authorize aim."""
        mid=key(card.name)
        if self.bursts(card):
            return ring(1)
        if mid in MEASURED_ATTACKS:
            return set(VERIFIED_ATTACK_OFFSETS[mid])
        return whole_shape(self.known_offsets(card)) or ring(MAX_KNOWN_RANGE.get(mid,0))

    def observe_weather(self, log):
        lines=log.splitlines() if isinstance(log,str) else log
        for line in reversed(lines):
            if RAIN_START.search(line):
                self.raining=True
                return
            if RAIN_END.search(line):
                self.raining=False
                return

    def effectiveness(self, card, species):
        if not species and EXPECTED:
            # Two bosses nobody has a picture of: what the move does to them on average. A quarter and a half made Mega
            # Drain look twice as good as plain Attack in the simulation of 2026-12-27.
            each=[multiplier(card.element,defender_types(name)) for name in EXPECTED]
            return None if None in each else sum(each)/len(each)
        seen=self.type_effects.get((card.slot,species))
        usual=multiplier(card.element,defender_types(species))
        if seen is None or usual and seen not in (0,1) and (usual<1)==(seen<1) and usual!=1:
            return usual                     # the log only says "not very effective", the type table knows how little
        return seen

    def observe_type_effect(self, slot, species, lines):
        if not species:
            return
        for line in reversed(lines):
            if IMMUNE_EFFECT.search(line):
                self.type_effects[slot,species]=0
                return
            if RESISTED_EFFECT.search(line):
                self.type_effects[slot,species]=.5
                self.resisted.add((slot,species))
                return
            if SUPER_EFFECT.search(line):
                self.type_effects[slot,species]=2
                self.resisted.discard((slot,species))
                return

    def wrap_order(self,cards,frame,phase,visible):
        """Against one foe only, try the direct hit while Wrap is already ticking."""
        if len(visible)!=1 or not any(key(c.name)=='wrap' for c in cards):
            return cards
        by_name={key(c.name):c for c in cards}
        if ('attack' not in by_name or not self.known_offsets(by_name['attack'])&visible
                or not getattr(phase,'solo',lambda _:False)(frame)
                or len(phase.reds(frame))!=1):
            return cards
        last_hit=next((line for line in reversed(phase.log(frame) or []) if line.strip()),'')
        if (frame.info.get("hud",{}).get("map")=="Karp Kove" and phase.reds(frame)==[60]
                and not any(key(move)=="wrap" for move,_ in self.learned.values())
                and not any("used wrap" in line.casefold() for line in phase.log(frame))
                and by_name["wrap"].cost==4 and by_name["attack"].cost==5):
            phase.record('testing one opening Wrap against a full-health fish')
            return [by_name['wrap']]+[card for card in cards if card!=by_name['wrap']]
        if re.fullmatch(r'(?:Wild|Boss) .+ is hurt by wrap[!.]?',last_hit.strip(),re.I):
            phase.record('direct attack preferred after residual Wrap damage',effect=last_hit)
            return [by_name['attack']]+[card for card in cards if card!=by_name['attack']]
        return cards

    def order_drains(self,cards,visible,target_kind):
        """Prefer the equipped upgrade at equal PP. Only current paint
        can establish a target, including on the first use of an upgrade."""
        base=next((c for c in cards if key(c.name)=="absorb"),None)
        if not base:
            return cards
        def priority(card):
            mid=key(card.name)
            if mid not in ("absorb","megadrain","gigadrain"):
                return 2
            offsets=self.approach_offsets(card)
            if mid!="absorb" and not offsets:
                offsets=self.approach_offsets(base)
            if not any(self.effectiveness(card,target_kind(t))!=0 for t in visible & offsets):
                return 2
            if mid=="absorb":
                return 1
            if (card.cost==base.cost and card.cost and (card.detail.get("power") or 0)>
                    (base.detail.get("power") or 0)):
                return 0
            return 2
        return sorted(cards,key=priority)

    @staticmethod
    def seedable(kind):
        """Leech Seed does nothing to Grass types."""
        return any('Grass' not in (defender_types(name) or ()) for name in ([kind] if kind else EXPECTED or [None]))

    def boss(self,phase,visible):
        return getattr(phase,'strong',False) or any(race(getattr(phase,'target_kind',lambda _:None)(foe)) for foe in visible)

    def seed_first(self,cards,visible,phase):
        """A boss lives long enough for Leech Seed to pay off, and lowered Attack does not weaken it."""
        if not self.boss(phase,visible) or (self.seeded_turn is not None and self.personal_turn-self.seeded_turn<4):
            return cards
        def ready(card):
            return key(card.name)=='leechseed' and any(
                distance((0,0),tile)<=MAX_KNOWN_RANGE['leechseed'] for tile in visible)
        return sorted(cards,key=lambda card:not ready(card))

    def note_mate(self,name,card,kind,before,after):
        """Remember what this attack of the partner took. One that ended a bar could have taken more."""
        lost=sum(before)-sum(after)
        if name and kind and len(before)==len(after) and lost>0:
            much=self.effectiveness(card,kind)
            much=1 if much is None and not card.element else much          # plain Attack has no type
            for which,part in ((kind,lost),(None,lost/much if much else None)):
                if part:
                    entry=MATE_HITS.setdefault((name,key(card.name),which),[0,0])
                    entry[0]+=1
                    entry[1]+=part
                    if entry[0]>20:               # we grow stronger, so old hits count less and less
                        entry[1]*=20/entry[0]
                        entry[0]=20
            save_hits()

    def lone_hit(self,card,kind,phase,frame):
        """One use of Parasect's card on this kind. The bars in the picture stand still from the moment Roselia faints: so it
        was in all 17 such fights from 2026-12-22 to 2026-12-31, also when the log said that an opponent was beaten."""
        return one_use(getattr(phase,'caster',lambda _:None)(frame),card,kind,
                       lambda c:1 if (much:=self.effectiveness(c,kind)) is None else much)

    def note_hit(self,kind,before,after):
        """How much of the bar one attack of ours takes from this kind. The end of an almost empty bar tells nothing."""
        lost=sum(before)-sum(after)
        if kind and 0<lost<=60 and (len(after)==len(before) or lost>=20):
            FRAIL[kind]=max(FRAIL.get(kind,0),lost)

    def read_poison(self,phase,frame,kinds,marked):
        """Who carries our poison, by what the game writes. A Toxic that missed is free to go out again."""
        self.hear(getattr(phase,'log',lambda _:())(frame),kinds,marked)
        for kind,n in Counter(kinds.get(tile) for tile in marked).items():
            if kind:
                self.poisoned[kind]=max(n,self.poisoned[kind])
                if self.toxic_open and self.toxic_open[0]==kind:
                    self.toxic_open=None
        if self.toxic_open and self.personal_turn>self.toxic_open[1]:
            phase.record("Toxic did not take hold",target=self.toxic_open[0])
            self.toxic_open=None

    def hear(self,log,kinds={},marked=()):
        """The battle loop calls this on the partner's turns too: the game shows eight lines, and on 2026-12-24 at 03:32:42
        "Badly Poisoned" had already left them when our own turn came."""
        log=list(log or ())
        old=self.poison_log
        # Without a common line everything in sight is new. changed_lines() gives only the last six then, and that night the
        # damage by the poison was further up.
        same=next((n for n in range(min(len(old),len(log)),0,-1) if old[-n:]==log[:n]),0) if old is not None else len(log)
        fresh=log[same:]
        self.poison_log=log
        for kind,n in Counter(match[1] for line in fresh if (match:=SAP_EFFECT.search(line.strip()))).items():
            self.sapped[kind]=max(n,self.sapped[kind])
        if any((match:=CAST.search(line)) and key(match[1])=='leechseed' and not re.match(r"\s*(?:wild|boss)\b",line,re.I) for line in fresh):
            self.seed_heard=self.personal_turn
        for line in fresh:
            if (match:=DEFEATED.search(line)) and self.sapped[match[1]]:
                self.sapped[match[1]]-=1
        for line in fresh:
            if match:=BADLY_POISONED.search(line):
                self.poisoned[match[1]]+=1
                self.toxic_open=None
            elif match:=POISON_HURTS.search(line):
                self.poisoned[match[1]]=max(1,self.poisoned[match[1]])
                if self.toxic_open and self.toxic_open[0] in (None,match[1]):
                    self.toxic_open=None
            elif (match:=DEFEATED.search(line)) and self.poisoned[match[1]]:
                # Of two of a kind the poisoned one mostly goes first. A bubble still there says otherwise.
                left=sum(kinds.get(tile)==match[1] for tile in marked)
                self.poisoned[match[1]]=max(left,self.poisoned[match[1]]-1)

    def poison_works(self,visible,target_kind):
        """Everybody near loses health by our poison: from now on time is on our side."""
        near=Counter(target_kind(tile) for tile in visible)
        return bool(near) and all(kind and self.poisoned[kind]>=n for kind,n in near.items())

    def poison_first(self,cards,visible,phase,target_kind,pp,frame=None):
        """Toxic takes the whole turn and pays off later: once per opponent, early, and never on one that is immune.

        At any other moment the card is left out, so that everything else works as if it were not equipped."""
        self.poison_far=set()
        toxic=next((c for c in cards if key(c.name)=='toxic'),None)
        if not toxic and not self.poisoned and not self.toxic_open:
            return cards
        kinds={tile:target_kind(tile) for tile in visible}
        bubbles=getattr(phase,'afflicted',lambda _:{})(frame)
        marked={tile for tile in visible if bubbles.get(tile)=="poisoned"}
        self.read_poison(phase,frame,kinds,marked)
        if not toxic:
            return cards
        others=[c for c in cards if c is not toxic]
        self.poison_targets=set()
        sturdy=any(kinds[tile] in STURDY for tile in visible)
        if (self.personal_turn<2 and not sturdy or getattr(phase,'actor',None)=='ally' or pp is None or pp<(toxic.cost or 6)
                or self.poison_turn is not None and self.personal_turn-self.poison_turn<5):
            return others
        alive=Counter(kinds.values())
        cover=set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding
        for tile,kind in kinds.items():
            if bubbles.get(tile) in ("paralyzed","poisoned"):
                continue                       # the bubble says that this very one has it
            if getattr(phase,'maybe_copy',lambda _:False)(tile):
                continue                       # after Double Team only a body that must be a real one
            bar=getattr(phase,'target_bar',lambda _:None)(tile)
            if self.personal_turn<2 and kind not in STURDY:
                continue
            if not getattr(phase,'strong',False) and not 0<FRAIL.get(kind,10 if kind in STURDY else 0)<20:
                continue                       # two ordinary attacks fit into the turn that Toxic takes: see first what one does
            # Measured on a Heracross on 2026-12-23: 3, 6 and 9 points in three rounds, against 7 to 13 for an attack.
            if (kind and not {'Poison','Steel'}&set(defender_types(kind)) and defender_types(kind)
                    and alive[kind]>self.poisoned[kind] and (bar is None or bar>=(30 if kind in STURDY else 36))):
                # At 04:20:43 and 04:21:03 on 2026-12-24 the card was opened for a Vigoroth that stood behind Parasect.
                if distance((0,0),tile)<=MAX_KNOWN_RANGE['toxic'] and clear_shot((0,0),tile,cover):
                    self.poison_targets.add(tile)
                elif kind in STURDY:
                    self.poison_far.add(tile)
        chosen=self.poison_targets or self.poison_far
        if not chosen:
            return others
        best=max((self.effectiveness(c,kinds[t]) or 0)*own_strength().get(key(c.name),50) for c in others or [toxic] for t in chosen)
        # A super effective attack beats the poison: with 120 or more a turn the opponent does not live long enough.
        if best>=120:
            self.poison_far=set()
            return others
        return [toxic,*others] if self.poison_targets else others

    def walk_to_poison(self,frame,phase,tiles,visible):
        """Step up to one that Toxic is worth its turn on. At 23:20:46 on 2026-12-23 a Heracross stood one tile too far away.

        Only with at least half our health, and only to a tile that nobody stands beside."""
        far=getattr(self,'poison_far',set())&set(visible)
        left=getattr(phase,'health',lambda _:None)(frame)
        if not far or isinstance(left,(int,float)) and left<.5:
            return False
        reach=MAX_KNOWN_RANGE['toxic']
        cover=set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',()))
        def good(tile):
            return min(distance(tile,foe) for foe in visible)>=2 and any(
                distance(tile,foe)<=reach and clear_shot(tile,foe,cover-{tile}) for foe in far)
        spots=[t for t in tiles['movement'] if good((t['u'],t['v']))]
        # Under a crown is a place of last resort. At 04:19:49 on 2026-12-24 it was the only one from which the Scyther could be
        # reached. It stood in the open, stayed unpoisoned, and won.
        spots=[t for t in spots if not t.get('covered')] or [dict(t,covered=False) for t in spots]
        shape={(u,v) for u in range(-reach,reach+1) for v in range(-reach,reach+1) if 0<abs(u)+abs(v)<=reach}
        return bool(spots) and self.walk_to_range(frame,phase,dict(tiles,movement=spots),far,[shape],minimum_gap=2)

    def turn_to_softer(self,frame,phase,tiles,visible,target_kind,pp):
        """Everything within reach resists us, and a step or three away stands somebody who does not.

        At 04:20:15 on 2026-12-24 two Mega Drains on a Scyther took 4 of 60. A Vigoroth, who loses 24 to one Magical Leaf, stood
        two steps away behind Parasect."""
        mp=phase.mp(frame)
        if not mp or pp is None or self.softer_turn==self.turn or len(self.blocked)>=2 or not phase.own(frame):
            return False
        cards=[card for card in self.equipped if damage_card(card) and not self.bursts(card) and not card.disabled
               and card.cost and card.cost<=pp and self.unavailable_turn.get(card.slot)!=self.turn]
        cover=set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',()))
        strength=own_strength()
        def factor(card,foe):
            much=self.effectiveness(card,target_kind(foe))
            return 1 if much is None and not card.element and target_kind(foe) else much       # plain Attack has no type
        worth={(card.slot,foe):much*strength.get(key(card.name),50)*(pp//card.cost)
               for card in cards for foe in visible if (much:=factor(card,foe)) is not None}
        def best(tile):
            hits=[(worth.get((card.slot,foe)),factor(card,foe),foe) for card in cards for foe in visible
                  if (foe[0]-tile[0],foe[1]-tile[1]) in self.approach_offsets(card) and clear_shot(tile,foe,cover-{tile})]
            return None if any(hit[0] is None for hit in hits) else max(hits,default=None)
        now=best((0,0))
        # Unknown kinds are left to the usual order, and one that is nearly down is finished.
        if now is None or now[1]>.5 or (getattr(phase,'target_bar',lambda _:None)(now[2]) or 60)<=12:
            return False
        choices=[]
        for t in tiles['movement']:
            tile=t['u'],t['v']
            if t.get('covered') or tile in self.blocked|cover or not 0<distance((0,0),tile)<=mp:
                continue
            there=best(tile)
            if there and there[1]>=1 and there[0]>=2*now[0] and target_kind(there[2]) not in STURDY:
                choices.append((min(distance(tile,foe) for foe in visible)<2,-there[0],distance((0,0),tile),tile,(t['x'],t['y']),there[2]))
        if not choices:
            return False
        self.softer_turn=self.turn
        *_,tile,point,foe=min(choices)
        kind,other=target_kind(foe),target_kind(now[2])        # the step shifts all tiles
        after,moved=phase.step(frame,point,mp)
        phase.record("stepped to an opponent that does not resist us",tile=tile,foe=foe,kind=kind,instead=other,
                     beforeMP=mp,afterMP=after,confirmed=moved)
        if moved:
            self.failed.clear();self.blocked.clear();self.wounds.clear()
        else:
            self.blocked.add(tile)
        return True

    def leave_reach(self,frame,phase,tiles,visible,health,mp,target_kind):
        """The attacks of this turn are done: get out of a strong opponent's reach if the steps allow it.

        At 04:21:41 on 2026-12-24 one Wing Attack of a Scyther took 68 of 102. It had stood under a crown, seen by nobody."""
        if not mp or health is None or health>.7 or len(self.blocked)>=2 or not phase.own(frame):
            return False
        strong={foe for foe in visible if target_kind(foe) in STURDY}
        alive=sum(name in STURDY for name in getattr(phase,'roster_kinds',lambda:())())
        crowns={(t['u'],t['v']) for t in tiles['movement'] if t.get('covered')}
        unseen=alive>len(strong) and bool(crowns)
        threats=strong|(crowns if unseen else set())
        if not threats:
            return False
        cover=set(getattr(phase,'friendly_tiles',()))|set(visible)|self.shielding|set(tiles.get('solid',()))
        gap=lambda tile:min(distance(tile,foe) for foe in threats)
        choices=[]
        for t in tiles['movement']:
            tile=t['u'],t['v']
            if (t.get('covered') or tile in self.blocked|cover or not 0<distance((0,0),tile)<=mp
                    or min(distance(tile,foe) for foe in visible)<2):
                continue
            # Out of reach, or at least clearly farther from the crowns that may hide it.
            if gap(tile)>=THREAT>gap((0,0)) or unseen and not strong and gap(tile)>=min(THREAT,gap((0,0))+2):
                choices.append((max(0,THREAT-gap(tile)),max(0,gap(tile)-FAR),distance((0,0),tile),tile,(t['x'],t['y'])))
        if not choices:
            return False
        *_,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        phase.record("left a strong opponent's reach after the attacks",tile=tile,gap=gap(tile),unseen=unseen,health=round(health,3),
                     beforeMP=mp,afterMP=after,confirmed=moved)
        if moved:
            self.wounds.clear();self.retreated_turn=self.turn
        else:
            self.blocked.add(tile)
        return True

    def around_caster(self,card):
        """A status move that takes no aim, or one nobody has seen the range of yet."""
        if card.intent!='enemy_status':
            return False
        return key(card.name) not in MAX_KNOWN_RANGE and not self.known_offsets(card)-{(0,0)}

    def deadly(self,visible,phase,frame,target_kind):
        """Opponents beside us whose own type hits the one acting four times as hard, as Scyther's Flying does Parasect."""
        caster=(getattr(phase,'caster',lambda _:None)(frame) or "").removeprefix("Ally ")
        own=defender_types(caster)
        return {tile for tile in visible if distance((0,0),tile)==1 and (kind:=target_kind(tile))
                and max((multiplier(element,own) or 0 for element in defender_types(kind)),default=0)>=4
                and (getattr(phase,'target_bar',lambda _:None)(tile) or 60)>=(45 if self.poisoned[kind] else 30)}

    def paralyze_first(self,cards,visible,phase,frame,target_kind=lambda _:None):
        """Paralysis costs a boss whole turns. Three tries at most, and only one paralyzing move."""
        if not self.boss(phase,visible):
            spore=next((c for c in cards if key(c.name)=='stunspore'),None)
            if not spore or len(self.weakened-{self.personal_turn})>=2 or not self.deadly(visible,phase,frame,target_kind):
                return cards
            if NUMBED.search("\n".join(map(str,getattr(phase,'log',lambda _:())(frame) or ()))):
                self.weakened={-1,-2}
                return cards
            self.weakened.add(self.personal_turn)
            return [spore,*(c for c in cards if c is not spore)]
        if PARALYZED.search("\n".join(map(str,getattr(phase,'log',lambda _:())(frame) or ()))):
            self.weakened={-1,-2,-3}                       # the line scrolls out of the log, the paralysis stays
        if len(self.weakened-{self.personal_turn})>=3:
            return cards
        def ready(card):
            return key(card.name) in ("stunspore","thunderwave") and any(
                distance((0,0),tile)==1 if self.around_caster(card) else tile in self.known_offsets(card) for tile in visible)
        if any(map(ready,cards)):
            self.weakened.add(self.personal_turn)
        return sorted(cards,key=lambda card:not ready(card))

    @staticmethod
    def myself(frame):
        """Under which name the hits of our own battler are kept."""
        return "me "+str(frame.info.get("hud",{}).get("playerSpecies") or "")

    def own_turns(self,cards,visible,target_kind,strength,frame,pp):
        """What a turn of each own attack takes from each kind in reach, once the game showed any of it. {} for a kind without."""
        reach=[c for c in cards if damage_card(c) and self.known_offsets(c)&visible]
        if not strength or any(c.cost is None or key(c.name) not in strength for c in reach):
            return {}
        def once(card):
            return strength[key(card.name)]/max(1,6//max(1,card.cost))/(1.25 if key(card.name) in DRAINS else 1)
        found={}
        for kind in {target_kind(tile) for tile in visible}-{None}:
            factor=lambda card:1 if (much:=self.effectiveness(card,kind)) is None else much
            who=self.myself(frame)
            if any((MATE_HITS.get((who,key(c.name),kind)) or [0])[0]>=2 for c in reach):
                rows=per_turn(who,reach,kind,pp,factor,{key(c.name):once(c)*factor(c) for c in reach})
                found[kind]={move:row*(1.25 if move in DRAINS else 1) for move,row in rows.items()}
        return found

    def order_probes(self, cards, visible, target_kind=lambda _:None, strength=None, hurt=False, shown=None):
        """strength: what a full turn of each own move does before the target's types count, when the game showed it.

        In Happy Forest every hunted kind resists Grass, Scyther and Gloom twice. Plain Attack does more to those two
        than Mega Drain, while against Heracross a resisted Petal Dance still beats Attack."""
        strength=strength or {}
        def score(card):
            offsets=self.known_offsets(card)
            in_range=offsets&visible
            targets={(card.slot,target_kind(tile)) for tile in in_range}
            resisted=bool(targets) and targets<=self.resisted
            frequent_misses=bool(targets) and all(self.misses_by_kind[move]>=2
                              and self.misses_by_kind[move]>self.hits_by_kind[move] for move in targets)
            factors=[self.effectiveness(card,species) for _,species in targets]
            best=max((factor if factor is not None else 1 for factor in factors),default=1)
            rain_penalty=self.raining and card.element=='Fire'
            known=strength.get(key(card.name)) if compare else None
            gain=1
            if known is not None and hurt and key(card.name) in DRAINS:
                gain=1.5 if hurt is True else hurt      # about half of the damage comes back as health
                known*=gain
            if known is not None and measured and in_range and damage_card(card):
                turn=max(shown[target_kind(tile)].get(key(card.name),0) for tile in in_range)*gain
                return False,best==0,False,frequent_misses,False,rain_penalty,-turn
            if known is not None:
                return not in_range,best==0,False,frequent_misses,False,rain_penalty,-known*best
            return not in_range,best==0,card.intent=='enemy_status',frequent_misses,resisted or best<1,rain_penalty,-best
        # Compare numbers only when every attack that reaches somebody has one.
        compare=all(key(c.name) in strength for c in cards if damage_card(c) and self.known_offsets(c)&visible)
        # Measured numbers and those of the table have different scales, so every kind in reach needs measured ones.
        kinds={target_kind(tile) for c in cards if damage_card(c) for tile in self.known_offsets(c)&visible}
        measured=bool(shown and kinds) and all(shown.get(kind) for kind in kinds)
        return sorted(cards,key=score)

    def order_mate(self,cards,visible,target_kind,phase,frame,pp,health):
        """The partner's attacks that reach somebody, the one that does most first. Everything else keeps its place."""
        reach=[c for c in cards if damage_card(c) and self.known_offsets(c)&visible]
        if len(reach)<2 or any(c.cost is None for c in reach):
            return cards
        name=getattr(phase,'caster',lambda _:None)(frame)
        def factor(kind):
            return lambda card:1 if (much:=self.effectiveness(card,kind)) is None else much
        worth=Counter()
        for tile in visible:
            here=[c for c in reach if tile in self.known_offsets(c)]
            kind=target_kind(tile)
            power=mate_strength(name,reach,kind,pp,factor(kind))
            if not power:
                return cards
            for card in here:
                heal=1 if health is None or health>=.68 or key(card.name) not in DRAINS else 1.5 if health>=.6 else 2
                hits,misses=self.hits_by_kind[card.slot,kind],self.misses_by_kind[card.slot,kind]
                worth[card.slot]=max(worth[card.slot],power[key(card.name)]*heal*(hits+2)/(hits+misses+2))
        # Whatever the order before said about misses and refused types stays: only attacks it put in a row change places.
        order=iter(sorted(reach,key=lambda c:-worth[c.slot]))
        return [next(order) if c in reach else c for c in cards]

    def open_for_seed(self,tile,visible,target_kind):
        """Whether Leech Seed can do anything there. On 2026-12-24 at 03:49:59 a Scyther got it that carried it already."""
        kind=target_kind(tile)
        if len(visible)==1 and self.seed_heard is not None and self.personal_turn-self.seed_heard<=1:
            return False                      # the other one of ours has just done it, and the first effect comes a round later
        return self.seedable(kind) and not (kind and self.sapped[kind]>=sum(target_kind(t)==kind for t in visible))

    def resolve_pending_hit(self,frame,phase,turn,identity,ally):
        """Match a delayed HP change on an already acquired same-turn frame."""
        if self.pending_cast_receipt:
            pending=self.pending_cast_receipt
            later_log=phase.log(frame)
            changes=changed_lines(pending['log'],later_log)
            if (ally and pending['ally'] and getattr(phase,'last_stand',False) and pending.get('bar') is not None
                    and not any(str(row).strip()=='1' for row in changes)
                    and next(cast_lines(pending['log'],later_log,pending['move'],ally=True,caster=pending['caster']),None)):
                # The log names the attack a turn late there.
                card=next((c for c in self.equipped if c.slot==pending['slot']),None)
                if card:
                    self.dealt[pending['kind'],pending['bar']]+=round(self.lone_hit(card,pending['kind'],phase,frame) or 0)
                pending['bar']=None
            if any(SELF_HURT.match(row.strip()) for row in changes):
                phase.record('hurt itself in confusion',slot=pending['slot']+1,move=pending['move'],tile=pending['tile'])
                self.failed.discard(pending['slot'])
                self.pending_cast_receipt=None
                return
            if (turn!=pending['turn'] or pending['owner']!=identity or pending['ally']!=ally
                    or sum(bool(CAST.search(row)) for row in changes)>1):
                phase.record("equipped move effect could not be attributed",
                             slot=pending['slot']+1,move=pending['move'],tile=pending['tile'])
                if pending.get('under_tree') and sum(phase.reds(frame))>=sum(pending['before']):
                    self.dead.add(pending['tile'])      # PP alone proves nothing there: it may have hit the tree's tile
                self.pending_cast_receipt=None
            elif (late:=receipts(pending['before'],phase.reds(frame),pending['log'],later_log,pending['move'],
                                 ally=ally,caster=pending['caster'])):
                self.failed.discard(pending['slot'])
                self.note_hit(pending.get('kind'),pending['before'],phase.reds(frame))
                if card:=next((c for c in self.equipped if c.slot==pending['slot']),None):
                    self.note_mate(pending['caster'] if ally else self.myself(frame),card,pending.get('kind'),pending['before'],phase.reds(frame))
                phase.record("confirmed equipped move",slot=pending['slot']+1,
                             move=late,tile=pending['tile'],before=pending['before'],
                             after=phase.reds(frame),delayed=True)
                self.pending_cast_receipt=None

    def act(self,frame,turn,foes,phase):
        """Try one move against a confirmed target, then one legal approach tile."""
        self.end_reason=""
        boundary=getattr(phase,"boundary",None)
        if boundary:
            frame=boundary.plan(self,frame,phase,turn,foes)
            if frame is None:
                self.end_reason="waiting for control confirmation"
                return False
        if not phase.own(frame):
            self.end_reason="player turn not verified"
            return False
        if getattr(phase,"late_walk",lambda _:False)(frame) is True:
            # We stand somewhere else than the plan thinks: measure everybody again.
            self.failed.clear()
            self.blocked.clear()
            self.wounds.clear()
            self.end_retry_pp.clear()
            self.partner_tile=None
            return True
        if self.sleeping(frame,phase,turn):
            self.end_reason=self.held_by
            return False
        self.observe_personal_turn(turn)
        if foes and hasattr(phase,"bind_targets"):
            phase.bind_targets(frame)
        ally=getattr(phase,'actor',None)=='ally'
        verified_profile=bool(frame.info.get('hud',{}).get('combatProfile'))
        origin=grid_origin(CASTER)
        visible={tile for tile in foes if tile!=(0,0)}
        if turn!=self.turn:
            self.selected=None
            self.pending_aim=None
            self.selection_owner=None
            self.failed_probe=None
            self.unpainted_probes.clear()
            self.last_selected=None
            self.end_cancel_sent=False
            self.dead_selects=0
            self.end_retry_pp.clear()
            self.empty_rechecks.clear()
            self.unsettled_checks.clear()
            self.cancel_attempts=0
            self.turn=turn
            self.refused.clear()
            self.failed.clear()
            self.blocked.clear()
            self.partner_tile=None
            self.turn_started=time.monotonic()
            self.wounds.clear()
            self.pp_ceiling=None
            self.pp_ceiling_until=0
        pp=self.available_pp(frame,phase)
        if (ally and verified_profile and pp==0 and self.pp_ceiling is None and
                self.turn_started is not None and time.monotonic()-self.turn_started<1.8):
            self.end_reason="waiting for the partner's turn balance to refresh"
            return False
        if verified_profile and not ally and pp is None:
            self.end_reason="current PP could not be verified"
            return False
        if self.refused:
            # Twice nobody was found on this tile with a fresh picture each time: go for the others.
            left=phase.mp(frame)
            visible={tile for tile in visible if self.refused[tile,left]<2} or visible
        # Three of Roselia's turns were lost on 2026-12-23 from 19:46: every card was clicked on the same tile under a tree,
        # without effect, while two others stood beside her in the open.
        self.dead&=set(foes)
        visible=visible-self.dead or visible
        # On 2026-12-24 at 03:11:00 two cards were opened for a Pachirisu straight behind one that stood under a crown.
        self.shielding=self.dead-visible
        # Under the middle of a crown no click reaches the tile. Go for the others at once.
        sheltered=set(getattr(phase,'sheltered',lambda *_:())(frame,visible))
        if visible-sheltered:
            self.shielding|=sheltered&visible
        crowned=visible&sheltered
        visible,sheltered=(visible-sheltered,False) if visible-sheltered else (visible,bool(sheltered))
        tiles=phase.footprint(frame,origin)
        select=getattr(phase,"select_card",lambda card:phase.click(*card.point))
        cancel=getattr(phase,'cancel_card',select)
        if tiles["aim"]:
            if self.pending_aim is not None:
                pending,owner,at=self.pending_aim
                self.pending_aim=None
                actor=getattr(phase,'subject',lambda _:None)(frame)
                if (owner is not None and actor==owner and time.monotonic()-at<=2.5 and
                        pending in getattr(phase,'read_cards',loadout)(frame)):
                    self.selected=pending
                    self.selection_owner=owner
                    phase.record('recovered delayed automatic aim',slot=pending.slot+1,move=pending.name)
            if self.selected is None and boundary:
                own=boundary.reclaim(getattr(phase,'read_cards',loadout)(frame),turn)
                if own:
                    self.selected=self.last_selected=own
                    self.selection_owner=getattr(phase,'subject',lambda _:None)(frame)
                    phase.record('closing our own card that is still open',slot=own.slot+1,move=own.name)
            if self.selected is None:
                self.last_selected=None
                self.end_reason=MANUAL_AIM
                if self.manual_turn!=turn:
                    self.manual_turn=turn
                    phase.record('leaving a card open that this client did not open',turn=turn)
                return False  # Leave manually armed cards alone.
            if (self.selection_owner is not None and
                    getattr(phase,'subject',lambda _:None)(frame)!=self.selection_owner):
                self.selected=self.last_selected=None
                self.end_reason=MANUAL_AIM
                return False
            frame,tiles=self.clear_selection(phase,origin,cancel)
            if tiles is None:
                return False
            if tiles['aim']:
                return self.cancel_attempts<3  # Continue checking instead of spending the turn on cancellation.
        elif boundary:
            boundary.floor_clear()
        self.pending_aim=None
        self.selected=None
        self.cancel_attempts=0
        read_cards=getattr(phase,'read_cards',loadout)
        subject=getattr(phase,'subject',lambda _:None)
        identity=subject(frame)
        self.resolve_pending_hit(frame,phase,turn,identity,ally)
        health=phase.health(frame)
        centered_partner=ally and getattr(phase,'centered_partner',lambda _:False)(frame)
        if centered_partner:
            self.partner_tile=(0,0)
        # A native partner panel sometimes retains its previous PP and zero MP
        # even after the new turn paints several legal movement tiles. Probe
        # one direct attack, then require its new aim paint and a live opponent.
        stale_balance=(centered_partner and verified_profile and identity is not None
                       and self.partner_probe_turn!=turn and self.pp_ceiling is None
                       and pp is not None and pp<3 and phase.mp(frame)==0
                       and len(tiles['movement'])>=2 and bool(visible)
                       and not any(c.cost is not None and c.cost<=pp and not c.disabled for c in read_cards(frame)))
        if stale_balance:
            displayed_pp=pp
            pp=None
        self.observe_weather(getattr(phase,'log',lambda _:())(frame) or ())
        if not ally:
            self.observe_bait(turn,phase,visible,health)
        if not ally and health is not None:
            if turn!=self.health_turn:
                self.last_volley_loss=max(0,(self.last_health if self.last_health is not None else health)-health)
                self.health_turn=turn
            self.last_health=health
        cards=self.cards(frame,turn,pp,health,read_cards,
                         subject=identity or (('ally',turn) if ally else None),
                         record=getattr(phase,'record',None) if verified_profile else None)
        if self.last_cast:
            previous_turn,slot,kind,prior_log=self.last_cast
            self.last_cast=None
            if previous_turn==turn:
                self.observe_type_effect(slot,kind,changed_lines(prior_log,phase.log(frame)))
        # One round of his takes more than Synthesis gives, so it only goes out when no attack is possible.
        racing=any(race(getattr(phase,'target_kind',lambda _:None)(foe)) for foe in visible)
        if health is not None and health<=.34 and not racing and not getattr(phase,'rolling',None) and any(card.intent=='self_heal' for card in cards):
            if self.try_support(turn,phase,emergency=True):
                return True
        elif not racing and any(card.intent=='self_heal' for card in cards) and (upto:=self.heal_up(phase,frame,health)):
            if self.try_support(turn,phase,emergency=True,upto=upto):
                self.heals.append(health)
                phase.record('healing while one weak opponent is left',health=round(health,2))
                return True
        if not visible:
            self.end_reason=NO_VISIBLE_TARGET
            if self.unseen is None or self.unseen[0]!=turn:
                self.unseen=turn,time.monotonic()
            return False
        self.unseen=None
        if verified_profile and health is not None and getattr(phase,'confused',lambda:False)():
            left=health
            if self.self_hurt and self.self_hurt[0]==turn:
                left=min(left,self.self_hurt[1])      # The bar can still be dropping.
            guarded=getattr(phase,'mate',lambda _:None)(frame)
            if left<=(WEAK if guarded and guarded>=.5 else SELF_HIT):
                # Our own attack could finish us. Step out of reach first. When
                # cornered, an attack that may heal is better than waiting.
                near=min(distance((0,0),tile) for tile in visible)
                if self.retreated_turn!=turn and self.retreat(frame,phase,tiles,visible,left,phase.mp(frame),group_pressure=True,protect=True):
                    return True
                if self.retreated_turn==turn or near>2:
                    self.end_reason=HOLD_CONFUSED
                    return False
        if self.bait_position and self.bait_position[0]==turn and self.bait_attempts and pp:
            _,gap,prior_health,count=self.bait_position
            if (len(visible)==count and gap==min(distance((0,0),tile) for tile in visible)
                    and prior_health==health and not self.ranged_offsets()&visible):
                self.end_reason=HOLD_FOR_APPROACH
                return False
        shapes=[]
        probed_offsets=set()
        reason="insufficient PP for an equipped attack"
        if pp!=0:
            solo=getattr(phase,'solo',lambda _:False)
            alone=not ally and solo(frame)
            friends=set(getattr(phase,'friendly_tiles',()))
            expected=getattr(phase,'friendly_count',0)
            # Room for an attack of unknown size: everyone of ours is placed, and not next to an opponent.
            room=len(friends)>=expected and all(distance(friend,foe)>2 for friend in friends for foe in visible)
            near=self.burst_ready(visible,friends,expected)
            forced=self.note_forced(phase,getattr(phase,'log',lambda _:())(frame) or ())
            equipped=[card for card in self.equipped if
                      (near and not card.disabled and card.cost is not None if self.bursts(card) else can_select(card,alone,room))]
            only=next((c for c in self.equipped if forced and key(c.name)==forced[0]),None)
            if only is not None and self.bursts(only) and self.unavailable_turn.get(only.slot)!=turn:
                if not near:
                    if len(friends)>=expected and self.burst_step(frame,phase,tiles,visible,friends):
                        return True
                    if forced[2]==self.personal_turn:
                        self.end_reason=HOLD_LOCKED
                        return False
                else:
                    equipped=cards=[only]
            elif only is not None and forced[2]==self.personal_turn:
                if self.unavailable_turn.get(only.slot)==turn:
                    self.end_reason="insufficient PP for an equipped attack"
                    return False
                equipped=[card for card in equipped if card is only or card.slot==only.slot]
            for card in self.equipped:
                if self.bursts(card):
                    continue
                if card.name and not card.disabled and key(card.name) not in self.skipped and card not in equipped \
                        and card.intent not in {'self_boost','self_heal','enemy_status'}:
                    self.skipped.add(key(card.name))
                    phase.record('equipped move not usable yet',slot=card.slot+1,move=card.name,intent=card.intent,
                                 readable=bool(index().resolve(card.name) and card.cost is not None),room=room)
            if expected>len(friends):
                # Selecting first and waiting for an aim veto loses ownership
                # of the overlay. Prefer a verified focused move or walk/pass.
                equipped=[card for card in equipped if location_safe(card,friends,expected)]
            # It ties us to one move for turns and confuses us afterwards, so any other attack that reaches somebody comes first.
            cards=[card for card in cards if card in equipped]
            if not equipped:
                reason=NO_SAFE_CARDS
            elif any(pp is None or c.cost<=pp for c in equipped):
                # A failed probe or rejected cooldown isn't a shortage of PP.
                reason=NO_HIGHLIGHTED_TARGET
            target_kind=getattr(phase,'target_kind',lambda _:None)
            if crowned and verified_profile and not self.encored:
                choice=self.around_a_crown(frame,phase,tiles,visible-crowned,crowned,pp)
                if choice=="walked":
                    return True
                if choice:
                    # Fired where we stand, so whoever is under the crown counts as the one it is for.
                    visible,sheltered,cards=set(crowned),True,[choice]
                    equipped=[card for card in self.equipped if card in equipped or card is choice]
                elif self.fired_at_crown==self.personal_turn and self.lure_out(frame,phase,tiles,visible|crowned):
                    return True               # at 04:34:31 a Gloom followed into the open, and Roselia hit it the turn after
            # Sing and Stun Spore work around the caster and fire on selection.
            # Cast with nobody near, they spent the whole turn on nothing.
            cards=[card for card in cards if not self.around_caster(card)
                   or (any(distance((0,0),spot)==1 for spot in visible)
                       and (key(card.name)=='sing' or not any(distance((0,0),friend)==1 for friend in friends)))]
            # One behind somebody else does not count: at 04:20:15 on 2026-12-24 a Vigoroth behind Parasect made two Mega Drains look
            # good that could only reach a Scyther, while Magical Leaf reached another Vigoroth.
            cover=set(friends)|set(visible)|self.shielding|set(tiles.get('solid',()))
            hittable={foe for foe in visible if clear_shot((0,0),foe,cover-{(0,0)})} or visible
            if ally and not centered_partner:
                hittable=visible
            cards=self.order_probes(cards,hittable,target_kind,{} if ally else own_strength(),
                                    health is not None and health<.68,
                                    None if ally else self.own_turns(cards,hittable,target_kind,own_strength(),frame,pp))
            if ally:
                cards=self.order_mate(cards,hittable,target_kind,phase,frame,pp,health)
            cards=self.wrap_order(cards,frame,phase,visible)
            # Prefer the user's drain tactic while a confirmed opponent is
            # reachable. A resisted hit can still heal; never override an
            # immunity, failed slot, resource gate or the live paint.
            if not ally:
                cards=self.order_drains(cards,visible,target_kind)
            if ally and getattr(phase,'last_stand',False):
                self.alone_since=self.alone_since or self.personal_turn
                # Roselia fainted. The game ended such fights about 20 seconds or two turns of Parasect's later, so only damage counts.
                hits=[card for card in cards if damage_card(card)]
                cards=sorted(hits,key=lambda card:-max(1 if (much:=self.effectiveness(card,target_kind(foe))) is None else much for foe in visible)
                             *own_strength().get(key(card.name),50)*((pp or 6)//max(1,card.cost or 6)))
                cards=self.order_mate(hits,visible,target_kind,phase,frame,pp,None) or cards
            else:
                racing=any(race(target_kind(foe)) for foe in visible)
                # Giga Drain hits him four times as hard. A seed or spores of the partner's would only cost that attack.
                hard=[card for card in cards if ally and racing and damage_card(card) and (pp is None or card.cost<=pp)
                      and any((self.effectiveness(card,target_kind(foe)) or 0)>=2 for foe in self.known_offsets(card)&visible)]
                if not hard:
                    cards=self.paralyze_first(self.seed_first(cards,visible,phase),visible,phase,frame,target_kind)
                if racing:
                    cards=[*hard,*(card for card in cards if card not in hard)] if hard else self.seed_first(cards,visible,phase)
            cards=self.poison_first(cards,visible,phase,target_kind,pp,frame)
            if not ally and not self.encored and self.walk_to_poison(frame,phase,tiles,visible):
                return True
            if (verified_profile and not ally and not self.encored and not forced and not sheltered and not self.poison_targets
                    and self.turn_to_softer(frame,phase,tiles,visible,target_kind,pp)):
                return True
            cards=[card for card in cards if key(card.name)!='leechseed' or
                   any(self.open_for_seed(tile,visible,target_kind) for tile in visible)]
            if self.encored and self.personal_turn-self.encored[1]<=1:
                cards=sorted(cards,key=lambda card:key(card.name)!=self.encored[0])
            elif self.encore_heard==self.personal_turn and self.last_used:
                # Asking with the others first cost Parasect a whole turn on 2026-12-27 at 01:01:39.
                cards=sorted(cards,key=lambda card:key(card.name)!=self.last_used)
            if sheltered:
                cards=[card for card in cards if self.bursts(card) or self.around_caster(card)]
                if not cards:
                    phase.record("no click reaches the opponent under a crown",targets=sorted(visible))
                    if self.get_away(frame,phase,tiles,visible,health) or self.lure_out(frame,phase,tiles,visible):
                        return True
                    spot=turn,phase.mp(frame)
                    self.under_crown={spot:self.under_crown.get(spot,0)+1}
                    self.end_reason=NO_HIGHLIGHTED_TARGET
                    return False
            cards=sorted(cards,key=lambda c:self.bursts(c) and any(
                damage_card(o) and not self.bursts(o) and self.approach_offsets(o)&visible for o in cards))
            # Both battle loops call try_support after attack and movement
            # options are exhausted. Never run a second, separate boost cast.
            if stale_balance:
                cards=[c for c in cards if damage_card(c) and self.known_offsets(c)&visible][:1]
                if cards:
                    self.partner_probe_turn=turn
                    phase.record('checking stale partner balance against live attack paint',pp=displayed_pp,
                                 legalSteps=len(tiles['movement']),slot=cards[0].slot+1)
            if cards:
                reason=NO_HIGHLIGHTED_TARGET
            direct_cards=[card for card in cards if damage_card(card)]
            # A complete range estimate can rule out an impossible selection.
            # The fresh red mask and an occupied tile are still mandatory.
            if (verified_profile and (not ally or centered_partner) and direct_cards
                    and len(direct_cards)==len(cards)
                    and all(key(c.name) in MEASURED_ATTACKS for c in cards)):
                full=[self.approach_offsets(c) for c in cards]
                if not any(s & visible for s in full):
                    if self.walk_to_range(frame,phase,tiles,visible,full,attack=True):
                        return True
                    phase.record("no reachable attack this turn",mp=phase.mp(frame),
                                 targets=sorted(visible),moves=[c.name for c in cards])
                    self.end_reason=HOLD_OUT_OF_REACH if self.personal_turn in self.kept_back else NO_HIGHLIGHTED_TARGET
                    return False
                cover=(set(getattr(phase,'friendly_tiles',()))|visible|self.shielding|set(tiles.get('solid',())))-{(0,0)}
                if (not any(clear_shot((0,0),foe,cover) for s in full for foe in s & visible)
                        and self.walk_to_range(frame,phase,tiles,visible,full)):
                    # Someone stands in the line of fire. Step to a clear shot
                    # before opening a card that cannot reach.
                    return True
                cards=[c for c,s in zip(cards,full) if s & visible]
            # Status moves may reach farther. Before spending the whole PP
            # balance on one, try a legal step that enables direct damage now.
            # Keep probing unseen attacks and never infer a valid target here.
            if (verified_profile and not ally and direct_cards and len(direct_cards)<len(cards)
                    and all(key(card.name) in COMPLETE_ATTACK_SHAPES for card in direct_cards)):
                hit_shapes=[self.known_offsets(card) for card in direct_cards]
                if not any(shape & visible for shape in hit_shapes):
                    reachable=[step for step in tiles['movement']
                               if any((u-step['u'],v-step['v']) in shape
                                      for u,v in visible for shape in hit_shapes)]
                    # A melee-only starter cannot deal damage from a two-tile
                    # standoff. Require a safe gap only for actual ranged options.
                    desired_gap=2 if any(distance((0,0),p)>1 for shape in hit_shapes for p in shape) else 1
                    if reachable and self.walk_to_range(frame,phase,dict(tiles,movement=reachable),
                                                        visible,hit_shapes,minimum_gap=desired_gap):
                        return True
                    # The longest observed card in this exact set was Charm
                    # at three. Move first when even Charm is too far away.
                    # Re-scan the board and the cards after the step.
                    if ({key(c.name) for c in cards}=={'attack','thundershock','charm','tailwhip'}
                            and min(distance((0,0),p) for p in visible)>3
                            and self.walk_to_range(frame,phase,tiles,visible,hit_shapes,minimum_gap=2)):
                        return True
            # Without the drains here, Parasect sent a seed from three tiles away and stepped closer with too little PP left for
            # Leech Life, which one or two steps would have brought into range: 2026-12-31, 17:04:32, 17:06:53 and 17:12:16.
            # A boss lives long enough for the seed to pay off first.
            if (centered_partner and direct_cards and
                    all(key(card.name) in (COMPLETE_ATTACK_SHAPES if self.boss(phase,visible) else COMPLETE_ATTACK_SHAPES|MEASURED_ATTACKS)
                        for card in direct_cards)):
                direct_shapes=[self.approach_offsets(card) for card in direct_cards]
                # Somebody in range behind one of ours is out of reach: 2026-12-31 18:24:50, two cards were opened for a Scyther
                # behind Roselia, a seed followed, and Leech Life on the Chansey was one step away.
                cover=(set(getattr(phase,'friendly_tiles',()))|visible|self.shielding|set(tiles.get('solid',())))-{(0,0)}
                if not any(clear_shot((0,0),foe,cover) for shape in direct_shapes for foe in shape & visible):
                    if self.open_ranged_move(frame,phase,tiles,visible,cards,direct_shapes):
                        return True
                    if self.ranged_now:
                        cards=[card for card in cards if not damage_card(card)]
                    elif self.walk_to_range(frame,phase,tiles,visible,direct_shapes,attack=True):
                        return True
            shapes=[offsets for card in cards if (offsets:=self.known_offsets(card))]
            # A short-range card may be known before the second card has ever
            # painted its range. Check that card before committing movement.
            closest=min(distance((0,0),tile) for tile in visible)
            # Use the measured footprint before a broad guide estimate. A
            # previously observed range is stronger evidence than the catalog
            # maximum and keeps us from selecting a move while still too far
            # away. Unknown cards do not block movement toward a known attack.
            measured_ranges=[max((abs(offset[0])+abs(offset[1]) for offset in shape),default=0)
                             for shape in shapes]
            catalog_ranges=[MAX_KNOWN_RANGE[key(card.name)] for card in cards
                            if key(card.name) in MAX_KNOWN_RANGE]
            known_reach=max(measured_ranges+catalog_ranges,default=None)
            # Don't walk past a newly learned ranged attack to reach an
            # older melee card before seeing the new card's own paint.
            range_known=(known_reach is not None and closest>known_reach and
                         all(self.known_offsets(c) or key(c.name) in MAX_KNOWN_RANGE
                             for c in cards if damage_card(c)))
            # Every card counts with its whole range when a position is chosen. The attack itself still needs the
            # game's painted target tiles.
            movement_shapes=([offsets for card in cards
                              if (offsets:=(self.approach_offsets if damage_card(card) else self.known_offsets)(card))]
                             or [offsets for card in cards if (offsets:=self.approach_offsets(card))])
            exact_miss=(bool(cards) and all(key(card.name) in COMPLETE_ATTACK_SHAPES for card in cards)
                        and not any(shape & visible for shape in shapes))
            if (not ally or centered_partner) and movement_shapes and (range_known or exact_miss):
                if verified_profile and self.wait_at_range(frame,turn,phase,tiles,visible,health,pp,target_kind):
                    return False
                # Every move counts, whatever the loadout. On 2026-12-24 at 10:14:10 Parasect walked three tiles towards a
                # Pachirisu and stood four away, although Leech Seed would have reached him after two.
                direct_shapes=[self.approach_offsets(card) for card in cards if damage_card(card)]
                if direct_shapes and self.open_ranged_move(frame,phase,tiles,visible,cards,direct_shapes):
                    return True
                if self.ranged_now:
                    cards=[card for card in cards if not damage_card(card)]
                elif self.walk_to_range(frame,phase,tiles,visible,direct_shapes if direct_shapes and self.opens_under_a_crown(
                        frame,phase,tiles,visible,direct_shapes,phase.mp(frame)) else movement_shapes,attack=True):
                    return True
            for card in cards:
                if self.dead_selects>=4:
                    # No card opens. The game is waiting for someone else, so
                    # selecting again only uses up the turn.
                    phase.record("cards do not open this turn",tries=self.dead_selects)
                    break
                # A longer status move in the same loadout does not extend
                # the range of a melee attack. This also applies to a verified
                # centered partner after a blocked approach.
                if (verified_profile and (not ally or centered_partner)
                        and key(card.name) in MEASURED_ATTACKS
                        and not self.approach_offsets(card)&visible):
                    continue
                limit=PROBE_LIMIT.get(key(card.name))
                if (limit is not None and (not ally or centered_partner)
                        and closest>limit and not (self.known_offsets(card)&visible)):
                    continue
                adjacent=key(card.name)=='strugglebug'
                if adjacent and ((ally and not centered_partner) or not self.known_offsets(card)&visible):
                    continue
                if verified_profile and card.cost is not None and not stale_balance:
                    current_pp=self.available_pp(frame,phase)
                    if current_pp is not None and current_pp<card.cost:
                        continue
                get_log=getattr(phase,'log',lambda _:[])
                prior_log=get_log(frame)
                prior_health=phase.reds(frame) if adjacent else None
                phase.checked_select=frame
                select(card)
                self.dead_selects+=1
                # The boundary can reject a stale frame without sending input.
                # Reserve the slot only once the client's select has returned.
                self.failed.add(card.slot)
                self.last_selected=card
                self.end_cancel_sent=False
                self.pending_aim=(card,identity,time.monotonic())
                # The browser snapshot and native click run on separate queues.
                # Wait for a painted frame; return immediately once it is seen.
                def rejected(current):
                    for line in changed_lines(prior_log,get_log(current)):
                        lock=CARD_LOCKED.search(line) or ENCORED.search(line)
                        if ONLY_USE.search(line):
                            return True
                        if (sleep_answer(line,getattr(phase,"actor","me")) or frozen_answer(line,getattr(phase,"actor","me")) or PP_REJECTED.search(line) or MOVING_REJECTED.search(line) or
                                TURN_REJECTED.search(line) or cooling_message([line],card) or
                                (lock and key(lock[1])==key(card.name))):
                            return True
                    return False
                # Some servers deliver the red grid after the old 750 ms
                # deadline. Maintain proof of the actual selected card across
                # the intervening empty frames. Stop on the first paint or
                # rejection and leave time to verify the occupant before expiry.
                lease=getattr(boundary,"armed",None)
                guarded=verified_profile and lease is not None and damage_card(card) and not adjacent
                def await_reply(current):
                    if rejected(current):
                        return True
                    if guarded:
                        if not boundary.armed or time.monotonic()>=lease.deadline-.50:
                            return True
                        boundary.painted(current,phase,foes)
                    return False
                highlighted,policy=await_footprint(phase,origin,True,1.85 if guarded else .75 if verified_profile else .33,
                                                   reject=await_reply if verified_profile else None)
                if policy is None:
                    return False
                self.pending_aim=None
                replies=changed_lines(prior_log,get_log(highlighted))
                if not policy['aim'] and boundary:
                    boundary.disarm(card)
                elif policy["aim"] and boundary and hasattr(boundary,"painted"):
                    boundary.painted(highlighted,phase,foes)
                if (not policy["aim"] and fresh_sleep(replies,getattr(phase,"actor","me")) and
                        self.sleep_denied(highlighted,phase,turn,identity,get_log(highlighted))):
                    return False
                if not policy["aim"] and (enough:=self.still_frozen(highlighted,phase,turn,identity,replies)) is not None:
                    if enough:
                        return False
                    frame=highlighted
                    continue
                if any(TURN_REJECTED.search(line) for line in replies):
                    self.selected=self.last_selected=None
                    self.end_reason="game rejected the turn"
                    return False
                only=next((match[1] for line in reversed(replies) if (match:=ONLY_USE.search(line))),None)
                if only and not policy["aim"] and key(only)!=key(card.name):
                    self.forced=key(only),self.personal_turn,self.personal_turn
                    self.forced_log=list(get_log(highlighted))
                    self.dead_selects=0
                    self.selected=self.last_selected=None
                    phase.record('the game allows only one move',refused=card.name,only=only)
                    if any(key(c.name)==key(only) for c in self.equipped):
                        return True            # plan again with that move alone
                    self.end_reason=HOLD_LOCKED
                    return False
                if not policy["aim"] and any((match:=ENCORED.search(line)) and key(match[1])==key(card.name) for line in replies):
                    self.unavailable_turn[card.slot]=turn
                    self.encored=(self.last_used,self.encored[1] if self.encored and self.encored[0]==self.last_used
                                  and self.personal_turn-self.encored[1]<=2 else self.personal_turn)
                    self.dead_selects=0
                    self.selected=self.last_selected=self.pending_aim=None
                    phase.record("only the last move works after Encore",refused=card.name,last=self.last_used)
                    return True                # plan again, with that move first
                locked=any(key(match[1])==key(card.name) for line in replies
                           if (match:=CARD_LOCKED.search(line)))
                if locked or cooling_message(replies,card):
                    self.unavailable_turn[card.slot]=turn
                    if locked:
                        self.note_lock(card,next(int(match[2]) for line in replies if (match:=CARD_LOCKED.search(line))
                                                 and key(match[1])==key(card.name)))
                    self.selected=self.last_selected=None
                    phase.record('game reports card unavailable for this turn',slot=card.slot+1,move=card.name)
                    if policy["aim"]:
                        self.end_reason=MANUAL_AIM
                        return False
                    frame=highlighted
                    continue
                if self.status_on_selection(highlighted,phase,card,prior_log,turn,pp):
                    return True
                if self.check_adjacent_effect(highlighted,phase,card,prior_log,turn,pp,prior_health):
                    return True
                if not policy["aim"]:
                    if any(MOVING_REJECTED.search(line) for line in replies):
                        self.failed.discard(card.slot)
                        self.unpainted_probes.pop(card.slot,None)
                        self.selected=self.last_selected=self.pending_aim=None
                        phase.record("move rejected while battler was moving; retrying after pause",
                                     slot=card.slot+1,move=card.name)
                        # Reacquiring the live board is already a movement
                        # check. Avoid adding another 300 ms to the recovery.
                        time.sleep(.045)
                        return True
                    if any(PP_REJECTED.search(line) for line in replies):
                        self.reject_unaffordable(card,turn,phase)
                        return True
                    if verified_profile:
                        self.unpainted_probes[card.slot]+=1
                        if self.unpainted_probes[card.slot]>=2:
                            self.unavailable_turn[card.slot]=turn
                        phase.record("equipped card did not show a targeting overlay",slot=card.slot+1,move=card.name)
                        if damage_card(card) and self.known_offsets(card)&visible:
                            self.failed_probe=dict(slot=card.slot+1,move=card.name,aim=[])
                    continue
                self.unpainted_probes.pop(card.slot,None)
                self.dead_selects=0
                self.selected=card
                self.selection_owner=identity
                footprint={(tile['u'],tile['v']):(tile['x'],tile['y']) for tile in policy['aim']}
                anchor=caster_from_highlight(card.name,footprint) if ally and not centered_partner else (0,0)
                if ally and anchor is not None:
                    self.partner_tile=anchor
                move_id=index().resolve(card.name) if card.name else None
                previous_shape=self.shapes.get(move_id,set())
                offsets={(u-anchor[0],v-anchor[1]) for u,v in footprint} if anchor is not None else set()
                new_tiles=offsets-previous_shape
                known_shape=set(offsets)
                if move_id and offsets:
                    # One live mask replaces another. Do not mix wall-clipped shapes.
                    self.shapes[move_id]=known_shape
                if damage_card(card):
                    probed_offsets.update(self.known_offsets(card))
                if new_tiles and card.name:
                    phase.record("equipped move range observed",slot=card.slot+1,move=card.name,
                                 tiles=sorted(known_shape))
                if set(footprint)=={(0,0)} and (self.bursts(card) or self.around_caster(card)):
                    friends=set(getattr(phase,'friendly_tiles',()))
                    if (self.burst_ready(visible,friends,getattr(phase,'friendly_count',0)) if damage_card(card)
                            else any(distance((0,0),foe)==1 for foe in visible)):
                        if self.cast_around(phase,card,prior_log,turn,pp,visible):
                            return True
                possible=footprint.keys() & visible
                self.seen_paint[card.slot]=(turn,phase.mp(highlighted),frozenset(visible),frozenset(footprint))
                shape_name=aim_shape(card)
                friendly_tiles=set(getattr(phase,'friendly_tiles',()))
                friendly_count=max(getattr(phase,'friendly_count',0),
                                   sum(side=='green' for side,_,_ in gauges(highlighted))-1)
                safe_possible={tile for tile in possible if
                               location_safe(card,friendly_tiles,friendly_count) and
                               not risks_ally(shape_name,tile,anchor,friendly_tiles,friendly_count)}
                if possible and not safe_possible:
                    phase.record('area attack skipped near ally; trying another move',
                                 slot=card.slot+1,move=card.name or None,
                                 allies=sorted(friendly_tiles),shape=shape_name)
                possible=safe_possible
                if key(card.name)=='toxic':
                    possible={tile for tile in possible if tile in self.poison_targets}
                if key(card.name)=='leechseed':
                    possible={tile for tile in possible if self.open_for_seed(tile,visible,target_kind)}
                under_tree={(tile['u'],tile['v']) for tile in policy['aim'] if tile.get('inferred')}
                prior_damage=self.learned.get(card.slot,('',0))[1]
                area_move=shape_name in {'area of attack','cube','diamond','swipe','self/cube'}
                def enemies_hit(center):
                    if not area_move:
                        return 1 if center in visible else 0
                    radius=2 if shape_name in {'cube','diamond','self/cube'} else 1
                    return sum(1 for foe in visible
                               if abs(foe[0]-center[0])+abs(foe[1]-center[1])<=radius)
                def known_bar(spot):
                    bar=getattr(phase,"target_bar",lambda _:None)(spot)
                    bar=bar if bar is not None else self.wounds.get(spot)
                    return max(1,bar-self.dealt[target_kind(spot),bar]) if last_stand and bar else bar
                last_stand=ally and getattr(phase,'last_stand',False)
                def in_time(spot):
                    """What this card takes from him in the turns the game still gives Parasect after Roselia fainted."""
                    part=self.lone_hit(card,target_kind(spot),phase,frame) if last_stand else None
                    turns=max(1,2-(self.personal_turn-(self.alone_since or self.personal_turn)))
                    return (part or 0)*max(1,(pp or 6)//max(1,card.cost or 6)+(turns-1)*(6//max(1,card.cost or 6)))
                def target_priority(spot):
                    factor=self.effectiveness(card,target_kind(spot))
                    factor=1 if factor is None else factor
                    remaining=known_bar(spot)
                    can_finish=remaining is not None and remaining<=max(12,prior_damage,in_time(spot))
                    return (factor==0, spot in under_tree, -enemies_hit(spot),not can_finish,
                            remaining if can_finish else 60, factor<1, not opponents.troublesome(target_kind(spot)), -factor,
                            remaining if remaining is not None else 60,phase.rank(spot))
                gone=[]
                for tile in sorted(possible,key=target_priority):
                    point=footprint[tile]
                    confirmed=phase.confirm(highlighted,point,tile)
                    if confirmed is None:
                        gone.append(tile)
                        continue
                    frame,point=confirmed
                    if identity is not None and subject(frame)!=identity:
                        self.selected=self.last_selected=None
                        self.end_reason='active battler changed while targeting'
                        return False
                    if not can_select(card,not ally and solo(frame),room):
                        continue
                    if verified_profile:
                        if not phase.own(frame):
                            return False
                        available = self.available_pp(frame,phase)
                        current = next((item for item in read_cards(frame) if item.slot==card.slot), None)
                        stale_read=stale_balance and available==displayed_pp and phase.mp(frame)==0
                        if ((available is None and not ally) or (available is not None and available<card.cost and not stale_read) or
                                current is None or current.disabled or
                                (key(current.name),current.cost,current.element)!=(key(card.name),card.cost,card.element)):
                            phase.record("equipped attack withheld after card or PP changed",
                                         slot=card.slot+1,move=card.name,pp=available)
                            continue
                    before=phase.reds(frame)
                    old=phase.log(frame)
                    caster=getattr(phase,'caster',lambda _:None)(frame)
                    balance_before=phase.pp(frame) if ally and not caster else None
                    kind=target_kind(tile)
                    # Every opponent in reach, with its health bar when known: shows whether a weaker one was passed over.
                    reach=[[*spot,known_bar(spot)] for spot in sorted(possible)] if len(possible)>1 else None
                    phase.confirmed_tile=tile
                    phase.confirmed_frame=frame
                    self.last_used=key(card.name)
                    phase.click_here(*point)
                    if boundary:
                        # A successful dispatch consumed our selection. A
                        # lingering red frame is never permission to cancel.
                        self.selected=self.last_selected=self.selection_owner=None
                    target_types=defender_types(kind)
                    if key(card.name)=='toxic':
                        self.poison_turn=self.personal_turn
                        self.toxic_open=kind,self.personal_turn
                    phase.record("equipped move targeted",slot=card.slot+1,move=card.name or None,tile=tile,pp=pp,
                                 point=[int(value) for value in point],**({'underTree':True} if tile in under_tree else {}),
                                 **({'inReach':reach} if reach else {}),
                                 **({'aoeEnemiesInFootprint':enemies_hit(tile)} if area_move else {}),
                                 **(dict(moveType=card.element,targetTypes=target_types,
                                         typeFactor=self.effectiveness(card,kind),
                                         typeEvidence='live battle result' if (card.slot,kind) in self.type_effects else
                                                      'standard type reference') if target_types else {}))
                    until=time.monotonic()+2.25
                    while time.monotonic()<until:
                        sample=time.perf_counter()
                        later=phase.capture()
                        after=phase.reds(later)
                        updated=phase.log(later)
                        if ally and not caster and identity is not None and balance_before is not None and card.cost is not None:
                            speaker=observed_partner_name(old,updated,card.name)
                            if (speaker and phase.own(later) and subject(later)==identity
                                    and phase.pp(later)==balance_before-card.cost):
                                caster=speaker
                        lines=changed_lines(old,updated)
                        if any(SELF_HURT.match(line.strip()) for line in lines):
                            self.remember_pp_spend(pp,card.cost)
                            self.failed.discard(card.slot)
                            if health is not None:
                                self.self_hurt=turn,health-SELF_HIT
                            phase.record('hurt itself in confusion',slot=card.slot+1,move=card.name,tile=tile)
                            return True
                        named=next(cast_lines(old,updated,card.name,ally=ally,caster=caster),None)
                        if not named and any(PP_REJECTED.search(line) for line in lines):
                            self.reject_unaffordable(card,turn,phase)
                            return True
                        if named and any(IMMUNE_EFFECT.search(line) for line in lines):
                            self.remember_pp_spend(pp,card.cost)
                            self.observe_type_effect(card.slot,kind,lines)
                            phase.record('equipped move had no effect',slot=card.slot+1,move=card.name,tile=tile)
                            return True
                        if named and any(MISSED_EFFECT.search(line) for line in lines):
                            self.remember_pp_spend(pp,card.cost)
                            # Dodging is a confirmed execution, not a broken
                            # card. Reconsider a second affordable shot from
                            # a fresh board without crediting the miss.
                            if (pp is not None and card.cost and pp>=2*card.cost and
                                    phase.own(later) and subject(later)==identity and
                                    phase.pp(later)==pp-card.cost and
                                    not cooling_message(lines,card)):
                                self.failed.discard(card.slot)
                            if kind:
                                self.misses_by_kind[card.slot,kind]+=1
                            phase.record('equipped move missed',slot=card.slot+1,move=card.name,tile=tile)
                            return True
                        if (named and key(card.name)=='leechseed' and (not ally or caster) and
                                pp is not None and card.cost is not None and phase.own(later)
                                and phase.pp(later)==pp-card.cost and subject(later)==identity):
                            if tile in under_tree and self.pending_seed and self.pending_seed[5]==tile:
                                self.dead.add(tile)     # the last seed there never took hold
                            self.pending_seed=(updated,before,'ally' if ally else 'me',caster,card.slot+1,tile,time.monotonic())
                            self.seeded_turn=self.personal_turn
                            self.unavailable_turn[card.slot]=turn
                            self.remember_pp_spend(pp,card.cost)
                            phase.record('waiting for the seed effect',slot=card.slot+1,move=card.name,tile=tile,
                                         caster=caster,ppBefore=pp,ppAfter=pp-card.cost)
                            return True
                        if card.intent=='enemy_status' and named and (any(STATUS_EFFECT.search(line) for line in lines)
                                or sleep_receipt(lines,card.name,caster if ally else None)):
                            self.remember_pp_spend(pp,card.cost)
                            self.unavailable_turn[card.slot]=turn
                            phase.record('confirmed hostile status move',slot=card.slot+1,move=card.name,tile=tile,
                                         **({'caster':caster} if ally and caster else {}))
                            return True
                        actual=receipts(before,after,old,updated,card.name,ally=ally,caster=caster)
                        if actual:
                            self.remember_pp_spend(pp,card.cost)
                            self.learned[card.slot]=(actual,max(1,sum(before)-sum(after)))
                            self.wounds.pop(tile,None)
                            if len(before)==len(after):
                                remaining=[new for old,new in zip(before,after) if old!=new]
                                if len(remaining)==1:
                                    self.wounds[tile]=remaining[0]
                            self.failed.discard(card.slot)
                            if kind:
                                self.note_hit(kind,before,after)
                                self.note_mate(caster if ally else self.myself(later),card,kind,before,after)
                                self.hits_by_kind[card.slot,kind]+=1
                                self.observe_type_effect(card.slot,kind,lines)
                                self.last_cast=(turn,card.slot,kind,old)
                            phase.record("confirmed equipped move",slot=card.slot+1,move=actual,
                                         tile=tile,before=before,after=after,
                                         **({'caster':caster} if ally and caster else {}))
                            return True
                        # Some fights append the named cast to the battle log
                        # after its HP-bar animation. A matching cast plus the
                        # exact PP spend confirms execution even when the target
                        # bar has not repainted yet; do not call that attack a
                        # failure or spend the turn retrying it.
                        pp_after=self.available_pp(later,phase) if named else None
                        if (named and card.cost is not None and pp is not None and
                                phase.own(later) and subject(later)==identity and
                                pp_after==pp-card.cost):
                            self.remember_pp_spend(pp,card.cost)
                            if damage_card(card):
                                self.failed.discard(card.slot)
                                if last_stand and not any(str(line).strip()=='1' for line in lines):     # a 1 is a copy's
                                    bar=getattr(phase,"target_bar",lambda _:None)(tile)
                                    self.dealt[kind,bar]+=round(self.lone_hit(card,kind,phase,frame) or 0)
                                self.pending_cast_receipt=dict(turn=turn,slot=card.slot,move=card.name,
                                    tile=tile,before=before,log=old,ally=ally,caster=caster,owner=identity,kind=kind,
                                    under_tree=tile in under_tree)
                            else:
                                self.unavailable_turn[card.slot]=turn
                            phase.record("equipped move spent PP awaiting effect",slot=card.slot+1,
                                         move=named,tile=tile,ppBefore=pp,ppAfter=pp_after,
                                         targetBarChanged=after!=before)
                            return True
                        if getattr(phase,'ended',lambda _:False)(later):
                            return True
                        finish_sample(sample,.07)
                    # All the PP is still there and nobody used anything: the click went to something else. Leave this tile alone.
                    unheard=(verified_profile and pp is not None and bool(card.cost) and not named and phase.own(later)
                             and subject(later)==identity and phase.pp(later)==pp)
                    if unheard:
                        self.dead.add(tile)
                        phase.record("click without effect",slot=card.slot+1,move=card.name,tile=tile,
                                     point=[int(value) for value in point],others=sorted(visible-self.dead))
                        if visible-self.dead:
                            self.failed.discard(card.slot)      # nothing is wrong with the card
                    elif card.intent=='enemy_status':
                        self.unavailable_turn[card.slot]=turn
                    self.pending_cast_receipt=dict(turn=turn,slot=card.slot,move=card.name or "",
                                                   tile=tile,before=before,log=old,
                                                   ally=ally,caster=caster,owner=identity,kind=target_kind(tile),
                                                   bar=getattr(phase,"target_bar",lambda _:None)(tile) if last_stand else None)
                    phase.record("equipped move pending delayed confirmation",
                                 slot=card.slot+1,move=card.name or None,tile=tile)
                    return True
                if damage_card(card) and verified_profile:
                    why,picture=getattr(phase,"keep_refusal",lambda:(None,None))() if gone else (None,None)
                    phase.record("attack withheld",**(dict(check=why,picture=picture) if why else {}),move=card.name,targets=sorted(visible),
                                 painted=sorted(footprint),occupied=sorted(possible),
                                 reason="occupant not reconfirmed" if possible else
                                        "friendly risk" if footprint.keys() & visible else "no overlap")
                if damage_card(card) and self.approach_offsets(card)&visible:
                    probed_offsets.update(self.approach_offsets(card))
                    self.failed_probe=dict(slot=card.slot+1,move=card.name,aim=sorted(footprint),
                                           occupied=sorted(possible))
                if not possible and not self.cancel_attempts:
                    phase.checked_cancel=highlighted
                frame,tiles=self.clear_selection(phase,origin,cancel)
                if tiles is None:
                    return False
                if damage_card(card) and next(cast_lines(prior_log,phase.log(frame),card.name,ally=ally,
                                              caster=getattr(phase,'caster',lambda _:None)(frame)),None):
                    phase.record("closing the card used the move",slot=card.slot+1,move=card.name,painted=sorted(footprint))
                    self.unavailable_turn[card.slot]=turn
                    if key(card.name) in LOCKING:
                        self.forced=key(card.name),self.personal_turn,None
                    self.remember_pp_spend(pp,card.cost)
                    return True
                if self.status_on_selection(frame,phase,card,prior_log,turn,pp):
                    return True
                if self.check_adjacent_effect(frame,phase,card,prior_log,turn,pp,prior_health):
                    return True
                if tiles['aim']:
                    return self.cancel_attempts<3
                if verified_profile and damage_card(card) and gone and len(gone)==len(possible):
                    # Every other card would go by the same outdated picture. Look again first.
                    left=phase.mp(frame)
                    for tile in gone:
                        self.refused[tile,left]+=1
                    if max(self.refused[tile,left] for tile in gone)<=2:
                        self.failed.discard(card.slot)
                        phase.record('looking again after nobody was confirmed on the target tile',
                                     slot=card.slot+1,move=card.name,tiles=sorted(gone))
                        return True
            shapes=[offsets for card in cards if damage_card(card) and (offsets:=self.approach_offsets(card))]
        if (not ally or centered_partner) and verified_profile and probed_offsets & visible:
            if self.change_angle(frame,phase,tiles,visible,probed_offsets,turn):
                return True
            if self.flank_turn==turn:
                # A side-step can clear one obstruction without putting an
                # enemy on a painted attack tile. Keep using remaining MP to
                # approach a verified target instead of passing immediately.
                phase.record("continuing movement after obstructed attack",
                             visible=sorted(visible),mp=phase.mp(frame))
        if getattr(phase,'rolling',None) and (not ally or centered_partner):
            if self.off_the_line(frame,phase,tiles):
                return True
            self.end_reason=reason
            return False
        guarded=getattr(phase,'mate',lambda _:None)(frame)
        if (verified_profile and (not ally or centered_partner) and health is not None and health<=WEAK
                and guarded and guarded>=.5):
            # Every attack possible from here is done. The healthy one goes on, this one gets out of reach.
            if self.retreated_turn!=turn and self.retreat(frame,phase,tiles,visible,health,phase.mp(frame),protect=True):
                return True
            self.end_reason=HOLD_PROTECT
            return False
        if not ally and pp is not None and reason=="insufficient PP for an equipped attack":
            if self.retreated_turn==turn:
                self.end_reason=HOLD_AFTER_RETREAT
                return False
            target_kind=getattr(phase,'target_kind',lambda _:None)
            if verified_profile and self.leave_reach(frame,phase,tiles,visible,health,phase.mp(frame),target_kind):
                return True
            gap=min(distance((0,0),tile) for tile in visible)
            previously_hit=bool(self.distance_damaged_while_holding and gap<=self.distance_damaged_while_holding)
            surrounded=sum(distance((0,0),tile)<=2 for tile in visible)>=2
            group_pressure=(verified_profile and bool(self.ranged_offsets()) and
                            (previously_hit or surrounded or self.poison_works(visible,target_kind) or (len(getattr(phase,'reds',lambda _:visible)(frame))>=2 and
                             any(distance((0,0),tile)<=2 and target_kind(tile) in MEADOW_MELEE for tile in visible))))
            if self.retreat(frame,phase,tiles,visible,health,phase.mp(frame),group_pressure=group_pressure):
                return True
            if group_pressure:
                self.end_reason=HOLD_NO_EXIT
                return False
        if (not ally and verified_profile and
                self.wait_at_range(frame,turn,phase,tiles,visible,health,pp,getattr(phase,'target_kind',lambda _:None))):
            return False
        minimum_gap=1
        if ally and pp is not None and reason=="insufficient PP for an equipped attack" and self.partner_tile is not None:
            later,reached=self.next_turn_reach(phase,tiles,visible)
            if reached:
                self.end_reason=reason
                return False
            shapes=later or shapes
        if not ally and pp is not None and reason=="insufficient PP for an equipped attack":
            minimum_gap=max(2,self.distance_damaged_while_holding+1)
            shapes=[self.approach_offsets(card) for card in self.equipped if damage_card(card) and not card.disabled]
            if any(shape&visible for shape in shapes):
                # At 11:10:59 on 2026-12-31 she stepped up to Golem with 2 PP left, for an attack that costs 3, and he hit her.
                self.end_reason=reason
                return False
        if self.walk_to_range(frame,phase,tiles,visible,shapes,actor_tile=self.partner_tile if ally else (0,0),
                              minimum_gap=minimum_gap):
            return True
        self.end_reason=HOLD_OUT_OF_REACH if reason==NO_HIGHLIGHTED_TARGET and self.personal_turn in self.kept_back else reason
        return False
