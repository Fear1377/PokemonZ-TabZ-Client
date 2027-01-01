"""Runs PokemonZ Tabs on a hidden Windows desktop and lets the fight code see and steer the game inside its tab.

Nothing here touches the visible screen, mouse or keyboard: windows live on their own desktop, pictures come from
PrintWindow, and input is posted as messages to the game's own windows.
  python tabs_host.py --exe ...\\PokemonZTabs.exe --data <folder>   (stays running; other scripts use tabs_io.py)
"""
import argparse, ctypes as C, hashlib, json, mmap, os, re, struct, sys, threading, time, traceback
from ctypes import wintypes as W
from itertools import chain
from multiprocessing.connection import Listener
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "pz-tabs"))
import hd
from game_view import fight_bytes, GameUnavailable, TurnWatch, RETRY_SECONDS, blank_board, connection_issue, processing_bytes
import fight_priority
from control_priority import ClockAtZero, ControlPriority, Held, ManualIntervention, receipt
p, mine = hd.p, hd.mine
INFO = Path(os.environ.get("PZ_TABS_INFO") or HERE / "tabs-host.json")
VK = dict(Left=0x25, Up=0x26, Right=0x27, Down=0x28)
SCAN = dict(Left=0x4B, Up=0x48, Right=0x4D, Down=0x50)
QUEST_CLOSE_ID = 1128
QUEST_SLOT_IDS = {1098, 1099, 1100}
OBSERVATIONS = {"observe", "capture", "snap", "labels"}
MANUAL_ACTIONS = {"manual_click", "manual_right_click", "manual_drag", "manual_move", "manual_close_journal", "manual_close_leftovers"}


class DashboardInput:
    """Dashboard commands apply to exactly one attached window pair and run."""
    MOUSE, KEYBOARD, STOP = 1, 2, 4

    def __init__(self, attached, now):
        self.windows = tuple(attached)
        self.now = now
        stop = os.environ.get("PZ_DASH_STOP")
        self.stop = Path(stop) if stop else None
        name = os.environ.get("PZ_INPUT_GUARD")
        self.shared = mmap.mmap(-1, 28, tagname=name, access=mmap.ACCESS_READ) if name else None
        if self.shared is not None and self.state()[0] & self.STOP:
            raise RuntimeError("The dashboard input guard is offline or belongs to another game.")

    def state(self):
        if self.shared is None:
            return 0, None
        # See ui/input_guard.py. Compare unsigned ticks across the Windows wrap.
        form, game, mask, accepted, heartbeat = struct.unpack_from("<QQIII", self.shared)
        if (form, game) != self.windows or ((self.now() - heartbeat) & 0xffffffff) > 2500:
            return self.STOP, None
        return mask, accepted or None

    def blocked(self, action):
        mask, _ = self.state()
        return bool(mask & (self.KEYBOARD if action == "manual_move" else self.MOUSE))

    def signal_late(self):
        """Only the dashboard's sign of life is overdue. It never asked to stop, and the windows are still the same."""
        if self.shared is None:
            return False
        form, game, mask, _, heartbeat = struct.unpack_from("<QQIII", self.shared)
        return ((form, game) == self.windows and not mask & self.STOP
                and ((self.now() - heartbeat) & 0xffffffff) > 2500)

    def check(self, patience=4):
        """Nothing is sent while the sign of life is missing. On an overloaded computer it can come late."""
        waited, end = False, time.monotonic() + patience
        while self.signal_late() and time.monotonic() < end and not (self.stop and self.stop.exists()):
            waited = True
            time.sleep(.05)
        if self.stop and self.stop.exists():
            raise ManualIntervention("the dashboard asked to stop")
        if self.signal_late():
            raise ManualIntervention("no sign of life from the dashboard")
        if self.state()[0] & self.STOP:
            raise ManualIntervention("the dashboard let go of this game")
        if waited:
            raise Held("the dashboard's sign of life was late")


class LastInput(C.Structure):
    _fields_ = [("size", W.UINT), ("tick", W.DWORD)]


class WindowInputPriority:
    """Use the input timestamp only. This never reads a key or the mouse position."""
    def __init__(self, owned, last_input, now):
        self.owned, self.last_input, self.now = owned, last_input, now
        self.previous = None
        self.thread = threading.local()

    def sample(self):
        if self.owned():
            tick = self.last_input()
            if tick is not None:
                self.previous = tick
        return self.previous

    def observe(self):
        self.thread.observed = self.sample()

    def check(self):
        tick = self.sample()
        if tick is not None and (tick != getattr(self.thread, "observed", None) or
                                 (self.owned() and ((self.now()-tick) & 0xffffffff) < 220)):
            raise ManualIntervention("a key or button was pressed")


class GUI(C.Structure):
    _fields_ = [("cb", W.DWORD), ("flags", W.DWORD)] + [(n, p.HANDLE) for n in ("active", "focus", "capture", "menu", "move", "caret")] + [("rc", W.RECT)]


def rect(h):
    r = W.RECT(); p.win_rect(h, C.byref(r)); return r.left, r.top, r.right, r.bottom


def pid_of(h):
    d = W.DWORD(); p.win_pid(h, C.byref(d)); return d.value


def image_of(pid):
    k = p.kern
    k.OpenProcess.restype = p.HANDLE
    h = k.OpenProcess(0x1000, False, pid)
    if not h: return ""
    try:
        b, n = C.create_unicode_buffer(1024), W.DWORD(1024)
        return b.value if k.QueryFullProcessImageNameW(p.HANDLE(h), 0, b, C.byref(n)) else ""
    finally: k.CloseHandle(p.HANDLE(h))


def off_input_desktop():
    """True only when Windows confirms this input handler is on a different desktop."""
    open_input = p.decl(mine, "OpenInputDesktop", p.HANDLE, p.DWORD, p.BOOL, p.DWORD)
    close = p.decl(mine, "CloseDesktop", p.BOOL, p.HANDLE)
    current = p.decl(mine, "GetThreadDesktop", p.HANDLE, p.DWORD)(p.kern.GetCurrentThreadId())
    query = p.decl(mine, "GetUserObjectInformationW", p.BOOL, p.HANDLE, C.c_int, C.c_void_p,
                   p.DWORD, C.c_void_p)

    def name(handle):
        buffer = C.create_unicode_buffer(256)
        return buffer.value.casefold() if handle and query(handle, 2, buffer, C.sizeof(buffer), None) else None

    visible = open_input(0, False, 1)
    if not visible:
        return False
    try:
        a, b = name(current), name(visible)
        return bool(a and b and a != b)
    finally:
        close(visible)


class Here:
    """The desktop the app is already on. Used when the app itself starts the training in one of its tabs."""
    def __init__(s,owners):
        s.owners=owners
        s.h=p.need(p.decl(p.user,"GetThreadDesktop",p.HANDLE,p.DWORD)(p.kern.GetCurrentThreadId()),"GetThreadDesktop")
    def top(s):
        # Do not query captions or controls of unrelated desktop applications.
        return [(h,p.describe(h,False)) for h in p.all_windows(s.h,True) if pid_of(h) in s.owners]
    kids, shot, send = hd.Desk.kids, hd.Desk.shot, hd.Desk.send
    def run(s, *_): raise RuntimeError("PokemonZ Tabs isn't open")
    def close(s): pass


EVOLUTION_WAITS = "A Pok\u00e9mon is ready to evolve. Answer the Evolution box in the game, then resume."


KNOWN_WINDOWS = {(300, 170), (400, 400), (416, 439), (650, 393), (258, 192), (321, 210), (337, 66)}   # journal pages, update log, partner's moves, Skills, Evolution


LEFTOVERS = {(300, 170), (400, 400), (416, 439), (650, 393), (239, 376)}


