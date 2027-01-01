"""Identify the active battler using live party portraits and the partner panel."""

from functools import lru_cache
import json
from hashlib import sha256
from pathlib import Path
import time

import numpy as np
from PIL import Image

from forest_priority import COLORS, FACES, OWN_FACES
from karp_vision import BUDEW, ROSELIA, rat_portrait
from precise_hit import BODY, REEF_WATERS, gauges


# Captured Kricketot portrait and its distinct field colors. Its portrait uses a different palette.
KRICKETOT_FACE = '9c6aea24331dd8113d5114f9f02b60eb33f74d68bcb3a0b7477d1ccd211886e7'
KRICKETOT_BODY = np.array([(152,48,16),(216,64,24),(112,32,8),(80,24,8)])
# The native portraits in next-real-fight have very different colours from
# the arena sprites. Use exact portrait matches to identify their palettes.
NINJASK_FACE = '81c572b3bec7bdb17352cd23d7e30e30eac8bdf860e1619c170fe177e82138e9'
WURMPLE_FACE = '22986d9956bd622e2863509eacd56ec05804818dc699387973586f3c2419fe46'
NINJASK_BODY = np.array([(240,208,80),(216,168,80),(208,208,200),(64,64,88),(240,104,16)])
WURMPLE_BODY = np.array([(200,88,96),(96,64,64),(240,120,104),(152,80,80),(224,104,104)])
# Measured in the native Bug Bite Forest and Blue Nest Pass captures. A
# portrait identifies a palette only. Neither species nor position grants a
# team label without the current HP gauge.
EXTRA_PALETTES = {
    'ed25c8be2353fd86fb82fbf2f539d2775e53e4eb87f0d477463b8e9e972f97b0':
        ('Shellos', np.array([(0,120,176),(8,88,120),(248,216,112),(0,160,224),(160,136,56),(72,112,8)])),
    # An evolved Paras. Sampled from its own body in combat.
    'dd0a4ff706147e25d00f60797183ab4c6e06ad533a3f03cdf1fd4fb900120412':
        ('Parasect', np.array([(248,88,88),(224,48,48),(160,16,16),(120,32,16),(248,240,88),(208,200,48)])),
    # Coral Reef. Exact portraits and independently sampled combat colors.
    'fe56fa362149b8cbb015cb553495561c811d101f32146a5e6d544d7b80e6442f':
        ('Horsea', np.array([(166,202,240),(64,96,128),(96,128,192),(128,128,64),(224,192,64)])),
    'fa889aa18075080c6408944d40eaa965175ca177d4aa7b28ad0a5139dbe18cf6':
        ('Corsola', np.array([(248,168,192),(136,16,16),(224,104,136),(248,208,216),(184,56,88)])),
    '5025ed9881c7007702ab27b481fc4c6ec57db7fb2a994e3090b44ea024a817cb':
        ('Remoraid', np.array([(56,72,120),(96,136,160),(176,216,208),(136,168,184),(208,240,240)])),
    'ea64cd0277c2e148e36d228f1523d76c9049118a60f6d89f1ad2d736a80bf2a4':
        ('Mantyke', np.array([(184,216,232),(0,144,216),(136,160,176),(0,72,104),(0,104,160)])),
    'e1777511e2581e350c181a26a1ef14720eb0f4bf396d36ae97c996eb7999d2a9':
        ('Clamperl', np.array([(0,40,80),(48,88,200),(96,136,240),(40,64,128),(208,112,128)])),
    '7b4b902946df7a8b92d76815b7df0bf409fc2647375dc8d41c630c080be8c1d3':
        ('Yanma', np.array([(208,64,0),(144,48,0),(80,176,32),(248,120,64),(128,232,32)])),
    '08170fe40232b38ded3b6dfc1134bbd7fa6b320e9359d8c648193fd79a9bd04a':
        ('Ledyba', np.array([(80,32,16),(176,64,40),(240,152,48),(240,224,112)])),
    'f3b46a5962303679eec198cf582a1456fd26107f945c253ff5bb0a7bd46b67fe':
        ('Combee', np.array([(248,200,8),(168,128,0),(72,56,0),(112,88,0),(232,112,0)])),
    '2f12060cc0de9b7984298661636298ccc3a54d864a942afc23c085b976f9d6a3':
        ('Hoothoot', np.array([(184,136,64),(88,48,56),(232,168,144),(120,88,80),(200,160,120)])),
    '1623858c364b62d8ddb037e41e0981b264bea1d933235aa9be21d02f513bdbb8':
        ('Starly', np.array([(152,136,128),(112,96,96),(56,56,48),(88,88,80),(88,72,72)])),
}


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


LOOKS=None          # file that keeps LEARNED for the next session
LEARNED={}          # portrait digest -> body colors seen on that battler's own turn
_first_look={}


def body_colors(frame):
    """Colors that belong to the centered body and to nothing else in the arena."""
    view=np.asarray(frame)[...,:3]
    arena=view[30:438,:829].astype(np.uint32)
    packed=(arena[...,0]<<16)|(arena[...,1]<<8)|arena[...,2]
    inside=packed[219-30:255-30,456:504]
    values,counts=np.unique(inside,return_counts=True)
    chosen=[]
    for value,count in zip(values.tolist(),counts.tolist()):
        color=value>>16,value>>8&255,value&255
        if count<8 or max(color)<55 or min(color)>235:
            continue
        y,x=np.nonzero(inside==value)
        if (count>=.7*np.count_nonzero(packed==value)
                and abs(x.mean()-20)<=11 and abs(y.mean()-22)<=11):
            chosen.append((count,color))
    chosen.sort(reverse=True)
    if len(chosen)<4 or sum(count for count,_ in chosen)<90:
        return None
    return np.array([color for _,color in chosen[:8]])


