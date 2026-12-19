"""Native-size Pokémon Z palette decoding for classification. Keep the original frame for evidence."""
from functools import lru_cache
import numpy as np
from PIL import Image
from move_footprint import GRASS_AIM,GRASS_MOVE,SAND_AIM,SAND_MOVE
from precise_hit import BODY

ANCHORS=((224,200,136),(80,184,24),(155,227,239),(76,188,219),
         (168,197,45),*GRASS_MOVE,*SAND_MOVE)
# Windows draws the target and movement overlays at full strength; the saved pictures come from a client that drew them fainter.
STRONG={(147,113,15):(86,113,15),(236,123,84):(175,123,84),(226,108,69):(165,108,69),(145,116,135):(84,116,135),(146,77,125):(85,77,125),
        (49,162,113):(49,131,52),(138,172,182):(138,141,121),(47,165,233):(47,134,172),(48,126,223):(48,95,162)}
PALETTE=sorted(set(tuple(STRONG)+ANCHORS+GRASS_AIM+GRASS_MOVE+SAND_AIM+SAND_MOVE+
    tuple(rgb for group in BODY.values() for rgb in group)+(
    (232,248,128),(56,8,0),(88,40,8),(64,64,64),(128,96,64),(123,82,33),(247,231,198),
    (82,82,115),(181,206,255),(176,112,176),(144,88,144),(104,56,88),(24,24,24),
    (112,168,72),(72,128,56),(24,88,16),(160,216,96),(140,98,67),(132,86,55),
    (69,90,14),(55,72,11),(54,90,12),(35,60,12),(67,113,15),(168,150,102),(60,138,18),(120,200,96),(96,144,72),(64,96,48),(240,88,128),(160,48,72),(64,136,224),(24,72,168),(168,192,192),(200,216,208),(0,0,0))))
INVALID=(1,2,3)
WORLD=np.ones((449,960),dtype=bool)
WORLD[:20]=False
WORLD[:270,829:]=False
WORLD[322:,:69]=False
WORLD[383:,:355]=False
GAINS=(1.0,.8,.6,.5,.9,.7,.4)

def packed(a):
    return (a[...,0].astype(np.uint32)<<16)|(a[...,1].astype(np.uint32)<<8)|a[...,2]

def dim(colors,gain):
    return np.rint(np.asarray(colors)*gain).astype(np.uint8)

@lru_cache(maxsize=1)
def anchor_lookup():
    tags=np.zeros(1<<24,dtype=np.uint8)
    for index,gain in enumerate(GAINS):
        tags[packed(dim(ANCHORS,gain))]|=1<<index
    return tags

@lru_cache(maxsize=None)
def decoder(gain):
    # Resolve only finite, observed palette entries with a unique forward transform.
    lookup=np.zeros(1<<24,dtype=np.uint8)
    keys=packed(dim(PALETTE,gain))
    unique,counts=np.unique(keys,return_counts=True)
    ok=np.isin(keys,unique[counts==1])
    lookup[keys[ok]]=np.arange(1,len(PALETTE)+1,dtype=np.uint8)[ok]
    return lookup,np.asarray([INVALID,*PALETTE],dtype=np.uint8)

def lighting_profile(frame):
    a=np.asarray(frame)
    if a.shape!=(608,960,3):raise ValueError("Expected a native 960×608 RGB game frame")
    sample=packed(a[:449,::4])
    world=WORLD[:,::4]
    tags=anchor_lookup()[sample]
    small=(tags*world)[38:242:4]
    totals=np.array([np.count_nonzero(small & (1<<i)) for i in range(len(GAINS))])
    order=np.argsort(totals)
    best,runner=order[-1],order[-2]
    if totals[best]<65 or totals[best]<4*max(1,totals[runner]):
        return None,np.zeros(449,dtype=bool)
    gain=GAINS[best]
    if gain==1:return gain,np.ones(449,dtype=bool)
    # Verify the constant-light band separately for each scanline. The lower gradient
    # shifts by time/camera and shadow RGBs there must never supply attack candidates.
    support=(((tags & (1<<best))!=0)&world).sum(axis=1)>=6
    local=np.convolve(support.astype(np.int16),np.ones(5,dtype=np.int16),"same")
    rows=support & (local>=4)
    rows[:20]=False
    return gain,rows

@lru_cache(maxsize=1)
def low_gradient():
    """Share and colour of the orange overlay that covers the lower part of the map outdoors, per row."""
    from pathlib import Path
    t=np.load(Path(__file__).with_name("low-gradient.npy")).astype(np.float32);return t[:,:1],t[:,1:]

