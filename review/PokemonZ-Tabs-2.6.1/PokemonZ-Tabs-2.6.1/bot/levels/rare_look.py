"""Sprites on any arena: pixels whose exact colour is rare in the arena. Floor, overlays, grass, trees and stumps repeat
their colours hundreds of times; a Pokemon's colours appear only a few dozen times each."""
from functools import lru_cache
from collections import Counter
import numpy as np
DEBUG=False
from scipy import ndimage


def _pass_bodies(w,image,visible,ox,oy,pu,pv):
    """Repeated birds can make the same swatch too frequent for a rarity test.

    Recover only portraits actually under red gauges. Match several independent
    shades in one compact body before projecting its feet into the arena.
    """
    from battle_roles import portrait_name,sprite_palette
    from precise_hit import gauges
    from move_footprint import tint_channels
    palettes={}
    for side,face,_ in gauges(image):
        if side!="red":
            continue
        name=portrait_name(face)
        if name in ("pidgey","hoothoot","starly"):
            palettes[name]=tuple(map(tuple,sprite_palette(face)))
    for name,palette in palettes.items():
        r,g,b=tint_channels(tuple((c,4) for c in palette))
        patch=w.patch
        code=r[patch[...,0]]&g[patch[...,1]]&b[patch[...,2]]
        mask=(code!=0)&visible
        if mask.sum()<40:
            continue
        lab,_=ndimage.label(ndimage.binary_dilation(mask,iterations=2))
        for i,sl in enumerate(ndimage.find_objects(lab),1):
            body=(lab[sl]==i)&mask[sl]
            count=int(body.sum())
            if not 40<=count<=440:
                continue
            y,x=np.nonzero(body)
            size=int(x.max()-x.min()),int(y.max()-y.min())
            if min(size)<7 or max(size)>35:
                continue
            colors=code[sl][body]
            sig=[tuple(map(int,c)) for bit,c in enumerate(palette)
                 if np.count_nonzero(colors&(1<<bit))>=3]
            if len(sig)<4:
                continue
            cx=round((x.min()+x.max())/2+sl[1].start-w.N*32+ox)
            bottom=int(y.max())+sl[0].start-40+oy
            # A hovering Hoothoot's lower edge is 16 pixels above its
            # ground diamond. Its wing poses straddle the old rounding edge.
            lift=16 if name=="hoothoot" else 0
            cy=bottom if lift else bottom-8
            u,v=w.tile(cx+4,bottom+lift,ox,oy)
            du,dv=round(u)-round(pu),round(v)-round(pv)
            if (du,dv)==(0,0) or max(abs(u-round(u)),abs(v-round(v)))>.39:
                continue
            yield dict(sig=sig,du=du,dv=dv,x=cx,y=cy,n=count,size=size,pass_species=name)


def separate_perched_bird(image,out,bird):
    """A rock on a painted tile can join a Pidgey to a tall terrain blob."""
    if (bird.get("pass_species")!="pidgey" or bird.get("n",0)<80
            or min(bird["size"])<13 or max(bird["size"])>32):
        return False
    tile=bird["du"],bird["dv"]
    same=[q for q in out if (q["du"],q["dv"])==tile]
    if len(same)!=1 or tile==(0,0):
        return False
    blob=same[0]
    if (blob.get("hidden") or blob.get("pass_species") or blob.get("partner_face")
            or not 35<blob["size"][1]<=48 or abs(blob["x"]-bird["x"])>7
            or not 8<=blob["y"]-bird["y"]<=19):
        return False
    from battle_roles import hostile_appearance
    if not hostile_appearance(image,bird):
        return False
    # Preserve the original ground tile. Only the body and its signature change.
    blob.update(bird)
    return True


REEF_ROCK=np.array([(64,160,152),(16,120,120),(72,160,144),(40,144,136),
                    (96,192,176),(104,192,168),(0,104,104)],dtype=float)


BUBBLE_EDGE=(189,130,98)
REEF_GRID=((133,138,99),(84,163,148))            # the lines between highlighted tiles: attack range, movement


def reef_rock(pixels):
    """Share of a blob painted like the round reef rocks, plain or tinted."""
    from any_vision import MOVE,AIMC
    shades=np.concatenate([REEF_ROCK,REEF_ROCK*.62+MOVE,REEF_ROCK*.618+AIMC])
    return (np.abs(pixels[:,None].astype(float)-shades[None]).max(axis=2)<=3).any(axis=1).mean()


def not_a_creature(patch,mask,reef):
    """Rock and thought-bubble pixels. Both touch creatures and join them into shapes too large to be one."""
    from any_vision import MOVE,AIMC
    from battle_roles import STATUS_BUBBLE
    ys,xs=np.nonzero(mask)
    pixels=patch[ys,xs].astype(np.int16)
    drop=(np.abs(pixels[:,None]-np.array((STATUS_BUBBLE,BUBBLE_EDGE)))).max(axis=2).min(axis=1)<=4
    if reef:
        drop|=np.abs(pixels[:,None]-np.array(REEF_GRID)).max(axis=2).min(axis=1)<=2
        shades=np.concatenate([REEF_ROCK,REEF_ROCK*.62+MOVE,REEF_ROCK*.618+AIMC])
        drop|=(np.abs(pixels[:,None].astype(float)-shades[None]).max(axis=2)<=2).any(axis=1)
    out=np.zeros_like(mask)
    out[ys[drop],xs[drop]]=True
    return out


# The blue-white crystals of Glimmering Cave, exactly as the game paints them. Highlighted tiles lie under them.
CRYSTAL=((136,200,200),(80,152,168),(112,184,192),(80,176,192),(72,144,152),(184,216,216),(200,216,224),(96,168,176),
         (144,216,216),(160,216,216),(216,224,224),(224,224,224),(112,200,216),(80,128,144),(80,120,136),(72,160,160))