def learn_newcomer(frame,greens):
    """Learn an unfamiliar battler of ours, such as a partner that just evolved.

    The countdown runs only on our turns and the camera centers the acting
    battler. With one familiar portrait on our side and a body in the center
    that shows none of its colors, the other one is acting. Two looks a second
    apart must agree, because the camera can still be moving at first.
    """
    import play
    strange=[i for i,face in enumerate(greens) if not known_species(face)]
    hud=frame.info.get("hud",{})
    if (len(strange)!=1 or len(greens)!=2 or hud.get("chooser") or hud.get("ok")
            or not frame.info.get("game_window_active",True) or not play.owns_turn(frame)):
        return None
    seen=body_colors(frame)
    if seen is None:
        return None
    others=[greens[1-strange[0]],*(face for side,face,_ in gauges(frame) if side=="red" and known_species(face))]
    center=np.asarray(frame)[219:255,456:504,:3].astype(np.int16).reshape(-1,3)
    for face in others:
        if support(center,exclusive(sprite_palette(face),seen))[0]>12 or len(exclusive(seen,sprite_palette(face)))<4:
            return None
    now=frame.info.get("captured")
    if now is None:
        now=time.monotonic()
    key=sha256(greens[strange[0]].tobytes()).hexdigest()
    before=_first_look.get(key)
    if before is None or not 0<=now-before[0]<=60 or len(seen)-len(exclusive(seen,before[1]))<4:
        _first_look[key]=now,seen
        return None
    if now-before[0]<1:
        return None
    LEARNED[key]=seen[(np.abs(seen[:,None]-before[1][None]).max(axis=2)<=9).any(axis=1)]
    _keep_looks()
    print("Learned the look of an unfamiliar teammate:",LEARNED[key].tolist(),flush=True)
    return strange[0]


def learn(face,seen):
    """Keep the body colors of one of ours, measured in this session, for a portrait no table knows."""
    name=sha256(face.tobytes()).hexdigest()
    if name in LEARNED or known_species(face):
        return
    LEARNED[name]=np.asarray(seen,dtype=np.int16)
    _keep_looks()


def forget_wrong_look(frame,face):
    """Drop a kept look when the battler it belongs to is in the center and shows none of its colors."""
    name=sha256(face.tobytes()).hexdigest()
    if name not in LEARNED:
        return False
    center=np.asarray(frame)[219:255,456:504,:3].astype(np.int16).reshape(-1,3)
    if support(center,LEARNED[name])[0]>12:
        return False
    del LEARNED[name]
    _keep_looks()
    return True


def _keep_looks():
    _portrait_palette.cache_clear()
    _center_match.cache_clear()
    if LOOKS is not None:
        try:
            fresh=LOOKS.with_suffix(".new")
            fresh.write_text(json.dumps({key:value.tolist() for key,value in list(LEARNED.items())[-200:]}),encoding="utf-8")
            fresh.replace(LOOKS)
        except OSError:
            pass


def remember_looks(path):
    """Use the looks learned in earlier sessions, so a partner is unknown only in its very first fight."""
    global LOOKS
    if LOOKS==path:
        return
    LOOKS=path
    try:
        saved=json.loads(path.read_text(encoding="utf-8"))
        for key,value in saved.items():
            colors=np.asarray(value,dtype=np.int16)
            if len(key)==64 and colors.ndim==2 and colors.shape[1]==3 and len(colors)>=4:
                LEARNED.setdefault(key,colors)
    except (OSError,ValueError,AttributeError,TypeError):
        return
    _portrait_palette.cache_clear()
    _center_match.cache_clear()


def sprite_palette(face):
    if face.shape==(20,21,3) and face.dtype==np.uint8:
        return _portrait_palette(face.tobytes()).copy()
    return _decode_palette(face)


@lru_cache(maxsize=96)
def _portrait_palette(pixels):
    return _decode_palette(np.frombuffer(pixels,dtype=np.uint8).reshape(20,21,3))


def _decode_palette(face):
    for species,palette in COLORS.items():
        if matches(face,FACES[species]):
            return np.array(sorted(palette))
    if matches(face,OWN_FACES[0]):
        return np.array(BUDEW)
    if matches(face,OWN_FACES[1]):
        return np.array(ROSELIA)
    digest=sha256(face.tobytes()).hexdigest()
    if digest in EXTRA_PALETTES:
        return EXTRA_PALETTES[digest][1]
    if digest==NINJASK_FACE:
        return NINJASK_BODY
    if digest==WURMPLE_FACE:
        return WURMPLE_BODY
    if digest==KRICKETOT_FACE:
        return KRICKETOT_BODY
    if digest in LEARNED:
        return LEARNED[digest]
    for kind,palette in BODY.items():
        if (reference:=field_portrait(kind)) is not None and matches(face,reference):
            return np.array(palette)
    return colors(face)


def known_species(face):
    """Whether sprite_palette uses body colors instead of the portrait's own."""
    return not np.array_equal(sprite_palette(face),colors(face))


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
        # Green bars follow initiative. A fast partner can be first.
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


STATUS_BUBBLE=(203,156,131)


