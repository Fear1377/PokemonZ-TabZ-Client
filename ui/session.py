"""Own the trainer process tree independently of the launcher and the game."""
import ctypes as C
from ctypes import wintypes as W
import json
import os
from pathlib import Path
import subprocess as sp
import threading
import time
import uuid
from input_guard import InputGuard

ROOT = Path(__file__).resolve().parents[1]
INSTALL = ROOT / "review" / "PokemonZ-Tabs-2.6.1" / "PokemonZ-Tabs-2.6.1"
BOT = INSTALL / "bot"
PYTHON = BOT / "python/python.exe"
RUN = BOT / "level-run"
STORE = Path(os.environ["LOCALAPPDATA"]) / "PokemonZFastRun"
MOVE_DB = STORE / "knowledge" / "moves.sqlite3"
HIDDEN = sp.CREATE_NO_WINDOW

class Limits(C.Structure):
    _fields_ = [('process', C.c_longlong), ('job', C.c_longlong), ('flags', W.DWORD),
                ('min', C.c_size_t), ('max', C.c_size_t), ('count', W.DWORD),
                ('affinity', C.c_size_t), ('priority', W.DWORD), ('scheduling', W.DWORD),
                ('io', C.c_ulonglong*6), ('memory', C.c_size_t*4)]

kernel = C.WinDLL("kernel32",use_last_error=True)
def api(name,result,*args):
    fn=getattr(kernel,name)
    fn.argtypes,fn.restype=args,result
    return fn
create=api("CreateJobObjectW",W.HANDLE,C.c_void_p,W.LPCWSTR)
set_job=api("SetInformationJobObject",W.BOOL,W.HANDLE,C.c_int,C.c_void_p,W.DWORD)
assign=api("AssignProcessToJobObject",W.BOOL,W.HANDLE,W.HANDLE)
terminate_job=api("TerminateJobObject",W.BOOL,W.HANDLE,W.UINT)
close=api("CloseHandle",W.BOOL,W.HANDLE)
open_process=api("OpenProcess",W.HANDLE,W.DWORD,W.BOOL,W.DWORD)
wait=api("WaitForSingleObject",W.DWORD,W.HANDLE,W.DWORD)
process_times=api("GetProcessTimes",W.BOOL,W.HANDLE,*[C.POINTER(W.FILETIME)]*4)

def transport_alive(path):
    """Whether the process that wrote this host.json still runs.

    Windows gives old process numbers to new programs, so the process must also have started within the minute before
    the file was written. On 2026-12-23 at 10:58, 30 files of ended runs were left, and one number was in use again."""
    try:
        pid=int(json.loads(path.read_bytes())["pid"])
        written=path.stat().st_mtime
    except (KeyError,TypeError,ValueError,OSError):
        return False
    h=open_process(0x101000,False,pid)
    if not h:
        return False
    try:
        if wait(h,0)!=258:
            return False
        times=[W.FILETIME() for _ in range(4)]
        if not process_times(h,*map(C.byref,times)):
            return True
        started=((times[0].dwHighDateTime<<32)+times[0].dwLowDateTime)/1e7-11644473600
        return -60<=started-written<=2
    finally:
        close(h)

def trainer_present():
    # The original launcher uses a different profile key for the same game.
    return any(transport_alive(path) for path in STORE.glob("*/host.json"))

