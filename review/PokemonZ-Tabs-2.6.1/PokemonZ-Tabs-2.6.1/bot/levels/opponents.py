"""Names of opponents, learned from the fight log, and which of them take turns away from us.

A wild creature that acts while it is the only opponent left owns the only red portrait. In a group, one unnamed portrait
and one name that fits no other portrait belong together. When more than one is open, nothing is named. No species list
is needed.
"""
from collections import Counter
from hashlib import sha256
import json
import re

ACTED=re.compile(r"^(?:Wild|Boss) (.+?) used\b",re.I)
FELL=re.compile(r"\bdefeated (?:Wild|Boss) ",re.I)
TROUBLE=re.compile(r"^(?:Wild|Boss) (?P<who>.+?)(?: has)? (?:confused (?P<one>.+?)|puts (?P<two>.+?) to sleep)[.!]?$",re.I)

FILE=None           # keeps both for the next session
NAMES={}            # portrait digest -> name
LOOKS={}            # name -> main colors of its picture, learned when it was the only opponent left
SUSPECTED={}        # name -> (first seen, colors), not certain enough to keep yet
TROUBLESOME=set()   # names whose moves confused one of ours or put it to sleep


# Two or three colors that a kind shows from every side, in every picture of 2026-12-23 in which it stood in the open. By the
# learned colors alone nobody knew the Heracross at 23:43:00 from behind, and Toxic was not used on it.
MARKS={"Gloom":((168,80,56),(128,56,24)),"Heracross":((104,104,176),(120,136,216)),
       "Scyther":((104,184,40),(80,104,40)),"Vigoroth":((200,200,200),(248,248,248),(224,224,224))}
# Moss on stumps and rocks, and the status bubble. They had been learned as colors of Scyther and Heracross.
FOREIGN={(48,80,72),(48,104,64),(203,156,131),(189,130,98),(165,103,69)}


def _key(name):
    return re.sub(r"[^a-z0-9]","",(name or "").casefold())


def remember(path):
    global FILE
    if FILE==path:
        return
    FILE=path
    try:
        saved=json.loads(path.read_text(encoding="utf-8"))
        NAMES.update({k:v for k,v in saved["names"].items() if len(k)==64 and isinstance(v,str)})
        TROUBLESOME.update(v for v in saved["troublesome"] if isinstance(v,str))
        LOOKS.update({k:[tuple(map(int,color)) for color in v] for k,v in saved.get("looks",{}).items()})
    except (OSError,ValueError,KeyError,AttributeError,TypeError):
        pass


def _save():
    if FILE is None:
        return
    try:
        fresh=FILE.with_suffix(".new")
        fresh.write_text(json.dumps(dict(names=NAMES,troublesome=sorted(TROUBLESOME),looks=LOOKS)),encoding="utf-8")
        fresh.replace(FILE)
    except OSError:
        pass


def digest(face):
    return sha256(face.tobytes()).hexdigest()


def name_of(face):
    return NAMES.get(digest(face))


def _vivid(colors):
    return {tuple(map(int,c)) for c in colors if max(c)-min(c)>20 and max(c)>=40 and tuple(map(int,c)) not in FOREIGN}


def by_marks(colors,names):
    """The one kind of the roster whose marks this body shows, or None. names: the kinds of the portraits, None if unknown."""
    seen={tuple(int(v)&248 for v in color) for color in colors}
    here={_key(name) for name in names if name}
    found=[name for name,marks in MARKS.items() if _key(name) in here and seen.issuperset(marks)]
    return found[0] if len(found)==1 else None


def _shared(one,two):
    return sum(any(max(abs(x-y) for x,y in zip(a,b))<=8 for b in two) for a in one)


def learn_look(name,colors):
    """Remember the colors of the only opponent left, whose portrait has a name. True when that is new."""
    colors=_vivid(colors)
    if not name or len(_vivid(LOOKS.get(name,())))>=3 or len(colors)<3:
        return False
    LOOKS[name]=sorted(colors)
    _save()
    return True


