"""Wild Pokemon on the forest map, told apart by the sprite colours learned in fights (move-memory.json)."""
import json,sys
from functools import lru_cache
from pathlib import Path
import numpy as np
B=Path(__file__).resolve().parent; sys.path[:0]=[str(B.parent/'levels')]
import any_vision as V
import weather
from scipy import ndimage
FLOOR=np.array((88,144,0.)); GRASS=np.array((80,184,24.)); Y0,Y1=24,400


def correct_forest_gradient(raw):
    """Correct the lower orange wash only where open ground measures its strength.

    The top and bottom of the saved forest frame show the same creature at
    different brightness. A single gain for the entire map loses the lower one.
    """
    lower=raw[240-Y0:]
    samples=lower[:,90:820:3].astype(np.float32)
    red=samples[...,0]-FLOOR[0]
    grass=((red>4)&(red<=52)&(np.abs(samples[...,1]-144-.20*red)<3)&
           (np.abs(samples[...,2]-.42*red)<3))
    rows=np.flatnonzero(grass.sum(axis=1)>=16)
    if len(rows)<20:
        return raw
    measured=np.nanmedian(np.where(grass[rows,:,None],samples[rows],np.nan),axis=1)
    opacity=(measured[:,0:1]-FLOOR[0])/(255-FLOOR[0])
    corrected=(lower[rows]-measured[:,None])/(1-opacity[:,None])+FLOOR
    out=raw.copy()
    out[rows+240-Y0]=np.clip(np.rint(corrected),0,255).astype(np.uint8)
    return out


# Morning and evening blend one tone in, more toward the bottom. The first two were measured on the coast (forest_look), the
# third on the saved picture of Bug Bite Forest, where the same orange has more green in it.
EVENING=((255,162,72),(133,11,177),(255,177,67))
GROUND=np.array(((88,144,0),(64,104,0),(112,176,8),(80,184,24),(60,138,18)),np.float32)


def without_evening(raw,g):
    """The picture without the tone of morning or evening, or None when no tone shows more of the ground."""
    from forest_look import _slope
    g=np.asarray(g,np.float32); slopes=_slope()
    rows=np.arange(270,len(raw),5); low=raw[rows,370:829:4].astype(np.float32)
    ground=GROUND*g
    def share(n,much): return slopes[n][Y0:Y0+len(raw)]*much
    def shown(part,tone,off=2):
        # Compare in the light of the picture: there a step of the game is one step, however dark it is.
        want=ground[:,None,None]*(1-part)+part*np.array(tone,np.float32)
        return int((np.abs(low-want)<=off).all(-1).any(0).sum())
    plain=shown(np.zeros((len(rows),1,1),np.float32),(0,0,0))
    if plain>=.45*low.shape[0]*low.shape[1]: return None          # plain light down here, nothing to undo
    fits=[(shown(share(n,much)[rows],tone),much,n,tone) for tone in EVENING for n in (0,1) for much in np.arange(.1,1.41,.1)]
    best=max(fits,key=lambda f:f[0])
    if best[0]<=1.15*plain+.03*low.shape[0]*low.shape[1]: return None
    _,much,n,tone=best
    much=max((much+d for d in np.arange(-.08,.09,.02)),key=lambda m:shown(share(n,m)[rows],tone,1.2))
    part=share(n,much)
    return np.clip(np.rint((raw-part*np.array(tone,np.float32))/(1-part)),0,255).astype(np.uint8)


def field_gain(a):
    """Daylight colours of a forest picture: the light is one gain for each colour channel."""
    q=a[::2,::2].reshape(-1,3).astype(np.uint32); v,c=np.unique(q[:,0]<<16|q[:,1]<<8|q[:,2],return_counts=True); k=np.stack((v>>16,v>>8&255,v&255),1).astype(np.uint8)
    # A panel of one color over the map can be more frequent than the ground, so the next colors are asked too.
    for f,share in ((k[i].astype(float),c[i]/len(q)) for i in c.argsort()[::-1][:3]):
        if share<.06: return None
        # Blue Nest Pass has the same grass as Meadow, not the dark forest floor.
        grass_gain=f[1]/GRASS[1]
        if .3<grass_gain<1.15 and np.max(np.abs(f-grass_gain*GRASS))<=3:
            return (grass_gain,)*3
        if f[2]<=12 and .3<f[0]/88<1.15 and .3<f[1]/144<1.15 and abs(f[0]/88-f[1]/144)<.25: break
    else: return None
    g=(f[0]/88,f[1]/144)
    samples=k[c.argsort()[::-1][1:60]].astype(float)
    palette=np.asarray(V.FOREST,float)
    # Red and green do not vary across the 40 candidate blue gains. Only
    # evaluate blue for colors already matching both independent channels.
    matches=np.all(np.abs(samples[:,None,:2]/g-palette[None,:,:2])<4,axis=2)
    row,col=np.nonzero(matches)
    blue=np.arange(.5,1.3,.02)
    votes=np.zeros((len(blue),len(samples)),dtype=bool)
    close=np.abs(samples[row,2]/blue[:,None]-palette[col,2])<4
    gain,index=np.nonzero(close)
    votes[gain,row[index]]=True
    return g+(blue[votes.sum(axis=1).argmax()],)


