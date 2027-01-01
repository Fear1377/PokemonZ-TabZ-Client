"""Locate a visible hostile body pixel inside one currently painted target diamond."""
import os
import numpy as np
from pathlib import Path
from functools import lru_cache
from PIL import Image
from karp_vision import mask_for

BODY = {
    "magikarp": [(248,104,40),(216,32,8),(144,24,8),(248,168,112)],
    "meadow_gold": [(224,192,80),(200,160,64),(144,104,32),(176,136,56),(112,64,16),(88,40,8)],
    "meadow_brown": [(224,160,128),(192,128,64),(160,96,64),(128,96,64),(192,160,128)],
    "bidoof": [(206,140,66),(165,107,49),(123,82,33),(66,41,16),(247,231,198)],
    "feebas": [(132,165,198),(214,206,132),(148,123,99),(82,82,115),(181,206,255),(99,82,74)],
    "wild_rattata":[(176,112,176),(144,88,144),(104,56,88),(208,144,208)],
}
AIM = [(175,123,84),(165,108,69),(84,116,135),(85,77,125),(86,113,15),(69,90,14),(67,113,15),(44,75,15)]
# Visible art is not registered at a universal height. Zigzagoon's body is visibly
# above its contact diamond when the actor-centred camera follows its own turn.
# Fish and Sentret offsets come from confirmed hits in this client.
FOOT_OFFSETS={"magikarp":(5,15),"feebas":(4,14),"meadow_gold":(5,10),"meadow_brown":(8,31),
              "wild_rattata":(6,16),"bidoof":(5,16)}


def foot_cell(player,foe):
    kind=foe.get("kind")
    if kind not in FOOT_OFFSETS:return None
    dx,dy=FOOT_OFFSETS[kind]
    fx,fy=foe["x"]+dx,foe["y"]+dy
    x0,y0=grid_origin(player)
    u=(fx-x0)/64+(fy-y0)/32
    v=-(fx-x0)/64+(fy-y0)/32
    i,j=round(u),round(v)
    if max(abs(u-i),abs(v-j))>.37:return None
    return i,j,x0+32*(i-j),y0+16*(i+j)

# The hunting water east of Rainbow Lodge shows its own name in the game.
REEF_WATERS=("Coral Reef","Raging Caelum")


def grid_origin(player):
    return round((player["x"]+4)/8)*8,round((player["y"]+16)/8)*8


def body_tile(image,player,foe):
    if foe.get("kind") not in BODY:return None
    grounded=foot_cell(player,foe)
    if grounded:return grounded[:2]
    if foe.get("kind") in FOOT_OFFSETS:return None
    x0,y0=grid_origin(player)
    left,top=foe["x"]-14,foe["y"]-12
    if not(0<=left<=930 and 20<=top<=418):return None
    yy,xx=np.nonzero(mask_for(np.asarray(image)[top:top+26,left:left+30],BODY[foe["kind"]]))
    if len(xx)<28:return None
    x,y=xx+left,yy+top
    u=np.floor((x-x0)/64+(y-y0)/32+.5).astype(int)
    v=np.floor(-(x-x0)/64+(y-y0)/32+.5).astype(int)
    groups,counts=np.unique(np.stack((u,v),axis=1),return_counts=True,axis=0)
    k=int(counts.argmax())
    return tuple(map(int,groups[k])) if counts[k]/len(xx)>=.48 else None


def occupied_point(image,player,foe):
    if foe.get("kind") not in BODY:
        return None  # Identical-looking ally and enemy rats must have separate positive identification.
    a=np.asarray(image)
    x0=round((player["x"]+4)/8)*8
    y0=round((player["y"]+16)/8)*8
    left,top=foe["x"]-14,foe["y"]-12
    if not(0<=left<=930 and 20<=top<=418):return None
    patch=a[top:top+26,left:left+30]
    body=mask_for(patch,BODY[foe["kind"]])
    yy,xx=np.nonzero(body)
    if xx.size<28:return None
    x,y=xx+left,yy+top
    u=np.floor((x-x0)/64+(y-y0)/32+.5).astype(int)
    v=np.floor(-(x-x0)/64+(y-y0)/32+.5).astype(int)
    groups,counts=np.unique(np.stack((u,v),axis=1),return_counts=True,axis=0)
    candidates=[]
    for (i,j),n in zip(groups,counts):
        # The two confirmed damage+healing trials were on a cardinal neighbour. A tinted
        # diagonal with a body pixel spent PP and caused no measured effect.
        if abs(i)+abs(j)!=1: continue
        if n < .48*len(xx): continue
        cx,cy=x0+32*(i-j),y0+16*(i+j)
        if not(32<=cx<=925 and 40<=cy<=425):continue
        dy,dx=np.ogrid[-13:14,-26:27]
        diamond=np.abs(dx)/32+np.abs(dy)/16<=.82
        floor=a[cy-13:cy+14,cx-26:cx+27]
        fraction=mask_for(floor,AIM)[diamond].mean()
        if fraction<.32:continue
        inside=(u==i)&(v==j)
        depth=np.zeros(len(xx))
        padded=np.pad(body,2)
        for oy in range(-2,3):
            for ox in range(-2,3):
                depth+=padded[yy+oy+2,xx+ox+2]
        centre_distance=np.abs(x-cx)/32+np.abs(y-cy)/16
        # Prefer solid interior body pixels, set back from the diamond edge.
        merit=depth-7*centre_distance-.12*(np.abs(x-foe["x"])+np.abs(y-foe["y"]))
        valid=inside & (centre_distance<.91)
        if not valid.any():continue
        k=int(np.argmax(np.where(valid,merit,-1e6)))
        candidates.append((n, {"x":int(x[k]),"y":int(y[k]),"tile":[int(cx),int(cy)],
                               "rgb":a[y[k],x[k]].tolist(),"bodyShare":round(float(n/len(xx)),3),
                               "floorAim":round(float(fraction),3),"kind":foe["kind"]}))
    if len(candidates)!=1:return None
    return candidates[0][1]


