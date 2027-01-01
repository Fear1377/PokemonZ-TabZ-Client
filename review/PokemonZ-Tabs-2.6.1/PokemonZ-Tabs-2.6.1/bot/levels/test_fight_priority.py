"""A fight goes before other programs, and everything is put back afterwards."""
import os, subprocess, sys, threading, time, unittest
from pathlib import Path
from unittest.mock import patch
sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "level-run"))
import fight_priority as fp, tabs_host, tabs_io


def class_of(pid):
    kernel, handle = fp._handle(pid)
    try:
        return kernel.GetPriorityClass(handle)
    finally:
        kernel.CloseHandle(handle)


class Conn:
    def __init__(self, *asked): self.asked, self.sent = list(asked), []
    def send(self, answer): self.sent.append(answer)
    def recv(self):
        if not self.asked: raise EOFError
        return self.asked.pop(0)


class FightPriority(unittest.TestCase):
    def program(self, flags):
        child = subprocess.Popen([sys.executable, "-c", "input()"], stdin=subprocess.PIPE, creationflags=0x08000000 | flags)
        self.addCleanup(child.communicate, b"\n")
        return child.pid

    def test_only_a_normal_program_is_raised_and_put_back(self):
        usual, idle = self.program(fp.NORMAL), self.program(0x40)
        raised = fp.Raised()
        self.assertEqual(raised.up(usual, idle, None), 1)
        self.assertEqual((class_of(usual), class_of(idle)), (fp.ABOVE, 0x40))
        raised.down()
        self.assertEqual((class_of(usual), class_of(idle)), (fp.NORMAL, 0x40))

    def until(self, right):
        for _ in range(100):
            if right(): return True
            time.sleep(.02)

    def test_a_full_screen_game_that_comes_up_in_a_fight_gets_the_computer_back(self):
        pid, playing = self.program(fp.NORMAL), [True]
        guard = fp.Guard(lambda: playing[0], .01)
        self.addCleanup(guard.stop)
        guard.start(pid)
        time.sleep(.1)
        self.assertEqual(class_of(pid), fp.NORMAL)
        playing[0] = False
        self.assertTrue(self.until(lambda: class_of(pid) == fp.ABOVE))
        playing[0] = True
        self.assertTrue(self.until(lambda: class_of(pid) == fp.NORMAL))
        playing[0] = False
        self.assertTrue(self.until(lambda: class_of(pid) == fp.ABOVE))
        guard.stop()
        self.assertEqual(class_of(pid), fp.NORMAL)

    def test_a_look_that_fails_puts_everything_back(self):
        pid, looks = self.program(fp.NORMAL), [False]
        guard = fp.Guard(looks.pop, .05)
        with patch.object(threading, "excepthook", lambda *_: None):
            guard.start(pid)
            guard.thread.join(5)
        self.assertEqual(class_of(pid), fp.NORMAL)

    def test_which_window_counts_as_a_game(self):
        def user(kind, box, works=True):
            u = type("U", (), {})()
            def name(_, buffer, n): buffer.value = kind
            def rect(_, out): out[:] = box; return works
            def info(_, ref): ref._obj.all[:] = (0, 0, 2560, 1440); return 1
            u.GetClassNameW, u.GetWindowRect, u.GetMonitorInfoW = name, rect, info
            def monitor(*_): return 1
            u.MonitorFromWindow = monitor
            return u
        self.assertTrue(fp.fills_a_screen(1, user("UnrealWindow", (0, 0, 2560, 1440))))
        self.assertFalse(fp.fills_a_screen(1, user("Chrome_WidgetWin_1", (-8, -8, 2568, 1400))))
        self.assertFalse(fp.fills_a_screen(1, user("WorkerW", (0, 0, 2560, 1440))))
        self.assertTrue(fp.fills_a_screen(1, user("UnrealWindow", (0, 0, 0, 0), False)))

    def test_looking_at_the_visible_desktop_works_and_leaves_the_thread_where_it_was(self):
        import ctypes
        user = ctypes.WinDLL("user32")
        before = fp._desktop_of_this_thread(user)
        self.assertIn(fp.game_in_front(), (True, False))
        self.assertEqual(fp._desktop_of_this_thread(user), before)

    def test_a_fight_that_breaks_off_puts_everything_back_even_without_the_helper(self):
        game, said = self.program(fp.NORMAL), []
        def call(name, client):
            said.append(client)
            if client is None: raise RuntimeError("the helper is gone")
            fp.change(game, fp.NORMAL, fp.ABOVE)
            return (game,)
        def fight():
            self.assertEqual(class_of(game), fp.ABOVE)
            raise ValueError
        with patch.object(tabs_io, "_c", object()), patch.object(tabs_io, "call", call), self.assertRaises(ValueError):
            fp.first(fight)()
        self.assertEqual((said, class_of(game)), ([os.getpid(), None], fp.NORMAL))

    def test_an_older_helper_does_not_stop_the_fight(self):
        def call(*_): raise RuntimeError("no such action")
        with patch.object(tabs_io, "_c", object()), patch.object(tabs_io, "call", call):
            self.assertEqual(fp.first(lambda **k: k)(target="Remoraid"), {"target": "Remoraid"})

    def test_a_lost_client_puts_the_game_back(self):
        client, helper, game = (self.program(fp.NORMAL) for _ in range(3))
        host = object.__new__(tabs_host.Host)
        host.first, host.attached, host.lock = fp.Guard(lambda: False, .01), None, threading.Lock()
        host.desk = type("Desk", (), {"h": 0})
        host.game = lambda: 0
        seen = []
        host.op_look = lambda: seen.append(bool(self.until(lambda: {class_of(q) for q in (client, helper, game)} == {fp.ABOVE})))
        conn = Conn(("fight_first", (client,)), ("look", ()))
        with patch.object(tabs_host, "pid_of", lambda _: game), patch.object(tabs_host.p, "need"), \
                patch.object(tabs_host.p, "desk_set"), patch.object(tabs_host.os, "getpid", lambda: helper):
            host.serve(conn)
        self.assertEqual(conn.sent, [(True, (client, helper, game)), (True, None)])
        self.assertEqual((seen, {class_of(q) for q in (client, helper, game)}), ([True], {fp.NORMAL}))


if __name__ == "__main__":
    unittest.main()
