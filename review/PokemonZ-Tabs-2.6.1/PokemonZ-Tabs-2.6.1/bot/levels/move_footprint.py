"""Measure observed native 960x608 floor tint at isometric tiles in a saved screenshot."""
import argparse
from functools import lru_cache
import json
from pathlib import Path

import numpy as np
from PIL import Image


GRASS_AIM = ((86, 113, 15), (69, 90, 14), (67, 113, 15), (44, 75, 15))
GRASS_MOVE = ((49, 131, 52), (49, 122, 33))
SAND_AIM = ((175, 123, 84), (165, 108, 69), (84, 116, 135), (85, 77, 125))
SAND_MOVE = ((138, 141, 121), (138, 132, 102), (47, 134, 172), (48, 95, 162))
# Native TabZ paint on Bug Bite Forest turf (88,144,0). During the first
# frames of an encounter the floor estimate can be absent or stale.
FOREST_AIM = ((152, 89, 0), (122, 71, 0))
FOREST_MOVE = ((54, 138, 98), (43, 110, 78))
# Glimmering Cave has two kinds of ground, dark blue and teal, each in several shades. The floor estimate knows one of them,
# so a tile on the other counted as unpainted: on 2026-12-24 a Riolu stood on teal ground for four turns without an attack.
CAVE_GROUND = ((24,72,112), (24,64,96), (48,120,144), (48,112,136), (40,104,128), (48,114,138), (40,96,120))
CAVE_AIM = tuple((round(.618*r+98), round(.618*g), round(.618*b)) for r,g,b in CAVE_GROUND)
CAVE_MOVE = tuple((round(.62*r), round(.62*g+49), round(.62*b+98)) for r,g,b in CAVE_GROUND)
DY, DX = np.mgrid[-13:14,-26:27]
INNER = (np.abs(DX) / 32 + np.abs(DY) / 16) <= 0.82
STEP_DISTANCE = DX**2 + DY**2


@lru_cache(maxsize=24)
def tint_channels(colors):
    table=np.zeros((3,256),dtype=np.uint64)
    for index,(color,tolerance) in enumerate(colors):
        for channel,value in enumerate(color):
            table[channel,max(0,value-tolerance):min(256,value+tolerance+1)]|=np.uint64(1<<index)
    return table


def tint_mask(rgb, colors):
    r,g,b=tint_channels(colors)
    return (r[rgb[...,0]]&g[rgb[...,1]]&b[rgb[...,2]])!=0


def paint_masks(rgb,aim,move,strong):
    """Classify both kinds of paint in one RGB pass.

    Strong native colours are mapped to their familiar equivalents before
    classification, exactly as familiar_overlays does on a copy of the image.
    """
    base=aim+move
    colors=base+tuple((src,2) for src in strong)
    if len(colors)>64:
        raise ValueError("Too many paint references.")
    r,g,b=tint_channels(colors)
    code=r[rgb[...,0]]&g[rgb[...,1]]&b[rgb[...,2]]
    aim_bits=(1<<len(aim))-1
    move_bits=((1<<len(move))-1)<<len(aim)
    if strong:
        # Source pixels within tolerance of a strong swatch are replaced,
        # even if their original RGB also matched a dynamic terrain tint.
        native=code>=np.uint64(1<<len(base))
        code[native]&=np.uint64((1<<64)-1^(aim_bits|move_bits))
        for i,target in enumerate(strong.values(),len(base)):
            bit=1<<i
            match=int(r[target[0]]&g[target[1]]&b[target[2]])
            if match&((1<<len(aim))-1):
                aim_bits|=bit
            if match&(((1<<len(move))-1)<<len(aim)):
                move_bits|=bit
    return (code&np.uint64(aim_bits))!=0,(code&np.uint64(move_bits))!=0


