"""TabZ controller. The WebView2 shell owns the UI and docks the native game."""
import json
import queue
import subprocess as sp
import sys
import threading
import time

from session import HIDDEN, INSTALL, PYTHON, ROOT, Session

MODES = {"One wild battle":"single", "Combat assist":"assist", "Train to level":"level",
         "Find a Pokémon":"species", "Quest sequence":"quests", "Karp Kove to level 10":"kove-10",
         "Three Pidgey wins":"pidgey","Pretty Birdy quest":"pretty-birdy"}
AREAS = {"Mellow Meadow":"meadow","Karp Kove":"kove","Bug Bite Forest":"forest",
         "Blue Nest Pass":"pass","Choose by level":"auto"}
SPECIES = {"Magikarp":"magikarp","Feebas":"feebas","Rattata":"wild_rattata","Bidoof":"bidoof"}
ROLES = {"My Pokémon":"player","Partner":"partner","Both":"both"}
QUESTS = ("Little Rattie's Siblings","Harvest Moon Flowers","Snorlax Hungry!","Bug Problem",
          "Buzz Buzz Good Night","Pretty Birdy")
HINTS = {
    "single":"Walk to the selected area and stop after the first battle.",
    "assist":"Play recognized battle turns only. You control travel.",
    "level":"Travel and battle until you reach your chosen level.",
    "species":"Seek the selected species in its known area. Other encounters can interrupt.",
    "quests":"Complete these quests in story order. Checkpoints belong to this game window.",
    "kove-10":"Travel to Karp Kove and train until level 10.",
    "pidgey":"Travel to Blue Nest Pass and win three Pidgey fights.",
    "pretty-birdy":"Finish Pretty Birdy, including the quest hand-in."
}

