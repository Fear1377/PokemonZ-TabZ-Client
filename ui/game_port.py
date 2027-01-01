"""Run inside the verified input sandbox. Mirror only the owned game job.

Frames travel through a private memory mapping, never the clipboard or disk.
The view can send local mouse and keyboard messages to the displayed surface.
"""
import ctypes as C
from ctypes import wintypes as W
import importlib.util
import mmap
from pathlib import Path
import struct
import subprocess as sp
import threading
import time
import server_address
from isolation import (api,user,kernel,verify,need,name,getdesk,threadid,newjob,assign,setjob,
                       wait,close,create,resume,terminate,Info,Startup,injob,H,D,P)

MAX_W,MAX_H=1920,1200
HEADER=32
SWP_NOACTIVATE=0x10
gdi=C.WinDLL("gdi32",use_last_error=True)
callback=C.WINFUNCTYPE(W.BOOL,H,W.LPARAM)
top=api(user,"EnumDesktopWindows",W.BOOL,H,callback,W.LPARAM)
children=api(user,"EnumChildWindows",W.BOOL,H,callback,W.LPARAM)
pidof=api(user,"GetWindowThreadProcessId",D,H,P)
title=api(user,"GetWindowTextW",C.c_int,H,W.LPWSTR,C.c_int)
cls=api(user,"GetClassNameW",C.c_int,H,W.LPWSTR,C.c_int)
visible=api(user,"IsWindowVisible",W.BOOL,H)
enabled=api(user,"IsWindowEnabled",W.BOOL,H)
client=api(user,"GetClientRect",W.BOOL,H,P)
parent=api(user,"GetAncestor",H,H,W.UINT)
post=api(user,"PostMessageW",W.BOOL,H,W.UINT,W.WPARAM,W.LPARAM)
read_message=api(user,"SendMessageTimeoutW",W.LPARAM,H,W.UINT,W.WPARAM,W.LPARAM,W.UINT,W.UINT,P)
move=api(user,"SetWindowPos",W.BOOL,H,H,C.c_int,C.c_int,C.c_int,C.c_int,W.UINT)
openprocess=api(kernel,"OpenProcess",H,D,W.BOOL,D)
childat=api(user,"ChildWindowFromPointEx",H,H,W.POINT,W.UINT)
translate=api(user,"MapWindowPoints",C.c_int,H,H,P,W.UINT)
draw=api(user,"PrintWindow",W.BOOL,H,H,W.UINT)
dcnew=api(gdi,"CreateCompatibleDC",H,H)
dib=api(gdi,"CreateDIBSection",H,H,P,W.UINT,P,H,D)
select=api(gdi,"SelectObject",H,H,H)
free=api(gdi,"DeleteObject",W.BOOL,H)
drop=api(gdi,"DeleteDC",W.BOOL,H)
gui=api(user,"GetGUIThreadInfo",W.BOOL,D,P)


class Focus(C.Structure):
    _fields_=[("cb",D),("flags",D)]+[(k,H) for k in ("active","focus","capture","menu","move","caret")]+[("rc",W.RECT)]


def text(h,fn=title):
    s=C.create_unicode_buffer(128)
    fn(h,s,len(s))
    return s.value


def windows(root=None):
    result=[]
    @callback
    def collect(h,_):
        if visible(h):result.append(h)
        return True
    if root:children(root,collect,0)
    else:top(getdesk(threadid()),collect,0)
    return result


def interactive_window(hwnd):
    # Win32 tooltips (including the password-field warning), menu shadows
    # and input indicators can be owned by the form and still be noninteractive.
    kind=text(hwnd,cls).casefold()
    return kind not in {"tooltips_class32","sysshadow","ime","msctfime ui",
                        "uac_inputindicatoroverlaywnd","uac input indicator","cicerouiwndframe"} \
           and not kind.startswith("windowsforms10.tooltips_class32")


def size(hwnd):
    rect=W.RECT()
    return (rect.right,rect.bottom) if client(hwnd,C.byref(rect)) else (0,0)


