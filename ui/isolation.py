"""TabZ Windows input sandbox. No desktop switch and no fallback to Default.

The parent owns a private desktop and a kill-on-close process job. Start the
worker suspended with an explicit STARTUPINFO desktop. Before any UI work the
child verifies its actual desktop, the input desktop and job membership.
"""
import ctypes as C
from ctypes import wintypes as W
import msvcrt
import os
from pathlib import Path
import re
import subprocess as sp
import sys
import uuid

kernel=C.WinDLL("kernel32",use_last_error=True)
user=C.WinDLL("user32",use_last_error=True)
H,D,P=W.HANDLE,W.DWORD,C.c_void_p


def api(lib,name,result,*args):
    f=getattr(lib,name)
    f.restype,f.argtypes=result,args
    return f


def need(value):
    if not value:
        raise C.WinError(C.get_last_error())
    return value


class Startup(C.Structure):
    _fields_=([("cb",D),("reserved",W.LPWSTR),("desktop",W.LPWSTR),("title",W.LPWSTR)]
              +[(name,D) for name in "x y w h cols rows fill flags".split()]
              +[("show",W.WORD),("size",W.WORD),("extra",P),("stdin",H),("stdout",H),("stderr",H)])


class Info(C.Structure):
    _fields_=[("process",H),("thread",H),("pid",D),("tid",D)]


newdesk=api(user,"CreateDesktopW",H,W.LPCWSTR,P,P,D,D,P)
inputdesk=api(user,"OpenInputDesktop",H,D,W.BOOL,D)
getdesk=api(user,"GetThreadDesktop",H,D)
closedesk=api(user,"CloseDesktop",W.BOOL,H)
objectinfo=api(user,"GetUserObjectInformationW",W.BOOL,H,C.c_int,P,D,P)
threadid=api(kernel,"GetCurrentThreadId",D)
close=api(kernel,"CloseHandle",W.BOOL,H)
newjob=api(kernel,"CreateJobObjectW",H,P,W.LPCWSTR)
assign=api(kernel,"AssignProcessToJobObject",W.BOOL,H,H)
openjob=api(kernel,"OpenJobObjectW",H,D,W.BOOL,W.LPCWSTR)
setjob=api(kernel,"SetInformationJobObject",W.BOOL,H,C.c_int,P,D)
injob=api(kernel,"IsProcessInJob",W.BOOL,H,H,P)
create=api(kernel,"CreateProcessW",W.BOOL,W.LPCWSTR,W.LPWSTR,P,P,W.BOOL,D,P,W.LPCWSTR,P,P)
resume=api(kernel,"ResumeThread",D,H)
terminate=api(kernel,"TerminateProcess",W.BOOL,H,W.UINT)
wait=api(kernel,"WaitForSingleObject",D,H,D)
code=api(kernel,"GetExitCodeProcess",W.BOOL,H,P)


def name(h):
    text=C.create_unicode_buffer(256)
    need(objectinfo(need(h),2,text,C.sizeof(text),None))
    return text.value


def active_name():
    h=need(inputdesk(0,False,1))
    try:
        return name(h)
    finally:
        closedesk(h)


def verify():
    expected=os.environ.get("TABZ_SANDBOX","")
    if (not re.fullmatch(r"TabZ_[a-f0-9]{32}",expected)
            or name(getdesk(threadid()))!=expected or active_name().casefold()==expected.casefold()):
        raise RuntimeError("Input isolation unavailable. TabZ stopped before opening the game.")
    # Matching a desktop is insufficient. An app-execution alias can start
    # a child outside this job. Never accept a worker in another job.
    job=need(openjob(4,False,"Local\\"+expected+"_job"))
    try:
        inside=W.BOOL()
        need(injob(H(-1),job,C.byref(inside)))
        if not inside.value:
            raise RuntimeError("Worker escaped the sandbox job. Start via start-dashboard.cmd.")
    finally:
        close(job)
    return expected


def run(args):
    tag="TabZ_"+uuid.uuid4().hex
    desk=job=None
    fds=[]
    pi=Info()
    try:
        desk=need(newdesk(tag,None,None,0,0x000F007F,None))
        if name(desk)!=tag or active_name().casefold()==tag.casefold():
            raise RuntimeError("Private desktop verification failed.")
        job=need(newjob(None,"Local\\"+tag+"_job"))
        limits=C.create_string_buffer(144 if C.sizeof(P)==8 else 112)
        D.from_buffer(limits,16).value=0x2000
        need(setjob(job,9,limits,C.sizeof(limits)))
        si=Startup(cb=C.sizeof(Startup),desktop="WinSta0\\"+tag,flags=0x100)
        for i,attr in enumerate(("stdin","stdout","stderr")):
            try:
                fd=os.dup(i)
            except OSError:
                fd=os.open(os.devnull,os.O_RDONLY if not i else os.O_WRONLY)
            fds.append(fd)
            h=msvcrt.get_osfhandle(fd)
            os.set_handle_inheritable(h,True)
            setattr(si,attr,h)
        env=dict(os.environ,TABZ_SANDBOX=tag)
        env.pop("PZ_HIDDEN",None)
        block=C.create_unicode_buffer("\0".join(k+"="+v for k,v in sorted(env.items(),key=lambda kv:kv[0].upper()))+"\0")
        cmd=C.create_unicode_buffer(sp.list2cmdline([sys.executable,"-B","-s","-u",str(Path(__file__).resolve()),"--inside",*args]))
        need(create(sys.executable,cmd,None,None,True,sp.CREATE_NO_WINDOW|0x404,block,None,C.byref(si),C.byref(pi)))
        need(assign(job,pi.process))
        if resume(pi.thread)==0xffffffff:
            raise C.WinError(C.get_last_error())
        if wait(pi.process,0xffffffff)!=0:
            raise C.WinError(C.get_last_error())
        result=D()
        need(code(pi.process,C.byref(result)))
        return result.value
    finally:
        if pi.process and wait(pi.process,0)==258:
            terminate(pi.process,1)
        for h in (pi.thread,pi.process,job):
            if h:close(h)
        for fd in fds:os.close(fd)
        if desk:closedesk(desk)


def inside(args):
    verify()
    if args==["probe"]:
        print("Verified private non-input desktop and job")
        check=sp.run([sys.executable,"-B","-c","from isolation import verify;verify(); print('verified descendant')"],
               cwd=Path(__file__).parent,capture_output=True,text=True,check=True,creationflags=sp.CREATE_NO_WINDOW)
        print(check.stdout.strip())
        return 0
    if args[0]=="dashboard":
        import dashboard
        dashboard.main(args[1:])
        return 0
    if args[0]=="webview":
        return sp.call([args[1],"--self-test","--contained"],stdin=sys.stdin,stdout=sys.stdout,stderr=sys.stderr,creationflags=sp.CREATE_NO_WINDOW)
    if args[0]=="tests":
        interpreter=Path(args[1]).resolve()
        if interpreter.parent.name.casefold()=="windowsapps":
            raise RuntimeError("Use a Python interpreter directly, not an app-execution alias.")
        return sp.call([interpreter,"-s","-B","-m","unittest","discover"],stdin=sys.stdin,stdout=sys.stdout,stderr=sys.stderr,creationflags=sp.CREATE_NO_WINDOW)
    raise ValueError("Unknown sandbox operation")


if __name__=="__main__":
    args=sys.argv[1:]
    raise SystemExit(inside(args[1:]) if args[0]=="--inside" else run(args))
