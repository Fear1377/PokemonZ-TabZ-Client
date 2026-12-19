"""Resume from the Tiny Pueblo healer and return to Mellow Meadow on a verified respawn."""
from play import *
import fast_io
def same(a,b,box):
    return np.mean(np.abs(np.asarray(a.crop(box),dtype=float)-np.asarray(b.crop(box),dtype=float)))<3
def applicable(im):
    hud=im.info.get("hud")
    if hud is not None:
        if not hud.get("ok"):
            return False
        if hud.get("map"):
            return hud["map"]=="Tiny Pueblo"
    ref=Image.open(b/'locked.png').convert('RGB')
    if hud is not None:return same(im,ref,(855,65,958,81))
    return same(im,ref,(0,375,395,443)) and same(im,ref,(855,65,958,81))
HEALED={"all done! be safe from now on!","all done! please, come back again any time!",
        "all done! please, come back again anytime!"}

def healer_button():
    """Return the verified in-game acknowledgement, never an unrelated OK."""
    rows=[(x,y,text.strip()) for x,y,text in tabs_io.call("labels") if text.strip()]
    words=[text for x,y,text in rows if x<40 and 370<=y<=384]
    options=[(x,y,text) for x,y,text in rows if 240<=x<430 and 340<=y<=446]
    if len(words)!=1 or " ".join(words[0].casefold().split()) not in HEALED:
        return None
    if len(options)!=1:
        return None
    x,y,label=options[0]
    if 248<=x<=262 and 370<=y<=385 and label=="Ok":
        return x+64,y+34
    return None


def cleared(frame):
    hud=frame.info.get("hud",{})
    return (hud.get("map")=="Tiny Pueblo" and not hud.get("ok")
            and frame.info.get("game_window_active",True) and not roster(frame))

def heal_and_return():
    im=fast_io.snap()
    if not applicable(im):return False
    if TABS:
        point=healer_button()
        if point is None:
            return False
        # An inactive embedded Button can accept BM_CLICK without triggering
        # its handler. Only retry with mouse messages if the exact prompt remains.
        if press_button("Ok"):
            for _ in range(8):
                time.sleep(.15)
                if cleared(fast_io.snap()):
                    save_hp(1)
                    return True
        if healer_button()!=point:
            return False
        fast_io.click(*point)
    elif not press("Ok",6):return False
    for _ in range(20):
        time.sleep(.20)
        frame=fast_io.snap()
        if (cleared(frame) if TABS else not applicable(frame)):break
    else:return False
    save_hp(1)
    if TABS:
        # Let the caller plan from the newly observed tile to the selected zone.
        return True
    for k,t in ([('Left',.56),('Down',.56)]*4)+[('Right',.3),('Down',1.05),('Left',1.8),('Down',1.1),('Left',1.4)]:
        move(k,t)
    im=fast_io.snap();save(im,'return-from-healer')
    return True
def in_town(im):
    """Tiny Pueblo map label, with or without the healer dialog open."""
    if im.info.get("hud",{}).get("map"):
        return im.info["hud"]["map"]=="Tiny Pueblo"
    return same(im,Image.open(b/'locked.png').convert('RGB'),(855,65,958,81))
def walk_from_town(seconds=90,trace=None):
    """Walk west out of Tiny Pueblo into Mellow Meadow from any spot in the square (login or healer)."""
    import seek
    def view(im):return np.asarray(im.crop((60,90,840,440)).resize((195,88)),dtype=float)
    end=time.monotonic()+seconds;south=True;stuck=0;keys=('Left','Down');n=0
    while time.monotonic()<end:
        im=fast_io.snap()
        if trace is not None:trace.append(im)
        if roster(im):return True
        if seek.same_field(im):
            if TABS:return True
            for q in ('Left','Down')*7:   # go well inside, so the search does not drift back over the border
                fast_io.move(q,.5 if q=='Left' else .42);time.sleep(.08)
                if roster(fast_io.snap()):break
            return True
        if not in_town(im):return False
        before=view(im);k=keys[n%2];n+=1
        fast_io.move(k,.32);time.sleep(.22)
        if np.mean(np.abs(view(fast_io.snap())-before))>2.5:stuck=0;continue
        stuck+=1
        if stuck<2:continue
        # Blocked both ways: slide along the trees, due south first and then north if that fails too.
        for q,t in (('Right',.34),('Down',.34),('Down',.3)) if south else (('Up',.5),('Left',.5),('Up',.3)):
            fast_io.move(q,t);time.sleep(.12)
        stuck+=1
        if stuck>7:south=not south;stuck=0
    return False

