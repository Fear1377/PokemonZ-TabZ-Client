"""Wild Pokemon are about the only things that move on the map: find them by comparing two frames.
The view scrolls while Roselia walks, so the frames are lined up first (phase correlation), then the leftover changes are the movers."""
import numpy as np
import fieldfoes      # puts the bundled scipy on the path
from scipy import ndimage
Y0,Y1,X1=22,448,829
def _g(im): return np.asarray(im)[Y0:Y1,:X1,:3].astype(np.float32)
def shift(a,b):
    """(dy,dx) that moves frame b onto frame a."""
    ga,gb=a[::2,::2].mean(2),b[::2,::2].mean(2); ga-=ga.mean(); gb-=gb.mean()      # half size: four times faster, 2 px steps are plenty
    F=np.fft.rfft2(ga)*np.conj(np.fft.rfft2(gb)); F/=np.abs(F)+1e-6
    c=np.fft.irfft2(F,ga.shape); dy,dx=np.unravel_index(np.argmax(c),c.shape)
    if dy>c.shape[0]//2: dy-=c.shape[0]
    if dx>c.shape[1]//2: dx-=c.shape[1]
    dy,dx=int(dy)*2,int(dx)*2; h,w=ga.shape[0]*2,ga.shape[1]*2
    def cost(y,x):
        A=a[60+max(0,y):h-60+min(0,y),90+max(0,x):w-90+min(0,x)]; Bq=b[60+max(0,-y):h-60+min(0,-y),90+max(0,-x):w-90+min(0,-x)]
        n=min(len(A),len(Bq)); m=min(A.shape[1],Bq.shape[1]); return np.abs(A[:n,:m]-Bq[:n,:m]).mean()
    return min(((y,x) for y in (dy-1,dy,dy+1) for x in (dx-1,dx,dx+1)),key=lambda q:cost(*q))      # the last pixel at full size
def movers(im_a,im_b):
    """[(x,y,pixels)] feet of things that moved, in frame b's screen coordinates."""
    a,b=_g(im_a),_g(im_b); dy,dx=shift(a,b)
    if abs(dy)>60 or abs(dx)>90: return []
    h,w=b.shape[:2]; bb=np.zeros_like(b); m=np.zeros((h,w),bool)
    ys,yd=(slice(max(0,dy),h+min(0,dy)),slice(max(0,-dy),h+min(0,-dy)))
    xs,xd=(slice(max(0,dx),w+min(0,dx)),slice(max(0,-dx),w+min(0,-dx)))
    # b shifted by (dy,dx) lines up with a: compare a[y] with b[y-dy]
    d=np.zeros((h,w),bool)
    d[ys,xs]=np.abs(a[ys,xs]-b[yd,xd]).sum(2)>70
    d=ndimage.binary_opening(d,iterations=1)
    d[224-Y0:262-Y0,464:497]=False      # Roselia herself
    d[224-Y0-dy:262-Y0-dy,464-dx:497-dx]=False if 0<=224-Y0-dy<h else d[0:0,0:0]
    lab,n=ndimage.label(ndimage.binary_dilation(d,iterations=3)); out=[]
    for j,sl in enumerate(ndimage.find_objects(lab),1):
        px=int(d[sl].sum()); hh,ww=sl[0].stop-sl[0].start,sl[1].stop-sl[1].start
        if px<40 or hh>80 or ww>80: continue
        # the change shows where the sprite is in a (old place) and where it was in b; report in b coordinates
        out.append(((sl[1].start+sl[1].stop)/2-dx,sl[0].stop-3+Y0-dy,px))
    return out
if __name__=='__main__':
    import tabs_io,time
    for k in range(int(__import__('sys').argv[1]) if __import__('sys').argv[1:] else 5):
        a=tabs_io.snap(); time.sleep(.35); b=tabs_io.snap(); t=time.time()
        print(k,shift(_g(a),_g(b)),movers(a,b),'%.2fs'%(time.time()-t))
