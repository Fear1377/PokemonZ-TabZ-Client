"""Private desktop controller. The interactive shell receives pixels and status only."""
import json
import os
import queue
import re
import subprocess as sp
import sys
from pathlib import Path
import threading
import time

from session import HIDDEN, INSTALL, MOVE_DB, PYTHON, ROOT, Session

MODES = {"One wild battle":"single", "Combat assist":"assist", "Train to level":"level",
         "Find a Pokémon":"species", "Quest sequence":"quests", "Karp Kove to level 10":"kove-10",
         "Three Pidgey wins":"pidgey","Pretty Birdy quest":"pretty-birdy",
         "Walk through Blue Nest Pass":"shore", "Wave Rider (experimental)":"wave-rider"}
AREAS = {"Mellow Meadow":"meadow","Karp Kove":"kove","Bug Bite Forest":"forest",
         "Blue Nest Pass":"pass","Choose by level":"auto"}
SPECIES = {"Magikarp":"magikarp","Feebas":"feebas","Rattata":"wild_rattata","Bidoof":"bidoof",
           "Paras":"paras","Weedle":"weedle","Nincada":"nincada","Wurmple":"wurmple",
           "Ledyba":"ledyba","Kricketot":"kricketot","Pidgey":"pidgey"}
ROLES = {"My Pokémon":"player","Partner":"partner","Both":"both"}
QUESTS = ("Little Rattie's Siblings","Harvest Moon Flowers","Snorlax Hungry!","Bug Problem",
          "Buzz Buzz Good Night","Pretty Birdy")
HINTS = {
    "single":"Walk to the selected area and stop after the first battle.",
    "shore":"Walk through Blue Nest Pass toward the far beach. Fight only when interrupted. Stop if the route or a win is uncertain.",
    "assist":"Play recognized battle turns only. You control travel.",
    "level":"Travel and battle until you reach your chosen level.",
    "species":"Seek the selected species in its known area. Other encounters can interrupt.",
    "wave-rider":"Continue from Pretty Birdy via Lapras, or resume Wave Rider in Coral Reef. Check the journal if paused.",
    "quests":"Complete these quests in story order. Checkpoints belong to this game window.",
    "kove-10":"Travel to Karp Kove and train until level 10.",
    "pidgey":"Travel to Blue Nest Pass and win three Pidgey fights.",
    "pretty-birdy":"Finish Pretty Birdy, including the quest hand-in."
}

def arguments(plan,area,level,species,role,first,last):
    mode=MODES[plan]
    if mode=="wave-rider":
        return ["--mode","quests","--quest-from","5","--quest-to","5","--continue-story","--survey-from","Lapras"]
    if mode=="shore":
        return ["--mode","level","--one-fight","--area","north-shore"]
    if mode=="single":
        return ["--mode","level","--one-fight","--area",AREAS[area]]
    args=["--mode",mode]
    if mode=="level":
        if not level.isdecimal() or not 1<=int(level)<=100:
            raise ValueError("Enter a target level from 1 to 100.")
        args+=["--area",AREAS[area],"--target-level",level]
    if mode=="species":
        args+=["--species",SPECIES[species]]
    if mode=="assist":
        args+=["--assist-roles",ROLES[role]]
    if mode=="quests":
        if QUESTS.index(first)>QUESTS.index(last):
            raise ValueError("The first quest must come before the last one.")
        args+=["--quest-from",str(QUESTS.index(first)),"--quest-to",str(QUESTS.index(last))]
    return args

