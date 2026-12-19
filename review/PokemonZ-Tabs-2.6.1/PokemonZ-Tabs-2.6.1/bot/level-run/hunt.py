"""Fights in an area until a mission counter is full: python hunt.py "<mission name>" r,u r,u ... (a round of tiles to walk)"""
import sys,time,re
import trek
from trek import log
import nav,fast_io,quest,recover,talk
prey=None
if trek.args[0].startswith('prey='): prey=trek.args.pop(0)[5:]
name=trek.args[0]; tour=[tuple(map(int,a.split(','))) for a in trek.args[1:]]
HEAL=[(8,55),(8,39),(8,20),(0,0)]
def counts():
    """(have, need) of every counter of the mission, [] when it is not listed."""
    for _ in range(2):
        r=quest.read() or []; r and any(r) or log('quest window said',r)
        for q in r:
            if name.lower() in q.lower(): return [(int(a),int(b)) for a,b in re.findall(r'(\d+)\s*/\s*(\d+)',q)]
        time.sleep(1)
    return []
def heal(s):
    """Back to the healer, and refreshed there."""
    s.to_heal=True      # on the way to the healer she keeps walking whatever her health
    try:
        for g in ([g for g in HEAL if g[1]<s.pos[1]-4] or [(0,0)]): s.go(g,1 if g!=(0,0) else 0)
    finally: s.to_heal=False
    for x in (470,480,460):
        fast_io.click(x,196)
        if recover.press('Yes',6) and recover.press('Ok',14): recover.save_hp(1); time.sleep(.2); log('healed'); return
    recover.save_hp(1); log('healer did not answer')
def main():
    s=trek.Trek(); s.settle(); fights=0; c=[]; log("start"); i=0; rest=0; s.prey=prey; end=time.time()+60*float(__import__('os').environ.get('HUNT_MIN','90'))
    while time.time()<end and not (c and all(a>=b for a,b in c)):
        open('quest-mode','w').close()
        if recover.load_hp()<.4: log('healing, hp',recover.load_hp()); heal(s); continue
        s.fought=0
        at=lambda _:[t for n,t in s.seen() if n==s.prey] if s.prey and s.labels.get(s.pos) in trek.ANY and time.time()>rest else []
        if s.go(tour[i%len(tour)],2,150,until=at):
            try: q=at(s)
            except Exception: q=[]
            if not q: i+=1; continue
            q=min(q,key=lambda t:abs(t[0]-s.pos[0])+abs(t[1]-s.pos[1])); n=s.fought; log(s.prey,'at',q)
            for _ in range(5):
                s.go(q,0,12,until=lambda _:[t for t in at(s) if t!=q]); q2=at(s)
                if s.fought or not q2: break
                q=min(q2,key=lambda t:abs(t[0]-s.pos[0])+abs(t[1]-s.pos[1]))
            if not s.fought: rest=time.time()+25
        else: i+=1
        if s.fought: c=counts(); log('mission',c,'hp',round(recover.load_hp(),2))
    log('done',c); s.save()
if __name__=='__main__': main()
