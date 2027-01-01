"""Walks Roselia around the open world and draws a map of it on the way.

Tiles are (r,u): one step Right is r+1 (32,16 px on screen), one step Up is u+1 (32,-16 px). The map picture and the
tiles known to be free or blocked are kept in atlas/, so later walks can plan around obstacles and wild Pokemon."""
import sys,os,time,warnings
warnings.simplefilter('ignore')
import sys,os,time,json,heapq,random
from pathlib import Path
B=Path(__file__).resolve().parent; sys.path[:0]=[str(B),str(B.parent/'levels')]
import numpy as np
from PIL import Image,ImageDraw,ImageFont
Image.MAX_IMAGE_PIXELS=None      # the walking map is one big picture
import play,fast_io,tabs_io
from navigation import astar, distance, risk_map
A=B/'atlas'; A.mkdir(exist_ok=True)
STEP=dict(Right=(1,0),Left=(-1,0),Up=(0,1),Down=(0,-1))
px=lambda r,u:(32*(r+u),16*(r-u))
VIEW=(60,24,825,318)      # part of the picture that is only map
def nav_day(frame):
    # The live field has no red/blue combat overlays. Retain the original
    # weather correction, but skip the extra full-frame attack-color pass.
    hud=frame.info.get('hud',{})
    if not hud.get('log') and hud.get('map') in ('Tiny Pueblo','Mellow Meadow','Bug Bite Forest','Blue Nest Pass','Karp Kove'):
        from lighting import daylight
        return daylight(frame)
    return fast_io._daylight(frame)