def untint(a):
    """Retain the standalone color-correction helper for external tools."""
    gain=field_gain(a)
    if gain is None:
        return None
    return np.clip(a/np.asarray(gain),0,255),list(gain)


@lru_cache(maxsize=16)
def color_tables(g,cols,tol):
    """Membership by channel, reusable while lighting and species bank agree."""
    out=[]
    for j in range(0,len(cols),64):
        C=np.array(cols[j:j+64],float)
        channels=[]
        for ch in range(3):
            val=np.clip(np.arange(256)/g[ch],0,255); ok=np.abs(val[:,None]-C[None,:,ch])<=tol; t=np.zeros(256,np.uint64)
            for b in range(len(C)): t|=ok[:,b].astype(np.uint64)<<np.uint64(b)
            channels.append(t)
        out.append(channels)
    return tuple(out)


def members(raw,g,cols,tol=5):
    tables=color_tables(tuple(g),tuple(map(tuple,cols)),tol)
    return [r[raw[...,0]]&green[raw[...,1]]&b[raw[...,2]] for r,green,b in tables]
# Matching pixels. The largest of the 69 Combees in the pictures of 2026-12-23 had 215.
LARGEST_COMBEE=320
# Her first pictures, 2026-12-26 at 17:04:25: black and yellow like Combee, but in a dark gown, and no larger than others. Until then
# she had no name of her own, and the walk went on past her.
VESPIQUEN={"names":{"Vespiquen":1},"sig":[(64,64,72),(248,200,8),(40,40,40),(168,128,0),(16,16,16),(80,88,112),(232,232,248),(232,112,0)]}


def kinds():
    try: rows=json.loads((B/'move-memory.json').read_text())
    except Exception: return []
    for row in rows:
        # These colors were learned in a fight that a Vespiquen led, but they are Combee's: all 69 "Vespiquen" in the
        # pictures of 2026-12-23 were Combees. Runs waited for a boss and walked around her, and she was not there.
        if set(row['names'])=={'Vespiquen'}: row['names']={'Combee':1}
    return rows+[VESPIQUEN]
def daylight(im):
    """(the map without the tone of morning or evening, how much of daylight is left or None)."""
    info=getattr(im,"info",{}); known=info.get("_daylight")          # the same picture is asked about more than once
    if known and known[0]==id(im): return known[1:]
    raw=np.asarray(im)[...,:3]
    # Rain first: on 2026-12-26 at 18:05 it hid a Beedrill until she was three tiles away, and nine were in sight.
    dry=weather.rain(raw) if raw.shape==(608,960,3) else None
    raw=(raw if dry is None else dry[0])[Y0:Y1,:829]
    g=field_gain(raw[:236])
    clear=without_evening(raw,g) if g is not None else None
    if clear is not None: raw=clear
    elif getattr(im,"info",{}).get("hud",{}).get("map") in (None,"Bug Bite Forest"):
        raw=correct_forest_gradient(raw)
    g=field_gain(raw) or g
    info["_daylight"]=id(im),raw,g
    return raw,g


# Nobody ever took a picture of the bosses of Bug Bite Forest and Blue Nest Pass, so none can be known by its colors. The colors of the
# scenery are known: they come from 173 and 134 pictures of 2026. What is as large as a boss and has none of them is one,
# or the cloud over somebody else's fight, and neither is to be walked into.
LARGE="large figure"
AREAS=("Bug Bite Forest","Blue Nest Pass")
# The leaves of the Meadow's trees, which are seen from the edge of the forest. On 2026-12-26 at 17:58:54 one of them and the Rattata
# beside it were taken for a large figure at dusk.
LEAVES=np.array(((168,196,46),(127,168,46),(209,224,48),(95,152,44)))
_scenes=None


def codes(day):
    q=day>>3
    return (q[...,0].astype(np.int32)<<10)|(q[...,1].astype(np.int32)<<5)|q[...,2]


