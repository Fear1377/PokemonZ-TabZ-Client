"""Find opponents of any species in a battle: whatever moved onto a floor tile that was empty earlier."""
import sys,os
sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','guide-deps'))
import numpy as np
from collections import Counter
from functools import lru_cache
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
    rgb=a[TOP:TOP+H,:W]
    blk=(rgb[...,0]==0)&(rgb[...,1]==0)&(rgb[...,2]==0)
    blk[302:,:69]=0;blk[363:,:355]=0
    if len(sizes)==1 and (same:=_unmoved_arena(blk,sizes[0])):
        return same
    return _matched_arena(np.packbits(blk).tobytes(),tuple(sizes))

def _bordered(blk,ox,oy,N):
    """Whether the arena's black border lies exactly here: black all around, and hardly anything black on the board.

    The score below is the border's share of all black in the picture. In Glimmering Cave the walls around the board are
    black too, so it stayed near .6. On 2026-12-24 from 11:36 the board was given up in every second turn there.
    """
    outer,inner=_template(N) if N not in _RINGS else _RINGS[N]
    _RINGS[N]=outer,inner
    top,left=oy-32-TOP,ox-(N+2)*32
    y0,y1=max(0,top),min(blk.shape[0],top+outer.shape[0])
    x0,x1=max(0,left),min(blk.shape[1],left+outer.shape[1])
    if y1<=y0 or x1<=x0:
        return False
    here=blk[y0:y1,x0:x1]
    part=np.s_[y0-top:y1-top,x0-left:x1-left]
    shown=np.ones(here.shape,bool)               # neither the arrows nor the chat
    ys,xs=np.ogrid[y0:y1,x0:x1]
    shown&=~((ys>=302)&(xs<69))&~((ys>=363)&(xs<355))
    ring=outer[part]&~inner[part]&shown; board=inner[part]&shown
    if ring.sum()<.6*(outer.sum()-inner.sum()) or not board.any():
        return False
    return bool(here[ring].mean()>=.95 and here[board].mean()<=.05)

_RINGS={}
_LAST={}            # arena size: where its top corner was last found

@lru_cache(maxsize=4)
def _kernel(N):
    outer,inner=_template(N)
    return (outer&~inner).astype(np.float32)-np.float32(.35)*inner

def _unmoved_arena(blk,N):
    """The arena where it was in the last picture, or None when it has to be searched for.

    Only the camera moves it. Sprites change the black pixels in every picture, and a full search each time was
    the slowest part of finding the opponents. The last place must still hold more than 80 % of all black pixels,
    which no second place can, and beat every place one pixel away.
    """
    if N not in _LAST:
        return None
    ox,oy=_LAST[N]
    kernel=_kernel(N);ys,xs=np.nonzero(blk)
    if not len(ys):
        return None
    def score(dx,dy):
        y=ys-(oy+dy-32-TOP);x=xs-(ox+dx-(N+2)*32)
        ok=(y>=0)&(y<kernel.shape[0])&(x>=0)&(x<kernel.shape[1])
        return float(kernel[y[ok],x[ok]].sum(dtype=np.float64)/len(ys))
    here=score(0,0)
    if (here<=.8 and not _bordered(blk,ox,oy,N)) or any(score(dx,dy)>=here for dx in (-1,0,1) for dy in (-1,0,1) if dx or dy):
        return None
    return ox,oy,max(here,.95) if here<=.8 else here,N

@lru_cache(maxsize=3)
def _matched_arena(bits,sizes):
    # Reuse correlation only for the exact same black border and occlusions.
    # No sprite appearance, control evidence or previous tile is cached.
    blk=np.unpackbits(np.frombuffer(bits,np.uint8),count=H*W).reshape(H,W).astype(np.float32)
    B=fft.rfft2(blk,S);best=None;black=blk>0
    for N in sizes:
        if N not in _F:
            _F[N]=fft.rfft2(_kernel(N),S).conj()
        c=fft.irfft2(B*_F[N],S);i=np.unravel_index(c.argmax(),S);sc=float(c.max()/max(1,blk.sum()))
        oy,ox=[int(v) if v<n/2 else int(v)-n for v,n in zip(i,S)]
        if .4<sc<=.8 and _bordered(black,ox+(N+2)*32,oy+32+TOP,N):sc=.95
        if best is None or sc>best[2]+.01:best=(ox+(N+2)*32,oy+32+TOP,sc,N)
        if sc>.93:break
    if best and best[2]>.8:
        _LAST[best[3]]=best[:2]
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
GROUNDS=[]          # the wide-spread colors of the board the current fight is on, commonest first

