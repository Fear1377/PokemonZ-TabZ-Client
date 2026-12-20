"""Browser bridge tests use synthetic frames only."""
import io
import unittest
from unittest.mock import Mock, patch, MagicMock
import dashboard



class Bridge(unittest.TestCase):
    def setUp(self):
        self.c=dashboard.Controller(5,Mock())
        self.c.reader=Mock(stdin=io.BytesIO())
        self.live=dict(area='Tiny Pueblo',pair=[1,2],processing=False)
        self.failure=dict(error='Map blank',pair=[1,2],reconnect='tab1')

    def active(self):
        self.c.observe(self.live)
        self.c.run=Mock(stopping=None,pair=(1,2))
        self.c.run.takeover.is_set.return_value=False
        return self.c.run

    def test_one_request_after_automatic_stop(self):
        session=self.active()
        self.c.observe(dict(self.failure,remaining=15))
        session.stop.assert_called_once()
        self.c.run=None
        self.c.observe(dict(self.failure,remaining=8))
        self.assertIn('8s',self.c.message)
        self.assertFalse(self.c.reader.stdin.getvalue())
        self.c.observe(self.failure)
        self.c.observe(self.failure)
        self.c.command(dict(op='reconnect'))
        self.assertEqual(self.c.reader.stdin.getvalue(),b'tab1\n')

    def test_reconnect_waits_for_tabz_in_front(self):
        self.active()
        self.c.observe(dict(self.failure,remaining=1))
        self.c.run=None
        for _ in range(3):
            self.c.observe(dict(self.failure,foreground=False))
            self.assertFalse(self.c.reader.stdin.getvalue())
            self.assertIn('Return to TabZ',self.c.message)
        self.c.observe(dict(self.failure,foreground=True))
        self.assertEqual(self.c.reader.stdin.getvalue(),b'tab1\n')

    def test_stop_cancels_and_releases(self):
        self.active()
        self.c.command(dict(op='locks',mouse=True,keys=False))
        self.c.run.guard.set_locked.assert_called_with(True,False)
        self.c.observe(dict(self.failure,remaining=15))
        self.c.run=None
        self.c.command(dict(op='stop'))
        self.c.observe(self.failure)
        self.assertFalse(self.c.reader.stdin.getvalue())
        self.assertFalse(self.c.mouse or self.c.keys)

    def test_only_live_playable_frames_allow_start(self):
        with patch.object(dashboard,'Session') as create:
            cmd=dict(op='start',values=dashboard.DEFAULTS)
            self.c.command(cmd)
            self.c.observe(dict(self.live,processing=True))
            self.c.command(cmd)
            create.assert_not_called()
            self.c.observe(self.live)
            self.c.command(cmd)
            self.c.command(cmd)
            create.assert_called_once_with([1,2])
            create.return_value.start.assert_called_once_with(
                ['--mode','level','--one-fight','--area','meadow'],False,False)

    def test_stale_input_never_relayed_to_port(self):
        self.c.port=MagicMock()
        cmd=dict(op="input",event=0x201,generation=self.c.generation-1)
        self.c.command(cmd)
        self.c.port.input.assert_not_called()
        cmd["generation"]=self.c.generation
        self.c.command(cmd)
        self.c.port.input.assert_called_once_with(cmd,None)
        self.c.command(dict(op="suspend"))
        self.c.command(cmd)
        self.c.port.input.assert_called_once()
