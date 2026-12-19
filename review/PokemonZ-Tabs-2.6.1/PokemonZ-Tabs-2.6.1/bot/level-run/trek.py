"""Longer walks: goes to tiles, fights what stops Roselia on the way, and finds its place again afterwards."""
import sys,time
args,sys.argv=sys.argv[1:],sys.argv[:1]
import level,nav,talk,recover,play,fast_io,tabs_io as t
WEAK=.4      # below this health after a fight she stops walking on (the caller heals): a 20% win then the next fight killed her
def log(*a): print(time.strftime('%H:%M:%S'),*a,flush=True)
ANY=('Bug Bite Forest','Blue Nest Pass','Raging Caelum','Glimmering Cave')   # areas whose species battle_loop.py doesn't know
class Trek(nav.Nav):
    def mapname(s):
        return fast_io.snap().info.get('hud',{}).get('map')
    def relocate(s,won=False):
        """After a fight or a faint: which tile is this?"""
        T=time.monotonic()
        if won:      # a won fight leaves Roselia where it was: one close look is enough, no waiting
            try:
                s.rawlook(); q=s.locate(2)
                if q and q[0][0]>.5: s.pos=tuple(int(v) for v in q[0][1]); s.frame=None; s.start(); log('back on the map in %.1f s'%(time.monotonic()-T)); return True
            except nav.Battle: return False
        for _ in range(20):
            talk.run(limit=2,wait=.3)
            try: raw=s.rawlook()
            except nav.Battle: return False
            if raw.info.get('hud',{}).get('map') : break
            time.sleep(.5)
        for i in range(6):
            try: q=s.locate(4) if i<2 or i==5 else s.find()
            except nav.Battle: return False
            if q and q[0][0]>.4 and (len(q)<2 or q[0][0]-q[1][0]>.12): s.pos=tuple(int(v) for v in q[0][1]); break
            time.sleep(.5)
            try: raw=s.rawlook()
            except nav.Battle: return False
            if i==5 and won and q and q[0][0]>.33: log('keeping the position',q[:1]); break     # a won fight leaves Roselia where it was
        else:
            if not s.probe(): raw.save('trek-lost.png'); s.save(); raise RuntimeError(f'position unknown {q}')
        s.frame=None
        try: s.start()
        except nav.Battle: return False
        return True
    def probe(s):
        """Lost: walk a few tiles each way and search the whole map again from the new view."""
        import fast_io
        for k in ('Down','Left','Up','Right','Down','Left'):
            fast_io.move(k,s.hold(4)); time.sleep(1.4)
            try: s.rawlook(); q=s.find()
            except nav.Battle: s.fight(); return True
            log('probing',k,q[:1])
            if q and q[0][0]>.45 and (len(q)<2 or q[0][0]-q[1][0]>.1): s.pos=tuple(int(v) for v in q[0][1]); log('found after probing',s.pos); return True
        return False
    def fight(s):
        log('fight at',s.pos); s.fought=1; h=s.__dict__.setdefault('_hot',[]); h.append((time.monotonic(),s.pos)); h[:]=[x for x in h if time.monotonic()-x[0]<900]; t0=time.time(); pos0=s.pos; area0=s.mapname()
        try:      # the last map picture before the fight, with what Roselia knew of the wild Pokemon: to learn what starts fights
            import json as _j; r=getattr(s,'raw',None); k=int(time.time())%6
            if r is not None: r.save(f'prefight{k}.png'); open(f'prefight{k}.json','w').write(_j.dumps(dict(pos=s.pos,watch=s.watch() if s.labels.get(s.pos) in ANY else [])))
        except Exception as e: log('prefight:',e)
        try:
            import movepage; movepage.fix()      # the moves must be on page 1
        except Exception as e: log('move page:',e)
        level.a.any=s.mapname() in ANY+('Mellow Meadow',)
        for _ in range(6):
            try: r=level.fight('meadow',None)
            except Exception as e: log('fight code:',str(e)[-200:]); r=None
            try: s.rawlook(); break
            except nav.Battle: pass
        log('fight over',r and r['result'],r and r['hp']); T=time.monotonic()
        try:
            import knowledge,json
            lp=nav.B/'last-xp.json'; now=(r or {}).get('levelAfter'),(r or {}).get('progress'); xp=None
            if all(v is not None for v in now):
                try: old=json.loads(lp.read_text()); xp=(now[0]-old[0])*100+now[1]-old[1]
                except Exception: pass
                lp.write_text(json.dumps(now))
                if xp and now[0]>old[0]: knowledge.reward('level up',2,level=now[0])
            nm=knowledge.note_fight(pos0,area0,t0,(r or {}).get('result'),xp,time.time()-t0)
            if nm['Boss']: log('BOSS in this fight:',sorted(nm['Boss']),'- that place is avoided from now on')
        except Exception as e: log('knowledge:',e)
        s.relocate(bool(r and r['result']=='won')); level.prepare(); s._cache=None; return r and r['result']
    def trail(s,goal):
        """Waypoints along tiles already walked, from here to the walked tile nearest the goal: long trips follow known ground."""
        import collections
        if not s.free or abs(goal[0]-s.pos[0])+abs(goal[1]-s.pos[1])<35: return []
        end=min(s.free,key=lambda t:abs(t[0]-goal[0])+abs(t[1]-goal[1])); start=min(s.free,key=lambda t:abs(t[0]-s.pos[0])+abs(t[1]-s.pos[1]))
        import knowledge; bt=knowledge.boss_tiles(s.allowed)
        for r in (7,4,0):      # keep away from bosses if the walked ground allows it
            ok=lambda n: not any(abs(n[0]-a)+abs(n[1]-b)<=r for a,b in bt)
            prev={start:None}; q=collections.deque([start])
            while q:
                t=q.popleft()
                if t==end: break
                for d in nav.STEP.values():
                    n=(t[0]+d[0],t[1]+d[1])
                    if n in s.free and n not in prev and ok(n): prev[n]=t; q.append(n)
            if end in prev: break
        if end not in prev: return []
        p=[end]
        while prev[p[-1]]: p.append(prev[p[-1]])
        p=p[::-1]; return p[12::12]+([end] if len(p)%12 else [])
    def go(s,goal,near=1,seconds=240,until=None):
        end=time.monotonic()+seconds
        for w in s.trail(goal):
            if time.monotonic()>end-30: break
            if until and until(s): break
            s.go1(w,3,min(90,end-time.monotonic()))
        return s.go1(goal,near,max(30,end-time.monotonic()),until)
    def go1(s,goal,near=1,seconds=240,until=None):
        end=time.monotonic()+seconds
        s._goal=goal      # a goal next to a boss's place lifts the berth around it (the known way passes there)
        while time.monotonic()<end:
            try:
                ok=s.goto(goal,near,end-time.monotonic(),until=until); s.save()
                try:
                    import knowledge; knowledge.note_area(s.mapname(),s.pos)
                except Exception: pass
                return ok
            except nav.Battle:
                if s.fight()=='lost': return False
                if recover.load_hp()<WEAK and not getattr(s,'to_heal',False): log('weak after the fight',round(recover.load_hp(),2),'- not walking on into more fights'); return False
            except RuntimeError as e:
                if 'lost track' not in str(e): raise
                log(str(e),'- looking where this is'); p0=s.pos; s.relocate()
                key=str(e).split('after ')[-1].split()[0]; L=s.__dict__.setdefault('_lost',{}); L[(p0,key)]=L.get((p0,key),0)+1
                if L[(p0,key)]>=2 and key in nav.STEP: s.wall[(p0,key)]=2; s._cache=None; log('treating',key,'from',p0,'as blocked')      # the same walk keeps failing here: plan round it
        s.save(); return False
    prey=None
    def seen(s):
        """[(name, tile)] of the wild Pokemon in view: known sprites by colour, plus anything that moved since the last look ('unknown')."""
        import fieldfoes,movers,os; import numpy as np
        if getattr(s,'_seen_for',None) is s.raw: return s._seen
        ff=[(n,x,y) for n,x,y,p in fieldfoes.see(s.raw)]
        now=time.monotonic(); prev=getattr(s,'_prev',None); mv=[]
        if prev is not None and now-prev[0]<2 and prev[1] is not s.raw:
            try: mv=movers.movers(prev[1],s.raw)
            except Exception as e: log('movers failed',e)
        s._prev=(now,s.raw)
        for x,y,p in mv:
            if any(abs(x-a)<36 and abs(y-b)<36 for _,a,b in ff): continue
            ff.append(('unknown',x,y))
            if now-getattr(s,'_crop_t',0)>5:      # keep a picture of each unknown mover, to name new species later
                s._crop_t=now
                try:
                    from PIL import Image
                    os.makedirs('sprites/unknown',exist_ok=True); im=Image.fromarray(np.asarray(s.raw)[...,:3]) if not hasattr(s.raw,'crop') else s.raw
                    im.crop((int(x)-30,int(y)-50,int(x)+30,int(y)+10)).save('sprites/unknown/%s_%d_%d.png'%(time.strftime('%H%M%S'),*s.pos))
                except Exception as e: log('crop failed',e)
        s._seen_for=s.raw; s._seen=[(n,(s.pos[0]+round(((x-480)/32+(y-6-256)/16)/2),s.pos[1]+round(((x-480)/32-(y-6-256)/16)/2))) for n,x,y in ff]
        try:
            import patrols; patrols.record(((getattr(s.raw,'info',{}) or {}).get('hud') or {}).get('map') or s.labels.get(s.pos),s._seen)      # where each Pokemon walks, for later routes
        except Exception: pass
        return s._seen
    AVOID=('Paras',)
    BOSSES=('Vespiquen',)
    WIDE=bool(__import__('os').environ.get('PZ_ALL')) and not __import__('os').environ.get('PZ_THROUGH')      # exploring: a wide berth around every wild Pokemon
    allowed=tuple(n for n in __import__('os').environ.get('PZ_ALLOW_BOSS','').split(',') if n)      # bosses a quest sends us to fight
    def foes(s):
        import knowledge
        g=getattr(s,'_goal',None)
        zone=[] if g and knowledge.near_boss(g,s.allowed) else [(a+i,b+j) for a,b in knowledge.boss_tiles(s.allowed) if abs(a-s.pos[0])+abs(b-s.pos[1])<25 for i in range(-6,7,2) for j in range(-6,7,2) if abs(i)+abs(j)<=8]   # keep clear of where bosses were met
        if s.labels.get(s.pos) not in ANY: return nav.Nav.foes(s)+zone
        seen=s.seen(); bad=[t for n,t in seen if (n in s.AVOID or s.WIDE) and n!=s.prey]
        cone=list(s.cones(s.watch())) if getattr(s,'raw',None) is not None else []
        boss=[q for n,q in seen if n in s.BOSSES and n not in s.allowed]      # a boss in sight: it pulls Roselia into its fight from about 9 tiles, so keep 11 away
        for q in boss:
            if not any(abs(q[0]-a)+abs(q[1]-b)<4 for a,b in knowledge.boss_tiles(s.allowed)):
                try:
                    k=knowledge.load(); k['bosses'].setdefault('Vespiquen',{'tiles':[]})['tiles'].append(list(q)); knowledge.save(k) if hasattr(knowledge,'save') else __import__('json').dump(k,open(knowledge.F if hasattr(knowledge,'F') else 'knowledge.json','w'),indent=1)
                except Exception as e: log('boss note failed',e)
            if q!=getattr(s,'_boss_seen',None): s._boss_seen=q; log('Vespiquen in sight at',q,'- keeping away')
        zone+=[(a+i,b+j) for a,b in boss for i in range(-11,12) for j in range(-11,12) if abs(i)+abs(j)<=11]
        spots=[p for _,p in getattr(s,'_hot',[])]; hot=[(a+i,b+j) for a,b in set(spots) if spots.count((a,b))>=2 and abs(a-s.pos[0])+abs(b-s.pos[1])>1 for i in (-2,-1,0,1,2) for j in (-2,-1,0,1,2)]      # a tile with two fights in 15 minutes sits on a patrol: go round it
        return hot+hot+[t for n,t in seen if n!=s.prey]+bad+bad+[(a+i,b+j) for a,b in bad for i in (-3,3) for j in (-3,3)]+cone+zone      # Paras paralyses and poisons: give it a much wider berth
    SIGHT=4      # tiles a wild Pokemon sees ahead of itself
    def watch(s):
        """[(tile, facing or None)] of the wild Pokemon in view; facing comes from how each moved over the last seconds."""
        now=time.monotonic(); cur=[t for n,t in s.seen() if n!=s.prey]
        h=s.__dict__.setdefault('_hist',[]); h.append((now,cur)); h[:]=[x for x in h if now-x[0]<4]
        out=[]
        for t in cur:
            d=None
            for when,old in h:
                if now-when<.5: continue
                near=[o for o in old if abs(o[0]-t[0])+abs(o[1]-t[1])<=2 and o!=t]
                if near:
                    o=min(near,key=lambda o:abs(o[0]-t[0])+abs(o[1]-t[1])); dx,dy=t[0]-o[0],t[1]-o[1]
                    d=(1 if dx>0 else -1,0) if abs(dx)>=abs(dy) else (0,1 if dy>0 else -1); break
            out.append((t,d))
        return out
    def cones(s,w):
        """Tiles a wild Pokemon can see: ahead of it when its facing is known, all round close by otherwise."""
        out=set()
        for t,d in w:
            if d:
                px_,py_=-d[1],d[0]
                for k in range(1,s.SIGHT+1):
                    for l in ((0,) if k==1 else (-1,0,1)): out.add((t[0]+d[0]*k+px_*l,t[1]+d[1]*k+py_*l))
            out|={(t[0]+i,t[1]+j) for i in (-1,0,1) for j in (-1,0,1)}
            if d: out|={(t[0]+d[0]*k+i,t[1]+d[1]*k+j) for k in (1,2) for i in (-1,0,1) for j in (-1,0,1)}      # where it walks next: keep out of its way too
        return out
    def heat(s):
        """Extra route cost near tiles where fights happened before: Pokemon hidden under the trees walk there."""
        if time.monotonic()-getattr(s,'_heat_t',-1e9)>120:
            import knowledge,json
            try: sp=json.load(open(knowledge.K))['spawns'] if hasattr(knowledge,'K') else knowledge.load()['spawns']
            except Exception: sp={}
            hm={}
            for v in sp.values():
                for a,b in v.get('tiles',[]):
                    for i in (-1,0,1):
                        for j in (-1,0,1): hm[(a+i,b+j)]=hm.get((a+i,b+j),0)+(3 if i==j==0 else 2)
            try:
                import patrols
                for k,v in patrols.busy(hour=time.localtime().tm_hour).items(): hm[k]=hm.get(k,0)+v      # tiles where wild Pokemon walk, most at this time of day
            except Exception: pass
            s._heat={k:min(v,12) for k,v in hm.items()}; s._heat_t=time.monotonic()
        return s._heat
    def back_off(s,c):
        """One step to a free tile that no wild Pokemon looks at, as far from them as possible."""
        foes=[q for _,q in s.seen() if _!=s.prey]
        opts=[(k,(s.pos[0]+d[0],s.pos[1]+d[1])) for k,d in nav.STEP.items() if (s.pos[0]+d[0],s.pos[1]+d[1]) in s.free and (s.pos[0]+d[0],s.pos[1]+d[1]) not in c and not s.wall.get((s.pos,k))]
        if not opts or not foes: return
        k,q=max(opts,key=lambda o:min(abs(o[1][0]-f[0])+abs(o[1][1]-f[1]) for f in foes))
        log('backing off',k,'out of a wild Pokemon view'); s.step(k,1)
    def run_cap(s):
        """Short runs in the wild: the view reaches only about 6 tiles down the screen, so look again every 3 tiles."""
        return 3 if s.labels.get(s.pos) in ANY else 5      # longer holds overshoot and lose track
    THROUGH=bool(__import__('os').environ.get('PZ_THROUGH'))      # fight-through: walk straight on, win what comes (the forest hides too many to dodge)
    def clear(s,tiles):
        if s.THROUGH: return True
        """Waits (up to about 4 s) until no wild Pokemon looks at the tiles of the next run. False when it had to wait: plan again."""
        if s.labels.get(s.pos) not in ANY: return True
        waited=0
        for _ in range(12):
            try: s.raw=s.rawlook()
            except nav.Battle: return True      # the walk itself handles the fight
            c=s.cones(s.watch())
            if s.pos in c and waited<2:      # already where one looks: step out of its view first
                try: s.back_off(c)
                except nav.Battle: return True
            if not c&set(tiles): break
            waited+=1; time.sleep(.33)
        if waited: log('waited %.1f s for a wild Pokemon to look away'%(waited*.4)); return False
        return True
    def settle(s):
        level.prepare()
        while 1:
            try: s.rawlook(); break
            except nav.Battle: s.fight()
        try:
            q=s.locate(4)
            if not q or q[0][0]<.6: s.relocate(); log('found the position again',s.pos)
            s.start()
        except nav.Battle: s.fight()
if __name__=='__main__':
    s=Trek()
    s.settle()
    while args:
        c=args.pop(0)
        if c=='pic': s.picture(scale=float(args.pop(0)))
        else:
            g=tuple(map(int,c.split(','))); log('to',g,s.go(g),'now at',s.pos,s.labels.get(s.pos))
    s.save()