def status_owners(frame):
    """{tile: "paralyzed", "poisoned" or "other"}: who the status bubbles belong to, counted from the battler in the middle.

    A bubble floats 31 pixels right of and 8 above the middle of its owner's tile, whoever stands below it. In Happy Forest
    on 2026-12-23 it fitted a tile exactly in 76 of 77 pictures, the rest was camera movement. Double Team's copies carry
    none: at 19:06:38, 19:07:06 and 19:07:31 Leech Seed went to copies while the bubble marked the real Scyther.
    Unless a copy falls ill itself: see Copies.marks in campaign_battle.
    """
    known=getattr(frame,"_tabz_owners",None)
    if known is not None:
        return dict(known)
    from scipy import ndimage
    a=np.asarray(frame)[20:446,:829,:3].astype(np.int16)
    skin=np.abs(a-STATUS_BUBBLE).max(axis=2)<=5
    found={}
    if skin.sum()>=200:
        skin|=np.abs(a-(189,130,98)).max(axis=2)<=5
        labels,_=ndimage.label(ndimage.binary_closing(skin,np.ones((5,5))))
        for index,place in enumerate(ndimage.find_objects(labels),1):
            high,wide=place[0].stop-place[0].start,place[1].stop-place[1].start
            if not (22<=wide<=30 and 17<=high<=23 and (labels[place]==index).sum()>=280):
                continue
            x=((place[1].start+place[1].stop)/2-31-480)/32
            y=((place[0].start+place[0].stop)/2+20+8-256)/16
            u,v=(x+y)/2,(y-x)/2
            if max(abs(u-round(u)),abs(v-round(v)))<=.22:
                r,g,b=(a[place][...,i] for i in range(3))
                found[round(u),round(v)]=(
                    "paralyzed" if ((r>200)&(g>200)&(b<160)).sum()>8 else
                    # A dot that grows and shrinks between 12 and 50 pixels: 23 pictures from 2026-12-23 at 21:12:38 on.
                    "poisoned" if (np.abs(a[place]-(185,109,177)).max(axis=2)<=4).sum()>=8 else "other")
    try:
        frame._tabz_owners=dict(found)
    except AttributeError:
        pass
    return found


def friendly_look(frame,tile,roster=None):
    """Whether the body on this tile shows colors that only our own two have. Their noted places can be out of date."""
    roster=gauges(frame) if roster is None else roster
    greens=[face for side,face,_ in roster if side=="green"]
    reds=[face for side,face,_ in roster if side=="red"]
    pixels=_body_pixels(frame,476+32*(tile[0]-tile[1]),240+16*(tile[0]+tile[1]))
    for face in greens:
        if any(matches(face,red) for red in reds):
            continue
        own=sprite_palette(face)
        for red in reds:
            own=exclusive(own,sprite_palette(red))
        count,kinds=support(pixels,own)
        if count>=45 and kinds>=3:
            return True
    return False


def behind_status_bubble(frame,greens):
    """Name the centered battler when a teammate's status bubble covers it.

    The solid bubble (paralysis, confusion) floats beside its owner, over the
    next tile. The camera centers the active battler, so a teammate in plain
    sight beside the center proves that the other one is behind the bubble.
    """
    if len(greens)!=2:
        return None
    view=np.asarray(frame)[...,:3].astype(np.int16)
    center=view[219:255,456:504]
    if (np.abs(center-STATUS_BUBBLE).max(axis=2)<=4).sum()<150:
        return None
    reds=[face for side,face,_ in gauges(frame) if side=="red"]
    around=view[175:300,380:580].copy()
    around[219-175:255-175,456-380:504-380]=0
    beside=[]
    for index in (0,1):
        own=exclusive(sprite_palette(greens[index]),sprite_palette(greens[1-index]))
        for face in reds:
            own=exclusive(own,sprite_palette(face))
        count,kinds=support(around.reshape(-1,3),own)
        if count>=45 and kinds>=3 and not any(matches(greens[index],face) for face in reds):
            beside.append(index)
    return 1-beside[0] if len(beside)==1 else None


def centered_party_slot(frame,greens):
    if len(greens)==1:
        return 0
    slot=_visible_party_slot(frame,greens)
    if slot is None:
        slot=behind_status_bubble(frame,greens)
        if slot is None:
            slot=learn_newcomer(frame,greens)
    if slot is not None and len(greens)==2 and stands_beside(frame,greens[slot]):
        return 1-slot
    return slot


def stands_beside(frame,face):
    """Whether the body with this portrait is whole on a tile next to the center, and only its edge reaches the center.

    On 2026-12-23 at 08:02:59 a tree hid Roselia, whose turn it was. Parasect stood on the next tile, 215 of his pixels
    there and a few in the middle, and he was taken for the one acting. Eleven seconds and the turn were lost."""
    palette=sprite_palette(face)
    amount=lambda u,v:support(_body_pixels(frame,476+32*(u-v),240+16*(u+v)),palette)[0]
    middle=amount(0,0)
    return middle<100 and any(amount(u,v)>=max(100,4*middle) for u in (-1,0,1) for v in (-1,0,1) if (u,v)!=(0,0))


def _visible_party_slot(frame,greens):
    # The field camera centers the active battler. Compare only the sprite
    # pixels: including the surrounding green movement tiles can make a
    # yellow/green ally palette look like the wrong party portrait.
    if isinstance(frame,Image.Image) and frame.mode=="RGB" and all(
            face.shape==(20,21,3) and face.dtype==np.uint8 for face in greens):
        return _center_match(frame.crop((456,219,504,255)).tobytes(),tuple(g.tobytes() for g in greens))
    pixels=np.asarray(frame)[219:255,456:504,:3].astype(np.int16).reshape(-1,3)
    return _center_slot(pixels,greens)


@lru_cache(maxsize=12)
def _center_match(center,portraits):
    # Cache the pixel classifier only. Each call still reads the camera and
    # all current portraits. Turn, panel and lease evidence remain live.
    pixels=np.frombuffer(center,np.uint8).astype(np.int16).reshape(-1,3)
    greens=[np.frombuffer(face,np.uint8).reshape(20,21,3) for face in portraits]
    return _center_slot(pixels,greens)