HP=b/'budew-hp.json'
def save_hp(share):HP.write_text(json.dumps(dict(hp=round(float(share),3))))
def load_hp():
    """Budew's HP share after its last fight. It does not recover between fights."""
    try:return float(json.loads(HP.read_text())['hp'])
    except (OSError,ValueError,KeyError):return 1.0
def healer_house(im):
    """Left and top edge of Happiny's pink house, in daylight or at night."""
    a=np.asarray(im,dtype=float)[22:446];r,g,q=a[...,0],a[...,1],a[...,2]
    m=(r>60)&(r>1.25*g)&(q>g)&(r>1.12*q);m[:70,845:]=False
    c=m.reshape(53,8,120,8).sum((1,3))>=20;seen=set();best=[]
    for seed in zip(*np.nonzero(c)):
        if seed in seen:continue
        todo=[seed];seen.add(seed);blob=[]
        while todo:
            y,x=todo.pop();blob.append((y,x))
            for n in [(y+i,x+j) for i in (-1,0,1) for j in (-1,0,1)]:
                if 0<=n[0]<53 and 0<=n[1]<120 and n not in seen and c[n]:seen.add(n);todo.append(n)
        if len(blob)>len(best):best=blob
    if not 60<=len(best)<=130:return None
    return int(min(x for _,x in best)*8),int(min(y for y,_ in best)*8+22)
def press(button,tries):
    """Press a button of the open game dialog; the dialog can take several seconds to appear."""
    end=time.monotonic()+tries*.5
    while time.monotonic()<end:      # as long as before, but looking ten times a second
        if press_button(button):return True
        time.sleep(.1)
    return False
def heal_trip(seconds=110,trace=None):
    """Walk from the meadow to Happiny's Heal Center, heal, and walk back."""
    import seek
    def view(im):return np.asarray(im.crop((60,90,840,440)).resize((195,88)),dtype=float)
    end=time.monotonic()+seconds;n=0;stuck=0;asked=0
    while time.monotonic()<end:
        im=fast_io.snap()
        if trace is not None:trace.append(im)
        if roster(im):return False
        box=healer_house(im) if in_town(im) else None
        if box:
            dx,dy=box[0]-440,box[1]-110
            if abs(dx)<=52 and abs(dy)<=26:
                if asked>=3:return False
                asked+=1;fast_io.click(box[0]+30,box[1]+86);time.sleep(1.0)
                if press('Yes',4) and press('Ok',14):
                    save_hp(1);time.sleep(.5);focus();time.sleep(.4);walk_from_town();return True
                focus();time.sleep(.4);continue
            right,up=(dx/32+dy/16)/2,(dx/32-dy/16)/2
            k,m=max((('Right',right),('Left',-right),('Up',up),('Down',-up)),key=lambda q:q[1])
        else:k,m=('Right','Up')[n%2],3
        n+=1;before=view(im);fast_io.move(k,min(.5,max(.09,(m-.4)*.145)));time.sleep(.2)
        if np.mean(np.abs(view(fast_io.snap())-before))>2.5:stuck=0;continue
        stuck+=1
        if stuck>=2:   # blocked: slide south around the trees, or to either side near the house
            for q,t in ((('Down',.3),('Right',.45)) if stuck%4<2 or not box else (('Left',.3),('Down',.3))):fast_io.move(q,t);time.sleep(.1)
    return False
