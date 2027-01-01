"""Look behind trees in a fight.

The game draws a tree half transparent while the pointer is over it, so that players can see who stands behind. The client
used to look at solid trees only. On 2026-12-23 two opponents and Roselia herself stood behind trees in Bug Bite Forest,
and three turns were lost.

The mixture is exactly half tree and half background, measured on 1,059 pixels of one tree without a single one off.
With the solid tree known from the picture before, the background is twice the mixture minus the tree. That needs no
picture of any kind of tree in advance. The pointer is moved by a message to the game's own window, never the PC's mouse.
"""
from functools import lru_cache
from pathlib import Path
import time

import numpy as np

REACH=(44,50)              # half width and half height of the part of the picture kept for one tree
WAIT=.45                   # an answer took .22 to .34 s in the looks of 2026-12-23
AGAIN=.12                  # the pointer moves a little this often, as a hand would
AWAY=(120,60)              # sky: no tree of an arena stands there
STONE=.9                   # how well a rock's shades have to fit


@lru_cache(maxsize=1)
def stone_samples():
    """The beach's two rocks: every pixel as an offset from the middle of its tile, and its color by day."""
    out=[]
    for sprite in np.load(Path(__file__).with_name("stone-sprites.npz"))["sprites"]:
        y,x=np.nonzero(sprite[...,3])
        out.append((x-40,y-84,sprite[y,x,:3].astype(np.float32)))
    return out


def partly(shade,seen):
    """For every row of seen, whether somebody stands in front of this rock: most of its shades still fit exactly.

    All places at once: one after the other they took a third of the time that a picture with an open card needs."""
    shade,seen=np.asarray(shade,np.float64),np.atleast_2d(np.asarray(seen,np.float64))
    keep=np.ones(seen.shape)
    many=int(.6*len(shade))
    for _ in range(6):                        # a line through the shades kept, then keep those nearest to it
        n=keep.sum(1)
        mx,my=keep@shade/n,(keep*seen).sum(1)/n
        dx=shade-mx[:,None]
        slope=(keep*dx*(seen-my[:,None])).sum(1)/np.maximum((keep*dx*dx).sum(1),1e-12)
        off=np.abs(slope[:,None]*dx+my[:,None]-seen)
        keep=(off<=np.partition(off,many,1)[:,many][:,None]).astype(np.float64)
    return (slope>8)&((off<=3).mean(1)>=.6)


def underground(frame):
    """In a cave neither trees nor the beach's rocks stand. Looking for them took a tenth of a second in every picture."""
    return "cave" in str(frame.info.get("hud",{}).get("map") or "").lower()


def stones(frame,reach=8):
    """{tile: kind} of rocks, counted from the battler in the middle. They never turn half transparent.

    They are always drawn alike. Night, dusk and the turn's banner only change how bright each color is, so the shades
    are compared, not the colors: real rocks fit to .99, anything else to .77 at most (18 pictures). On 2026-12-23 the client
    looked behind six of them.
    """
    known=getattr(frame,"_tabz_stones",None)
    if known is not None:
        return dict(known)
    if underground(frame):
        return {}                             # in 70 pictures of the cave there was none
    a=np.asarray(frame.convert("RGB"))
    gray=(a[...,0].astype(np.uint16)+a[...,1]+a[...,2]).astype(np.float32)/3
    u,v=(g.ravel() for g in np.mgrid[-reach:reach+1,-reach:reach+1])
    X,Y=480+32*(u-v),256+16*(u+v)
    found={}
    for kind,(dx,dy,colors) in enumerate(stone_samples()):
        step=slice(None,None,5 if kind==0 else 11)
        dx,dy,shade=dx[step],dy[step],colors[step].mean(1)
        shade=(shade-shade.mean())/shade.std()
        x,y=X[:,None]+dx,Y[:,None]+dy
        inside=((x>=0)&(x<829)&(y>=24)&(y<446)).all(1)
        seen=gray[np.clip(y,0,607),np.clip(x,0,959)]
        spread=seen.std(1)
        like=((seen-seen.mean(1,keepdims=True))*shade).mean(1)/np.maximum(spread,1)
        may=np.nonzero(inside&(spread>4)&(like>=.4))[0]
        sure=like[may]>=STONE
        if (~sure).any():
            sure[~sure]=partly(shade,seen[may[~sure]])
        for i in may[sure]:
            found[int(u[i]),int(v[i])]=kind
    found.pop((0,0),None)
    frame._tabz_stones=tuple(found.items())
    return found