TINT_ANCHORS=np.array(((80,184,24),(168,196,45),(127,169,45),(224,200,136),(155,227,239),(0,0,0),(49,131,52),
    (88,144,0),(64,104,0),(112,176,8),(104,144,48)),dtype=np.float32)      # forest floor colours too: the rain tint in Bug Bite Forest found no fit without them
_last=None

def tint_score(top,k,c):
    hit=np.zeros(top.shape[0],dtype=bool)
    # The black arena border stays black at every brightness. It can help
    # constrain the fit but never provides evidence for daylight by itself.
    for rgb in TINT_ANCHORS:
        if rgb.any():
            hit|=(np.abs(top-(rgb*k+c))<=1.6).all(axis=1)
    return hit.mean()

def fit_tint(a):
    """(k,c) with shown=day*k+c for the map's even part, or None in plain daylight or when nothing fits."""
    global _last
    # Sunny Meadow battles tint even the arena rim. The upper sample
    # can consist almost entirely of sky when the camera follows a corner.
    board=a[42:382:4,80:825:4]
    if ((board==(60,59,30)).all(2)).sum()>95 and sum(
            (board==rgb).all(2).sum() for rgb in ((120,197,48),(97,181,114),(170,144,41)))>160:
        return .75,np.array([60,59,30],np.float32)
    top=a[38:242:4,70:829:4].reshape(-1,3).astype(np.float32)
    if tint_score(top,1,np.zeros(3))>=.06:return None
    if _last and tint_score(top,*_last)>=.06:return _last
    values,counts=np.unique(packed(top.astype(np.uint8)),return_counts=True)
    common=values[np.argsort(counts)[-14:]];common=np.stack((common>>16,common>>8&255,common&255),axis=1).astype(np.float32)
    best=(0,None)
    for i in range(len(TINT_ANCHORS)):
        for j in range(i+1,len(TINT_ANCHORS)):
            d=TINT_ANCHORS[j]-TINT_ANCHORS[i]
            for p in common:
                for q in common:
                    k=float((q-p)@d/(d@d))
                    if not .3<k<.99 or np.abs(q-p-k*d).max()>1.6:continue
                    c=((p-k*TINT_ANCHORS[i])+(q-k*TINT_ANCHORS[j]))/2
                    if c.min()<-1.5 or c.max()>90:continue
                    seen=sum((np.abs(common-(g*k+c))<=1.6).all(axis=1).any() for g in TINT_ANCHORS)
                    if seen<3:continue
                    n=tint_score(top,k,c)
                    if n>best[0]:best=(n,(k,c))
    if best[0]<.06:return None
    _last=best[1];return _last

def derain(a):
    """Rain streaks are lines one pixel wide: a pixel unlike both its left and right neighbours, which agree, takes their colour."""
    b=a.copy();w=b[:449].astype(np.int16);L_,M,R=w[:,:-2],w[:,1:-1],w[:,2:]
    same=np.abs(L_-R).max(2)<=12;odd=(np.abs(M-L_).max(2)>20)&(np.abs(M-R).max(2)>20)
    for _ in range(2):      # a streak two pixels wide: once more
        m=same&odd;w[:,1:-1][m]=L_[m];L_,M,R=w[:,:-2],w[:,1:-1],w[:,2:];same=np.abs(L_-R).max(2)<=12;odd=(np.abs(M-L_).max(2)>20)&(np.abs(M-R).max(2)>20)
    np.copyto(b[:449],w.astype(np.uint8),where=WORLD[...,None]);return b      # the HUD (gauges, chat) stays as it was

def arena_gradient(a,k,c):
    """Recover the evening tint from the black arena rim on the visible rows."""
    if np.max(np.abs(c[0]))>3:
        return k,c
    # A native orange fade contributes (255, ~162, ~72)*opacity on black.
    # Only accept it when many rows contain a long, increasing rim and
    # the corrected pixels improve the match to actual floor colours.
    band=a[246:439,70:829].astype(np.int16)
    r,g,b=band.transpose(2,0,1)
    rim=(r<=90)&(np.abs(g-r*.635)<=1.6)&(np.abs(b-r*.28)<=1.6)
    y,x=np.nonzero(rim)
    if len(y)<600:
        return k,c
    counts=np.bincount(y*256+r[y,x],minlength=len(band)*256).reshape(-1,256)
    rows=np.flatnonzero(counts.max(axis=1)>=10)
    if len(rows)<35:
        return k,c
    red=counts[rows].argmax(axis=1)
    if red[-1]-red[0]<10 or np.mean(np.diff(red)>=-1)<.95:
        return k,c
    end=rows[-1]+1
    fade=np.interp(np.arange(end),rows,red).astype(np.float32)[:,None]
    region=slice(246,246+end)
    gain=k[region]*(1-fade/255)
    offset=fade*np.array([1,.635,.28],np.float32)
    sample=band[:end:4,::4].astype(np.float32)
    def score(g,p):
        return sum((np.abs(sample-(rgb*g[::4,None]+p[::4,None]))<=2).all(2).sum()
                   for rgb in TINT_ANCHORS if rgb.any())
    if score(gain,offset)>score(k[region],c[region])+40:
        k[region],c[region]=gain,offset
    return k,c


