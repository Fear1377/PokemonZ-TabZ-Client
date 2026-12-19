"""Keeps the move panel on page 1 (Attack, Absorb, Growth, Mega Drain); the fight code clicks those places."""
import time,tabs_io as t
def page():
    return next((s.strip() for x,y,s in t.call('labels') if 935<x<960 and 495<y<530 and s.strip().isdigit()),None)
def fix():
    for i in range(6):
        p=page()
        if p in ('1',None): return p
        t.click(952,530); time.sleep(.5)
    return page()
if __name__=='__main__': print(page(),fix())
