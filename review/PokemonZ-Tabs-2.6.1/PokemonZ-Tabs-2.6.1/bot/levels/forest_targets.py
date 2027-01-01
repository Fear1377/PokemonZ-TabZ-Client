"""Recognize known sprites using the bundled color signatures."""
from functools import lru_cache

import fieldfoes
import numpy as np

BEEDRILL = {
    "names": {"Beedrill": 1},
    "sig": [(208,192,232), (176,160,184), (152,136,160), (128,80,0),
            (224,152,48), (240,192,72), (144,0,8), (200,24,48)],
}


# Blue Nest Pass field captures. Use light and shadow colours together.
# The general forest palette includes several bugs with similar brown outlines.
PIDGEY = {"names":{"Pidgey":1},
          "sig":[(200,128,88),(88,56,48),(160,96,88),(248,232,152),
                 (224,184,96),(136,80,72),(112,72,48)]}


# Native camera captures show the back sprite sometimes lacks the pale
# belly. Keep the four independent body shades shared with its side view.
HOOTHOOT = {"names":{"Hoothoot":1},
            "sig":[(184,136,64),(88,48,56),(120,88,80),(200,160,120),(232,168,144)]}


@lru_cache(maxsize=16)
def bank(species):
    rows = fieldfoes.kinds()
    if not any(row["names"].get("Beedrill") for row in rows):
        rows.append(BEEDRILL)
    if not any(row["names"].get("Pidgey") for row in rows):
        rows.append(PIDGEY)
    if not any(any(n.casefold()=="hoothoot" for n in row["names"]) for row in rows):
        rows.append(HOOTHOOT)
    return [row for row in rows if row["names"] and
            (species is None or species in row["names"])]


def sprite_species(signature):
    """Name a detected sprite only on an unambiguous multi-colour match.

    This is a ranking hint, never evidence of hostility. Inverse lighting
    leaves small rounding differences even when the sprite is unchanged.
    """
    if len(signature)<4:
        return None
    samples=np.asarray(signature,dtype=np.int16)
    scores={}
    for row in bank(None):
        if len(row['names'])!=1 or not row.get('sig'):
            continue
        colors=np.asarray(row['sig'],dtype=np.int16)
        distinctive=colors[np.ptp(colors,axis=1)>20]
        near=np.abs(samples[:,None,:]-distinctive[None,:,:]).max(axis=2)<=4
        count=int(near.any(axis=0).sum())
        name=next(iter(row['names']))
        scores[name]=max(count,scores.get(name,0))
    wins=sorted(scores,key=scores.get,reverse=True)
    if wins and scores[wins[0]]>=4 and (len(wins)==1 or scores[wins[0]]>scores[wins[1]]):
        return wins[0]
    return None


def sightings(frame, species=None):
    area=frame.info.get("hud",{}).get("map")
    choices=bank(species)
    if area=="Bug Bite Forest":
        choices=[row for row in choices if not {"Pidgey","Hoothoot"}.intersection(row["names"])]
    elif area=="Blue Nest Pass":
        choices=[row for row in choices if any(n in row["names"] for n in
                 ("Pidgey","Pidgeotto","Hoothoot","HootHoot","Starly","Butterfree","Chatot"))]
    return [(kind, x, y) for kind,x,y,_ in fieldfoes.see(frame, choices)]


def visible(frame, species):
    return [(x, y) for kind,x,y in sightings(frame, species) if kind == species]


def beedrill_click(frame, x, y):
    left,top=max(0,x-17),max(0,y-30)
    patch=np.asarray(frame)[top:y+2,left:x+18].astype(np.int16)
    colors=np.asarray(BEEDRILL["sig"],dtype=np.int16)
    matches=np.abs(patch[:,:,None,:]-colors).max(3)<=5
    rows,cols=np.nonzero(matches.any(2))
    if len(rows)<18 or np.count_nonzero(matches.sum(axis=(0,1))>=3)<3:
        return None
    i=np.argmin((cols-np.median(cols))**2+(rows-np.median(rows))**2)
    return left+int(cols[i]),top+int(rows[i])
