"""Run with the supplied bot/python/python.exe. No real input is sent.

Use a fresh, non-input Win32 desktop for real hook installation. Invoke the
filters with synthetic events and replace the host's post function with a spy.
"""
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
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(next(Path(__file__).resolve().parents[1].glob(
    "review/*/*/bot/level-run"))))
import input_guard as guard
import tabs_host as host
from tabs_host import p


class InputTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        current = p.decl(p.user, "GetThreadDesktop", W.HANDLE, W.DWORD)
        cls.original = current(p.kern.GetCurrentThreadId())
        name = "TabZFixture_" + uuid.uuid4().hex
        cls.desktop = p.need(p.desk_new(name, None, None, 0, 0x000F00FF, None), "CreateDesktop")
        p.need(p.desk_set(cls.desktop), "SetThreadDesktop")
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
        close = p.decl(p.user, "CloseDesktop", W.BOOL, W.HANDLE)
        for window in (cls.other, cls.form):
            p.need(destroy(window), "DestroyWindow")
        p.need(p.desk_set(cls.original), "Restore desktop")
        p.need(close(cls.desktop), "CloseDesktop")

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
        self.front = self.enterContext(patch.object(guard, "_foreground", return_value=self.form))
        self.mouse = self.enterContext(patch.object(guard, "_at", return_value=self.board))
        self.enterContext(patch.object(guard, "_key_state", return_value=0))

    def key(self, vk=0x26, message=0x100):
        data = W.DWORD(vk)
        return self.guard._keyboard(message, C.addressof(data))

    def click(self, message=0x201):
        data = W.POINT(20, 10)
        return self.guard._mouse(message, C.addressof(data))

    def test_independent_locks_and_relay(self):
        for mouse, keyboard in [(True, False), (False, True), (True, True), (False, False)]:
            with self.subTest(mouse=mouse, keyboard=keyboard):
                self.guard.set_locked(mouse, keyboard)
                for message in (0x201, 0x202, 0x204, 0x205, 0x20A):
                    self.assertEqual(bool(self.click(message)), mouse)
                self.assertEqual(bool(self.key()), keyboard)
                self.assertEqual(bool(self.key(message=0x101)), keyboard)
                for name in host.MANUAL_ACTIONS:
                    self.assertEqual(self.dashboard.blocked(name), keyboard if name == "manual_move" else mouse)

    def test_other_apps_and_shortcuts(self):
        self.guard.set_locked(True, True)
        self.assertFalse(self.key(0x5B))
        self.assertFalse(self.key(0x09, 0x104))  # Alt+Tab
        self.assertFalse(self.click(0x200))  # pointer travel
        self.mouse.return_value = self.toolbar
        self.assertFalse(self.click())
        self.front.return_value = self.mouse.return_value = self.other
        self.assertFalse(self.click())
        self.assertFalse(self.key())
        self.assertIsNone(self.dashboard.state()[1])

    def test_toggle_during_key_repeat(self):
        self.guard.set_locked(False, True)
        self.assertTrue(self.key())
        self.guard.set_locked(False, False)
        self.assertFalse(self.key())
        self.assertFalse(self.key(message=0x101))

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

    def test_no_filters_when_background_or_unlocked(self):
        hooks={}
        callbacks=[(guard._KEYBOARD,13,None),(guard._MOUSE,14,None)]
        with patch.object(guard,"_install",side_effect=[1001,1002]) as install, \
                patch.object(guard,"_remove") as remove:
            self.guard._refresh_hooks(hooks,callbacks)
            install.assert_not_called()
            self.guard.set_locked(True,True)
            self.guard._refresh_hooks(hooks,callbacks)
            self.assertEqual(len(hooks),2)
            self.front.return_value=self.other
            self.guard._refresh_hooks(hooks,callbacks)
            self.assertFalse(hooks)
            self.assertEqual(remove.call_count,2)
            self.assertFalse(self.key())
            self.assertFalse(self.key(0x77))
            self.assertFalse(self.click())
            self.mouse.assert_not_called()
            self.assertFalse(self.takeover.is_set())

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
            for code in (0x100,0x101,0x201,0x202):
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
        with patch.object(host.mine,"GetForegroundWindow",return_value=self.other), \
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
        self.assertTrue(self.click())
        self.assertFalse(self.click(0x200))
        self.host.check_manual_input()
        self.assertFalse(self.key())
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

    def test_private_message_thread_and_f8(self):
        class PrivateGuard(guard.InputGuard):
            def _run(own):
                p.need(p.desk_set(self.desktop), "private guard desktop")
                super()._run()
        private = PrivateGuard(self.form, self.game, self.takeover.set)
        self.addCleanup(private.close)
        private.set_locked(True, True)
        private.start()
        self.assertTrue(private._runner.is_alive())
        f8 = W.DWORD(0x77)
        self.assertTrue(private._keyboard(0x100, C.addressof(f8)))
        self.assertTrue(self.takeover.wait(1))
        self.assertEqual(private._mask, guard._STOP)
        private.close()
        self.assertFalse(private._runner.is_alive())


if __name__ == "__main__":
    unittest.main()