def crystals(patch):
    """The pixels of crystals. On 2026-12-24 at 12:33:43 one was taken for a Cleffa, and two Mega Drains hit nobody."""
    code=(patch[...,0].astype(np.int32)<<16)|(patch[...,1].astype(np.int32)<<8)|patch[...,2]
    shades=np.array([r<<16|g<<8|b for r,g,b in CRYSTAL])
    like=np.isin(code,shades)
    lab,n=ndimage.label(like,np.ones((3,3)))
    out=np.zeros_like(like)
    for i,sl in enumerate(ndimage.find_objects(lab),1):
        here=lab[sl]==i
        # A white or gray part of a creature has one or two of these shades.
        if here.sum()>=20 and len(np.unique(code[sl][here]))>=6:
            out[sl]|=here
    return out


def settle_tiles(out,player):
    """Put a body on a tile whose center lies under it.

    Rounding the two axes separately can choose a tile half a diamond to the
    side of a hovering or partly hidden creature. Clicking there hits nothing.
    """
    from precise_hit import grid_origin
    ox,oy=grid_origin(player)
    taken={(q["du"],q["dv"]) for q in out}
    for q in out:
        if abs(q["x"]-ox-32*(q["du"]-q["dv"]))<=16:
            # Nobody stands low on a tile: in 180 looks the feet were 4 to 18 pixels above its middle. Magnemite pulls its magnets
            # up while it floats, which put it 15 below the middle of the tile behind its own. On 2026-12-27 at 21:48:09 Roselia
            # walked three tiles to the wrong side of it for that, and had no step left to attack.
            low=q["y"]+8-oy-16*(q["du"]+q["dv"])
            tile=q["du"]+1,q["dv"]+1
            if low>=10 and q.get("size",(0,99))[1]<=24 and not q.get("kind") and tile!=(0,0) and tile not in taken:
                taken.add(tile)
                q["du"],q["dv"]=tile
            continue
        across=round((q["x"]-ox)/32)
        down=min((s for s in range(-40,41) if (s-across)%2==0),key=lambda s:abs(oy+16*s-q["y"]-14))
        tile=(down+across)//2,(down-across)//2
        if tile==(0,0) or tile in taken:
            continue
        taken.add(tile)
        q["du"],q["dv"]=tile
    return out


def one_per_tile(out):
    """A Leech Seed sprout or a status mark is drawn on its victim's tile. Keep the creature, not the mark."""
    largest={}
    for q in out:
        tile=q["du"],q["dv"]
        largest[tile]=max(largest.get(tile,0),q["n"])
    return [q for q in out if q["n"]>=100 or 2*q["n"]>=largest[q["du"],q["dv"]]]


def cut_joined(shape,overlap=False):
    """Two creatures drawn over each other meet at a narrow waist. Their two masks, or None for a single body.

    overlap: two are certainly missing, so a shape as tall as two is cut even where they cover each other.
    """
    ys,xs=np.nonzero(shape)
    tall,wide=np.ptp(ys)+1,np.ptp(xs)+1
    axis=0 if tall>=wide else 1                # 0: one behind the other, 1: side by side
    length,across=(tall,wide) if axis==0 else (wide,tall)
    if not (38<=length<=84 and across<=60) or len(ys)>1500:
        return None
    where=ys if axis==0 else xs
    start=where.min()
    filled=np.bincount(where-start,minlength=length)
    low,high=max(14,length-40),min(length-14,40)
    if low>high:
        return None
    middle=(low+high)/2
    waist=min(range(low,high+1),key=lambda i:(filled[i],abs(i-middle)))
    # A shape wider than two creatures behind each other is only cut where a thin line, such as a tile edge, joins them.
    part=.62 if axis or across<=40 else .25
    if filled[waist]>part*min(filled[:waist].max(),filled[waist+1:].max()) and not (
            overlap and axis==0 and length>=48 and across<=36):
        return None                           # no waist: one large creature
    first=np.zeros_like(shape); keep=where-start<waist
    first[ys[keep],xs[keep]]=True
    second=shape&~first
    return (first,second) if min(first.sum(),second.sum())>=90 else None


def damage_number(pixels):
    """Damage and healing numbers have a pure white rim. Sprites top out just below it."""
    return (pixels.min(axis=1)>=253).sum()>=40


INKS=((239,133,138),(205,99,104),(243,39,48),(209,5,14))      # of damage numbers: pink, and red for a strong hit
SPARKS=((226,14,219),(174,19,146))                            # what Leech Life scatters below whoever it hit


def number_pixels(patch):
    """Pixels of the damage numbers with their white rim, and of Leech Life's sparks.

    A number is drawn over the body that was hit, and over whoever stands below. On 2026-12-23 at 20:25:13 a 15 tied three
    opponents into one shape too large for a creature, at 20:39:06 a 4 over a stump counted as a fourth opponent, and four
    times that evening an opponent just hit seemed to jump one tile.
    """
    from any_vision import near
    close=lambda colors:np.any([near(patch,color,6) for color in colors],axis=0)
    ink=close(INKS)
    # On 2026-12-23 at 21:52:05 the sparks hung on a Corphish, which then seemed to stand one tile lower.
    out=close(SPARKS)
    if ink.sum()<40:
        return out
    a=np.asarray(patch)[...,:3].astype(np.int16)
    r,g,b=a[...,0],a[...,1],a[...,2]
    part=(a.min(axis=2)>=235)|ink|(r>=190)&(r-g>=20)&(abs(g-b)<=16)      # the rim, and the steps between it and the ink
    labels,_=ndimage.label(ndimage.binary_dilation(ink,np.ones((3,3)),iterations=2))
    for i,place in enumerate(ndimage.find_objects(labels),1):
        here=labels[place]==i
        # Sprites of these colors have no rim of pure white.
        if (here&ink[place]).sum()>=40 and (here&(a[place].min(axis=2)>=247)).sum()>=40:
            out[place]|=here&part[place]
    return out