class Game:
    def __init__(self,exe,fixture=False,extra=()):
        self.desktop=verify()
        self.job=need(newjob(None,None))
        self.pi=Info()
        self.fixture=fixture
        try:
            # Keep lifetime containment on the verified private desktop. Job UI
            # limits prevent WebView2 from starting its sandboxed renderer.
            limits=C.create_string_buffer(144 if C.sizeof(P)==8 else 112)
            D.from_buffer(limits,16).value=0x2000
            need(setjob(self.job,9,limits,C.sizeof(limits)))
            si=Startup(cb=C.sizeof(Startup),desktop="WinSta0\\"+self.desktop)
            cmd=C.create_unicode_buffer(sp.list2cmdline([str(exe),*extra]))
            need(create(str(exe),cmd,None,None,False,4|sp.CREATE_NO_WINDOW,None,str(Path(exe).parent),
                        C.byref(si),C.byref(self.pi)))
            need(assign(self.job,self.pi.process))
            if resume(self.pi.thread)==0xffffffff:
                raise C.WinError(C.get_last_error())
        except Exception:
            if self.pi.process:terminate(self.pi.process,1)
            self.close()
            raise

    def owns(self,h):
        if not h or not self.job:return False
        pid=D()
        tid=pidof(h,C.byref(pid))
        if not tid:return False
        handle=openprocess(0x1000,False,pid)
        if not handle:return False
        result=W.BOOL()
        try:
            return (injob(handle,self.job,C.byref(result)) and result.value
                    and name(getdesk(tid))==self.desktop)
        except OSError:
            return False
        finally:
            close(handle)

    def close(self):
        for h in (self.job,self.pi.thread,self.pi.process):
            if h:close(h)
        self.job=None