def describe(row):
    name=row.get("msg") or row.get("event") or ""
    if name=="decision":
        def code(key):
            value=str(row.get(key) or "unknown")
            return value if re.fullmatch("[A-Za-z0-9:._-]{1,60}",value) else "unknown"
        return " · ".join(code(key) for key in ("actor","move_id","ready","reason"))
    if name=="turn":
        return f"Turn {row.get('n','')}  ·  {len(row.get('foes') or [])} opponents"
    if name=="equipped loadout":
        slots=[s.get("name") for s in row.get("slots",[]) if s.get("name") and not s.get("unavailable")]
        extra=", ".join(row.get("learnedUnequipped") or ())
        return "Moves   " + "  /  ".join(slots) + (f"   ·   Learned but unequipped   {extra}" if extra else "")
    if name in ("quest progress","quest synchronized"):
        return f"{row.get('quest','Quest')}   ·   {row.get('progress',0)}/{row.get('total','?')}   ·   {row.get('phase','')}"
    if name=="turn-in verified":
        return f"Turn-in verified   ·   {row.get('quest','Quest')}"
    if name in ("approaching field contact","confirmed wild marker"):
        return f"Approaching   ·   {row.get('species','wild Pokémon')}"
    if name=="equipped move spent PP awaiting effect":
        return f"{row.get('move','Move')} used PP   ·   Waiting for an effect"
    if name=="confirmed equipped move":
        return f"Hit confirmed   ·   {row.get('move','Move')}"
    if name=="movement":
        return f"Walking   {row.get('tile')}  →  {row.get('destination')}"
    if name=="world route batch":
        return f"Walked {row.get('direction')}   {row.get('source')}  →  {row.get('tile')}"
    if name=="field target selected":
        return f"{row['area']}   ·   Wild target at {row['point']}"
    if name.startswith("fight ") and "xpGained" in row:
        return name.capitalize() + (f"   ·   {row['xpGained']} XP" if row.get("xpGained") else "")
    if name in ("combat profile","scene","partner health") or not name:
        return ""
    detail=row.get("error") or row.get("move") or row.get("reason") or ""
    return f"{name[0].upper()+name[1:]}  {detail}".strip()[:180]



DEFAULTS=[next(iter(MODES)),next(iter(AREAS)),"30",next(iter(SPECIES)),"Both",QUESTS[0],QUESTS[-1]]


def emit(kind,**fields):
    print(json.dumps(dict(kind=kind,**fields)),flush=True)


