"""Identify the active battler using live party portraits and the partner panel."""

from functools import lru_cache
from hashlib import sha256
from pathlib import Path

import numpy as np
from PIL import Image

from forest_priority import COLORS, FACES, OWN_FACES
from karp_vision import BUDEW, ROSELIA, rat_portrait
from precise_hit import BODY, gauges


# Captured Kricketot portrait and its distinct field colors. Its portrait uses a different palette.
KRICKETOT_FACE = '9c6aea24331dd8113d5114f9f02b60eb33f74d68bcb3a0b7477d1ccd211886e7'
KRICKETOT_BODY = np.array([(152,48,16),(216,64,24),(112,32,8),(80,24,8)])
# The native portraits in next-real-fight have very different colours from
# the arena sprites. Use exact portrait matches to identify their palettes.
NINJASK_FACE = '81c572b3bec7bdb17352cd23d7e30e30eac8bdf860e1619c170fe177e82138e9'
WURMPLE_FACE = '22986d9956bd622e2863509eacd56ec05804818dc699387973586f3c2419fe46'
NINJASK_BODY = np.array([(240,208,80),(216,168,80),(208,208,200),(64,64,88),(240,104,16)])
WURMPLE_BODY = np.array([(200,88,96),(96,64,64),(240,120,104),(152,80,80),(224,104,104)])


def colors(portrait):
    image=np.asarray(portrait,dtype=np.int16)[2:-2,2:-2,:3]
    pixels=image.reshape(-1,3)
    # Keep mid-tone neutrals for grey partners, but remove common near-black
    # borders and near-white UI. Shared backgrounds are discarded separately.
    pixels=pixels[(pixels.max(axis=1)>=55)&((np.ptp(pixels,axis=1)>=25)|(pixels.max(axis=1)<=205))]
    values,counts=np.unique(pixels,axis=0,return_counts=True)
    return values[counts>=3]


def exclusive(palette,others):
    if not len(others) or not len(palette):
        return palette
    near=(np.abs(palette[:,None,:]-others[None,:,:]).max(axis=2)<=9).any(axis=1)
    return palette[~near]


def support(pixels,palette):
    if not len(palette):
        return 0,0
    match=np.abs(pixels[:,None,:]-palette[None,:,:]).max(axis=2)<=7
    return int(match.any(axis=1).sum()),int((match.sum(axis=0)>=3).sum())


def distinct(pixels,one,other):
    yes,kinds=support(pixels,exclusive(one,other))
    no,_=support(pixels,exclusive(other,one))
    return kinds>=2 and yes>=24 and yes>=2*no+8


def matches(face,reference):
    return face.shape==reference.shape and np.mean(face!=reference)<.12


@lru_cache(maxsize=len(BODY))
def field_portrait(kind):
    path=Path(__file__).with_name(f'enemy-{kind}.png')
    if not path.is_file():
        return None
    with Image.open(path) as image:
        return np.asarray(image.convert('RGB')).copy()


def sprite_palette(face):
    for species,palette in COLORS.items():
        if matches(face,FACES[species]):
            return np.array(sorted(palette))
    if matches(face,OWN_FACES[0]):
        return np.array(BUDEW)
    if matches(face,OWN_FACES[1]):
        return np.array(ROSELIA)
    digest=sha256(face.tobytes()).hexdigest()
    if digest==NINJASK_FACE:
        return NINJASK_BODY
    if digest==WURMPLE_FACE:
        return WURMPLE_BODY
    if digest==KRICKETOT_FACE:
        return KRICKETOT_BODY
    for kind,palette in BODY.items():
        if (reference:=field_portrait(kind)) is not None and matches(face,reference):
            return np.array(palette)
    return colors(face)


def active_actor(frame,panel,roster=None):
    """Return 'ally', 'me', or None when acting on either would be ambiguous."""
    roster=gauges(frame) if roster is None else roster
    greens=[face for side,face,_ in roster if side=="green"]
    if not greens:
        return None
    hud=frame.info.get("hud",{})
    explicit=hud.get("turnRole")
    if explicit=="ally":
        return "ally" if panel else None
    if explicit=="me":
        return "me" if not panel else None
    if len(greens)==1:
        if panel:
            return None
        return "me" if not hud.get('combatProfile') or hud.get('playerPartyIndex')==0 else None
    bound=hud.get('playerPartyIndex')
    if hud.get('combatProfile') or len(greens)>2:
        # Evolved/unknown player species may not match the bundled portrait
        # catalog. In a two-Pokemon team the game lists the player first and
        # the single companion second, so use that ordering when no explicit
        # player slot could be identified.
        if bound is None and len(greens)==2:
            bound=0
        active=centered_party_slot(frame,greens)
        if active is None:
            return None
        if bound is None:
            return None
        if panel:
            return 'ally' if active!=bound else None
        return 'me' if active==bound else None
    if len(greens)!=2:
        return None
    # The server orders the roster by turn order. Little Rattie can precede
    # the player, even when the player's sprite is centred on screen.
    if hud.get("playerPartyIndex") == 1 or (not hud.get("combatProfile") and
            matches(greens[0],rat_portrait()) and any(matches(greens[1],face) for face in (*OWN_FACES,FACES['Nincada']))):
        greens.reverse()
    active=centered_party_slot(frame,greens)
    if active is None:
        return None
    if panel:
        return 'ally' if active==1 else None
    return 'me' if active==0 else None


