"""Dialog helper: what the character on screen is saying and which buttons it offers."""
import time,tabs_io as t
def dialog():
    l=t.call('labels')
    btn=[(x,y,s.strip()) for x,y,s in l if s.strip() and x>=240 and x<430 and 340<=y<=446 and s.strip() not in('',)]
    txt=[s for x,y,s in l if x<40 and 370<=y<=384]
    if not btn:
        try:
            evolution=t.call("evolution")
        except RuntimeError as error:
            if "op_evolution" not in str(error):
                raise
        else:
            if evolution:
                return evolution
    return (txt[0].strip() if txt else None),[b[2] for b in btn]
def run(choose=None,limit=12,wait=2.4):
    """Read a whole conversation, pressing on until it ends. choose(text,buttons) picks a button when there are several."""
    out=[];quiet=0
    for _ in range(int(limit*(wait/.1+2))):
        x,b=dialog()
        if not b:
            quiet+=1
            if quiet>wait/.1: break
            time.sleep(.1); continue
        quiet=0; pick=b[0] if len(b)==1 else (choose or (lambda x,b:None))(x,b)
        print('SAYS',repr(x),b,'->',pick,flush=True); out.append(x)
        if not pick: return out
        t.call('press_dialog',pick)
        for _ in range(9):      # until the next text is there
            time.sleep(.1)
            if dialog()!=(x,b): break
    return out
