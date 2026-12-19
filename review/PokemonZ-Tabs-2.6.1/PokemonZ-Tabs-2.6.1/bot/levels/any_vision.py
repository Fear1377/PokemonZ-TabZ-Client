"""Find opponents of any species in a battle: whatever moved onto a floor tile that was empty earlier."""
import sys,os
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','guide-deps'))
import numpy as np
from collections import Counter
from scipy import fft, ndimage
TOP,H,W=20,429,829
import os
MOVE,AIMC=((0,49,98),(98,0,0)) if os.environ.get('PZ_CLIENT')=='tabs' else ((0,17,37),(37,0,0))   # overlay strength, see lighting.STRONG
def _template(N):
    y,x=np.mgrid[0:(N+2)*32,0:(N+2)*64];m=(N+2)*32;u=(x-m)/64+(y-32)/32;v=-(x-m)/64+(y-32)/32   # inner tiles are 0..N
    return (u>-1)&(u<N+1)&(v>-1)&(v<N+1),(u>0)&(u<N)&(v>0)&(v<N)
_F={};S=(1024,2048)
def arena(a,sizes=(10,8,9,7,11,12,6)):
    """Screen position (x,y) of the arena's inner top corner from its black border, how well it fits, and its size in tiles."""
    blk=(a[TOP:TOP+H,:W]==0).all(2).astype(np.float32);blk[302:,:69]=0;blk[363:,:355]=0
    B=fft.rfft2(blk,S);best=None
    for N in sizes:
        if N not in _F:
            outer,inner=_template(N)
            kernel=(outer&~inner).astype(np.float32)-np.float32(.35)*inner
            _F[N]=fft.rfft2(kernel,S).conj()
        c=fft.irfft2(B*_F[N],S);i=np.unravel_index(c.argmax(),S);sc=float(c.max()/max(1,blk.sum()))
        oy,ox=[int(v) if v<n/2 else int(v)-n for v,n in zip(i,S)]
        if best is None or sc>best[2]+.01:best=(ox+(N+2)*32,oy+32+TOP,sc,N)
        if sc>.93:break
    return best
def floor_colours(a,arena=None):
    region=a[60:400,200:800]
    if arena is None:
        v=region.reshape(-1,3)
    else:
        ox,oy,size=arena
        y,x=np.ogrid[60:400,200:800]
        u=(x-ox)/64+(y-oy)/32
        v=-(x-ox)/64+(y-oy)/32
        v=region[(u>.35)&(u<size-.35)&(v>.35)&(v<size-.35)]
    k,c=np.unique((v[:,0].astype(int)<<16)|(v[:,1].astype(int)<<8)|v[:,2],return_counts=True)
    for q in k[np.argsort(c)[::-1]][:6]:
        f=np.array([q>>16,q>>8&255,q&255],dtype=float)
        # A full-screen movement overlay can hide every unpainted tile.
        # Recover the base terrain or the next overlay gets applied twice.
        if np.count_nonzero(np.abs(v-f).max(1)<1)>2500:
            for base in ((88,144,0),(80,184,24),(224,200,136),(76,188,219)):
                floor=np.array(base,dtype=float)
                overlay=tints(floor)
                if any(np.abs(f-overlay[label]).max()<2 for label in ('move','aim')):
                    return floor
        if f.sum()>90 and (np.abs(v-(.62*f+MOVE)).max(1)<3).sum()+(np.abs(v-f).max(1)<1).sum()>2500 and not any(np.abs(f-(.62*g+MOVE)).max()<3 for g in [np.array([w>>16,w>>8&255,w&255],dtype=float) for w in k[np.argsort(c)[::-1]][:6]]):return f
    return None
def tints(f):
    move=.62*f+MOVE;aim=.618*f+AIMC;return dict(move=move,aim=aim,hot=.8*aim,hotmove=.8*move,dark=.8*f)