def under_bubble(patch,rare,lab):
    """Creatures of which a status bubble leaves only the edges, such as the tips of two wings.

    On 2026-12-23 at 14:43:27 the bubble of Roselia's confusion lay over a Wingull beside her. The pieces left of it were
    too small to be a creature, and she passed 11 seconds without an opponent.
    """
    from any_vision import sign
    bubbles,_=ndimage.label(ndimage.binary_closing(sign(patch),np.ones((3,3))))
    out=[]
    for i,sl in enumerate(ndimage.find_objects(bubbles),1):
        if (bubbles[sl]==i).sum()<200:
            continue
        rows,cols=(slice(max(0,s.start-12),s.stop+12) for s in sl)
        bubble=ndimage.binary_dilation(bubbles[rows,cols]==i,iterations=3)
        near=lab[rows,cols]
        pieces=[]
        for k in np.unique(near[bubble&rare[rows,cols]]):
            whole=(lab==k)&rare
            y,x=np.nonzero(whole)
            if k and 15<=len(y)<90 and max(np.ptp(y),np.ptp(x))<=18:
                pieces.append((whole,x.mean()))
        middle=(sl[1].start+sl[1].stop)/2
        # On both sides of the bubble: a single piece may be a mark in the ground or our own foot.
        if len(pieces)<2 or not min(x for _,x in pieces)<middle-6<middle+6<max(x for _,x in pieces):
            continue
        whole=np.any([p for p,_ in pieces],axis=0)
        y,x=np.nonzero(whole)
        if 60<=len(y) and max(np.ptp(y),np.ptp(x))<=48:
            place=np.s_[y.min():y.max()+1,x.min():x.max()+1]
            out.append((place,whole[place],"veiled"))
            rare&=~whole
    return out


@lru_cache(maxsize=1)
def stone_shades():
    from see_through import stone_samples
    colors=np.concatenate([c for _,_,c in stone_samples()]).astype(int)>>2
    return np.unique(colors@(4096,64,1))


def crowd(code,cnt,inv,inside,patch,solid,image):
    """Bodies whose colors are not rare because several of the same kind stand there, such as Scyther's Double Team.

    On 2026-12-23 at 15:33:12 three of them and a Pachirisu, two right beside Roselia, were read as one giant. She looked
    behind trees for 8 seconds and never attacked. Only shapes that touch a body already missing are cut here.
    """
    from precise_hit import gauges
    from any_vision import scenery_mask,sign,MEADOW,FOREST
    if [side for side,_,_ in gauges(image)].count("red")<2:
        return []
    wide=np.zeros(code.shape,bool); wide[inside]=cnt[inv]<1500
    wide=ndimage.binary_opening(wide&solid,np.ones((3,3)))
    lab,_=ndimage.label(wide)
    out=[]
    for i,sl in enumerate(ndimage.find_objects(lab),1):
        m=(lab[sl]==i)&wide[sl]
        tall,across=m.shape
        if m.sum()<300 or not (16<=min(tall,across) and max(tall,across)<=84):
            continue
        colors=patch[sl][m].astype(np.uint8)[None]
        if max(scenery_mask(colors,FOREST).mean(),scenery_mask(colors,MEADOW).mean())>.6:
            continue
        if sign(colors[0]).mean()>.35:
            continue                          # a status bubble with the edges of whoever it covers: see under_bubble
        shades=stone_shades()
        if np.isin((colors[0]>>2).astype(int)@(4096,64,1),shades).mean()>.5:
            continue                          # a rock, in a view that is still a pixel off
        if max(tall,across)<=48:
            out.append((sl,m))
            continue
        pair=cut_joined(m,True)
        out+=[(sl,part) for part in pair or ()]
    return out


def furniture(colors):
    """Whether these are the colors of a rock, a stump, flowers or leaves."""
    from any_vision import scenery_mask,FOREST,MEADOW
    pixels=colors.astype(np.uint8)[None]
    return (np.isin((pixels[0]>>2).astype(int)@(4096,64,1),stone_shades()).mean()>.5
            or max(scenery_mask(pixels,FOREST).mean(),scenery_mask(pixels,MEADOW).mean())>.5)


