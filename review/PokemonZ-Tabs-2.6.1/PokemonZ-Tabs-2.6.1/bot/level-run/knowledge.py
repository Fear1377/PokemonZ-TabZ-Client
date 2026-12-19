"""What has been found in the world, kept in knowledge.json so nothing has to be explored twice.

bosses   name -> {"tiles": [[r,u],...], "area", "fights", "lost"}   places to keep away from
spawns   species -> {"tiles": [[r,u],...], "area", "fights", "won"}  where each species was fought
npcs     name -> {"tile", "area", "quests": [...]}                   who gives and takes quests
areas    label -> {"first": [r,u]}                                   first tile seen with that map label
spots    "r,u" cell of 10x10 tiles -> {"fights", "xp", "seconds", "lost"}   learned training value
Routes come from the walking map (atlas/main.json): any tile listed here can be reached with Trek.go(tile).
"""
import json,re,time,math
from pathlib import Path
B=Path(__file__).resolve().parent; K=B/'knowledge.json'; REWARDS=B/'rewards.jsonl'
BOSS_RADIUS=9      # tiles kept clear around a place where a boss was met: bosses wander a little
def load():
    try: d=json.loads(K.read_text())
    except Exception: d={}
    for k in ('bosses','spawns','npcs','areas','spots'): d.setdefault(k,{})
    return d
def save(d):
    tmp=K.with_suffix('.tmp'); tmp.write_text(json.dumps(d,indent=1)); tmp.replace(K)
def reward(kind,points,**v):
    """One line per event of the quest loop: what happened and how many points it was worth."""
    r=dict(time=time.strftime('%Y-%m-%d %H:%M:%S'),kind=kind,points=points,**v)
    with REWARDS.open('a') as f: f.write(json.dumps(r)+'\n')
    return r
def score(since=0):
    tot=0
    if REWARDS.exists():
        for l in REWARDS.read_text().splitlines():
            try: tot+=json.loads(l)['points']
            except Exception: pass
    return tot
def _add(lst,tile,limit=40):
    t=list(tile)
    if t not in lst: lst.append(t)
    del lst[:-limit]
NAME=re.compile(r"\b(Wild|Boss) ([A-Z][A-Za-z.'-]+)")
def names_since(t0):
    """{'Wild': {...}, 'Boss': {...}} of the names in the fight logs written since t0 (unix time)."""
    out={'Wild':set(),'Boss':set()}; f=B/'battle-events.jsonl'
    if not f.exists(): return out
    with f.open('rb') as h:
        h.seek(max(0,f.stat().st_size-400000)); lines=h.read().decode(errors='replace').splitlines()
    for l in lines:
        try: r=json.loads(l)
        except ValueError: continue
        if r.get('atUnix',0)<t0: continue
        lg=r.get('log'); lg=' | '.join(lg) if isinstance(lg,list) else str(lg or '')
        for k,n in NAME.findall(lg): out[k].add(n[:-2] if n.endswith("'s") else n.rstrip("'.-"))
    return out
def cell(tile): return f'{tile[0]//10*10},{tile[1]//10*10}'
def note_fight(tile,area,t0,result,xp,seconds,names=None):
    """After every fight: who was there, where, and how much it was worth."""
    d=load(); nm=names or names_since(t0); new=[]
    for n in nm['Wild']:
        if n in nm['Boss']: continue
        s=d['spawns'].setdefault(n,{'tiles':[],'area':area,'fights':0,'won':0})
        if not s['fights']: new.append(n)
        s['fights']+=1; s['won']+=result=='won'; _add(s['tiles'],tile)
    for n in nm['Boss']:
        b=d['bosses'].setdefault(n,{'tiles':[],'area':area,'fights':0,'lost':0}); b['fights']+=1; b['lost']+=result=='lost'; _add(b['tiles'],tile)
    if not nm['Boss']:
        c=d['spots'].setdefault(cell(tile),{'fights':0,'xp':0,'seconds':0,'lost':0,'area':area})
        c['fights']+=1; c['xp']+=max(0,xp or 0); c['seconds']+=seconds or 0; c['lost']+=result=='lost'
    save(d)
    for n in new: reward('new species',1,species=n,tile=list(tile))
    if result=='lost': reward('fainted',-3,tile=list(tile),bosses=sorted(nm['Boss']))
    return nm
def note_seen(name,tile,area):
    """A wild Pokemon seen on the map (not fought): where that species lives."""
    d=load(); s=d['spawns'].setdefault(name,{'tiles':[],'area':area,'fights':0,'won':0}); new='seen' not in s and not s['fights']
    s.setdefault('seen',[]); _add(s['seen'],tile,60); s.setdefault('areas',[])
    if area and area not in s['areas']: s['areas'].append(area)
    save(d)
    if new: reward('new species',1,species=name,tile=list(tile),how='seen')
def note_area(label,tile):
    if not label: return False
    d=load()
    if label in d['areas']: return False
    d['areas'][label]={'first':list(tile)}; save(d); reward('new area',2,area=label,tile=list(tile)); return True
def note_npc(name,tile,area,quest=None):
    d=load(); n=d['npcs'].setdefault(name,{'tile':list(tile),'area':area,'quests':[]}); n['tile']=list(tile)
    if quest and quest not in n['quests']: n['quests'].append(quest)
    save(d)
def boss_tiles(allowed=()):
    """Tiles where bosses were met, except the ones a quest sends us to."""
    return [tuple(t) for n,b in load()['bosses'].items() if n not in allowed and not b.get('quest_done') for t in b['tiles']]      # a quest boss that is beaten is no danger on the way
def near_boss(tile,allowed=(),r=BOSS_RADIUS):
    return any(abs(tile[0]-a)+abs(tile[1]-b)<=r for a,b in boss_tiles(allowed))
def best_spots(n=4,explore=1.0):
    """Training cells ranked by experience per minute, with a bonus for cells tried only a few times (learning which spots pay best)."""
    sp=load()['spots']; tot=sum(c['fights'] for c in sp.values()) or 1; out=[]
    for k,c in sp.items():
        if c['fights']<1: continue
        rate=c['xp']/max(60,c['seconds'])*60; risk=c['lost']/c['fights']
        out.append((rate*(1-2*risk)+explore*math.sqrt(math.log(tot+1)/c["fights"])*.8,k,rate,c['fights']))
    return sorted(out,reverse=True)[:n]
# markers over characters: "!" a quest to take, "?" a quest to hand in
RED=(237,28,36)
def markers(im):
    """[(kind,x,y)] of quest marks on the field picture, x,y the bottom of the mark."""
    import numpy as np
    import sys; sys.path.append(str(B.parent/"guide-deps")); from scipy import ndimage
    a=np.asarray(im)[24:440,:829,:3].astype(int)
    red=(np.abs(a-RED).max(2)<=12); white=(a.min(2)>=245)
    lab,n=ndimage.label(red); out=[]
    for j,sl in enumerate(ndimage.find_objects(lab),1):
        h,w=sl[0].stop-sl[0].start,sl[1].stop-sl[1].start; px=int((lab[sl]==j).sum())
        if not (10<=h<=26 and 3<=w<=20 and 25<=px<=260): continue
        y0,y1,x0,x1=max(0,sl[0].start-3),sl[0].stop+3,max(0,sl[1].start-3),sl[1].stop+3
        if white[y0:y1,x0:x1].sum()<px*.5: continue      # the marks have a white outline
        out.append(('!' if w<=9 else '?',(x0+x1)//2,y1+24))
    return out