def learn_grounds(a,ox,oy,size):
    """Note every kind of ground on this board. A board can have several, and each shows paint in its own color.

    The floor estimate is one color only. In Glimmering Cave attacks on the second one were withheld for a whole fight."""
    y,x=np.mgrid[TOP:TOP+H:2,0:W:2]
    u,v=(x-ox)/64+(y-oy)/32,-(x-ox)/64+(y-oy)/32
    seen=(u>.1)&(u<size-.1)&(v>.1)&(v<size-.1)&~((y>=322)&(x<69))&~((y>=383)&(x<355))
    pixels=a[TOP:TOP+H:2,:W:2][seen]
    codes,counts=np.unique((pixels[:,0].astype(int)<<16)|(pixels[:,1].astype(int)<<8)|pixels[:,2],return_counts=True)
    order=np.argsort(-counts)[:7]
    GROUNDS[:]=[(int(c)>>16,int(c)>>8&255,int(c)&255) for c in codes[order[counts[order]>=.01*len(pixels)]] if c]

def ground_paint(label):
    """What a tile painted for an attack ("aim") or a walk ("move") looks like on each kind of ground of this board."""
    return tuple(tuple(int(v) for v in np.rint(tints(np.array(g,float))[label])) for g in GROUNDS)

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
            q=np.clip(np.round(t)+_NEIGHBOURS,0,255).astype(int)>>2
            lut[tuple(q.T)]=True
    return lut
_NEIGHBOURS=2*(np.indices((3,3,3)).reshape(3,-1).T-1)

@lru_cache(maxsize=12)
def _ground_palette(floor):
    # Each of six colours has two bits, one for the ordinary tolerance
    # and one for the strict tolerance. All three channels must agree
    # on the same colour. Preserve the original floating-point cutoffs.
    lut=np.zeros((3,256),np.uint16)
    base=np.asarray(floor,dtype=float)
    for bit,color in enumerate((base,*tints(base).values())):
        d=np.abs(np.arange(256)[None,:]-color[:,None])
        lut[d<=4]|=1<<bit
        lut[d<=1.2]|=1<<(bit+8)
    return lut

@lru_cache(maxsize=2)
def _other_ground(floor):
    """Exact colors of the ground beside this one, plain and painted, or None. Glimmering Cave has dark blue and teal ground."""
    from move_footprint import CAVE_GROUND
    if floor not in CAVE_GROUND:
        return None
    shades={tuple(int(v) for v in np.rint(c)) for f in CAVE_GROUND
            for c in (np.array(f,float),*tints(np.array(f,float)).values())}
    return np.sort([(r<<16)|(g<<8)|b for r,g,b in shades])

def ground_masks(patch,floor):
    r,g,b=_ground_palette(tuple(floor))
    matched=r[patch[...,0]]&g[patch[...,1]]&b[patch[...,2]]
    plain,bare=(matched&255)!=0,matched>=256
    same=other_ground(patch,floor)
    return (plain,bare) if same is None else (plain|same,bare|same)

def other_ground(patch,floor):
    other=_other_ground(tuple(int(v) for v in floor))
    if other is None:
        return None
    code=(patch[...,0].astype(np.int32)<<16)|(patch[...,1].astype(np.int32)<<8)|patch[...,2]
    return other[np.minimum(np.searchsorted(other,code),len(other)-1)]==code

@lru_cache(maxsize=8)
def _inside(N):
    y,x=np.mgrid[-40:N*32,-N*32:N*32]
    u=x/64+y/32;v=-x/64+y/32
    return (u>-.6)&(v>-.6)&(u<N)&(v<N)

SIGN=((203,156,131),(189,130,98))          # the bubble of a sleeping, confused or paralyzed battler, and its shade


def near(patch,color,far):
    """Where no channel differs by more than `far` from this color. Bytes that wrap around need one comparison each, no
    signs and no larger numbers: a tenth of the time, which counts on a busy computer."""
    p=np.asarray(patch)
    if p.dtype!=np.uint8:
        p=p.astype(np.uint8)
    out=None
    for i,c in enumerate(color):
        low=max(0,int(c)-far)
        ok=(p[...,i]-np.uint8(low))<=np.uint8(min(255,int(c)+far)-low)
        out=ok if out is None else out&ok
    return out


