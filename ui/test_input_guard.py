"""Run only through the verified Windows input sandbox. No physical input."""
import ctypes as C
from ctypes import wintypes as W
import os
from pathlib import Path
import struct
import sys
import tempfile
import threading
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(next(Path(__file__).resolve().parents[1].glob(
    "review/*/*/bot/level-run"))))
import input_guard as guard
import tabs_host as host
from tabs_host import p


class InputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import isolation
        isolation.verify()
        cls.desktop=isolation.getdesk(isolation.threadid())
        create = p.decl(p.user, "CreateWindowExW", W.HWND, W.DWORD, W.LPCWSTR, W.LPCWSTR, W.DWORD,
                        C.c_int, C.c_int, C.c_int, C.c_int, W.HWND, W.HMENU, W.HINSTANCE, C.c_void_p)
        def window(parent, style):
            return p.need(create(0, "Static", "Test", style, 0, 0, 960, 608,
                                 parent, None, None, None), "CreateWindowExW")
        cls.form = window(None, 0x90000000)
        cls.game = window(cls.form, 0x50000000)
        cls.board = window(cls.game, 0x50000000)
        cls.toolbar = window(cls.form, 0x50000000)
        cls.other = window(None, 0x90000000)

    @classmethod
    def tearDownClass(cls):
        destroy = p.decl(p.user, "DestroyWindow", W.BOOL, W.HWND)
        for window in (cls.other, cls.form):
            p.need(destroy(window), "DestroyWindow")


    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.stop = Path(self.temp.name) / "stop"
        self.takeover = threading.Event()
        self.guard = guard.InputGuard(self.form, self.game, self.takeover.set)
        self.addCleanup(self.guard.close)
        self.enterContext(patch.dict(os.environ, PZ_DASH_STOP=str(self.stop), PZ_INPUT_GUARD=self.guard.name))
        self.host = host.Host(None, None, (self.form, self.game))
        self.dashboard = self.host.dashboard
        self.addCleanup(self.dashboard.shared.close)

    def test_independent_locks_and_relay(self):
        for mouse, keyboard in [(True, False), (False, True), (True, True), (False, False)]:
            with self.subTest(mouse=mouse, keyboard=keyboard):
                self.guard.set_locked(mouse, keyboard)
                self.assertEqual(self.guard.accept(False),not mouse)
                self.assertEqual(self.guard.accept(True),not keyboard)
                for name in host.MANUAL_ACTIONS:
                    self.assertEqual(self.dashboard.blocked(name), keyboard if name == "manual_move" else mouse)

    def test_route_keys_stop_when_the_arena_opens(self):
        from PIL import Image
        with Image.open(Path(__file__).with_name("turn.png")) as image:
            fight = image.convert("RGBA").tobytes("raw", "BGRA")
        field = bytes(len(fight))
        self.host.protect_actions = True
        self.host.zero = False
        self.host.input_priority.observe()
        with patch.object(self.host, "map_control", return_value=self.board), \
                patch.object(self.host, "external_capture", return_value=False), \
                patch.object(self.host, "op_snap", side_effect=[field, fight, fight]), \
                patch.object(p, "post", return_value=True) as post:
            self.assertTrue(self.host.op_move_tiles("Down", 3))
        self.assertEqual([c.args[1] for c in post.call_args_list if c.args[1] == 0x100], [0x100])
        self.assertFalse(self.host.walking)

    def test_late_sign_of_life_sends_nothing_and_is_not_a_person(self):
        import struct, threading
        from control_priority import Held, refusal, receipt
        def beat(age):
            struct.pack_into("<I", self.guard._shared, 24, (guard._tick() - age) & 0xffffffff)
        beat(0)
        self.dashboard.check()
        beat(3000)
        timer = threading.Timer(.2, beat, (0,))
        timer.start()
        with self.assertRaises(Held) as late:
            self.dashboard.check()
        timer.join()
        self.assertEqual(type(refusal(receipt(late.exception))), Held)
        self.assertIsNone(refusal("The game is closed."))
        self.dashboard.check()
        # It never comes back, or the dashboard lets go while we wait: the client stops as before.
        beat(3000)
        with self.assertRaises(host.ManualIntervention) as gone:
            self.dashboard.check(patience=.1)
        self.assertNotIsInstance(gone.exception, Held)
        timer = threading.Timer(.1, self.guard._release)
        timer.start()
        with self.assertRaises(host.ManualIntervention) as gone:
            self.dashboard.check()
        timer.join()
        self.assertNotIsInstance(gone.exception, Held)

    def test_stop_rejects_both_devices(self):
        self.guard._release()
        self.guard.set_locked(False,False)
        self.assertFalse(self.guard.accept(True))
        self.assertFalse(self.guard.accept(False))

    def test_no_global_control_apis(self):
        root=Path(__file__).resolve().parent
        for file in ("input_guard.py","game_port.py","isolation.py","TabZ.cs","dashboard.py","session.py"):
            source=(root/file).read_text(encoding="utf8")
            for forbidden in ("SetWindowsHookEx","SwitchDesktop","SetForegroundWindow","SetCursorPos",
                              "SendInput","BlockInput","GetAsyncKeyState","AttachThreadInput","RegisterHotKey",
                              "keybd_event","mouse_event","SetParent("):
                self.assertNotIn(forbidden,source,file)

    def test_host_relay(self):
        class Relay:
            def __init__(self):
                self.commands = [("manual_click", (12, 15)), ("manual_move", ("Left",))]
                self.replies = []
            def recv(self):
                if not self.commands:
                    raise EOFError
                return self.commands.pop(0)
            def send(self, reply):
                self.replies.append(reply)
        for mouse, keyboard in ((True, False), (False, True)):
            conn = Relay()
            self.guard.set_locked(mouse, keyboard)
            with patch.object(p, "desk_set", return_value=True), \
                    patch.object(self.host, "op_manual_click", return_value=True) as click, \
                    patch.object(self.host, "op_manual_move", return_value=True) as move:
                self.host.serve(conn)
                self.assertEqual(conn.replies, [(True, not mouse), (True, not keyboard)])
                self.assertEqual(click.called, not mouse)
                self.assertEqual(move.called, not keyboard)

    def test_isolation_failure_blocks_open(self):
        import isolation
        import game_port
        with patch.object(isolation,"active_name",return_value=os.environ["TABZ_SANDBOX"]), \
                patch.object(game_port,"create") as create:
            with self.assertRaises(RuntimeError):
                game_port.Game("unreachable.exe")
            create.assert_not_called()
        with patch.dict(os.environ,TABZ_SANDBOX="Default"):
            with self.assertRaises(RuntimeError):self.guard.start()

    def test_wrong_job_fails_before_launch(self):
        import isolation,game_port
        with patch.object(isolation,"injob",return_value=True), patch.object(game_port,"create") as launch:
            with self.assertRaisesRegex(RuntimeError,"sandbox job"):
                game_port.Game("unreachable.exe")
            launch.assert_not_called()

    def test_background_post_preserves_capture_and_focus(self):
        self.host.input_priority.observe()
        with patch.object(p,"post",return_value=True) as post, \
             patch.object(self.host,"external_capture",return_value=True) as held, \
             patch.object(host.mine,"SetForegroundWindow") as focus:
            self.host.op_focus()
            with self.assertRaises(host.ManualIntervention):
                self.host.post(self.board,0x201,1,0)
            post.assert_not_called()
            held.return_value=False
            self.host.post(self.board,0x201,1,0)
            post.assert_called_once_with(self.board,0x201,1,0)
            focus.assert_not_called()

    def test_real_background_messages_stay_on_the_game_window(self):
        # These are two real, isolated test windows on a non-input desktop.
        # No physical key or mouse event is synthesized.
        focus=p.decl(p.user,"SetFocus",W.HWND,W.HWND)
        current=p.decl(p.user,"GetFocus",W.HWND)
        peek=p.decl(p.user,"PeekMessageW",W.BOOL,C.POINTER(W.MSG),W.HWND,W.UINT,W.UINT,W.UINT)
        focus(self.other)
        self.assertEqual(current(),self.other)
        self.host.input_priority.observe()
        with patch.object(self.host,"external_capture",return_value=False):
            for code in (0x100,0x101,0x201,0x202)*250:
                self.assertTrue(self.host.post(self.board,code,0,0))
                message=W.MSG()
                self.assertTrue(peek(C.byref(message),self.board,code,code,1))
                self.assertEqual(message.hWnd,self.board)
                self.assertFalse(peek(C.byref(message),self.other,code,code,1))
                self.assertEqual(current(),self.other)

    def test_external_capture_is_checked_even_when_the_game_is_visible(self):
        def held(tid,info):
            info._obj.capture=self.other
            return True
        with patch.dict(os.environ,TABZ_SANDBOX=""), patch.object(host.mine,"GetForegroundWindow",return_value=self.other), \
                patch.object(host.mine,"GetGUIThreadInfo",side_effect=held), \
                patch.object(host.p,"post") as send:
            self.assertTrue(self.host.external_capture())
            self.host.input_priority.observe()
            for code in (0x200,0x201,0x204,0xf5):
                with self.assertRaises(host.ManualIntervention):
                    self.host.post(self.board,code,0,0)
            send.assert_not_called()

    def test_unrelated_window_in_same_process_rejected(self):
        with patch.object(host.p,"post") as send:
            with self.assertRaises(host.ManualIntervention):
                self.host.post(self.other,0x100,0,0)
            self.assertFalse(self.host.release(self.other,0x101,0,0))
            send.assert_not_called()

    def test_recycled_handle_never_receives_down_or_release(self):
        with patch.object(host,"pid_of",return_value=self.host.original_pids[0]+1), \
                patch.object(host.p,"post") as send:
            with self.assertRaises(host.ManualIntervention):
                self.host.post(self.board,0x100,0,0)
            self.assertFalse(self.host.release(self.board,0x101,0,0))
            send.assert_not_called()

    def test_priority(self):
        self.guard.set_locked(True, False)
        self.host.input_priority.observe()
        self.assertFalse(self.guard.accept(False))
        self.host.check_manual_input()
        self.assertTrue(self.guard.accept(True))
        with self.assertRaises(host.ManualIntervention):
            self.host.check_manual_input()

    def test_guard_failure_or_wrong_game(self):
        with self.assertRaises(RuntimeError):
            host.DashboardInput((self.form, self.other), guard._tick)
        struct.pack_into("<I", self.guard._shared, 24, (guard._tick() - 5000) & 0xffffffff)
        with self.assertRaises(host.ManualIntervention):
            self.dashboard.check()
        self.assertFalse(self.dashboard.blocked("manual_click"))

    def test_key_released_when_stop_arrives_during_move(self):
        sent = []
        def post(handle, msg, *unused):
            sent.append(msg)
            self.stop.touch()
            return True
        with patch.object(p, "post", post), patch.object(self.host, "map_control", return_value=self.board), \
                patch.object(self.host, "focus_control", return_value=self.board):
            self.guard.set_locked(True, True)
            self.host.input_priority.observe()
            with self.assertRaises(host.ManualIntervention):
                self.host.op_move("Up", 2)
            with self.assertRaises(host.ManualIntervention):
                self.host.op_hover(5, 5)
            self.assertEqual(sent, [0x100, 0x101])

    def test_loss_of_isolation_revokes_guard(self):
        self.guard.set_locked(True,True)
        self.guard.start()
        self.assertTrue(self.guard._runner.is_alive())
        with patch.object(guard,"verify",side_effect=RuntimeError("closed")):
            self.assertTrue(self.takeover.wait(1))
        self.assertEqual(self.guard._mask,guard._STOP)
        self.assertFalse(self.guard.accept(False))


if __name__ == "__main__":
    unittest.main()
