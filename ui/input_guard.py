"""Per-session input gate. The only input source is TabZ's own view control."""
import ctypes as C
from ctypes import wintypes as W
import mmap
import struct
import threading
import uuid
from isolation import verify,api,user,kernel,getdesk,name,threadid

_tick=api(kernel,"GetTickCount",W.DWORD)
_thread=api(user,"GetWindowThreadProcessId",W.DWORD,W.HWND,C.POINTER(W.DWORD))
_ancestor=api(user,"GetAncestor",W.HWND,W.HWND,W.UINT)
_MOUSE,_KEYBOARD,_STOP=1,2,4


def _identity(hwnd):
    pid=W.DWORD()
    tid=_thread(hwnd,C.byref(pid))
    return (pid.value,tid) if tid else None


def _within(hwnd,form):
    for _ in range(32):
        if not hwnd:return False
        if hwnd==form:return True
        hwnd=_ancestor(hwnd,1)
    return False


class InputGuard:
    def __init__(self,form,game,on_takeover):
        self.form,self.game=int(form),int(game)
        self._owner=_identity(self.form),_identity(self.game)
        self._desktop=name(getdesk(threadid()))
        if not all(self._owner) or not self._attached():
            raise RuntimeError("The selected game is no longer attached.")
        self._notify=on_takeover
        self.name="Local\\TabZ-input-"+uuid.uuid4().hex
        self._shared=mmap.mmap(-1,28,tagname=self.name)
        struct.pack_into("<QQIII",self._shared,0,self.form,self.game,0,0,_tick())
        self._done=threading.Event()
        self._mutex=threading.Lock()
        self._mask=0
        self._runner=threading.Thread(target=self._run,daemon=True,name="TabZ heartbeat")

    def _attached(self):
        return (_within(self.game,self.form) and self._owner==(_identity(self.form),_identity(self.game))
                and all(name(getdesk(tid))==self._desktop for _,tid in self._owner))

    def start(self):
        if verify()!=self._desktop:
            raise RuntimeError("Game desktop changed.")
        self._runner.start()

    def set_locked(self,mouse,keyboard):
        with self._mutex:
            if self._mask&_STOP:return
            self._mask=(_MOUSE if mouse else 0)|(_KEYBOARD if keyboard else 0)
            struct.pack_into("<I",self._shared,16,self._mask)

    def accept(self,keyboard):
        """Invalidate trainer decisions before relaying a deliberate local action."""
        with self._mutex:
            if self._mask&(_STOP|(_KEYBOARD if keyboard else _MOUSE)):
                return False
            struct.pack_into("<I",self._shared,20,_tick())
            return True

    def _release(self):
        with self._mutex:
            if self._mask&_STOP:return
            self._mask=_STOP
            struct.pack_into("<I",self._shared,16,_STOP)

    def close(self):
        self._done.set()
        self._release()
        if self._runner.ident and threading.current_thread()!=self._runner:
            self._runner.join(timeout=1)
        if not self._runner.is_alive():
            self._shared.close()

    def _run(self):
        try:
            while not self._done.wait(.2):
                if self._mask&_STOP or verify()!=self._desktop or not self._attached():
                    break
                struct.pack_into("<I",self._shared,24,_tick())
        except (OSError,RuntimeError):
            pass
        finally:
            self._release()
            if not self._done.is_set():self._notify()
