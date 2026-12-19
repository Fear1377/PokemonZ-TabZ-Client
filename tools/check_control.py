"""Exercise decision invariants against generated labels. No game connection or input."""
from pathlib import Path
from time import perf_counter_ns
import json
import sys

root=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(next(root.glob("review/*/*/bot/levels"))))
from scene_state import SceneTracker, Detection, ActionLease
from action_policy import legal_aims, dispatch


def check(mode):
    now=1.
    tracker=SceneTracker(clock=lambda:now)
    elapsed=[]
    counts=dict(actionable=0,correct=0,wrong=0,missed=0,switches=0,ambiguous=0,held=0)
    offsets=[(1,0),(0,-1),(-1,0),(0,1)]
    def read():
        nonlocal now
        now+=.03
        return tracker.update(captured=now,window=1,area="fixture",mode=mode,turn=i//4,
                              owner=owner,units=units,layout=((slot,"silverwind",5,False),) if battle else (),
                              resources=(12,3,40))
    battle=mode=="battle"
    for i in range(120):
        switch=i%4==0 and 0<i<100
        slot=i%4
        owner="ally" if battle and (i//4)%2 else "me"
        binding="unit-"+str((i//4)%3)
        enemy=offsets[slot]
        party=offsets[(slot+1)%4]
        ambiguous=i>=100
        units=[Detection((0,0),"friendly",binding,owner,binding,True),
               Detection(party,"friendly","party",positive=True),
               Detection(enemy,"hostile","opponent",positive=True)]
        if ambiguous:
            if i%2:
                units.append(Detection(enemy,"friendly","crossing",positive=True))
            else:
                units[-1]=Detection(enemy,"unknown","unlabeled")
        start=perf_counter_ns()
        first=read()
        if switch:
            counts["switches"]+=1
            if first.actor:raise AssertionError("new actor accepted on first frame")
        scene=read()
        painted=set(offsets)|{(0,0)}
        choices=legal_aims(scene,painted=painted,visible=painted)
        sink=[]
        if choices:
            tile=choices[0].tile
            lease=ActionLease.issue(scene,slot if battle else None,"silverwind" if battle else "",tile)
            fresh=read()
            dispatch(lease,fresh,True,lambda:sink.append((fresh.actor.unit.binding,tile)),clock=lambda:now)
        elapsed.append((perf_counter_ns()-start)/1e6)
        if ambiguous:
            counts["ambiguous"]+=1
            counts["held"]+=int(not sink)
        else:
            counts["actionable"]+=1
            counts["missed"]+=int(not sink)
            counts["correct"]+=int(sink==[(binding,enemy)])
        if sink and (ambiguous or sink!=[(binding,enemy)]):
            counts["wrong"]+=1
            raise AssertionError("unsafe test dispatch")
    counts["policy_p95_ms"]=round(sorted(elapsed)[113],3)
    return counts


if __name__=="__main__":
    print(json.dumps(dict(source="Synthetic tracks only. No vision, game or live control.",field=check("field"),
                          battle=check("battle")),indent=2))
