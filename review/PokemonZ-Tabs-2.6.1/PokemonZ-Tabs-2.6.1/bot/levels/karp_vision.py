"""Read Karp Kove's native-resolution map, fish, and current Absorb footprint."""
from collections import deque
from pathlib import Path
import json
import sys
from functools import lru_cache

import numpy as np
from PIL import Image


def mask_for(array, colors):
    mask = np.zeros(array.shape[:2], dtype=bool)
    for r,g,b in colors:
        mask |= (array[...,0] == r) & (array[...,1] == g) & (array[...,2] == b)
    return mask


@lru_cache(maxsize=1)
def rat_portrait():
    ref=Path(__file__).with_name("enemy-wild_rattata.png")
    with Image.open(ref) as image:return np.asarray(image.convert("RGB")).copy()


def red_rats_only(frame):
    """Disallow rat attacks if *any* matching roster portrait is allied or unreadable."""
    count=0
    for slot in range(10):
        y=106+32*slot
        if y+8>=400:break
        head=frame[y-6:y+14,837:858]
        if np.mean(head!=rat_portrait())>.075:continue
        fill=frame[y:y+9,866:928]
        if mask_for(fill,[(173,239,74),(99,148,57)]).sum()>1:return 0
        if mask_for(fill,[(240,96,48),(168,56,80)]).sum()<2:return 0
        count+=1
    return count


