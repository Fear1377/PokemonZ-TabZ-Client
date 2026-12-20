"""Read a fresh game frame using the engine's bundled Python and capture code."""
import base64
import ctypes as C
from ctypes import wintypes as W
import io
import queue
import threading
import uuid
import json
import os
from pathlib import Path
import sys
import time

BOT = Path(__file__).resolve().parents[1] / "review" / "PokemonZ-Tabs-2.6.1" / "PokemonZ-Tabs-2.6.1" / "bot"
sys.path[:0] = [str(BOT / "level-run"), str(BOT / "levels")]
from PIL import Image
from tabs_host import Host, p, hd, pid_of, image_of, mine
from game_view import GameUnavailable, RETRY_SECONDS
import native_reconnect

def windows(shell=None):
    matches = []
    from isolation import verify, getdesk, threadid
    verify()
    for f in p.all_windows(getdesk(threadid()),True):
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

def read_game(pair, host, watcher=None, recording=False):
    if mine.IsIconic(p.HANDLE(pair[0])):
        raise RuntimeError("Restore the minimized game to continue.")
    captured=time.monotonic()
    labels, pixels, enabled = host.op_observe()
    if not enabled:
        raise RuntimeError("Close the game dialog to continue.")
    im = Image.frombytes("RGB",(960,608),pixels,"raw","BGRX")
    state = dict(pair=pair, processing=host.zero,external_capture=host.external_capture())
    if watcher is not None:
        import tabs_io
        tabs_io.annotate(im,labels,enabled,captured)
        try:
            state.update(watcher.read(im,host.op_ally_moves()))
        except Exception:
            watcher.reset()
            state.update(actor_confirmed=False,knowledge_error=True,combat="Waiting for control confirmation")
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
    if recording:
        stream=io.BytesIO()
        im.save(stream,"PNG",compress_level=1)
        state["preview"]=base64.b64encode(stream.getvalue()).decode()
    return state

class PendingReconnect:
    """Accept at most one command for a continuous outage in one specific tab."""
    def __init__(self):
        self.reset()

    def reset(self):
        self.ticket = self.result = None
        self.since = 0

    def report(self, host, message, commands, now):
        if self.ticket is None:
            self.ticket = uuid.uuid4().hex
            self.since = now
        remaining = 0 if host.zero else max(0, RETRY_SECONDS - (now-self.since))
        foreground=not getattr(host,"foreground_reconnect",False) or host.in_front()
        while not commands.empty():
            if commands.get_nowait() != self.ticket or remaining or self.result or not foreground:
                continue
            self.result = "Could not reconnect. Reopen the game tab."
            try:
                if native_reconnect.request(host):
                    self.result = "Reconnect requested. Check the game tab and select your character if prompted."
            except (OSError, RuntimeError):
                self.result = "Game tab unavailable. Reopen it before restarting."
        return dict(error=message,disconnected=True,pair=host.attached,remaining=remaining,foreground=foreground,
                    reconnect=None if self.result else self.ticket, recovery=self.result)


def load_observer(report):
    # Loading the scientific libraries and move catalogue can take longer than
    # the six-second frame timeout on Windows. Never publish a playable frame
    # while loading, and bound progress so a genuine hang still recovers.
    finished=threading.Event()
    def progress():
        for _ in range(12):
            if finished.wait(2):return
            report({"error":"Loading move recognition…","initializing":True})
    thread=threading.Thread(target=progress,daemon=True)
    thread.start()
    try:
        from passive_moves import PassiveMoves
        return PassiveMoves
    finally:
        finished.set()
        thread.join()


def watch(once=False, managed=False, shell=None):
    pair=host=None
    watcher=None
    enabled=managed  # Scene confirmation is still needed when move observation is disabled.
    pending=PendingReconnect()
    commands=queue.SimpleQueue()
    recording=threading.Event()
    if managed:
        # OpenBLAS initializes the Windows C runtime while importing SciPy.
        # Do this before another thread blocks on a read from the stdin pipe.
        try:
            observer=load_observer(lambda state:print(json.dumps(state),flush=True))
        except Exception:
            observer=None
        def listen():
            for line in sys.stdin:
                token=line.strip()
                if token=="record-on":
                    recording.set()
                elif token=="record-off":
                    recording.clear()
                else:
                    commands.put(token)
        threading.Thread(target=listen,daemon=True).start()
    while True:
        try:
            found=windows(shell)
            if not found:
                raise RuntimeError("Open a character in PokémonZ Tabs and keep Live view on.")
            if len(found)!=1:
                raise RuntimeError("Multiple game panes visible. Show just the tab you want to use.")
            if pair!=found[0]:
                pair=found[0]
                pending.reset()
                host=Host(None,None,pair)
                host.foreground_reconnect=False  # Picker stays inside the private game view.
                if watcher:
                    watcher.close()
                    watcher=None
                if enabled and observer:
                    try:
                        watcher=observer(pair)
                    except Exception:
                        watcher=None
            state=read_game(pair,host,watcher,recording.is_set())
            if enabled and watcher is None:
                state.update(knowledge_error=True,actor_confirmed=False)
            pending.reset()
        except GameUnavailable as error:
            if watcher:
                watcher.reset()
            state=pending.report(host,str(error),commands,time.monotonic())
        except Exception as error:
            if watcher:
                watcher.reset()
            pending.reset()
            state={"error":str(error)}
        if once:
            state.pop("preview",None)
        print(json.dumps(state),flush=True)
        if once:
            return
        time.sleep(.20 if pair and not state.get("error") else 1.25)

if __name__=="__main__":
    shell=next((int(item[8:]) for item in sys.argv if item.startswith("--shell=")),None)
    watch("--once" in sys.argv, "--managed" in sys.argv, shell)