def _center_slot(pixels,greens):
    palettes=[sprite_palette(face) for face in greens]
    # The tree or pose can hide part of the centered sprite. Use a weaker
    # palette comparison only when the compact crop still favors one portrait.
    scores=[];strong=[]
    for index,palette in enumerate(palettes):
        other=np.concatenate([p for j,p in enumerate(palettes) if j!=index])
        own_unique=exclusive(palette,other)
        other_unique=exclusive(other,palette)
        yes,kinds=support(pixels,own_unique)
        no,_=support(pixels,other_unique)
        if kinds>=2 and yes>=24 and yes>=2*no+8:
            strong.append(index)
        scores.append((yes-1.5*no,yes,kinds,index))
    if len(strong)==1:
        return strong[0]
    if len(scores)==2 and len(pixels)==36*48 and all(yes>=24 and kinds>=2 for _,yes,kinds,_ in scores):
        # A teammate on the next tile fills part of the crop. The acting one owns the middle.
        middle=pixels.reshape(36,48,3)[8:34,10:32].reshape(-1,3)
        first,second=(support(middle,exclusive(palettes[i],palettes[1-i]))[0] for i in (0,1))
        if max(first,second)>=24 and max(first,second)>=2*min(first,second)+8:
            return int(second>first)
        return None
    scores.sort(reverse=True)
    if len(scores)>1:
        best,second=scores[0],scores[1]
        if best[1]>=12 and best[2]>=1 and best[0]-second[0]>=8:
            return best[3]
    return None


def portrait_name(face):
    """Match a partner-panel title against the current roster, independent of order."""
    digest=sha256(face.tobytes()).hexdigest()
    known={NINJASK_FACE:'ninjask',WURMPLE_FACE:'wurmple',KRICKETOT_FACE:'kricketot'}
    if digest in known:
        return known[digest]
    if digest in EXTRA_PALETTES:
        return EXTRA_PALETTES[digest][0].casefold()
    for name,ref in {**FACES,'budew':OWN_FACES[0],'roselia':OWN_FACES[1]}.items():
        if matches(face,ref):
            return name.casefold()
    for kind in BODY:
        ref=field_portrait(kind)
        if ref is not None and matches(face,ref):
            return {'wild_rattata':'rattata','meadow_gold':'sentret','meadow_brown':'zigzagoon'}.get(kind,kind)
    return None


def visible_main_tile(frame,roster,main):
    """Find one off-center player using unique colors and the current green gauge."""
    from karp_vision import roselia
    greens=[face for side,face,_ in roster if side=="green"]
    enemies=[face for side,face,_ in roster if side=="red"]
    if len(greens)!=2 or main not in (0,1) or not enemies:
        return None
    player=greens[main]
    others=[greens[1-main],*enemies]
    if any(matches(face,player) for face in others):
        return None
    kind=portrait_name(player)
    if kind=="roselia":
        # Verify the distinctive red/blue rose in addition to leaf colors.
        bodies=roselia(np.asarray(frame)[:449],())
        if len(bodies)!=1:
            return None
        x,y=bodies[0]["x"],bodies[0]["y"]
        u=(x-476)/64+(y-241)/32
        v=(476-x)/64+(y-241)/32
        tile=round(u),round(v)
        return tile if tile!=(0,0) and max(abs(u-tile[0]),abs(v-tile[1]))<=.26 else None
    # For other recognized party members, count exact exclusive swatches
    # by ground tile. Ignore common forest, meadow and overlay colors.
    from any_vision import FOREST,MEADOW
    competing=np.concatenate([*(sprite_palette(face) for face in others),np.asarray(FOREST),np.asarray(MEADOW)])
    palette=exclusive(sprite_palette(player),competing)
    if len(palette)<3:
        return None
    rgb=np.asarray(frame)[:438,:829]
    packed=(rgb[...,0].astype(np.uint32)<<16)|(rgb[...,1].astype(np.uint32)<<8)|rgb[...,2]
    mask=np.zeros(packed.shape,dtype=bool)
    for r,g,b in palette:
        mask|=packed==((int(r)<<16)|(int(g)<<8)|int(b))
    mask[:30]=False
    mask[322:,:69]=False
    mask[383:,:355]=False
    y,x=np.nonzero(mask)
    if not 32<=len(x)<=450:
        return None
    if np.ptp(x)>30 or np.ptp(y)>30:
        # A relative of the same family, such as a wild Paras beside our Parasect, shares a few shades. Keep the one body
        # that holds nearly all of them.
        from scipy import ndimage
        groups,_=ndimage.label(ndimage.binary_dilation(mask,iterations=3))
        sizes=np.bincount(groups[y,x])
        largest=int(sizes.argmax())
        if sizes[largest]<max(32,.7*len(x)):
            return None
        keep=groups[y,x]==largest
        y,x=y[keep],x[keep]
    u=(x-476)/64+(y-241)/32
    v=(476-x)/64+(y-241)/32
    tile=round(float(np.median(u))),round(float(np.median(v)))
    if tile==(0,0) or (np.abs(u-tile[0])>.6).any() or (np.abs(v-tile[1])>.6).any():
        return None
    _,shades=support(rgb[y,x].astype(np.int16),palette)
    return tile if shades>=3 else None


def tree_canopy(frame):
    """Require a measured multicolor canopy in the active body crop."""
    import onix
    # A large opponent in front of ours hides it just as well: on 2026-12-31 from 19:34:21 Roselia stood behind an Onix, and
    # whole turns passed because nobody was to be seen in the middle.
    return canopy_at(frame,476,241) or onix.covers(frame,(0,0))


def canopy_at(frame,x,y):
    """Whether a tree hides a body drawn at this point. The leaves tell, not the name of the map: on 2026-12-23 five of
    Parasect's turns in Happy Forest were lost because only three other maps were listed here."""
    pixels=_body_pixels(frame,x,y)
    return any(cover>=420 and shades>=3 for cover,shades in (support(pixels,leaves) for leaves in CANOPIES))


CANOPIES=(np.array(((96,112,40),(104,144,48),(24,96,40),(128,136,80))),        # Bug Bite Forest
          np.array(((168,196,45),(209,224,46),(127,169,45),(105,132,58))))     # Mellow Meadow, Happy Forest


