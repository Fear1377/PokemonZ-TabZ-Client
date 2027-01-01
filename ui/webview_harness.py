"""Bound each isolated WebView2 trial to its own process job and temporary profile."""
import ctypes as C
from ctypes import wintypes as W
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile
import time
import uuid


class Accounting(C.Structure):
    _fields_ = [("times", C.c_longlong * 4), ("faults", W.DWORD), ("total", W.DWORD),
                ("active", W.DWORD), ("terminated", W.DWORD)]


class Job:
    """The shell waits for GO before creating its first window or child."""
    def __init__(self):
        kernel = C.WinDLL("kernel32", use_last_error=True)
        def fn(name, restype, *types):
            method = getattr(kernel, name)
            method.argtypes, method.restype = types, restype
            return method
        self.close = fn("CloseHandle", W.BOOL, W.HANDLE)
        self.assign = fn("AssignProcessToJobObject", W.BOOL, W.HANDLE, W.HANDLE)
        self.query = fn("QueryInformationJobObject", W.BOOL, W.HANDLE, C.c_int, C.c_void_p, W.DWORD, C.c_void_p)
        self.end = fn("TerminateJobObject", W.BOOL, W.HANDLE, W.UINT)
        self.h = fn("CreateJobObjectW", W.HANDLE, C.c_void_p, W.LPCWSTR)(None,None)
        if not self.h:
            raise C.WinError(C.get_last_error())
        # JOBOBJECT_EXTENDED_LIMIT_INFORMATION uses 144 bytes on x64, 112 on x86.
        buf = C.create_string_buffer(144 if C.sizeof(C.c_void_p)==8 else 112)
        W.DWORD.from_buffer(buf,16).value=0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        set_job = fn("SetInformationJobObject", W.BOOL, W.HANDLE, C.c_int, C.c_void_p, W.DWORD)
        if not set_job(self.h,9,buf,C.sizeof(buf)):
            error=C.WinError(C.get_last_error())
            self.close(self.h)
            raise error

    def active(self):
        info=Accounting()
        if not self.query(self.h,1,C.byref(info),C.sizeof(info),None):
            raise C.WinError(C.get_last_error())
        return info.active


def diagnostics():
    return Path(os.environ["LOCALAPPDATA"])/"TabZ"/"Diagnostics"


def correlate(events):
    """Read only redacted Windows Application Error / WER fields for the recorded PID and time."""
    if not events:
        return []
    pids={pid for row in events for pid in [row.get("host_pid"),*(row.get("processes") or [])] if pid}
    if not pids:
        return []
    start=int(datetime.fromisoformat(events[0]["utc"]).timestamp())-10
    end=int(datetime.fromisoformat(events[-1]["utc"]).timestamp())+60
    query=r"""
$a=[DateTimeOffset]::FromUnixTimeSeconds([long]$env:TABZ_FROM).LocalDateTime
$b=[DateTimeOffset]::FromUnixTimeSeconds([long]$env:TABZ_UNTIL).LocalDateTime
Get-WinEvent -FilterHashtable @{LogName='Application'; Id=1000,1001; StartTime=$a; EndTime=$b} -ErrorAction SilentlyContinue |
ForEach-Object {
    $f=@{}
    foreach($v in ([xml]$_.ToXml()).Event.EventData.Data){ $f[$v.Name]=$v.'#text' }
    if ($f.AppName -in 'TabZ.exe','msedgewebview2.exe' -and $f.ProcessId -match '^(0x)?[A-Fa-f0-9]+$'){
        $code = if($f.ExceptionCode -match '^[A-Fa-f0-9]{8}$'){$f.ExceptionCode}
        [ordered]@{utc=$_.TimeCreated.ToUniversalTime().ToString("o");id=$_.Id;app=$f.AppName;pid=$f.ProcessId;code=$code} | ConvertTo-Json -Compress
    }
}"""
    proc=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-Command",query],
        env=dict(os.environ,TABZ_FROM=str(start),TABZ_UNTIL=str(end)),capture_output=True,text=True,
        creationflags=subprocess.CREATE_NO_WINDOW,timeout=12)
    rows=[json.loads(line) for line in proc.stdout.splitlines() if line.startswith("{")]
    return [row for row in rows if int(row["pid"],0) in pids]