@lru_cache(maxsize=8)
def sample_grid(origin,radius):
    """Indices depend only on the native geometry. No pixels are cached."""
    x0,y0=origin
    if radius is None:
        radius=int(np.ceil(max(abs(x0),abs(840-x0))/64+max(abs(y0),abs(438-y0))/32))
    cells=[]
    unknown=[]
    for u in range(-radius,radius+1):
        for v in range(-radius,radius+1):
            x=x0+32*(u-v)
            y=y0+16*(u+v)
            if 30<=x<813 and 35<=y<424 and not (y>=370 and x<385):
                cells.append((u,v,x,y))
            elif 0<=x<840 and 0<=y<438:
                unknown.append((u,v))
    centers=np.array([y*960+x for u,v,x,y in cells],dtype=np.int32)
    offsets=(DY[INNER]*960+DX[INNER]).astype(np.int32)
    return tuple(cells),tuple(unknown),centers[:,None]+offsets


def analyse(frame, origin, radius=None, *, tints=None,strong=None):
    """Read movement and targeting paint around the active battler's ground tile."""
    if frame.size != (960,608):
        raise ValueError("Expected native 960x608 viewport.")
    cells,unknown,samples=sample_grid(tuple(origin),radius)
    # Read just the insides of the diamonds. Ignore the HUD and outside
    # scenery and count all tiles at once instead of taking tiny means.
    a=np.asarray(frame if frame.mode=='RGB' else frame.convert('RGB')).reshape(-1,3)[samples]
    # Taking rain out of a picture leaves the forest's paint one level off: (53,137,97). Whoever stood behind a tree was then not
    # recognized as the one acting, and three of Parasect's turns ran out on 2026-12-26 from 18:01:27 to 18:03:20.
    # Paint worked out from the ground can be one level off as well, as the game cuts decimals off: dark cave ground shows
    # (15,93,167) and not (15,94,167). On 2026-12-27 at 00:07:40 and 00:08:27 14 of 24 tiles were not seen, and two turns lost.
    aim_colors=tuple((color,0) for color in GRASS_AIM+SAND_AIM)+tuple((color,1) for color in CAVE_AIM)+tuple((color,2) for color in FOREST_AIM)
    move_colors=tuple((color,0) for color in GRASS_MOVE+SAND_MOVE)+tuple((color,1) for color in CAVE_MOVE)+tuple((color,2) for color in FOREST_MOVE)
    from any_vision import ground_paint
    aim_colors+=tuple((color,1) for color in ground_paint('aim'))
    move_colors+=tuple((color,1) for color in ground_paint('move'))
    if tints is not None:
        def match(label):
            return tuple(np.clip(np.rint(tints[label]),0,255).astype(int)),4
        aim_colors+=(match('aim'),match('hot'))
        move_colors+=(match('move'),match('hotmove'))
    aim,move=paint_masks(a,aim_colors,move_colors,strong or {})
    seen={"aim":[],"movement":[],"visible":[(u,v) for u,v,x,y in cells],"unknown":list(unknown)}
    for label,mask in (("aim",aim),("movement",move)):
        coverage=mask.mean(axis=1)
        for i in np.flatnonzero(coverage>=.35):
            u,v,x,y=cells[i]
            tile={"u":u,"v":v,"x":x,"y":y,"coverage":round(float(coverage[i]),2)}
            if label=="movement":
                j=int(np.argmin(np.where(mask[i],STEP_DISTANCE[INNER],10000)))
                tile["step"]=(x+int(DX[INNER][j]),y+int(DY[INNER][j]))
            seen[label].append(tile)
    return seen


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("frame", type=Path)
    parser.add_argument("--origin", type=int, nargs=2, default=(480,256),
                        help="Budew ground diamond center, defaults to stationary player-centered captures.")
    parser.add_argument("--radius", type=int)
    args = parser.parse_args()
    with Image.open(args.frame) as im:
        print(json.dumps(analyse(im,args.origin,args.radius),separators=(",",":")))
