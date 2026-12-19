"""python pidgey.py [hours]: the Pretty Birdy quest loop (beat 10 Pidgeys in Blue Nest Pass, then hand it in to the mayor).

  heal in town -> saved route to the Beedrill clearing -> into Blue Nest Pass at (14,170) -> walk the Pidgey circuit,
  fighting what comes -> weak: back along the saved route and heal -> the quest window says 10/10: hand it in.

The time the quest was started is kept in pidgey-state.json, so a restart carries on with the same clock.
Stop it with the file stop-pidgey (or stop-keep). Tiles are (r,u) on the atlas map; the healer is (0,0).
"""
import os,re,sys,json,time
from pathlib import Path
B=Path(__file__).resolve().parent; os.chdir(B)
HOURS=float((sys.argv[1:] or ['8'])[0]); sys.argv=['x','x','0,0']
import trek,hunt,recover,routes,knowledge
from trek import log
ENTRANCE=(14,170)
# The Pidgey circuit, nearest first. The west side of the Pass, around (-7..-16, 198..216), is left out: groups of
# three or four flying Pokemon there resist Grass and wore her down in long fights.
CIRCUIT=[(15,174),(10,180),(13,185),(14,187),(4,188),(1,187),(7,190),(10,190),(13,180)]
WEAK=.4
ST=B/'pidgey-state.json'
state=json.loads(ST.read_text()) if ST.exists() else {}
state.setdefault('started',time.time()); state.setdefault('handed_in',False); ST.write_text(json.dumps(state))
log('Pretty Birdy loop, quest clock started',time.strftime('%Y-%m-%d %H:%M',time.localtime(state['started'])))
stopped=lambda: any((B/f).exists() for f in ('stop-pidgey','stop-keep','mouse-trouble'))
def count():
    """(have, need) for Pidgey from the game's quest window; None when it can't be read now."""
    try:
        import quest; raw=[q for q in (quest.read() or []) if q and q.strip()]
    except Exception as e: log('quest window:',e); return None
    for q in raw:
        m=re.search(r"Pidgey\w*\s+(\d+)\s*/\s*(\d+)",q)
        if m: return int(m[1]),int(m[2])
    return None
def home(s):
    """Back to the healer along the saved route, and heal."""
    if s.mapname()!='Tiny Pueblo':
        routes.LOW=0; routes.walk('healer-to-beedrill',True,s=s,log=log); routes.LOW=.35
    s.go((0,0),0,120); hunt.heal(s); log('healed, hp',round(recover.load_hp(),2))
def to_pass(s):
    if s.pos[1]<ENTRANCE[1]-15:
        r=routes.walk('healer-to-beedrill',False,s=s,log=log)
        if r=="heal": return False
    ok=s.go(ENTRANCE,2,600); log('to the Pass entrance',ok,'now',s.pos,s.mapname()); return recover.load_hp()>=WEAK
def hand_in(s):
    """Walk to the mayor (3,3) and talk until the conversation ends; True when the quest left the active list."""
    import talk,nav,tabs_io as t
    home(s); s.go((3,2),0,200)
    YES=('Yes','Ok','Okay','Sure','Accept','Sure!','Yes!','Of course','Alright')
    for _ in range(2):
        dx,dy=nav.px(3-s.pos[0],3-s.pos[1]); t.click(480+dx,256+dy-14); time.sleep(1.5)
        talk.run(lambda x,b:next((q for q in b if q in YES),None)); time.sleep(.8)
    c=count(); log('after talking to the mayor, quest window says',c); return c is None
s=trek.Trek(); s.settle(); s.fought=0; end=time.time()+3600*HOURS; last_check=0
while time.time()<end and not stopped():
    open(B/'quest-mode','w').close()      # tells the app's levelling to keep out while this runs
    if time.time()-last_check>600:
        c=count(); last_check=time.time(); log('Pidgey count',c)
        if c and c[0]>=c[1]:
            if hand_in(s): state['handed_in']=True; state['finished']=time.time(); ST.write_text(json.dumps(state)); log('Pretty Birdy handed in after',round((time.time()-state['started'])/60),'min'); break
            continue
    if s.mapname()=='Tiny Pueblo' or recover.load_hp()<WEAK:
        if s.mapname()=='Tiny Pueblo' and recover.load_hp()>=.9: pass
        else: home(s)
    if not to_pass(s): log('weak on the way'); home(s); continue
    for pt in CIRCUIT:
        if stopped() or recover.load_hp()<WEAK or time.time()>end: break
        ok=s.go(pt,2,300); log('circuit',pt,ok,'now',s.pos,s.mapname(),'hp',round(recover.load_hp(),2))
        try:
            for nm,t in s.seen():
                if nm!="unknown": knowledge.note_seen(nm,t,s.mapname())
        except Exception as x: log('catalogue:',x)
    last_check=0      # read the count after every circuit
s.save(); log('finished')