class Session:
    def __init__(self,pair):
        self.pair=tuple(pair)
        self.directory=STORE/f"window-{pair[1]}"
        self.log=self.directory/"launcher.log"
        self.console=self.directory/"dashboard.log"
        self.campaign=self.directory/"events.jsonl"
        self.fights=RUN/"level-fights.log"
        self.stopfile=self.directory/("takeover-"+uuid.uuid4().hex)
        self.guard=self.child=self.job=None
        self.takeover=threading.Event()
        self.stopping=None
        self.offsets={}
        self.revoked=threading.Event()
        self.lifecycle=threading.Lock()

    def revoke(self):
        """Loss of control is a hard stop. The launcher and game are outside this job."""
        self.revoked.set()
        with self.lifecycle:
            guard=self.guard
            if guard:
                guard._release()
            if self.job:
                terminate_job(self.job,1)

    def start(self,options,mouse=False,keyboard=False,evolve=False,bosses=False):
        if self.child or trainer_present():
            raise RuntimeError("Stop the trainer in PokémonZ Tabs before starting here.")
        self.directory.mkdir(parents=True,exist_ok=True)
        self.offsets={p:p.stat().st_size if p.exists() else 0 for p in (self.console,self.log,self.fights,self.campaign)}
        try:
            self.job=create(None,None)
            # The trainer plays against a clock of a few seconds. On 2026-12-27, with every processor busy, "below normal" gave it
            # 4.6 seconds of processor time in 150, and a fight went unplayed. Never above normal. Child processes
            # inherit both the priority class and the job lifetime.
            limits=Limits(flags=0x2000|0x20, priority=sp.NORMAL_PRIORITY_CLASS)
            if not self.job or not set_job(self.job,9,C.byref(limits),C.sizeof(limits)):
                raise C.WinError(C.get_last_error())
            with self.lifecycle:
                if self.revoked.is_set():
                    raise RuntimeError("Dashboard control lost.")
                self.guard=InputGuard(*self.pair,self.takeover.set)
                self.guard.set_locked(mouse,keyboard)
                self.guard.start()
            env=dict(os.environ,PZ_DASH_STOP=str(self.stopfile),PZ_INPUT_GUARD=self.guard.name,
                     PZ_MOVE_DB=str(MOVE_DB),PZ_MOVE_WRITER="observer",PZ_CLIENT="tabs",
                     PZ_EVOLVE="1" if evolve else "0",PZ_BOSS_QUESTS="1" if bosses else "0",
                     OMP_NUM_THREADS="1",OPENBLAS_NUM_THREADS="1",MKL_NUM_THREADS="1",
                     PYTHONIOENCODING="utf-8",PYTHONDONTWRITEBYTECODE="1")
            args=[PYTHON,"-s","-B","-u",RUN/"tab_train.py",*map(str,self.pair),*options]
            with self.console.open("ab") as out:
                self.child=sp.Popen(args,cwd=RUN,stdin=sp.PIPE,stdout=out,stderr=sp.STDOUT,
                                    env=env,creationflags=HIDDEN|sp.NORMAL_PRIORITY_CLASS)
            with self.lifecycle:
                if self.revoked.is_set():
                    raise RuntimeError("Dashboard control lost.")
                if not assign(self.job,int(self.child._handle)):
                    raise C.WinError(C.get_last_error())
                self.child.stdin.write(b"G")
                self.child.stdin.close()
        except Exception:
            self.close()
            raise

    def events(self):
        for path,offset in self.offsets.items():
            try:
                with path.open("rb") as stream:
                    stream.seek(offset)
                    for _ in range(100):
                        line=stream.readline()
                        if not line.endswith(b"\n"):
                            break
                        self.offsets[path]=stream.tell()
                        s=line.decode("utf8","replace").strip()
                        if s:
                            try:
                                row=json.loads(s)
                            except ValueError:
                                row=s
                            if path==self.campaign:
                                # The full quest trace can include journal pages and battle logs.
                                if not isinstance(row,dict) or row.get("event") not in {
                                    "quest synchronized","quest progress","healed","turn-in verified",
                                    "checkpoint retry","equipped loadout","confirmed equipped move",
                                    "equipped move spent PP awaiting effect","approaching field contact",
                                    "confirmed wild marker","switched quest patrol","decision"}:
                                    continue
                                row={k:row[k] for k in ("event","quest","phase","progress","total","slots",
                                     "learnedUnequipped","reason","move","species","actor","move_id","ready")
                                     if k in row}
                            yield row if isinstance(row,dict) else {"msg":s}
            except OSError:
                continue

    def stop(self):
        if self.stopping is None:
            self.stopping=time.monotonic()
            try:
                self.stopfile.touch()
            finally:
                with self.lifecycle:
                    if self.guard:
                        self.guard.close()
                        self.guard=None

    def poll(self):
        if self.takeover.is_set():
            self.stop()
        code=self.child.poll()
        if code is None and self.stopping is not None and time.monotonic()-self.stopping>1.2:
            self.close()
            return self.child.poll()
        return code

    def close(self):
        try:
            self.stop()
        finally:
            with self.lifecycle:
                if self.job:
                    close(self.job)
                    self.job=None
            if self.child and self.child.poll() is None:
                try:
                    self.child.wait(timeout=.5)
                except sp.TimeoutExpired:
                    self.child.kill()
                    self.child.wait(timeout=2)
            if self.child:
                # A stopped trainer is ended from outside and cannot remove its own record.
                record=self.directory/"host.json"
                for _ in range(10):
                    if not transport_alive(record):
                        record.unlink(missing_ok=True)
                        break
                    time.sleep(.05)
            self.stopfile.unlink(missing_ok=True)
