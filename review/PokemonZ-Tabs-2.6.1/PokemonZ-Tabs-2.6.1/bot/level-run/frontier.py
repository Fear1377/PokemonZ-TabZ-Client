"""python frontier.py <minutes> [nw|ne|any]: walks to the edges of the known map by itself until something new is found.
Goes for the nearest edge, preferring the far (north) side; heals when weak. Pictures of the map in frontier.png."""
import sys,time,collections
MIN=float(sys.argv[1]); sys.argv=['x','x','0,0']
import trek,hunt,recover,nav,knowledge
from trek import log
WAY=[(8,20),(8,39),(7,59),(8,66),(8,80),(8,90)]
s=trek.Trek(); s.settle(); s.fought=0; end=time.time()+60*MIN; gone=set(); new=0; tries=0
import os
ALL=bool(os.environ.get('PZ_ALL'))      # explore every direction, not only further into the forest
BEYOND=tuple(map(int,os.environ['PZ_BEYOND'].split(','))) if os.environ.get('PZ_BEYOND') else None      # new content lies past the last objective: go there first, explore only further out
def there():
    if not BEYOND or abs(s.pos[0]-BEYOND[0])+abs(s.pos[1]-BEYOND[1])<25: return
    if s.pos[1]<BEYOND[1]-25:      # the saved route is much quicker than finding a way across the Meadow
        import routes; t=time.time(); r=routes.walk('healer-to-beedrill',False,s=s,log=log); log('saved route',r,'in',round(time.time()-t),'s, now',s.pos)
        if r=="heal": return
    t=time.time(); ok=s.go(BEYOND,4,max(120,min(900,end-time.time()-60))); log('straight to',BEYOND,ok,'in',round(time.time()-t),'s, now',s.pos)
if s.pos[1]<14 and recover.load_hp()<.9: s.go((0,0),0,90); hunt.heal(s)
def edges():
    """{tile: steps} of reachable open ground with unseen ground beside it, found from the map alone."""
    seen={}; g=lambda t: seen.setdefault(t,1 if t in s.free else s.ground(t))
    q=collections.deque([s.pos]); dist={s.pos:0}; out={}
    while q:
        t=q.popleft()
        for k,d in nav.STEP.items():
            if s.wall.get((t,k),0)>=2: continue
            n=(t[0]+d[0],t[1]+d[1]); c=g(n)
            if c is None:
                if ((t[1]>BEYOND[1]-6) if BEYOND else (ALL or t[1]>62)) and not any(abs(t[0]-a)+abs(t[1]-b)<6 for a,b in gone) and not knowledge.near_boss(t,s.allowed): out[t]=dist[t]
                continue
            if c>4 or n in dist: continue
            dist[n]=dist[t]+1; q.append(n)
    return out
while time.time()<end and not __import__('os').path.exists('stop-frontier'):
    open('quest-mode','w').close(); hp=recover.load_hp(); area=s.mapname()
    if area=='Tiny Pueblo' and s.pos[1]<14 and (not ALL or hp<.9):
        t=time.time(); hunt.heal(s) if s.go((0,0),0,90) else None; log('in town, healed in',round(time.time()-t,1),'s')
        for w in ([] if ALL else WAY):
            s.go(w,3,90)
            if s.mapname()=='Tiny Pueblo' and w[1]>30: break
        continue
    if hp<.4: log('weak',hp); hunt.heal(s); continue
    if area not in ('Bug Bite Forest','Mellow Meadow','Tiny Pueblo'): log('NEW AREA',area,'at',s.pos)
    there(); e=edges()
    if not e and BEYOND and tries<3:      # past the Pass entrance: a lost position or edges marked done; find the place, forget the done list, look again
        tries+=1; log('no edge seen from',s.pos,'- finding the position again and clearing the done list'); s.relocate(); gone.clear(); time.sleep(3); continue
    if not e and abs(s.pos[0])+abs(s.pos[1])>12:      # a pocket with nothing left (the Kove sand): back to town and look from there
        log('no edge from here, back to town'); s.go((0,0),3,300); gone.clear(); continue
    if not e and tries<3:      # usually a wrong position (in a wall): find it again, then look once more
        tries+=1; log('no edge seen from',s.pos,'- finding the position again'); s.relocate(); time.sleep(3); continue
    if not e: log('no edge left'); break
    tries=0
    # groups of edge tiles count more than single gaps between trees
    size=lambda t: sum(1 for o in e if abs(o[0]-t[0])+abs(o[1]-t[1])<7)
    c=sorted(e,key=(lambda t:e[t]-2*min(size(t),12)) if ALL else (lambda t:e[t]-1.5*t[1]+.5*abs(t[0])-2*min(size(t),12))); g=c[0]
    n=len(s.labels); ok=s.go(g,2,max(90,e[g]*2.5)); log('edge',g,'of',len(e),'steps',e[g],ok,'now',s.pos,s.labels.get(s.pos),'hp',round(recover.load_hp(),2))
    gone.add(g); new+=1
    try:      # catalogue what can be seen from here
        for nm,t in s.seen():
            if nm!="unknown": knowledge.note_seen(nm,t,s.mapname())
    except Exception as x: log('catalogue:',x)
    if new%4==0: s.save(); s.picture('frontier.png',.35)
s.save(); s.picture('frontier.png',.35); log('finished')