def rocks(frame,reach=7):
    """Tiles with a beach rock, by the green moss at its foot. Nobody can walk or shoot through one.

    A small rock shows 174 of these pixels and a large one 373. Where somebody stands in front, 134 were left.
    """
    if frame.info.get("hud",{}).get("map")!="Pinchin' Sands":
        return set()
    a=np.asarray(frame.convert("RGB"))[:446]
    moss=np.zeros(a.shape[:2],dtype=np.int32)
    y,x=np.nonzero(a[...,0]-np.uint8(45)<=6)           # both greens have 48 red; few other pixels do, so this is quick
    near=a[y,x].astype(np.int16)
    fits=(np.abs(near-(48,104,64)).max(1)<=3)|(np.abs(near-(48,80,72)).max(1)<=3)
    moss[y[fits],x[fits]]=1
    total=np.pad(moss.cumsum(0).cumsum(1),((1,0),(1,0)))
    found=set()
    for u in range(-reach,reach+1):
        for v in range(-reach,reach+1):
            x,y=480+32*(u-v),256+16*(u+v)
            if (20<=x<820 and 12<=y<430 and
                    total[y+9,x+21]-total[y-12,x+21]-total[y+9,x-20]+total[y-12,x-20]>=100):
                found.add((u,v))
    return found


def covered_partner_main(frame,roster,main,mp):
    """Find the visible teammate, in either direction, on a covered turn.

    The off-center slot must be unique among all green and red units.
    Neither a panel title nor a remembered coordinate locates the actor.
    """
    from move_footprint import analyse
    from lighting import STRONG
    if type(mp) is not int or not 0<=mp<=10 or not tree_canopy(frame):
        return None
    tile=visible_main_tile(frame,roster,main)
    if tile is None or visible_main_tile(frame,roster,1-main) is not None:
        return None
    paint=analyse(frame,(480,256),strong=STRONG)
    legal={(p["u"],p["v"]) for p in paint["movement"]}
    aim={(p["u"],p["v"]) for p in paint["aim"]}
    if aim:
        # The range of an open card surrounds whoever acts as well.
        return tile if not legal and sum(abs(a)+abs(b)==1 for a,b in aim)>=2 else None
    if mp==0:
        return None if legal else tile
    if ((0,0) in legal or not any(abs(a)+abs(b)==1 for a,b in legal) or
            any(abs(a)+abs(b)>mp for a,b in legal)):
        return None
    return tile


def uniform_hostile_kind(frame):
    """Identify a group only when every red portrait uniquely matches one known species."""
    enemies=[face for side,face,_ in gauges(frame) if side=="red"]
    if not enemies:
        return None
    references={**FACES, **{kind:field_portrait(kind) for kind in BODY}}
    kinds=set()
    for face in enemies:
        extra=EXTRA_PALETTES.get(sha256(face.tobytes()).hexdigest())
        candidates=[kind for kind,reference in references.items()
                    if reference is not None and matches(face,reference)]
        if extra:
            candidates.append(extra[0])
        if len(candidates)!=1:
            return None
        kinds.add(candidates[0])
        if len(kinds)>1:
            return None
    return next(iter(kinds))


def _body_pixels(frame,x,y):
    # Keep the sample inside one sprite. At 32 x 16 tile spacing a taller
    # rectangle can borrow a neighbour's colors, especially after a knockout.
    return np.asarray(frame.crop((x-12,y-10,x+13,y+11)).convert("RGB"),
                      dtype=np.int16).reshape(-1,3)


def _owned_camera(frame,greens,slot):
    import play
    hud=frame.info.get("hud",{})
    if (len(greens)!=2 or slot not in (0,1) or hud.get("playerRosterMissing") or
            not frame.info.get("game_window_active",True) or hud.get("chooser") or hud.get("ok")
            or not play.owns_turn(frame)):
        return False
    return centered_party_slot(frame,greens)==slot


def partner_face(frame,main):
    """Record a partner portrait only on its own visible, controlled turn."""
    hud=frame.info.get("hud",{})
    if main not in (0,1) or hud.get("turnRole")=="me" or hud.get("playerPartyIndex")!=main:
        return None
    greens=[face for side,face,_ in gauges(frame) if side=="green"]
    if (not _owned_camera(frame,greens,1-main) or matches(*greens) or
            not _fixed_body(frame,(0,0),exclusive(sprite_palette(greens[1-main]),sprite_palette(greens[main])))):
        return None
    return sha256(greens[1-main].tobytes()).hexdigest()


def _fixed_body(frame,tile,palette,*,lift=0):
    """Measure the body in its own 25x21 window, centered on the predicted cell."""
    u,v=tile
    x,y=476+32*(u-v),241+16*(u+v)-lift
    if not (12<=x<817 and 35<=y<425) or (y>=315 and x<81) or (y>=370 and x<365):
        return None
    pixels=_body_pixels(frame,x,y)
    match=np.abs(pixels[:,None,:]-palette[None,:,:]).max(axis=2)<=7
    if (match.sum(axis=0)>=3).sum()<3:
        return None
    yy,xx=np.nonzero(match.any(axis=1).reshape(21,25))
    if len(xx)<40:
        return None
    dx,dy=xx.mean()-12,yy.mean()-10
    if abs(dx)<=5 and abs(dy)<=6:
        return x+dx,y+dy


