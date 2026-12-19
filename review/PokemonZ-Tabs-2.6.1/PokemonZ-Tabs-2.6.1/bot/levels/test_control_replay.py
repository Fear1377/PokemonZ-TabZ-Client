"""Labeled, offline replay. The action sink never sends game input."""
import json
import os
from pathlib import Path
import sys
import tempfile
import time
import unittest
from unittest.mock import Mock,patch

L=Path(__file__).resolve().parent
R=L.parent/"level-run"
sys.path[:0]=[str(L),str(R)]
os.environ["PZ_CLIENT"]="tabs"
from PIL import Image,ImageDraw
from scene_state import SceneTracker, Detection, Grid, ActionLease
from move_observer import Mask,Watcher
from move_index import index
from move_store import Store
from readiness import UnitTimers
from action_policy import legal_aims,dispatch,casting_positions
from field_control import detections

EMPTY=Mask(frozenset(),frozenset())
MID="silverwind"


class Replay(unittest.TestCase):
    def setUp(self):
        self.now=1.
        self.clock=lambda:self.now
        self.tracker=SceneTracker(self.clock)
        self.sink=Mock()

    def frame(self,role="me",actor="slot-a",tile=(1,0),side="hostile",other=(),**kwargs):
        self.now+=.033
        units=[Detection((0,0),"friendly","same-art",role,actor,True),
               Detection(tile,side,"other",positive=True),*other]
        args=dict(captured=self.now,window=1,area="Arena",mode="battle",turn=1,owner=role,units=units,
                  layout=((1,MID,5,False),),resources=(10,2,30))
        args.update(kwargs)
        return self.tracker.update(**args)

    def stable(self,**kw):
        self.frame(**kw)
        return self.frame(**kw)

    def test_switches_interrupt_between_card_and_aim(self):
        for change in (dict(actor="another-instance"),dict(role="ally"),dict(turn=2),dict(manual=True),
                       dict(window=2),dict(mode="chooser"),dict(mode="disconnected"),dict(mode="field"),
                       dict(area="new-area"),dict(zero=True),dict(resources=(1,2,30)),
                       dict(layout=((3,MID,5,False),)),dict(tile=(2,0)),dict(side="friendly"),
                       dict(grid=Grid((487,256))),dict(captured=0.0),dict(units=[])):
            with self.subTest(change=change):
                lease=ActionLease.issue(self.stable(),1,MID,(1,0))
                self.assertIsNotNone(lease)
                self.assertNotEqual(dispatch(lease,self.frame(**change),True,self.sink,clock=self.clock),"dispatched")
                self.sink.assert_not_called()

    def test_same_species_crossing_and_overlap_drop_binding(self):
        clone=Detection((2,0),"hostile","other",positive=True)
        self.assertIsNone(self.stable(other=[clone]).at((1,0)))
        self.assertIsNone(self.stable(other=[Detection((1,0),"friendly","party",positive=True)]).at((1,0)))
        self.assertIsNone(self.stable(actor="").actor)

    def test_stale_timer_reconnect_and_manual_takeover_revoke(self):
        old=self.stable()
        lease=ActionLease.issue(old,1,MID,(1,0))
        self.assertIn("stale",self.frame(captured=old.captured).hold)
        self.tracker.reset()
        self.assertTrue(lease.check(self.stable(),self.now))
        lease=ActionLease.issue(self.stable(),1,MID,(1,0))
        self.assertNotEqual(dispatch(lease,self.frame(),False,self.sink,clock=self.clock),"dispatched")
        self.sink.assert_not_called()
        self.assertEqual(dispatch(lease,self.frame(),True,self.sink,clock=self.clock),"dispatched")
        self.sink.assert_called_once()

    def test_field_camera_and_other_players(self):
        pos=[(508,257)]
        self.assertFalse(detections(pos,[])[0].positive)
        self.assertEqual(detections(pos,[(508,245,"neutral")])[0].side,"neutral")
        self.assertEqual(detections(pos,[(508,245,"friendly"),(508,250,"hostile")])[0].side,"unknown")
        self.assertEqual(detections(pos,[(508,245,"hostile")])[0].side,"hostile")
        self.assertFalse(detections([(476,241)],[(476,241,"hostile")]))
        first=self.stable(mode="field",tile=(4,0))
        second=self.frame(mode="field",tile=(2,0),camera=(2,0))
        self.assertEqual(first.at((4,0)).track_id,second.at((2,0)).track_id)
        self.assertIsNone(self.frame(mode="field",tile=(6,0)).at((6,0)))

    def test_legal_targets_and_friendly_splash(self):
        scene=self.stable(other=[Detection((2,0),"friendly","partner",positive=True)])
        options=dict(painted={(0,0),(1,0),(2,0)},visible={(0,0),(1,0),(2,0)})
        self.assertEqual([o.tile for o in legal_aims(scene,**options)],[(1,0)])
        self.assertFalse(legal_aims(scene,effect=((0,0),(1,0)),**options))
        self.assertFalse(legal_aims(scene,blocked={(1,0)},**options))
        self.assertEqual(legal_aims(scene,policy="self",**options)[0].tile,(0,0))
        self.assertEqual(legal_aims(scene,policy="ally",**options)[0].tile,(2,0))
        self.assertEqual(casting_positions([(2,0),(3,0)],[(2,0)],[(4,0)],[(1,0),(2,0)]),[(3,0)])

    def test_diamond_masks_at_full_viewport(self):
        def painted(offsets):
            im=Image.new("RGB",(960,608),"black")
            brush=ImageDraw.Draw(im)
            for pt in offsets:
                x,y=Grid().pixel(pt)
                brush.polygon([(x-31,y),(x,y-15),(x+31,y),(x,y+15)],(86,113,15))
            return Mask.read(im)
        for shape in ({(0,0)}, {(1,0),(3,0),(5,0),(8,0)}, {(1,0),(2,-1),(2,1)},
                      {(-1,0),(1,0),(0,-1),(0,1)},{(0,0),(1,0),(1,1),(0,1)}):
            self.assertEqual(painted(shape).highlighted,shape)
        self.assertFalse(painted({(0,0)}).diff(painted({(0,0)})).highlighted)

    def test_cross_slot_and_partner_restart_with_wall(self):
        mask=Mask(frozenset([(1,0),(2,0)]),frozenset([(1,0),(2,0)]),blocked=frozenset([(3,0)]))
        with tempfile.TemporaryDirectory() as tmp:
            path=Path(tmp)/"moves.sqlite3"
            with Store(path) as store:
                w=Watcher(store,index())
                w.update(self.stable(),EMPTY)
                w.update(self.frame(),mask,slot=1)
                w.update(self.frame(),mask,complete=True)
                w.update(self.frame(),EMPTY,receipt=MID,result="miss")
                self.assertTrue(store.flush())
                self.assertEqual(w.status,"accepted")
            with Store(path) as store:
                prediction=store.prediction(MID,"battle","aim")
                self.assertEqual(prediction["trust"],"provisional")
                self.assertEqual(prediction["offsets"],[[1,0],[2,0]])
                w=Watcher(store,index())
                b=dict(role="ally",actor="slot-b",layout=((3,MID,6,False),))
                w.update(self.stable(**b),EMPTY)
                full=frozenset([(1,0),(2,0),(3,0)])
                w.update(self.frame(**b),Mask(full,full),slot=3)
                w.update(self.frame(**b),Mask(full,full),complete=True)
                w.update(self.frame(**b),EMPTY,result="cancelled")
                self.assertTrue(store.flush())
                self.assertEqual(store.prediction(MID,"battle","aim")["offsets"],[[1,0],[2,0],[3,0]])
                self.assertIsNone(w.timers.get(1,"slot-b",MID).last_cast)

    def test_manual_activation_and_fast_receipt_deduplicate(self):
        import numpy as np
        for method in ("panel","keyboard","automation","assist"):
            store=Mock()
            w=Watcher(store,index())
            panel=np.zeros((8,8,3),dtype=np.uint8)
            changed=panel.copy()
            changed[:4,4:]=220
            initial=self.stable()
            w.update(initial,EMPTY,panel=panel)
            mask=Mask(frozenset([(0,0)]),frozenset([(0,0)]))
            if method!="keyboard":
                w.update(self.frame(),mask,panel=changed,slot=1 if method!="panel" else None)
                w.update(self.frame(),mask,panel=changed)
            fresh=self.frame()
            w.update(fresh,EMPTY,receipt=MID)
            w.update(fresh,EMPTY,receipt=MID)
            rows=[c.args[0] for c in store.enqueue.call_args_list]
            self.assertEqual(sum(r["phase"]=="cast" for r in rows),1)
            self.assertEqual(sum(r["phase"]=="aim" for r in rows),int(method!="keyboard"))
            self.assertFalse(any(r["phase"]=="effect" for r in rows))

    def test_clocks_are_not_shared(self):
        timers=UnitTimers()
        a=timers.get(1,"p1",MID)
        b=timers.get(1,"p2",MID)
        a.receipt(1,accepted=True,duration=2,basis="own")
        for turn in [1,2,2]:timers.tick(1,turn,"p1")
        timers.tick(1,3,"p2")
        self.assertEqual(a.ticks,{2})
        self.assertIsNone(b.last_cast)
        self.assertEqual(a.observe(3,rights=True,pp=12,cost=5),"cooling")
        timers.tick(1,4,"p1")
        self.assertEqual(a.observe(4,rights=True,pp=12,cost=5),"ready")
        a.observe(5,rights=True,pp=12,cost=5,cooling=True)
        a.observe(6,rights=True,pp=12,cost=5,ready=True)
        self.assertEqual((a.last_blocked,a.first_ready),(5,6))
        timers.remove(1,"p1")
        self.assertIsNone(timers.get(1,"p1",MID).last_cast)

    def test_confirmed_action_in_live_dispatch_path(self):
        from types import SimpleNamespace
        from adaptive_combat import AdaptiveTurn,loadout
        from combat_runtime import Boundary
        import tabs_io
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        def capture():
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=dict(pp=20,mp=3,hp=31,level=23,map="Arena",combatSession="test"))
            return im
        paints=dict(aim=[],movement=[])
        clicked=Mock()
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=clicked,click_here=self.sink,
                              cancel_card=Mock(),record=Mock(),log=lambda f:[],footprint=lambda *a:paints)
        turn=AdaptiveTurn()
        boundary=Boundary()
        targets={(1,0):dict(x=512,y=272,kind="confirmed")}
        boundary.wrap(phase,targets)
        with patch.object(tabs_io,"ally_ready",return_value=False),patch.dict(os.environ,PZ_MOVE_DB=""), \
                patch("live_scene.hostile_appearance",return_value=True):
            self.assertFalse(boundary.prepare(turn,capture(),phase,1,targets))
            frame=capture()
            self.assertTrue(boundary.prepare(turn,frame,phase,1,targets))
            card=loadout(frame)[0]
            phase.select_card(card)
            clicked.assert_called_once_with(*card.point)
            paints["aim"]=[dict(u=1,v=0)]
            phase.click_here(512,272)
        self.assertIsNone(boundary.armed)
        self.sink.assert_called_once_with(512,272)

    def test_actor_change_cancels_aim_in_live_dispatch_path(self):
        from types import SimpleNamespace
        from adaptive_combat import AdaptiveTurn,loadout
        from combat_runtime import Boundary
        from control_priority import ManualIntervention
        import tabs_io
        with Image.open(L.parents[4]/"ui/turn.png") as im:board=im.convert("RGB")
        hud=dict(pp=20,mp=3,hp=31,level=23,map="Arena",combatSession="test")
        def capture():
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=hud.copy())
            return im
        phase=SimpleNamespace(actor="me",capture=capture,own=lambda f:True,click=Mock(),click_here=self.sink,
                              cancel_card=Mock(),record=Mock(),log=lambda f:[],footprint=lambda *a:dict(aim=[],movement=[]))
        turn=AdaptiveTurn()
        boundary=Boundary()
        boundary.wrap(phase,{})
        with patch.object(tabs_io,"ally_ready",return_value=False),patch.dict(os.environ,PZ_MOVE_DB=""):
            self.assertFalse(boundary.prepare(turn,capture(),phase,1,{}))
            frame=capture()
            self.assertTrue(boundary.prepare(turn,frame,phase,1,{}))
            card=loadout(frame)[0]
            phase.select_card(card)
            self.assertIsNotNone(boundary.armed)
            hud["turnRole"]="ally"
            with self.assertRaises(ManualIntervention):
                phase.click_here(512,272)
        self.assertIsNone(boundary.armed)
        self.sink.assert_not_called()

    def test_real_board_replay_uses_two_captures_and_no_input(self):
        from passive_moves import PassiveMoves
        import tabs_io
        with tempfile.TemporaryDirectory() as tmp,patch.dict(os.environ, PZ_MOVE_DB=str(Path(tmp)/"db.sqlite3"), LOCALAPPDATA=tmp), \
                patch.object(tabs_io,"call",side_effect=AssertionError("No input or host requests permitted")):
            watcher=PassiveMoves((333,447))
            try:
                for file,acting in ((L.parents[4]/"ui/turn.png",True),(L/"fixtures/forest-sunset.png",False)):
                    with Image.open(file) as im:im=im.convert("RGB")
                    watcher.reset()
                    for n in (1,2):
                        im.info["captured"]=time.monotonic()
                        state=watcher.read(im,None)
                        self.assertEqual(state["actor_confirmed"],acting and n==2)
            finally:
                watcher.close()
