"""Persistent, lossless X87 game capture and guarded guest-only xdotool controls."""
import atexit
import base64
import json
import os
from pathlib import Path
from queue import Queue, Empty
import struct
import subprocess
import sys
from threading import Lock, Thread
import zlib
from PIL import Image

WIDTH,HEIGHT=960,608

def guest_worker(composited=False):
    import ctypes as C
    import ctypes.util
    import math
    import re
    import signal
    import time

    def require(test, reason):
        if not test: raise ValueError(reason)
    require(os.getuid()!=0 and os.environ.get("DISPLAY")==":87" and not os.environ.get("WAYLAND_DISPLAY")
            and not os.path.exists("/dev/snd") and not os.path.exists("/mnt/wslg") and not os.path.exists("/mnt/c"),
            "Silent guest isolation guard failed")
    require(os.path.exists("/tmp/.X11-unix/X87"),"Private X87 socket required")
    xl=C.CDLL(C.util.find_library("X11") or "libX11.so.6")
    ul,integer,ptr=C.c_ulong,C.c_int,C.c_void_p

    class Attributes(C.Structure):
        _fields_=[(n,integer) for n in ("x","y","width","height","border_width","depth")]+[
            ("visual",ptr),("root",ul),("winclass",integer),("bit_gravity",integer),("win_gravity",integer),
            ("backing_store",integer),("backing_planes",ul),("backing_pixel",ul),("save_under",integer),
            ("colormap",ul),("map_installed",integer),("map_state",integer),("all_event_masks",C.c_long),
            ("your_event_mask",C.c_long),("dont_propagate",C.c_long),("override_redirect",integer),("screen",ptr)]
    class XImage(C.Structure):
        _fields_=[(n,integer) for n in ("width","height","xoffset","format")]+[("data",ptr)]+[
            (n,integer) for n in ("byte_order","bitmap_unit","bitmap_bit_order","bitmap_pad","depth","stride","bpp")]+[
            ("r",ul),("g",ul),("b",ul)]
    def fn(name,ret,*args):
        f=getattr(xl,name);f.restype=ret;f.argtypes=args;return f
    open_display=fn("XOpenDisplay",ptr,C.c_char_p)
    close_display=fn("XCloseDisplay",integer,ptr)
    attrs=fn("XGetWindowAttributes",integer,ptr,ul,C.POINTER(Attributes))
    fetch=fn("XFetchName",integer,ptr,ul,C.POINTER(ptr))
    free=fn("XFree",integer,ptr)
    rootwindow=fn("XDefaultRootWindow",ul,ptr)
    translate=fn("XTranslateCoordinates",integer,ptr,ul,ul,integer,integer,
                 C.POINTER(integer),C.POINTER(integer),C.POINTER(ul))
    atom=fn("XInternAtom",ul,ptr,C.c_char_p,integer)
    prop=fn("XGetWindowProperty",integer,ptr,ul,ul,C.c_long,C.c_long,integer,ul,C.POINTER(ul),
            C.POINTER(integer),C.POINTER(ul),C.POINTER(ul),C.POINTER(ptr))
    get_image=fn("XGetImage",C.POINTER(XImage),ptr,ul,integer,integer,C.c_uint,C.c_uint,ul,integer)
    destroy_image=fn("XDestroyImage",integer,C.POINTER(XImage))
    query=fn("XQueryPointer",integer,ptr,ul,C.POINTER(ul),C.POINTER(ul),C.POINTER(integer),
             C.POINTER(integer),C.POINTER(integer),C.POINTER(integer),C.POINTER(C.c_uint))
    warp=fn("XWarpPointer",integer,ptr,ul,ul,integer,integer,C.c_uint,C.c_uint,integer,integer)
    sync=fn("XSync",integer,ptr,integer)
    key_symbol=fn("XStringToKeysym",ul,C.c_char_p)
    key_code=fn("XKeysymToKeycode",C.c_ubyte,ptr,ul)
    xt=C.CDLL(C.util.find_library("Xtst") or "libXtst.so.6")
    button_event=xt.XTestFakeButtonEvent
    button_event.argtypes=(ptr,C.c_uint,integer,ul)
    key_event=xt.XTestFakeKeyEvent
    key_event.argtypes=(ptr,C.c_uint,integer,ul)
    display=open_display(b":87")
    require(display,"X87 unavailable")
    root_id=rootwindow(display)
    active_atom=atom(display,b"_NET_ACTIVE_WINDOW",1)
    require(active_atom,"Window manager active-window property unavailable")

    def active_id():
        typ,n,remaining,fmt,data=ul(),ul(),ul(),integer(),ptr()
        rc=prop(display,root_id,active_atom,0,1,0,0,C.byref(typ),C.byref(fmt),C.byref(n),C.byref(remaining),C.byref(data))
        try:
            return C.cast(data,C.POINTER(ul))[0] if rc==0 and data and typ.value==33 and fmt.value==32 and n.value==1 else 0
        finally:
            if data:free(data)
    def title(w):
        x=ptr()
        if not fetch(display,w,C.byref(x)) or not x:return ""
        try:return C.string_at(x).decode(errors="replace")
        finally: free(x)
    def correct(w):
        a=Attributes()
        return bool(attrs(display,w,C.byref(a)) and a.map_state==2 and a.width==960 and a.height==608
                    and title(w)=="Pokemon Z")
    def shell(*args,timeout=5):
        return subprocess.check_output(args,stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=timeout)
    def game():
        w=active_id()
        require(w and correct(w),"Active window is not the 960x608 Pokemon Z game")
        return w
    window=game()
    class ClassHint(C.Structure):
        _fields_=[("res_name",ptr),("res_class",ptr)]
    hint=ClassHint()
    require(fn("XGetClassHint",integer,ptr,ul,C.POINTER(ClassHint))(display,window,C.byref(hint)),
            "Game process class unavailable")
    try:wmclass=' '.join(C.string_at(v).decode(errors="replace") for v in (hint.res_name,hint.res_class) if v).casefold()
    finally:
        if hint.res_name:free(hint.res_name)
        if hint.res_class:free(hint.res_class)
    require("dreamseeker" in wmclass,"Active game window has unexpected process class")
    def guard():
        require(game()==window,"Active game window changed")
    def pointer_query(w):
        root,child=ul(),ul()
        rx,ry,wx,wy,mask=integer(),integer(),integer(),integer(),C.c_uint()
        require(query(display,w,C.byref(root),C.byref(child),C.byref(rx),C.byref(ry),
                      C.byref(wx),C.byref(wy),C.byref(mask)) and root.value==root_id,"Cursor is on another X screen")
        return wx.value,wy.value,child.value
    def pointer():
        x,y,_=pointer_query(window)
        return x,y
    def verify_target(x,y):
        guard()
        # Walk the actual top-to-bottom pointer hit path. A separate overlapping window
        # can cover a coordinate that is technically inside the intended window's bounds.
        node=root_id
        for _ in range(32):
            if node==window:break
            if not node:break
            _,_,node=pointer_query(node)
        require(node==window,"Pointer is covered by another window or outside the game")
        require(pointer()==(x,y),"Pointer hotspot no longer matches the expected coordinates")
    def snap_data(include_pointer=False):
        source,x,y=window,0,0
        if composited:
            require(READ_ONLY and correct(window),"The private game viewport is unavailable")
            screen_x,screen_y,child=integer(),integer(),ul()
            require(translate(display,window,root_id,0,0,C.byref(screen_x),C.byref(screen_y),C.byref(child)),
                    "The private game viewport could not be placed")
            source,x,y=root_id,screen_x.value,screen_y.value
            root=Attributes()
            require(attrs(display,root_id,C.byref(root)) and 0<=x<=root.width-960 and 0<=y<=root.height-608,
                    "The private game viewport is outside the display")
        else:
            guard()
        im=get_image(display,source,x,y,960,608,ul(-1).value,2)
        require(im,"XGetImage failed")
        try:
            cursor=struct.pack("!ii",*pointer()) if include_pointer else b""
            v=im.contents
            require((v.width,v.height,v.format,v.byte_order,v.bpp,v.stride,v.r,v.g,v.b)==
                    (960,608,2,0,32,3840,0xff0000,0xff00,0xff),"Game pixel format changed")
            b=zlib.compress(C.string_at(v.data,v.stride*v.height),1)
        finally: destroy_image(im)
        if not composited:
            guard()
        return cursor+b
    def report(kind,body=b""):
        out=sys.stdout.buffer
        out.write(kind+struct.pack("!I",len(body))+body);out.flush()
    held=None
    def release():
        nonlocal held
        if held:
            key_event(display,held,0,0)
            sync(display,0)
            held=None
    def stopping(*_):
        raise SystemExit()
    for sig in (signal.SIGTERM,signal.SIGHUP,signal.SIGINT):
        signal.signal(sig,stopping)
    try:
        report(b"R")
        for raw in sys.stdin.buffer:
            try:
                cmd=json.loads(raw);action=cmd[0]
                if action=="close":report(b"R");break
                if action=="snap":report(b"I",snap_data());continue
                if action=="focus_window":report(b"R",struct.pack("!Q",active_id()));continue
                guard()
                if action=="snap_pointer":report(b"I",snap_data(True));continue
                if action=="pointer":report(b"R",struct.pack("!ii",*pointer()));continue
                require(not READ_ONLY,"This spectator connection is read-only")
                if action in ("click","hover","click_here","right_click"):
                    _,x,y=cmd
                    require(type(x) is int and type(y) is int and 0<=x<960 and 0<=y<608,"Click outside game viewport")
                    if action!="click_here":
                        warp(display,0,window,0,0,0,0,x,y)
                        sync(display,0)
                    verify_target(x,y)
                    if action!="hover":
                        button=3 if action=="right_click" else 1
                        button_event(display,button,1,0)
                        try:
                            sync(display,0)
                            # Dream Seeker can miss a press and release in the same poll.
                            time.sleep(.04)
                        finally:
                            button_event(display,button,0,0)
                            sync(display,0)
                elif action=="move_tiles":
                    _,key,count=cmd
                    require(key in ("Left","Right","Up","Down") and type(count) is int and 1<=count<=12,
                            "Unsupported movement batch")
                    code=key_code(display,key_symbol(key.encode("ascii")))
                    require(code,"The movement key is unavailable")
                    for index in range(count):
                        guard()
                        held=code
                        try:
                            key_event(display,held,1,0)
                            sync(display,0)
                            time.sleep(.13)
                        finally:release()
                        if index+1<count: time.sleep(.075)
                elif action=="move":
                    _,key,seconds=cmd
                    require(key in ("Left","Right","Up","Down") and isinstance(seconds,(float,int)) and
                            math.isfinite(seconds) and 0<seconds<=5,"Unsupported key or hold time")
                    held=key_code(display,key_symbol(key.encode("ascii")))
                    require(held,"The movement key is unavailable")
                    try:
                        key_event(display,held,1,0)
                        sync(display,0)
                        time.sleep(seconds)
                    finally:release()
                elif action=="key":
                    _,key=cmd
                    require(isinstance(key,str) and re.fullmatch(r"(?:[A-Za-z0-9]|Escape|Return|BackSpace|space|F(?:[1-9]|1[0-2]))",key),
                            "Unsupported game key")
                    held=key_code(display,key_symbol(key.encode("ascii")))
                    require(held,"The game key is unavailable")
                    try:
                        key_event(display,held,1,0)
                    finally:release()
                else: raise ValueError("Unknown action")
                report(b"R")
            except (OSError,ValueError,subprocess.SubprocessError) as e: report(b"E",str(e).encode()[:300])
    finally:
        try: release()
        finally: close_display(display)