def stone_pixels(frame):
    """(rows, columns) of the pixels that show a rock. Whoever stands in front of one stays out of it."""
    a=np.asarray(frame.convert("RGB")).astype(np.float32)
    rows,cols=[],[]
    for (u,v),kind in stones(frame).items():
        dx,dy,colors=stone_samples()[kind]
        x,y=480+32*(u-v)+dx,256+16*(u+v)+dy
        here=a[y,x]
        off=np.zeros(len(x),dtype=np.float32)
        for k in range(3):
            line=np.polyfit(colors[:,k],here[:,k],1)
            line=np.polyfit(*(p[near:=np.abs(np.polyval(line,colors[:,k])-here[:,k])<=25] for p in (colors[:,k],here[:,k])),1)
            off=np.maximum(off,np.abs(np.polyval(line,colors[:,k])-here[:,k]))
        rows.append(y[off<=9]); cols.append(x[off<=9])
    empty=np.zeros(0,dtype=int)
    return (np.concatenate(rows),np.concatenate(cols)) if rows else (empty,empty)


def crowns(frame,limit=8):
    """Middles of tree crowns. Rocks look alike in roughness and are left out.

    No tree grows in a cave, but crystals and the walls are as rough as a crown. On 2026-12-24 from 13:11 both of ours
    attacked the empty tile in front of a crystal turn after turn."""
    if underground(frame):
        return []
    rocks=[(482+32*(u-v),246+16*(u+v)) for u,v in stones(frame)]
    return [(x,y) for x,y in rough_patches(frame,limit) if all(abs(x-a)>12 or abs(y-b)>14 for a,b in rocks)]