def repeated(code,cnt,inv,inside,parts,own,solid):
    """Bodies that stand there several times, pixel for pixel: Double Team's copies. [(place, mask)], or nothing.

    Three Scythers have three times as much of each color, so nothing of them is rare but a wing and a foot. On 2026-12-31
    from 13:59:28 these two pieces counted as two small creatures on neighboring tiles, and five attacks went to the tile of
    the foot, where nobody stood. own: row and column of the battler in the middle.
    """
    pieces=[(sl,m) for sl,m,kind in parts if kind in (None,"half") and max(m.shape)<=48]
    steps=Counter()
    for i,(a,m) in enumerate(pieces):
        for b,k in pieces[i+1:]:
            if abs(m.shape[0]-k.shape[0])>2 or abs(m.shape[1]-k.shape[1])>2:
                continue
            d=b[0].start-a[0].start,b[1].start-a[1].start
            row,column=round(d[0]/16),round(d[1]/32)
            if (row or column) and (row+column)%2==0 and abs(d[0]-16*row)<=2 and abs(d[1]-32*column)<=2:
                steps[16*row,32*column]+=1
    if not steps:
        return []
    high,wide=code.shape
    figure=np.zeros(code.shape,bool); figure[inside]=(cnt<1500)[inv]; figure&=solid      # neither the ground nor a rock or a tree
    best=None
    for (dy,dx),_ in steps.most_common(4):
        here=np.s_[max(0,-dy):high-max(0,dy),max(0,-dx):wide-max(0,dx)]
        there=np.s_[max(0,dy):high-max(0,-dy),max(0,dx):wide-max(0,-dx)]
        same=np.zeros_like(figure); same[here]=figure[here]&(code[here]==code[there])
        core=ndimage.binary_opening(same,np.ones((2,2)))
        lab,_=ndimage.label(ndimage.binary_dilation(core))
        for i in {int(k) for sl,m in pieces for k in np.unique(lab[sl][m])}-{0}:
            m=(lab==i)&same
            y,x=np.nonzero(m)
            if len(y)>=250 and all(16<=np.ptp(k)+1<=48 for k in (y,x)) and len(np.unique(code[y,x]))>=5 and (best is None or len(y)>len(best[0])) \
                    and not furniture(np.stack((code[y,x]>>16,code[y,x]>>8&255,code[y,x]&255),1)):
                best=y,x
    if best is None:
        return []
    y,x=best; look=code[y,x]
    found=[]
    for row in range(-(high//16),high//16+1):
        for column in range(-(wide//32)-1,wide//32+2):
            if (row+column)%2:
                continue
            v,u=y+16*row,x+32*column
            seen=(v>=0)&(v<high)&(u>=0)&(u<wide)
            if seen.sum()<.5*len(y):
                continue
            hit=np.zeros(len(y),bool); hit[seen]=code[v[seen],u[seen]]==look[seen]
            # A crown or somebody in front may hide a part of it.
            if hit.mean()<.5 or abs((v.min()+v.max())/2-own[0])<=14 and abs((u.min()+u.max())/2-own[1])<=14:
                continue
            place=np.s_[max(0,v.min()):min(high,v.max()+1),max(0,u.min()):min(wide,u.max()+1)]
            m=np.zeros(code.shape,bool); m[v[hit],u[hit]]=True
            found.append((place,m[place]))
    return found if len(found)>=2 else []


def huge_body(code,cnt,inv,inside,patch,obj,least=1200):
    """One creature so large that its own colors are no longer rare on the board, such as Gyarados."""
    wide=np.zeros(code.shape,bool); wide[inside]=cnt[inv]<1500
    # Highlighted tiles are floor, and ripples or grid lines touching the body are thinner than it is.
    wide=ndimage.binary_opening(wide&obj,np.ones((3,3)))
    lab,_=ndimage.label(wide)
    best=None
    for i,sl in enumerate(ndimage.find_objects(lab),1):
        m=(lab[sl]==i)&wide[sl]
        if m.sum()<least or (best and m.sum()<best[1].sum()):
            continue
        y,x=np.nonzero(m); tall,across=np.ptp(y)+1,np.ptp(x)+1
        dark=(patch[sl][m].astype(int)@(.299,.587,.114)<40).mean()
        if 44<=max(tall,across)<=110 and min(tall,across)>=36 and m.sum()>=.3*tall*across and dark>=.06:
            best=sl,m
    return best


def twins(image,m,others,colors):
    """The part of this large shape that is two large creatures of one kind, one in front of the other, or None."""
    from battle_roles import matches
    from precise_hit import gauges
    y,x=np.nonzero(m)
    if len(y)<1700 or max(np.ptp(y),np.ptp(x))<56:
        return None
    party=gauges(image)
    reds=[face for side,face,_ in party if side=="red"]
    same=next((a for i,a in enumerate(reds) for b in reds[i+1:] if matches(a,b)),None)
    if same is None or len(reds)<others-max(0,len(party)-len(reds)-1)+2:
        return None
    # A smaller one that touches them, or a bubble, must not change where their edges are: only the colors that make up most
    # of the shape count. A portrait is painted in other colors and does not help.
    theirs=np.zeros_like(m)
    _,where,count=np.unique(colors[y,x].astype(np.int32)@(65536,256,1),return_inverse=True,return_counts=True)
    theirs[y,x]=(count>=.04*len(y))[where]
    lab,_=ndimage.label(ndimage.binary_dilation(theirs,np.ones((3,3))))
    body=theirs&(lab==1+np.argmax(np.bincount(lab.ravel())[1:]))
    y,x=np.nonzero(body)
    return body if len(y)>=1100 and max(np.ptp(y),np.ptp(x))>=54 else None


def apart(m,x0,y0,ox,oy):
    """Cut the shape of two such creatures: [(mask, column, row)], the front one first. ox,oy is the middle of our own tile.

    Two Kangaskhans on neighboring tiles counted as one on 2026-12-31 from 12:44:01, on a tile between the two or beside them,
    and Roselia used most of nine turns for Leech Seed or nothing."""
    y,x=np.nonzero(m); wide,tall=np.ptp(x)+1,np.ptp(y)+1
    middle=(x.min()+x.max())/2
    row=round((y.max()+y0+4-oy)/16)           # the feet are a little above the middle of the tile
    fits=lambda c:min((k for k in range(-20,21) if (k-row)%2==0),key=lambda k:abs(k-c))
    if wide>1.15*tall:                        # side by side: the one that reaches lower stands in front
        side=-1 if y[x<middle].max()>y[x>middle].max() else 1
        column=fits((middle+x0+4-ox)/32+side/2)
        columns,rows=[column,column-side],[row,row-1]
    else:
        columns,rows=[fits((middle+x0+4-ox)/32)]*2,[row,row-2]
    centers=[(ox+32*c-x0,oy+16*r-22-y0) for c,r in zip(columns,rows)]
    near=np.argmin([(x-cx)**2+(y-cy)**2 for cx,cy in centers],axis=0)
    out=[]
    for i in (0,1):
        part=np.zeros_like(m); part[y[near==i],x[near==i]]=True
        out.append((part,columns[i],rows[i]))
    return out if all(part.sum()>=350 for part,_,_ in out) else []


def separate(parts,image,patch):
    """Cut shapes apart while fewer bodies are in sight than the party panel shows alive."""
    from precise_hit import gauges
    sides=[side for side,_,_ in gauges(image)]
    alive=sides.count("red")+max(0,sides.count("green")-1)
    size=lambda m:[int(np.ptp(k))+1 for k in np.nonzero(m)]
    fits=lambda m:m.sum()>=90 and 12<=min(size(m)) and max(size(m))<=36
    def colors(sl,m):
        # Health bars drawn under a battler have three.
        return (np.unique(patch[sl][m].reshape(-1,3),axis=0,return_counts=True)[1]>=5).sum()
    missing=alive-sum(fits(m) and colors(sl,m)>=4 for sl,m in parts)
    out=[]
    queue=list(parts)
    while queue:
        sl,m,*half=queue.pop(0)
        if missing>0 and m.sum()>=180 and max(size(m))>36 and not damage_number(patch[sl][m]):
            pair=cut_joined(m,missing>=2)
            if pair and missing>=2:
                # One of the two can be a pair itself.
                missing-=sum(map(fits,pair))
                queue=[(sl,part,"half") for part in pair]+queue
                continue
        out.append((sl,m,half[0] if half else None))
    return out


def black_lines(patch,seen):
    """Pure black that belongs to a sprite. The border around the board and the walls are pure black as well, but large.

    A Meditite's outline is pure black. On 2026-12-24 from 12:57 she was taken for a thing without one, and nobody attacked her."""
    lab,_=ndimage.label(seen&(patch.max(2)<1),np.ones((3,3)))
    size=np.bincount(lab.ravel()); size[0]=0
    return ((size>0)&(size<=200))[lab]


def outlined(patch,inside,lab,sl,m):
    """Share of near-black outline around a body, counted on the picture itself.

    Black is shared by every creature. With several on the board it is no longer a rare color, and the bodies lose
    their outlines: on 2026-12-22 at 21:57 a Krabby in plain view was dropped for four turns.
    """
    rows,cols=(slice(max(0,s.start-1),s.stop+1) for s in sl)
    body=np.zeros((rows.stop-rows.start,cols.stop-cols.start),bool)
    body[sl[0].start-rows.start:,sl[1].start-cols.start:][:m.shape[0],:m.shape[1]]=m
    ring=ndimage.binary_dilation(body,np.ones((3,3)))
    here=patch[rows,cols]
    ring=ring[:here.shape[0],:here.shape[1]]
    black=ring&(here.max(axis=2)<=32)&inside[rows,cols]
    return black.sum()/max(int(m.sum()),1)


CLAWS=(224<<16|248<<8|248,160<<16|176<<8|208,248<<16|216<<8|144,248<<16|120<<8|64)


def tile_lines(patch,rare,ox,oy,N):
    """The thin edges of painted tiles, whose color is as rare as a creature's.

    On 2026-12-23 at 06:37 such an edge ended on a Corphish two tiles away. Together they were too large for one
    creature, and Roselia looked for it for five seconds instead of attacking.
    """
    y,x=np.nonzero(rare)
    out=np.zeros_like(rare)
    if not len(y):
        return out
    dx,dy=x-N*32,y-40-1                       # from the top corner of the arena
    near=lambda f:(f+4)%64<=8
    edge=near(dx+2*dy)|near(dx-2*dy)
    code=(patch[y,x]*np.array((65536,256,1))).sum(axis=1)
    values,where,count=np.unique(code,return_inverse=True,return_counts=True)
    share=np.bincount(where,weights=edge)/count
    line=((count>=24)&(share>=.9))[where]
    out[y[line],x[line]]=True
    return out


PEBBLES=np.array([(120,80,40),(144,104,56),(96,56,24),(168,128,64),(144,112,48),(168,128,72),(184,152,88),(208,176,112)],dtype=float)


# The round holes in the ground of Gravel Mountain. They look the same under every paint.
HOLE=np.array([(104,112,72),(136,120,152),(208,168,120),(168,136,120),(64,48,8),(112,104,24),(0,24,48),(224,176,104)],dtype=float)


def hole(pixels):
    """Whether a shape is one of the holes in the ground, 174 pixels each.

    On 2026-12-31 at 12:47:20 one on a blue tile passed for a second Munchlax. With two for one opponent neither counted, and
    Roselia walked away from the real one beside her."""
    if not 100<=len(pixels)<=220:
        return False
    return bool((np.abs(pixels[:,None].astype(float)-HOLE[None]).max(axis=2)<=3).any(axis=1).mean()>=.75)


def pebbles(pixels):
    """Whether a small shape is one of the beach's brown pebbles: one or two of them, 75 to 129 pixels of these eight colors and no others.

    On 2026-12-29 at 01:26:31 one counted as the second opponent while the banner lay over a Staryu. So nobody seemed to be
    missing, the client didn't wait for the banner to go, and Roselia walked toward the pebble.
    At 10:12:27 it happened again: in evening light the lightest color stands out from the sand as well, and it was not listed."""
    from any_vision import MOVE,AIMC
    if len(pixels)>160:
        return False
    shades=np.concatenate([PEBBLES,PEBBLES*.62+MOVE,PEBBLES*.618+AIMC])
    return bool((np.abs(pixels[:,None].astype(float)-shades[None]).max(axis=2)<=3).any(axis=1).mean()>=.9)


def without_floor_mark(patch,sl,m):
    """The body without a mark in the ground that hangs below it.

    A sprite has a dark outline down to its feet, or at least a dark shade, and a ripple in the sand has neither. On 2026-12-23 at 06:00 one made a
    Staryu 15 pixels longer. Its feet then lay on our Roselia behind it, and it was not taken for an opponent.
    """
    rows=np.nonzero(m.any(axis=1))[0]
    if np.ptp(rows)<27:
        return m
    top,left=max(0,sl[0].start-1),max(0,sl[1].start-1)
    here=patch[top:sl[0].stop+1,left:sl[1].stop+1]
    near=np.zeros(here.shape[:2],bool)
    near[sl[0].start-top:,sl[1].start-left:][:m.shape[0],:m.shape[1]]=m
    near=ndimage.binary_dilation(near,np.ones((3,3)))
    line=((near&(here@np.array((.299,.587,.114))<56)).sum(axis=1)[sl[0].start-top:])[:m.shape[0]]
    dark=np.nonzero(line)[0]
    if not len(dark) or not 5<=rows[-1]-dark[-1]<=24 or np.ptp(rows[rows<=dark[-1]+1])<15:
        return m
    body=m.copy(); body[dark[-1]+1:]=False
    tail=np.sort(patch[sl][m&~body]@np.array((.299,.587,.114)))
    return body if body.sum()>=90 and tail[len(tail)//20]>=80 else m      # a Tentacool's arms have a brown outline


def pale_body(patch,m):
    """A creature whose outline is not near black: its rim is still clearly darker than the inside, all around.

    A Chansey's is reddish brown. In the 388 pictures of all fights looked through on 2026-12-24, bodies had .43 to .78 of the
    inner brightness at their rim; rocks, painted tiles and damage numbers .86 and more."""
    tall,wide=(int(np.ptp(k))+1 for k in np.nonzero(m))
    if m.sum()<205 or not (18<=wide<=46 and 14<=tall<=48) or m.sum()<.35*tall*wide:
        return False
    r,g,b=np.moveaxis(patch[m].astype(int),1,0)
    if ((g-r>=15)&(g-b>=15)).mean()>=.5:       # the trunk of a tree under its crown
        return False
    padded=np.pad(m,1); light=np.pad(patch.astype(float)@np.array((.299,.587,.114)),1)
    rim=padded&~ndimage.binary_erosion(padded); inner=ndimage.binary_erosion(padded,iterations=2)
    if inner.sum()<70:
        return False
    usual=np.median(light[inner])
    return bool(np.median(light[rim])<=.8*usual and (light[rim]<=.85*usual).mean()>=.6)


def one_place(code,inside,inv,cnt,limit):
    """Which colors are too common to be rare and still all in one place no larger than a creature.

    A Chansey is large and painted in few colors. On 2026-12-24 from 04:26 two of them had 170 to 210 pixels each, so she fell
    apart, and was not seen in 158 of 184 pictures. The ground and the trees show their colors all over the board."""
    out=np.zeros(len(cnt),bool)
    many=np.nonzero((cnt>=limit)&(cnt<900))[0]
    if len(many):
        ys,xs=np.nonzero(inside)
        rank=np.full(len(cnt),-1); rank[many]=np.arange(len(many))
        own=rank[inv]; keep=own>=0
        ys,xs,own=ys[keep],xs[keep],own[keep]
        order=np.argsort(own,kind="stable")
        for color,at in zip(many,np.split(order,np.cumsum(np.bincount(own,minlength=len(many)))[:-1])):
            y,x=ys[at],xs[at]
            near=(np.abs(y-np.median(y))<=24)&(np.abs(x-np.median(x))<=18)      # a painted tile is 64 wide
            out[color]=near.mean()>=.9
    return out


def without_scenery(patch,shape,least=200):
    """The shape without a stump or flower bed it touches, or None when nobody is left that has the size of a creature.

    On 2026-12-24 from 07:21:16 the tail of a Pachirisu beside Roselia touched a stump. Together they were too large to be
    one creature, and two turns passed without an attack though she stood in plain view.
    """
    from any_vision import scenery_mask,FOREST,MEADOW
    y,x=np.nonzero(shape)
    pixels=patch[y,x].astype(np.uint8)[None]
    fixed=np.zeros(shape.shape,bool)
    fixed[y,x]=(scenery_mask(pixels,FOREST)|scenery_mask(pixels,MEADOW))[0]
    lab,_=ndimage.label(ndimage.binary_opening(np.pad(fixed,1),np.ones((3,3)))[1:-1,1:-1])
    size=np.bincount(lab.ravel()); size[0]=0
    if size.max(initial=0)<least:
        return None
    # Its shadows and edges have other colors. They lie between its pieces and would still hang on the body.
    big=np.pad(np.isin(lab,np.flatnonzero(size>=least)),8)
    big=ndimage.binary_dilation(ndimage.binary_closing(big,np.ones((3,3)),iterations=5),np.ones((3,3)))[8:-8,8:-8]
    parts,_=ndimage.label(shape&~big,np.ones((3,3)))
    rest,someone=np.zeros_like(shape),False
    for i,place in enumerate(ndimage.find_objects(parts),1):
        body=(parts[place]==i)
        if body.sum()>=20 and fixed[place][body].mean()<=.4:      # not the leaves around the stump
            rest[place]|=body
            someone|=bool(body.sum()>=150 and all(12<=k<=48 for k in body.shape))
    return rest if someone else None


def beside_flowers(patch,sl,m):
    """The body alone where most of a shape is a flower bed or a stump. Otherwise the shape as it is.

    On 2026-12-28 from 23:33:48 a Chikorita stood right below a flower bed. Both together were still small enough for one
    creature, more than half of it had the colors of flowers, and it was left out. A turn and a Leech Life were lost."""
    from any_vision import scenery_mask,FOREST,MEADOW
    pixels=patch[sl][m].astype(np.uint8)[None]
    if len(pixels[0])<350 or (scenery_mask(pixels,FOREST)|scenery_mask(pixels,MEADOW)).mean()<=.4:
        return m
    rest=without_scenery(patch[sl],m,120)         # rain takes some of a bed's colors away
    if rest is None:
        return m
    parts,_=ndimage.label(rest,np.ones((3,3)))
    size=np.bincount(parts.ravel()); size[0]=0
    return parts==size.argmax()


LAST={}            # what the latest look found, for the log: bodies by size, how many are missing, and what the second search added


def look(w,image,player,limit=170):
    """Everybody in sight, with an Onix by its whole picture and none of its pieces."""
    found=look_around(w,image,player,limit)
    if (player["x"],player["y"])==(476,240):
        import onix
        giants=onix.foes(image)
        if giants:
            found=[q for q in found or () if not any(onix.part_of(one,q) for one in giants)]+giants
    return found


def look_around(w,image,player,limit=170):
    """Everybody in sight. While the health bars show somebody more, a second search looks for large and pale bodies as well.

    It only adds. With its rules in the first search 9 of 938 pictures lost an opponent beside a claw mark or on the shore."""
    known={}                                  # what does not depend on the rules is worked out once for both searches
    found=search(w,image,player,limit,known=known)
    if found is None:
        return None
    from precise_hit import gauges
    sides=[side for side,_,_ in gauges(image)]
    # Flowers of 185 to 199 pixels are among them, and Roselia is no larger.
    missing=sides.count("red")+max(0,sides.count("green")-1)-sum(q["n"]>=230 for q in found)
    LAST.clear(); LAST.update(bodies=[q["n"] for q in found],missing=max(0,missing))
    if missing<=0 or not sides.count("red"):
        return found
    apart=lambda q:all((q["du"],q["dv"])!=(t["du"],t["dv"]) and (abs(q["x"]-t["x"])>16 or abs(q["y"]-t["y"])>16) for t in found)
    more=[q for q in search(w,image,player,limit,True,known) or () if apart(q)]
    LAST.update(second=[q["n"] for q in more])
    return found+sorted(more,key=lambda q:-q["n"])[:missing]


def search(w,image,player,limit=170,wide=False,known=None):
    known={} if known is None else known
    # Bosses of the cave can be a little smaller than Gyarados. Elsewhere two creatures side by side come to 800 pixels.
    from see_through import underground
    cave=underground(image)
    def once(name,work):
        if name not in known:known[name]=work()
        return known[name]
    r=once("objects",lambda:w.objects(np.asarray(image)[...,:3],player))
    if r is None:return None
    ox,oy,obj,vis,bare=r;N=w.N;patch=w.patch.astype(np.int32)
    code=(patch[...,0]<<16)|(patch[...,1]<<8)|patch[...,2]
    inside=vis&~(patch.max(2)<1)
    vals,inv,cnt=once("colors",lambda:np.unique(code[inside],return_inverse=True,return_counts=True))
    rare=np.zeros(code.shape,bool);rare[inside]=(cnt<limit)[inv]
    from any_vision import other_ground
    if (ground:=once("ground",lambda:other_ground(w.patch,w.floor))) is not None:
        rare&=~ground                      # few tiles of the second kind are painted, so their paint is a rare color
    if wide:rare[inside]|=one_place(code,inside,inv,cnt,limit)[inv]
    ice=once("ice",lambda:crystals(w.patch));rare&=~ice
    pu,pv=w.tile(player['x']+4,player['y']+16,ox,oy)
    py,px=int(player['y'])-oy+40,int(player['x'])-ox+N*32;rare[max(0,py-22):py+14,max(0,px-18):px+17]=False      # Roselia herself
    out=[]
    from precise_hit import REEF_WATERS
    rare&=~not_a_creature(w.patch,rare,image.info.get("hud",{}).get("map") in REEF_WATERS)
    rare&=~tile_lines(patch,rare,ox,oy,N)
    number=once("number",lambda:number_pixels(w.patch));rare&=~number
    from see_through import stone_pixels
    y,x=once("stone",lambda:stone_pixels(image));y,x=y-oy+40,x-ox+N*32
    here=(y>=0)&(y<rare.shape[0])&(x>=0)&(x<rare.shape[1]);rare[y[here],x[here]]=False
    # Neither a rock nor a tree is part of a giant. On 2026-12-23 a Scyther in front of a rock and three opponents beside
    # a tree were each taken for one large creature, and aimed at a tile where nobody stood.
    solid=obj&~ice;solid[y[here],x[here]]=False
    from see_through import tree_pixels
    y,x=once("tree",lambda:tree_pixels(image));y,x=y-oy+40,x-ox+N*32
    here=(y>=0)&(y<rare.shape[0])&(x>=0)&(x<rare.shape[1]);solid[y[here],x[here]]=False
    wood=np.zeros_like(rare);wood[y[here],x[here]]=True
    lab,n=ndimage.label(ndimage.binary_dilation(rare,iterations=1))
    for i,sl in enumerate(ndimage.find_objects(lab),1):
        # White claws around a battler with a lasting effect tie it to its neighbor. The shape is then too large to be
        # one creature, and both were lost (2026-12-23 04:22, for 5 of 9 pictures).
        if max(sl[0].stop-sl[0].start,sl[1].stop-sl[1].start)>50:
            here=(lab[sl]==i)&rare[sl]
            claws=[here&(code[sl]==c) for c in CLAWS]
            if claws[0].sum()>=60 and claws[1].sum()>=20:
                rare[sl]&=~np.any(claws,axis=0)
            if (rest:=without_scenery(patch[sl],(lab[sl]==i)&rare[sl])) is not None:
                rare[sl]&=~((lab[sl]==i)&~rest)
            # The foot of a tree reached a Chansey beside it on 2026-12-31 from 04:11:33. Together they were 58 wide, and in
            # three of the partner's turns she was looked for behind other trees.
            if wide:rare[sl]&=~((lab[sl]==i)&wood[sl])
            # The tufts of a shaded grass tile tie bodies together as well: Roselia and a Chansey on 2026-12-24 from 04:28:35.
            # They are thin and full of holes, a body is solid.
            shade=patch[sl]; grass=shade[...,1]-shade[...,0]>=15
            here=np.pad(here&rare[sl],1); core=ndimage.binary_opening(here,np.ones((3,3)))
            solid_parts=here&ndimage.binary_dilation(core,np.ones((3,3)))
            some,k=ndimage.label(solid_parts,np.ones((3,3)))
            sizes=[(int((some[p]==j).sum()),max(q.stop-q.start for q in p)) for j,p in enumerate(ndimage.find_objects(some),1)]
            if wide and any(n>=240 for n,_ in sizes) and all(long<=50 for _,long in sizes) and (loose:=(here&~solid_parts)[1:-1,1:-1]).sum()>=60 and grass[loose].mean()>=.7:
                rare[sl]&=~(loose&grass)
    lab,n=ndimage.label(ndimage.binary_dilation(rare,iterations=1))
    veiled=under_bubble(w.patch,rare,lab)       # takes their pieces out of rare
    parts=[(sl,m) for i,sl in enumerate(ndimage.find_objects(lab),1) if (m:=(lab[sl]==i)&rare[sl]).sum()>=45]
    parts=separate(parts,image,w.patch)+veiled
    huge=once("huge",lambda:huge_body(code,cnt,inv,inside,w.patch,solid,800 if cave else 1200))
    # Rocks and trees are only known, and left out, while the camera rests on a tile.
    off=((480-ox)/64+(256-oy)/32-.5)%1,((ox-480)/64+(256-oy)/32-.5)%1
    together=once("crowd",lambda:crowd(code,cnt,inv,inside,w.patch,solid,image)) if all(min(k,1-k)<=.1 for k in off) else []
    if huge:
        (rows,cols),_=huge
        within=lambda sl:(rows.start-3<=(sl[0].start+sl[0].stop)/2<=rows.stop+3 and cols.start-3<=(sl[1].start+sl[1].stop)/2<=cols.stop+3)
        parts=[part for part in parts if not within(part[0])]+[(*huge,"large")]
    if together:
        spot=lambda sl,m:tuple(k.mean()+s.start for k,s in zip(np.nonzero(m),sl))
        size=lambda m:max(int(np.ptp(k))+1 for k in np.nonzero(m))
        whole=[spot(sl,m) for sl,m,_ in parts if m.sum()>=170 and size(m)<=48]
        for sl,m in together:
            y,x=np.nonzero(m)
            y0,y1,x0,x1=y.min()+sl[0].start,y.max()+sl[0].start,x.min()+sl[1].start,x.max()+sl[1].start
            if any(y0<=p<=y1 and x0<=q<=x1 for p,q in whole):
                continue                      # this one is known already
            parts=[part for part in parts if not (y0-2<=(at:=spot(*part[:2]))[0]<=y1+2 and x0-2<=at[1]<=x1+2)]+[(sl,m,"crowd")]
    if alike:=repeated(code,cnt,inv,inside,parts,(py,px),solid):
        whole=np.zeros(code.shape,bool)
        for sl,m in alike:
            whole[sl]|=ndimage.binary_dilation(np.pad(m,2),iterations=2)[2:-2,2:-2]
        # Their pieces, and the large shape one of them made together with a tree or a neighbor.
        parts=[part for part in parts if whole[part[0]][part[1]].mean()<(.35 if part[2]=="large" else .5)]
        parts+=[(sl,m,"crowd") for sl,m in alike]
    drawn=inside|black_lines(w.patch,vis)
    giants=[part for part in parts if part[2]=="large"]
    # The one of ours whose turn it is stands in the middle, and Parasect is not cut out as well as Roselia.
    middle=lambda sl:abs((sl[0].start+sl[0].stop)/2-py)<=14 and abs((sl[1].start+sl[1].stop)/2-px)<=14
    others=sum(m.sum()>=170 and not middle(sl) and not hole(w.patch[sl][m]) for sl,m,kind in parts if kind!="large")
    if giants and (both:=twins(image,giants[0][1],others,w.patch[giants[0][0]])) is not None:
        from collections import Counter
        from precise_hit import grid_origin
        sl,m=giants[0][0],both; gx,gy=grid_origin(player)
        if pair:=apart(m,sl[1].start-N*32+ox,sl[0].start-40+oy,gx,gy):
            parts=[part for part in parts if part[2]!="large"]
            for one,column,row in pair:
                y,x=np.nonzero(one)
                sig=[c for c,_ in Counter(tuple(int(z) for z in c) for c in w.patch[sl][one]).most_common(8)]
                out.append(dict(sig=sig,du=(row+column)//2,dv=(row-column)//2,x=gx-4+32*column,y=gy-15+16*row,n=int(one.sum()),
                                size=(int(np.ptp(x)),int(np.ptp(y))),large=True,twin=True))
    for sl,m,kind in parts:
        m=m if kind else without_floor_mark(w.patch,sl,m)
        if kind in (None,"half"):m=beside_flowers(w.patch,sl,m)
        y,x=np.nonzero(m);cx,cy=(x.min()+x.max())/2+sl[1].start-N*32+ox,(y.max())+sl[0].start-40+oy-8      # feet: near the bottom
        if kind!="large" and (x.max()-x.min()>48 or y.max()-y.min()>48):
            if DEBUG:print("big",cx,cy,x.max()-x.min(),y.max()-y.min(),m.sum())
            continue      # too big for a wild Pokemon here
        if y.max()-y.min()<7:continue      # a flat sliver: the foot of a tree, an edge (a head peeking over a tree is 9 tall: a Sentret was missed at <10)
        if pebbles(w.patch[sl][m]) or hole(w.patch[sl][m]):continue
        from any_vision import scenery_mask,FOREST,MEADOW
        px_=w.patch[sl][m].astype(np.uint8)[None]
        reef=image.info.get("hud",{}).get("map") in REEF_WATERS
        sc=reef_rock(px_[0]) if reef else max(scenery_mask(px_,FOREST).mean(),scenery_mask(px_,MEADOW).mean())
        if sc>.5:continue      # flowers, stumps, mushrooms: colours of the fixed scenery
        c_=w.patch[sl][m].astype(int);# Outlines can be dark blue or dark red. Judge how dark they look, not one channel.
        dark=((c_.max(1)<(132 if reef else 100))|(c_@(.299,.587,.114)<(74 if reef else 56))).mean()
        dark=max(dark,outlined(w.patch,drawn,lab,sl,m));doubt=False
        if DEBUG:print("blob",int(cx),int(cy),"dark",round(dark,3))
        # The tips that stick out from under a bubble show little outline: a Wingull's had .07 on 2026-12-23 at 16:11:39.
        if dark<(.05 if reef or kind=="veiled" else .08):
            if not wide or kind not in (None,"crowd") or not pale_body(w.patch[sl],m):continue
            doubt=True      # a Chinchou that lights up has .07, and no flowers grow in the reef. Pokemon sprites have a dark outline; flowers and petals hardly any
        u,v=w.tile(cx+4,cy+14-6,ox,oy)
        from any_vision import feet_covered,tile_with_hidden_feet
        if kind=="veiled" or kind!="large" and feet_covered(w.patch,sl,m):
            from precise_hit import grid_origin
            u,v=tile_with_hidden_feet(cx,cy+8,*grid_origin(player));u+=round(pu);v+=round(pv)
        from collections import Counter
        sig=[c for c,_ in Counter(tuple(int(z) for z in c) for c in w.patch[sl][m]).most_common(8)]
        out.append(dict(sig=sig,du=round(u)-round(pu),dv=round(v)-round(pv),x=round(cx),y=round(cy),n=int(m.sum()),size=(int(x.max()-x.min()),int(y.max()-y.min())),**({kind:True} if kind else {}),**({"pale":True} if doubt else {})))
    if image.info.get("hud",{}).get("map")=="Blue Nest Pass":
        for bird in _pass_bodies(w,image,vis,ox,oy,pu,pv):
            if separate_perched_bird(image,out,bird):
                continue
            matches=[q for q in out if abs(q["x"]-bird["x"])<=12 and abs(q["y"]-bird["y"])<=12]
            if len(matches)==1:
                # The complete silhouette gives a better foot position.
                # Except for the calibrated hover correction below, require agreement.
                q=matches[0]
                if (q["du"],q["dv"])==(bird["du"],bird["dv"]):
                    q["pass_species"]=bird["pass_species"]
                elif (bird["pass_species"]=="hoothoot" and bird["n"]>=65 and
                      (q["du"]+1,q["dv"]+1)==(bird["du"],bird["dv"])
                      and abs(q["x"]-bird["x"])<=5 and 4<=bird["y"]-q["y"]<=11
                      and not any((t["du"],t["dv"])==(bird["du"],bird["dv"]) for t in out)):
                    # Correct exactly one vertical rounding boundary, only
                    # when both independent masks identify this same body.
                    q.update(bird)
            elif not matches and not any((q["du"],q["dv"])==(bird["du"],bird["dv"]) for q in out):
                out.append(bird)
    return one_per_tile(settle_tiles(out,player))