def popup_answer(text, buttons):
    """What to press in a question box of the game this client has no plan for, or None to leave it to the person.

    Single buttons only close a notice. Offers are turned down: that gives nothing away and keeps the run going.
    """
    if re.search(r"password|log ?in\b|sign ?in|account|install|download", text, re.I):
        return None
    if len(buttons) == 1:
        return buttons[0]
    return next((b for b in buttons if b.strip().casefold() in ("no", "no thanks", "cancel", "decline", "later")), None)


class Host:
    zero = False
    popups_due = 0.0
    popups_open = None
    popups_noted = frozenset()
    evolution_due = 0.0
    evolution_seen = None
    attached = None   # (app window, game window) when running inside an open app
    def __init__(s, exe, data, attached=None):
        s.exe, s.data = exe, data
        s.first = fight_priority.Guard()
        s.turn_watch = TurnWatch()
        s.zero = s.view_failed = s.reconnect_sent = s.auto_reconnect = False
        s.original_pids = tuple(pid_of(h) for h in attached) if attached else ()
        if attached:
            s.attached = attached
            s.desk = Here(s.original_pids)
            s.at = (0, 0)
            s.lock = threading.Lock()
            s.g = attached[1]
            s.keys_to = None
            foreground = p.decl(mine, "GetForegroundWindow", p.HANDLE)
            last = p.decl(mine, "GetLastInputInfo", p.BOOL, C.POINTER(LastInput))
            tick_count = p.decl(p.kern, "GetTickCount", W.DWORD)
            def hardware_tick():
                info = LastInput(C.sizeof(LastInput), 0)
                return info.tick if last(C.byref(info)) else None
            def game_is_foreground():
                top = foreground()
                return bool(top and pid_of(top) in (pid_of(attached[0]), pid_of(attached[1])))
            s.dashboard = DashboardInput(attached, tick_count)
            if s.dashboard.shared is not None:
                # Only accepted game input invalidates a frame. Desktop activity,
                # pointer travel and blocked presses do not interrupt navigation.
                s.input_priority = WindowInputPriority(lambda: True, lambda: s.dashboard.state()[1], tick_count)
            else:
                s.input_priority = WindowInputPriority(game_is_foreground, hardware_tick, tick_count)
            s.relay_priority = ControlPriority()
            s.input_source = threading.local()
            return
        s.desk = hd.Desk("PZTabsPlay")
        s.at = (0, 0); s.lock = threading.Lock(); s.g = None
        s.start()

    def start(s):
        s.desk.run(f'"{s.exe}" --data "{s.data}" --account {os.environ.get("PZ_ACCOUNT","")}')

    # ---- windows
    def form(s):
        if s.attached:
            if not mine.IsWindow(p.HANDLE(s.attached[0])): raise RuntimeError("PokemonZ Tabs isn't open")
            return s.attached[0]
        for h, w in s.desk.top():
            if w["text"] == "PokemonZ Tabs" and w["visible"] and "WindowsForms10" in w["class"]: return h
        raise RuntimeError("PokemonZ Tabs isn't open")

    def game(s):
        """The 960x608 Dream Seeker window inside the tab."""
        if s.g and mine.IsWindow(p.HANDLE(s.g)): return s.g
        if s.attached: raise RuntimeError("The game in this tab was closed")
        for h, w in s.desk.kids(s.form()):
            if w["class"] == "#32770" and w["visible"] and image_of(w["pid"]).lower().endswith("dreamseeker.exe"):
                r = W.RECT(); p.client_rect(h, C.byref(r))
                if (r.right, r.bottom) == (960, 608): s.g = h; return h
        raise RuntimeError("Active window is not the 960x608 Pokemon Z game")

    def dialogs(s):
        try: pid = pid_of(s.game())
        except RuntimeError: pid = None
        out = []
        for h, w in s.desk.top():
            if s.attached and w["pid"] != pid: continue   # another tab's game
            if not w["visible"] or not image_of(w["pid"]).lower().endswith("dreamseeker.exe"): continue
            kids = [(c, k) for c, k in s.desk.kids(h) if k["visible"]]
            out.append(dict(h=h, text=hd.text(h), rect=w["rect"], cls=w["class"], enabled=bool(mine.IsWindowEnabled(p.HANDLE(h))),
                            buttons=[hd.text(c).replace("&", "") for c, k in kids if k["class"].lower() == "button"],
                            labels=[hd.text(c)[:300] for c, k in kids if k["class"].lower() == "static"]))
        return out

    grown = 0
    def roomy(s):
        """On the hidden desktop: make the app large enough to show the whole game, or the picture is cut off."""
        if s.attached or s.grown > 2: return
        mine.GetAncestor.restype = p.HANDLE; f = s.form(); a = rect(f); g = rect(s.game()); par = rect(mine.GetAncestor(p.HANDLE(s.game()), 1))
        if par[2] - par[0] < g[2] - g[0] or par[3] - par[1] < g[3] - g[1]:
            s.grown += 1; mine.SetWindowPos(p.HANDLE(f), None, 0, 0, a[2] - a[0] + 400, a[3] - a[1] + 260, 0x4 | 0x10); time.sleep(.5)

    # ---- operations
    def op_state(s):
        out = dict(dialogs=s.dialogs())
        f = s.form()
        out["form"] = [(hd.text(c)[:300], k["class"][:40], k["rect"]) for c, k in s.desk.kids(f) if k["visible"] and hd.text(c)]
        try: out["game"] = dict(h=s.game(), title=hd.text(s.game()), enabled=bool(mine.IsWindowEnabled(p.HANDLE(s.game()))))
        except RuntimeError: out["game"] = None
        return out

    def op_press_app(s, text):
        for c, k in s.desk.kids(s.form()):
            if k["visible"] and "BUTTON" in k["class"].upper() and hd.text(c) == text and mine.IsWindowEnabled(p.HANDLE(c)):
                s.post(c, 0xF5, 0, 0); return True
        return False

    def op_shot(s, path, h=None):
        s.desk.shot(h or s.form(), path); return path

    def unminimize(s, top):
        """Open a minimized game window again far outside the screen, without taking the focus: still out of sight, but it can be pictured."""
        class WP(C.Structure): _fields_ = [("n", W.UINT), ("flags", W.UINT), ("show", W.UINT), ("mn", W.POINT), ("mx", W.POINT), ("r", W.RECT)]
        w = WP(); w.n = C.sizeof(w); mine.GetWindowPlacement(p.HANDLE(top), C.byref(w)); r = w.r; a, b = r.right - r.left, r.bottom - r.top
        r.left, r.top, r.right, r.bottom = -15000, 200, -15000 + a, 200 + b; w.show = 4; w.flags = 0
        mine.SetWindowPlacement(p.HANDLE(top), C.byref(w)); time.sleep(.3)

    def read_pixels(s):
        g = s.game()
        if s.attached and mine.IsIconic(p.HANDLE(mine.GetAncestor(p.HANDLE(g), 2))):
            raise RuntimeError("Capture paused while the game window is minimized")
        s.roomy()
        # One DIB per connection thread. A shared DIB/DC may be invalid after
        # the thread that created it exits.
        if not hasattr(s, "capture_local"):
            s.capture_local = threading.local()
        local = s.capture_local
        if not hasattr(local, "surface"):
            sdc = p.get_dc(None); dc = p.new_dc(sdc)
            p.release_dc(None, sdc)
            bi = p.Dib(); bi.size = 40; bi.width = 960; bi.height = -608; bi.planes = 1; bi.bits = 32
            bits = p.PTR(); bmp = p.new_dib(dc, C.byref(bi), 0, C.byref(bits), None, 0)
            if not dc or not bmp or not bits:
                if bmp: p.del_obj(bmp)
                if dc: p.del_dc(dc)
                raise RuntimeError("Game capture surface allocation failed")
            local.surface = dc, bits, bmp, p.select(dc,bmp)
        dc,bits,_,_ = local.surface
        if not p.draw(g,dc,3):
            raise RuntimeError("The game window could not be pictured")
        return C.string_at(bits, 960*608*4)

    def inspect_view(s, data):
        return s._inspect_capture(data,False)[:2]

    def _inspect_capture(s, data, include_hud):
        # A dropped connection can leave the previous red digit on a blank map.
        # Give BYOND the full retry interval even when that digit was zero.
        blank = blank_board(data)
        s.zero = not blank and processing_bytes(data)
        # The stall watchdog and observer must agree on this capture. Do not
        # fetch a second, potentially newer set of labels during a red zero.
        labels = s.op_labels(True) if not blank and (s.zero or include_hud) else None
        marker = None
        if s.zero:
            # Progress in the battle log or HP/PP is evidence of a live turn.
            marker = tuple((x,y,hash(t)) for x,y,t in labels
                           if (x<20 and 380<=y<=392) or (590<=x<=655 and 468<=y<=555))
        stalled = s.turn_watch.update(s.zero,marker)
        s.view_failed = blank or stalled
        return blank, stalled, labels

    def still_disconnected(s):
        blank, stalled = s.inspect_view(s.read_pixels())
        return blank or stalled

    def op_snap(s):
        return s._checked_capture(False)[0]

    def _checked_capture(s, include_hud):
        if s.reconnect_sent:
            raise GameUnavailable("Reconnect requested. Check the game tab before restarting.")
        for attempt in range(5):
            data = s.read_pixels()
            blank, stalled, labels = s._inspect_capture(data,include_hud)
            if s.zero and s.op_settle_evolution() == "waiting":
                raise GameUnavailable(EVOLUTION_WAITS)
            if waiting := s.settle_popups():
                raise GameUnavailable(waiting)
            if not blank and not stalled:
                return data, labels
            if stalled:
                break
            time.sleep(.06)
        reason = ("Turn processing has stayed at zero for 20 seconds." if stalled
                  else connection_issue(s.op_labels(hud_only=True)))
        if s.auto_reconnect:
            # A standalone trainer has no dashboard to supervise its connection.
            # Wait for BYOND's automatic retry before issuing one native request.
            import native_reconnect
            deadline = time.monotonic() + (0 if stalled else RETRY_SECONDS)
            while time.monotonic() < deadline:
                time.sleep(.35)
                if not s.still_disconnected():
                    raise ManualIntervention("the game reconnected")
            s.auto_reconnect = False
            try:
                s.reconnect_sent = native_reconnect.request(s)
            except (OSError, RuntimeError):
                s.reconnect_sent = False
            print(reason, "Reconnect requested." if s.reconnect_sent else "Check the game tab.", flush=True)
            if hasattr(s,"op_quit"):
                s.op_quit()
        raise GameUnavailable(reason)

    def guard_action(s):
        # Capture again just before a down/click. A disconnect can land after
        # an otherwise valid targeting frame, leaving the old HUD on screen.
        if getattr(s,"protect_actions",False) and not getattr(s.input_source,"manual",False):
            data = s.op_snap()
            if s.zero:
                raise ClockAtZero()
            if getattr(s,"walking",False) and fight_bytes(data):
                raise Held("a fight has started")

    def target(s, x, y):
        """Deepest visible child of the game window under a point, with the point in that child's own coordinates."""
        g = s.game(); pt = W.POINT(x, y); mine.ClientToScreen(p.HANDLE(g), C.byref(pt)); sx, sy = pt.x, pt.y
        node = g
        while True:
            c = mine.GetWindow(p.HANDLE(node), 5); hit = None   # first child, topmost first
            while c:
                r = rect(c)
                if mine.IsWindowVisible(p.HANDLE(c)) and r[0] <= sx < r[2] and r[1] <= sy < r[3]: hit = c; break
                c = mine.GetWindow(p.HANDLE(c), 2)
            if not hit: break
            node = hit
        pt = W.POINT(sx, sy); mine.ScreenToClient(p.HANDLE(node), C.byref(pt))
        return node, ((pt.y & 0xFFFF) << 16) | (pt.x & 0xFFFF)

    def gentle(s):
        """Leave another app's captured mouse alone before posting any action."""
        s.game()
        if s.attached:
            s.check_manual_input()
            return
        if s.confined():
            raise RuntimeError("Input paused while another activity confines the mouse")

    def confined(s):
        """Honor pointer confinement on the input desktop."""
        if off_input_desktop():
            return False
        r = W.RECT()
        if not mine.GetClipCursor(C.byref(r)):
            return True
        v = [mine.GetSystemMetrics(i) for i in (76, 77, 78, 79)]
        return (r.right - r.left, r.bottom - r.top) != (v[2], v[3])

    def in_front(s):
        """Check the actual host root, including the WebView shell when docked."""
        if not s.attached:
            return False
        front=mine.GetForegroundWindow()
        root=mine.GetAncestor(p.HANDLE(s.attached[0]),2)
        return bool(front and front==root)

    def external_capture(s):
        """Avoid changing another program's capture, even with a posted button press."""
        if not s.attached or s.in_front():
            return False
        if os.environ.get("TABZ_SANDBOX") and off_input_desktop():
            return False
        info=GUI();info.cb=C.sizeof(info)
        if not mine.GetGUIThreadInfo(0,C.byref(info)):
            return True
        return bool(info.capture or info.move or info.menu or s.confined())

    def watched(s, act):
        """Do one input. If the person's game loses its hold on the mouse at that moment, stop everything and send nothing more."""
        if s.attached:
            s.check_manual_input()
            return act()
        if (HERE / "mouse-trouble").exists(): raise RuntimeError("Stopped: an input seems to have freed the person's mouse")
        held = s.confined(); front = mine.GetForegroundWindow(); out = act()
        if held:
            time.sleep(.03)
            if not s.confined() and mine.GetForegroundWindow() == front:
                # the player (2026-12-06): pause instead of stopping for good, so Roselia is never left helpless in a fight.
                # If the person's game holds the mouse again after the pause, carry on; if not, or after 3 trips in 10 minutes, stop.
                note = lambda t: open(HERE / "mouse-trips.log", "a").write(time.strftime("%Y-%m-%d %H:%M:%S ") + t + chr(10))
                fp = pid_of(front); ours = fp in (pid_of(s.g), pid_of(s.attached[0]) if s.attached else -1) or image_of(fp).lower().rsplit(chr(92), 1)[-1] in ("dreamseeker.exe", "byond.exe", "pokemonztabs.exe")
                if not ours:      # the window in front is the person's, not Pokemon Z's: a posted input to the game cannot free their mouse
                    note("mouse free with the person's own window in front: not caused by Pokemon Z, carrying on"); return out
                note("trip"); time.sleep(3)
                now = time.time(); s.trips = [t for t in getattr(s, "trips", []) if now - t < 600] + [now]
                back = s.confined()
                note("mouse back in the game: carrying on" if back and len(s.trips) < 3 else "full stop")
                if not back or len(s.trips) >= 3:
                    (HERE / "mouse-trouble").write_text(time.ctime()); (HERE / "stop-level-tab").touch()
        return out

    def op_hover(s, x, y):
        s.gentle()
        if not (0 <= x < 960 and 0 <= y < 608): raise ValueError("Click outside game viewport")
        h, l = s.target(x, y); s.post(h, 0x200, 0, l); s.at = (x, y)

    def op_click_here(s, x, y):
        s.gentle()
        if (x, y) != s.at: raise ValueError("Pointer hotspot no longer matches the expected coordinates")
        h, l = s.target(x, y)
        def act():
            s.post(h, 0x201, 1, l)
            try: time.sleep(.03)
            finally: s.release(h, 0x202, 0, l)
        s.watched(act)

    def op_click(s, x, y):
        s.op_hover(x, y); time.sleep(.03); s.op_click_here(x, y)

    def op_right_click(s,x,y):
        s.op_hover(x,y)
        h,l=s.target(x,y)
        def act():
            s.post(h,0x204,2,l)
            try:
                time.sleep(.03)
            finally:
                s.release(h,0x205,0,l)
        s.watched(act)

    def op_pointer(s): s.game(); return s.at

    def check_manual_input(s,picture=True):
        if not getattr(s.input_source, "manual", False):
            if picture and getattr(s,"view_failed",False):
                raise GameUnavailable("Waiting for a fresh game view.")
            s.dashboard.check()
            s.input_priority.check()
            s.relay_priority.check()

    def owned_target(s,target):
        """Accept embedded controls and native Dream Seeker dialogs only."""
        if not s.attached:
            return True
        target=getattr(target,"value",target)
        if not target or not mine.IsWindow(p.HANDLE(target)):
            return False
        if os.environ.get("TABZ_SANDBOX"):
            from isolation import verify, getdesk, name as desktop_name
            try:
                if desktop_name(getdesk(mine.GetWindowThreadProcessId(p.HANDLE(target),None)))!=verify():
                    return False
            except (OSError,RuntimeError):
                return False
        pid=pid_of(target)
        if not pid or pid not in s.original_pids:
            return False
        node=target
        for _ in range(32):
            if node in s.attached:
                return True
            parent=mine.GetAncestor(p.HANDLE(node),1)
            if not parent or pid_of(parent)!=pid:
                break
            node=parent
        name=C.create_unicode_buffer(64)
        return bool(pid==s.original_pids[1] and p.win_class(node,name,64) and name.value=="#32770")

    def post(s, *args):
        """Recheck after slow window lookups. Releases bypass pauses but recheck ownership."""
        # A button (0xF5) belongs to a window of its own, not to the game picture. The game keeps its clock at zero
        # until its question is answered, so a zero clock or an old picture is no reason to hold that click back.
        if s.attached and not getattr(s.input_source, "manual", False) and args[1] in (0x100,0x201,0x204):
            s.guard_action()
        if s.attached:
            if (not s.owned_target(args[0])
                    or tuple(pid_of(h) for h in s.attached)!=s.original_pids):
                raise ManualIntervention("the window does not belong to this game")
            if args[1] in (0x200,0x201,0x204,0xF5) and s.external_capture():
                time.sleep(.08)
                raise ManualIntervention("another program holds the mouse")
        if s.attached and not getattr(s.input_source, "manual", False):
            if args[1] in (0x100,0x201,0x204,0xF5):
                s.check_manual_input(picture=args[1]!=0xF5)
            s.dashboard.check()
        return p.post(*args)

    def release(s,target,*args):
        if not s.owned_target(target):
            return False
        return p.post(target,*args)

    def op_manual_click(s, x, y):
        return s.manual_canvas(x, y, False)

    def op_manual_right_click(s, x, y):
        return s.manual_canvas(x, y, True)

    def op_manual_drag(s, x1, y1, x2, y2):
        """Relay a held left-button drag across the game canvas."""
        s.gentle()
        game=s.game()
        size=W.RECT()
        if (not p.client_rect(game,C.byref(size)) or
                not all(0<=value<limit for value,limit in ((x1,size.right),(x2,size.right),
                                                           (y1,size.bottom),(y2,size.bottom)))):
            raise ValueError("Drag points must be inside the 960x608 game view.")
        child_at=p.decl(mine,"ChildWindowFromPointEx",p.HANDLE,p.HANDLE,W.POINT,W.UINT)
        start=W.POINT(x1,y1)
        if not mine.ClientToScreen(p.HANDLE(game),C.byref(start)):
            raise RuntimeError("The game window moved.")
        local=W.POINT(start.x,start.y)
        if not mine.ScreenToClient(p.HANDLE(game),C.byref(local)):
            raise RuntimeError("The game window moved.")
        target=child_at(p.HANDLE(game),local,3) or game
        if pid_of(target)!=pid_of(game):
            raise RuntimeError("The selected game control changed ownership.")
        def packed(x,y):
            pt=W.POINT(x,y)
            if not mine.ClientToScreen(p.HANDLE(game),C.byref(pt)) or not mine.ScreenToClient(target,C.byref(pt)):
                raise RuntimeError("The game window moved during the drag.")
            return ((pt.y&0xffff)<<16)|(pt.x&0xffff)
        a=packed(x1,y1); b=packed(x2,y2)
        def act():
            if not s.post(target,0x200,0,a): return False
            time.sleep(.06)
            if not s.post(target,0x201,1,a): return False
            try:
                for step in range(1,13):
                    x=round(x1+(x2-x1)*step/12); y=round(y1+(y2-y1)*step/12)
                    if not s.post(target,0x200,1,packed(x,y)): return False
                    time.sleep(.025)
                time.sleep(.06)
            finally:
                released = s.release(target,0x202,0,b)
            return released
        return s.watched(act)

    def manual_canvas(s, x, y, right):
        return s.canvas_input(s.game(),x,y,right)

    def canvas_input(s, window, x, y, right=False, hold=0):
        size=W.RECT()
        if (not p.client_rect(window,C.byref(size)) or not (0<=x<size.right and 0<=y<size.bottom) or
                not mine.IsWindowVisible(p.HANDLE(window)) or not mine.IsWindowEnabled(p.HANDLE(window))):
            raise RuntimeError("The current game canvas cannot accept this click.")
        child_at=p.decl(mine,"ChildWindowFromPointEx",p.HANDLE,p.HANDLE,W.POINT,W.UINT)
        screen=W.POINT(x,y)
        if not mine.ClientToScreen(p.HANDLE(window),C.byref(screen)):
            raise RuntimeError("The game window moved.")
        owner=pid_of(window)
        for _ in range(12):
            local=W.POINT(screen.x,screen.y)
            if not mine.ScreenToClient(p.HANDLE(window), C.byref(local)):
                raise RuntimeError("The game window moved.")
            child=child_at(p.HANDLE(window),local,3)
            if not child or child==window:
                packed=(local.y<<16)|(local.x&0xffff)
                if not s.post(window,0x200,0,packed):
                    return False
                if hold:
                    time.sleep(hold)
                if not s.post(window,0x204 if right else 0x201,2 if right else 1,packed):
                    return False
                try:
                    if hold: time.sleep(hold)
                finally:
                    released = s.release(window,0x205 if right else 0x202,0,packed)
                return released
            if pid_of(child)!=owner:
                raise RuntimeError("The selected control changed ownership.")
            window=child
        raise RuntimeError("Could not identify the game input control.")

    def op_manual_move(s, key):
        s.op_move(key, .13)

    def op_manual_close_journal(s):
        panel = s.quest_panel()
        if panel is None:
            return False
        window, children = panel
        control_id=p.decl(mine,"GetDlgCtrlID",C.c_int,p.HANDLE)
        for child, meta in children:
            if meta["visible"] and meta["class"].lower()=="button" and control_id(child)==QUEST_CLOSE_ID:
                return bool(s.post(child,0xF5,0,0))
        return bool(s.post(window,0x10,0,0))

    def op_manual_close_leftovers(s):
        """Close the game's own panels that stay open over the map, so that a trainer can start. How many there were.

        Only untitled windows of sizes we know: update log, journal, Skills and the portrait's menu. Never a question box,
        a login or the partner's moves."""
        n = 0
        for d in s.dialogs():
            r = d["rect"]
            size = r[2] - r[0], r[3] - r[1]
            if not d["text"] and any(abs(size[0] - a) <= 12 and abs(size[1] - b) <= 12 for a, b in LEFTOVERS):
                s.post(d["h"], 0x10, 0, 0)
                n += 1
        return n

    def ally_panel(s):
        """The partner's move panel: an untitled 258x192 pop-up of this game. None when no partner is in a fight."""
        pid=pid_of(s.game())
        panels=[]
        # Read the owned top-level windows on every call. Asking for all
        # dialog *children* here used to read every move and number twice
        # before the first decision, costing the live capture its freshness.
        for h,meta in s.desk.top():
            if meta["pid"]!=pid or not meta["visible"] or meta["class"]!="#32770":
                continue
            left,top,right,bottom=meta["rect"]
            if ((right-left,bottom-top)==(258,192) and mine.IsWindowEnabled(p.HANDLE(h))
                    and pid_of(h)==pid and not hd.text(h)):
                panels.append(h)
        return panels[0] if len(panels)==1 else None

    def op_ally_ready(s): return bool(s.ally_panel())

    def op_ally_moves(s):
        """Read the visible cards in the owned partner panel."""
        panel=s.ally_panel()
        if not panel:
            return None
        x,y,_,_=rect(panel)
        owner=pid_of(panel)
        labels=[]
        for child in p.all_windows(panel,False):
            if not mine.IsWindowVisible(p.HANDLE(child)) or pid_of(child)!=owner:
                continue
            left,top,_,_=rect(child)
            if 0<=left-x<258 and 0<=top-y<192:
                value=hd.text(child)
                if value:
                    labels.append((left-x,top-y,value[:150]))
        pixels=None
        surface=p.get_dc(None)
        if surface:
            dc=p.new_dc(surface)
            p.release_dc(None,surface)
            if dc:
                bitmap=None
                previous=None
                try:
                    info=p.Dib()
                    info.size=40
                    info.width,info.height,info.planes,info.bits=258,-192,1,32
                    data=p.PTR()
                    bitmap=p.new_dib(dc,C.byref(info),0,C.byref(data),None,0)
                    if bitmap and data:
                        previous=p.select(dc,bitmap)
                        if p.draw(panel,dc,2):
                            pixels=C.string_at(data,258*192*4)
                finally:
                    if previous:p.select(dc,previous)
                    if bitmap:p.del_obj(bitmap)
                    p.del_dc(dc)
        return labels,pixels

    def op_ally_click(s, slot):
        """Press one of the partner's four move buttons (0-3, left to right, top to bottom) with posted messages only."""
        if type(slot) is not int or not 0<=slot<4:
            raise ValueError("Outside the verified partner move slots.")
        s.gentle(); h = s.ally_panel()
        if not h: raise RuntimeError("The partner's move panel isn't open")
        x,y=65+128*(slot%2),95+64*(slot//2)
        return s.watched(lambda:s.canvas_input(h,x,y,hold=.03))

    def op_ally_shot(s, path):
        h = s.ally_panel()
        if not h: return False
        s.op_shot(path, h); return True


    def focus_control(s):
        g = s.game(); tid = mine.GetWindowThreadProcessId(p.HANDLE(g), None)
        i = GUI(); i.cb = C.sizeof(i); mine.GetGUIThreadInfo(tid, C.byref(i))
        own = {g, *[h for h, _ in s.desk.kids(g)]}
        return i.focus if i.focus in own else None

    def map_control(s):
        # Revalidate the live map geometry and owner for every keystroke.
        # Enumerating child *text* can block on unrelated chat or move UI.
        game=s.game()
        owner=pid_of(game)
        name=C.create_unicode_buffer(64)
        for h in p.all_windows(game,False):
            if not mine.IsWindowVisible(p.HANDLE(h)) or pid_of(h)!=owner:
                continue
            if not p.win_class(h,name,len(name)) or name.value!="Static":
                continue
            x,y,right,bottom=rect(h)
            if (right-x,bottom-y)==(960,448):
                return h

    def op_focus(s):
        # Focus is owned by the user. We can only address an existing game.
        return bool(s.game())

    def op_move(s, key, seconds):
        s.gentle()
        if not s.attached and (HERE / "mouse-trouble").exists(): raise RuntimeError("Stopped: Pokemon Z got in the way of the person's own game")
        if key not in VK or not 0 < seconds <= 5: raise ValueError("Unsupported key or hold time")
        h = s.map_control()
        if not h:
            raise ManualIntervention("the game's map was not found")
        down = 1 | SCAN[key] << 16 | 1 << 24
        up = down | 1 << 30 | 1 << 31
        s.post(h, 0x100, VK[key], down)
        try:
            end = time.monotonic() + seconds; again = time.monotonic() + .5
            while (now := time.monotonic()) < end:
                if s.attached:
                    s.check_manual_input()
                if now >= again: s.post(h, 0x100, VK[key], down | 1 << 30); again = now + .04   # a held key repeats
                time.sleep(min(.02, end - now))
        finally: s.release(h, 0x101, VK[key], up - (1 << 32))

    def op_move_tiles(s,key,count):
        if key not in VK or not 1<=count<=5:
            raise ValueError("Movement batches must contain one to five tiles.")
        # A key pressed after the arena opens spends one of the three steps of our first turn.
        s.walking=True
        try:
            for index in range(count):
                if index:
                    time.sleep(.075)
                s.op_move(key,.13)
        except Held as stop:
            if str(stop)!="a fight has started":
                raise
        finally:
            s.walking=False
        return True

    def op_press_dialog(s, button):
        """Press a button in an open game dialog."""
        s.gentle()
        try: main = s.game()
        except RuntimeError: main = None
        mypid = pid_of(main) if main else None
        for c, k in s.desk.kids(main) if main else ():   # the healer's questions are part of the game window
            if k["visible"] and k["class"].lower() == "button" and hd.text(c).strip().lower() == button.lower():
                s.post(c, 0xF5, 0, 0); return True
        for h, w in s.desk.top():
            if s.attached and w["pid"] != mypid: continue
            if not w["visible"] or h == main or not image_of(w["pid"]).lower().endswith("dreamseeker.exe"): continue
            for c, k in s.desk.kids(h):
                if k["visible"] and k["class"].lower() == "button" and hd.text(c).replace("&", "").strip().lower() == button.lower():
                    s.post(c, 0xF5, 0, 0); return True
        return False

    def op_close_popups(s):
        """Close the game's untitled news popups (400x400)."""
        n = 0
        for d in s.dialogs():
            r = d["rect"]
            if d["text"] == "" and not d["buttons"] and 380 <= r[2] - r[0] <= 430 and 380 <= r[3] - r[1] <= 460:
                s.post(d["h"], 0x10, 0, 0); n += 1
        return n

    def op_labels(s, hud_only=False):
        g = s.game(); o = W.POINT(0, 0); mine.ClientToScreen(p.HANDLE(g), C.byref(o)); gx, gy = o.x, o.y   # a window of its own has a frame
        out = []
        for c in p.all_windows(g, False):   # only what is shown, and each text once
            if not mine.IsWindowVisible(p.HANDLE(c)):
                continue
            r=rect(c); x,y=r[0]-gx,r[1]-gy
            if hud_only and not (
                x<40 and 370<=y<=400 or 845<=x<=880 and 58<=y<=72 or
                590<=x<=655 and 468<=y<=600 or 240<=x<=430 and 370<=y<=400 or
                0<=x<32 and 445<=y<=590 or 687<=x<=948 and 455<=y<=574 or
                365<=x<=590 and 467<=y<=575
            ):
                continue
            if label:=hd.text(c):
                out.append((x,y,label))
        return out

    def op_field_markers(s):
        # Read only world-space labels. Chat and the party HUD cannot identify
        # a wild unit. No label text leaves this process.
        import re
        sides={"wild":"hostile","hostile":"hostile","ally":"friendly","partner":"friendly",
               "party":"friendly","player":"neutral","npc":"neutral","trainer":"neutral"}
        cues=[]
        for x,y,text in s.op_labels():
            if 45<x<830 and 28<y<365 and len(text)<100 and "\n" not in text:
                match=re.match(r"^\s*(wild|hostile|ally|partner|party|player|npc|trainer)\b",text,re.I)
                if match:cues.append((x,y,sides[match[1].lower()]))
        return cues

    def op_capture(s):
        return s._checked_capture(True)

    def op_observe(s):
        pixels,labels=s.op_capture()
        return labels,pixels,bool(mine.IsWindowEnabled(p.HANDLE(s.game())))

    def op_evolution(s):
        """Report the Evolution box to a trainer that is allowed to answer it."""
        for dialog in s.dialogs():
            if os.environ.get("PZ_EVOLVE")=="0" and dialog["text"]=="Evolution" and dialog["cls"]=="#32770":
                raise GameUnavailable(EVOLUTION_WAITS)
            if dialog["text"]=="Evolution" and "Yes" in dialog["buttons"] and any(
                    words in label.casefold() for label in dialog["labels"]
                    for words in ("your body feels funny","do you wish for it to continue")):
                return "Your Pokemon can evolve.",["Yes"]
        return None

    def op_settle_evolution(s):
        """The game keeps a won fight open, clock at zero, until its separate Evolution box is answered.

        Returns "answered", "waiting" when the person has to choose, or None. Only a trainer has PZ_EVOLVE: 1 is
        the person's own setting to evolve, 0 leaves the box to them. Observers never touch it.
        """
        allowed=os.environ.get("PZ_EVOLVE")
        now=time.monotonic()
        if allowed not in ("0","1") or now<s.evolution_due:
            return None
        s.evolution_due=now+1
        for dialog in s.dialogs():
            if dialog["text"]!="Evolution" or dialog["cls"]!="#32770":
                continue
            seen=dialog["labels"],dialog["buttons"]
            if seen!=s.evolution_seen:
                s.evolution_seen=seen
                print("Evolution box:",ascii(dialog["labels"]),"buttons:",ascii(dialog["buttons"]),flush=True)
            if allowed!="1":
                s.evolution_due=now
                return "waiting"
            yes=[c for c,k in s.desk.kids(dialog["h"]) if k["visible"] and k["class"].lower()=="button"
                 and hd.text(c).replace("&","").strip()=="Yes"]
            if len(yes)!=1:
                return "waiting"
            s.post(yes[0],0xF5,0,0)
            s.evolution_due=now+3
            return "answered"
        return None

    # ---- the Skills window: read the moves a Pokemon knows, or put one of them on the move bar
    skills_busy = False

    def skills_window(s):
        """(window, list control, close button) of this game's open Skills window, or None."""
        pid=pid_of(s.game())
        for h,meta in s.desk.top():
            if meta["pid"]!=pid or not meta["visible"] or meta["class"]!="#32770" or hd.text(h)!="Skills":
                continue
            kids=[(c,k) for c,k in s.desk.kids(h) if k["visible"]]
            rows=[c for c,k in kids if k["class"]=="MFCGridCtrl"]
            close=[c for c,k in kids if k["class"].lower()=="button"]
            if len(rows)==1:
                return h,rows[0],close[0] if close else None
        return None

    def skills_rows(s, act=None):
        """Select every move in turn and collect what the window says about it. act(grid, y) runs on the row it accepts."""
        if not (os.environ.get("TABZ_SANDBOX") and off_input_desktop()):
            raise RuntimeError("The Skills window is only used while the game has a desktop of its own.")
        s.gentle()
        s.skills_busy=True
        found=s.skills_window()
        try:
            for _ in range(2):                          # soon after it was closed, the first click can go unheard
                if found:
                    break
                s.op_click(701,591)
                deadline=time.monotonic()+2
                while time.monotonic()<deadline and not (found:=s.skills_window()):
                    time.sleep(.15)
            if not found:
                raise RuntimeError("The Skills window did not open.")
            time.sleep(.6)
            window,grid,_=found
            s.post(grid,0x115,6,0)                      # the list keeps its place from last time: start at the top
            for _ in range(40):
                s.post(grid,0x115,0,0); time.sleep(.01)
            time.sleep(.25)
            rows=[]; same=0; until=time.monotonic()+20       # callers wait 30 seconds for an answer
            for n in range(40):
                if time.monotonic()>until:
                    break
                y=14+19*min(n,6)
                if n>6:
                    s.post(grid,0x115,1,0); time.sleep(.25)
                spot=(y<<16)|40
                # A click can go unheard. The texts then stay those of the row before, and this move was skipped: Giga Drain on
                # 2026-12-23 at 19:11, Mega Drain at 19:42. So the same row is clicked again before the list counts as ended.
                for attempt in range(1 if same else 3):
                    s.post(grid,0x200,0,spot); time.sleep(.05)
                    s.post(grid,0x201,1,spot); time.sleep(.05)
                    s.release(grid,0x202,0,spot); time.sleep(.35)
                    texts=[text for c,k in s.desk.kids(window) if k["visible"] and k["class"].lower()=="static"
                           and (text:=hd.text(c).strip())]
                    if texts and not (rows and texts==rows[-1]):
                        break
                if act is not None and texts and act(texts,grid,y):
                    return rows
                if rows and texts==rows[-1]:
                    same+=1
                    if same>=2:               # the end of the list repeats its last row
                        break
                    continue
                same=0
                if texts:
                    rows.append(texts)
            return rows
        finally:
            try:
                if (found:=s.skills_window()) and found[2]:
                    s.post(found[2],0xF5,0,0)
            finally:
                s.skills_busy=False

    def op_skills(s):
        return s.skills_rows()

    def drag_holder(s, control):
        """The game's own window that holds the mouse for this control's thread, or None."""
        info=GUI(); info.cb=C.sizeof(info)
        thread=mine.GetWindowThreadProcessId(p.HANDLE(control),None)
        if not mine.GetGUIThreadInfo(thread,C.byref(info)) or not info.capture:
            return None
        return info.capture if s.owned_target(info.capture) else None

    def op_equip_move(s, name, slot):
        """Drag one known move from the Skills list onto a slot of the move bar, by messages to the game's own controls."""
        game=s.game()
        corner=rect(game)
        x,y=((750,481),(875,481),(750,545),(875,545))[slot-1]
        end=(corner[0]+x,corner[1]+y)
        child_at=p.decl(mine,"ChildWindowFromPointEx",p.HANDLE,p.HANDLE,W.POINT,W.UINT)
        bar=game
        for _ in range(12):
            pt=W.POINT(*end); mine.ScreenToClient(p.HANDLE(bar),C.byref(pt))
            child=child_at(p.HANDLE(bar),pt,3)
            if not child or child==bar:
                break
            bar=child
        if pid_of(bar)!=pid_of(game):
            raise RuntimeError("The move bar changed ownership.")
        def at(target,point):
            pt=W.POINT(int(point[0]),int(point[1])); mine.ScreenToClient(p.HANDLE(target),C.byref(pt))
            return ((pt.y&0xffff)<<16)|(pt.x&0xffff)
        moved=[]; seen=[]
        plain=lambda text:re.sub(r"[^a-z0-9]","",text.casefold())      # the list may write StunSpore
        def drag(texts,grid,row):
            seen.append(texts[0])
            if plain(texts[0])!=plain(name):
                return False
            moved.append(True)
            origin=rect(grid); begin=(origin[0]+40,origin[1]+row)
            s.post(grid,0x200,0,at(grid,begin)); time.sleep(.1)
            if not s.post(grid,0x201,1,at(grid,begin)):
                return True
            try:
                time.sleep(.2)
                for d in (3,7,12):
                    held=s.drag_holder(grid) or grid
                    s.post(held,0x200,1,at(held,(begin[0]+d,begin[1]+d))); time.sleep(.08)
                held=s.drag_holder(grid) or grid
                for i in range(1,17):
                    point=(begin[0]+(end[0]-begin[0])*i/16,begin[1]+(end[1]-begin[1])*i/16)
                    s.post(held,0x200,1,at(held,point))
                    if i>12:
                        s.post(bar,0x200,1,at(bar,point))
                    time.sleep(.05)
                time.sleep(.3)
                s.release(bar,0x202,0,at(bar,end))
                time.sleep(1)
            finally:
                # The list keeps the mouse after the drop. Let go, then end its capture.
                if held:=s.drag_holder(grid):
                    s.release(held,0x202,0,at(held,begin)); time.sleep(.2)
                if held:=s.drag_holder(grid):
                    s.release(held,0x1F,0,0); time.sleep(.3)
            return True
        for _ in range(2):                    # a row can be passed over while the list is still filling
            if not moved:
                s.skills_rows(drag)
        if not moved:
            raise RuntimeError(f"{name} is not in the Skills list. Read: {', '.join(dict.fromkeys(seen)) or 'nothing'}")
        return True

    def note_popup(s, dialog, size, pressed):
        """Keep the text, buttons and picture of a window this client does not know, once, in the run's own folder."""
        folder=os.environ.get("PZ_RUN_DIRECTORY")
        key=hashlib.sha256(repr((dialog["text"],size,dialog["labels"],dialog["buttons"])).encode()).hexdigest()[:12]
        if not folder or key in s.popups_noted or len(s.popups_noted)>=40:
            return
        s.popups_noted=s.popups_noted|{key}
        print("Unknown window:",ascii(dialog["text"]),size,ascii(dialog["buttons"]),"pressed:",ascii(pressed),flush=True)
        try:
            place=Path(folder)/"popups"
            place.mkdir(parents=True,exist_ok=True)
            (place/f"{key}.json").write_text(json.dumps(dict(at=time.time(),title=dialog["text"],size=size,
                labels=dialog["labels"],buttons=dialog["buttons"],pressed=pressed),indent=1),encoding="utf8")
            s.desk.shot(dialog["h"],str(place/f"{key}.png"))
        except Exception as error:
            print("Unknown window not saved:",type(error).__name__,flush=True)

    def settle_popups(s):
        """Answer, close or report any other window of the game. Returns a message when only the person can answer.

        Only a trainer does this (PZ_EVOLVE is set for it). A window this client opens itself is gone within seconds.
        """
        now=time.monotonic()
        if os.environ.get("PZ_EVOLVE") not in ("0","1") or now<s.popups_due or s.skills_busy:
            return None
        s.popups_due=now+(1 if s.zero else 3)
        seen=s.popups_open or {}
        s.popups_open={}
        message=None
        for dialog in s.dialogs():
            if dialog["cls"]!="#32770" or dialog["text"]=="Evolution":
                continue
            r=dialog["rect"]; size=(r[2]-r[0],r[3]-r[1]); h=dialog["h"]
            since=s.popups_open[h]=seen.get(h,now)
            kids=[(c,k) for c,k in s.desk.kids(h) if k["visible"]]
            buttons=[b.strip() for b in dialog["buttons"] if b.strip()]
            asks=(dialog["text"] and any(label.strip() for label in dialog["labels"]) and 1<=len(buttons)<=3
                  and all(k["class"].lower() in ("button","static") for _,k in kids))
            if asks:
                pressed=popup_answer(" ".join([dialog["text"],*dialog["labels"]]),buttons)
                s.note_popup(dialog,size,pressed)
                press=[c for c,k in kids if k["class"].lower()=="button" and hd.text(c).replace("&","").strip()==pressed]
                if len(press)==1:
                    s.post(press[0],0xF5,0,0)
                else:
                    message="The game is asking: "+" ".join(" ".join(dialog["labels"]).split())[:200]+" Answer it in the game, then resume."
            elif now-since>=15 and dialog["text"]=="Skills":
                # Left open, it keeps the trainer from starting.
                close=[c for c,k in kids if k["class"].lower()=="button"]
                if close:
                    s.post(close[0],0xF5,0,0)
            elif now-since>=5 and not dialog["text"] and not buttons and 380<=size[0]<=430 and 380<=size[1]<=460:
                s.post(h,0x10,0,0)            # the update log
            elif now-since>=3 and not any(abs(size[0]-a)<=20 and abs(size[1]-b)<=40 for a,b in KNOWN_WINDOWS):
                s.note_popup(dialog,size,None)
        return message

    @staticmethod
    def quest_children(parent,owner):
        # Desk.kids describes every child, including synchronous text reads
        # from chat, party and move controls. Journal polling only needs live
        # geometry, class and ownership until a particular label is identified.
        name=C.create_unicode_buffer(256)
        for child in p.all_windows(parent,False):
            if (not mine.IsWindowVisible(p.HANDLE(child)) or pid_of(child)!=owner
                    or not p.win_class(child,name,len(name))):
                continue
            yield child,{"visible":True,"pid":owner,"rect":rect(child),"class":name.value}

    def quest_panel(s):
        game = s.game()
        pid = pid_of(game)
        # The journal can be a native popup or a child embedded in this tab.
        for h, window in chain.from_iterable(scan() for scan in (s.desk.top, lambda:s.quest_children(game,pid))):
            if h==game or not window["visible"] or window["pid"] != pid:
                continue
            size=W.RECT()
            if not p.client_rect(h,C.byref(size)) or not (275<=size.right<=320 and 145<=size.bottom<=200):
                continue
            controls = list(s.quest_children(h,pid))
            if any(meta["visible"] and meta["class"].lower() in ("button","static")
                   and hd.text(child).strip()=="Completed Quest" for child,meta in controls):
                return h, controls
        return None

    def op_quest_journal(s, completed=False):
        """Read only this game's verified journal, and always close our panel."""
        s.gentle()
        panel = s.quest_panel()
        for _ in range(2):
            if panel is not None:
                break
            s.op_click(829,591)
            deadline = time.monotonic()+1.25
            while time.monotonic() < deadline and (panel := s.quest_panel()) is None:
                time.sleep(.06)
        if panel is None:
            return None
        h, controls = panel
        pid = pid_of(h)
        control_id = p.decl(mine,"GetDlgCtrlID",C.c_int,p.HANDLE)
        result = C.c_size_t()
        read = mine.SendMessageTimeoutW
        read.argtypes = [p.HANDLE, W.UINT, C.c_size_t, C.c_void_p, W.UINT, W.UINT, C.POINTER(C.c_size_t)]
        read.restype = C.c_size_t

        def read_page():
            seen = []
            for child, meta in s.quest_children(h,pid):
                if meta["visible"] and meta["class"].upper().startswith("RICHEDIT"):
                    if not read(p.HANDLE(child),0x000E,0,None,2,180,C.byref(result)):
                        continue
                    count=min(result.value,4000)
                    if not count:
                        seen.append("")
                        continue
                    size=2*count+2
                    buffer=C.create_unicode_buffer(size+1)
                    if read(p.HANDLE(child),0x000D,size,C.cast(buffer,C.c_void_p),2,180,C.byref(result)):
                        seen.append(buffer.value[:count].strip())
            return seen

        def press(child, meta):
            if meta["class"].lower()=="button":
                s.post(child,0xF5,0,0)
                return
            x0,y0,x1,y1=meta["rect"]
            l=((y1-y0)//2 << 16) | ((x1-x0)//2)
            s.post(child,0x201,1,l)
            s.release(child,0x202,0,l)

        try:
            gx,gy = rect(h)[:2]
            tabs = [(child,hd.text(child).strip(),meta["rect"][1]-gy,meta) for child,meta in controls
                    if meta["visible"] and meta["class"].lower() in ("button","static")
                    and 4<=meta["rect"][0]-gx<=103]
            if completed:
                choices = [(c,n,meta) for c,n,_,meta in tabs if n=="Completed Quest"]
            else:
                choices = [(c,n,meta) for c,n,y,meta in sorted(tabs,key=lambda item:item[2])
                           if (53<=y<=124 or control_id(p.HANDLE(c)) in QUEST_SLOT_IDS)
                           and n and n not in ("Active Quests","Completed Quest")]
            if not choices:
                verified=(any(name=="Active Quests" for _,name,_,_ in tabs) or
                          QUEST_SLOT_IDS <= {control_id(p.HANDLE(c)) for c,_,_,_ in tabs})
                return [] if not completed and verified else None
            pages = []
            for child, title, meta in choices:
                s.gentle()
                press(child,meta)
                deadline = time.monotonic()+1.15
                current = previous = None
                while time.monotonic() < deadline:
                    if s.attached:
                        s.check_manual_input()
                    time.sleep(.06)
                    values = read_page()
                    if not values:
                        continue
                    current = values
                    if current == previous and (
                        (completed and any("Completed Quests" in v for v in values)) or
                        (not completed and (not title or any(title in v for v in values)))
                    ):
                        break
                    previous = current
                if not current:
                    return None
                if completed and not any("Completed Quests" in v for v in current):
                    return None
                if not completed and title and not any(title in v for v in current):
                    return None
                for value in current:
                    if value and value not in pages:
                        pages.append(value)
            return pages
        finally:
            if mine.IsWindow(p.HANDLE(h)) and pid_of(h)==pid:
                # Our own window is closed even when we were just told to stop. On 2026-12-24 at 11:17:50 it stayed over the
                # game after a pause, and no runner started for four minutes. Posting to it moves neither pointer nor focus.
                stop=None
                if s.attached:
                    try:
                        s.check_manual_input()
                    except (ManualIntervention,GameUnavailable) as told:
                        stop=told
                close = next(((c,meta) for c,meta in controls if meta["visible"] and
                              meta["class"].lower()=="button" and control_id(p.HANDLE(c))==QUEST_CLOSE_ID), None)
                if close is None:
                    gx,gy = rect(h)[:2]
                    close = next(((c,meta) for c,meta in controls if meta["class"].lower() in ("button","static")
                                  and meta["visible"] and meta["rect"][1]-gy<30
                                  and meta["rect"][0]-gx>250), None)
                if stop is not None:
                    button=close and close[1]["class"].lower()=="button"
                    s.release(*((close[0],0xF5) if button else (h,0x0010)),0,0)
                    raise stop
                if close: press(*close)
                else: s.post(h,0x0010,0,0)
                deadline=time.monotonic()+.4
                while mine.IsWindowVisible(p.HANDLE(h)) and time.monotonic()<deadline:
                    time.sleep(.035)

    def op_controls(s):
        g = s.game(); gx, gy = rect(g)[:2]
        return [(hex(c), k["class"], k["rect"][0] - gx, k["rect"][1] - gy, k["rect"][2] - k["rect"][0], k["rect"][3] - k["rect"][1], hd.text(c)[:60], k["visible"]) for c, k in s.desk.kids(g)]

    def op_dump(s):
        out = []
        for h, w in s.desk.top():
            kids = [(hex(c), k["class"], hd.text(c)[:80], k["rect"], k["visible"], image_of(k["pid"])[-16:]) for c, k in s.desk.kids(h)]
            if w["visible"] or "dreams" in image_of(w["pid"]): out.append((hex(h), w["class"], hd.text(h)[:80], w["rect"], w["visible"], image_of(w["pid"])[-16:], kids))
        return out

    def op_form(s): return s.form()
    def op_game(s): return s.game()

    def op_restart(s):
        try: s.form(); return False
        except RuntimeError: s.g = None; s.start(); return True

    def op_fight_first(s, client):
        """While a fight runs, the client, this helper and the game go before other programs."""
        s.first.stop()
        if not client:
            return ()
        pids = client, os.getpid(), pid_of(s.game())
        s.first.start(*pids)
        return pids

    def serve(s, conn):
        fighting = False
        p.need(p.desk_set(s.desk.h), "SetThreadDesktop")
        try:
            while True:
                name, args = conn.recv()
                if name == "fight_first":
                    fighting = bool(args[0])
                try:
                    if name in MANUAL_ACTIONS and s.attached:
                        if s.dashboard.blocked(name):
                            conn.send((True, False))
                            continue
                        # Manual actions pre-empt automation; do not queue behind its host lock.
                        with s.relay_priority.manual():
                            s.input_source.manual = True
                            try:
                                out = False if s.dashboard.blocked(name) else getattr(s, "op_" + name)(*args)
                            finally:
                                s.input_source.manual = False
                    else:
                        with s.lock:
                            if name in MANUAL_ACTIONS:
                                raise ValueError("Manual relay requires an attached game.")
                            operation = getattr(s, "op_" + name)
                            if s.attached and name in OBSERVATIONS:
                                s.input_priority.observe()
                                out = s.relay_priority.observation(lambda: operation(*args))
                            else:
                                out = operation(*args)
                    conn.send((True, out))
                except ManualIntervention as stop:
                    conn.send((False, receipt(stop)))
                except Exception as e: conn.send((False, f"{e}"))
        except (EOFError, OSError): pass
        finally:
            if fighting:
                s.first.stop()                 # the client stopped in the middle of a fight
            local=getattr(s,"capture_local",None)
            if local is not None and hasattr(local,"surface"):
                dc,_,bmp,old=local.surface
                p.select(dc,old); p.del_obj(bmp); p.del_dc(dc)


def on_hidden_desk():
    """With PZ_HIDDEN, this thread joins the hidden desktop the game is on: from here its windows don't exist otherwise."""
    if os.environ.get("PZ_HIDDEN"):
        h = p.desk_new("PZTabsPlay", None, None, 0, 0x000F00FF, None)
        if h: p.desk_set(h)


def main():
    if os.environ.get("PZ_DASH_STOP") or os.environ.get("TABZ_SANDBOX"):
        sys.path.insert(0,str(HERE.parents[4]/"ui"))
        from isolation import verify
        verify()
    on_hidden_desk()
    a = argparse.ArgumentParser(); a.add_argument("--exe"); a.add_argument("--data"); a.add_argument("--attach", type=int, nargs=2, metavar=("FORM", "GAME"))
    a = a.parse_args()
    key = os.urandom(16); pipe = rf"\\.\pipe\pz-tabs-{os.getpid()}"
    host = Host(a.exe, a.data, a.attach)
    host.protect_actions = bool(a.attach)
    if a.attach:                               # left over if client and helper were both cut off in a fight
        fight_priority.change(pid_of(a.attach[1]), fight_priority.ABOVE, fight_priority.NORMAL)
    host.auto_reconnect = bool(a.attach and not os.environ.get('PZ_DASH_STOP'))
    listener = Listener(pipe, "AF_PIPE", authkey=key)
    pending=INFO.with_suffix(".pending")
    pending.write_text(json.dumps(dict(pid=os.getpid(), pipe=pipe, key=key.hex(), observe=True, move_tiles=True, ally_moves=True)))
    pending.replace(INFO)
    stop = threading.Event()
    def accept():
        while True:
            try: c = listener.accept()
            except Exception: time.sleep(.1); continue
            threading.Thread(target=lambda c=c: (on_hidden_desk(), host.serve(c)), daemon=True).start()
    threading.Thread(target=lambda: (on_hidden_desk(), accept()), daemon=True).start()
    host.op_quit = lambda: (stop.set(), True)[1]
    if a.attach:
        while not stop.wait(1) and mine.IsWindow(p.HANDLE(a.attach[1])): pass
        INFO.unlink(missing_ok=True); return
    stop.wait()
    # Let the app close its game and put the PC's BYOND settings back before the desktop goes away.
    try:
        host.op_press_app("Stop"); time.sleep(4); p.post(host.form(), 0x10, 0, 0); time.sleep(3)
    except Exception: pass
    INFO.unlink(missing_ok=True); host.desk.close()


if __name__ == "__main__": main()