def rough_patches(frame,limit=8):
    """Middles of tree crowns and large rocks: patches far larger than any creature that are rough all over."""
    known=getattr(frame,"_tabz_crowns",None)       # belongs to this very picture, copies don't carry it
    if known is not None and known[0]==limit:
        return list(known[1])
    a=np.asarray(frame.convert("RGB"))[:446,:829].astype(np.int16)
    rough=np.zeros(a.shape[:2],dtype=np.int32)
    rough[:,1:]|=np.abs(a[:,1:]-a[:,:-1]).max(2)>10
    rough[1:]|=np.abs(a[1:]-a[:-1]).max(2)>10
    rough[:28]=0
    rough[322:,:69]=0
    rough[380:,:366]=0
    total=np.pad(rough.cumsum(0).cumsum(1),((1,0),(1,0)))
    h,w=40,40
    amount=total[h:,w:]-total[:-h,w:]-total[h:,:-w]+total[:-h,:-w]
    # Every quarter of the patch has to be rough, or two bodies side by side would do.
    q=total[20:,20:]-total[:-20,20:]-total[20:,:-20]+total[:-20,:-20]
    least=np.minimum.reduce([q[:-20,:-20],q[20:,:-20],q[:-20,20:],q[20:,20:]])
    score=np.where(least>=.42*400,amount,0)
    found=[]
    while len(found)<limit:
        y,x=np.unravel_index(score.argmax(),score.shape)
        if score[y,x]<.5*h*w:
            break
        found.append((int(x+w//2),int(y+h//2)))
        score[max(0,y-36):y+37,max(0,x-34):x+35]=0
    frame._tabz_crowns=limit,tuple(found)
    return found


def out_of_sight(frame):
    """Tiles, counted from the battler in the middle, where the crown of a tree covers a whole body."""
    found=set()
    for x,y in crowns(frame):
        a,b=(x+4-480)/32,(y+18-256)/16
        found.add((round((a+b)/2),round((b-a)/2)))
    return found


def covers_body(frame,tile):
    """Whether a crown is drawn over most of a body on this tile, counted from the battler in the middle."""
    x,y=476+32*(tile[0]-tile[1]),238+16*(tile[0]+tile[1])
    return any(abs(x-cx)<=24 and abs(y-cy)<=22 for cx,cy in crowns(frame))


@lru_cache(maxsize=1)
def crown_samples():
    """Offsets from the middle of a tree's tile, and the colors there, for the two trees and the stump seen in fights so far."""
    out=[]
    for sprite in np.load(Path(__file__).with_name("tree-sprites.npz"))["sprites"]:
        y,x=np.nonzero(sprite[...,3])
        y,x=y[::23 if len(y)>1000 else 5],x[::23 if len(x)>1000 else 5]
        out.append((x-40,y-84,sprite[y,x,:3].astype(np.int16)))
    return out


def tree_colored(pixels):
    """Which pixels have a color that a tree is drawn in. All True where the trees are of a kind without a recorded sprite."""
    global _SHADES
    if _SHADES is None:
        sprites=np.load(Path(__file__).with_name("tree-sprites.npz"))["sprites"]
        foot=np.load(Path(__file__).with_name("tree-foot.npz"))["sprites"]
        _SHADES=np.unique(np.concatenate([s[s[...,3]>0][:,:3] for s in (*sprites,*foot)]).astype(np.int16),axis=0)
    codes=(pixels.astype(np.int64)*(65536,256,1)).sum(-1)
    kinds,where=np.unique(codes,return_inverse=True)
    colors=np.stack((kinds>>16,kinds>>8&255,kinds&255),1).astype(np.int16)
    known=(np.abs(colors[:,None]-_SHADES[None]).max(2)<=5).any(1)[where].reshape(codes.shape)
    return known if known.sum()>=1500 else np.ones(codes.shape,bool)


_SHADES=None


@lru_cache(maxsize=1)
def tree_sprites():
    """(rows, columns, colors) of every tree and stump, and of the foot of the trunk with its shadow."""
    out=[]
    for name in ("tree-sprites.npz","tree-foot.npz"):
        for sprite in np.load(Path(__file__).with_name(name))["sprites"]:
            y,x=np.nonzero(sprite[...,3])
            out.append((y,x,sprite[y,x,:3].astype(np.int16)))
    return out


def tree_pixels(frame):
    """(rows, columns) of the pixels that show a tree or a stump, down to the shadow on the ground."""
    a=np.asarray(frame.convert("RGB"))
    rows,cols=[],[]
    # The crowns end above the ground. The foot of the trunk and its shadow tie creatures left and right of it together.
    for u,v in trunks(frame):
        for y,x,colors in tree_sprites():
            Y,X=256+16*(u+v)+y-84,480+32*(u-v)+x-40
            here=(X>=0)&(X<829)&(Y>=0)&(Y<446)
            Y,X,colors=Y[here],X[here],colors[here]
            same=(np.abs(a[Y,X].astype(np.int16)-colors).max(1)<=5) if len(Y) else np.zeros(0,bool)
            if same.sum()>=.3*max(len(same),1):
                # Highlighted tiles tint the shadow. Every shade of it still has one color there.
                code=lambda p:(p.astype(np.int64)*(65536,256,1)).sum(axis=-1)
                painted,seen=code(colors),code(a[Y,X])
                for shade,many in zip(*np.unique(painted[~same],return_counts=True)):
                    if many>=12:
                        at=np.flatnonzero((painted==shade)&~same)
                        values,count=np.unique(seen[at],return_counts=True)
                        same[at[np.isin(seen[at],values[count>=max(8,.12*many)])]]=True
                rows.append(Y[same]); cols.append(X[same])
    empty=np.zeros(0,dtype=int)
    return (np.concatenate(rows),np.concatenate(cols)) if rows else (empty,empty)


def shaded_step(frame,point,center):
    """Where to click for a walk onto a lit tile: the given point of it, another one if a see-through crown lies over that, None if no place is free.

    Such a crown takes the click just as a solid one does, though the tile's paint shows through it."""
    over=np.zeros((608,960),bool)
    for u,v in glass_trees(frame):
        y,x,_=max(tree_sprites(),key=lambda sprite:len(sprite[0]))
        Y,X=256+16*(u+v)+y-84,480+32*(u-v)+x-40
        here=(X>=0)&(X<829)&(Y>=0)&(Y<446)
        over[Y[here],X[here]]=True
        tx,ty=480+32*(u-v),256+16*(u+v)
        over[max(ty-22,0):max(ty+14,0),max(tx-9,0):max(tx+10,0)]=False          # a trunk lets it through
    x,y=point
    if not over[max(y-2,0):y+3,max(x-2,0):x+3].any():
        return point
    x,y=center
    yy,xx=np.mgrid[-16:17,-32:33]
    place=np.s_[max(y-16,0):y+17,max(x-32,0):x+33]
    if over[place].shape!=yy.shape:
        return None
    near=over.copy()
    for i in (-2,-1,1,2):
        near|=np.roll(over,i,0)|np.roll(over,i,1)
    depth=np.where(near[place],9,np.abs(xx)/32+np.abs(yy)/16)
    i=depth.argmin()
    return (x+int(xx.flat[i]),y+int(yy.flat[i])) if depth.flat[i]<=.75 else None


def around_a_crown(frame,center):
    """Where to click on this tile, usually our own: its middle, or a free place when a crown covers that.

    On 2026-12-30 at 19:10:10 and 19:11:09 the edge of a crown lay over (480,256), the tree took the click, and Synthesis failed."""
    x,y=center
    rows,cols=tree_pixels(frame)
    if not ((np.abs(rows-y)<=2)&(np.abs(cols-x)<=2)).any():
        return center
    return click_through(frame,center,corner=True) or center


def click_through(frame,center,tried=(),corner=False):
    """A point inside this tile that no crown covers, or None when there is none.

    What counts is the tile under the pointer and not the body drawn there: on 2026-12-23 at 20:25:35 a click on a Gloom's head
    went to the tile behind it. A crown takes the click for the tree's own tile (25 clicks at 19:46), and a trunk lets it
    through to the ground (five clicks from 15:10 and 19:06, health lost in four).

    Two rows behind a trunk the crown leaves four pixels of the tile free, at its left corner. On 2026-12-30 at 11:21, 11:54:47
    and 11:54:52 three turns passed without an attack on somebody there, and Parasect fell after the last one.
    corner: use that place too, for an opponent known to stand there.
    """
    x,y=center
    if not (32<=x<797 and 40<=y<429):
        return None
    crown=np.zeros((608,960),bool)
    rows,cols=tree_pixels(frame)
    crown[rows,cols]=True
    for u,v in trunks(frame):
        tx,ty=480+32*(u-v),256+16*(u+v)
        crown[max(ty-22,0):max(ty+14,0),max(tx-9,0):max(tx+10,0)]=False
    for i,j in tried:                       # a click there did nothing
        crown[max(j-4,0):j+5,max(i-4,0):i+5]=True
    yy,xx=np.mgrid[-16:17,-32:33]
    # Well inside the tile's edge and five pixels away from the leaves, or two if there is no more room.
    for gap in (5,2):
        near=np.zeros_like(crown)
        for i in range(-gap,gap+1):
            near|=np.roll(crown,i,0)
        near=np.any([np.roll(near,j,1) for j in range(-gap,gap+1)],0)
        depth=np.where(near[y-16:y+17,x-32:x+33],9,np.abs(xx)/32+np.abs(yy)/16)
        if depth.min()<=.85:
            break
    if depth[29,32]<9:
        depth[29,32]=0                      # the place on a trunk that worked in the game
    i=depth.argmin()
    if depth.flat[i]<=.85:
        return x+int(xx.flat[i]),y+int(yy.flat[i])
    # The paint of a lit tile reaches from 31 pixels left of its middle to 31 right of it.
    for side in (-30,30) if corner else ():
        if not (crown[y,x+side-1:x+side+2].any() or crown[y-1:y+2,x+side].any()):
            return x+side,y
    return None


def tile_unseen(frame,tile,floor=None):
    """Whether a tree or a status bubble leaves nothing of this tile's ground to be seen, counted from the battler in the
    middle. Such a tile may be lit or not: the picture does not tell."""
    from any_vision import sign
    a=np.asarray(frame.convert("RGB")).astype(np.int16)
    x,y=480+32*(tile[0]-tile[1]),256+16*(tile[0]+tile[1])
    if not (32<=x<797 and 40<=y<429):
        return False
    yy,xx=np.mgrid[-16:17,-32:33]
    inside=np.abs(xx)/32+np.abs(yy)/16<=.88
    place=np.s_[y-16:y+17,x-32:x+33]
    over=np.zeros(a.shape[:2],bool)
    over[tree_pixels(frame)]=True
    import onix
    if onix.find(frame):
        over|=onix.hidden(frame)
    over=over[place]|sign(a[place])
    if over[inside].mean()<.6:
        return False
    # One look at plain ground there is enough: a lit tile shows none.
    view=a[60:360:3,120:800:3].reshape(-1,3).astype(np.int32)
    view=view[view.max(axis=1)>40]
    if floor is None and len(view):
        codes,counts=np.unique((view[:,0]<<16)|(view[:,1]<<8)|view[:,2],return_counts=True)
        best=int(codes[counts.argmax()])
        floor=best>>16,best>>8&255,best&255
    return floor is not None and int(((np.abs(a[place]-np.asarray(floor)).max(2)<=6)&inside&~over).sum())<8


def see_through_crown(pixels,colors,inside):
    """For each row of pixels: whether a tree is drawn there at about half its strength, over whatever lies behind it.

    Such a tree shows none of its own colors. On 2026-12-31 at 16:13:55 one was taken for free ground, and a walk onto its tile
    was refused. Its light and dark places stay where they are, with about half the contrast: .79 alike there, .69 and .80 in
    two other fights, and at most .61 on any tile without a tree in 258 pictures."""
    many=np.maximum(inside.sum(1),1)[:,None]*1.
    weigh=inside[...,None]
    tree=colors[None].astype(np.float32)
    here=pixels.astype(np.float32)
    tree=(tree-((tree*weigh).sum(1)/many)[:,None])*weigh
    here=(here-((here*weigh).sum(1)/many)[:,None])*weigh
    both,plain,seen=(tree*here).sum((1,2)),(tree**2).sum((1,2)),(here**2).sum((1,2))
    alike=both/np.sqrt(np.maximum(plain*seen,1))
    strength=both/np.maximum(plain,1)
    return (alike>=.65)&(strength>=.35)&(strength<=.68)


def over_common_ground(pixels,colors,inside,a,rows):
    """For each of these rows: whether most of the crown is exactly half tree and half one of the picture's usual colors.

    With a lit tile and a body behind it, the contrast is no longer the crown's own: 2026-12-31 17:51:44, a walk clicked into
    such a crown was refused. Real trees reach .57 to .93 here, and tiles without one at most .47 in 344 pictures."""
    common=common_colors(a)
    def share(rows,step):
        behind=2*pixels[rows,::step].astype(np.int16)-colors[None,::step]
        fits=np.zeros(behind.shape[:2],bool)
        for color in common:
            fits|=np.abs(behind-color).max(-1)<=5
        within=inside[rows,::step]
        return (fits&within).sum(1)/np.maximum(within.sum(1),1)
    found=np.zeros(len(pixels),bool)
    rows=np.flatnonzero(rows)
    rows=rows[share(rows,7)>=.35]             # every seventh place first: this runs on every picture
    found[rows[share(rows,1)>=.65]]=True
    return found


def common_colors(a,many=8):
    """The colors most of the arena's floor has in this picture."""
    view=a[60:360:6,120:800:6].reshape(-1,3).astype(np.int32)
    codes,count=np.unique(view[view.max(1)>40]@(65536,256,1),return_counts=True)
    return [np.array((c>>16,c>>8&255,c&255),np.int16) for c in codes[np.argsort(-count)[:many]]]


def glass_trees(frame):
    """Tiles of the trees that are drawn see-through in this picture, or that Behind.clear took out of it.

    Those still stand there and take every click on their crown: 2026-12-31 17:51:44."""
    trunks(frame)
    return set(getattr(frame,"_tabz_glass",()))|set(frame.info.get("glass",()))


def trunks(frame,reach=8):
    """Tiles that a tree or a stump stands on, counted from the battler in the middle. The game paints them like free ones."""
    known=getattr(frame,"_tabz_trunks",None)        # asked for several times in one picture
    given=reach,frozenset(frame.info.get("trunks",()))
    if known and known[0]==given:
        return set(known[1])
    found=set(frame.info.get("trunks",()))|set(stones(frame))
    clear=set()                               # drawn see-through right now
    a=np.asarray(frame.convert("RGB"))
    u,v=(g.ravel() for g in np.mgrid[-reach:reach+1,-reach:reach+1])
    X,Y=480+32*(u-v),256+16*(u+v)
    for dx,dy,colors in () if underground(frame) else crown_samples():
        x,y=X[:,None]+dx,Y[:,None]+dy
        inside=(x>=0)&(x<829)&(y>=24)&(y<446)
        pixels=a[np.clip(y,0,607),np.clip(x,0,959)]
        same=inside.copy()
        for k in range(3):                    # as any_vision.near does it, with a color for every place
            low=np.maximum(colors[:,k].astype(int)-5,0)
            same&=(pixels[...,k]-low.astype(np.uint8))<=(np.minimum(colors[:,k].astype(int)+5,255)-low).astype(np.uint8)
        seen=inside.sum(1)
        # Creatures and other trees in front leave most of a crown to be seen.
        ok=(seen>=.4*len(colors))&(same.sum(1)>=.5*np.maximum(seen,1))
        found.update(zip(u[ok].tolist(),v[ok].tolist()))
        if len(colors)>100:                   # a tree; a stump is never drawn see-through
            glass=~ok&(seen>=.6*len(colors))
            glass&=see_through_crown(pixels,colors,inside)|over_common_ground(pixels,colors,inside,a,glass)
            clear.update(zip(u[glass].tolist(),v[glass].tolist()))
            found|=clear
    found.discard((0,0))
    try:
        frame._tabz_trunks=given,frozenset(found)
        frame._tabz_glass=frozenset(clear)
    except AttributeError:
        pass
    return found


def fade(tree,now):
    """How much of the tree is drawn: 1 solid, about .5 under the pointer, 0 when it is not there any more."""
    a,b=(tree[:,1:]-tree[:,:-1]),(now[:,1:]-now[:,:-1])
    marked=np.abs(a)>=20
    if marked.sum()<60:
        return None
    ratio=b[marked]/a[marked]
    for level in (1,.5):
        if (np.abs(ratio-level)<=.13).mean()>=(.55 if level==1 else .4):
            return level
    return 0


def bodies(behind,mask):
    """Pixels of whatever stands behind the tree, without the ground, its paint and other trees."""
    from scipy import ndimage
    seen=behind[mask]
    if not len(seen):
        return np.zeros(mask.shape,dtype=bool)
    packed=(seen[:,0]//6)*4096+(seen[:,1]//6)*64+seen[:,2]//6
    kinds,counts=np.unique(packed,return_counts=True)
    every=(behind[...,0]//6)*4096+(behind[...,1]//6)*64+behind[...,2]//6
    flat=[]
    # Rare colors too: lines between lit tiles and the black around the arena, which cut a Scyther into crumbs on 2026-12-23
    # at 19:05. It was in full view for a moment, and the turn was lost.
    for kind in kinds[counts>=14]:
        # Ground reaches farther than any body does. A plain coat can be as large a share, but stays in one place.
        y,x=np.nonzero(mask&(every==kind))
        if max(np.ptp(np.percentile(y,(3,97))),np.ptp(np.percentile(x,(3,97))))>40:
            flat.append(kind)
    loose=mask&~np.isin(every,flat)
    # One pixel more all around brings back the dark outline and joins what it separates.
    whole=ndimage.binary_dilation(ndimage.binary_opening(ndimage.binary_dilation(loose,np.ones((3,3))),np.ones((5,5))),np.ones((3,3)))&mask
    labels,_=ndimage.label(whole,np.ones((3,3)))
    out=np.zeros(mask.shape,dtype=bool)
    for index,place in enumerate(ndimage.find_objects(labels),1):
        part=labels[place]==index
        if 60<=(part&loose[place]).sum()<=2200 and max(part.shape)<=75:         # two can stand there side by side
            out[place]|=part
    return out


class Behind:
    def __init__(self,snap,hover,clock=time.monotonic,sleep=time.sleep,veiled=lambda frame:False,pointer=lambda:None):
        self.pointer=pointer       # where the pointer rests, None: unknown
        self.snap,self.hover,self.clock,self.sleep,self.veiled=snap,hover,clock,sleep,veiled
        self.trees=[]
        self.tried={}
        self.areas={}          # map: trees tried since one last answered. Rocks and buildings never do.
        self.log=[]            # the last look: where the pointer was, how much of the tree was drawn, seconds

    def reset(self):
        self.trees,self.tried=[],{}

    def clear(self,frame):
        """The same picture with the known trees taken away: wholly under the pointer, elsewhere only where somebody stands."""
        if not self.trees or frame.size!=(960,608):
            return frame
        whole=np.array(frame)
        kept,changed=[],False
        for tree in self.trees:
            place=np.s_[tree["y"]:tree["y"]+tree["solid"].shape[0],tree["x"]:tree["x"]+tree["solid"].shape[1]]
            now=whole[place].astype(np.int16)
            level=fade(tree["solid"],now)
            if not level:
                continue                       # the camera moved
            kept.append(tree)
            if level==1:
                if tree["who"].any():
                    # Somebody in front of the tree is drawn over it and stays as he is.
                    paste=tree["who"]&(np.abs(now-tree["solid"]).max(2)<=6)
                    whole[place][paste]=tree["behind"][paste]
                    changed=True
            else:
                self.read(tree,now)
                whole[place][tree["mask"]]=tree["behind"][tree["mask"]]
                changed=True
        self.trees=kept
        frame.info["trunks"]=set().union(*(tree["trunks"] for tree in kept)) if kept else set()
        frame.info["glass"]=set(frame.info["trunks"])
        if not changed:
            return frame
        from PIL import Image
        out=Image.fromarray(whole)
        out.info.update(frame.info)
        return out

    @staticmethod
    def read(tree,now):
        under=2*now-tree["solid"]
        fits=((under>=-6)&(under<=261)).all(2)
        # The walking range can light up while the pointer moves. On 2026-12-23 at 23:12:58 the new color of the ground beside
        # the tree then counted as somebody behind it, and Leech Seed went to an empty tile. Only the tree lets anything through.
        if "leaves" not in tree:
            tree["leaves"]=tree_colored(tree["solid"])
        mask=fits&(np.abs(now-tree["solid"]).max(2)>2)&tree["leaves"]
        tree.update(mask=mask,behind=np.clip(under,0,255).astype(np.uint8))
        tree["who"]=bodies(tree["behind"].astype(np.int32),mask)

    def free_point(self,frame,lit,own_lit=False):
        """Where a right click closes a card without casting it: plain ground of our own tile, well clear of every crown.

        A crown belongs to the tree. Leech Life and Magical Leaf went out at nobody on 2026-12-23 at 12:24:01 and 13:20:07,
        and both clicks lay on a crown. If a crown takes the whole tile, the nearest tile outside the range has to do.
        """
        middles=rough_patches(frame)+[(t["x"]+REACH[0],t["y"]+REACH[1]) for t in self.trees]
        under=lambda x,y:any(abs(x-cx)<=47 and abs(y-cy)<=40 for cx,cy in middles)
        # A move that hits everybody near lights only our own tile, and a right click there uses it: on 2026-12-23 that
        # happened with Petal Dance at 19:06:28, 19:06:56 and 19:07:20. Beside the tile it closed the card at 15:33:22.
        ours=own_lit
        if not under(480,256) and not ours:
            return 480,256
        a=np.asarray(frame.convert("RGB"))
        def plain(x,y):
            patch=a[y-2:y+3,x-2:x+3].reshape(-1,3)
            return (patch==patch[12]).all(1).sum()>=22 and patch[12].max()>40 and not under(x,y)
        own=[(abs(x-480)/32+abs(y-256)/16,x,y) for x in range(454,507,2) for y in range(244,269,2)]
        spot=next((p[1:] for p in sorted(own) if p[0]<=.7 and plain(*p[1:])),None)
        if spot and not ours:
            return spot
        tiles=sorted((abs(u)+abs(v),480+32*(u-v),256+16*(u+v)) for u in range(-7,8) for v in range(-7,8) if (u,v)!=(0,0))
        return next(((x,y) for _,x,y in tiles if 60<x<800 and 40<y<370 and plain(x,y) and not lit(x,y)),
                    next(((x,y) for _,x,y in tiles if 60<x<800 and 40<y<370 and not lit(x,y)),AWAY) if ours else (480,256))

    def covers(self,x,y):
        return any(tree["mask"][y-tree["y"],x-tree["x"]] for tree in self.trees
                   if 0<=y-tree["y"]<tree["mask"].shape[0] and 0<=x-tree["x"]<tree["mask"].shape[1])

    def look(self,points,within=3.,found=None):
        """Put the pointer on these trees one after the other. Returns how many turned see-through and who may be there."""
        started=self.clock()
        opened=hidden=0
        self.log=[]
        for x,y in points:
            if self.clock()-started>within:
                break
            picture=self.snap()
            began=self.clock()
            before=np.asarray(picture.convert("RGB")).astype(np.int16)
            top,left=max(20,y-REACH[1]),max(0,x-REACH[0])
            place=np.s_[top:min(446,y+REACH[1]),left:min(829,x+REACH[0])]
            solid=before[place].copy()
            rests=self.pointer()
            self.hover(x,y)
            asked=moved=self.clock()
            while True:
                now=np.asarray(self.snap().convert("RGB"))[place].astype(np.int16)
                level=fade(solid,now)
                if level==.5 or self.clock()-asked>WAIT:
                    break
                if self.clock()-moved>=AGAIN:
                    moved=self.clock()
                    self.hover(x+int((moved-asked)/AGAIN)%2*3,y)
                self.sleep(.02)
            if level==1 and not self.log and (rests is None or abs(rests[0]-x)<=REACH[0] and abs(rests[1]-y)<=REACH[1]):
                # Nothing changed: the pointer may have rested on the tree already, as on 2026-12-23 at 11:13:13. This second
                # look takes half a second. In 127 looks until 2026-12-27 it never helped, so only where the pointer was.
                self.hover(*AWAY)
                asked=self.clock()
                while level!=.5 and self.clock()-asked<=WAIT:
                    self.sleep(.02)
                    away=np.asarray(self.snap().convert("RGB"))[place].astype(np.int16)
                    level=fade(away,now)
                if level==.5:
                    solid=away
            self.log.append((x,y,level,round(self.clock()-began,2)))
            if level!=.5:
                continue
            tree=dict(x=left,y=top,solid=solid,
                      trunks={(u,v) for u,v in trunks(picture) if abs(480+32*(u-v)-x)<=20 and 20<=256+16*(u+v)-y<=76})
            self.read(tree,now)
            self.trees=[t for t in self.trees if abs(t["x"]-left)>12 or abs(t["y"]-top)>12]+[tree]
            opened+=1
            hidden+=bool(tree["who"].any())
            # Every other tree costs up to a second. On 2026-12-23 at 19:05:15 five were tried twice with the Scyther long seen.
            if found is not None and tree["who"].any() and found(self.clear(self.snap())):
                break
        return opened,hidden

    def still(self,within=1.2):
        """A picture taken while the camera rests. It glides after a walk, and no tree can be compared until it stops."""
        started,before=self.clock(),None
        while True:
            now=self.snap()
            spots=crowns(now)
            if spots==before or self.clock()-started>within:
                return now
            before=spots
            self.sleep(.07)

    def search(self,frame,key,near=(480,256),limit=5,wait=2.5,times=2,radius=None,found=None):
        """Look behind the trees nearest to this point, at most this often for one turn and place. None: nothing was done."""
        count,last=self.tried.get(key,(0,0.))
        if count>=times or count and self.clock()-last<wait:
            return None
        area=frame.info.get("hud",{}).get("map")
        if self.areas.get(area,0)>=8:
            limit=1            # Never give up on a map: on 2026-12-23 that cost three turns where the trees did answer.
        frame=self.still()
        if self.veiled(frame):
            return None
        points=[p for p in crowns(frame) if radius is None or abs(p[0]-near[0])<=radius and abs(p[1]-near[1])<=radius]
        points=sorted(points,key=lambda p:abs(p[0]-near[0])+2*abs(p[1]-near[1]))[:limit]
        if len(self.tried)>40:
            self.tried.clear()
        self.tried[key]=count+1,self.clock()
        if not points:
            return None
        opened,hidden=self.look(points,found=found)
        self.areas[area]=0 if opened else self.areas.get(area,0)+len(self.log)
        return len(self.log),opened,hidden