class Controller:
    def __init__(self,shell,send=emit,fixture=False):
        self.shell,self.send=shell,send
        self.run=self.reader=self.frame=self.recorder=None
        self.preview_retry=0
        self.auto=self.sent=self.ticket=None
        self.retry=self.seen=0
        self.reconnect_at=None
        self.reconnect_failed=False
        self.mouse=self.keys=self.paused=False
        self.status="Manual control"
        self.message="Load your character to start."
        self.events=queue.Queue()
        self.previous=self.last_state=self.outcome=None
        self.plan=""
        self.fixture=fixture
        self.control_lost=threading.Event()
        self.generation=0
        self.rebind=False
        self.values=DEFAULTS.copy()
        self.record=self.evolve=self.bosses=False
        self.starting=None
        self.port=None

    def signal_loss(self):
        # Called by the input pipe reader before processing queued UI commands.
        self.control_lost.set()
        session=self.run or self.starting
        if session:
            session.revoke()

    def disconnect_reader(self):
        reader,self.reader=self.reader,None
        if reader and reader.poll() is None:
            reader.terminate()
            try:
                reader.wait(timeout=1)
            except sp.TimeoutExpired:
                reader.kill()
        self.retry=self.seen=0

    def suspend(self):
        self.signal_loss()
        self.disconnect_reader()
        self.frame=self.auto=self.sent=self.ticket=None
        self.mouse=self.keys=False
        self.rebind=self.paused=True
        self.status="Paused · dashboard interrupted"
        self.message="Waiting for control confirmation."
        if self.run:
            self.run.close()
            self.run=None
        self.finish_recording()

    def handshake(self,cmd):
        if cmd["generation"]<=self.generation:
            return
        self.generation=cmd["generation"]
        if cmd.get("recovery"):
            self.suspend()
        self.last_state=None
        self.control_lost.clear()
        self.send("config",modes=MODES,areas=list(AREAS),species=list(SPECIES),roles=list(ROLES),
                  quests=QUESTS,hints=HINTS,defaults=self.values,record=self.record,evolve=self.evolve,bosses=self.bosses,
                  generation=self.generation,recovery=self.rebind)

    def playable(self):
        return bool(self.frame and not self.run and not self.frame.get("processing")
                    and not self.control_lost.is_set() and not self.fixture
                    and (not self.rebind or self.frame.get("actor_confirmed"))
                    and time.monotonic()-self.seen<=3)

    def note(self,text):
        if text and self.previous!=text:
            self.previous=text
            if self.recorder:
                self.recorder.event(text)
            self.send("activity",text=text[:220],time=time.strftime("%H:%M:%S"))

    def publish(self):
        frame=self.frame or {}
        data=dict(status=self.status,message=self.message,active=bool(self.run),
            ready=self.playable(),combat=frame.get("combat",""),knowledge_error=bool(frame.get("knowledge_error")),
            paused=self.paused,stopping=bool(self.run and self.run.stopping),
            area=frame.get("area"),hp=frame.get("hp"),level=frame.get("level"),
            mouse=self.mouse,keys=self.keys,auto=bool(self.auto),
            reconnect=bool(self.ticket and not self.run and self.sent!=self.ticket))
        if data!=self.last_state:
            self.send("state",**data)
            self.last_state=data

    def monitor(self):
        self.reader=sp.Popen([PYTHON,"-s","-B","-u",ROOT/"ui/observe.py","--managed",f"--shell={self.shell}"],
            cwd=ROOT,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=HIDDEN|sp.BELOW_NORMAL_PRIORITY_CLASS,
            env=dict(os.environ,PZ_MOVE_DB=str(MOVE_DB),PZ_MOVE_WRITER="observer",PZ_CLIENT="tabs",
                     OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1"))
        def read(proc):
            for line in proc.stdout:
                try:
                    self.events.put((proc,json.loads(line)))
                except ValueError:
                    continue
        threading.Thread(target=read,args=(self.reader,),daemon=True).start()
        self.retry=time.monotonic()+6

    def observe(self,data):
        if self.control_lost.is_set():
            return
        self.seen=time.monotonic()
        valid=data.get("pair") and (data.get("area") or data.get("level"))
        self.frame=data if valid else None
        token=data.get("reconnect")
        if token!=self.auto:
            self.auto=None
        remaining=int(data.get("remaining",0)+.999)
        self.ticket=token if not remaining and token!=self.sent else None
        if self.run and not self.run.stopping and (not valid or tuple(data["pair"])!=self.run.pair):
            same=tuple(data.get("pair",()))==self.run.pair
            self.stop()
            if same and token and not self.run.takeover.is_set():
                self.auto=token
            self.note(data.get("error","Game view changed.")+" Control returned to you.")
        if valid:
            self.reconnect_at=None
            self.reconnect_failed=False
            if self.recorder and self.run and tuple(data["pair"])==self.run.pair:
                if "preview" in data:
                    self.recorder.add(data)
                elif self.seen>=self.preview_retry:
                    # A replacement reader starts with frame delivery disabled.
                    self.request_preview()
            self.message=("Waiting for another app to release the pointer" if data.get("external_capture") and self.run else
                          "Turn at 0 · input on hold" if data.get("processing") else
                          "Waiting for control confirmation" if self.rebind and not data.get("actor_confirmed") else
                          "Dialogue open" if data.get("dialog") else "Live")
        elif remaining:
            self.message=(f"One reconnect in {remaining}s. Stop cancels." if self.auto else
                          f"Waiting {remaining}s for BYOND to recover.")
        else:
            self.message=data.get("recovery") or ("Requesting reconnect…" if token and token==self.sent else
                data.get("error","Choose a character in the game."))
        if (not valid and data.get("disconnected") and self.reconnect_at is not None
                and time.monotonic()-self.reconnect_at>=20):
            self.reconnect_failed=True
            self.message="Still disconnected. Reconnect again to reopen the launcher and sign in."
        if self.auto and self.ticket==self.auto and not self.run:
            if data.get("foreground",True):
                self.reconnect()
            else:
                self.message="Return to TabZ to reconnect. Stop cancels."

    def reconnect(self):
        if self.control_lost.is_set() or self.run or not self.ticket or self.ticket==self.sent:
            return
        self.sent=self.ticket
        self.ticket=self.auto=None
        try:
            self.reader.stdin.write((self.sent+"\n").encode("ascii"))
            self.reader.stdin.flush()
            self.reconnect_at=time.monotonic()
            self.note("Requested a reconnect on this tab.")
        except (OSError,AttributeError,ValueError):
            self.note("Observer unavailable. Reopen the game.")

    def request_preview(self):
        self.preview_retry=time.monotonic()+2
        if self.reader:
            try:
                self.reader.stdin.write(b"record-on\n")
                self.reader.stdin.flush()
            except (OSError,ValueError):
                self.note("Waiting for the game reader to resume recording.")

    def start(self,cmd):
        if not self.playable():
            return
        if self.port and (self.port.menu or self.port.view!=self.port.board or
                          tuple(self.frame["pair"])!=(self.port.form,self.port.board) or
                          time.monotonic()-self.port.fresh>1):
            self.note("Wait for the live game view before starting.")
            return
        values=cmd["values"]
        if not isinstance(values,list) or len(values)!=7 or not all(isinstance(v,str) for v in values):
            return
        args=arguments(*values)
        self.values,self.record,self.evolve,self.bosses=values,*(cmd.get(k) is True for k in ("record","evolve","bosses"))
        try:
            if cmd.get("record") is True:
                from record_run import Recording
                self.recorder=Recording(ROOT)
                self.request_preview()
            session=Session(self.frame["pair"])
            self.starting=session
            if self.control_lost.is_set():
                raise RuntimeError("Dashboard interrupted.")
            session.start(args,self.mouse,self.keys,self.evolve,self.bosses)
            self.run=session
        except Exception:
            self.finish_recording()
            raise
        finally:
            self.starting=None
        self.rebind=False
        self.plan=MODES[values[0]]
        self.outcome=None
        self.paused=False
        self.status="Connecting…"
        self.note(values[0]+" requested.")

    def finish_recording(self):
        if self.recorder:
            rec,self.recorder=self.recorder,None
            if self.reader:
                try:
                    self.reader.stdin.write(b"record-off\n")
                    self.reader.stdin.flush()
                except (OSError,ValueError):
                    pass
            if rec.finish():
                self.note("Saved in recordings / "+rec.path.name)
            else:
                self.note("Incomplete recording. Check the event log in recordings / "+rec.path.stem+".txt")

    def stop(self,pause=False):
        self.auto=None
        self.paused=pause
        if self.run:
            self.run.stop()
        self.status="Stopping…" if self.run else "Paused" if pause else "Manual control"
        if not pause:
            self.mouse=self.keys=False

    def game_action(self,op):
        # Stop the trainer before a manual action can change its target. Let
        # the observer start fresh so old reconnect tickets cannot fire later.
        self.auto=self.ticket=self.sent=None
        self.paused=self.mouse=self.keys=False
        self.status="Manual control"
        if self.run:
            self.run.close()
            self.run=None
        self.finish_recording()
        self.frame=None
        self.disconnect_reader()
        with self.port.lock:
            self.port.release()
        if self.control_lost.is_set():
            return
        args=getattr(self,"launch_args",())
        try:
            if op=="restart" or (op=="reconnect" and self.reconnect_failed):
                message=self.port.restart(args)
                self.reconnect_at=None
                self.reconnect_failed=False
            elif op=="reconnect":
                message=self.port.manual_reconnect(args)
                self.reconnect_at=time.monotonic()
            elif op=="signout":
                message=self.port.signout()
            elif op=="realign":
                message=self.port.realign()
            else:
                message=self.port.toggle_menu()
        except (OSError,RuntimeError):
            message="Game action unavailable. Try Restart game from Game menu."
        self.note(message)
        self.send("notice",text=message)

    def command(self,cmd):
        op=cmd.get("op")
        if op=="suspend":
            if self.port:
                with self.port.lock:self.port.release()
            self.suspend()
        elif op=="hello":
            self.handshake(cmd)
        elif self.control_lost.is_set() or cmd.get("generation",0)!=self.generation:
            return
        elif self.port and op=="open":
            try:self.port.open(getattr(self,"launch_args",()))
            except (OSError,RuntimeError):
                self.port.last=None
                self.port.report("Unable to start the isolated game. Check your installation.")
        elif self.port and op in ("menu","restart","signout","realign","reconnect"):
            self.game_action(op)
        elif self.port and op=="closeNews":
            if not self.port.close_news(cmd.get("token")):
                self.send("notice",text="The game view changed. Check the current window.")
        elif self.port and op=="input":
            self.port.input(cmd,self.run.guard if self.run else None)
        elif op=="settings":
            values=cmd.get("values")
            if isinstance(values,list) and len(values)==7 and all(isinstance(v,str) and len(v)<100 for v in values):
                self.values,self.record,self.evolve,self.bosses=values,*(cmd.get(k) is True for k in ("record","evolve","bosses"))
        elif op=="start":
            self.start(cmd)
        elif op=="reconnect":
            self.reconnect()
        elif op=="stop" or (op=="pause" and self.run):
            self.stop(op=="pause")
        elif op=="locks":
            if self.port:
                with self.port.lock:self.port.release()
            self.mouse,self.keys=cmd.get("mouse") is True,cmd.get("keys") is True
            if self.run and self.run.guard:
                self.run.guard.set_locked(self.mouse,self.keys)

    def poll(self):
        session=self.run
        if session is None:
            return
        code=session.poll()
        for row in session.events():
            if row.get("msg") in ("fight won","fight lost","fight unresolved"):
                self.outcome=row["msg"].capitalize()
            self.note(describe(row))
        if code is None:
            if not session.stopping and (session.directory/"host.json").exists():
                self.status="Trainer active"
            return
        stopped=session.stopping is not None
        session.close()
        self.run=None
        if not self.paused:
            self.mouse=self.keys=False
        self.status=("Paused" if self.paused else "Manual control") if stopped else (
            "Finished" if code==0 else f"Stopped · code {code}")
        if not stopped and not code and self.plan=="single":
            self.status=self.outcome or "No battle confirmed"
        if self.plan=="shore" and not stopped:
            self.status="North shore reached" if code==0 else "Travel paused · check the map"
        self.note(self.status+". Both input devices are available.")
        self.finish_recording()

    def loop(self):
        self.control_lost.set()
        def commands():
            try:
                for line in sys.stdin:
                    cmd=json.loads(line)
                    if cmd.get("op")=="suspend":
                        self.signal_loss()
                    self.events.put(("cmd",cmd))
            finally:
                self.signal_loss()
                self.events.put(("exit",None))
        threading.Thread(target=commands,daemon=True).start()
        try:
            while True:
                try:
                    now=time.monotonic()
                    if (not self.fixture and not self.control_lost.is_set() and
                            (not self.reader or self.reader.poll() is not None) and now>=self.retry):
                        self.monitor()
                    try:
                        source,data=self.events.get(timeout=.1)
                        if source=="exit":
                            break
                        if source=="dock":
                            if not data.get("attached") and self.run:self.stop()
                            self.send("dock",**data)
                        elif source=="port_error":
                            # Stop this failed worker so the shell can offer a fresh sandbox.
                            self.suspend()
                            break
                        elif source=="cmd":
                            self.command(data)
                        elif source is self.reader:
                            self.observe(data)
                    except queue.Empty:
                        pass
                    if self.reader and now>self.retry and now-self.seen>6:
                        self.reader.kill()
                        self.observe({"error":"Waiting for game view…"})
                    if not self.control_lost.is_set():
                        self.poll()
                        self.publish()
                except (BrokenPipeError,EOFError):
                    break
                except Exception as error:
                    if self.run:
                        self.run.close()
                        self.run=None
                    self.finish_recording()
                    self.status="Needs attention"
                    self.note(str(error))
                    self.publish()
        finally:
            if self.run:
                self.run.close()
            self.disconnect_reader()
            self.finish_recording()
            if self.port:self.port.close()


def main(args):
    from isolation import verify
    from game_port import Port
    verify()
    if not re.fullmatch(r"TabZView_[a-f0-9]{32}",args[0]):
        raise RuntimeError("Invalid view channel.")
    fixture=len(args)>1 and args[1]=="--fixture"
    probe=len(args)>1 and args[1]=="--launcher-test"
    if probe:
        import tempfile
        profile=Path(tempfile.gettempdir()).resolve()/("TabZ-test-"+os.environ["TABZ_TEST_ID"])
        if profile!=Path(os.environ["TABZ_TEST_PROFILE"]).resolve() or not profile.is_dir():
            raise RuntimeError("Private test profile missing.")
        profile=profile/"launcher"
        profile.mkdir()
        os.environ.update(LOCALAPPDATA=str(profile),APPDATA=str(profile))
    client=Controller(0,fixture=fixture)
    exe=Path(args[2]) if fixture else INSTALL/"PokemonZTabs.exe"
    client.port=Port("Local\\"+args[0],exe,lambda kind,**fields:client.events.put((kind,fields)),fixture)
    if probe:
        client.launch_args=("--data",str(profile))
        client.port.prepare_address=False
    client.loop()


if __name__=="__main__":
    raise SystemExit("Use start-dashboard.cmd.")
