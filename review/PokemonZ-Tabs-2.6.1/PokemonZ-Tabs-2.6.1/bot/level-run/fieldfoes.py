"""Wild Pokemon on the forest map, told apart by the sprite colours learned in fights (move-memory.json)."""
import json,sys
from pathlib import Path
import numpy as np
B=Path(__file__).resolve().parent; sys.path[:0]=[str(B.parent/'levels')]
import any_vision as V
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


def untint(a):
    """Daylight colours of a forest picture: the light is one gain for each colour channel."""
    q=a[::2,::2].reshape(-1,3).astype(np.uint32); v,c=np.unique(q[:,0]<<16|q[:,1]<<8|q[:,2],return_counts=True); k=np.stack((v>>16,v>>8&255,v&255),1).astype(np.uint8); f=k[c.argmax()].astype(float)
    if c.max()<.15*len(q): return None
    # Blue Nest Pass has the same grass as Meadow, not the dark forest floor.
    grass_gain=f[1]/GRASS[1]
    if .3<grass_gain<1.15 and np.max(np.abs(f-grass_gain*GRASS))<=3:
        return np.clip(a/grass_gain,0,255),[grass_gain]*3
    if f[2]>12 or not .3<f[0]/88<1.15 or not .3<f[1]/144<1.15: return None
    g=[f[0]/88,f[1]/144,1]; s=k[c.argsort()[::-1][1:60]].astype(float); P=np.array(V.FOREST,float); best=(-1,1)
    for b in np.arange(.5,1.3,.02):
        d=np.abs(s[:,None]/(g[0],g[1],b)-P[None]).max(2).min(1); n=(d<4).sum()
        if n>best[0]: best=(n,b)
    g[2]=best[1]; return np.clip(a/np.array(g),0,255),g
def members(raw,g,cols,tol=5):
    """For every pixel, as bits: which of these colours it is within tol of. One table per colour channel instead of comparing the picture with each colour."""
    out=[]
    for j in range(0,len(cols),64):
        C=np.array(cols[j:j+64],float); w=None
        for ch in range(3):
            val=np.clip(np.arange(256)/g[ch],0,255); ok=np.abs(val[:,None]-C[None,:,ch])<=tol; t=np.zeros(256,np.uint64)
            for b in range(len(C)): t|=ok[:,b].astype(np.uint64)<<np.uint64(b)
            t=t[raw[...,ch]]; w=t if w is None else w&t
        out.append(w)
    return out
def kinds():
    try: return json.loads((B/'move-memory.json').read_text())
    except Exception: return []
def see(im, species_bank=None):
    """[(name, x, y, pixels)] with x,y the feet on the screen."""
    raw=np.asarray(im)[...,:3][Y0:Y1,:829]
    if getattr(im,"info",{}).get("hud",{}).get("map") in (None,"Bug Bite Forest"):
        raw=correct_forest_gradient(raw)
    a=untint(raw)
    if a is None: return []
    a,g=a
    m=~V.scenery_mask(np.round(a).astype(np.uint8),V.FOREST); ks=kinds() if species_bank is None else species_bank; out=[]
    best=np.zeros(m.shape,int)-1; K=[np.array(k['sig'],float) for k in ks]
    cols=[(i,col) for i,c in enumerate(K) for col in c if col.max()>=60]
    if not cols: return []
    W=members(raw,g,[c for _,c in cols]); mask=[[0]*len(W) for _ in K]
    for n,(i,_) in enumerate(cols): mask[i][n//64]|=1<<n%64
    any_=np.logical_or.reduce([w!=0 for w in W])&m
    any_[224-Y0:262-Y0,467:494]=False  # The local player occupies the center.
    any_[322-Y0:,:69]=False
    any_[383-Y0:,:355]=False
    lab,n=ndimage.label(ndimage.binary_dilation(any_,iterations=3))
    for j,sl in enumerate(ndimage.find_objects(lab),1):
        r=(lab[sl]==j); h0,w0=[q.stop-q.start for q in sl]
        if h0>60 or w0>60: continue
        P=[w[sl][r] for w in W]; hits=[sum(int(((P[n//64]>>np.uint64(n%64))&np.uint64(1)).sum())>=3 for n,(j2,_) in enumerate(cols) if j2==i) for i in range(len(K))]
        cnt=[(hits[i],int(np.logical_or.reduce([(p&np.uint64(mk))!=0 for p,mk in zip(P,mask[i])]).sum()),i) for i in range(len(K))]
        h,px,i=max(cnt)
        # An exact tie in independent color evidence cannot identify a species.
        if h<4 or px<35 or sum((n,p)==(h,px) for n,p,_ in cnt)>1: continue
        x=(sl[1].start+sl[1].stop)/2; y=sl[0].stop-3+Y0
        if abs(x-480)<12 and abs(y-256)<14: continue
        nm=max(ks[i]['names'],key=ks[i]['names'].get) if ks[i]['names'] else f'kind{i}'
        out.append((nm,round(x),round(y),px))
    return out
if __name__=='__main__':
    import tabs_io
    from PIL import Image,ImageDraw
    im=Image.open(sys.argv[1]).convert('RGB') if sys.argv[1:] else tabs_io.snap(); r=see(im); print(r); im=im.convert('RGB'); d=ImageDraw.Draw(im)
    for n,x,y,p in r: d.rectangle((x-18,y-34,x+18,y+4),outline='red'); d.text((x-18,y+6),n,fill='white')
    im.save('c.png')