def require_launcher_idle():
    """Check the launcher's session-wide singleton without taking ownership.

    A private desktop and --data isolate the trial's input and settings but
    share the launcher's Windows session. The duplicate-instance dialog has
    the same title as the launcher and no sign-in controls.
    """
    kernel=C.WinDLL("kernel32",use_last_error=True)
    probe=kernel.OpenMutexW
    probe.argtypes,probe.restype=(W.DWORD,W.BOOL,W.LPCWSTR),W.HANDLE
    handle=probe(0x00100000,False,r"Local\PokemonZTabs")  # SYNCHRONIZE, no wait
    if not handle:
        error=C.get_last_error()
        if error==2:  # ERROR_FILE_NOT_FOUND
            return
        raise C.WinError(error)
    kernel.CloseHandle.argtypes,kernel.CloseHandle.restype=(W.HANDLE,),W.BOOL
    kernel.CloseHandle(handle)
    raise RuntimeError("PokemonZ Tabs is already open in this Windows session. "
                       "The isolated launcher test cannot run until the existing launcher exits.")


def trial(root, env, fault="", timeout=35, shell=None):
    if fault=="launcher":
        require_launcher_idle()
    run=uuid.uuid4().hex
    started=datetime.now(timezone.utc)
    logdir=diagnostics()
    logdir.mkdir(exist_ok=True,parents=True)
    profile=Path(tempfile.gettempdir()).resolve()/("TabZ-test-"+run)
    profile.mkdir()
    childenv={k:v for k,v in env.items() if not k.upper().startswith(("WEBVIEW2_","TABZ_TEST_"))}
    childenv.update(TABZ_TEST_ID=run, TABZ_TEST_FAULT=fault, TABZ_PYTHON=sys.executable,
                    WEBVIEW2_USER_DATA_FOLDER=str(profile), TABZ_TEST_PROFILE=str(profile))
    job=Job()
    orphaned=0
    expired=False
    begin=time.monotonic()
    try:
        with tempfile.TemporaryFile() as errors:
            p=subprocess.Popen([sys.executable,"-B","-s",Path(__file__).with_name("isolation.py"),
                    "webview",shell or root/"ui/host/TabZ.exe"],
                stdin=subprocess.PIPE,stdout=subprocess.DEVNULL,stderr=errors,env=childenv,
                cwd=root,creationflags=subprocess.CREATE_NO_WINDOW)
            try:
                if not job.assign(job.h,int(p._handle)):
                    raise C.WinError(C.get_last_error())
                p.stdin.write(b"GO\n")
                p.stdin.close()
                try:
                    p.wait(timeout=timeout)
                except subprocess.TimeoutExpired:
                    expired=True
                    job.end(job.h,124)
                    p.wait(timeout=4)
                # Edge WebView2 may keep its isolated browser alive briefly after Close.
                # Account for the whole job instead of checking only the host's exit.
                stop=time.monotonic()+15
                while job.active() and time.monotonic()<stop:
                    time.sleep(.08)
                orphaned=job.active()
                if orphaned:
                    job.end(job.h,125)
            finally:
                if p.poll() is None:
                    p.kill()
                    p.wait(timeout=4)
                p.stdin.close()
            errors.seek(0)
            raw=errors.read(16384).decode("utf8","replace").splitlines()
            stderr=[s if re.fullmatch(r"TabZ: [A-Za-z0-9_. -]{1,90}",s) else "[redacted]" for s in raw[:8]]
    finally:
        job.close(job.h)
        if profile.resolve()==profile and profile.parent==Path(tempfile.gettempdir()).resolve():
            for _ in range(10):
                try:
                    shutil.rmtree(profile)
                    break
                except OSError:
                    time.sleep(.1)
    source=logdir/(run+".jsonl")
    events=[json.loads(s) for s in source.read_text(encoding="utf8").splitlines()] if source.exists() else []
    report=dict(run=run,utc=started.isoformat(),host_pid=events[0]["host_pid"] if events else None,trial=fault or "cold",
                elapsed_ms=round((time.monotonic()-begin)*1000),exit=p.returncode,timeout=expired,
                remaining=orphaned,profile_removed=not profile.exists(),stderr=stderr,
                stages=[r["stage"] for r in events if r.get("event")=="stage"],
                runtime=next((r["runtime"] for r in events if r.get("runtime")),None),
                outcomes=[r["failure"] for r in events if r.get("failure")])
    if expired or p.returncode or orphaned:
        try:
            report["matching_windows_events"]=correlate(events)
        except (OSError,ValueError,subprocess.TimeoutExpired):
            report["matching_windows_events"]="Unavailable"
    (logdir/(run+".json")).write_text(json.dumps(report,indent=2),encoding="utf8")
    return report


