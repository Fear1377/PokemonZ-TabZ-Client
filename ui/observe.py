"""Read a fresh game frame using the engine's bundled Python and capture code."""
import base64
import ctypes as C
from ctypes import wintypes as W
import io
import json
from pathlib import Path
import sys
import time

BOT = Path(__file__).resolve().parents[1] / "review" / "PokemonZ-Tabs-2.6.1" / "PokemonZ-Tabs-2.6.1" / "bot"
sys.path[:0] = [str(BOT / "level-run"), str(BOT / "levels")]
from PIL import Image
from tabs_host import Host, p, hd, pid_of, image_of, mine
from game_view import GameUnavailable

def windows():
    matches = []
    for f in p.all_windows(None, True):
        if not p.win_visible(f):
            continue
        title = C.create_unicode_buffer(100)
        p.win_text(f, title, 100)
        if title.value != "PokemonZ Tabs" or Path(image_of(pid_of(f))).name.lower() != "pokemonztabs.exe":
            continue
        for g in p.all_windows(f, False):
            name = C.create_unicode_buffer(64)
            p.win_class(g, name, 64)
            if name.value != "#32770" or not p.win_visible(g):
                continue
            r = W.RECT()
            p.client_rect(g, C.byref(r))
            if (r.right, r.bottom) == (960,608) and Path(image_of(pid_of(g))).name.lower()=="dreamseeker.exe":
                p.win_text(g,title,100)
                if title.value.strip() == "Pokemon Z":
                    matches.append((f,g))
    return matches

def read_game(pair, host):
    if mine.IsIconic(p.HANDLE(pair[0])):
        raise RuntimeError("Restore the minimized game to continue.")
    labels, pixels, enabled = host.op_observe()
    if not enabled:
        raise RuntimeError("Close the game dialog to continue.")
    im = Image.frombytes("RGB",(960,608),pixels,"raw","BGRX")
    state = dict(pair=pair)
    for x,y,value in labels:
        t=value.strip()
        if 845<=x<=880 and 58<=y<=72 and t:
            state['area']=t
        elif 590<=x<=625 and 570<=y<=600 and t.startswith("Lv.") and t[3:].strip().isdigit():
            state['level']=int(t[3:])
        elif 605<=x<=630 and 468<=y<=484 and t.isdigit():
            state['hp']=int(t)
        elif t=="Ok" and x<400 and 370<=y<=445:
            state["dialog"]=True
    # Transfer the full game view to the dashboard in memory only.
    stream=io.BytesIO()
    im.save(stream,"PNG",compress_level=1)
    state["preview"]=base64.b64encode(stream.getvalue()).decode()
    return state

def watch(once=False):
    pair=host=None
    while True:
        try:
            found=windows()
            if not found:
                raise RuntimeError("Open a character in PokémonZ Tabs and keep Live view on.")
            if len(found)!=1:
                raise RuntimeError("Multiple game panes visible. Show just the tab you want to use.")
            if pair!=found[0]:
                pair=found[0]
                host=Host(None,None,pair)
            state=read_game(pair,host)
        except GameUnavailable as error:
            state={"error":str(error),"disconnected":True}
        except Exception as error:
            state={"error":str(error)}
        if once:
            state.pop("preview",None)
        print(json.dumps(state),flush=True)
        if once:
            return
        time.sleep(.20 if pair and not state.get("error") else 1.25)

if __name__=="__main__":
    watch("--once" in sys.argv)
