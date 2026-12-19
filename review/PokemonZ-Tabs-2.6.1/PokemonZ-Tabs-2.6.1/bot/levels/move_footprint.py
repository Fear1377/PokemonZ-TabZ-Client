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
DY, DX = np.mgrid[-13:14,-26:27]
INNER = (np.abs(DX) / 32 + np.abs(DY) / 16) <= 0.82
STEP_DISTANCE = DX**2 + DY**2


@lru_cache(maxsize=24)
def tint_channels(colors):
    table=np.zeros((3,256),dtype=np.uint32)
    for index,(color,tolerance) in enumerate(colors):
        for channel,value in enumerate(color):
            table[channel,max(0,value-tolerance):min(256,value+tolerance+1)]|=1<<index
    return table


def tint_mask(rgb, colors):
    r,g,b=tint_channels(colors)
    return (r[rgb[...,0]]&g[rgb[...,1]]&b[rgb[...,2]])!=0


def analyse(frame, origin, radius=None, *, tints=None):
    """Read movement and targeting paint around the active battler's ground tile."""
    if frame.size != (960,608):
        raise ValueError("Expected native 960x608 viewport.")
    a = np.asarray(frame if frame.mode=='RGB' else frame.convert('RGB'))[:438,:840]
    aim_colors=tuple((color,0) for color in GRASS_AIM+SAND_AIM)
    move_colors=tuple((color,0) for color in GRASS_MOVE+SAND_MOVE)
    if tints is not None:
        def match(label):
            return tuple(np.clip(np.rint(tints[label]),0,255).astype(int)),4
        aim_colors+=(match('aim'),match('hot'))
        move_colors+=(match('move'),match('hotmove'))
    aim=tint_mask(a,aim_colors)
    move=tint_mask(a,move_colors)
    seen = {"aim": [], "movement": [], "visible": [], "unknown": []}
    x0, y0 = origin
    if radius is None:
        radius = int(np.ceil(max(abs(x0),abs(840-x0))/64+max(abs(y0),abs(438-y0))/32))
    for u in range(-radius, radius + 1):
        for v in range(-radius, radius + 1):
            x = x0 + 32 * (u - v)
            y = y0 + 16 * (u + v)
            if not 30 <= x < 813 or not 35 <= y < 424 or (y>=370 and x<385):
                if 0<=x<840 and 0<=y<438:
                    seen['unknown'].append((u,v))
                continue
            seen['visible'].append((u,v))
            for label, mask in (("aim",aim),("movement",move)):
                coverage = float(mask[y-13:y+14,x-26:x+27][INNER].mean())
                if coverage >= 0.35:
                    tile={"u":u,"v":v,"x":x,"y":y,"coverage":round(coverage,2)}
                    if label=="movement":
                        # A tree may cover the centre even though this tile is
                        # reachable. Keep the centre for geometry and provide
                        # a separate click point on actual blue floor paint.
                        paint=mask[y-13:y+14,x-26:x+27] & INNER
                        i=int(np.argmin(np.where(paint,STEP_DISTANCE,10000)))
                        tile['step']=(x+int(DX.flat[i]),y+int(DY.flat[i]))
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