def gauges(image):
    """Top-to-bottom visible gauges, matched by actual portrait crop and fill color."""
    # The nine readable portrait rows occupy only 4% of a native image.
    # Always take a fresh crop, including after animation or gauge changes.
    a=(np.asarray(image.crop((837,100,928,376))) if isinstance(image,Image.Image)
       else np.asarray(image)[100:376,837:928])
    # Sample identical six scanlines on all nine bars at once. The fresh
    # portrait crop is still independent of previous frames and animations.
    if a.shape[:2]!=(276,91):
        return []
    parts=a[(6+32*np.arange(9))[:,None]+np.arange(6),29:91]
    widths=[]
    for r,g,b in ((173,239,74),(240,96,48)):
        mask=(parts[...,0]==r)&(parts[...,1]==g)&(parts[...,2]==b)
        widths.append(mask.sum(axis=2).max(axis=1))
    result=[]
    for slot in range(9):
        y=6+slot*32
        cols=[(int(w[slot]),color) for color,w in zip(("green","red"),widths) if w[slot]]
        face=a[y-6:y+14,:21]
        if not cols:
            # At 1 HP a bar may contain no solid fill pixels at native
            # resolution. Only the current observer can supply team proof.
            carry=getattr(image,"info",{}).get("_critical_bars",{}).get(slot)
            if not carry or carry[1]!=face.tobytes():
                continue
            width,color=1,carry[0]
        else:
            width,color=max(cols)
        result.append((color,face.copy(),min(width,60)))
    return result


def health_change(before,after):
    a,b=gauges(before),gauges(after)
    if len(a)!=len(b):return None
    if any(i[0]!=j[0] or np.mean(i[1]!=j[1])>.08 for i,j in zip(a,b)):return None
    return [(i[0],i[2],j[2]) for i,j in zip(a,b)]


@lru_cache(maxsize=None)
def expected_face(kind):
    file=Path(__file__).with_name("enemy-"+kind+".png")
    with Image.open(file) as im:
        return np.asarray(im.convert("RGB")).copy()


def enemy_fill(frame,kind):
    face=expected_face(kind)
    return sorted(width for team,portrait,width in gauges(frame)
                  if team=="red" and np.mean(portrait!=face)<.10)


def body_at(frame,point):
    return tuple(frame.getpixel((point["x"],point["y"]))) in BODY.get(point["kind"],[])


def ground_lock(frame,player,foe,*,target_tile=None):
    """Confirm the occupied painted diamond, using the legacy Absorb range by default."""
    grounded=foot_cell(player,foe)
    if not grounded:return None
    u,v,cx,cy=grounded
    if target_tile is None:
        if not 1<=abs(u)+abs(v)<=2:return None
    elif (u,v)!=target_tile:
        return None
    if not (32<cx<925 and 40<cy<425):return None
    a=np.asarray(frame)
    left,top=foe["x"]-14,foe["y"]-12
    y,x=np.nonzero(mask_for(a[top:top+26,left:left+30],BODY[foe["kind"]]))
    x=x+left;y=y+top
    if len(x)<28:return None
    foot_x,foot_y=foe["x"]+FOOT_OFFSETS[foe["kind"]][0],foe["y"]+FOOT_OFFSETS[foe["kind"]][1]
    oy,ox=np.mgrid[-12:13,-23:24]
    floor=a[cy-12:cy+13,cx-23:cx+24]
    # Require an actual *floor* pixel under the body on this same diamond.
    good=mask_for(floor,AIM)&(np.abs(ox)/32+np.abs(oy)/16<.71)
    # Start at the diamond centre, then choose its nearest actual painted floor pixel.
    dist=ox**2+oy**2
    if not good.any():return None
    iy,ix=np.unravel_index(np.argmin(np.where(good,dist,np.inf)),good.shape)
    x1,y1=int(cx+ox[iy,ix]),int(cy+oy[iy,ix])
    coverage=float(mask_for(floor,AIM)[(np.abs(ox)/32+np.abs(oy)/16)<.74].mean())
    if coverage<.33:return None
    return dict(x=x1,y=y1,rgb=a[y1,x1].tolist(),tile=[cx,cy],kind=foe["kind"],floorAim=round(coverage,3),
                sprite=[foe["x"],foe["y"]],foot=[round(foot_x,1),round(foot_y,1)])


def dark_indicator(frame,point):
    """The game darkens a full hovered floor diamond. Test its interior, outside the sprite."""
    if os.environ.get("PZ_CLIENT")=="tabs": return 1.0   # Windows does not darken the tile under the pointer; the painted tile itself is checked
    x,y=point["tile"]
    a=np.asarray(frame)[y-11:y+12,x-22:x+23]
    yy,xx=np.ogrid[-11:12,-22:23]
    inside=np.abs(xx)/32+np.abs(yy)/16<.65
    color=((69,90,14),(44,75,15)) if point["kind"]!="magikarp" else ((140,98,67),(132,86,55))
    return float(mask_for(a,color)[inside].mean())