def check(root, env, fault="", shell=None):
    result=trial(root,env,fault,shell=shell)
    print(f'WebView2 {result["trial"]} {result["run"][:10]} · {result["runtime"]} · '
          f'{result["elapsed_ms"]} ms · exit {result["exit"]} · {result["stages"][-1:]}', flush=True)
    if (result["exit"] or result["timeout"] or result["remaining"] or not result["profile_removed"]
            or "isolated" not in result["stages"] or "input-verified" not in result["stages"]
            or not {"menu-welcome","open-clicked"}<=set(result["stages"])
            or (not fault and not {"menu-game","picker-verified","locks-verified"}<=set(result["stages"]))
            or (fault=="launcher" and not {"launcher-rendered","menu-launcher","launcher-restarted","edits-verified","options-opened","options-closed"}<=set(result["stages"]))
            or "verified" not in result["stages"]
            or not result["runtime"] or (not fault and result["outcomes"])):
        raise RuntimeError(f"WebView2 trial failed. See %LOCALAPPDATA%\\TabZ\\Diagnostics\\{result['run']}.json")
    return result


def qualify(root, shell):
    """Exercise controlled failure paths before any cold launch series."""
    reports=[]
    for fault in ("renderer","browser","init-error","init-hang","failed-recovery","job-timeout"):
        result=trial(root,os.environ,fault if fault!="job-timeout" else "init-hang",
                     .4 if fault=="job-timeout" else 35,shell)
        result["trial"]=fault
        rows=[json.loads(row) for row in (diagnostics()/(result["run"]+".jsonl")).read_text(encoding="utf8").splitlines()]
        stages=result["stages"]
        if result["remaining"] or not result["profile_removed"]:
            raise RuntimeError(f"Check process cleanup for {result['run']}.")
        if fault in ("renderer","browser"):
            ids={r["controller_pid"] for r in rows if r.get("controller_pid")}
            if (result["exit"] or result["timeout"] or stages.count("restored")!=1 or
                    stages.count("recovering")!=1 or len(ids)!=1 or "recovery-checked" not in stages or
                    stages.count("isolated")!=(2 if fault=="browser" else 1) or "verified" not in stages):
                raise RuntimeError(f"Recovery check failed for {result['run']}.")
        elif fault=="job-timeout":
            if not result["timeout"]:
                raise RuntimeError("Harness timeout was not exercised.")
        elif (result["exit"]!=1 or result["timeout"] or
              not any(r["event"]=="manual-control" for r in rows)):
            raise RuntimeError(f"Expected safe failure for {result['run']}.")
        reports.append(result)
        print(f"Checked {fault} {result['run']}",flush=True)
    reports.append(check(root,os.environ,"launcher",shell))
    for _ in range(10):
        reports.append(check(root,os.environ,shell=shell))
    return reports
