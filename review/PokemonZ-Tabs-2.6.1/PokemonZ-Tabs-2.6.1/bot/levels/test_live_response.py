"""Regression cases from the silent Pretty Birdy run, using no live input."""
import sys
from pathlib import Path
import unittest
from unittest.mock import patch
sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"level-run")]
from campaign_battle import escape_tile
import combat_runtime


def tile(u,v,coverage=.99):
    x,y=480+32*(u-v),256+16*(u+v)
    return dict(u=u,v=v,coverage=coverage,x=x,y=y,step=(x,y))


class LiveResponseTests(unittest.TestCase):
    def test_perched_pidgey_requires_one_blob_same_tile_and_hostile_body(self):
        import rare_look
        blob=dict(x=511,y=241,du=0,dv=-1,n=408,size=(26,47))
        bird=dict(x=510,y=225,du=0,dv=-1,n=182,size=(21,26),pass_species="pidgey")
        with patch("battle_roles.hostile_appearance",return_value=True) as hostile:
            rows=[dict(blob)]
            self.assertTrue(rare_look.separate_perched_bird(None,rows,bird))
            self.assertEqual(rows,[bird])
            for update in (dict(du=1),dict(hidden=True),dict(x=530),dict(size=(26,33)),
                           dict(y=246),dict(partner_face=True)):
                self.assertFalse(rare_look.separate_perched_bird(None,[dict(blob,**update)],bird))
            self.assertFalse(rare_look.separate_perched_bird(None,[blob,blob],bird))
            hostile.return_value=False
            self.assertFalse(rare_look.separate_perched_bird(None,[blob],bird))

    def test_hover_rechecks_one_obscured_pose_without_changing_tile(self):
        import campaign_battle as battle
        from PIL import Image
        from types import SimpleNamespace
        from unittest.mock import Mock
        frame=Image.new("RGB",(960,608),tuple(map(int,next(iter(battle.FAMILIAR_AIM)))))
        watch=SimpleNamespace(floor=None)
        snap=Mock(side_effect=[frame,frame.copy()])
        with patch.object(battle.fast_io,"hover") as hover,patch.object(battle,"painted",return_value=True), \
             patch.object(battle,"same_occupant",side_effect=[False,True]):
            selected,point=battle.hover_hostile((512,240),frame,{},battle.CASTER,watch,lambda _:(512,240),
                                                False,snap=snap,familiar=True,owns=lambda _:True)
        self.assertIsNotNone(selected)
        self.assertEqual(point,(512,240))
        hover.assert_called_once()
        self.assertEqual(snap.call_count,2)

    def test_ambiguous_last_attack_does_not_authorize_passing(self):
        import campaign_battle as battle
        from types import SimpleNamespace
        from unittest.mock import Mock
        from PIL import Image
        frame=Image.new("RGB",(960,608))
        real=battle.AdaptiveTurn()
        real.turn=1
        phase=SimpleNamespace(own=lambda _:True,pp=lambda _:6,actor="me",capture=Mock(),
                              read_cards=lambda _:[SimpleNamespace(name="Absorb",cost=3,disabled=False)])
        watch=Mock(scenery=True,origin=None)
        with patch.object(battle,"damage_card",return_value=True),patch.object(battle.play,"state",return_value={}), \
             patch.object(battle,"equipped_targets",return_value={(1,0):{}}),patch.object(battle,"adaptive_view"), \
             patch.object(battle,"AdaptiveTurn") as cls:
            retry=cls.return_value
            retry.act.return_value=False
            retry.end_reason="waiting for control confirmation"
            self.assertTrue(battle.retry_attack_before_pass(real,frame,phase,watch,Mock()))
            self.assertNotIn(6,real.end_retry_pp)
            watch.look.assert_called_once()
            retry.end_reason="insufficient PP for an equipped attack"
            retry.last_selected=None
            self.assertFalse(battle.retry_attack_before_pass(real,frame,phase,watch,Mock()))
            self.assertIn(6,real.end_retry_pp)

    def test_absorb_is_focused_under_inherited_settings(self):
        for shape in ("normal",""):
            self.assertTrue(combat_runtime.focused_attack("absorb",shape))
        self.assertFalse(combat_runtime.focused_attack("absorb","cube"))
        self.assertFalse(combat_runtime.focused_attack("unknown","normal"))

    def test_wing_pose_needs_a_matching_body_and_red_portrait(self):
        import campaign_battle as battle
        from PIL import Image
        frame=Image.new("RGB",(960,608))
        frame.info["hud"]={"map":"Blue Nest Pass"}
        foe=dict(size=(36,30),n=490,du=1,dv=0,x=508,y=256,pass_species="starly")
        with patch.object(battle,"exact_occupant",return_value=True) as occupant:
            self.assertTrue(battle.body_fits(frame,foe))
            self.assertFalse(battle.body_fits(None,foe))
            for update in ({"pass_species":None},{"n":511},{"size":(42,30)},{"hidden":True}):
                self.assertFalse(battle.body_fits(frame,dict(foe,**update)))
            occupant.return_value=False
            self.assertFalse(battle.body_fits(frame,foe))
            self.assertTrue(battle.body_fits(frame,dict(foe,size=(35,31),n=388)))

    def test_rank_unique_enemy_hp_from_the_current_frame_without_an_extra_capture(self):
        from types import SimpleNamespace
        from unittest.mock import Mock
        from PIL import Image
        import campaign_battle as battle
        from forest_priority import FACES
        host=Mock(side_effect=AssertionError("extra capture"))
        frame=Image.new("RGB",(960,608))
        foes={(1,0):dict(kind="Paras"),(0,2):dict(kind="Weedle")}
        phase=battle.adaptive_view(SimpleNamespace(floor=None),foes,Mock(),lambda q:0,snap=host)
        rows=[("red",FACES["Paras"],40),("red",FACES["Weedle"],6)]
        with patch.object(battle,"gauges",return_value=rows):
            phase.bind_targets(frame)
            self.assertEqual(phase.target_bar((0,2)),6)
            self.assertEqual(phase.target_bar((1,0)),40)
            rows.append(("red",FACES["Weedle"],60))
            phase.bind_targets(frame)
            self.assertIsNone(phase.target_bar((0,2)))
        host.assert_not_called()

    def test_hover_renews_only_before_both_deadlines_with_identical_occupied_paint(self):
        from dataclasses import replace
        from types import SimpleNamespace
        from unittest.mock import Mock
        from scene_state import Scene,Grid,UnitTrack,Detection,ActionLease
        actor=UnitTrack(1,1,Detection((0,0),"friendly","a","me","player",True),2,2)
        foe=UnitTrack(1,2,Detection((0,-2),"hostile","b",positive=True),2,2)
        old=Scene(2,10,1,1,1,"forest","battle",Grid(),2,"me",actor,(actor,foe),
                  ((1,"absorb"),),(6,2),None,"")
        lease=ActionLease.issue(old,1,"absorb",(0,-2))
        b=combat_runtime.Boundary()
        b.armed=ActionLease.issue(old,1,"absorb",ttl=2.5)
        b.tracker.last=old
        scene=replace(old,seq=3,captured=10.86)
        b.observe=Mock(return_value=(scene,[]))
        checked=SimpleNamespace(info={"captured":10.86})
        phase=SimpleNamespace(own=lambda _:True,footprint=Mock(return_value={"aim":[tile(0,-2)]}))
        with patch.object(combat_runtime.time,"monotonic",return_value=11.02):
            fresh=b.hover_plan(lease,checked,phase,{})
            later=replace(scene,captured=11.12,seq=4)
            self.assertEqual(lease.check(later,11.219),"expired")
            self.assertEqual(fresh.check(later,11.219),"")
            self.assertTrue(fresh.check(replace(later,resources=(3,2)),11.219))
            phase.footprint.return_value={"aim":[tile(1,0)]}
            self.assertIsNone(b.hover_plan(lease,checked,phase,{}))
            phase.footprint.return_value={"aim":[tile(0,-2)]}
            b.observe.return_value=(replace(scene,units=(actor,replace(foe,track_id=4))),[])
            self.assertIsNone(b.hover_plan(lease,checked,phase,{}))
        with patch.object(combat_runtime.time,"monotonic",return_value=11.219):
            self.assertIs(b.hover_plan(lease,checked,phase,{}),lease)
            self.assertTrue(lease.check(later,11.219))

    def test_critical_enemy_requires_a_prior_red_portrait_and_no_defeat(self):
        from PIL import Image, ImageDraw
        from combat_identity import PlayerIdentity
        from forest_priority import FACES
        from precise_hit import gauges
        def bar(fill, name="Pidgey",log="Wild Pidgey used Gust"):
            f=Image.new("RGB",(960,608))
            f.info["hud"]=dict(map="Blue Nest Pass",log=[log] if log else [])
            f.paste(Image.fromarray(FACES[name]),(837,132))
            for x in [865,926]:
                f.putpixel((x,143),(74,74,74))
            if fill:
                ImageDraw.Draw(f).rectangle((868,139,882,142),fill=fill)
            return f
        def read(i,f):
            i.observe_bars(f,f.info["hud"])
            return [(team,w) for team,face,w in gauges(f)]
        i=PlayerIdentity("offline")
        red=(240,96,48)
        self.assertEqual(read(i,bar(None)),[])
        for bad in (bar(None,log=None),bar(None,name="Paras"),bar(None,log="Player defeated Wild Pidgey")):
            self.assertEqual(read(i,bar(red)),[("red",15)])
            self.assertEqual(read(i,bar(None)),[("red",1)])
            self.assertEqual(read(i,bad),[])
        # A log window without its latest attack does not end the fight.
        read(i,bar(red))
        self.assertEqual(read(i,bar(None,log="Player used Growth")),[("red",1)])
        read(i,bar((173,239,74)))
        self.assertEqual(read(i,bar(None)),[("green",1)])
        read(i,bar(red))
        self.assertEqual(read(PlayerIdentity("other"),bar(None)),[])
        field=bar(None)
        field.info["hud"]["chooser"]=True
        self.assertEqual(read(i,field),[])

    def nearly_empty(self):
        """A recorded party fight against an almost defeated unlisted species."""
        from PIL import Image,ImageDraw
        from combat_identity import PlayerIdentity
        from precise_hit import gauges
        with Image.open(Path(__file__).resolve().parent/"fixtures"/"reef-empty-bar.png") as im:
            recorded=im.convert("RGB")
        identity=PlayerIdentity("offline")
        def read(at,log,fill=False,rows_up=False):
            frame=recorded.copy()
            if fill:
                ImageDraw.Draw(frame).rectangle((868,139,882,142),fill=(240,96,48))
            if rows_up:
                frame.paste(recorded.crop((832,127,928,160)),(832,95))
                frame.paste(recorded.crop((832,95,928,127)),(832,128))
            frame.info.update(captured=at,hud=dict(map="Raging Caelum",log=log,hp=62))
            identity.observe_bars(frame,frame.info["hud"])
            return sorted(side for side,_,_ in gauges(frame))
        return read

    def test_unlisted_opponent_with_an_empty_bar_is_still_fought(self):
        both=["green","green"]
        read=self.nearly_empty()
        self.assertEqual(read(1,["Wild Marill used Tackle"],fill=True),[*both,"red"])
        for at in (2,20,38,56):
            self.assertEqual(read(at,["Wild Marill used Tackle","Ally Paras used Scratch"]),[*both,"red"])
        self.assertEqual(read(57,["Ally Paras used Scratch","Ally Paras defeated Wild Marill"]),both)
        self.assertEqual(read(60,["Ally Paras used Scratch","Ally Paras defeated Wild Marill"]),both)

    def test_empty_bar_follows_its_portrait_when_rows_move(self):
        read=self.nearly_empty()
        read(1,["Wild Marill used Tackle"],fill=True)
        self.assertIn("red",read(2,["Wild Marill used Tackle"],rows_up=True))

    def test_partner_entering_with_an_empty_bar_stays_ours(self):
        import tempfile
        from PIL import Image
        import tabs_io
        import campaign_battle
        from combat_identity import PlayerIdentity
        from precise_hit import gauges
        def load(identity,name,partner_bar=False):
            with Image.open(Path(__file__).resolve().parent/"fixtures"/name) as im:
                frame=im.convert("RGB")
            if partner_bar:
                from PIL import ImageDraw
                ImageDraw.Draw(frame).rectangle((868,171,882,174),fill=(173,239,74))
            frame.info.update(captured=100. if partner_bar else 500.,game_window_active=True,
                              hud=dict(map="Raging Caelum",log=["Wild Carvanha used Bite"],hp=48,pp=6,mp=3,level=27))
            identity.observe_bars(frame,frame.info["hud"])
            return frame
        teams=lambda frame:[side for side,_,_ in gauges(frame)]
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"profile.json"
            # Never seen before: nothing proves whose empty bar this is.
            self.assertEqual(teams(load(PlayerIdentity("s"),"reef-partner-empty.png")),["green","red"])
            load(PlayerIdentity("s",path),"reef-partner-empty.png",partner_bar=True)
            # A restarted trainer in the same game session still knows it.
            identity=PlayerIdentity("s",path)
            frame=load(identity,"reef-partner-empty.png")
            self.assertEqual(teams(frame),["green","red","green"])
            frame.info["hud"]["playerPartyIndex"]=0
            with patch.object(tabs_io,"ally_ready",return_value=True):
                self.assertEqual(campaign_battle.turn_owner(frame),"ally")
            self.assertEqual(teams(load(PlayerIdentity("other",path),"reef-partner-empty.png")),["green","red"])

    def test_earlier_defeat_does_not_hide_the_next_opponent(self):
        read=self.nearly_empty()
        log=["Ally Paras defeated Wild Marill","Wild Marill used Tackle"]
        read(1,log,fill=True)
        self.assertIn("red",read(2,log))

    def test_empty_bar_is_an_opponent_after_starting_in_the_middle_of_a_fight(self):
        read=self.nearly_empty()
        log=["Wild Marill used Tackle","Ally Paras defeated Wild Marill"]          # it may be this one that fell
        self.assertNotIn("red",read(1,log))
        self.assertNotIn("red",read(9,log))
        self.assertIn("red",read(14,log))
        # 2026-12-23 05:04:36: nobody fell since, so the one left is still fighting. Waiting cost three turns.
        for log in (["Wild Marill used Tackle"],["Ally Paras defeated Wild Marill","Wild Marill used Tackle"]):
            self.assertIn("red",self.nearly_empty()(1,log))
        self.assertNotIn("red",self.nearly_empty()(1,[]))

    def test_no_unproven_splash(self):
        fields=combat_runtime.index().definitions["absorb"]["fields"]
        for value in ({"state":"inherited","value":1},{"state":"disputed","value":0},{}):
            with patch.dict(fields,areaOfAttack=value):
                self.assertFalse(combat_runtime.focused_attack("absorb","normal"))

    def test_recovery_avoids_own_team_and_obstructions(self):
        legal=tile(-2,-1)
        partial=tile(-1,-1)
        partial["step"]=(474,211)
        floor=dict(aim=[],movement=[tile(-2,0),tile(-1,0,.55),partial,legal])
        self.assertEqual(escape_tile(floor,4,{(-2,0)}),legal)
        self.assertIsNone(escape_tile(floor,2,{(-2,0)}))
        # One step is enough, and it goes to the side the opponents are on.
        near,far,away=tile(1,0),tile(2,1),tile(-1,0)
        self.assertEqual(escape_tile(dict(aim=[],movement=[far,away,near]),3,{(0,1)},[(4,0)]),near)
        self.assertIsNone(escape_tile(floor,0))
        self.assertIsNone(escape_tile(dict(floor,aim=[tile(-2,-1)]),4))

if __name__=="__main__":
    unittest.main()
