"""Act on the active battler's current cards and the game's tile overlays."""

from collections import Counter
from dataclasses import dataclass
from functools import lru_cache
from hashlib import sha256
import json
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
import time

import fast_io
import numpy as np

from card_alphabet import decode_title
from element_matchups import defender_types, move_type, multiplier
from level_badge import ORB_GLYPHS
from precise_hit import gauges, grid_origin
from turn_policy import changed_lines


SLOTS=((750,481),(875,481),(750,545),(875,545))
PARTNER_SLOTS=((65,95),(193,95),(65,159),(193,159))
CASTER={"x":476,"y":240}
PP=re.compile(r"\bPP\s*[:.]?\s*(\d+)(?:\s*/\s*\d+)?\b",re.I)
PP_REJECTED=re.compile(r"\b(?:don['’]t|doesn['’]t|do not|does not) have enough PP\b",re.I)
CAST=re.compile(r"\bused ([A-Za-z][\w .'-]+?)(?:[!\r\n]|$)",re.I)
TURN_REJECTED=re.compile(r"\bit(?:['’]s| is) not your turn\b",re.I)
MOVING_REJECTED=re.compile(r"\bcan['’]?t attack while you are moving\b",re.I)
CARD_LOCKED=re.compile(r"\b(?:can['’]t|cannot) use (.+?) until \d+ more turns?\b",re.I)
CARD_COOLING=re.compile(r"\b([A-Za-z][\w .'-]+?) is cooling down[!.]?\s*$",re.I)
OPPONENT=re.compile(r"^\s*(?:wild|boss|ally)\b",re.I)
ELEMENT_NAMES={"normal","fire","water","electric","grass","ice","fighting","poison","ground","flying",
               "psychic","bug","rock","ghost","dragon","dark","steel","fairy"}
NON_NAME={"attack type","physical","special","status","disabled","cooldown","learn","locked"}|ELEMENT_NAMES
NO_VISIBLE_TARGET = "no visible hostile tile could be verified"
NO_HIGHLIGHTED_TARGET = "no verified hostile on a highlighted attack tile"
HOLD_FOR_APPROACH = "holding position to see whether the opponent approaches"
HOLD_AT_RANGE = "holding a firing position outside immediate melee range"
HOLD_AFTER_RETREAT = "holding the space gained by retreating"
MANUAL_AIM = "manual targeting overlay is active"
HOLD_NO_EXIT = "holding because no safer movement tile was verified"
INTENTIONAL_HOLDS = {HOLD_FOR_APPROACH, HOLD_AT_RANGE, HOLD_AFTER_RETREAT, HOLD_NO_EXIT}
PASS_REASONS = INTENTIONAL_HOLDS | {NO_VISIBLE_TARGET, NO_HIGHLIGHTED_TARGET, "insufficient PP for an equipped attack"}
MEADOW_MELEE = {"wild_rattata","meadow_gold","meadow_brown","bidoof","rattata","sentret","zigzagoon"}
STATUS_EFFECT = re.compile(r'\b(?:lowered|fell asleep|poisoned|paraly[sz]ed|burned|confused|flinched|seeded)\b',re.I)
BOOST_EFFECT = re.compile(r'\b(?:raised|increased)\b',re.I)
RESISTED_EFFECT = re.compile(r"\bnot very effective\b",re.I)
IMMUNE_EFFECT = re.compile(r"\bdoesn['’]t affect\b|\bhad no effect\b|\bhas no effect\b",re.I)
SUPER_EFFECT = re.compile(r"\bsuper effective\b",re.I)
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
    "leer": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2 and not u*v),
    "leechlife": frozenset((u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2),
}
COMPLETE_ATTACK_SHAPES={"attack","scratch","bugbite","strugglebug","thundershock","wrap"}
# Conservative movement estimates only. A move is still used only when the
# game paints a fresh target tile; these estimates never authorize a cast.
MAX_KNOWN_RANGE={"attack":1,"scratch":1,"bugbite":1,"smog":1,"leechlife":3,"ember":2,"absorb":2,"leer":2,
                 "bugbuzz":3,"silverwind":3}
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


def key(text):
    return re.sub(r"[^a-z0-9]","",text.casefold())


@lru_cache(maxsize=1)
def mechanics():
    return json.loads(Path(__file__).with_name("pz-move-mechanics.json").read_text(encoding="utf-8"))

@lru_cache(maxsize=1)
def targeted_hints():
    """Standard single-target attacks, used only to order supervised solo probes."""
    path=Path(__file__).with_name("targeted-move-hints.json")
    return json.loads(path.read_text(encoding="utf-8"))


@lru_cache(maxsize=1)
def catalog():
    """Every move the game guide describes (power, accuracy, PP, type, shape, range), built by
    tools/build_source_data.py. Lowest precedence: source-verified and live-observed data win."""
    path=Path(__file__).with_name("pz-move-catalog.json")
    if not path.is_file():
        return {}
    fields=("name","type","category","power","accuracy","pp","shape","range","lineOfSight","cooldown")
    return {name:{field:entry[field] for field in fields if field in entry}
            for name,entry in json.loads(path.read_text(encoding="utf-8")).items()}