class Surface:
    """One writer. The display skips a frame if the sequence changes during a copy."""
    def __init__(self,tag):
        self.page=mmap.mmap(-1,HEADER+4*MAX_W*MAX_H,tagname=tag)
        self.dc=self.bitmap=None
        self.seq=0
        self.shape=None

    def reset(self):
        if self.bitmap:
            if self.old:select(self.dc,self.old)
            free(self.bitmap)
        if self.dc:drop(self.dc)
        self.dc=self.bitmap=self.old=self.shape=None

    def write(self,h,token):
        w,hgt=size(h)
        if not (0<w<=MAX_W and 0<hgt<=MAX_H):return False
        if self.shape!=(w,hgt):
            self.reset()
            self.dc=need(dcnew(None))
            header=C.create_string_buffer(struct.pack("<IiiHH6I",40,w,-hgt,1,32,0,0,0,0,0,0))
            self.ptr=P()
            self.bitmap=need(dib(self.dc,header,0,C.byref(self.ptr),None,0))
            self.old=need(select(self.dc,self.bitmap))
            self.shape=w,hgt
        if not draw(h,self.dc,3):return False
        self.seq+=2
        struct.pack_into("<IIII",self.page,0,self.seq-1,w,hgt,token)
        C.memmove(C.addressof(C.c_char.from_buffer(self.page,HEADER)),self.ptr,4*w*hgt)
        struct.pack_into("<I",self.page,0,self.seq)
        return True

    def blank_startup(self):
        # Check a sparse grid in memory. No login pixels leave this channel.
        if not self.shape:return False
        w,h=self.shape
        for y in range(h//32,h,max(1,h//16)):
            offset=HEADER+4*w*y
            line=self.page[offset:offset+4*w:4*max(1,w//32)]
            if min(line)<230:return False
        return True

    def close(self):
        self.reset()
        self.page.close()


def inside(child,root):
    for _ in range(32):
        if not child:return False
        if child==root:return True
        child=parent(child,1)
    return False


def owner_pid(h):
    pid=D()
    pidof(h,C.byref(pid))
    return pid.value


def reconnect_command(board):
    # Share Dream Seeker's native menu lookup with the observer. The dashboard
    # does not otherwise load the game engine or change its Python search path.
    from session import RUN
    spec=importlib.util.spec_from_file_location("native_reconnect",RUN/"native_reconnect.py")
    native=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(native)
    return native.command(board,owner_pid)


class Port:
    prepare_address=True      # off in the launcher self-test, which never logs in

    def __init__(self,tag,exe,notify,fixture=False):
        verify()
        self.surface=Surface(tag)
        self.exe,self.notify,self.fixture=exe,notify,fixture
        self.lock=threading.RLock()
        self.done=threading.Event()
        self.worker=threading.Thread(target=self.loop,daemon=True)
        self.game=None
        self.extra=()
        self.form=self.board=self.view=self.token=0
        self.menu=self.picking=False
        self.held={}
        self.keys={}
        self.control=None
        self.last=None
        self.fresh=0
        self.worker.start()

    def open(self,extra=()):
        with self.lock:
            if self.game:return
            verify()
            self.extra=tuple(extra)
            if not self.fixture and self.prepare_address:
                server_address.prepare(self.extra)
            self.game=Game(self.exe,self.fixture,("--fixture",) if self.fixture else self.extra)
            self.started=time.monotonic()
            self.report("")

    def restart(self,extra=None):
        with self.lock:
            verify()
            if self.game:
                self.release()
                if self.send(self.form,0x10):  # ask the owned launcher to close
                    wait(self.game.pi.process,1400)
                self.retire("")
            self.open(self.extra if extra is None else extra)
            return "Opening the game launcher. Sign in to continue."

    def realign(self):
        with self.lock:
            verify()
            if not self.game or not self.game.owns(self.form):
                return "Open the game before realigning."
            self.release()
            self.control=None
            self.menu=False
            self.fresh=0
            self.token+=1
            # Reapply the launcher's normal bounds without activating it or
            # changing its Z order. The shell scales the new capture to fit.
            need(move(self.form,None,0,0,1040,740,SWP_NOACTIVATE|4|0x4000))
            self.find()
            return "Game view realigned."

    def toggle_menu(self):
        with self.lock:
            verify()
            if not self.game or not self.game.owns(self.form):
                return "Open the game to show the launcher."
            self.release()
            if not self.menu and self.form==self.view and not self.board:
                return "The launcher is already showing."
            self.menu=not self.menu
            self.find()
            return "Showing launcher." if self.menu else "Showing game."

    def button(self,label):
        # GetWindowText cannot reliably read WinForms buttons across processes.
        # Query only buttons, never edit fields, and bound the wait on a hung app.
        matches=[]
        for h in windows(self.form):
            if (not text(h,cls).casefold().startswith("windowsforms10.button.") or not enabled(h)
                    or not self.game.owns(h)):continue
            buf=C.create_unicode_buffer(64)
            result=W.WPARAM()
            if (read_message(h,0xD,len(buf),C.addressof(buf),2,60,C.byref(result))
                    and buf.value.replace("&","").strip()==label):
                matches.append(h)
        return matches[0] if len(matches)==1 else None

    def signout(self):
        with self.lock:
            verify()
            if not self.game or not self.game.owns(self.form):
                return "No game is open."
            self.release()
            self.menu=False
            self.find()
            if not enabled(self.form):
                return "Finish the launcher dialog, then choose Sign out again."
            if not self.board and self.button("Log in"):
                return "You are at the sign-in screen."
            self.menu=True
            self.find()
            # The original launcher offers Sign out, Cancel sign-in or neither
            # depending on the selected tab. Let the user confirm its live item.
            button=self.button("Menu")
            if button and inside(button,self.form):
                w,h=size(button)
                point=(h//2<<16)|(w//2)
                self.send(button,0x200,0,point)
                if self.send(button,0x201,1,point) and self.send(button,0x202,0,point):
                    return "Choose Sign out or Cancel sign-in in the launcher menu."
            return "In the launcher, choose Menu and then Sign out or Cancel sign-in."

    def manual_reconnect(self,extra=None):
        with self.lock:
            verify()
            self.release()
            if self.game and self.game.owns(self.form):
                self.find()
                board=self.board
                if board and enabled(board) and inside(board,self.form) and self.game.owns(board):
                    action=reconnect_command(board)
                    if action and self.game.owns(board) and inside(board,self.form) and self.send(*action):
                        self.menu=False
                        return "Reconnect requested. Choose your character if prompted."
                elif self.view==self.form and self.button("Log in"):
                    return "Sign in to connect to the game."
            # No active game command exists during a failed BYOND startup.
            self.restart(extra)
            return "No reconnect command available. Reopening the launcher to sign in."

    def is_update_log(self):
        # The game opens its news page as a separate dialog. PrintWindow
        # shows the client area only, omitting the native title-bar close box.
        view,board=self.view,self.board
        if (not self.game or not board or not view or view in (board,self.form)
                or size(view)!=(400,400) or not visible(view) or not enabled(view)
                or text(view,cls)!="#32770" or text(view) or parent(view,3)!=board
                or not self.game.owns(view) or not self.game.owns(board)
                or not inside(board,self.form)):
            return False
        pid=owner_pid(board)
        # BYOND keeps hidden template buttons in the HTML dialog. Only
        # visible controls distinguish the news browser from a choice prompt.
        kinds={text(h,cls).casefold() for h in windows(view)}
        return bool(pid and pid==owner_pid(view) and "button" not in kinds
                    and "chrome_widgetwin_0" in kinds)

    def close_news(self,token):
        with self.lock:
            verify()
            if (token!=self.token or time.monotonic()-self.fresh>1
                    or not self.is_update_log()):
                return False
            self.release()
            return self.send(self.view,0x10)

    def report(self,issue):
        info=dict(attached=bool(self.form or self.view),game=bool(self.board),menu=self.menu,
                  newsToken=self.token if self.is_update_log() else 0,
                  busy=bool(self.game and not self.form),issue=issue)
        if info!=self.last:
            self.last=info
            self.notify("dock",**info)

    def find(self):
        owned=[h for h in windows() if self.game.owns(h) and min(size(h))>12 and interactive_window(h)]
        forms=[h for h in owned if pidof(h,None)==self.game.pi.tid and text(h)=="PokemonZ Tabs"]
        if not forms:
            forms=[h for h in owned if text(h)=="PokemonZ Tabs"]
        if len(forms)>1:raise RuntimeError("Several game launchers detected.")
        form=forms[0] if forms else 0
        if form and form!=self.form:
            move(form,None,0,0,1040,740,SWP_NOACTIVATE|4)
        controls=windows(form) if form else []
        boards=[h for h in controls if size(h)==(960,608) and text(h)=="Pokemon Z"
                and (self.fixture or text(h,cls)=="#32770") and self.game.owns(h)]
        board=boards[0] if len(boards)==1 else 0
        # The launcher exposes the start and slot buttons outside the game
        # child. Reveal them once, allow a manual toggle, then expand the map.
        picking=bool(board and any(
            text(h,cls).casefold().startswith("windowsforms10.button.")
            and text(h) in ("Click To Start","Slot 1","Slot 2","Slot 3")
            and self.game.owns(h) for h in controls))
        if board!=self.board or picking!=self.picking:
            self.menu=self.picking=picking
        # The WinForms launcher menu is a top-level popup on the form's UI
        # thread. Show it even when BYOND's separate startup window is visible.
        def launcher_dialog(h):
            return bool(form and pidof(h,None)==pidof(form,None) and
                        (text(h,cls).startswith("WindowsForms10.") or
                         text(h,cls) in ("#32770","#32768","ComboLBox")))
        # BYOND's standalone hub stays open after the real startup dialog
        # closes. It must never replace the title, character picker or map.
        dialogs=[h for h in owned if h!=form and enabled(h)
                 and not (form and text(h)=="BYOND" and parent(h,3)==h)
                 and (text(h,cls) in ("#32770","#32768","ComboLBox") or not form or not enabled(form)
                      or launcher_dialog(h)
                      or (parent(h,3)==form and (windows(h) or text(h,cls).startswith("WindowsForms10."))))]
        # After cancel or sign-out, do not hide the next login's popup.
        if not board and not dialogs:self.menu=False
        if self.menu and form and enabled(form):
            dialogs=[h for h in dialogs if launcher_dialog(h)]
        # A persistent companion move panel must not hide the whole board.
        pop=next((h for h in dialogs if not (board and size(h)==(258,192) and not text(h))),0)
        view=pop or (form if self.menu else board or form)
        if (form,board,view)!=(self.form,self.board,self.view):
            self.release()
            self.form,self.board,self.view=form,board,view
            self.control=None
            self.token+=1
            self.fresh=0
        if not view and time.monotonic()-self.started>18:
            raise RuntimeError("The sandbox launcher is unavailable.")
        return view,self.token

    def loop(self):
        try:
            verify()
            blank_since=blank_token=None
            while not self.done.wait(.085):
                with self.lock:
                    if not self.game:continue
                    if wait(self.game.pi.process,0)==0:
                        self.retire("Game closed. Open game to restart.")
                        continue
                    view,token=self.find()
                drawn=view and self.surface.write(view,token)
                now=time.monotonic()
                with self.lock:
                    if token!=self.token or not self.game:continue
                    if drawn:self.fresh=now
                    blank=(view and view not in (self.form,self.board)
                           and text(view).casefold().startswith("byond: your game is starting")
                           and (not drawn or self.surface.blank_startup()))
                    if not blank or blank_token!=token:
                        blank_since=now
                        blank_token=token
                    self.report("BYOND hasn't drawn its startup screen. Open Game menu to reconnect or restart."
                                if blank and now-blank_since>=6 else "")
        except Exception:
            with self.lock:
                self.retire("Game view unavailable. Restart TabZ.")
            self.notify("port_error")

    def point(self,x,y):
        local=W.POINT(x,y)
        target=self.view
        for _ in range(32):
            # Chromium's renderer has WS_EX_TRANSPARENT. Skip only hidden
            # and disabled children, then check job and desktop ownership.
            c=childat(target,local,3)
            if not c or c==target:break
            if not self.game.owns(c):return None
            translate(target,c,C.byref(local),1)
            target=c
        return target

    def send(self,h,code,w=0,l=0):
        verify()
        return bool(self.game and self.game.owns(h) and post(h,code,w,l))

    def release(self):
        for btn,h in self.held.items():self.send(h,btn+1)
        for key,h in self.keys.items():self.send(h,0x101,key,0xc0000001)
        self.held.clear()
        self.keys.clear()

    def input(self,msg,guard):
        with self.lock:
            if msg["event"]=="release":
                self.release()
                return
            if not self.game or not self.view or msg.get("token")!=self.token:return
            code=int(msg["event"])
            if code not in (0x100,0x101,0x102,0x200,0x201,0x202,0x204,0x205,0x20a):return
            keyboard=code<0x200
            up=code in (0x101,0x202,0x205)
            if not up:
                if time.monotonic()-self.fresh>1 or not self.game.owns(self.view):return
                if guard and not guard.accept(keyboard):return
            if keyboard:
                vk=int(msg["key"])
                if not 0<=vk<=65535:return
                if code==0x100 and vk==27 and self.close_news(msg["token"]):return
                if code==0x101:
                    h=self.keys.pop(vk,None)
                    if h:self.send(h,code,vk,0xc0000001)
                    return
                info=Focus(cb=C.sizeof(Focus))
                gui(pidof(self.view,None),C.byref(info))
                target=info.focus if inside(info.focus,self.view) else self.control or self.view
                if self.view==self.board and vk in (37,38,39,40):
                    target=next((h for h in windows(self.board) if size(h)==(960,448)
                                 and text(h,cls)=="Static"),None)
                if not inside(target,self.view):return
                if self.send(target,code,vk,1) and code==0x100:self.keys[vk]=target
                return
            x,y=int(msg["x"]),int(msg["y"])
            w,h=size(self.view)
            if not (0<=x<w and 0<=y<h):
                if up:self.release()
                return
            if up:target=self.held.pop(code-1,None)
            elif code==0x200:
                target=next(iter(self.held.values()),None)
            else:target=self.point(x,y)
            if not target or not inside(target,self.view):return
            pt=W.POINT(x,y)
            translate(self.view,None if code==0x20a else target,C.byref(pt),1)
            packed=((pt.y&65535)<<16)|(pt.x&65535)
            flags=(1 if code==0x201 or 0x201 in self.held else 2 if code==0x204 or 0x204 in self.held else 0)
            if code==0x20a:flags=(int(msg["key"])&65535)<<16
            if code in (0x201,0x204):
                self.send(target,0x200,0,packed)
                self.control=target
                self.held[code]=target
            self.send(target,code,flags,packed)

    def retire(self,reason):
        self.release()
        if self.game:self.game.close()
        self.game=None
        self.control=None
        self.view=self.form=self.board=0
        self.token+=1
        self.fresh=0
        self.menu=self.picking=False
        self.report(reason)

    def close(self):
        self.done.set()
        self.worker.join(1)
        if self.game and self.game.owns(self.form):
            self.send(self.form,0x10)
            wait(self.game.pi.process,1400)
        self.retire("")
        if not self.worker.is_alive():self.surface.close()