def sign(patch):
    return near(patch,SIGN[0],4)|near(patch,SIGN[1],4)


def feet_covered(patch,sl,m):
    """Whether a status bubble covers what is below this body. It floats beside its owner, often over a neighbor."""
    y,x=np.nonzero(m)
    low={}
    for row,col in zip(y+sl[0].start,x+sl[1].start):
        low[col]=max(low.get(col,-1),row)
    marks=sign(patch[:max(low.values())+14])
    # On most columns the bubble begins right under the last visible pixel, and it reaches well below the body.
    touching=sum(marks[row+1:row+5,col].any() for col,row in low.items())
    bottom=max(low.values())
    under=marks[bottom+6:bottom+14,min(low):max(low)+1]
    return touching>=.45*len(low) and under.any(axis=0).sum()>=8


def tile_with_hidden_feet(x,foot,ox,oy):
    """The tile of a body whose feet cannot be seen: the first one in its column that lies below what is visible.

    On 2026-12-23 at 13:20:07 a Hoothoot stood right beside Roselia under Parasect's bubble. It was taken for one that
    stands a tile farther back, and her attack was withheld.
    """
    across=round((x+4-ox)/32)
    down=next(s for s in range(-40,60) if (s-across)%2==0 and oy+16*s>=foot+2)
    return (down+across)//2,(down-across)//2


class Watch:
    def __init__(s,scenery=None,arena_floor=False):
        s.bg=None;s.floor=None;s.N=None;s.scenery=scenery;s.origin=None
        s.arena_candidate=None
        s.arena_floor=arena_floor
    def objects(s,a,player=None):
        ox,oy,sc,N=arena(a,(s.N,) if s.N else (10,8,9,7,11,12,6))
        if s.N and sc<.6:
            # A new encounter can start before the field is rendered. Never
            # keep a cached dimension when current pixels prove a different one.
            candidate=arena(a)
            if candidate[2]>.8 and candidate[3]!=s.N:
                ox,oy,sc,N=candidate
                s.bg=s.floor=s.arena_candidate=None
                s.known=None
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
        # The first post-transition image can be mostly sky, or still show
        # the previous floor. Calibrate inside the confirmed arena, and
        # recheck if none of the cached ground/paint survives in the frame.
        if s.origin and s.N:
            sample=a[60:400:8,200:800:8].astype(np.int16)
            if s.floor is None or not any(np.count_nonzero(
                    np.abs(sample-color).max(axis=2)<=3)>=32
                    for color in (s.floor,*tints(s.floor).values())):
                s.floor=floor_colours(a,(ox,oy,s.N))
                if s.floor is not None:learn_grounds(a,ox,oy,s.N)
        elif s.floor is None and not s.arena_floor:
            s.floor=floor_colours(a)
        if s.floor is None or sc<.6 or not s.N:return None
        P=N*32;X=np.arange(-N*32,N*32)+ox;Y=np.arange(-40,P)+oy
        ok=(X>=0)&(X<W);oky=(Y>=TOP)&(Y<TOP+H)
        vis=np.outer(oky,ok);xx,yy=np.clip(X,0,W-1),np.clip(Y,0,TOP+H-1)
        patch=a[yy][:,xx];vis&=~((yy[:,None]>=322)&(xx[None]<69))&~((yy[:,None]>=383)&(xx[None]<355))
        plain,bare=ground_masks(patch,s.floor)
        vis&=_inside(N)
        lit=(patch[...,0]|patch[...,1]|patch[...,2])!=0
        s.patch=patch;return ox,oy,~plain&vis&lit,vis,bare
    def look(s,image,player):
        """Opponents as tile offsets from Budew (Right steps = u, Down steps = v), with their screen position."""
        a=np.asarray(image)[...,:3];r=s.objects(a,player)
        if r is None:return None
        ox,oy,obj,vis,bare=r;out=[]
        pu,pv=s.tile(player['x']+4,player['y']+16,ox,oy)
        if s.scenery:
            g=scenery_mask(s.patch,s.scenery)
            new=obj&~g&~sign(s.patch);s.bg=np.zeros_like(new);s.known=vis.copy()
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
            if feet_covered(s.patch,sl,m):
                from precise_hit import grid_origin
                u,v=tile_with_hidden_feet(cx,int(y.max())+sl[0].start-40+oy,*grid_origin(player));u+=round(pu);v+=round(pv)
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
