"""Exercise the observer with synthetic game controls, no Windows calls."""
import ctypes
import importlib.util
import sys
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

from PIL import Image
from game_view import TurnWatch


def fake_host_module():
    api=SimpleNamespace(HANDLE=ctypes.c_void_p)
    desk=SimpleNamespace(kids=None,shot=None,send=None)
    hd=SimpleNamespace(p=api,mine=Mock(),Desk=desk,text=Mock())
    spec=importlib.util.spec_from_file_location("fake_host",Path(__file__).with_name("tabs_host.py"))
    module=importlib.util.module_from_spec(spec)
    with patch.dict(sys.modules,{"hd":hd}),patch.object(sys,"path",sys.path.copy()):
        spec.loader.exec_module(module)
    return module


class HostObservation(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        frame=Image.new("RGB",(960,608),(44,72,0))
        cls.field=frame.tobytes("raw","BGRX")
        with Image.open(Path(__file__).with_name("atlas")/"fixture-turn-zero.png") as zero:
            frame.paste(zero,(376,468))
        cls.processing=frame.tobytes("raw","BGRX")

    def setUp(self):
        self.module=fake_host_module()
        host=self.host=object.__new__(self.module.Host)
        self.now=0
        host.turn_watch=TurnWatch(lambda:self.now)
        host.reconnect_sent=host.auto_reconnect=False
        host.game=Mock(return_value=1)
        host.op_labels=Mock(return_value=[(610,470,"50")])
        host.read_pixels=Mock(return_value=self.processing)

    def test_only_known_untitled_panels_are_closed(self):
        panel=lambda h,w,t,text="":dict(h=h,text=text,rect=(10,10,10+w,10+t),buttons=[],labels=[])
        self.host.dialogs=lambda:[panel(1,650,393),panel(2,239,376),panel(3,258,192),panel(4,337,66),panel(5,650,393,"Login"),
                                  panel(6,300,170)]
        self.host.post=Mock()
        self.assertEqual(self.host.op_manual_close_leftovers(),3)
        self.assertEqual([call.args[0] for call in self.host.post.call_args_list],[1,2,6])

    def test_observe_reads_one_fresh_label_set_per_zero(self):
        host=self.host
        host.op_labels.side_effect=[[(610,470,"50")],[(610,470,"49")]]
        self.assertEqual(host.op_observe(),([(610,470,"50")],self.processing,True))
        self.now=21
        self.assertEqual(host.op_observe(),([(610,470,"49")],self.processing,True))
        self.assertEqual(host.op_labels.call_count,2)
        self.assertEqual(host.read_pixels.call_count,2)
        self.assertTrue(host.zero)
        self.assertFalse(host.view_failed)

    def test_stall_still_prevents_capture_after_twenty_seconds(self):
        self.host.op_capture()
        self.now=20
        with self.assertRaisesRegex(self.module.GameUnavailable,"20 seconds"):
            self.host.op_capture()
        self.assertTrue(self.host.view_failed)
        self.assertEqual(self.host.op_labels.call_count,2)

    def test_blank_retry_discards_invalid_frame_and_returns_fresh_hud(self):
        self.host.read_pixels.side_effect=[bytes(len(self.field)),self.field]
        with patch.object(self.module.time,"sleep"):
            self.assertEqual(self.host.op_capture(),(self.field,[(610,470,"50")]))
        self.host.op_labels.assert_called_once()
        self.assertEqual(self.host.read_pixels.call_count,2)

    def test_action_guard_keeps_independent_freshness_check(self):
        self.host.protect_actions=True
        self.host.input_source=SimpleNamespace(manual=False)
        self.host.read_pixels.side_effect=[self.field,self.processing]
        self.assertEqual(self.host.op_snap(),self.field)
        self.host.op_labels.assert_not_called()
        with self.assertRaises(self.module.ManualIntervention):
            self.host.guard_action()
        self.assertEqual(self.host.read_pixels.call_count,2)
        self.host.op_labels.assert_called_once()

    def evolving(self,setting):
        m=self.module
        self.host.dialogs=lambda:[dict(h=5,text="Evolution",cls="#32770",buttons=["Yes","No"],labels=[])]
        self.host.desk=SimpleNamespace(kids=lambda h:[(6,{"visible":True,"class":"Button"}),(7,{"visible":True,"class":"Button"})])
        m.hd.text.side_effect=lambda c:{6:"&Yes",7:"&No"}[c]
        self.host.post=Mock()
        env=patch.dict(m.os.environ,{"PZ_EVOLVE":setting} if setting else {})
        env.start();self.addCleanup(env.stop)
        if not setting:
            m.os.environ.pop("PZ_EVOLVE",None)

    def test_evolution_box_is_answered_only_when_the_person_allowed_it(self):
        self.evolving("1")
        self.host.op_capture()
        self.host.post.assert_called_once_with(6,0xF5,0,0)
        self.host.op_capture()                  # not pressed again while it closes
        self.host.post.assert_called_once()

    def test_yes_goes_through_while_the_clock_stays_at_zero(self):
        host,m=self.host,self.module
        self.evolving("1")
        del host.post
        host.attached=(1,2);host.original_pids=(9,9);host.protect_actions=True
        host.input_source=SimpleNamespace(manual=False)
        host.owned_target=Mock(return_value=True);host.external_capture=Mock(return_value=False)
        host.dashboard=Mock();host.input_priority=Mock();host.relay_priority=Mock()
        m.p.post=Mock()
        with patch.object(m,"pid_of",return_value=9),patch("builtins.print"):
            host.op_capture()
            m.p.post.assert_called_once_with(6,0xF5,0,0)
            host.view_failed=True                    # 20 seconds at zero
            host.post(6,0xF5,0,0)
            self.assertEqual(m.p.post.call_count,2)
            with self.assertRaises((m.ManualIntervention,m.GameUnavailable)):
                host.post(1,0x201,1,0)               # the game picture itself stays protected
            host.input_priority.check.side_effect=m.ManualIntervention()
            with self.assertRaises(m.ManualIntervention):
                host.post(6,0xF5,0,0)                # and the person still comes first
        self.assertEqual(m.p.post.call_count,2)

    def test_evolution_box_waits_for_the_person_otherwise(self):
        self.evolving("0")
        for _ in range(2):
            with self.assertRaisesRegex(self.module.GameUnavailable,"ready to evolve"):
                self.host.op_capture()
        with self.assertRaisesRegex(self.module.GameUnavailable,"ready to evolve"):
            self.host.op_evolution()
        self.host.post.assert_not_called()

    def test_evolution_box_with_unknown_buttons_is_reported_not_ignored(self):
        self.evolving("1")
        self.host.dialogs=lambda:[dict(h=5,text="Evolution",cls="#32770",buttons=["Evolve"],labels=["?"])]
        self.host.desk=SimpleNamespace(kids=lambda h:[(8,{"visible":True,"class":"Button"})])
        self.module.hd.text.side_effect=lambda c:"Evolve"
        with patch("builtins.print") as shown,self.assertRaisesRegex(self.module.GameUnavailable,"ready to evolve"):
            self.host.op_capture()
        self.assertIn("Evolve",str(shown.call_args_list))
        self.host.post.assert_not_called()

    def asking(self,title,label,names,classes=()):
        m=self.module
        self.evolving("1")
        self.host.dialogs=lambda:[dict(h=5,text=title,cls="#32770",rect=(0,0,337,90),buttons=names,labels=[label])]
        self.host.desk=SimpleNamespace(shot=Mock(),kids=lambda h:[(10+i,{"visible":True,"class":"Button"}) for i in range(len(names))]
                                       +[(50,{"visible":True,"class":c}) for c in classes])
        m.hd.text.side_effect=lambda c:names[c-10]

    def test_unknown_questions_are_recorded_and_turned_down(self):
        import tempfile
        from pathlib import Path
        with tempfile.TemporaryDirectory() as folder,patch.dict(self.module.os.environ,{"PZ_RUN_DIRECTORY":folder}),patch("builtins.print"):
            self.asking("Trade","Someone is asking to TRADE with you, would you like to accept?",["Yes","No"])
            self.assertIsNone(self.host.settle_popups())
            self.host.post.assert_called_once_with(11,0xF5,0,0)
            self.assertEqual(len(list(Path(folder,"popups").glob("*.json"))),1)
            self.host.desk.shot.assert_called_once()

    def test_notices_are_closed_and_other_choices_are_left_to_the_person(self):
        with patch("builtins.print"):
            self.asking("Pokemon Z","A new move was learned.",["OK"])
            self.assertIsNone(self.host.settle_popups())
            self.host.post.assert_called_once_with(10,0xF5,0,0)
            for title,label,names in (("Pokemon Z","Choose a path",["Left","Right"]),("BYOND","Enter your password",["OK"])):
                self.asking(title,label,names)
                self.host.popups_due=0
                self.assertIn(label,self.host.settle_popups())
                self.host.post.assert_not_called()

    def test_game_panels_are_never_answered(self):
        self.asking("","",["Completed Quest"],["RICHEDIT50W"])
        self.assertIsNone(self.host.settle_popups())
        self.host.post.assert_not_called()

    def test_move_is_dragged_by_messages_and_the_mouse_hold_always_ends(self):
        m=self.module
        texts=[["Attack","PP","5"],["Mega Drain","PP","3"]]
        state=dict(row=0,held=True)
        host=self.host
        host.game=lambda:1
        host.gentle=lambda:None
        host.skills_window=lambda:(20,21,22)
        host.desk=SimpleNamespace(kids=lambda h:[(100+i,{"visible":True,"class":"Static"}) for i in range(3)])
        m.hd.text.side_effect=lambda c:texts[state["row"]][c-100]
        m.rect=lambda h:(0,0,960,608) if h==1 else (300,40,420,190)
        m.pid_of=lambda h:7
        sent=[]
        def post(h,code,w,l):
            sent.append((h,code))
            if h==21 and code==0x201:
                state["row"]=1 if (l>>16)==33 else 0
            return True
        host.post=post
        def release(h,code,w,l):
            sent.append((h,code))
            if code==0x1F: state["held"]=False
            return True
        host.release=release
        host.drag_holder=lambda control:20 if state["held"] else None
        with patch.dict(m.os.environ,{"TABZ_SANDBOX":"TabZ_x"}),patch.object(m,"off_input_desktop",return_value=True), \
                patch.object(m.p,"decl",create=True,return_value=lambda parent,pt,flags:30 if parent.value==1 else None), \
                patch.object(m.time,"sleep"):
            self.assertTrue(host.op_equip_move("Mega Drain",4))
        self.assertIn((20,0x1F),sent)                 # the hold on the mouse ended
        self.assertEqual(sent[-1],(22,0xF5))          # and the window was closed
        self.assertFalse(host.skills_busy)

    def test_a_click_that_goes_unheard_skips_no_move(self):
        """2026-12-23 19:42: Mega Drain was missing from the list, and at 19:11 Giga Drain."""
        m,host=self.module,self.host
        names=[f"Move {n}" for n in range(12)]
        for lost in ((5,),(8,),(5,8,11),(5,6)):
            state=dict(top=0,row=0);heard=[]
            host.game=lambda:1
            host.gentle=lambda:None
            host.skills_window=lambda:(20,21,22)
            host.desk=SimpleNamespace(kids=lambda h:[(100,{"visible":True,"class":"Static"})])
            m.hd.text.side_effect=lambda c:names[state["row"]]
            missed=set()
            def post(h,code,w,l):
                if (h,code)==(21,0x115): state["top"]=max(0,min(len(names)-7,state["top"]+(1 if w==1 else -1 if w==0 else 0)))
                if (h,code)==(21,0x201):
                    row=state["top"]+((l>>16)-14)//19
                    if row in lost and row not in missed: missed.add(row)
                    else: state["row"]=row
                return True
            host.post=post
            host.release=lambda *a:True
            with self.subTest(lost=lost),patch.dict(m.os.environ,{"TABZ_SANDBOX":"TabZ_x"}), \
                    patch.object(m,"off_input_desktop",return_value=True),patch.object(m.time,"sleep"):
                self.assertEqual([texts[0] for texts in host.op_skills()],names)

    def test_skills_window_is_left_alone_on_the_visible_desktop(self):
        with patch.dict(self.module.os.environ,{"TABZ_SANDBOX":""}),self.assertRaisesRegex(RuntimeError,"desktop of its own"):
            self.host.op_skills()

    def test_observer_never_touches_the_evolution_box(self):
        self.evolving(None)
        self.host.op_capture()
        self.host.post.assert_not_called()

    def test_the_journal_is_closed_even_when_told_to_stop_while_reading(self):
        """2026-12-24 11:17:50: it stayed over the game after a pause, and no runner started for four minutes."""
        m,host=self.module,self.host
        button=lambda name:{"visible":True,"pid":1,"rect":(10,60,90,80),"class":name}
        host.attached=(1,2)
        host.gentle=lambda:None
        host.quest_panel=lambda:(12,[(21,button("Button")),(22,button("Button"))])
        host.quest_children=lambda h,pid:iter(())
        host.post=Mock(side_effect=AssertionError("an ordinary click after the stop"))
        host.release=Mock(return_value=True)
        m.pid_of=lambda h:1
        m.rect=lambda h:(0,0,300,170)
        m.mine.IsWindow.return_value=True
        m.p.decl=lambda *a:(lambda h:m.QUEST_CLOSE_ID if getattr(h,"value",h)==22 else 0)
        m.hd.text.side_effect=lambda h:{21:"Gran Final",22:"X"}[getattr(h,"value",h)]
        self.addCleanup(setattr,m.hd.text,"side_effect",None)
        for stop in (m.ManualIntervention("the dashboard let go of this game"),m.Held("late"),m.GameUnavailable("no view")):
            with self.subTest(stop):
                host.release.reset_mock()
                host.check_manual_input=Mock(side_effect=stop)
                host.post=Mock(return_value=True)
                with patch.object(m.time,"sleep"),self.assertRaises(type(stop)):
                    host.op_quest_journal()
                host.release.assert_called_once_with(22,0xF5,0,0)

    def test_journal_reads_text_only_on_owned_visible_candidate(self):
        m=self.module
        self.host.desk=SimpleNamespace(top=lambda:[],kids=Mock(side_effect=AssertionError))
        m.p.all_windows=lambda parent,top:{1:[11,12],12:[13,14,15,16]}[parent]
        m.pid_of=lambda h: 2 if h==13 else 1
        m.mine.IsWindowVisible.side_effect=lambda h:h.value!=14
        m.rect=lambda h:(0,0,100,100)
        def win_class(h,buffer,length):
            buffer.value={11:"Static",12:"#32770",15:"RICHEDIT",16:"Button"}[h]
            return len(buffer.value)
        def dimensions(h,r):
            r._obj.right,r._obj.bottom=(300,180) if h==12 else (100,100)
            return True
        m.p.win_class=win_class
        m.p.client_rect=dimensions
        m.hd.text.return_value="Completed Quest"
        panel,children=self.host.quest_panel()
        self.assertEqual(panel,12)
        self.assertEqual([h for h,meta in children],[15,16])
        m.hd.text.assert_called_once_with(16)
        self.host.desk.kids.assert_not_called()


if __name__=="__main__":
    unittest.main()