def centered_party_slot(frame,greens):
    if len(greens)==1:
        return 0
    # The field camera centers the active battler. Compare only the sprite
    # pixels: including the surrounding green movement tiles can make a
    # yellow/green ally palette look like the wrong party portrait.
    pixels=np.asarray(frame,dtype=np.int16)[219:255,456:504,:3].reshape(-1,3)
    palettes=[sprite_palette(face) for face in greens]
    matches=[i for i,palette in enumerate(palettes) if distinct(pixels,palette,np.concatenate(
             [other for j,other in enumerate(palettes) if j!=i]))]
    if len(matches)==1:
        return matches[0]
    # The tree or pose can hide part of the centered sprite. Use a weaker
    # palette comparison only when the compact crop still favors one portrait.
    scores=[]
    for index,palette in enumerate(palettes):
        other=np.concatenate([p for j,p in enumerate(palettes) if j!=index])
        own_unique=exclusive(palette,other)
        other_unique=exclusive(other,palette)
        yes,kinds=support(pixels,own_unique)
        no,_=support(pixels,other_unique)
        scores.append((yes-1.5*no,yes,kinds,index))
    scores.sort(reverse=True)
    if len(scores)>1:
        best,second=scores[0],scores[1]
        if best[1]>=12 and best[2]>=1 and best[0]-second[0]>=8:
            return best[3]
    return None


def uniform_hostile_kind(frame):
    """Identify a group only when every red portrait uniquely matches one known species."""
    enemies=[face for side,face,_ in gauges(frame) if side=="red"]
    if not enemies:
        return None
    references={**FACES, **{kind:field_portrait(kind) for kind in BODY}}
    kinds=set()
    for face in enemies:
        candidates=[kind for kind,reference in references.items()
                    if reference is not None and matches(face,reference)]
        if len(candidates)!=1:
            return None
        kinds.add(candidates[0])
        if len(kinds)>1:
            return None
    return next(iter(kinds))


def hostile_appearance(frame,foe):
    """Require red-portrait evidence when a friendly sprite can look the same."""
    allies,opponents=[],[]
    roster=gauges(frame)
    x,y=int(foe["x"]),int(foe["y"])
    kind=foe.get('kind')
    if kind in BODY and (reference:=field_portrait(kind)) is not None:
        sides={side for side,face,_ in roster if matches(face,reference)}
        if 'green' in sides:
            return False
        if sides=={'red'}:
            pixels=np.asarray(frame,dtype=np.int16)[max(0,y-10):y+10,max(0,x-12):x+13,:3].reshape(-1,3)
            count,kinds=support(pixels,np.array(BODY[kind]))
            return count>=32 and kinds>=3
    for side,face,_ in roster:
        (allies if side=="green" else opponents).extend(sprite_palette(face))
    if not opponents:
        return False
    # The forest/grass detector already isolates a Pokemon's sprite pixels in
    # foe['sig']. Compare those exact colors with the portrait palettes on the
    # green and red HP bars before relying on a screen-space crop. This works
    # for species with no bundled reference image and avoids needing a name.
    signature=np.asarray(foe.get('sig',()),dtype=np.int16)
    if signature.ndim==2 and signature.shape[1:]==(3,) and len(signature):
        enemy_unique=exclusive(np.unique(opponents,axis=0),np.unique(allies,axis=0) if allies else [])
        ally_unique=exclusive(np.unique(allies,axis=0),np.unique(opponents,axis=0)) if allies else []
        def signature_hits(palette):
            if not len(palette):
                return 0
            return int((np.abs(signature[:,None,:]-palette[None,:,:]).max(axis=2)<=7).any(axis=1).sum())
        enemy_hits=signature_hits(enemy_unique)
        ally_hits=signature_hits(ally_unique)
        # The arena's tiny sprites may expose only one rare portrait color in
        # a given animation frame. One enemy-exclusive match is sufficient
        # here because the candidate is already an isolated board sprite and
        # the matching palette came from a red-HP portrait.
        if enemy_hits>=1 and enemy_hits>ally_hits:
            return True
        if ally_hits>=1 and ally_hits>=enemy_hits:
            return False
    # Include a little more of the sprite: small wild Pokemon can be only a
    # handful of pixels tall, especially when the arena camera is zoomed out.
    pixels=np.asarray(frame,dtype=np.int16)[max(0,y-24):y+15,max(0,x-19):x+20,:3].reshape(-1,3)
    enemy_colors=np.unique(opponents,axis=0)
    ally_colors=np.unique(allies,axis=0) if allies else []
    if distinct(pixels,enemy_colors,ally_colors):
        return True
    # Small/partly covered species often expose only one distinctive palette
    # color in the sprite crop. Still require a clear enemy-over-ally match;
    # this lets arbitrary wild species through without treating an ally as a
    # target just because the enemy has a red HP bar somewhere on screen.
    yes,kinds=support(pixels,exclusive(enemy_colors,ally_colors))
    no,_=support(pixels,exclusive(ally_colors,enemy_colors))
    return kinds>=1 and yes>=6 and yes>=no+3