@lru_cache(maxsize=1)
def source_titles():
    return {((item['glyph'][0],item['glyph'][1]),item['glyph'][2]):item['name']
            for item in mechanics().values() if 'glyph' in item}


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
            return {**guide,**targeted_hints()[name],'intent':'target_probe'}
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
    match=PP.search(label)
    # Clock artwork and cooldown labels can survive the turn boundary. Only
    # the game's response to our own selection can lock a move for this turn.
    disabled=False
    names=[]
    types=set()
    for line in rows:
        name=PP.sub("",line).strip(" :–-.~")
        type_label=re.sub(r"^type\s*:\s*","",name,flags=re.I).casefold()
        if type_label in ELEMENT_NAMES or type_label=="???":
            types.add(type_label.capitalize())
        elif re.fullmatch(r"[A-Za-z][A-Za-z0-9 .'-]{1,38}",name) and name.casefold() not in NON_NAME:
            names.append(name)
    name=next((name for name in names if key(name) in mechanics()),names[0] if names else "")
    visible_type=next(iter(types)) if len(types)==1 else "???" if types else None
    return Card(i,point,name,int(match[1]) if match else None,disabled,face if not name else "",visible_type)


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
    if not bitmap and not card.name:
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


def loadout(image):
    grouped=card_messages(image.info.get("hud",{}).get("moveLabels",()))
    pixels = np.asarray(image)
    cards = []
    for i, (x, y) in enumerate(SLOTS):
        rows = grouped.get(i, [])
        if not rows and not visible_card(image, (x, y)):
            continue
        cards.append(read_card(i,(x,y),rows,pixels))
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
        if rows or face:
            cards.append(read_card(i,point,rows,panel_rgb,face,partner=True))
    return cards


def partner_hud(panel):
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
    return card.intent in ('attack','target_probe') or (card.intent == 'unverified' and key(card.name) not in SUPPORT_MOVES
                                       and card.detail.get('power',1)>0)


def cast_lines(old,new,expected,*,ally=False,caster=None):
    for text in changed_lines(old,new):
        match=CAST.search(text)
        if not match or expected and key(expected)!=key(match[1]):
            continue
        prefix=text[:match.start()].strip()
        partner=re.match(r'^(?:ally\b|little rattie\b)',prefix,re.I) is not None
        owned=key(prefix)==key(caster) if caster else partner==ally and (partner or not OPPONENT.match(text))
        if owned:
            yield match[1].strip()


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


def await_footprint(phase,origin,aim,limit,*,reject=None):
    deadline=time.monotonic()+limit
    while True:
        frame=phase.capture()
        if not phase.own(frame):
            return frame,None
        tiles=phase.footprint(frame,origin)
        if bool(tiles['aim'])==aim or time.monotonic()>=deadline or (reject and reject(frame)):
            return frame,tiles
        time.sleep(.025)


class ObservedFootprints:
    """Retain confirmed player-move offsets across fights in the same game session."""
    def __init__(self,session):
        directory=os.environ.get('PZ_RUN_DIRECTORY')
        self.path=Path(directory)/'combat-footprints.json' if session and directory else None
        self.session=session
        self.shapes={}
        if self.path:
            try:
                saved=json.loads(self.path.read_text(encoding='utf-8'))
            except (OSError,ValueError):
                return
            if isinstance(saved,dict) and saved.get('session')==session and isinstance(saved.get('moves'),dict):
                for move,tiles in list(saved['moves'].items())[-48:]:
                    if isinstance(tiles,list):
                        self.shapes[move]={tuple(tile) for tile in tiles if isinstance(tile,list) and len(tile)==2
                                           and all(type(value) is int and -7<=value<=7 for value in tile)
                                           and tile!=[0,0]}

    def remember(self, move, tiles):
        prior=self.shapes.get(move,set())
        if not self.path or not move or not tiles.difference(prior):
            return
        self.shapes.pop(move,None)
        self.shapes[move]=prior|tiles
        if len(self.shapes)>48:
            self.shapes.pop(next(iter(self.shapes)))
        temp=None
        try:
            with NamedTemporaryFile(mode='w',encoding='utf-8',dir=self.path.parent,delete=False) as stream:
                temp=Path(stream.name)
                json.dump({'session':self.session,'moves':{m:sorted(t) for m,t in self.shapes.items()}},stream)
            temp.replace(self.path)
        except OSError:
            if temp is not None:
                temp.unlink(missing_ok=True)


