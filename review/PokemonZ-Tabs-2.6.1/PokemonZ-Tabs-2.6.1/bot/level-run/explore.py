"""python explore.py r,u r,u ...: heals, then visits these tiles in order, around the wild Pokemon it can see. Saves the map as it goes."""
import sys; ARGS=sys.argv[1:]; sys.argv=['x','x','0,0']
import trek,hunt,recover,time
from trek import log
s=trek.Trek(); s.settle(); s.fought=0
if s.pos[1]<14: s.go((0,0),0,90); hunt.heal(s)
TOUR=[tuple(map(int,a.split(','))) for a in ARGS]; WAY=[(8,20),(8,39),(7,59),(8,66),(8,80),(8,90),(6,98),(7,106)]      # from the healer to the far forest
todo=list(TOUR); faints=0
def again(why):
    """Back in town or too weak: to the healer, and straight back on the way."""
    global todo,faints
    faints+=1; t=time.time(); g0=todo[0]; log(why); hunt.heal(s); log('recovered in',round(time.time()-t,1),'s')
    todo=[w for w in WAY if w[1]<g0[1]-4]+todo
while todo:
    g=todo[0]
    open('quest-mode','w').close()
    for _ in range(6):
        ok=s.go(g,3,90)
        if ok or not s.fought: break
        s.fought=0
    log('to',g,ok,'now',s.pos,s.labels.get(s.pos),'hp',round(recover.load_hp(),2))
    if s.mapname()=='Tiny Pueblo' and s.pos[1]<14 and g[1]>16:
        if faints>=4: log('fainted too often'); break
        again('woke up in town'); continue
    if recover.load_hp()<.35:
        if faints>=4: log('low health too often'); break
        again('low health'); continue
    todo.pop(0)
s.save(); log('done')