def by_look(colors):
    """The one known kind with these colors, or None."""
    colors=_vivid(colors)
    looks={name:own for name,known in LOOKS.items() if len(own:=_vivid(known))>=3}
    rows=sorted(((_shared(known,colors),name) for name,known in looks.items()),reverse=True)
    if not rows or rows[0][0]<3 or rows[0][0]<.6*min(len(colors),len(looks[rows[0][1]])):
        return None
    return rows[0][1] if len(rows)==1 or rows[0][0]>rows[1][0] else None


def left_over(names,found):
    """The kind of the bodies nobody recognized, when only one kind of the roster is left for them. Otherwise None.

    names: the kind of every opponent still standing, None for an unnamed portrait. found: the same for the bodies in sight."""
    unknown=sum(name is None for name in found)
    if not unknown or None in names or len(found)>len(names):
        return None
    rest=Counter(_key(name) for name in names)
    for name in found:
        if name is None:
            continue
        if not rest[_key(name)]:
            return None                       # a body with a kind that is not in the roster: something was misread
        rest[_key(name)]-=1
    left=[name for name,count in rest.items() if count]
    if len(left)!=1 or rest[left[0]]<unknown:
        return None
    return next(name for name in names if _key(name)==left[0])


def suspect_look(name,colors,now):
    """Keep the colors found by exclusion once the same ones were seen again a few seconds later. True when that is new."""
    colors=_vivid(colors)
    since,before=SUSPECTED.get(name,(None,()))
    if since is None or _shared(colors,before)<3:
        SUSPECTED[name]=(now,colors)
        return False
    return now-since>=5 and learn_look(name,colors)


def troublesome(name):
    return _key(name) in TROUBLESOME


class Watch:
    def __init__(self,record):
        self.record=record
        self.last=None
        self.faces={}                         # portrait digest -> (looks at it in this fight, name from the built-in tables)
        self.acted={}

    def read(self,roster,new_lines):
        """`new_lines`: what the log gained since the previous look at this fight."""
        lines=[str(line).strip() for line in new_lines]
        reds=[face for side,face,_ in roster if side=="red"]
        only=digest(reds[0]) if len(reds)==1 else None
        same,self.last=only is not None and only==self.last,only
        changed=False
        acted={match[1].strip() for line in lines if (match:=ACTED.match(line))}
        if same and len(acted)==1 and not any(FELL.search(line) for line in lines):
            name=next(iter(acted))
            if NAMES.get(only)!=name:
                NAMES[only]=name
                changed=True
                self.record("opponent portrait named",name=name)
        from battle_roles import portrait_name
        for face in reds:
            seen,known=self.faces.get(digest(face),(0,None))
            self.faces[digest(face)]=(seen+1,known if seen else portrait_name(face))
        self.acted.update({_key(name):name for name in acted})
        # Every portrait of this fight counts, also of those that fell: any of them could have acted.
        named={_key(NAMES.get(d) or known) for d,(_,known) in self.faces.items() if NAMES.get(d) or known}
        unnamed=[d for d,(_,known) in self.faces.items() if not (NAMES.get(d) or known)]
        open_names=[name for k,name in self.acted.items() if k not in named]
        if len(unnamed)==len(open_names)==1 and self.faces[unnamed[0]][0]>=3 and acted:
            NAMES[unnamed[0]]=open_names[0]
            changed=True
            self.record("opponent portrait named",name=open_names[0],by="exclusion")
        for line in lines:
            match=TROUBLE.match(line)
            if match and not re.match(r"(?:wild|boss) ",match["one"] or match["two"],re.I) and _key(match["who"]) not in TROUBLESOME:
                TROUBLESOME.add(_key(match["who"]))
                changed=True
                self.record("opponent takes turns away",name=match["who"])
        if changed:
            _save()