def large(im):
    """[(LARGE, x, y)] of everything as large as a boss that is not scenery, with x,y the feet on the screen."""
    global _scenes
    area=getattr(im,"info",{}).get("hud",{}).get("map")
    if area not in AREAS: return []
    raw,g=daylight(im)
    if g is None: return []
    if _scenes is None: _scenes=np.unpackbits(np.load(B/"field-scenery.npy",allow_pickle=False),axis=1).astype(bool)
    day=np.clip(np.rint(raw/np.asarray(g)),0,255).astype(np.uint8)
    body=~_scenes[AREAS.index(area)][codes(day)]
    if area=="Bug Bite Forest":           # trees of other corners, by the colors the walking code knows them by
        body[body]=~V.scenery_mask(day[body],V.FOREST)
        body[body]=~(np.abs(day[body].astype(np.int16)[:,None]-LEAVES).max(axis=2)<=5).any(axis=1)
    body[:6]=False; body[322-Y0:,:69]=False; body[352:]=False
    body[190:240,455:505]=False           # our own
    lab,_=ndimage.label(ndimage.binary_dilation(body,iterations=2)); out=[]
    for j,sl in enumerate(ndimage.find_objects(lab),1):
        h,w=[q.stop-q.start for q in sl]
        # Text and panels of the game are wider than any creature.
        if min(h,w)<32 or max(h,w)<42 or max(h,w)>150: continue
        if int(body[sl][lab[sl]==j].sum())>=max(500,.35*h*w):
            out.append((LARGE,round((sl[1].start+sl[1].stop)/2),sl[0].stop-2+Y0))
    return out


def see(im, species_bank=None):
    """[(name, x, y, pixels)] with x,y the feet on the screen."""
    raw,g=daylight(im)
    if g is None: return []
    ks=kinds() if species_bank is None else species_bank; out=[]
    K=[np.array(k['sig'],float) for k in ks]
    cols=[(i,col) for i,c in enumerate(K) for col in c if col.max()>=60]
    if not cols: return []
    # Pixel-art views repeat the same RGB triples thousands of times. Classify
    # each distinct color once, then expand only the candidate mask.
    packed=(raw[...,0].astype(np.uint32)<<16)|(raw[...,1].astype(np.uint32)<<8)|raw[...,2]
    palette,ids=np.unique(packed,return_inverse=True)
    ids=ids.reshape(packed.shape)
    colors=np.stack((palette>>16,palette>>8&255,palette&255),axis=1).astype(np.uint8)
    day=np.clip(np.rint(colors/np.asarray(g)),0,255).astype(np.uint8)
    m=~V.scenery_mask(day,V.FOREST)
    W=members(colors,g,[c for _,c in cols]); mask=[[0]*len(W) for _ in K]
    for n,(i,_) in enumerate(cols): mask[i][n//64]|=1<<n%64
    any_=(np.logical_or.reduce([w!=0 for w in W])&m)[ids]
    any_[224-Y0:262-Y0,467:494]=False  # The local player occupies the center.
    any_[322-Y0:,:69]=False
    any_[383-Y0:,:355]=False
    if not any_.any(): return []
    lab,n=ndimage.label(ndimage.binary_dilation(any_,iterations=3))
    for j,sl in enumerate(ndimage.find_objects(lab),1):
        r=(lab[sl]==j); h0,w0=[q.stop-q.start for q in sl]
        if h0>60 or w0>60: continue
        patch=ids[sl][r]
        P=[w[patch] for w in W]; hits=[sum(int(((P[n//64]>>np.uint64(n%64))&np.uint64(1)).sum())>=3 for n,(j2,_) in enumerate(cols) if j2==i) for i in range(len(K))]
        cnt=[(hits[i],int(np.logical_or.reduce([(p&np.uint64(mk))!=0 for p,mk in zip(P,mask[i])]).sum()),i) for i in range(len(K))]
        h,px,i=max(cnt)
        # An exact tie in independent color evidence cannot identify a species.
        if h<4 or px<35 or sum((n,p)==(h,px) for n,p,_ in cnt)>1: continue
        x=(sl[1].start+sl[1].stop)/2; y=sl[0].stop-3+Y0
        if abs(x-480)<12 and abs(y-256)<14: continue
        nm=max(ks[i]['names'],key=ks[i]['names'].get) if ks[i]['names'] else f'kind{i}'
        # The boss herself was never pictured. What has these colors and is much larger may be her: keep away from it.
        if nm=='Combee' and px>LARGEST_COMBEE: nm='Vespiquen'
        out.append((nm,round(x),round(y),px))
    return out
if __name__=='__main__':
    import tabs_io
    from PIL import Image,ImageDraw
    im=Image.open(sys.argv[1]).convert('RGB') if sys.argv[1:] else tabs_io.snap(); r=see(im); print(r); im=im.convert('RGB'); d=ImageDraw.Draw(im)
    for n,x,y,p in r: d.rectangle((x-18,y-34,x+18,y+4),outline='red'); d.text((x-18,y+6),n,fill='white')
    im.save('c.png')
