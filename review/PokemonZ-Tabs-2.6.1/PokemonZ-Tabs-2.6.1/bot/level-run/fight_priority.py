"""Let a fight go before other programs while the computer is full.

A turn lasts about twenty seconds. On 2026-12-27 at 10:15 PM other programs kept every processor busy, one picture of the game took
up to three seconds, and two turns ran out with an attack chosen. The client needs little time, only at once. One step above
normal gave it that: the same work took 23 ms in place of 109 with three busy programs for each processor. It applies to the
client, its helper and the game, only during a fight, and never while somebody plays a full-screen game on this computer.
"""
import ctypes as C, functools, os, threading

NORMAL, ABOVE = 0x20, 0x8000


def _handle(pid):
    kernel = C.WinDLL("kernel32", use_last_error=True)
    kernel.OpenProcess.restype = C.c_void_p
    kernel.OpenProcess.argtypes = [C.c_ulong, C.c_int, C.c_ulong]
    kernel.GetPriorityClass.argtypes = kernel.CloseHandle.argtypes = [C.c_void_p]
    kernel.SetPriorityClass.argtypes = [C.c_void_p, C.c_ulong]
    return kernel, kernel.OpenProcess(0x1200, False, pid)      # set information, query limited information


def change(pid, old, new):
    """Whether this program went from one class to the other. Any other class was chosen by somebody, and stays."""
    try:
        kernel, handle = _handle(pid)
        if not handle:
            return False
        try:
            return kernel.GetPriorityClass(handle) == old and bool(kernel.SetPriorityClass(handle, new))
        finally:
            kernel.CloseHandle(handle)
    except (OSError, AttributeError):
        return False


class Raised:
    """The programs that were raised here, so that exactly those are put back."""
    def __init__(self):
        self.pids = set()

    def up(self, *pids):
        self.pids |= {pid for pid in pids if pid and pid not in self.pids and change(pid, NORMAL, ABOVE)}
        return len(self.pids)

    def down(self):
        while self.pids:
            change(self.pids.pop(), ABOVE, NORMAL)


def fills_a_screen(window, user):
    """Whether this window covers a whole monitor, as a game does. The empty desktop does not count."""
    name = C.create_unicode_buffer(64)
    user.GetClassNameW(window, name, 64)
    if name.value in ("Progman", "WorkerW"):
        return False
    class Monitor(C.Structure):
        _fields_ = [("size", C.c_ulong), ("all", C.c_long * 4), ("work", C.c_long * 4), ("flags", C.c_ulong)]
    box, info = (C.c_long * 4)(), Monitor(C.sizeof(Monitor))
    user.MonitorFromWindow.restype = C.c_void_p
    user.MonitorFromWindow.argtypes = [C.c_void_p, C.c_ulong]
    user.GetMonitorInfoW.argtypes = [C.c_void_p, C.c_void_p]
    if not (user.GetWindowRect(window, box) and user.GetMonitorInfoW(user.MonitorFromWindow(window, 2), C.byref(info))):
        return True                            # cannot tell: leave the computer to the other program
    left, top, right, bottom = info.all
    return box[0] <= left and box[1] <= top and box[2] >= right and box[3] >= bottom


def game_in_front():
    """Whether somebody uses a full-screen program at the visible desktop. It only looks, and counts as yes when it cannot tell.

    The thread that asks must own no window: it moves to the visible desktop, because the helper may live on a hidden one.
    """
    user = C.WinDLL("user32", use_last_error=True)
    user.OpenInputDesktop.restype = user.GetForegroundWindow.restype = C.c_void_p
    user.SetThreadDesktop.argtypes = user.CloseDesktop.argtypes = [C.c_void_p]
    user.GetClassNameW.argtypes = [C.c_void_p, C.c_wchar_p, C.c_int]
    user.GetWindowRect.argtypes = [C.c_void_p, C.c_void_p]
    desk = user.OpenInputDesktop(0, False, 0x0001)
    if not desk:
        return True
    before = _desktop_of_this_thread(user)
    try:
        if not user.SetThreadDesktop(desk):
            return True
        window = user.GetForegroundWindow()
        return bool(window) and fills_a_screen(window, user)
    finally:
        user.SetThreadDesktop(before)
        user.CloseDesktop(desk)


def _desktop_of_this_thread(user):
    user.GetThreadDesktop.restype = C.c_void_p
    user.GetThreadDesktop.argtypes = [C.c_ulong]
    return user.GetThreadDesktop(C.WinDLL("kernel32").GetCurrentThreadId())


class Guard:
    """Keeps a fight's programs raised, but never while somebody plays a full-screen game. It looks twice a second."""
    def __init__(self, busy=game_in_front, pause=.5):
        self.busy, self.pause, self.raised = busy, pause, Raised()
        self.thread = self.over = None

    def start(self, *pids):
        self.stop()
        self.over = threading.Event()
        self.thread = threading.Thread(target=self._watch, args=(self.over, pids), daemon=True)
        self.thread.start()

    def _watch(self, over, pids):
        try:
            while not over.is_set():
                if self.busy():
                    self.raised.down()
                else:
                    self.raised.up(*pids)
                over.wait(self.pause)
        finally:
            self.raised.down()

    def stop(self):
        if self.thread:
            self.over.set()
            self.thread.join()
            self.thread = None


def first(fight):
    """Run a fight ahead of other programs. Without a connected helper, as in a test, nothing changes."""
    @functools.wraps(fight)
    def run(*args, **options):
        import tabs_io
        if tabs_io._c is None:
            return fight(*args, **options)
        pids = _tell(tabs_io, os.getpid()) or ()
        try:
            return fight(*args, **options)
        finally:
            _tell(tabs_io, None)
            for pid in pids:                   # the helper may have died in the middle of the fight
                change(pid, ABOVE, NORMAL)
    return run


def _tell(tabs_io, client):
    try:
        return tabs_io.call("fight_first", client)
    except Exception:
        return None                            # an older helper does not know this, and no fight depends on it
