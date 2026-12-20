"""Regression tests for the private game reader and live dashboard actions."""
from pathlib import Path
import queue
import subprocess as sp
import sys
import threading
import unittest
from unittest.mock import MagicMock, patch

import dashboard
from isolation import verify


class LiveControl(unittest.TestCase):
    def test_reader_initializes_with_idle_input_pipe(self):
        verify()
        # A blocking stdin reader used to deadlock the first SciPy import.
        code = ("from isolation import verify;verify();"
                "import observe; from unittest.mock import patch;"
                "ctx=patch.object(observe, 'windows', return_value=[]);ctx.start();"
                "observe.watch(once=True,managed=True)")
        with sp.Popen([sys.executable, "-s", "-u", "-B", "-c", code], cwd=Path(__file__).parent,
                      creationflags=sp.CREATE_NO_WINDOW, stdin=sp.PIPE, stdout=sp.PIPE,
                      stderr=sp.DEVNULL) as child:
            lines=queue.Queue()
            def read():
                for data in child.stdout:
                    if b"initializing" not in data:
                        lines.put(data)
            worker=threading.Thread(target=read,daemon=True)
            worker.start()
            try:
                self.assertIn(b"Open a character",lines.get(timeout=26))
            finally:
                if child.poll() is None:child.terminate()
                child.wait(timeout=3)
                worker.join(1)

    def test_recording_recovers_after_reader_replacement(self):
        c=dashboard.Controller(1,MagicMock())
        c.reader,c.run,c.recorder=MagicMock(),MagicMock(),MagicMock()
        c.run.pair=(1,2)
        data=dict(area="Blue Nest Pass",pair=[1,2])
        with patch.object(dashboard.time,"monotonic",return_value=10):
            c.observe(data)
            c.observe(data)
            c.observe(dict(data,preview="frame"))
        c.reader.stdin.write.assert_called_once_with(b"record-on\n")
        c.recorder.add.assert_called_once_with(dict(data,preview="frame"))

    def test_incomplete_recording_is_reported(self):
        c=dashboard.Controller(1,MagicMock())
        c.recorder=MagicMock()
        c.recorder.finish.return_value=False
        c.recorder.path=Path("travel.mp4")
        c.finish_recording()
        self.assertIn("Incomplete recording",c.previous)

    def test_persistent_outage_requires_confirmed_second_action(self):
        c=dashboard.Controller(1,MagicMock())
        c.port=MagicMock()
        c.port.manual_reconnect.return_value="Reconnect requested."
        c.port.restart.return_value="Opening launcher."
        with patch.object(dashboard.time,"monotonic",return_value=10):
            c.command(dict(op="reconnect"))
        with patch.object(dashboard.time,"monotonic",return_value=32):
            c.observe(dict(disconnected=True,error="Map blank"))
            self.assertIn("Reconnect again",c.message)
            c.port.restart.assert_not_called()
            c.command(dict(op="reconnect"))
        c.port.manual_reconnect.assert_called_once()
        c.port.restart.assert_called_once()

    def test_successful_recovery_resets_fallback(self):
        c=dashboard.Controller(1,MagicMock())
        c.reconnect_failed=True
        c.observe(dict(area="Mellow Meadow",pair=[1,2]))
        self.assertFalse(c.reconnect_failed)

    def test_north_shore_does_not_inherit_the_level_plan(self):
        plan=["Walk through Blue Nest Pass",*dashboard.DEFAULTS[1:]]
        self.assertEqual(dashboard.arguments(*plan),["--mode","level","--one-fight","--area","north-shore"])