class Battle(Exception): pass
class Nav:
    def __init__(s,name='main',persist=True):
        s.name=name; s.f=A/(name+'.json'); s.im=A/(name+'.png'); s.free=set(); s.wall={}; s.pos=(0,0); s.marks={}; s.labels={}
        if s.f.exists():
            d=json.loads(s.f.read_text()); s.free={tuple(q) for q in d['free']}; s.wall={(tuple(a),k):n for a,k,n in d['wall']}; s.pos=tuple(d['pos']); s.org=d['org']; s.marks=d['marks']; s.labels={tuple(a):b for a,b in d['labels']}
            s.canvas=np.asarray(Image.open(s.im).convert('RGB')).copy()
        else: s.org=[2000,2000]; s.canvas=np.zeros((4000,4000,3),np.uint8)
        s.frame=None
        s.edge_cooldown = {}
        s.recent_edges = {}
        s.verified_frames = 0
        s.terrain = {}
        if persist:
            import atexit
            atexit.register(lambda: s.save(now=True))
    def save(s,now=False):
        """Writes the map. The big picture is written at most once a minute, in the background, so walking never waits for it."""
        import threading
        if not now and time.monotonic()-getattr(s,'_saved',-1e9)<60: return
        s._saved=time.monotonic(); w=getattr(s,'_writer',None)
        if w and w.is_alive():
            if not now: return
            w.join()
        snap=(dict(free=sorted(s.free),wall=[[a,k,n] for (a,k),n in s.wall.items()],pos=s.pos,org=s.org,marks=s.marks,labels=[[a,b] for a,b in s.labels.items()]),s.canvas.copy())
        s._writer=threading.Thread(target=s._write,args=snap,daemon=False); s._writer.start()
        if now: s._writer.join()
    def _write(s,meta,canvas):
        import os
        a,b=s.f.with_suffix('.j~'),s.im.with_suffix('.p~')
        a.write_text(json.dumps(meta)); Image.fromarray(canvas).save(b,'PNG',compress_level=1)
        for x,y in ((a,s.f),(b,s.im)):     # never leaves half a file behind
            for _ in range(20):
                try: os.replace(x,y); break
                except PermissionError: time.sleep(.2)
    def _old_save(s):
        import os
        a,b=s.f.with_suffix('.j~'),s.im.with_suffix('.p~')
        a.write_text(json.dumps(dict(free=sorted(s.free),wall=[[a,k,n] for (a,k),n in s.wall.items()],pos=s.pos,org=s.org,marks=s.marks,labels=[[a,b] for a,b in s.labels.items()]))); Image.fromarray(s.canvas).save(b,'PNG',compress_level=1)
        for x,y in ((a,s.f),(b,s.im)):     # never leaves half a file behind
            for _ in range(20):
                try: os.replace(x,y); break
                except PermissionError: time.sleep(.2)
    def look(s):
        im=fast_io.snap()
        if play.roster(im): raise Battle()
        return im
    def rawlook(s):
        im=tabs_io.snap()
        if play.roster(im): raise Battle()
        return im
    @staticmethod
    def hold(n): return .13+(.5 if os.environ.get('PZ_CLIENT')=='tabs' else .17)*(n-1)
    # The first key press after a fight moves nobody, whatever the map and also ten seconds later. From 2026-12-22 to 26 a walk of
    # one tile right after a fight stayed where it was 179 of 183 times, and longer ones came out one tile short.
    first_press_lost=False
    @staticmethod
    def move_tiles(key, tiles, careful=False):
        """Press an arrow key once for each tile, and once more for the first walk after a fight.

        careful: one tile too many would do harm here, so the press is not repeated."""
        lost,Nav.first_press_lost=Nav.first_press_lost,False
        if lost and not careful:
            if tiles<5:
                tiles+=1
            else:
                Nav.move_tiles(key,1)
                time.sleep(.075)
        if os.environ.get("PZ_CLIENT") != "tabs":
            fast_io.move(key, Nav.hold(tiles))
            return
        if tabs_io.try_move_tiles(key,tiles):
            return
        # Separate presses avoid the OS repeat burst during long field holds.
        for index in range(tiles):
            if index:
                time.sleep(.075)
            fast_io.move(key, .13)
    @staticmethod
    def gray(im): return np.asarray(im.convert('L'))
    def shift(s,a,b,near,span=2):
        """Tiles moved between two pictures, found by comparing them; (tiles, agreement)."""
        x0,y0,x1,y1=VIEW; a=s.gray(a)[y0:y1,x0:x1].astype(np.int16); b=s.gray(b)[y0:y1,x0:x1].astype(np.int16); best=(-1,None)
        h,w=a.shape
        # Saliency depends on the images, not the offset. Computing this once
        # matters most during the 23 x 23 search after a delayed camera pan.
        mid2=int(np.median(a)*2)
        sal_a=np.abs(2*a-mid2)>28
        sal_b=np.abs(2*b-mid2)>28
        runner_up=-1.
        s._strong_shift=False
        def agreement(dx,dy,stride=1):
            old=np.s_[max(0,dy):h+min(0,dy):stride,max(0,dx):w+min(0,dx):stride]
            new=np.s_[max(0,-dy):h+min(0,-dy):stride,max(0,-dx):w+min(0,-dx):stride]
            mask=sal_a[old]|sal_b[new]
            count=np.count_nonzero(mask)
            return np.count_nonzero(mask & (np.abs(a[old]-b[new])<10))/count if count*stride*stride>400 else 0
        # Camera smoothing can leave the scenery a few pixels away from an
        # exact isometric translation. Search along the requested axis only.
        walking=(getattr(s,'scene',None)=='Bug Bite Forest' and isinstance(near,(list,tuple))
                 and len(near)<=8 and near and near[0]==(0,0))
        s._forest_texture=bool(walking and np.count_nonzero(sal_a)>5000)
        s._scroll_pixels=0
        for dr,du in near:
            dx,dy=px(dr,du)
            if abs(dx)>w-150 or abs(dy)>h-90: continue
            tex=agreement(dx,dy)
            if walking and (dr or du) and tex < .85 and best[0] < .85:
                sx,sy=(1 if dx>0 else -1),(1 if dy>0 else -1)
                # A sparse ranking selects one offset for full verification.
                # A partial pan never rounds up to the adjacent tile.
                rank,vx,vy=max((agreement(dx+2*j*sx,dy+j*sy,5),dx+2*j*sx,dy+j*sy)
                               for j in (-2,-1,1,2))
                if rank>=.75:
                    tex=max(tex,agreement(vx,vy))
            if tex>best[0]:
                runner_up=best[0]
                best=(tex,(dr,du))
            else:
                runner_up=max(runner_up,tex)
        # Never fast-accept a flat or repetitive grass patch. A unique match
        # needs substantial terrain detail in both halves of the old view.
        s._strong_shift=(best[0]>=.94 and best[0]-runner_up>=.12 and
                         min(np.count_nonzero(sal_a[:,:w//2]),np.count_nonzero(sal_a[:,w//2:]))>=2500)
        if (s._forest_texture and len(near)==4 and best[0]<.85 and
                min(np.count_nonzero(sal_a[:,:w//2]),np.count_nonzero(sal_a[:,w//2:]))>=2500):
            # A single forest step may animate for over a second. Look for
            # actual intermediate camera translation along this one axis.
            # This is motion evidence only, never a new tile or a map fix.
            dx,dy=px(*near[1])
            sx,sy=(1 if dx>0 else -1),(1 if dy>0 else -1)
            offsets=[(agreement(sx*x,sy*y,8),x,y) for x in range(1,32)
                     for y in range(x//2,(x+1)//2+1)]
            rank,x,y=max(offsets)
            other=max(q for q,i,j in offsets if abs(i-x)>=4)
            if rank>.87 and rank-other>.12 and agreement(sx*x,sy*y)>.92:
                s._scroll_pixels=x
        return best[1],best[0]
    def paint(s,im):
        x0,y0,x1,y1=VIEW; cx,cy=px(*s.pos); ox,oy=s.org[0]+cx-480,s.org[1]+cy-256
        H,W=s.canvas.shape[:2]
        if ox+x0<0 or oy+y0<0 or ox+x1>W or oy+y1>H:
            p=2000; s.canvas=np.pad(s.canvas,((p,p),(p,p),(0,0))); s.org=[s.org[0]+p,s.org[1]+p]; return s.paint(im)
        a=np.asarray(im)[y0:y1,x0:x1]; t=s.canvas[oy+y0:oy+y1,ox+x0:ox+x1]; new=(t.sum(2)==0); t[new]=a[new]
    @staticmethod
    def detail(g,seen):
        """Local contrast: what stays the same in morning, evening and night light."""
        import sys; sys.path.append(str(B.parent/"guide-deps")); from scipy.ndimage import uniform_filter as uf
        w=uf(seen.astype(np.float32),21); return np.where(seen,g-uf(np.where(seen,g,0).astype(np.float32),21)/np.maximum(w,.01),0)
    def field_picture(s,frame):
        x0,y0,x1,y1=VIEW
        pixels=np.asarray(frame.convert('L'),dtype=np.float32)[y0:y1,x0:x1]
        mask=np.ones(pixels.shape,dtype=bool)
        detail=s.detail(pixels,mask)
        mask[180:230,390:450]=False
        return detail,mask
    def onscreen(s):
        return s.field_picture(s.rawlook())
    def locate(s,span=14,pic=None):
        """Find the current tile by comparing the screen with the map: [(agreement, tile)]."""
        n,m=pic or s.onscreen(); x0,y0,x1,y1=VIEW; h,w=n.shape; best=[]
        cx,cy=px(*s.pos); k=32*2*span+40; X0=max(0,s.org[0]+cx-480+x0-k); Y0=max(0,s.org[1]+cy-256+y0-k//2); c=s.canvas[Y0:Y0+h+k,X0:X0+w+2*k]
        seen=(c[:,:,0]|c[:,:,1]|c[:,:,2])!=0
        g=s.detail(np.einsum("ijk,k->ij",c,np.array([.299,.587,.114],np.float32)),seen)
        # Keep the original full-resolution masked correlation. Each patch
        # shares its squared norms rather than rebuilding three images per tile.
        reference_sq=g*g
        observed_sq=n*n
        for r in range(s.pos[0]-span,s.pos[0]+span+1):
            for u in range(s.pos[1]-span,s.pos[1]+span+1):
                cx,cy=px(r,u); X,Y=s.org[0]+cx-480+x0-X0,s.org[1]+cy-256+y0-Y0
                if X<0 or Y<0: continue
                a,q=g[Y:Y+h,X:X+w],seen[Y:Y+h,X:X+w]
                if a.shape!=n.shape: continue
                q=q&m
                if np.count_nonzero(q)<q.size*.15: continue
                numerator=np.einsum('ij,ij,ij->',a,n,q)
                left=np.einsum('ij,ij->',reference_sq[Y:Y+h,X:X+w],q)
                right=np.einsum('ij,ij->',observed_sq,q)
                best.append((float(numerator/np.sqrt(left*right+1)),(r,u)))
        best.sort(reverse=True); return best[:3]

    def town_match(s,pic):
        """Shortlist common town landings before an expensive atlas-wide search."""
        if s.name!="main" or getattr(s,"scene",None) not in (None,"Tiny Pueblo"):
            return []
        old=s.pos
        candidates=[]
        try:
            for tile in ((3,-2),(0,0),(0,-1),(3,2),(15,-1),(-5,1)):
                s.pos=tile
                candidates.extend(s.locate(0,pic))
            candidates.sort(reverse=True)
            if not candidates or candidates[0][0]<.83:
                return []
            # Include immediate neighbors and require an isolated match. This
            # cannot lock onto a map marker based on its coordinate alone.
            s.pos=candidates[0][1]
            candidates.extend(s.locate(1,pic))
            scores={}
            for score,tile in candidates:
                scores[tile]=max(scores.get(tile,-1),score)
            result=sorted(((value,tile) for tile,value in scores.items()),reverse=True)
            if len(result)>=2 and result[0][1]==s.pos and result[0][0]-result[1][0]>=.12:
                return result[:3]
            return []
        finally:
            s.pos=old

    def survey_match(s,pic):
        """Use sparse terrain differences to shortlist surveyed tiles only.

        Ranking never commits a position. Require a full-resolution local match
        and an isolated runner-up, or defer to the original global search.
        """
        if s.name!="main" or not s.free:
            return []
        field,mask=pic
        # Samples avoid the camera anchor. Differences suppress day/night
        # brightness shifts and keep the lookup below a full-map FFT.
        y,x=np.mgrid[11:281:21,13:743:29].reshape(2,-1)
        keep=mask[y,x]&mask[y,x+6]
        y,x=y[keep],x[keep]
        observed=field[y,x]-field[y,x+6]
        if np.count_nonzero(np.abs(observed)>5)<15:
            return []
        tiles=np.array(sorted(s.free|s.labels.keys()),dtype=np.int32)
        r,u=tiles.T
        left=s.org[0]-480+VIEW[0]+32*(r+u)
        top=s.org[1]-256+VIEW[1]+16*(r-u)
        h,w=s.canvas.shape[:2]
        legal=(left>=0)&(top>=0)&(left+VIEW[2]-VIEW[0]<=w)&(top+VIEW[3]-VIEW[1]<=h)
        if np.count_nonzero(legal)<2:
            return []
        tiles=tiles[legal]
        xx=left[legal,None]+x.astype(np.int32)
        yy=top[legal,None]+y.astype(np.int32)
        # The green channel is a cheap ranking signal, especially for leaves
        # and grass. Full-resolution confirmation still uses all three channels.
        before=s.canvas[yy,xx,1]
        after=s.canvas[yy,xx+6,1]
        seen=(before!=0)&(after!=0)
        edges=np.subtract(before,after,dtype=np.float32)
        edges[~seen]=0
        norm=np.einsum("ij,ij->i",edges,edges)*np.einsum("ij,j->i",seen,observed*observed)
        scores=np.einsum("ij,j->i",edges,observed)/np.sqrt(norm+1)
        scores[np.count_nonzero(seen,axis=1)<len(x)*.55]=-1
        first,second=np.argsort(scores)[-2:][::-1]
        if scores[first]<.68 or scores[first]-scores[second]<.12:
            return []
        winner=tuple(map(int,tiles[first]))
        old=s.pos
        try:
            s.pos=winner
            hits=s.locate(1,pic)
        finally:
            s.pos=old
        if (len(hits)>=2 and hits[0][1]==winner and hits[0][0]>=.81
                and hits[0][0]-hits[1][0]>=.12):
            return hits
        return []

    def find(s,pic=None):
        """Search the whole map for the place on the screen."""
        pic=s.onscreen() if pic is None else pic
        nearby=s.survey_match(pic) or s.town_match(pic)
        if nearby:
            return nearby
        import sys; sys.path.append(str(B.parent/"guide-deps")); from scipy.signal import fftconvolve as fc
        k=8; now,m=pic; x0,y0,x1,y1=VIEW; w=(x1-x0)//k*k; h=(y1-y0)//k*k
        small=lambda a: a[:a.shape[0]//k*k,:a.shape[1]//k*k].reshape(a.shape[0]//k,k,a.shape[1]//k,k).mean((1,3))
        ys,xs=np.nonzero(s.canvas[::8,::8].sum(2));
        if len(xs)==0:return []
        Y0,X0,Y1,X1=ys.min()*8//16*16,xs.min()*8//32*32,ys.max()*8+16,xs.max()*8+16
        sub=s.canvas[Y0:Y1,X0:X1]; best=[]; out=[]
        ax=(s.org[0]-480+x0-X0)%k; ay=(s.org[1]-256+y0-Y0)%k
        sub=sub[ay:,ax:]
        yy,xx=sub.shape[0]//k,sub.shape[1]//k
        blocks=sub[:yy*k,:xx*k].reshape(yy,k,xx,k,3)
        seen=small(sub.any(2)).astype(np.float32)
        gray=blocks.mean((1,3),dtype=np.float32)@np.array([.299,.587,.114],np.float32)
        from scipy.ndimage import uniform_filter
        local=uniform_filter(gray,3)/np.maximum(uniform_filter(seen,3),.01)
        c=gray-local*seen
        n=small(np.where(m,now,0)[:h,:w]); one=np.ones_like(n); f=lambda a,b: fc(a,b[::-1,::-1],'full')
        cnt=f(seen,one); sc=np.where(cnt>one.sum()*.25,f(c,n)/np.sqrt(np.maximum(f(c*c,one),1)*(n*n).sum()),-1)
        for i in np.argsort(-sc,axis=None)[:60]:
            yy,xx=np.unravel_index(i,sc.shape); X=(xx-n.shape[1]+1)*k+ax+X0-x0+480-s.org[0]; Y=(yy-n.shape[0]+1)*k+ay+Y0-y0+256-s.org[1]; t=(round((X/32+Y/16)/2),round((X/32-Y/16)/2))
            if t not in best: best.append(t)
        old=s.pos
        for t in best[:6]: s.pos=t; out+=s.locate(1,pic)
        s.pos=old; out=sorted(set((round(a,4),tuple(map(int,b))) for a,b in out),reverse=True); return out[:3]
    def start(s):
        s.raw=s.rawlook(); im=nav_day(s.raw); s.paint(im); s.free.add(s.pos); s.frame=im; return im
    def step_turn(s,key,next_key,count):
        """Offer an optional continuation through a surveyed forest corner."""
        s._turn_request=(next_key,count)
        s._turn_sent=0
        try:
            s.step(key,1)
            return s._turn_sent
        finally:
            s._turn_request=None
    def step(s,key,n=1,again=False):
        """Hold an arrow key for about n tiles. Returns how many tiles it really went."""
        if s.frame is None: s.start()
        before=s.raw
        d=STEP[key]
        near=[(d[0]*i,d[1]*i) for i in range(n+3)]
        s.move_tiles(key,n)
        started=time.monotonic()
        last=None
        expected=(d[0]*n,d[1]*n)
        turn=getattr(s,"_turn_request",None) if n==1 else None
        turning=False
        previous_scroll=0
        predicted=(s.pos[0]+expected[0],s.pos[1]+expected[1])
        next_global=.25
        global_checks=0
        # The first snapshot often predates the move and matches the old tile
        # perfectly. Prefer two stable later frames, and never restore that stale picture.
        while True:
            im2=s.rawlook()
            s._strong_shift=False
            s._forest_texture=False
            s._scroll_pixels=0
            k,score=s.shift(before,im2,near)
            elapsed=time.monotonic()-started
            if s._scroll_pixels and elapsed<1.65:
                # The actor is already walking. Wait for two independent,
                # advancing camera offsets before issuing the next leg.
                if (turn and 0<previous_scroll<s._scroll_pixels and s._scroll_pixels>=6
                        and im2.info.get("hud",{}).get("map")=="Bug Bite Forest"
                        and before.info.get("hud",{}).get("map")=="Bug Bite Forest"):
                    next_key,count=turn
                    e=STEP[next_key]
                    turn=None
                    turning=True
                    for i in range(count):
                        if i:
                            # RunNav.rawlook interrupts immediately on battle or
                            # an area change. Never queue an unchecked second key.
                            fresh=s.rawlook()
                            if fresh.info.get("hud",{}).get("map")!="Bug Bite Forest":
                                break
                        s.move_tiles(next_key,1)
                        s._turn_sent+=1
                    n+=s._turn_sent
                    expected=(d[0]+e[0]*s._turn_sent,d[1]+e[1]*s._turn_sent)
                    predicted=(s.pos[0]+expected[0],s.pos[1]+expected[1])
                    # Check both legs and alternatives if a command was blocked.
                    near=[(i*d[0]+j*e[0],i*d[1]+j*e[1])
                          for i in (0,1) for j in range(s._turn_sent+2)]
                    started=time.monotonic()
                    last=None
                    continue
                previous_scroll=s._scroll_pixels
                time.sleep(.035)
                continue
            # A full expected translation over surveyed ground is positive
            # evidence of motion. Stationary/partial/ambiguous views still
            # require another frame. Area changes are verified by RunNav.
            if (s._strong_shift and k==expected and getattr(s,"name",None)=="main"
                    and getattr(s,"scene",None) and im2.info.get("hud",{}).get("map")==s.scene
                    and before.info.get("hud",{}).get("map")==s.scene
                    and (s.pos[0]+k[0],s.pos[1]+k[1]) in s.free):
                break
            if (score < .85 and getattr(s,'scene',None)=='Bug Bite Forest' and hasattr(s,'forest_match')):
                # Moving sprites can drown out dark foliage in the scrolling
                # comparison. Confirm the expected tile twice from fresh frames.
                match=None
                if s._forest_texture:
                    from forest_locator import confirm_step
                    match=confirm_step(im2,s.pos,predicted)
                if match is None and elapsed>=next_global and global_checks<2:
                    match=s.forest_match(im2)
                    global_checks+=1
                    next_global=elapsed+.18
                if match and match[1]==predicted:
                    if last==expected:
                        k,score=expected,match[0]
                        break
                    last=expected
                    # The next lookup needs a fresh frame. Avoid a full global
                    # transform between two matching local observations.
                    next_global=elapsed
                    time.sleep(.015)
                    continue
            if score>=.85 and k==last:
                if k==expected or (k!=(0,0) and elapsed>=(.95 if turning else .35)):
                    break
                if k==(0,0) and elapsed>=.75:
                    break
            if elapsed>=1.45:
                break
            last=k if score>=.85 else None
            time.sleep(.03)
        if score<.6:      # moved in another way than asked (pushed, or the last picture was early): look around
            time.sleep(.12); im2=s.rawlook(); k,score=s.shift(before,im2,[(i,j) for i in range(-11,12) for j in range(-11,12)]); q=None      # wide: on the Kove sand she slides off the line
            if os.environ.get("PZ_CLIENT") == "tabs" and k and abs(k[0])+abs(k[1]) > n+2:
                score=0  # A distant scenery match needs an independent atlas check.
            if score<.6:
                q=s.locate(5,s.field_picture(im2))
                if q and q[0][0]>.6 and (len(q)<2 or q[0][0]-q[1][0]>=.075):
                    k,score=(q[0][1][0]-s.pos[0],q[0][1][1]-s.pos[1]),1
            if score>=.6 and k!=(0,0): s.pos=(s.pos[0]+k[0],s.pos[1]+k[1]); s.raw=im2; s.frame=im2=nav_day(im2); s.free.add(s.pos); s.paint(im2); return abs(k[0])+abs(k[1])
        if score<.6: s.save(); im2.save(B/'nav-lost.png'); before.save(B/'nav-before.png'); raise RuntimeError(f'lost track after {key} {n}: {score:.2f}')
        moved=abs(k[0])+abs(k[1])
        if turning:
            # A multi-axis result is never a line of newly surveyed floor.
            s.free.add((s.pos[0]+k[0],s.pos[1]+k[1]))
        else:
            for i in range(1,moved+1): s.free.add((s.pos[0]+d[0]*i,s.pos[1]+d[1]*i))
        s.pos=(s.pos[0]+k[0],s.pos[1]+k[1])
        if moved == 0:
            token = (s.pos,key)
            failures = s.recent_edges.get(token,0)+1
            s.recent_edges[token] = failures
            s.edge_cooldown[token] = time.monotonic()+min(10,2*failures)
        else:
            token = ((s.pos[0]-k[0],s.pos[1]-k[1]),key)
            s.recent_edges.pop(token,None)
            s.edge_cooldown.pop(token,None)
            s.wall.pop(token,None)
            s.verified_frames += 1
        s.raw=im2; s.frame=nav_day(im2)
        if moved and s.verified_frames%5==0 and getattr(s,"scene",None)!="Bug Bite Forest":
            q=s.locate(2,s.field_picture(s.raw))
            if q and q[0][0]>=.64 and (len(q)==1 or q[0][0]-q[1][0]>=.07):
                if q[0][1]!=s.pos:
                    print('position corrected',s.pos,'->',q[0][1],round(q[0][0],2),flush=True)
                    s.pos=q[0][1]; s._cache=None
        s.paint(s.frame); lab=s.raw.info.get('hud',{}).get('map')
        if lab: s.labels[s.pos]=lab
        return moved
    def clear(s,tiles): return True
    def foes(s):
        """Tiles with wild Pokemon in view."""
        st=play.state(s.frame); out=[]
        for f in st['wild']+[dict(v,kind='rat') for v in st['rats']]:
            x,y=f['x']+4-480,f['y']+16-256; out.append((s.pos[0]+round((x/32+y/16)/2),s.pos[1]+round((x/32-y/16)/2)))
        return out
    def ground(s,t):
        """Cost of a tile on the map from its looks: plain ground is cheap, trunks and dense treetops are walls. None when never seen."""
        x,y=px(*t); x+=s.org[0]; y+=s.org[1]; p=s.canvas[y-9:y+10,x-18:x+19]
        if p.size==0 or p.sum()==0: return None
        p=p.astype(int); r,g,b=p[...,0],p[...,1],p[...,2]
        trunk=((r>g+18)&(g>b+15)&(r<195)&(r>85)&(b<90)).mean(); leaf=((r>110)&(g>r-12)&(b<70)&(g<225)&(abs(r-80)>30)).mean()
        if trunk>.10: return 400
        sandy=(r>g+8)&(g>b+25)&(r*10>b*15)&(r*10<b*20); shade=(sandy&(r<182)).mean(); cliff=((abs(r-g)<16)&(g>b+8)&(g<b+45)&(r<165)&(r>60)).mean(); water=(b>r+50).mean()
        if shade>.6 or cliff>.3 or water>.6: return 400
        if ((g>r+50)&(g>b+80)&(g<148)).mean()>.7: return 60   # shaded grass beyond the border
        if leaf>.75: return 60
        return 1.2 if leaf<.2 else 4
    def route(s,goal,near=0,avoid=(),radius=None):
        import world_routing
        risks=risk_map((tile,2,4) for tile in set(avoid))
        heat=s.heat()
        now=time.monotonic()
        denied=world_routing.blocked_edges(s,now)
        surrounded=world_routing.blocked_tiles(denied)
        overland=(s.name=="main" and getattr(s,'scene',None) and world_routing.on_mainland(s)
                  and world_routing.grid() is not None)
        obstacles=world_routing.atlas_obstacles(s) if overland else set()
        def cost(tile,key,nxt):
            if (tile,key) in denied or nxt in surrounded:
                return None
            # An old atlas can include drifted positions inside a tree. The
            # player may leave a blocked spawn tile but may not route into it.
            if overland and (world_routing.state(nxt) not in (1,4) or (tile,key)==world_routing.BAD_EDGE):
                return None
            if getattr(s,"survey_only",False) and nxt not in s.free:
                return None
            hint=s.route_hint(tile,key,nxt)
            if hint is None:
                return None
            if nxt in s.free:
                floor=1
            else:
                if nxt not in s.terrain:
                    ground=s.ground(nxt)
                    if ground is not None:
                        s.terrain[nxt]=ground
                else:
                    ground=s.terrain[nxt]
                if ground is not None and ground>=100:
                    return None
                floor=6 if ground is None else ground
            penalty=8 if nxt in obstacles else min(s.wall.get((tile,key),0),3)*3
            return max(1,floor)+hint+risks.get(nxt,0)+heat.get(nxt,0)+penalty
        return astar(s.pos,goal,near,STEP,cost,radius=radius)
    def route_hint(s,tile,key,nxt): return 0
    def goto(s,goal,near=0,seconds=180,avoid=True,until=None,radius=None):
        end=time.monotonic()+seconds
        if s.frame is None:
            s.start()
        route=None; visits={}; reuse=0; still=0
        while time.monotonic()<end:
            if distance(s.pos,goal)<=near or until and until(s):
                return True
            visits[s.pos]=visits.get(s.pos,0)+1
            if visits[s.pos]>4 or still>=3:
                print('route convergence stalled',s.pos,goal,flush=True)
                return False
            t0=time.monotonic()
            if not route or reuse>=2 or s.pos not in route:
                route=s.route(goal,near,s.foes() if avoid else (),radius=radius)
                reuse=0
            if not route or s.pos not in route:
                return False
            route=route[route.index(s.pos):]
            if len(route)<2:
                return distance(s.pos,goal)<=near
            dr,du=route[1][0]-s.pos[0],route[1][1]-s.pos[1]
            key=next(k for k,d in STEP.items() if d==(dr,du)); n=1
            while n<s.run_cap() and n+1<len(route) and (route[n+1][0]-route[n][0],route[n+1][1]-route[n][1])==(dr,du):
                n+=1
            if avoid and not s.clear(route[1:n+1]):
                s.edge_cooldown[(s.pos,key)]=time.monotonic()+1.4
                s.raw=s.rawlook()
                s.frame=nav_day(s.raw)
                route=None
                continue
            t1=time.monotonic(); old=s.pos
            moved=s.step(key,n,again=False)
            still=0 if moved and s.pos!=old else still+1
            reuse+=1
            if moved<n or s.pos not in route:
                route=None
            print(time.strftime('%H:%M:%S'),'walk',key,n,'->',s.pos,'plan %.2fs walk %.2fs'%(t1-t0,time.monotonic()-t1),flush=True)
        return False
    def unstick(s,tries=3):
        """Roselia is in the middle of the picture even when trees hide her. Walk towards the nearest stretch of open ground in view."""
        for _ in range(tries):
            a=np.asarray(fast_io.snap())[20:440,:,:3].astype(np.int32)
            code=(a[...,0]<<16)|(a[...,1]<<8)|a[...,2]; vals,cnt=np.unique(code,return_counts=True); floor=vals[cnt.argmax()]      # plain ground: the one colour that repeats most
            m=code==floor; cy,cx=256-20,480
            sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','guide-deps')); from scipy import ndimage
            lab,n=ndimage.label(ndimage.binary_opening(m,iterations=8)); best=None
            for i,sl in enumerate(ndimage.find_objects(lab),1):
                k=lab[sl]==i
                if k.sum()<1500: continue
                ys,xs=np.nonzero(k); ys=ys+sl[0].start; xs=xs+sl[1].start; d=(xs-cx)**2+(ys-cy)**2; j=d.argmin()
                if best is None or d[j]<best[0]: best=(d[j],xs[j],ys[j])
            if best is None: print('unstick: no open ground in view',flush=True); return False
            dx,dy=best[1]-cx,best[2]-cy
            if dx*dx+dy*dy<20*20: return True      # already standing on open ground
            key=max({'Right':(32,16),'Up':(32,-16),'Left':(-32,-16),'Down':(-32,16)}.items(),key=lambda kv:kv[1][0]*dx+kv[1][1]*dy)[0]
            n=max(1,min(4,round((dx*dx+dy*dy)**.5/36)))
            print(time.strftime('%H:%M:%S'),'unstick: open ground',int(dx),int(dy),'px away - walking',key,n,flush=True)
            fast_io.move(key,s.hold(n)); time.sleep(.4)
        return True
    def run_cap(s): return 3
    def heat(s): return {}
    def picture(s,name='now.png',scale=.5,box=None):
        ys,xs=np.nonzero(s.canvas.sum(2)); b=box or (xs.min(),ys.min(),xs.max()+1,ys.max()+1); c=s.canvas[b[1]:b[3],b[0]:b[2]].copy()
        i=Image.fromarray(c); i=i.resize((int(i.width*scale),int(i.height*scale))); d=ImageDraw.Draw(i); ft=ImageFont.truetype('arial.ttf',15)
        def at(t): x,y=px(*t); return (x+s.org[0]-b[0])*scale,(y+s.org[1]-b[1])*scale
        for r in range(-400,401,10):      # a tile ruler every ten tiles
            for v in range(-400,401,10):
                x,y=at((r,v))
                if 0<=x<i.width and 0<=y<i.height and sum(i.getpixel((int(x),int(y)))): d.text((x-14,y-18),f'{r},{v}',fill='white',font=ft,stroke_width=1,stroke_fill='black'); d.ellipse((x-2,y-2,x+2,y+2),fill='white')
        for t,l in [(s.pos,'YOU')]+[(tuple(v),k) for k,v in s.marks.items()]:
            x,y=at(t); d.ellipse((x-6,y-6,x+6,y+6),outline='red',width=3); d.text((x+8,y-8),l,fill='red',font=ft,stroke_width=1,stroke_fill='white')
        i.save(B/name); print('picture',i.size,'at tile',s.pos)
