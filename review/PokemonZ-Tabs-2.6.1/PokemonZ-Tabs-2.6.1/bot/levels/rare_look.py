"""Sprites on any arena: pixels whose exact colour is rare in the arena. Floor, overlays, grass, trees and stumps repeat
their colours hundreds of times; a Pokemon's colours appear only a few dozen times each."""
import numpy as np
DEBUG=False
from scipy import ndimage
def look(w,image,player,limit=170):
    a=np.asarray(image)[...,:3];r=w.objects(a,player)
    if r is None:return None
    ox,oy,obj,vis,bare=r;N=w.N;patch=w.patch.astype(np.int32)
    code=(patch[...,0]<<16)|(patch[...,1]<<8)|patch[...,2]
    inside=vis&~(patch.max(2)<1)
    vals,inv,cnt=np.unique(code[inside],return_inverse=True,return_counts=True)
    rare=np.zeros(code.shape,bool);rare[inside]=cnt[inv]<limit
    pu,pv=w.tile(player['x']+4,player['y']+16,ox,oy)
    py,px=int(player['y'])-oy+40,int(player['x'])-ox+N*32;rare[max(0,py-22):py+14,max(0,px-18):px+17]=False      # Roselia herself
    out=[]
    lab,n=ndimage.label(ndimage.binary_dilation(rare,iterations=1))
    for i,sl in enumerate(ndimage.find_objects(lab),1):
        m=(lab[sl]==i)&rare[sl]
        if m.sum()<45:continue
        y,x=np.nonzero(m);cx,cy=(x.min()+x.max())/2+sl[1].start-N*32+ox,(y.max())+sl[0].start-40+oy-8      # feet: near the bottom
        if x.max()-x.min()>48 or y.max()-y.min()>48:
            if DEBUG:print("big",cx,cy,x.max()-x.min(),y.max()-y.min(),m.sum())
            continue      # too big for a wild Pokemon here
        if y.max()-y.min()<7:continue      # a flat sliver: the foot of a tree, an edge (a head peeking over a tree is 9 tall: a Sentret was missed at <10)
        from any_vision import scenery_mask,FOREST,MEADOW
        px_=w.patch[sl][m].astype(np.uint8)[None]
        sc=max(scenery_mask(px_,FOREST).mean(),scenery_mask(px_,MEADOW).mean())
        if sc>.5:continue      # flowers, stumps, mushrooms: colours of the fixed scenery
        c_=w.patch[sl][m].astype(int);dark=(c_.max(1)<100).mean()
        if DEBUG:print("blob",int(cx),int(cy),"dark",round(dark,3))
        if dark<.08:continue      # Pokemon sprites have a dark outline; flowers and petals hardly any
        u,v=w.tile(cx+4,cy+14-6,ox,oy)
        from collections import Counter
        sig=[c for c,_ in Counter(tuple(int(z) for z in c) for c in w.patch[sl][m]).most_common(8)]
        out.append(dict(sig=sig,du=round(u)-round(pu),dv=round(v)-round(pv),x=round(cx),y=round(cy),n=int(m.sum()),size=(int(x.max()-x.min()),int(y.max()-y.min()))))
    return out