# Colours of the fixed things (trees, stumps, flowers) per map. Anything else inside the arena is a Pokemon.
FOREST=[(0,24,48),(16,80,24),(24,96,40),(40,104,64),(48,80,72),(48,104,64),(48,152,112),(64,104,0),(64,152,32),(72,16,0),(72,128,104),(80,184,24),(88,136,48),(88,144,0),(96,32,0),(96,112,40),(104,112,80),(104,144,48),(112,176,8),(112,216,16),(128,48,8),(128,136,80),(136,136,136),(144,64,8),(144,72,8),(144,168,112),(152,72,152),(152,80,16),(160,96,24),(160,208,8),(168,136,120),(176,112,72),(176,192,72),(200,176,144),(208,184,120),(224,128,40),(232,152,96),(248,176,0),(248,184,64),(248,216,136),(248,216,144)]
EDGE=[np.array(c,float) for c in ((49,131,52),(64,120,38),(50,118,78),(30,74,94),(108,94,94),(94,69,143))]
import json as _j
MEADOW=[tuple(c) for c in _j.load(open(os.path.join(os.path.dirname(os.path.abspath(__file__)),'meadow-palette.json')))]      # learned from 140 saved fights (learn_meadow.py)
SHROOM={(144,136,72),(112,104,24),(168,152,144),(200,200,168),(240,232,184)}
def flat(c):
    """Shadows have hardly any dark outline; damage numbers are mostly pink and white."""
    c=c.astype(int);dark=(c.max(1)<70).mean();pink=((c[:,0]>215)&(c[:,1]>90)&(c[:,1]<170)&(abs(c[:,1]-c[:,2])<30)).mean();return dark<.04 or pink>.3
_LUT={}
def scenery_mask(a,pal):
    """True where a pixel has a scenery colour, plain or under any of the overlays."""
    key=tuple(map(tuple,pal)); lut=_LUT.get(key)
    if lut is None: lut=_LUT[key]=_table(pal)
    b=a>>2;return lut[b[...,0],b[...,1],b[...,2]]
def _table(pal):
    lut=np.zeros((64,64,64),bool)      # cells of 4 levels, filled with their neighbours within the rounding error
    for c in pal:
        c=np.array(c,float);M,G=np.array(MOVE,float),np.array(AIMC,float)
        for t in (c,*tints(c).values(),.62*c+M/2,.618*c+G/2,*EDGE):      # halved: the grid lines between overlay tiles
            for d in np.ndindex(3,3,3):
                q=np.clip(np.round(t)+2*(np.array(d)-1),0,255).astype(int)>>2;lut[tuple(q)]=True
    return lut
