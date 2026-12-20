"""Test the game news window with synthetic handles and a mock message queue."""
import threading
import time
import unittest
from unittest.mock import Mock, patch

import dashboard
import game_port as gp


class UpdateLog(unittest.TestCase):
    def setUp(self):
        p=self.port=gp.Port.__new__(gp.Port)
        p.form,p.board,p.view,p.token=10,11,12,7
        p.fresh=time.monotonic()
        p.held,p.keys={},{}
        p.lock=threading.RLock()
        p.game=Mock()
        p.game.owns.side_effect=lambda h:h in (10,11,12)
        p.notify=Mock()
        p.menu=False
        p.last=None
        self.post=Mock(return_value=True)
        self.kinds={12:"#32770",13:"Chrome_WidgetWin_0"}
        self.titles={}
        self.mocks=dict(verify=Mock(),post=self.post,visible=Mock(return_value=True),
                        enabled=Mock(return_value=True),size=Mock(return_value=(400,400)),
                        text=lambda h,fn=None:(self.kinds if fn==gp.cls else self.titles).get(h,""),
                        parent=Mock(return_value=p.board),inside=Mock(return_value=True),
                        owner_pid=Mock(return_value=90),windows=Mock(return_value=[13]))
        win=patch.multiple(gp,**self.mocks)
        win.start()
        self.addCleanup(win.stop)

    def test_no_automatic_close_and_only_current_dashboard_may_dismiss(self):
        p=self.port
        p.report("")
        self.assertEqual(p.notify.call_args.kwargs["newsToken"],7)
        c=dashboard.Controller(1,Mock())
        c.port=p
        c.command(dict(op="closeNews",generation=c.generation-1,token=7))
        c.command(dict(op="closeNews",generation=c.generation,token=6))
        self.post.assert_not_called()
        c.command(dict(op="closeNews",generation=c.generation,token=7))
        self.post.assert_called_once_with(12,0x10,0,0)
        p.view=p.board
        p.report("")
        self.assertEqual(p.notify.call_args.kwargs["newsToken"],0)

    def test_escape_respects_local_input_lock_and_token(self):
        escape=dict(event=0x100,key=27,token=7)
        guard=Mock()
        guard.accept.return_value=False
        self.port.input(escape,guard)
        self.port.input(dict(escape,token=6),None)
        self.post.assert_not_called()
        self.port.input(escape,None)
        self.post.assert_called_once_with(12,0x10,0,0)

    def test_revalidate_dialog_on_every_request(self):
        for field,value in (("size",(400,399)),("visible",False),("enabled",False),
                            ("parent",15),("inside",False),("owner_pid",0)):
            with self.subTest(field=field),patch.object(gp,field,return_value=value):
                self.assertFalse(self.port.close_news(7))
        with patch.object(gp,"owner_pid",side_effect=lambda h:h):
            self.assertFalse(self.port.close_news(7))
        for missing in (self.port.board,self.port.view):
            with patch.object(self.port.game,"owns",side_effect=lambda h:h!=missing):
                self.assertFalse(self.port.close_news(7))
        self.titles[12]="Confirm"
        self.assertFalse(self.port.close_news(7))
        self.titles.clear()
        self.kinds[12]="ComboLBox"
        self.assertFalse(self.port.close_news(7))
        self.kinds.update({12:"#32770",13:"Button"})
        self.assertFalse(self.port.close_news(7))
        self.mocks["windows"].assert_called_with(12)
        self.kinds[13]="Static"
        self.assertFalse(self.port.close_news(7))
        self.kinds[13]="Static"
        self.port.fresh-=5
        self.assertFalse(self.port.close_news(7))
        self.post.assert_not_called()