def sprite_centres(upper, primary_colors, required, tint_colors, minimum=40, *, alternate=(), primary=None):
    if primary is None:
        primary = mask_for(upper, primary_colors)
    primary[:22] = False
    primary[:270, 829:] = False
    primary[322:, :69] = False
    primary[383:, :355] = False
    # Flood only the few actual sprite-colored pixels, joining small gaps between their animation patches.
    pixels = {divmod(i,primary.shape[1]) for i in np.flatnonzero(primary).tolist()}
    fish = []
    while pixels:
        seed = pixels.pop()
        cluster = [seed]
        queue = deque([seed])
        while queue:
            y, x = queue.popleft()
            for ny in range(y-2, y+3):
                for nx in range(x-2, x+3):
                    q = (ny, nx)
                    if q in pixels:
                        pixels.remove(q)
                        queue.append(q)
                        cluster.append(q)
        if not minimum <= len(cluster) <= 240:
            continue
        ys,xs = zip(*cluster)
        left, right, top, bottom = min(xs),max(xs),min(ys),max(ys)
        if not (8 <= right-left <= 30 and 5 <= bottom-top <= 26):
            continue
        patch = upper[max(0,top-3):bottom+4, max(0,left-5):right+6]
        if any(mask_for(patch,[color]).sum() < 5 for color in required):
            if not alternate or any(mask_for(patch,[color]).sum()<5 for color in alternate):
                continue
        cx,cy = int((left+right)//2), int((top+bottom)//2)
        # The game's tinted diamond is sampled below the sprite to avoid sampling the Pokémon itself.
        foot = upper[cy+6:cy+20, max(0,cx-8):cx+9]
        tinted = mask_for(foot,tint_colors)
        # Same translucent deep-red tile as the sand reference, composited on Meadow's green ground.
        meadow_tint=np.all(foot >= [84,110,13],axis=2) & np.all(foot <= [89,116,16],axis=2)
        tint=float((tinted | meadow_tint).mean()) if foot.size else 0.0
        fish.append({"x":cx,"y":cy,"tint":round(tint,3)})
    return sorted(fish,key=lambda item:(item["y"], item["x"]))


BUDEW=((112,168,72),(72,128,56),(24,88,16),(160,216,96))
ROSELIA=((120,200,96),(96,144,72),(64,96,48))
def roselia(upper,tint_colors,*,primary=None):
    """Budew after its evolution: the green head and body, with a red or a blue rose next to it."""
    out=[]
    for v in sprite_centres(upper,list(ROSELIA),[ROSELIA[0],ROSELIA[1]],tint_colors,25,primary=primary):
        near=upper[max(0,v["y"]-18):v["y"]+20,max(0,v["x"]-22):v["x"]+23]
        if mask_for(near,[(240,88,128),(160,48,72),(64,136,224),(24,72,168)]).sum()>=12: out.append(dict(v,y=v["y"]+3))
    return out


_FIELD_SIGNATURES={
    "magikarp": ([(248,104,40),(144,24,8),(216,32,8)],[(248,104,40),(144,24,8),(232,248,128)]),
    "meadow_gold": ([(224,192,80),(200,160,64),(176,136,56)],[(224,192,80),(56,8,0),(88,40,8)]),
    "meadow_brown": ([(224,160,128),(192,128,64),(160,96,64)],[(224,160,128),(64,64,64),(128,96,64)]),
    "bidoof": ([(206,140,66),(165,107,49)],[(206,140,66),(123,82,33),(247,231,198)]),
    "feebas": ([(132,165,198),(214,206,132),(148,123,99)],[(132,165,198),(82,82,115),(181,206,255)]),
    "wild_rattata": ([(176,112,176),(144,88,144),(104,56,88)],[(176,112,176),(104,56,88),(24,24,24)]),
}
_BIDOOF_BACK=[(206,140,66),(165,107,49),(123,82,33),(66,41,16)]
_TINT_COLORS=[(175,123,84),(165,108,69),(86,113,15),(69,90,14),(67,113,15)]


def field_read(frame,area):
    """Occupants for walking only. Keep side ownership and combat decisions separate."""
    a=np.asarray(frame)
    if a.shape!=(608,960,3) or a.dtype!=np.uint8:
        raise ValueError("Expected a native RGB game view")
    upper=a[:449]
    packed=upper[...,0].astype(np.uint32)
    packed<<=8
    packed|=upper[...,1]
    packed<<=8
    packed|=upper[...,2]
    kinds=("magikarp","feebas") if area=="Karp Kove" else ("meadow_gold","meadow_brown","bidoof","wild_rattata")
    wild=[]
    rats=[]
    for kind in kinds:
        palette,required=_FIELD_SIGNATURES[kind]
        mask=np.zeros(packed.shape,dtype=bool)
        for r,g,b in palette:
            mask|=packed==((r<<16)|(g<<8)|b)
        minimum=25 if kind=="feebas" else 40
        if np.count_nonzero(mask)<minimum:
            continue
        hits=sprite_centres(upper,palette,required,_TINT_COLORS,minimum,
                            alternate=_BIDOOF_BACK if kind=="bidoof" else (),primary=mask)
        if kind=="wild_rattata":
            rats=hits
        else:
            wild.extend(dict(item,kind=kind) for item in hits)
    return {"wild":wild,"rats":rats}


def read(frame):
    if isinstance(frame, (str, Path)):
        with Image.open(frame) as im:
            return read(im.convert("RGB"))
    a = np.asarray(frame)
    if a.shape != (608, 960, 3):
        raise ValueError("Expected a 960 by 608 RGB game viewport")
    upper = a[:449]
    tint_colors=_TINT_COLORS
    # Convert RGB once per current frame. A 24-bit equality is identical
    # to all three channel tests, including when palettes overlap.
    packed=None
    if upper.dtype==np.uint8:
        packed=upper[...,0].astype(np.uint32)
        packed<<=8
        packed|=upper[...,1]
        packed<<=8
        packed|=upper[...,2]
    def mask(colors):
        if packed is None:
            return mask_for(upper,colors)
        hit=np.zeros(packed.shape,dtype=bool)
        for r,g,b in colors:
            hit|=packed==((r<<16)|(g<<8)|b)
        return hit
    def group(kind,minimum=40):
        colors,required=_FIELD_SIGNATURES[kind]
        hit=mask(colors)
        if np.count_nonzero(hit)<minimum:
            return []
        return sprite_centres(upper,colors,required,tint_colors,minimum,primary=hit,
                              alternate=_BIDOOF_BACK if kind=="bidoof" else ())
    fish=group("magikarp")
    meadow_gold=group("meadow_gold")
    meadow_brown=group("meadow_brown")
    beavers=group("bidoof")
    feebas=group("feebas",25)
    timer = a[468:574,376:585]
    own_turn = mask_for(timer,[(35,177,77)]).sum() > 4000 and np.all(timer > 216,axis=2).sum() > 600
    rats=group("wild_rattata")
    buds=sprite_centres(upper,BUDEW[:3],(BUDEW[0],BUDEW[2],BUDEW[3]),tint_colors,25,primary=mask(BUDEW[:3]))
    if not buds: buds=roselia(upper,tint_colors,primary=mask(ROSELIA))
    wild=[dict(v,kind=kind) for kind, group in [("magikarp",fish),("meadow_gold",meadow_gold),("meadow_brown",meadow_brown),("bidoof",beavers),("feebas",feebas)] for v in group]
    red_only=red_rats_only(a) if rats else 0
    if 0<len(rats)<=red_only:wild.extend(dict(v,kind="wild_rattata") for v in rats)
    return {"greenTimer":bool(own_turn), "magikarp":fish, "wild":wild, "rats":rats,"redOnlyRattata":red_only,"budew":buds}


if __name__ == "__main__":
    for f in sys.argv[1:]:
        print(json.dumps({"file":Path(f).name,**read(f)}))