class Watch:
    def __init__(s,scenery=None,arena_floor=False):
        s.bg=None;s.floor=None;s.N=None;s.scenery=scenery;s.origin=None
        s.arena_candidate=None
        s.arena_floor=arena_floor
    def objects(s,a,player=None):
        ox,oy,sc,N=arena(a,(s.N,) if s.N else (10,8,9,7,11,12,6))
        s.origin=(ox,oy) if sc>=.6 else None
        if sc>.8:
            s.N=N
        elif s.N is None and sc>=.62 and player and not player.get("hidden"):
            u,v=s.tile(player["x"]+4,player["y"]+16,ox,oy)
            if all(0<=round(q)<N and abs(q-round(q))<=.2 for q in (u,v)):
                candidate=(ox,oy,N)
                if candidate==s.arena_candidate:
                    s.N=N
                s.arena_candidate=candidate
            else:
                s.arena_candidate=None
        elif s.N is None:
            s.arena_candidate=None
        if s.floor is None and (not s.arena_floor or (s.origin and s.N)):
            s.floor=floor_colours(a,(ox,oy,s.N) if s.arena_floor else None)
        if s.floor is None or sc<.6 or not s.N:return None
        P=N*32;X=np.arange(-N*32,N*32)+ox;Y=np.arange(-40,P)+oy
        ok=(X>=0)&(X<W);oky=(Y>=TOP)&(Y<TOP+H)
        vis=np.outer(oky,ok);xx,yy=np.clip(X,0,W-1),np.clip(Y,0,TOP+H-1)
        patch=a[yy][:,xx].astype(np.float32);vis&=~((yy[:,None]>=322)&(xx[None]<69))&~((yy[:,None]>=383)&(xx[None]<355))
        plain=np.zeros(patch.shape[:2],bool);bare=plain.copy()
        for c in (s.floor,*tints(s.floor).values()):
            d=np.abs(patch-c).max(2);plain|=d<=4;bare|=d<=1.2
        yyy,xxx=np.mgrid[-40:P,-N*32:N*32];u=xxx/64+yyy/32;v=-xxx/64+yyy/32
        ins=(u>-.6)&(v>-.6)&(u<N)&(v<N)
        s.patch=patch;return ox,oy,~plain&vis&ins&~(patch.max(2)<1),vis&ins,bare
    def look(s,image,player):
        """Opponents as tile offsets from Budew (Right steps = u, Down steps = v), with their screen position."""
        a=np.asarray(image)[...,:3];r=s.objects(a,player)
        if r is None:return None
        ox,oy,obj,vis,bare=r;out=[]
        pu,pv=s.tile(player['x']+4,player['y']+16,ox,oy)
        if s.scenery:
            Y=np.arange(-40,s.N*32)+oy;X=np.arange(-s.N*32,s.N*32)+ox
            g=scenery_mask(a,s.scenery)[np.clip(Y,0,a.shape[0]-1)][:,np.clip(X,0,a.shape[1]-1)]
            new=obj&~g;s.bg=np.zeros_like(new);s.known=vis.copy()
            py,px=int(player['y'])-oy+40,int(player['x'])-ox+s.N*32;new[max(0,py-17):py+17,max(0,px-15):px+17]=False
            # Small wild sprites such as Wurmple can contribute fewer than 40
            # non-scenery pixels at the zoomed-out arena scale. Keep these
            # components; the battle role matcher compares them with red and
            # green party portraits before any attack can target them.
            return s.group(new,player,pu,pv,ox,oy,24,3)
        if s.bg is None:s.bg=obj|~vis;s.known=vis.copy();return []
        new=obj&~ndimage.binary_dilation(s.bg,np.ones((3,3)),iterations=1)&s.known
        out=s.group(new,player,pu,pv,ox,oy,60,2)
        s.bg=np.where(vis,np.where(s.known,s.bg&~bare,obj),s.bg);s.known|=vis
        return out
    def group(s,new,player,pu,pv,ox,oy,least,grow):
        out=[]
        lab,n=ndimage.label(ndimage.binary_dilation(new,iterations=grow))
        for i,sl in enumerate(ndimage.find_objects(lab),1):
            m=(lab[sl]==i)&new[sl]
            if m.sum()<least:continue
            y,x=np.nonzero(m);N=s.N;cx,cy=(x.min()+x.max())/2+sl[1].start-N*32+ox,(y.min()+y.max())/2+sl[0].start-40+oy
            if abs(cx-player['x'])<16 and abs(cy-player['y'])<18:continue
            u,v=s.tile(cx+4,cy+14,ox,oy)
            k=Counter(tuple(int(z) for z in c) for c in s.patch[sl][m]);sig=[c for c,_ in k.most_common(8)]
            if s.scenery and (max(y.max()-y.min(),x.max()-x.min())>35 or m.sum()>440 or
                              flat(s.patch[sl][m])):continue  # scenery, shadow or damage bubble
            if s.scenery is MEADOW and (y.max()-y.min()<14 or x.max()-x.min()>34):continue
            if s.scenery and len(SHROOM&set(sig))>=4:continue      # the small mushroom in every forest arena
            out.append(dict(sig=sig,du=round(u)-round(pu),dv=round(v)-round(pv),x=round(cx),y=round(cy),n=int(m.sum()),size=(int(x.max()-x.min()),int(y.max()-y.min()))))
        return out
    @staticmethod
    def tile(x,y,ox,oy):
        u,v=(x-ox)/64+(y-oy)/32,-(x-ox)/64+(y-oy)/32;return u-.5,v-.5
