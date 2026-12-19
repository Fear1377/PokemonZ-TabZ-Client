"""python goroute.py <route> [back]: heal first when in town or weak, then walk a saved route (routes.py), fighting on the way."""
import sys; A=sys.argv[1:]; sys.argv=['x','x','0,0']
import trek,hunt,recover,routes
from trek import log
s=trek.Trek(); s.settle(); s.fought=0
if s.mapname()!='Tiny Pueblo' and recover.load_hp()<.5:
    log('weak out in',s.mapname(),'- back along the route to the healer'); routes.LOW=0; routes.walk(A[0],not(len(A)>1 and A[1]=='back'),s=s,log=log); routes.LOW=.35
if s.mapname()=='Tiny Pueblo' or recover.load_hp()<.5:
    s.go((0,0),0,90); hunt.heal(s); log('healed, hp',round(recover.load_hp(),2))
back=len(A)>1 and A[1]=='back'
for trip in range(6):
    ok=routes.walk(A[0],back,s=s,log=log)
    if ok!="heal": break
    routes.LOW=0; routes.walk(A[0],not back,s=s,log=log); routes.LOW=.35      # back along the same route to the healer
    s.go((0,0),0,90); hunt.heal(s); log('healed, hp',round(recover.load_hp(),2))
s.save(); sys.exit(0 if ok is True else 1)