def _paired_lookalike(frame,foe,greens,reds):
    """Re-validate both matching bodies and the other green on every frame."""
    hud=frame.info.get("hud",{})
    main=hud.get("playerPartyIndex")
    expected=foe.get("partner_tile")
    target=(foe.get("du"),foe.get("dv"))
    if (len(greens)!=2 or not reds or main not in (0,1) or hud.get("turnRole")=="ally"
            or not expected or expected==(0,0) or target==(0,0) or None in target
            or target==expected):
        return False
    partner=greens[1-main]
    if (foe.get("partner_face")!=sha256(partner.tobytes()).hexdigest()
            or not all(matches(red,partner) for red in reds) or matches(reds[0],greens[main])
            or not _owned_camera(frame,greens,main)):
        return False
    u,v=target
    if abs(foe["x"]-(476+32*(u-v)))>8 or abs(foe["y"]-(241+16*(u+v)))>8:
        return False
    palette=exclusive(sprite_palette(partner),sprite_palette(greens[main]))
    # Adjacent cells project 32 pixels across and 16 vertically. That is
    # sufficient separation for two 25x21 crops, provided both measured
    # bodies still agree with their projections and the crops do not overlap.
    if len(reds)>1:
        group=foe.get("partner_group",())
        if (len(group)!=len(reds) or len(set(group))!=len(group)
                or target not in group or expected in group or (0,0) in group):
            return False
        # Verify the entire formation again, not merely the selected body.
        # If any of the identical sprites moves or disappears, drop the proof.
        centers=[_fixed_body(frame,t,palette) for t in (*group,expected)]
        if not all(centers):
            return False
        return all(abs(a[0]-b[0])>=25 or abs(a[1]-b[1])>=21
                   for i,a in enumerate(centers) for b in centers[:i])
    friend=_fixed_body(frame,expected,palette)
    enemy=_fixed_body(frame,target,palette)
    return bool(friend and enemy and
                (abs(friend[0]-enemy[0])>=25 or abs(friend[1]-enemy[1])>=21))


def bind_partner_position(frame,foes,relative_tile,prior_face):
    """Resolve distinct visible bodies against a verified partner camera fix.

    A crossing, occlusion or a mismatch between red portraits and bodies discards the fix.
    The hints are checked again by hostile_appearance before each dispatch.
    """
    for foe in foes:
        foe.pop("partner_tile",None)
        foe.pop("partner_face",None)
        foe.pop("partner_group",None)
    if not relative_tile or not prior_face:
        return foes
    party=gauges(frame)
    greens=[face for side,face,_ in party if side=="green"]
    reds=[face for side,face,_ in party if side=="red"]
    proof=dict(partner_tile=tuple(relative_tile),partner_face=prior_face)
    if len(reds)>1:
        candidates=[f for f in foes if not f.get("hidden") and
                    (f.get("du"),f.get("dv")) not in (tuple(relative_tile),(0,0))]
        if len(candidates)!=len(reds):
            return foes
        proof["partner_group"]=tuple((f["du"],f["dv"]) for f in candidates)
        if all(_paired_lookalike(frame,dict(f,**proof),greens,reds) for f in candidates):
            for f in candidates:
                f.update(proof)
    else:
        hits=[f for f in foes if not f.get("hidden") and _paired_lookalike(frame,dict(f,**proof),greens,reds)]
        if len(hits)==1:
            hits[0].update(proof)
    return foes


def centered_lookalike(frame,foe,greens,reference,pixels):
    """Disambiguate an identical red and green portrait only on its own turn.

    The camera pins the active ally to the origin. We must actually see that
    sprite AND a separate matching body at another tile. A previously saved
    ally position is never enough after knockback or a change of camera.
    """
    tile=(foe.get("du"),foe.get("dv"))
    if None in tile or tile==(0,0):
        return False
    slots=[i for i,g in enumerate(greens) if matches(g,reference)]
    if len(slots)!=1 or centered_party_slot(frame,greens)!=slots[0]:
        return False
    u,v=tile
    x,y=foe["x"],foe["y"]
    if abs(x-476)<22 and abs(y-241)<22:
        return False
    if abs(x+4-(480+32*(u-v)))>13 or abs(y+15-(256+16*(u+v)))>12:
        return False
    others=[sprite_palette(g) for i,g in enumerate(greens) if i!=slots[0]]
    palette=exclusive(sprite_palette(reference),np.concatenate(others) if others else [])
    for region in (_body_pixels(frame,476,241),pixels):
        count,kinds=support(region,palette)
        if count<30 or kinds<3:
            return False
    return True


def adjacent_bodies(frame,roster):
    """At corners two opposing sprites can touch and merge into one component.
    Check each adjacent tile independently, never searching beyond its center."""
    area=frame.info.get("hud",{}).get("map")
    if area not in ("Bug Bite Forest",*REEF_WATERS):
        return {}
    types=({"ledyba","kricketot","weedle"} if area=="Bug Bite Forest" else
           {"remoraid","mantyke","clamperl","corsola","horsea"})
    greens=[face for side,face,_ in roster if side=="green"]
    if not greens:
        return {}
    reds={}
    for side,face,_ in roster:
        if side=="red" and (name:=portrait_name(face)) in types:
            reds.setdefault(name,[]).append(face)
    if not reds:
        return {}
    friends=np.concatenate([sprite_palette(g) for g in greens])
    hits={}
    for name,faces in reds.items():
        if any(matches(g,faces[0]) for g in greens):
            continue
        palette=exclusive(sprite_palette(faces[0]),friends)
        matches_here=[]
        for u,v in ((-1,0),(0,-1),(1,0),(0,1)):
            center=_fixed_body(frame,(u,v),palette)
            if center is None:
                continue
            x,y=map(round,center)
            count,kinds=support(_body_pixels(frame,x,y),palette)
            if count<55 or kinds<3:
                continue
            foe=dict(du=u,dv=v,x=x,y=y,n=count,size=(24,20),
                     sig=list(map(tuple,palette)),near_species=name)
            if hostile_appearance(frame,foe,roster):
                matches_here.append(((u,v),foe))
        if len(matches_here)<=len(faces):
            for tile,foe in matches_here:
                hits.setdefault(tile,[]).append(foe)
    return {tile:items[0] for tile,items in hits.items() if len(items)==1}