def daylight(frame):
    """The same picture with the orange morning/evening tint removed from the map; the HUD is untouched."""
    a=np.asarray(frame)
    if a.shape!=(608,960,3):return frame
    t=fit_tint(a)
    if t is None:return frame
    k,c=t
    if c[2]>c[0]+25:a=derain(a)      # a bluish tint is rain: take out its streaks first
    k=np.full((449,1),k,dtype=np.float32);c=np.tile(np.asarray(c,dtype=np.float32),(449,1))
    share,added=low_gradient();gk,gc=k*(1-share),c*(1-share)+added
    low=a[330:440:5,360:829:4].astype(np.float32)
    fit=lambda k,c:(np.abs(low-(TINT_ANCHORS[0]*k[330:440:5][:,None]+c[330:440:5][:,None]))<=2.5).all(axis=2).mean()
    if fit(gk,gc)>fit(k,c):k,c=gk,gc
    else:k,c=arena_gradient(a,k,c)
    day=np.clip((a[:449].astype(np.float32)-c[:,None])/k[:,None],0,255)
    grid=np.minimum(np.rint(day/2),127).astype(np.int32)
    known=nearest()[grid[...,0],grid[...,1],grid[...,2]]
    out=np.where((known==INVALID).all(axis=2)[...,None],day.astype(np.uint8),known)
    b=a.copy();np.copyto(b[:449],out,where=WORLD[...,None])
    out=Image.fromarray(b);out.info.update(frame.info);return out

@lru_cache(maxsize=1)
def strong_tables():
    v=np.arange(256);t=np.zeros((3,256),np.uint16)
    for i,s in enumerate(STRONG):
        for ch in range(3):t[ch]|=((np.abs(v-s[ch])<=2).astype(np.uint16)<<i).astype(np.uint16)
    return t

def familiar_overlays(frame):
    """The same picture with the strong overlay colours replaced by the ones the fight code knows."""
    a=np.asarray(frame).copy();t=strong_tables();w=a[:449];m=t[0][w[...,0]]&t[1][w[...,1]]&t[2][w[...,2]]
    for i,known in enumerate(STRONG.values()):
        if (h:=(m>>i)&1).any(): w[h.astype(bool)]=known
    out=Image.fromarray(a);out.info.update(frame.info);return out

@lru_cache(maxsize=1)
def nearest():
    """Nearest known palette colour within a small distance; anything else is INVALID."""
    # Only cells within six channel levels of a palette colour can match.
    # Populate those small cubes directly to avoid stalling the first turn.
    out=np.full((128,128,128,3),INVALID,dtype=np.uint8)
    best=np.full((128,128,128),7,dtype=np.uint8)
    for color in PALETTE:
        cube=tuple(slice(max(0,(v-5)//2),min(128,(v+6)//2+1)) for v in color)
        r,g,b=np.ogrid[cube]
        d=np.maximum(np.maximum(abs(2*r-color[0]),abs(2*g-color[1])),abs(2*b-color[2]))
        closer=d<best[cube]
        best[cube][closer]=d[closer]
        out[cube][closer]=color
    return out

def normalize(frame):
    """Return a separate PIL RGB classifier frame; uncalibrated world pixels are (1,2,3).

    HUD including gauges, move buttons and timer remains byte-identical. Day is passed
    through as a copy. Use raw frames for screen evidence, HP deltas and hover comparisons.
    """
    gain,rows=lighting_profile(frame)
    a=np.asarray(frame)
    if gain==1:return frame.copy() if isinstance(frame,Image.Image) else Image.fromarray(a.copy())
    b=a.copy()
    if gain is None:
        b[:449][WORLD]=INVALID
    else:
        lookup,colors=decoder(gain)
        keys=packed(a[:449])
        ids=lookup[keys]
        ids[~rows]=0
        decoded=colors[ids]
        np.copyto(b[:449],decoded,where=WORLD[...,None])
    return Image.fromarray(b)
