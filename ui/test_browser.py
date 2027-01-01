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
                ['--mode','level','--one-fight','--area','meadow'],False,False,False,False)

    def test_password_tooltip_and_shadow_are_never_interactive(self):
        import game_port
        for kind in ("tooltips_class32","SysShadow","WindowsForms10.tooltips_class32.app.0","IME"):
            with patch.object(game_port,"text",return_value=kind):
                self.assertFalse(game_port.interactive_window(7))
        for kind in ("#32770","#32768","ComboLBox","WindowsForms10.Window.8"):
            with patch.object(game_port,"text",return_value=kind):
                self.assertTrue(game_port.interactive_window(7))

    def test_open_failure_allows_another_attempt(self):
        self.c.port=MagicMock()
        self.c.port.open.side_effect=[OSError(),None]
        cmd=dict(op="open",generation=self.c.generation)
        self.c.command(cmd)
        self.c.port.report.assert_called_once()
        self.c.command(cmd)
        self.assertEqual(self.c.port.open.call_count,2)

    def test_game_actions_quiesce_trainer_and_invalidate_old_observer(self):
        for op,method in (("restart","restart"),("reconnect","manual_reconnect"),
                          ("signout","signout"),("menu","toggle_menu"),("realign","realign")):
            with self.subTest(action=op):
                client=dashboard.Controller(5,Mock())
                client.port=MagicMock()
                client.run=run=Mock()
                client.reader=old=Mock()
                client.frame=self.live
                client.auto=client.ticket="pending"
                client.mouse=client.keys=True
                def invoke(*args):
                    run.close.assert_called_once()
                    self.assertIsNone(client.reader)
                    self.assertIsNone(client.frame)
                    self.assertFalse(client.auto or client.ticket or client.keys or client.mouse)
                    return "Done"
                action=getattr(client.port,method)
                action.side_effect=invoke
                client.command(dict(op=op,generation=-1))
                action.assert_not_called()
                client.command(dict(op=op,generation=0))
                action.assert_called_once()
                client.send.assert_any_call("notice",text="Done")
                old.stdin.write.assert_not_called()

    def test_startup_warning_distinguishes_renderer_from_blank_background(self):
        import game_port as g
        view=g.Surface.__new__(g.Surface)
        view.shape=700,550
        view.page=bytearray([0])*g.HEADER+bytearray([240,240,240,0])*(700*550)
        self.assertTrue(view.blank_startup())
        view.page[g.HEADER:g.HEADER+700*400]=bytes(700*400)
        self.assertFalse(view.blank_startup())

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