def arguments(plan,area,level,species,role,first,last):
    mode=MODES[plan]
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
    if name=="turn":
        return f"Turn {row.get('n','')}  ·  {len(row.get('foes') or [])} opponents"
    if name=="equipped loadout":
        slots=[s.get("name") for s in row.get("slots",[]) if s.get("name") and not s.get("unavailable")]
        return "Moves   " + "  /  ".join(slots)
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
    def __init__(self,shell,send=emit):
        self.shell,self.send=shell,send
        self.run=self.reader=self.frame=self.recorder=None
        self.auto=self.sent=self.ticket=None
        self.retry=self.seen=0
        self.mouse=self.keys=self.paused=False
        self.status="Manual control"
        self.message="Load your character to start."
        self.events=queue.Queue()
        self.previous=self.last_state=self.outcome=None
        self.plan=""

    def note(self,text):
        if text and self.previous!=text:
            self.previous=text
            if self.recorder:
                self.recorder.event(text)
            self.send("activity",text=text[:220],time=time.strftime("%H:%M:%S"))

    def publish(self):
        frame=self.frame or {}
        data=dict(status=self.status,message=self.message,active=bool(self.run),
            ready=bool(frame and not frame.get("processing") and not self.run),
            paused=self.paused,stopping=bool(self.run and self.run.stopping),
            area=frame.get("area"),hp=frame.get("hp"),level=frame.get("level"),
            mouse=self.mouse,keys=self.keys,auto=bool(self.auto),
            reconnect=bool(self.ticket and not self.run and self.sent!=self.ticket))
        if data!=self.last_state:
            self.send("state",**data)
            self.last_state=data

    def monitor(self):
        self.reader=sp.Popen([PYTHON,"-s","-B","-u",ROOT/"ui/observe.py","--managed",f"--shell={self.shell}"],
            cwd=ROOT,stdin=sp.PIPE,stdout=sp.PIPE,stderr=sp.DEVNULL,creationflags=HIDDEN)
        def read(proc):
            for line in proc.stdout:
                try:
                    self.events.put((proc,json.loads(line)))
                except ValueError:
                    continue
        threading.Thread(target=read,args=(self.reader,),daemon=True).start()
        self.retry=time.monotonic()+6

    def observe(self,data):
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
            if self.recorder and self.run and tuple(data["pair"])==self.run.pair:
                self.recorder.add(data)
            self.message=("Turn at 0 · input on hold" if data.get("processing") else
                          "Dialogue open" if data.get("dialog") else "Live")
        elif remaining:
            self.message=(f"One reconnect in {remaining}s. Stop cancels." if self.auto else
                          f"Waiting {remaining}s for BYOND to recover.")
        else:
            self.message=data.get("recovery") or ("Requesting reconnect…" if token and token==self.sent else
                data.get("error","Choose a character in the game."))
        if self.auto and self.ticket==self.auto and not self.run:
            self.reconnect()

    def reconnect(self):
        if self.run or not self.ticket or self.ticket==self.sent:
            return
        self.sent=self.ticket
        self.ticket=self.auto=None
        try:
            self.reader.stdin.write((self.sent+"\n").encode("ascii"))
            self.reader.stdin.flush()
            self.note("Requested a reconnect on this tab.")
        except (OSError,AttributeError,ValueError):
            self.note("Observer unavailable. Reopen the game.")

    def start(self,cmd):
        if self.run or not self.frame or self.frame.get("processing") or time.monotonic()-self.seen>3:
            return
        values=cmd["values"]
        if not isinstance(values,list) or len(values)!=7 or not all(isinstance(v,str) for v in values):
            return
        args=arguments(*values)
        try:
            if cmd.get("record") is True:
                from record_run import Recording
                self.recorder=Recording(ROOT)
                self.recorder.add(self.frame)
            session=Session(self.frame["pair"])
            session.start(args,self.mouse,self.keys)
        except Exception:
            self.finish_recording()
            raise
        self.run=session
        self.plan=MODES[values[0]]
        self.outcome=None
        self.paused=False
        self.status="Connecting…"
        self.note(values[0]+" requested.")

    def finish_recording(self):
        if self.recorder:
            rec,self.recorder=self.recorder,None
            rec.finish()
            self.note("Saved in recordings / "+rec.path.name)

    def stop(self,pause=False):
        self.auto=None
        self.paused=pause
        if self.run:
            self.run.stop()
        self.status="Stopping…" if self.run else "Paused" if pause else "Manual control"
        if not pause:
            self.mouse=self.keys=False

    def command(self,cmd):
        op=cmd.get("op")
        if op=="start":
            self.start(cmd)
        elif op=="reconnect":
            self.reconnect()
        elif op=="stop" or (op=="pause" and self.run):
            self.stop(op=="pause")
        elif op=="locks":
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
        self.note(self.status+". Both input devices are available.")
        self.finish_recording()

    def loop(self):
        def commands():
            try:
                for line in sys.stdin:
                    self.events.put(("cmd",json.loads(line)))
            finally:
                self.events.put(("exit",None))
        threading.Thread(target=commands,daemon=True).start()
        self.send("config",modes=MODES,areas=list(AREAS),species=list(SPECIES),roles=list(ROLES),
                  quests=QUESTS,hints=HINTS,defaults=DEFAULTS)
        try:
            while True:
                try:
                    now=time.monotonic()
                    if (not self.reader or self.reader.poll() is not None) and now>=self.retry:
                        self.monitor()
                    try:
                        source,data=self.events.get(timeout=.1)
                        if source=="exit":
                            break
                        if source=="cmd":
                            self.command(data)
                        elif source is self.reader:
                            self.observe(data)
                    except queue.Empty:
                        pass
                    if self.reader and now>self.retry and now-self.seen>6:
                        self.reader.kill()
                        self.observe({"error":"Waiting for game view…"})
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
            if self.reader and self.reader.poll() is None:
                self.reader.terminate()
            self.finish_recording()


if __name__=="__main__":
    shell=int(sys.argv[1].split("=",1)[1])
    if shell<=0:
        raise SystemExit("Start TabZ with start-dashboard.cmd.")
    Controller(shell).loop()