def nearby_yanma(frame,roster):
    """The flapping wings and attack streaks merge into a 46px blob in the forest.
    Locate the smaller body with colors unique to the current red portrait."""
    if frame.info.get("hud",{}).get("map")!="Bug Bite Forest":
        return {}
    reds=[face for side,face,_ in roster if side=="red" and portrait_name(face)=="yanma"]
    greens=[face for side,face,_ in roster if side=="green"]
    if not reds or not greens or any(matches(face,reds[0]) for face in greens):
        return {}
    palette=exclusive(sprite_palette(reds[0]),np.concatenate([sprite_palette(g) for g in greens]))
    if len(palette)<4:
        return {}
    found={}
    for u in range(-3,4):
        for v in range(-3,4):
            if not 0<abs(u)+abs(v)<=3:
                continue
            center=_fixed_body(frame,(u,v),palette,lift=6)
            if center is None:
                continue
            x,y=map(round,center)
            count,kinds=support(_body_pixels(frame,x,y),palette)
            if count>=80 and kinds>=4:
                found[u,v]=dict(du=u,dv=v,x=x,y=y,n=count,size=(24,20),
                                sig=list(map(tuple,palette)),hover_species="yanma")
    return found if len(found)<=len(reds) else {}


def peeks_out(frame,foe):
    """Feet and rim of a creature under a solid status bubble. Its column and foot line must fit its tile."""
    if not 50<=foe.get("n",0)<100 or len(foe.get("sig",()))<5:
        return False
    x,y,across,down=int(foe["x"]),int(foe["y"]),foe["du"]-foe["dv"],foe["du"]+foe["dv"]
    if abs(x-480-32*across)>8 or not -30<=y-256-16*down<=0:
        return False
    cover=np.asarray(frame.crop((x-20,y-34,x+21,y+10)))[...,:3].astype(np.int16)
    return bool((np.abs(cover-STATUS_BUBBLE).max(axis=2)<=4).sum()>=200)


def bubble_over(frame):
    """Whether the status bubble of a neighbor hides the battler in the middle. 320 to 353 pixels of it lay there on
    2026-12-23 from 23:43:18 on, and 60 when it only touched the edge."""
    from any_vision import sign
    return bool(sign(np.asarray(frame.convert("RGB"))[219:255,456:504].astype(np.int16)).sum()>=200)


def under_a_bubble(frame,point):
    """A status bubble moves over whoever stands there and shows other parts of it in every picture.

    On 2026-12-23 from 16:18:58 to 16:19:05 five attacks on a Wingull beside Roselia were withheld because the wing tips
    seen a moment before were covered now. Nobody else moves in our turn, so it still stands where the plan saw it."""
    from any_vision import sign
    x,y=map(int,point)
    return bool(sign(np.asarray(frame.convert("RGB"))[max(0,y-26):y+14,max(0,x-24):x+25].astype(np.int16)).sum()>=200)


def lone_body(frame,foe,roster=None):
    """An unfamiliar creature is wild once it cannot be one of ours.

    With one green gauge the only friendly body is the centered caster, so no
    species table is needed. With a partner, both friendly species must be
    known, and the body must show neither one's colors. The planning frame's
    own colors must still be on this tile in every later capture, and must
    not be terrain.
    """
    roster=gauges(frame) if roster is None else roster
    greens=[face for side,face,_ in roster if side=="green"]
    reds=[face for side,face,_ in roster if side=="red"]
    if (len(greens) not in (1,2) or not reds or foe.get("hidden")
            or (foe.get("du"),foe.get("dv")) in ((0,0),(None,None))
            # A wing tip beside a tree does not show which tile it stands on.
            or foe.get("n",0)<(60 if foe.get("veiled") else 100) and not peeks_out(frame,foe)):
        return False
    x,y=int(foe["x"]),int(foe["y"])
    if not (12<=x<829 and 24<=y<438) or (abs(x-476)<14 and abs(y-241)<14):
        return False
    sig=np.asarray(foe.get("sig",()),dtype=np.int16)
    if sig.ndim!=2 or len(sig)<4 or sig.shape[1]!=3:
        return False
    if len(greens)==2:
        if (not all(known_species(face) for face in greens)
                or any(matches(green,red) for green in greens for red in reds)):
            return False
        ours=np.unique(np.concatenate([sprite_palette(face) for face in greens]),axis=0)
        if support(_body_pixels(frame,x,y),ours)[0]>12:
            return False
        # A damage bubble or a floor ripple under one of ours joins its shape and moves the measured center off
        # the body, which then stands higher up in the same shape.
        for lift in () if foe.get("large") else range(6,int(foe.get("size",(0,0))[1])-19,4):
            if y-lift>=24 and support(_body_pixels(frame,x,y-lift),ours)[0]>30:
                return False
        # The colors of the whole shape still give it away.
        mine=exclusive(ours,np.concatenate([sprite_palette(face) for face in reds]))
        vivid=sig[np.ptp(sig,axis=1)>20]
        if len(mine) and len(vivid) and (np.abs(vivid[:,None]-mine[None]).max(axis=2)<=4).any(axis=1).sum()>=3:
            return False
    from any_vision import scenery_mask,FOREST,MEADOW
    area=frame.info.get("hud",{}).get("map")
    ground={"Bug Bite Forest":(88,144,0),"Blue Nest Pass":(80,184,24)}.get(area)
    if ground is not None:
        # A fading turn banner recolors scenery as well as creatures.
        turf=np.asarray(frame)[60:400:4,200:800:4,:3].astype(np.int16)
        if (np.abs(turf-ground).max(axis=2)<=4).sum()<300:
            return False
    if area in ("Bug Bite Forest","Mellow Meadow","Blue Nest Pass"):
        shown=sig.astype(np.uint8)[None]
        terrain=(scenery_mask(shown,FOREST) if area=="Bug Bite Forest" else scenery_mask(shown,MEADOW))[0]
        sig=sig[~terrain]
        if len(sig)<3:
            return False
    body=np.asarray(frame.crop((max(0,x-20),max(0,y-26),x+21,y+14)))[...,:3].astype(np.int16)
    masks=[np.abs(body-color).max(axis=2)<=2 for color in sig]
    counts=[int(mask.sum()) for mask in masks]
    if sum(counts)<45 or sum(n>=4 for n in counts)<min(4,len(counts)):
        return False
    if foe.get("veiled"):
        # A status bubble hides its middle, and has to be there still.
        from any_vision import sign
        return bool(sign(body).sum()>=150)
    # Two neighbors joined into one shape are centered on the empty tile
    # between them. A real body has its colors over its own foot tile.
    left=max(0,x-20)
    middle=sum(int(mask[:,max(0,x-9-left):x+10-left].sum()) for mask in masks)
    return middle>=.35*sum(counts)