class FastIO:
    def __init__(self,read_only=False):
        import inspect
        from guest import distro
        if not distro.startswith("Codex-PokemonZ-Silent-"):raise RuntimeError("Unexpected distro")
        script=("import os,subprocess,sys,struct,json,zlib\nREAD_ONLY="+str(bool(read_only))+"\n"+
                inspect.getsource(guest_worker)+"\nguest_worker()")
        packed=base64.b64encode(zlib.compress(script.encode(),9)).decode("ascii")
        guest_cmd=["wsl.exe","-d",distro,"--cd","/","--exec","sh","-c",
                   'set -eu; test -f /var/lib/pz/verified; ns=$(cat /var/lib/pz/namespace.pid); '
                   'test "$(readlink /proc/$$/ns/net)" != "$(readlink /proc/$ns/ns/net)"; '
                   'exec nsenter -t "$ns" -m -n -- runuser -u pzgame -- /usr/local/bin/pz-user "$@"',
                   "pz","python3","-u","-c","import base64,zlib;exec(zlib.decompress(base64.b64decode('"+packed+"')))"]
        self.lock=Lock();self.replies=Queue();self.closed=False
        self.process=subprocess.Popen(guest_cmd,stdin=subprocess.PIPE,stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                                      creationflags=subprocess.CREATE_NO_WINDOW,env={**os.environ,"WSL_UTF8":"1"})
        self.reader=Thread(target=self._read,daemon=True);self.reader.start()
        try:self._await(12)
        except Exception:
            self.close();raise
    def _read(self):
        try:
            stream=self.process.stdout
            while True:
                header=stream.read(5)
                if len(header)!=5:break
                n=int.from_bytes(header[1:],"big")
                if n>960*608*5:raise RuntimeError("Unexpected reply size")
                payload=stream.read(n)
                if len(payload)!=n:break
                self.replies.put((header[:1],payload))
        finally:
            more=self.process.stderr.read(2000)
            self.replies.put((b"E",more.strip().splitlines()[-1] if more.strip() else b"Guest worker stopped"))
    def _await(self,timeout):
        try: kind,data=self.replies.get(timeout=timeout)
        except Empty: raise TimeoutError("Guest worker timeout") from None
        if kind==b"E":raise RuntimeError(data.decode(errors="replace"))
        if kind not in (b"R",b"I"):raise RuntimeError("Invalid guest response")
        return data
    def _call(self,*params):
        with self.lock:
            if self.closed:raise RuntimeError("FastIO closed")
            self.process.stdin.write(json.dumps(params).encode()+b"\n");self.process.stdin.flush()
            try:return self._await(10)
            except TimeoutError:
                self.close();raise
    @staticmethod
    def _image(data):
        raw=zlib.decompress(data)
        if len(raw)!=960*608*4:raise RuntimeError("Unexpected game image length")
        return Image.frombytes("RGB",(960,608),raw,"raw","BGRX")
    def snap(self):return self._image(self._call("snap"))
    def focus_window(self):return struct.unpack("!Q",self._call("focus_window"))[0]
    def move_tiles(self,key,count):self._call("move_tiles",key,count)
    def pointer(self):return struct.unpack("!ii",self._call("pointer"))
    def snap_pointer(self):
        data=self._call("snap_pointer")
        return self._image(data[8:]),struct.unpack("!ii",data[:8])
    def hover(self,x,y):self._call("hover",x,y)
    def click_here(self,x,y):self._call("click_here",x,y)
    def click(self,x,y):self._call("click",x,y)
    def right_click(self,x,y):self._call("right_click",x,y)
    def move(self,key,seconds):self._call("move",key,seconds)
    def key(self,key):self._call("key",key)
    def close(self):
        if self.closed:return
        self.closed=True
        try:self.process.stdin.close()
        except OSError:pass
        try:self.process.wait(timeout=7)
        except subprocess.TimeoutExpired:self.process.kill();self.process.wait(timeout=4)
        self.reader.join(timeout=1)
        self.process.stdout.close();self.process.stderr.close()
    def __enter__(self):return self
    def __exit__(self,*_):self.close()


