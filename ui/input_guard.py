"""Filter human input aimed at one attached game while a dashboard run is active.

Windows delivers the low-level callbacks on a dedicated message thread. Never
move or confine the pointer, record keys, or suppress releases for a key/button
pressed before locking. The trainer uses posted window messages, which do not
go through these physical input filters.
"""
import ctypes as C
from ctypes import wintypes as W
import mmap
import struct
import threading
import uuid


def _declare(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.argtypes, fn.restype = args, result
    return fn


_user = C.WinDLL("user32", use_last_error=True)
_kernel = C.WinDLL("kernel32", use_last_error=True)
_hook = C.WINFUNCTYPE(C.c_ssize_t, C.c_int, W.WPARAM, W.LPARAM)
_install = _declare(_user, "SetWindowsHookExW", W.HANDLE, C.c_int, _hook, W.HMODULE, W.DWORD)
_remove = _declare(_user, "UnhookWindowsHookEx", W.BOOL, W.HANDLE)
_next = _declare(_user, "CallNextHookEx", C.c_ssize_t, W.HANDLE, C.c_int, W.WPARAM, W.LPARAM)
_module = _declare(_kernel, "GetModuleHandleW", W.HMODULE, W.LPCWSTR)
_tick = _declare(_kernel, "GetTickCount", W.DWORD)
_timer = _declare(_user, "SetTimer", C.c_size_t, W.HWND, C.c_size_t, W.UINT, C.c_void_p)
_kill_timer = _declare(_user, "KillTimer", W.BOOL, W.HWND, C.c_size_t)
_message = _declare(_user, "GetMessageW", C.c_int, C.POINTER(W.MSG), W.HWND, W.UINT, W.UINT)
_foreground = _declare(_user, "GetForegroundWindow", W.HWND)


class _GuiInfo(C.Structure):
    _fields_ = [("size",W.DWORD),("flags",W.DWORD)] + [
        (name,W.HWND) for name in ("active","focus","capture","menu","move","caret")
    ] + [("rect",W.RECT)]


_gui = _declare(_user,"GetGUIThreadInfo",W.BOOL,W.DWORD,C.POINTER(_GuiInfo))


def _game_focused(form, game):
    front = _foreground()
    if front in (form,game):
        return True
    if not front or _ancestor(form,2)!=front:
        return False
    info = _GuiInfo(size=C.sizeof(_GuiInfo))
    return bool(_gui(0,C.byref(info)) and _within(info.focus,form))


def _front_game(form,game):
    front=_foreground()
    return bool(front and (front in (form,game) or front==_ancestor(form,2)))
# MSLLHOOKSTRUCT.pt is physical even for a DPI-virtualized Tk window.
_at = _declare(_user, "WindowFromPhysicalPoint", W.HWND, W.POINT)
_ancestor = _declare(_user, "GetAncestor", W.HWND, W.HWND, W.UINT)
_visible = _declare(_user, "IsWindowVisible", W.BOOL, W.HWND)
_thread = _declare(_user, "GetWindowThreadProcessId", W.DWORD, W.HWND, C.POINTER(W.DWORD))
_key_state = _declare(_user, "GetAsyncKeyState", C.c_short, C.c_int)

_MOUSE, _KEYBOARD, _STOP = 1, 2, 4
_KEYDOWN, _KEYUP, _SYSKEYDOWN, _F8 = 0x100, 0x101, 0x104, 0x77
_BUTTONS = {0x201, 0x204, 0x207, 0x20B}
_RELEASES = {m + 1 for m in _BUTTONS}
_WHEEL = {0x20A, 0x20E}
_ACTIONS = _BUTTONS | _RELEASES | _WHEEL
_SHORTCUTS = {0x5B, 0x5C, 0x12, 0xA4, 0xA5}  # Windows and Alt


def _identity(hwnd):
    pid = W.DWORD()
    tid = _thread(hwnd, C.byref(pid))
    return (pid.value, tid) if tid else None


def _within(window, container):
    # Dream Seeker can retain WS_POPUP after SetParent. IsChild alone misses it.
    for _ in range(32):
        if not window:
            return False
        if window == container:
            return True
        window = _ancestor(window, 1)  # GA_PARENT never follows an owner link
    return False


class InputGuard:
    """One run. The takeover callback must just notify the UI, e.g. via a queue."""
    def __init__(self, form, game, on_takeover):
        self.form, self.game = int(form), int(game)
        self._owner = _identity(self.form), _identity(self.game)
        if not all(self._owner) or not self._attached():
            raise RuntimeError("The selected game is no longer attached to this window.")
        self._notify = on_takeover
        self.name = "Local\\TabZ-input-" + uuid.uuid4().hex
        # Read by tabs_host.DashboardInput. HWND pair, mask, last accepted
        # physical input tick, heartbeat. No key values or coordinates.
        self._shared = mmap.mmap(-1, 28, tagname=self.name)
        struct.pack_into("<QQIII", self._shared, 0, self.form, self.game, 0, 0, _tick())
        self._ready = threading.Event()
        self._done = threading.Event()
        self._mutex = threading.Lock()
        self._mask = 0
        self._error = None
        self._runner = threading.Thread(target=self._run, daemon=True, name="TabZ game controls")
        self._buttons = set()
        self._keys = set()

    def _attached(self):
        return (_within(self.game, self.form)
                and self._owner == (_identity(self.form), _identity(self.game)))

    def start(self):
        self._runner.start()
        if not self._ready.wait(3):
            self.close()
            raise RuntimeError("The game input filter did not start.")
        if self._error:
            self.close()
            raise self._error

    def set_locked(self, mouse, keyboard):
        mask = (_MOUSE if mouse else 0) | (_KEYBOARD if keyboard else 0)
        with self._mutex:
            if self._mask & _STOP:
                return
            self._mask = mask
            struct.pack_into("<I", self._shared, 16, mask)

    def _release(self):
        with self._mutex:
            if self._mask & _STOP:
                return
            self._mask = _STOP
            struct.pack_into("<I", self._shared, 16, _STOP)

    def close(self):
        self._done.set()
        self._release()
        if self._runner.ident and threading.current_thread() is not self._runner:
            self._runner.join(timeout=1)
        if not self._runner.is_alive():
            self._shared.close()

    def _accepted(self):
        struct.pack_into("<I", self._shared, 20, _tick())
        return False

    def _game_visible(self):
        return _visible(self.game) and self._attached()

    def _mouse(self, message, address):
        if message not in _ACTIONS or not _front_game(self.form,self.game):
            return False  # Pointer travel is always free, even during a lock.
        target = _at(W.POINT.from_address(address))
        inside = _within(target, self.game)
        if message in _RELEASES:
            blocked = message - 1 in self._buttons
            self._buttons.discard(message - 1)
            return blocked and inside and self._game_visible()
        if not inside or not self._game_visible():
            return False
        if self._mask & _MOUSE:
            if message in _BUTTONS:
                self._buttons.add(message)
            return True
        self._buttons.discard(message)
        return self._accepted()

    def _keyboard(self, message, address):
        if not _front_game(self.form,self.game):
            return False
        vk = W.DWORD.from_address(address).value
        inside = _game_focused(self.form,self.game) and self._game_visible()
        if vk == _F8 and message in (_KEYDOWN, _SYSKEYDOWN):
            self._release()
            return inside
        if message == _KEYUP:
            blocked = vk in self._keys
            self._keys.discard(vk)
            return blocked and inside
        if not inside or message != _KEYDOWN or vk in _SHORTCUTS:
            return False
        if any(_key_state(key) & 0x8000 for key in (0x5B, 0x5C, 0x12)):
            return False
        if self._mask & _KEYBOARD:
            self._keys.add(vk)
            return True
        # A held key can start repeating after the player unlocks it. The game
        # must see the matching up even if its first down was suppressed.
        self._keys.discard(vk)
        return self._accepted()

    def _callback(self, filter_event):
        @_hook
        def handle(code, message, address):
            if code == 0 and not self._mask & _STOP:
                try:
                    if filter_event(message, address):
                        return 1
                except Exception:
                    self._release()
            return _next(None, code, message, address)
        return handle

    def _refresh_hooks(self, hooks, callbacks):
        # Windows waits synchronously for low-level callbacks. Even a hook
        # that always passes input through can stall an unrelated program.
        # Remove both hooks while another window is active. Install only an
        # explicitly locked device while the game is in the foreground.
        focused=_front_game(self.form,self.game)
        desired=self._mask if focused and not self._mask & _STOP else 0
        for flag,kind,callback in callbacks:
            if flag in hooks and not desired & flag:
                _remove(hooks.pop(flag))
                (self._keys if flag==_KEYBOARD else self._buttons).clear()
            if desired & flag and flag not in hooks:
                hook=_install(kind,callback,_module(None),0)
                if not hook:
                    raise C.WinError(C.get_last_error())
                hooks[flag]=hook
        return focused

    def _run(self):
        hooks = {}
        timer = None
        try:
            # Keep the callback objects alive until after UnhookWindowsHookEx.
            callbacks = [(_KEYBOARD,13,self._callback(self._keyboard)),(_MOUSE,14,self._callback(self._mouse))]
            self._refresh_hooks(hooks,callbacks)
            timer = _timer(None, 0, 32, None)
            if not timer:
                raise C.WinError(C.get_last_error())
            self._ready.set()
            msg = W.MSG()
            previous=0
            while not self._mask & _STOP and _message(C.byref(msg), None, 0, 0) > 0:
                if not self._attached():
                    break
                if self._refresh_hooks(hooks,callbacks):
                    # Poll only the local stop shortcut and game-directed
                    # controls. Never reserve a desktop hotkey.
                    if _key_state(_F8) & 0x8000:
                        self._release()
                        break
                    pressed=0
                    if not self._mask & _KEYBOARD and _game_focused(self.form,self.game):
                        pressed=int(any(_key_state(k)&0x8000 for k in (0x25,0x26,0x27,0x28,0x0D,0x20)))
                    if not self._mask & _MOUSE and any(_key_state(k)&0x8000 for k in (1,2,4)):
                        point=W.POINT()
                        if _user.GetPhysicalCursorPos(C.byref(point)) and _within(_at(point),self.game):
                            pressed|=2
                    if pressed or previous:
                        self._accepted()
                    previous=pressed
                else:
                    previous=0
                struct.pack_into("<I", self._shared, 24, _tick())
        except Exception as exc:
            self._error = exc
        finally:
            self._release()
            if timer:
                _kill_timer(None, timer)
            for hook in hooks.values():
                _remove(hook)
            self._keys.clear()
            self._buttons.clear()
            if self._ready.is_set() and not self._done.is_set():
                self._notify()
            self._ready.set()