def hostile_appearance(frame,foe,roster=None):
    """Re-read the body under the proposed target on every capture.

    Candidate signatures belong to the planning frame. They may rank a
    target, but cannot prove it is still on a tile at dispatch time.
    """
    if foe.get("hidden") or (foe.get("du"),foe.get("dv"))==(0,0):
        return False
    roster=gauges(frame) if roster is None else roster
    if foe.get("whole")=="onix":
        import onix
        return any(side=="red" for side,_,_ in roster) and any(
            (one["du"],one["dv"])==(foe["du"],foe["dv"]) for one in onix.find(frame))
    if foe.get("marked"):
        if any(side=="red" for side,_,_ in roster) and (foe["du"],foe["dv"]) in status_owners(frame):
            return True
        if not foe.get("sig"):
            return False
    if foe.get("remembered"):
        # Seen this turn before a tree covered it again. It holds as long as the tree does cover that tile.
        from see_through import covers_body
        return any(side=="red" for side,_,_ in roster) and (
            foe.get("bumped",False) or covers_body(frame,(foe["du"],foe["dv"])))
    if foe.get("trusted"):
        return any(side=="red" for side,_,_ in roster)
    if foe.get("lone"):
        return lone_body(frame,foe,roster)
    greens=[face for side,face,_ in roster if side=="green"]
    reds=[face for side,face,_ in roster if side=="red"]
    if not greens or not reds:
        return False
    x,y=int(foe["x"]),int(foe["y"])
    if not (12<=x<829 and 24<=y<438):
        return False
    if foe.get("partner_face"):
        return _paired_lookalike(frame,foe,greens,reds)
    pixels=_body_pixels(frame,x,y)
    if foe.get("near_species"):
        ref=next((r for r in reds if portrait_name(r)==foe["near_species"]),None)
        if (ref is None or any(matches(g,ref) for g in greens)
                or abs(foe["du"])+abs(foe["dv"])!=1
                or frame.info.get("hud",{}).get("map") not in ("Bug Bite Forest",*REEF_WATERS)):
            return False
        palette=exclusive(sprite_palette(ref),np.concatenate([sprite_palette(g) for g in greens]))
        center=_fixed_body(frame,(foe["du"],foe["dv"]),palette)
        count,kinds=support(pixels,palette)
        return bool(center and abs(center[0]-x)<=6 and abs(center[1]-y)<=6 and count>=55 and kinds>=3)
    if foe.get("hover_species")=="yanma":
        ref=next((face for face in reds if portrait_name(face)=="yanma"),None)
        if (ref is None or any(matches(g,ref) for g in greens)
                or frame.info.get("hud",{}).get("map")!="Bug Bite Forest"):
            return False
        palette=exclusive(sprite_palette(ref),np.concatenate([sprite_palette(g) for g in greens]))
        center=_fixed_body(frame,(foe["du"],foe["dv"]),palette,lift=6)
        count,kinds=support(pixels,palette)
        return bool(center and abs(center[0]-x)<=6 and abs(center[1]-y)<=6 and count>=80 and kinds>=4)
    if foe.get("pass_species"):
        expected=foe["pass_species"]
        ref=next((face for face in reds if portrait_name(face)==expected),None)
        if ref is None:
            return False
        if any(matches(face,ref) for face in greens):
            return centered_lookalike(frame,foe,greens,ref,pixels)
        palette=exclusive(sprite_palette(ref),np.concatenate([sprite_palette(g) for g in greens]))
        count,kinds=support(pixels,palette)
        return count>=28 and kinds>=3
    kind=foe.get("kind")
    if kind in BODY and (ref:=field_portrait(kind)) is not None:
        if not any(matches(face,ref) for face in reds):
            return False
        if any(matches(face,ref) for face in greens):
            return centered_lookalike(frame,foe,greens,ref,pixels)
        count,kinds=support(pixels,np.array(BODY[kind]))
        return count>=32 and kinds>=3

    # A green-only swatch is a veto. Shared swatches alone cannot prove
    # hostility unless the sole matching green is visibly the caster.
    # Neither is painted floor. The blue of a tile to walk to is close to Munchlax's, so whatever stood on one looked like him.
    from any_vision import ground_paint
    if len(paint:=np.array(ground_paint("move")+ground_paint("aim"),np.int16)):
        pixels=pixels[~(np.abs(pixels[:,None]-paint[None]).max(axis=2)<=1).any(axis=1)]
    ally_colors=np.unique(np.concatenate([sprite_palette(g) for g in greens]),axis=0)
    enemy_colors=np.unique(np.concatenate([sprite_palette(r) for r in reds]),axis=0)
    yes,kinds=support(pixels,exclusive(enemy_colors,ally_colors))
    no,_=support(pixels,exclusive(ally_colors,enemy_colors))
    if no>=6 and no>=yes:
        return False
    for green in greens:
        if any(matches(green,red) for red in reds):
            count,shades=support(pixels,sprite_palette(green))
            if count>=16 and shades>=2:
                return centered_lookalike(frame,foe,greens,green,pixels)
    if kinds>=2 and yes>=12 and yes>=2*no+6:
        return True
    # Small or partly obscured sprites can expose just one rare swatch.
    # Require a cluster on this frame plus a multi-color local signature
    # that still overlaps the original detector, never an old swatch alone.
    sig=np.asarray(foe.get("sig",()),dtype=np.int16)
    if yes<6 or yes<no+3 or not kinds or sig.ndim!=2 or sig.shape[1]!=3:
        return False
    chromatic=sig[np.ptp(sig,axis=1)>20]
    n,shades=support(pixels,chromatic)
    return shades>=3 and n>=22