class AdaptiveTurn:
    def __init__(self):
        self.signature=()
        self.turn=None
        self.failed=set()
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
        self.cancel_attempts=0
        self.end_reason=""
        self.support_turn=None
        self.reported_slots=None
        self.footprints=None
        self.footprint_keys={}
        self.partner_tile=None
        self.wounds={}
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
        self.flank_turn=None
        self.pending_seed=None
        self.pp_ceiling=None
        self.pp_ceiling_until=0
        self.selection_owner=None
        self.pending_aim=None
        self.pending_cast_receipt=None
        self.stalled_passes=0
        self.last_pass_turn=None
        self.traced_turn=None
        self.failed_probe=None
        self.failed_flank_refresh=None
        self.unpainted_probes=Counter()
        self.turn_started=None
        self.partner_probe_turn=None

    def trace_stall(self,frame,phase,reason,**details):
        """Keep at most two board-only captures per actor in this trainer's profile."""
        if self.traced_turn==self.turn or not phase.own(frame):
            return
        self.traced_turn=self.turn
        directory=os.environ.get('PZ_RUN_DIRECTORY')
        if directory and frame.size==(960,608):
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

    def available_pp(self,frame,phase):
        shown=phase.pp(frame)
        if self.pp_ceiling is None or time.monotonic()>=self.pp_ceiling_until:
            return shown
        return self.pp_ceiling if shown is None else min(shown,self.pp_ceiling)

    def remember_pp_spend(self,balance,cost):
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
        if not sight.remaining or not phase.own(frame):
            return False
        tiles=phase.footprint(frame,grid_origin(CASTER))
        mp=phase.mp(frame)
        if tiles['aim'] or mp==0:
            return False
        reachable={(tile['u'],tile['v']):(tile['x'],tile['y']) for tile in tiles['movement']
                   if mp is None or abs(tile['u'])+abs(tile['v'])<=mp}
        step=sight.choose(reachable,position,arena)
        if step is None:
            return False
        after,moved=phase.step(frame,reachable[step],mp)
        phase.record('two-turn sight recovery',tile=step,beforeMP=mp,afterMP=after,confirmed=moved)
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

    def walk_to_range(self,frame,phase,tiles,visible,shapes,*,actor_tile=(0,0),minimum_gap=1):
        mp=phase.mp(frame)
        if mp==0 or actor_tile is None:
            return False
        def position_rank(tile):
            gap=min(distance(tile,foe) for foe in visible)
            setup=min((distance((tile[0]+u,tile[1]+v),foe) for shape in shapes
                       for u,v in shape for foe in visible),default=gap)
            return setup,gap
        current=position_rank(actor_tile)
        preserve_range=current[0]>0 and any(distance((0,0),offset)>1 for shape in shapes for offset in shape)
        choices=[]
        for entry in tiles['movement']:
            tile=(entry['u'],entry['v'])
            travel=distance(actor_tile,tile)
            rank=position_rank(tile)
            if (rank[1]<minimum_gap or tile in self.blocked or not travel or
                    (mp is not None and travel>mp) or rank>=current):
                continue
            if preserve_range and rank[0]==0:
                adjacent=sum(distance(tile,foe)==1 for foe in visible)
                priority=(0,adjacent,travel,-rank[1])
            else:
                priority=(rank[0],rank[1],travel)
            choices.append((priority,tile,(entry['x'],entry['y'])))
        if not choices or not phase.own(frame):
            return False
        _,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        opens_attack=position_rank(tile)[0]==0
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

    def change_angle(self,frame,phase,tiles,visible,offsets,turn):
        """Try one verified side step when range is adequate but aim is obstructed."""
        mp=phase.mp(frame)
        nearby=visible & offsets
        if not mp or not nearby or self.flank_turn==turn or tiles['aim']:
            return False
        blue={(row['u'],row['v']):(row['x'],row['y']) for row in tiles['movement']}
        free=(blue.keys()-visible)|{(0,0)}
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
                shot=(x-u,y-v) in offsets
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

    def retreat(self,frame,phase,tiles,visible,health,mp,*,group_pressure=False):
        """Spend remaining movement to get away from adjacent enemies at low HP."""
        if (not mp or not visible or not phase.own(frame) or
                (not group_pressure and (health is None or health>max(.40,self.last_volley_loss)))):
            return False
        origin=(0,0)
        gap=min(distance(origin,foe) for foe in visible)
        if gap>max(2 if group_pressure else 1,self.distance_damaged_while_holding):
            return False
        shots=self.ranged_offsets()
        unsafe_distance=max(2 if group_pressure else 1,self.distance_damaged_while_holding)
        reachable={(entry['u'],entry['v']):(entry['x'],entry['y']) for entry in tiles['movement']}
        choices=[]
        for tile,point in reachable.items():
            cost=distance(origin,tile)
            spacing=min(distance(tile,foe) for foe in visible)
            if not 0<cost<=mp or tile in self.blocked or spacing<=gap:
                continue
            exits=sum(distance(tile,other)==1 for other in reachable)
            if exits:
                retains_range=any((foe[0]-tile[0],foe[1]-tile[1]) in shots for foe in visible)
                choices.append((spacing<=unsafe_distance,not retains_range,-spacing,-exits,cost,tile,point))
        if not choices:
            return False
        _,_,_,_,_,tile,point=min(choices)
        after,moved=phase.step(frame,point,mp)
        if not moved:
            self.blocked.add(tile)
        else:
            self.wounds.clear()
            self.retreated_turn=self.turn
        phase.record('group-spacing retreat after attacks' if group_pressure else 'low-health retreat after attacks',
                     tile=tile,beforeMP=mp,afterMP=after,confirmed=moved,
                     health=round(health,3) if health is not None else None,lastVolleyLoss=round(self.last_volley_loss,3))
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
        learned=tuple(row for row in frame.info.get("hud",{}).get("xpLog",())
                      if re.search(r"\b(?:learned|unlocked)\b",row,re.I))
        species=frame.info.get("hud",{}).get("playerSpecies")
        layout=tuple((c.slot,key(c.name),c.cost,c.face,c.element) for c in cards)
        signature=(subject if subject is not None else species,layout,learned)
        if signature!=self.signature:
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
            record('equipped loadout',slots=[dict(slot=i+1,name=card.name or None,pp=card.cost,
                   intent=card.intent,unavailable=card.disabled) if (card:=slots.get(i)) is not None
                   else dict(slot=i+1,state='empty or unreadable') for i in range(4)])
        if turn!=self.turn:
            self.turn=turn
            self.failed.clear()
            self.blocked.clear()
        usable=[card for card in cards if card.slot not in self.failed and not card.disabled
                and self.unavailable_turn.get(card.slot)!=turn
                and (pp is None or card.cost is None or card.cost<=pp)]
        def rank(card):
            known=card.detail
            healing=health is not None and health<.68 and (known.get('leech',0)>0 or known.get('healing_priority'))
            observed=self.learned.get(card.slot)
            drain=key(card.name) in {"absorb", "megadrain"}
            efficiency=observed[1]/max(1,card.cost or 1) if observed else 0
            power=known.get('power',0)*known.get('accuracy',100)/100
            return (card.intent=='enemy_status',not healing,not drain,observed is None,-efficiency,-power,card.slot)
        return sorted(usable,key=rank)

    def try_support(self, turn, phase, *, emergency=False, trial_slot=None):
        """Use source-backed self effects when affordable attacks cannot make progress."""
        if self.support_turn == turn or (trial_slot is None and not emergency and self.end_reason not in
                (NO_VISIBLE_TARGET, NO_HIGHLIGHTED_TARGET, HOLD_FOR_APPROACH, HOLD_AFTER_RETREAT,
                 'insufficient PP for an equipped attack')):
            return False
        frame = phase.capture()
        if not phase.own(frame):
            return False
        pp = self.available_pp(frame,phase)
        ally=getattr(phase,'actor',None)=='ally'
        subject=getattr(phase,'subject',lambda _:None)
        identity=subject(frame)
        caster=getattr(phase,'caster',lambda _:None)(frame)
        if pp is None and not ally:
            return False
        origin = grid_origin(CASTER)
        if phase.footprint(frame, origin)["aim"]:
            return False
        read_cards=getattr(phase,'read_cards',loadout)
        usable=[card for card in read_cards(frame) if not card.disabled and card.cost is not None
                and self.unavailable_turn.get(card.slot)!=turn
                and (pp is None or card.cost<=pp)]
        health=getattr(phase,'health',lambda _:None)(frame)
        limit=.34 if emergency else .55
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

        self.support_turn = turn
        logs = phase.log(frame)
        select = getattr(phase, "select_card", lambda move: phase.click(*move.point))
        cancel = getattr(phase, "cancel_card", select)
        select(card)
        marked, tiles = await_footprint(phase, origin, True, .75)
        if tiles is None:
            return False
        if not tiles["aim"]:
            updated=phase.log(marked)
            replies=changed_lines(logs,updated)
            if cooling_message(replies,card):
                self.unavailable_turn[card.slot]=turn
                phase.record('game reports move cooling down',slot=card.slot+1,move=card.name)
                return False
            if any((m:=CARD_LOCKED.search(line)) and key(m[1])==key(card.name) for line in replies):
                self.unavailable_turn[card.slot]=turn
                phase.record('game reports card unavailable for this turn',slot=card.slot+1,move=card.name)
                return False
            named=next(cast_lines(logs,updated,card.name,ally=ally,caster=caster),None)
            if (named and not ally and card.intent=='self_boost' and phase.own(marked)
                    and (identity is None or subject(marked)==identity)):
                after=phase.pp(marked)
                self.remember_pp_spend(pp,card.cost)
                effect=next((line for line in replies if BOOST_EFFECT.search(line) and not OPPONENT.match(line)),None)
                event='confirmed self move' if effect else 'self move cast awaiting an effect'
                phase.record(event,move=card.name,slot=card.slot+1,ppBefore=pp,ppAfter=after,effect=effect)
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
        phase.click(target["x"], target["y"])
        until = time.monotonic() + 1.15
        spent=None
        while time.monotonic() < until:
            current = phase.capture()
            own = phase.own(current) and (identity is None or subject(current)==identity)
            after = phase.pp(current) if own else None
            hp=getattr(phase,'health',lambda _:None)(current) if own else None
            latest_log=phase.log(current)
            named=next(cast_lines(logs,latest_log,card.name,ally=ally,caster=caster),None)
            exact_spend=pp is not None and after==pp-card.cost
            healed=card.intent=='self_heal' and hp is not None and hp>health and (named or exact_spend)
            boosted=own and card.intent=='self_boost' and named and any(BOOST_EFFECT.search(line)
                         for line in changed_lines(logs,latest_log))
            if healed or boosted:
                self.selected = None
                self.remember_pp_spend(pp,card.cost)
                phase.record('confirmed self move',move=card.name,ppBefore=pp,ppAfter=after,
                             **({'caster':caster} if ally and caster else {}))
                return True
            if exact_spend:
                spent=after
            if not own:
                break
            time.sleep(.055)
        if spent is not None:
            self.selected=None
            self.remember_pp_spend(pp,card.cost)
            phase.record('self move consumed PP without an effect receipt',move=card.name,ppBefore=pp,ppAfter=spent)
            return True
        phase.record('self move unconfirmed',move=card.name)
        return True  # Recheck the resulting overlay before ending the turn.

    def known_offsets(self, card):
        observed = self.shapes.get(card.slot,set())
        name=key(card.name)
        prior = VERIFIED_ATTACK_OFFSETS.get(name,())
        if observed or prior:
            return observed.union(prior)
        # A rough AoE radius helps choose approach/flank tiles when the game
        # has not painted a target yet. Never use it as permission to attack.
        reach=ESTIMATED_AOE_RANGE.get(name)
        if reach:
            return {(u,v) for u in range(-reach,reach+1) for v in range(-reach,reach+1)
                    if 0<abs(u)+abs(v)<=reach}
        return set()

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
        seen=self.type_effects.get((card.slot,species))
        if seen is not None:
            return seen
        return multiplier(card.element,defender_types(species))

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

    def order_probes(self, cards, visible, target_kind=lambda _:None):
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
            return not in_range,best==0,card.intent=='enemy_status',frequent_misses,resisted or best<1,rain_penalty,-best
        return sorted(cards,key=score)

    def act(self,frame,turn,foes,phase):
        """Try one move against a confirmed target, then one legal approach tile."""
        self.end_reason=""
        if not phase.own(frame):
            self.end_reason="player turn not verified"
            return False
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
            self.end_retry_pp.clear()
            self.cancel_attempts=0
            self.turn=turn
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
            if self.selected is None:
                self.last_selected=None
                self.end_reason=MANUAL_AIM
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
        self.pending_aim=None
        self.selected=None
        self.cancel_attempts=0
        read_cards=getattr(phase,'read_cards',loadout)
        subject=getattr(phase,'subject',lambda _:None)
        identity=subject(frame)
        if self.pending_cast_receipt:
            pending=self.pending_cast_receipt
            later_log=phase.log(frame)
            late=next(cast_lines(pending['log'],later_log,pending['move'],
                                 ally=pending['ally'],caster=pending['caster']),None)
            if late:
                phase.record("confirmed equipped move after delayed log",slot=pending['slot']+1,
                             move=late,tile=pending['tile'],before=pending['before'],
                             after=phase.reds(frame))
                self.pending_cast_receipt=None
            elif turn!=pending['turn']:
                phase.record("equipped move still unconfirmed after turn boundary",
                             slot=pending['slot']+1,move=pending['move'],tile=pending['tile'])
                self.pending_cast_receipt=None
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
        session=frame.info.get('hud',{}).get('combatSession') if identity and not ally else None
        if self.footprints is not None and self.footprints.session!=session:
            self.shapes.clear()
            self.learned.clear()
            self.resisted.clear()
            self.type_effects.clear()
            self.hits_by_kind.clear()
            self.misses_by_kind.clear()
        if self.footprints is None or self.footprints.session!=session:
            self.footprints=ObservedFootprints(session)
        cards=self.cards(frame,turn,pp,health,read_cards,
                         subject=identity or (('ally',turn) if ally else None),
                         record=getattr(phase,'record',None) if verified_profile else None)
        self.footprint_keys={}
        if self.footprints.path:
            for card in cards:
                move=sha256(repr((identity,key(card.name),card.cost)).encode()).hexdigest()
                self.footprint_keys[card.slot]=move
                if move in self.footprints.shapes:
                    self.shapes.setdefault(card.slot,set()).update(self.footprints.shapes[move])
        if self.last_cast:
            previous_turn,slot,kind,prior_log=self.last_cast
            self.last_cast=None
            if previous_turn==turn:
                self.observe_type_effect(slot,kind,changed_lines(prior_log,phase.log(frame)))
        if health is not None and health<=.34 and any(card.intent=='self_heal' for card in cards):
            if self.try_support(turn,phase,emergency=True):
                return True
        if not visible:
            self.end_reason=NO_VISIBLE_TARGET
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
            direct={'attack','enemy_status','self_boost'}
            if solo(frame):
                direct.add('target_area')
                direct.add('target_probe')
            if verified_profile:
                cards=[card for card in cards if card.cost is not None and card.intent in direct]
            else:
                cards=[card for card in cards if damage_card(card) or card.intent in direct]
            target_kind=getattr(phase,'target_kind',lambda _:None)
            cards=[card for card in cards if not card.detail.get('solo_probe') or (not ally and solo(frame))]
            # Sing fires on selection. An out-of-range opening cast spent
            # four PP and showed no sleep effect. Only probe at close range.
            cards=[card for card in cards if key(card.name)!='sing'
                   or any(distance((0,0),spot)==1 for spot in visible)]
            cards=self.order_probes(cards,visible,target_kind)
            cards=self.wrap_order(cards,frame,phase,visible)
            # A self-boost is a fallback after attacks: do not spend a turn
            # buffing while an attack card is available to try.
            cards=[c for c in cards if c.intent!='self_boost']+[c for c in cards if c.intent=='self_boost']
            if stale_balance:
                cards=[c for c in cards if damage_card(c) and self.known_offsets(c)&visible][:1]
                if cards:
                    self.partner_probe_turn=turn
                    phase.record('checking stale partner balance against live attack paint',pp=displayed_pp,
                                 legalSteps=len(tiles['movement']),slot=cards[0].slot+1)
            if cards:
                reason=NO_HIGHLIGHTED_TARGET
            direct_cards=[card for card in cards if damage_card(card)]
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
            if (centered_partner and direct_cards and
                    all(key(card.name) in COMPLETE_ATTACK_SHAPES for card in direct_cards)):
                direct_shapes=[self.known_offsets(card) for card in direct_cards]
                if not any(shape & visible for shape in direct_shapes):
                    if self.walk_to_range(frame,phase,tiles,visible,direct_shapes):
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
            range_known=known_reach is not None and closest>known_reach
            movement_shapes=list(shapes)
            if not movement_shapes and catalog_ranges:
                # Use the known outer range only to choose a closer position.
                # The actual attack still needs the game's painted target tiles.
                reach=max(catalog_ranges)
                movement_shapes=[{(u,v) for u in range(-reach,reach+1)
                                  for v in range(-reach,reach+1)
                                  if abs(u)+abs(v)<=reach}]
            exact_miss=(bool(cards) and all(key(card.name) in COMPLETE_ATTACK_SHAPES for card in cards)
                        and not any(shape & visible for shape in shapes))
            if movement_shapes and (range_known or exact_miss):
                if verified_profile and self.wait_at_range(frame,turn,phase,tiles,visible,health,pp,target_kind):
                    return False
                if self.walk_to_range(frame,phase,tiles,visible,movement_shapes):
                    return True
            for card in cards:
                adjacent=key(card.name)=='strugglebug'
                if adjacent and ((ally and not centered_partner) or not self.known_offsets(card)&visible):
                    continue
                if verified_profile and card.cost is not None and not stale_balance:
                    current_pp=self.available_pp(frame,phase)
                    if current_pp is not None and current_pp<card.cost:
                        continue
                self.failed.add(card.slot)
                self.last_selected=card
                self.end_cancel_sent=False
                get_log=getattr(phase,'log',lambda _:[])
                prior_log=get_log(frame)
                prior_health=phase.reds(frame) if adjacent else None
                select(card)
                self.pending_aim=(card,identity,time.monotonic())
                # The browser snapshot and native click run on separate queues.
                # Wait for a painted frame; return immediately once it is seen.
                def rejected(current):
                    for line in changed_lines(prior_log,get_log(current)):
                        lock=CARD_LOCKED.search(line)
                        if (PP_REJECTED.search(line) or MOVING_REJECTED.search(line) or
                                TURN_REJECTED.search(line) or cooling_message([line],card) or
                                (lock and key(lock[1])==key(card.name))):
                            return True
                    return False
                highlighted,policy=await_footprint(phase,origin,True,.75 if verified_profile else .33,
                                                   reject=rejected if verified_profile else None)
                if policy is None:
                    return False
                self.pending_aim=None
                replies=changed_lines(prior_log,get_log(highlighted))
                if any(TURN_REJECTED.search(line) for line in replies):
                    self.selected=self.last_selected=None
                    self.end_reason="game rejected the turn"
                    return False
                locked=any(key(match[1])==key(card.name) for line in replies
                           if (match:=CARD_LOCKED.search(line)))
                if locked or cooling_message(replies,card):
                    self.unavailable_turn[card.slot]=turn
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
                        time.sleep(.3)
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
                self.selected=card
                self.selection_owner=identity
                footprint={(tile['u'],tile['v']):(tile['x'],tile['y']) for tile in policy['aim']}
                # Self-target moves paint the active battler's own tile red.
                # The overlay is authoritative: only use it for moves already
                # identified as self boosts, never infer a self click for attacks.
                if card.intent=='self_boost' and (0,0) in footprint:
                    self_frame=phase.capture()
                    if (not phase.own(self_frame) or
                            (identity is not None and subject(self_frame)!=identity)):
                        self.selected=self.last_selected=None
                        self.end_reason='active battler changed while targeting'
                        return False
                    current_tiles=phase.footprint(self_frame,origin)['aim']
                    own_tile=next((tile for tile in current_tiles
                                   if (tile['u'],tile['v'])==(0,0)),None)
                    if own_tile is None:
                        self.selected=self.last_selected=None
                        continue
                    point=(own_tile['x'],own_tile['y'])
                    available=self.available_pp(self_frame,phase)
                    current=next((item for item in read_cards(self_frame) if item.slot==card.slot),None)
                    if (current is None or current.disabled or
                            (key(current.name),current.cost)!=(key(card.name),card.cost) or
                            (available is not None and available<card.cost)):
                        continue
                    before_log=phase.log(self_frame)
                    before_pp=available
                    # Use the existing atomic hover-and-click path.  Splitting
                    # hover and click_here across an extra screenshot/verification
                    # round-trip can leave the Tabs host input state out of sync.
                    fast_io.click(*point)
                    phase.record('self-target move aimed at active tile',slot=card.slot+1,
                                 move=card.name,tile=(0,0),pp=before_pp,point=point)
                    deadline=time.monotonic()+2.0
                    while time.monotonic()<deadline:
                        later=phase.capture()
                        if not phase.own(later) or (identity is not None and subject(later)!=identity):
                            break
                        after_pp=self.available_pp(later,phase)
                        lines=changed_lines(before_log,phase.log(later))
                        named=next(cast_lines(before_log,phase.log(later),card.name,
                                              ally=False,caster=getattr(phase,'caster',lambda _:None)(later)),None)
                        if named and (before_pp is None or after_pp==before_pp-card.cost):
                            self.remember_pp_spend(before_pp,card.cost)
                            self.unavailable_turn[card.slot]=turn
                            self.selected=None
                            phase.record('confirmed self-target move',slot=card.slot+1,move=card.name,
                                         ppBefore=before_pp,ppAfter=after_pp,
                                         effect=next((line for line in lines if BOOST_EFFECT.search(line)),None))
                            return True
                        if after_pp is not None and before_pp is not None and after_pp<before_pp-card.cost:
                            break
                        time.sleep(.07)
                    phase.record('self-target move was not confirmed',slot=card.slot+1,move=card.name)
                    return True
                anchor=caster_from_highlight(card.name,footprint) if ally and not centered_partner else (0,0)
                if ally and anchor is not None:
                    self.partner_tile=anchor
                known_shape=self.shapes.setdefault(card.slot,set())
                offsets={(u-anchor[0],v-anchor[1]) for u,v in footprint} if anchor is not None else set()
                new_tiles=offsets-{(0,0)}-known_shape
                known_shape.update(new_tiles)
                if damage_card(card):
                    probed_offsets.update(self.known_offsets(card))
                if new_tiles and card.name:
                    phase.record("equipped move range observed",slot=card.slot+1,move=card.name,
                                 tiles=sorted(known_shape))
                possible=footprint.keys() & visible
                shape_name=str(card.detail.get('shape') or '').strip().casefold()
                friendly_tiles=set(getattr(phase,'friendly_tiles',()))
                friendly_count=max(getattr(phase,'friendly_count',0),
                                   sum(side=='green' for side,_,_ in gauges(highlighted))-1)
                safe_possible={tile for tile in possible if
                               not risks_ally(shape_name,tile,anchor,friendly_tiles,friendly_count)}
                if possible and not safe_possible:
                    phase.record('area attack skipped near ally; trying another move',
                                 slot=card.slot+1,move=card.name or None,
                                 allies=sorted(friendly_tiles),shape=shape_name)
                possible=safe_possible
                prior_damage=self.learned.get(card.slot,('',0))[1]
                area_move=shape_name in {'area of attack','cube','diamond','swipe','self/cube'}
                def enemies_hit(center):
                    if not area_move:
                        return 1 if center in visible else 0
                    radius=2 if shape_name in {'cube','diamond','self/cube'} else 1
                    return sum(1 for foe in visible
                               if abs(foe[0]-center[0])+abs(foe[1]-center[1])<=radius)
                def target_priority(spot):
                    factor=self.effectiveness(card,target_kind(spot))
                    factor=1 if factor is None else factor
                    can_finish=spot in self.wounds and self.wounds[spot]<=prior_damage
                    return factor==0, -enemies_hit(spot), not can_finish, factor<1, -factor, phase.rank(spot)
                for tile in sorted(possible,key=target_priority):
                    point=footprint[tile]
                    confirmed=phase.confirm(highlighted,point,tile)
                    if confirmed is None:
                        continue
                    frame,point=confirmed
                    if identity is not None and subject(frame)!=identity:
                        self.selected=self.last_selected=None
                        self.end_reason='active battler changed while targeting'
                        return False
                    if (card.detail.get('solo_probe') or card.intent=='target_area' or (verified_profile and card.intent=='target_probe')) and not solo(frame):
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
                    phase.click_here(*point)
                    target_types=defender_types(kind)
                    phase.record("equipped move targeted",slot=card.slot+1,move=card.name or None,tile=tile,pp=pp,
                                 **({'aoeEnemiesInFootprint':enemies_hit(tile)} if area_move else {}),
                                 **(dict(moveType=card.element,targetTypes=target_types,
                                         typeFactor=self.effectiveness(card,kind),
                                         typeEvidence='live battle result' if (card.slot,kind) in self.type_effects else
                                                      'standard type reference') if target_types else {}))
                    until=time.monotonic()+2.25
                    while time.monotonic()<until:
                        later=phase.capture()
                        after=phase.reds(later)
                        updated=phase.log(later)
                        if ally and not caster and identity is not None and balance_before is not None and card.cost is not None:
                            speaker=observed_partner_name(old,updated,card.name)
                            if (speaker and phase.own(later) and subject(later)==identity
                                    and phase.pp(later)==balance_before-card.cost):
                                caster=speaker
                        lines=changed_lines(old,updated)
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
                            if kind:
                                self.misses_by_kind[card.slot,kind]+=1
                            phase.record('equipped move missed',slot=card.slot+1,move=card.name,tile=tile)
                            return True
                        if (named and key(card.name)=='leechseed' and (not ally or caster) and
                                pp is not None and card.cost is not None and phase.own(later)
                                and phase.pp(later)==pp-card.cost and subject(later)==identity):
                            self.pending_seed=(updated,before,'ally' if ally else 'me',caster,card.slot+1,tile,time.monotonic())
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
                            self.footprints.remember(self.footprint_keys.get(card.slot),known_shape-{(0,0)})
                            if kind:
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
                            phase.record("confirmed equipped move by PP spend",slot=card.slot+1,
                                         move=named,tile=tile,ppBefore=pp,ppAfter=pp_after,
                                         targetBarChanged=after!=before)
                            return True
                        if getattr(phase,'ended',lambda _:False)(later):
                            return True
                        time.sleep(.07)
                    if card.intent=='enemy_status':
                        self.unavailable_turn[card.slot]=turn
                    self.pending_cast_receipt=dict(turn=turn,slot=card.slot,move=card.name or "",
                                                   tile=tile,before=before,log=old,
                                                   ally=ally,caster=caster)
                    phase.record("equipped move pending delayed confirmation",
                                 slot=card.slot+1,move=card.name or None,tile=tile)
                    return True
                if damage_card(card) and self.known_offsets(card)&visible:
                    self.failed_probe=dict(slot=card.slot+1,move=card.name,aim=sorted(footprint),
                                           occupied=sorted(possible))
                frame,tiles=self.clear_selection(phase,origin,cancel)
                if tiles is None:
                    return False
                if self.status_on_selection(frame,phase,card,prior_log,turn,pp):
                    return True
                if self.check_adjacent_effect(frame,phase,card,prior_log,turn,pp,prior_health):
                    return True
                if tiles['aim']:
                    return self.cancel_attempts<3
            shapes=[self.known_offsets(card) for card in cards if damage_card(card) and self.known_offsets(card)]
        if not ally and verified_profile and probed_offsets & visible:
            if self.change_angle(frame,phase,tiles,visible,probed_offsets,turn):
                return True
            if self.flank_turn==turn:
                # A side-step can clear one obstruction without putting an
                # enemy on a painted attack tile. Keep using remaining MP to
                # approach a verified target instead of passing immediately.
                phase.record("continuing movement after obstructed attack",
                             visible=sorted(visible),mp=phase.mp(frame))
        if not ally and pp is not None and reason=="insufficient PP for an equipped attack":
            if self.retreated_turn==turn:
                self.end_reason=HOLD_AFTER_RETREAT
                return False
            target_kind=getattr(phase,'target_kind',lambda _:None)
            gap=min(distance((0,0),tile) for tile in visible)
            previously_hit=bool(self.distance_damaged_while_holding and gap<=self.distance_damaged_while_holding)
            group_pressure=(verified_profile and bool(self.ranged_offsets()) and
                            (previously_hit or (len(getattr(phase,'reds',lambda _:visible)(frame))>=2 and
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
        if not ally and pp is not None and reason=="insufficient PP for an equipped attack":
            minimum_gap=max(2,self.distance_damaged_while_holding+1)
            shapes=[self.known_offsets(card) for card in self.equipped if damage_card(card) and not card.disabled]
        if self.walk_to_range(frame,phase,tiles,visible,shapes,actor_tile=self.partner_tile if ally else (0,0),
                              minimum_gap=minimum_gap):
            return True
        self.end_reason=reason
        return False
