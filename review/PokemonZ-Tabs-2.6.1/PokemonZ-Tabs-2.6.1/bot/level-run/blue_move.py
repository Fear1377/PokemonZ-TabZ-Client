from play import *
import fast_io
from precise_hit import foot_cell,grid_origin
from move_footprint import analyse,GRASS_MOVE,SAND_MOVE
def step_into_view(fr,st,record):
    """Nothing can be targeted because trees hide Budew or its opponents: step to the open tile furthest in front."""
    if not st['own'] or len(st['budew'])!=1 or not level_badge.mp_value(fr):return False
    area=analyse(fr,grid_origin(st['budew'][0]));mp=level_badge.mp_value(fr)
    others=st['wild']+st.get('rats',[])
    pts=[p for p in area['movement'] if 0<abs(p['u'])+abs(p['v'])<=mp and p['coverage']>=.80 and fr.getpixel((p['x'],p['y'])) in GRASS_MOVE+SAND_MOVE
         and not any(abs(p['x']-a['x'])<25 and -4<p['y']-a['y']<37 for a in others)]
    if area['aim'] or not pts:return False
    p=max(pts,key=lambda q:(q['y'],-abs(q['x']-480)));fast_io.click(p['x'],p['y']);time.sleep(.9)
    after=level_badge.mp_value(fast_io.snap());record('stepped into view',beforeMP=mp,afterMP=after,point=[p['x'],p['y']]);return after is not None and after<mp
def attempt(fr,st,record,target_foes=None):
    if not st['own'] or not st['battle'] or len(st['budew'])!=1:return 'wait'
    player=st['budew'][0];mp=level_badge.mp_value(fr)
    if mp is None or mp<=0:return 'wait'
    ps=[c for q in (st['wild'] if target_foes is None else target_foes) if (c:=foot_cell(player,q))]
    if not ps:return 'wait'
    occupied={(p[0],p[1]) for p in ps}
    occupied_sprites=st['wild']+st.get('rats',[])+st.get('budew',[])
    # Use the visible blue diamond that minimizes remaining distance to a current enemy.
    prox=lambda u,v:min(abs(u-du)+abs(v-dv) for du,dv,_,_ in ps)
    if prox(0,0)<=1:return 'wait'
    area=analyse(fr,grid_origin(player))
    if area['aim']:return 'wait'
    choices=[]
    for point in area['movement']:
        u,v=point['u'],point['v']
        if (u,v) in occupied or not 0<abs(u)+abs(v)<=mp or prox(u,v)<1 or prox(u,v)>=prox(0,0):continue
        x,y=point['x'],point['y']
        if any(abs(x-a['x'])<25 and -4<y-a['y']<37 for a in occupied_sprites):continue
        if fr.getpixel((x,y)) not in GRASS_MOVE+SAND_MOVE or point['coverage']<.80:continue
        choices.append((prox(u,v),-point['coverage'],x,y))
    if not choices:return 'wait'
    _,_,x,y=min(choices);stamp=str(time.time_ns())
    fast_io.hover(x,y);time.sleep(.12)
    now=fast_io.snap(); st2=state(now);p=st2['budew']
    if len(p)!=1 or not roster(now) or not st2['own'] or level_badge.mp_value(now)!=mp or not abs(p[0]['x']-player['x'])<5:return 'wait'
    if now.getpixel((x,y)) not in GRASS_MOVE+SAND_MOVE:return 'wait'
    save(now,stamp+'-blue-before');fast_io.click_here(x,y)
    for j in range(15):
        time.sleep(.11);aft=fast_io.snap();aftermp=level_badge.mp_value(aft)
        if aftermp is not None and aftermp<mp:
            save(aft,stamp+'-blue-moved')
            record('verified blue move',beforeMP=mp,afterMP=aftermp,point=[x,y],stamp=stamp)
            return 'moved'
    aftermp=mp_label()
    if aftermp is not None and aftermp<mp:
        save(aft,stamp+'-blue-moved');record('verified blue move',beforeMP=mp,afterMP=aftermp,point=[x,y],stamp=stamp);return 'moved'
    save(aft,stamp+'-blue-unchanged');record('no blue move confirmed',beforeMP=mp,afterMP=aftermp,point=[x,y],stamp=stamp);return 'unchanged'
if __name__=='__main__':
    t=time.monotonic();rec=lambda kind,**q: print(json.dumps({'event':kind,**q}),flush=True)
    while time.monotonic()-t<65:
        fr=fast_io.snap();s=state(fr)
        if not s['battle']:break
        if attempt(fr,s,rec)!='wait':break
        time.sleep(.12)