_instance=None
def _io():
    global _instance
    if _instance is None:_instance=FastIO()
    return _instance
def snap():return _io().snap()
def pointer():return _io().pointer()
def snap_pointer():return _io().snap_pointer()
def hover(x,y):return _io().hover(x,y)
def click_here(x,y):return _io().click_here(x,y)
def click(x,y):return _io().click(x,y)
def move(key,seconds):return _io().move(key,seconds)
def close():
    global _instance
    if _instance:
        _instance.close();_instance=None
atexit.register(close)
if os.environ.get('PZ_CLIENT')=='tabs':   # the game inside PokemonZ Tabs instead of the Linux guest
    from tabs_io import snap,pointer,snap_pointer,hover,click_here,click,move,close,ally_click,ally_ready,ally_shot
import sys as _sys
_sys.path.append(os.path.join(os.path.dirname(os.path.abspath(__file__)),'..','levels'))
from lighting import daylight as _daylight
if os.environ.get('PZ_CLIENT')=='tabs':
    from lighting import familiar_overlays as _familiar
    _day=_daylight
    def _daylight(im):return _familiar(_day(im))
_raw_snap,_raw_snap_pointer=snap,snap_pointer
def snap():return _daylight(_raw_snap())   # morning and evening light tint the map; everything here reads daytime colours
def snap_pointer():
    im,at=_raw_snap_pointer();return _daylight(im),at
