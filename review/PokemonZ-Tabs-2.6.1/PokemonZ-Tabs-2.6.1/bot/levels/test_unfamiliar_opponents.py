"""Unlisted species, cover and leftover partner PP. No live client or input."""
from pathlib import Path
import os
import sys
import unittest
from types import SimpleNamespace
from unittest.mock import Mock,patch

import numpy as np
from PIL import Image

LEVELS=Path(__file__).resolve().parent
sys.path[:0]=[str(LEVELS),str(LEVELS.parent/'level-run')]
os.environ['PZ_CLIENT']='tabs'
import adaptive_combat as ac
import battle_roles
import campaign_battle as battle
import coral_reef
import rare_look
from lighting import daylight,familiar_overlays
from live_scene import binding
from move_footprint import analyse
from precise_hit import gauges,grid_origin
from scene_state import ActionLease,Detection,SceneTracker
from sight_recovery import SightRecovery,covered_sides,ground_colors


def board(name,area):
    with Image.open(LEVELS/'fixtures'/f'{name}.png') as image:
        frame=image.convert('RGB')
    frame.info['hud']={'combatProfile':True,'map':area,'playerPartyIndex':0}
    clean=daylight(frame)
    clean.info.setdefault('hud',frame.info['hud'])
    return clean


def found(frame):
    watch=battle.V.Watch(None)
    return battle.equipped_targets(watch,frame,battle.play.state(frame,read_level=False),
                                   rare_look.look(watch,frame,battle.CASTER))


def unlisted(face):
    """The palette fallback used for every species without a table entry."""
    return battle_roles.colors(face)


class UnfamiliarOpponents(unittest.TestCase):
    def test_solo_player_sees_a_species_without_a_table(self):
        frame=board('reef-clamperl','Coral Reef')
        foes=found(frame)
        self.assertEqual(set(foes),{(4,-3),(0,-2)})
        self.assertTrue(battle_roles.hostile_appearance(frame,foes[4,-3]))

    def test_dark_red_outline_counts_as_a_creature(self):
        self.assertEqual(len(found(board('reef-corsola','Coral Reef'))),1)

    def test_dark_blue_outline_counts_as_a_creature(self):
        self.assertEqual(len(found(board('reef-horsea-far','Coral Reef'))),1)

    def test_large_animated_opponent_is_reconfirmed_before_the_click(self):
        # Its sprite changes between 30 and 46 pixels in height. The water it
        # lives in also shows a different map name from the rest of the reef.
        frames=[board(name,'Raging Caelum') for name in ('water-carvanha','water-carvanha-tall')]
        watch=battle.V.Watch(None)
        with patch.object(battle.play,'TABS',True):
            for before in frames:
                foes=found(before)
                self.assertEqual(set(foes),{(1,0)})
                for later in frames:
                    self.assertTrue(battle.same_occupant(later,foes[1,0],battle.CASTER,watch,False,lambda _:True))

    def looked(self,name):
        frame=board(name,'Raging Caelum')
        watch=battle.V.Watch(None)
        battle.rare_look.look(watch,frame,battle.CASTER)
        return frame,watch

    def test_sliding_camera_waits_and_a_still_one_does_not(self):
        _,settled=self.looked('reef-pan-settled')
        _,sliding=self.looked('reef-pan-sliding')
        rest=battle.CameraRest()
        self.assertFalse(rest.moving(settled,1.))
        self.assertTrue(rest.moving(sliding,1.1))
        self.assertFalse(rest.moving(settled,1.2))
        # Off the grid but not moving: an odd arena must not stop the fight.
        self.assertTrue(rest.moving(sliding,1.3))
        self.assertFalse(rest.moving(sliding,1.4))

    def test_camera_that_never_rests_does_not_block_the_turn(self):
        rest=battle.CameraRest()
        watch=SimpleNamespace(N=8,origin=(584,154),tile=lambda *_:(3.4,2.4))
        for step in range(12):
            watch.origin=(584+4*step,154)
            waiting=rest.moving(watch,1+.2*step)
        self.assertFalse(waiting)

    def test_plan_waits_for_a_struck_opponent_to_be_drawn_in_place(self):
        turn=(3,'me')
        rest=battle.TargetRest()
        def seen(at,*tiles,reds=1,turn=turn):
            return rest.unsettled(turn,tiles,reds,at)
        self.assertFalse(seen(1.,(1,1)))
        rest.cast=1.2
        self.assertFalse(seen(1.3,(1,1)))
        # Read one tile off, then back in place: no wait beyond the glitch.
        self.assertTrue(seen(1.7,(2,2)))
        self.assertFalse(seen(1.9,(1,1)))
        # A real push stays and is accepted.
        self.assertTrue(seen(2.,(1,2)))
        self.assertTrue(seen(2.3,(1,2)))
        self.assertFalse(seen(2.5,(1,2)))
        self.assertFalse(seen(2.6,(1,2)))
        # Never held long after the attack, on a new turn, or without one.
        self.assertFalse(seen(2.75,(3,3)))
        rest.cast=3.
        self.assertFalse(seen(3.1,(1,1),turn=(4,'me')))
        rest.cast=None
        self.assertFalse(seen(3.2,(5,5),turn=(4,'me')))

    def test_plan_does_not_wait_for_a_defeated_opponent(self):
        rest=battle.TargetRest()
        rest.unsettled(1,[(1,1),(4,2)],2,1.)
        rest.cast=1.1
        self.assertFalse(rest.unsettled(1,[(4,2)],1,1.5))
        # Hidden by the hit effect while its health bar remains.
        self.assertTrue(rest.unsettled(1,[],1,1.7))

    def test_hit_teaches_which_bar_belongs_to_an_unlisted_opponent(self):
        import numpy as np
        def face(value):
            return np.full((20,21,3),value,np.uint8)
        def foe(first,count=8):
            return dict(sig=[(first+i,0,0) for i in range(count)])
        def roster(*widths):
            return [('green',face(9),60)]+[('red',face(1+i),width) for i,width in enumerate(widths)]
        marill,shellos=foe(10),foe(100)
        bars=battle.TargetBars()
        bars.observe(roster(60,60),{(0,-1):marill,(1,0):shellos},1.)
        self.assertIsNone(bars.remaining((0,-1)))
        bars.struck((0,-1),1.1)
        bars.observe(roster(60,60),{},1.3)
        # Known after it moved and with a partly different animation frame.
        bars.observe(roster(60,24),{(2,2):foe(13),(1,0):shellos},1.6)
        self.assertEqual(bars.remaining((2,2)),24)
        self.assertIsNone(bars.remaining((1,0)))
        # Two bars dropping at once, or a late change, teach nothing.
        for widths,at in (((50,20),2.2),((50,24),4.)):
            other=battle.TargetBars()
            other.observe(roster(60,24),{(1,0):shellos},2.)
            other.struck((1,0),2.1)
            other.observe(roster(*widths),{(1,0):shellos},at)
            self.assertIsNone(other.remaining((1,0)))

    def test_wounded_twin_is_followed_from_the_tile_where_it_was_struck(self):
        import numpy as np
        face=np.full((20,21,3),5,np.uint8)
        twin=dict(sig=[(i,0,0) for i in range(8)])
        roster=lambda *widths:[('red',face,width) for width in widths]
        bars=battle.TargetBars()
        bars.observe(roster(60,60),{(0,-1):twin,(4,-3):twin},1.)
        bars.struck((0,-1),1.1)
        bars.observe(roster(60,24),{(0,-1):twin,(4,-3):twin},1.6)
        self.assertEqual([bars.remaining(t) for t in ((0,-1),(4,-3))],[24,60])
        # Both moved, and the camera now centers on another battler.
        bars.observe(roster(60,24),{(1,0):twin,(3,-1):twin},9.,lambda tile:(tile[0]-1,tile[1]))
        self.assertEqual([bars.remaining(t) for t in ((1,0),(3,-1))],[24,60])
        # They crossed unseen, so the guess is wrong. The next hit corrects it.
        bars.struck((1,0),9.1)
        bars.observe(roster(50,24),{(1,0):twin,(3,-1):twin},9.4,lambda tile:(tile[0]-1,tile[1]))
        self.assertEqual([bars.remaining(t) for t in ((1,0),(3,-1))],[50,24])
        # The wounded one falls. The other keeps its own bar.
        bars.observe(roster(50),{(1,0):twin},10.)
        self.assertEqual(bars.remaining((1,0)),50)

    def test_every_faint_of_our_own_is_recorded(self):
        record=Mock()
        losses=battle.OwnLosses(record)
        def frame(area,*log):
            return SimpleNamespace(info=dict(hud=dict(map=area,log=list(log))))
        first="Wild Marill used Tackle"
        losses.read(frame("Raging Caelum",first))
        losses.read(frame("Raging Caelum",first,"Player defeated Wild Marill"))
        record.assert_not_called()
        losses.read(frame("Raging Caelum",first,"Player defeated Wild Marill","Wild Carvanha defeated Ally Paras"))
        phase=SimpleNamespace(friendly_tiles={(1,0)},friendly_count=1,mate=lambda _:.05)
        losses.alone(phase,"ally")
        self.assertEqual(phase.friendly_count,1)                        # it is the partner who fainted
        losses.alone(phase,"me")
        self.assertEqual((phase.friendly_tiles,phase.friendly_count,phase.mate(None),phase.last_stand),(set(),0,None,False))
        record.assert_called_once_with("own battler fainted",who="partner",by="Wild Carvanha")
        self.assertEqual(losses.result(frame("Raging Caelum")),"returned to field")
        # The last log line can be missed. The healer's map still shows it.
        self.assertEqual(losses.result(frame("Rainbow Lodge")),"fainted")
        self.assertEqual(record.call_args.kwargs["who"],"player")

    def test_a_won_boss_fight_that_leads_to_the_lodge_is_no_faint(self):
        # 2026-12-22 21:21:53: Gyarados was beaten, the game moved us to the lodge, and the win was logged as a loss.
        from pathlib import Path
        from PIL import Image
        def frame(area,*log):
            return SimpleNamespace(info=dict(hud=dict(map=area,log=list(log))))
        with Image.open(Path(__file__).with_name("fixtures")/"you-win.png") as picture:
            banner=picture.convert("RGB")
        banner.info["hud"]=dict(map="Raging Caelum",log=["Player used Mega Drain"])
        start,won,lost="Boss Gyarados used Bite","Player defeated Boss Gyarados","Boss Gyarados defeated Player"
        for frames,expected in (([banner],"won"),
                                ([frame("Raging Caelum",start),frame("Raging Caelum",start,won)],"won"),
                                ([frame("Raging Caelum",start),frame("Raging Caelum",start,lost)],"fainted"),
                                ([frame("Raging Caelum",start)],"fainted")):
            record=Mock()
            losses=battle.OwnLosses(record)
            for picture in frames:
                losses.read(picture)
            self.assertEqual(losses.result(frame("Raging Caelum")),"returned to field")
            self.assertEqual(losses.result(frame("Rainbow Lodge")),expected)
            self.assertEqual("own battler fainted" in [c.args[0] for c in record.call_args_list],expected=="fainted")

    def test_opponents_are_named_from_the_log_and_troublesome_ones_kept(self):
        import tempfile
        from pathlib import Path
        import numpy as np
        import opponents
        fish,seal,mine=(np.full((20,21,3),shade,np.uint8) for shade in (40,90,200))
        both=[("red",fish,60),("red",seal,60),("green",mine,60)]
        alone=[("red",fish,60),("green",mine,60)]
        with tempfile.TemporaryDirectory() as folder, patch.multiple(opponents,FILE=None,NAMES={},TROUBLESOME=set()):
            path=Path(folder)/"opponents.json"
            opponents.remember(path)
            watch=opponents.Watch(Mock())
            watch.read(both,["Wild Chinchou used Confuse Ray","Wild Chinchou Confused Player!"])
            self.assertIsNone(opponents.name_of(fish))       # two are left: either could have acted
            self.assertTrue(opponents.troublesome("chinchou"))
            watch.read(alone,["Player defeated Wild Marill","Wild Marill used Tackle"])
            self.assertIsNone(opponents.name_of(fish))
            watch.read(alone,["Wild Chinchou used Bubble"])
            self.assertEqual(opponents.name_of(fish),"Chinchou")
            watch.read(alone,["Ally Paras puts Wild Marill to Sleep!","Player Confused Wild Seel!"])
            self.assertFalse(opponents.troublesome("Marill") or opponents.troublesome("Seel") or opponents.troublesome(None))
            opponents.FILE=None; opponents.NAMES.clear(); opponents.TROUBLESOME.clear()
            opponents.remember(path)
            self.assertEqual((opponents.name_of(fish),opponents.TROUBLESOME),("Chinchou",{"chinchou"}))

    def test_one_open_name_and_one_unnamed_portrait_belong_together(self):
        import numpy as np
        import opponents
        gloom,beetle,cherry,mine=(np.full((20,21,3),shade,np.uint8) for shade in (40,90,200,120))
        def after(lines,known,roster):
            with patch.multiple(opponents,FILE=None,NAMES=dict(known),LOOKS={},SUSPECTED={},TROUBLESOME=set()):
                watch=opponents.Watch(Mock())
                for line in ([],[],lines):
                    watch.read([("red",face,60) for face in roster]+[("green",mine,60)],line)
                return opponents.name_of(beetle)
        known={opponents.digest(gloom):"Gloom"}
        acted=["Wild Gloom used Toxic","Wild Heracross used Leer"]
        self.assertEqual(after(acted,known,[gloom,gloom,beetle]),"Heracross")
        self.assertIsNone(after(acted,{},[gloom,gloom,beetle]))            # either portrait could be either name
        self.assertIsNone(after(acted,known,[gloom,cherry,beetle]))        # two portraits without a name
        self.assertIsNone(after(acted[:1],known,[gloom,beetle]))

    def test_the_last_unrecognized_body_is_the_last_kind_of_the_roster(self):
        from opponents import left_over
        self.assertEqual(left_over(["Heracross","Gloom","Gloom"],["gloom",None,"Gloom"]),"Heracross")
        self.assertEqual(left_over(["Gloom","Gloom","Heracross"],["Heracross",None]),"Gloom")
        self.assertIsNone(left_over(["Heracross","Gloom","Gloom"],["Gloom",None]))           # Gloom or Heracross
        self.assertIsNone(left_over(["Heracross",None,"Gloom"],["Gloom",None]))              # an unnamed portrait
        self.assertIsNone(left_over(["Heracross","Gloom"],["Gloom","Gloom",None]))           # a copy among them
        self.assertIsNone(left_over(["Heracross","Gloom"],["Paras",None]))                   # something was misread

    def test_a_kind_is_known_from_behind_too(self):
        """2026-12-23 23:43:00: Heracross stood two tiles away with a full bar, had no name, and Toxic was left out."""
        import opponents, rare_look
        from adaptive_combat import AdaptiveTurn,Card,SLOTS
        with Image.open(LEVELS/'fixtures'/'heracross-from-behind.png') as image:
            frame=battle.daylight(image.convert('RGB'))
        frame.info['hud']={'map':'Happy Forest'}
        reds=[face for side,face,_ in gauges(frame) if side=='red']
        def kinds(names,looks={}):
            known={opponents.digest(face):name for face,name in zip(reds,names) if name}
            with patch.multiple(opponents,FILE=None,NAMES=known,LOOKS=dict(looks),SUSPECTED={}):
                foes=battle.adaptive_foes(rare_look.look(battle.V.Watch(None),frame,battle.CASTER),frame)
                view=battle.adaptive_view(battle.V.Watch(None),foes,Mock(plain=0,unheard=[]),lambda _:0,snap=lambda:frame)
                return {tile:view.target_kind(tile) for tile in foes}
        names=['Vigoroth']*(len(reds)-1)+['Heracross']
        found=kinds(names)
        beetle=[tile for tile,name in found.items() if name=='Heracross']
        self.assertEqual(len(beetle),1,found)
        self.assertLessEqual(abs(beetle[0][0])+abs(beetle[0][1]),2)
        cards=[Card(0,SLOTS[0],'Attack',5,visible_type='???'),Card(2,SLOTS[2],'Toxic',6,visible_type='Poison')]
        action=AdaptiveTurn()
        action.personal_turn=9
        phase=SimpleNamespace(actor='me',target_bar=lambda _:60)
        self.assertEqual(action.poison_first(cards,set(found),phase,found.get,6)[0].name,'Toxic')
        # Portraits decide: a Vigoroth alone is no Wartortle, whatever its colors resemble.
        self.assertEqual(set(kinds(['Vigoroth']*len(reds)).values()),{'Vigoroth'})
        self.assertNotIn('Heracross',kinds(['Vigoroth']*(len(reds)-1)+['Gloom']).values())

    def test_moss_and_bubbles_are_not_the_colors_of_a_kind(self):
        import opponents
        spoiled={'Scyther':[(48,80,72),(48,104,64),(104,184,40)]}
        with patch.multiple(opponents,FILE=None,LOOKS=spoiled,SUSPECTED={}):
            self.assertIsNone(opponents.by_look([(48,80,72),(48,104,64),(104,184,40)]))
            self.assertTrue(opponents.learn_look('Scyther',[(104,184,40),(80,104,40),(200,216,120)]))
            self.assertEqual(opponents.by_look([(104,184,40),(80,104,40),(200,216,120)]),'Scyther')
        wood=[(104,184,40),(80,104,40),(104,104,176),(120,136,216)]
        self.assertEqual(opponents.by_marks(wood,['Scyther','Gloom']),'Scyther')
        self.assertIsNone(opponents.by_marks(wood,['Scyther','Heracross']))
        self.assertIsNone(opponents.by_marks(wood[:1],['Scyther']))
        self.assertIsNone(opponents.by_marks(wood,[None]))

    def test_colors_found_by_exclusion_are_kept_when_seen_twice(self):
        import opponents
        colors=[(200,40,40),(40,200,40),(40,40,200),(200,200,40)]
        with patch.multiple(opponents,FILE=None,LOOKS={},SUSPECTED={}):
            self.assertFalse(opponents.suspect_look("Heracross",colors,10))
            self.assertFalse(opponents.suspect_look("Heracross",colors,12))
            self.assertIsNone(opponents.by_look(colors))
            self.assertTrue(opponents.suspect_look("Heracross",colors,16))
            self.assertEqual(opponents.by_look(colors),"Heracross")

    def test_confusion_is_followed_for_each_of_our_battlers(self):
        losses=battle.OwnLosses(Mock())
        lines=["Wild Marill used Tackle"]
        def add(line):
            lines.append(line)
            losses.read(SimpleNamespace(info=dict(hud=dict(map="Raging Caelum",log=list(lines)))))
            return set(losses.confused)
        add("Player used Absorb")
        self.assertEqual(add("Player Confused Wild Marill!"),set())
        self.assertEqual(add("Wild Tentacool Confused Player!"),{"me"})
        self.assertEqual(add("Wild Shellos Confused Ally Paras!"),{"me","ally"})
        self.assertEqual(add("Player hurt themselves in confusion"),{"me","ally"})
        self.assertEqual(add("Wild Marill broke out of the confusion"),{"me","ally"})
        self.assertEqual(add("Player broke out of the confusion"),{"ally"})
        self.assertEqual(add("Wild Tentacool defeated Ally Paras"),set())

    def test_approach_avoids_a_shot_past_our_own_partner(self):
        from adaptive_combat import AdaptiveTurn, VERIFIED_ATTACK_OFFSETS, clear_shot
        self.assertFalse(clear_shot((0,0),(2,0),{(1,0)}))
        self.assertFalse(clear_shot((0,1),(0,-2),{(0,-1)}))
        self.assertTrue(clear_shot((0,0),(1,1),{(1,0),(0,1)}))
        self.assertTrue(clear_shot((0,0),(2,0),{(2,0),(-1,0)}))
        def approach(friends,*steps):
            phase=SimpleNamespace(own=lambda _:True,mp=lambda _:3,step=Mock(return_value=(2,True)),
                                  record=Mock(),friendly_tiles=friends)
            tiles=dict(aim=[],movement=[dict(u=u,v=v,x=u,y=v) for u,v in steps])
            AdaptiveTurn().walk_to_range(None,phase,tiles,{(2,0)},[VERIFIED_ATTACK_OFFSETS["absorb"]])
            return phase.record.call_args.kwargs["tile"] if phase.record.called else None
        # Already in reach, so nothing to do unless the partner blocks the shot.
        self.assertIsNone(approach([],(1,-1),(0,-1)))
        self.assertEqual(approach([(1,0)],(0,-1),(1,-1),(-1,0)),(1,-1))

    def test_retreat_stops_after_two_steps_the_game_refused(self):
        from adaptive_combat import AdaptiveTurn
        action=AdaptiveTurn()
        phase=SimpleNamespace(own=lambda _:True,step=Mock(return_value=(3,False)),record=Mock())
        tiles=dict(movement=[dict(u=0,v=v,x=0,y=v) for v in (1,2,3)]+[dict(u=-1,v=v,x=-1,y=v) for v in (1,2)])
        tries=[action.retreat(None,phase,tiles,{(1,0),(0,-1)},.9,3,group_pressure=True) for _ in range(4)]
        self.assertEqual(tries,[True,True,False,False])
        self.assertEqual(phase.step.call_count,2)

    def test_retreat_stays_within_one_walk_and_does_not_leave_the_partner_alone(self):
        # 2026-12-23 04:49:12: three steps away, and on the next turn Krabby was 6 tiles off with a reach of 5.
        from adaptive_combat import AdaptiveTurn
        def go(foe,health=.76,friends=()):
            action=AdaptiveTurn(); action.ranged_offsets=lambda:{(0,2),(1,1),(2,0)}
            phase=SimpleNamespace(own=lambda _:True,step=Mock(return_value=(0,True)),record=Mock(),friendly_tiles=set(friends))
            tiles=dict(movement=[dict(u=u,v=v,x=u,y=v) for u in range(-4,5) for v in range(-4,5) if 0<abs(u)+abs(v)<=4])
            done=action.retreat(None,phase,tiles,{foe},health,3,group_pressure=True)
            return done and phase.step.call_args.args[1]
        for foe in ((1,0),(2,0),(1,1)):
            tile=go(foe)
            self.assertIn(abs(tile[0]-foe[0])+abs(tile[1]-foe[1]),(2,3,4,5),foe)
        self.assertFalse(go((1,0),friends=[(2,0)]))
        self.assertTrue(go((1,0),health=.3,friends=[(2,0)]))
        action=AdaptiveTurn(); action.end_reason="insufficient PP for an equipped attack"
        self.assertEqual(action.ending(4),action.end_reason)
        action.support_cause=4,"no verified hostile on a highlighted attack tile"
        self.assertTrue(action.ending(4).startswith("no verified hostile"))
        self.assertEqual(action.ending(5),action.end_reason)

    def test_struck_opponent_is_checked_twice_before_an_attack_is_withheld(self):
        seen=[None,'proof']
        phase=SimpleNamespace(confirm=Mock(side_effect=lambda *_:seen.pop(0)),capture=lambda:'new')
        with patch.object(battle.time,'sleep'):
            self.assertEqual(battle.patient_confirm(phase,battle.time.monotonic())('old',(1,1),(0,-1)),'proof')
            self.assertEqual(phase.confirm.call_args.args[0],'new')
            # The record made under a damage number is replaced before the second look.
            record={(0,-1):'shifted'}
            phase.confirm=lambda *_:record[0,-1]=='clear' or None
            fresh=lambda frame,tile:record.update({tile:'clear'})
            self.assertTrue(battle.patient_confirm(phase,battle.time.monotonic(),fresh)('old',(1,1),(0,-1)))
            for attacked in (None,battle.time.monotonic()-9):
                phase.confirm=Mock(return_value=None)
                self.assertIsNone(battle.patient_confirm(phase,attacked)('old',(1,1),(0,-1)))
                phase.confirm.assert_called_once()

    def test_a_boss_is_approached_like_anyone_else(self):
        from adaptive_combat import AdaptiveTurn
        def walk(action,gap,strong=True):
            phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,step=Mock(return_value=(0,True)),record=Mock(),strong=strong)
            tiles=dict(movement=[dict(u=u,v=0,x=u,y=0) for u in (1,2,3)])
            action.personal_turn+=1
            return phase.step.call_args.args[1][0] if action.walk_to_range(None,phase,tiles,{(gap,0)},[{(1,0),(2,0)}]) else 0
        action=AdaptiveTurn()
        # Holding back once cost two Leech Seeds in one fight while the boss only struck the other one of ours.
        self.assertEqual([walk(action,gap) for gap in (8,6,5)],[3,3,3])
        self.assertEqual(walk(AdaptiveTurn(),6,strong=False),3)

    def test_a_rock_in_the_way_is_walked_around(self):
        from adaptive_combat import AdaptiveTurn
        def walk(rock,mp=3,foe=(0,-5)):
            step=Mock(return_value=(0,True))
            phase=SimpleNamespace(mp=lambda _:mp,own=lambda _:True,step=step,record=Mock())
            free,edge={(0,0):0},[(0,0)]
            for x,y in edge:
                for near in ((x+1,y),(x-1,y),(x,y+1),(x,y-1)):
                    if near not in free and near not in rock and free[x,y]<mp:
                        free[near]=free[x,y]+1
                        edge.append(near)
            del free[0,0]
            tiles=dict(movement=[dict(u=u,v=v,x=u,y=v) for u,v in free])
            return step.call_args.args[1] if AdaptiveTurn().walk_to_range(None,phase,tiles,{foe},[{(1,0),(-1,0),(0,1),(0,-1)}]) else None
        self.assertEqual(walk(()),(0,-3))
        self.assertIn(walk({(0,-2)}),((1,-2),(-1,-2)))
        self.assertIn(walk({(0,-1)}),((1,-2),(-1,-2)))
        self.assertEqual(walk({(0,-2),(-1,-2),(-1,-1)}),(1,-2))

    def test_two_unnamed_bosses_get_the_moves_that_suit_both(self):
        """2026-12-27: nobody has a picture of Vileplume and Bellossom, and Mega Drain does a quarter to one, half to the other."""
        import adaptive_combat as ac
        from adaptive_combat import AdaptiveTurn,Card,SLOTS
        cards=[Card(0,SLOTS[0],'Attack',5,visible_type='???'),Card(2,SLOTS[2],'Magical Leaf',4,visible_type='Grass'),
               Card(3,SLOTS[3],'Mega Drain',3,visible_type='Grass')]
        first=lambda kind:AdaptiveTurn().order_probes(cards,{(1,0)},lambda _:kind,{'attack':50,'magicalleaf':90,'megadrain':120})[0].name
        self.assertEqual((first(None),AdaptiveTurn.seedable(None)),('Mega Drain',True))
        with patch.object(ac,'EXPECTED',('Vileplume','Bellossom')):
            self.assertEqual((first(None),AdaptiveTurn.seedable(None)),('Attack',False))
            self.assertEqual((first('Bellossom'),first('Heracross')),('Mega Drain',first('Heracross')))
            self.assertTrue(AdaptiveTurn.seedable('Heracross'))

    @patch.dict('adaptive_combat.FRAIL',dict.fromkeys(('Scyther','Heracross','Gloom'),10),clear=True)
    def test_toxic_is_used_once_on_each_opponent_it_can_hurt(self):
        from adaptive_combat import AdaptiveTurn,Card,SLOTS
        cards=[Card(0,SLOTS[0],'Attack',5,visible_type='???'),Card(2,SLOTS[2],'Toxic',6,visible_type='Poison')]
        def first(action,kinds,turn=2,bars=60,pp=6,actor='me'):
            action.personal_turn=turn
            phase=SimpleNamespace(actor=actor,target_bar=lambda _:bars)
            names=[c.name for c in action.poison_first(cards,set(kinds),phase,kinds.get,pp)]
            return names[0]=='Toxic' if 'Toxic' in names else None
        self.assertTrue(first(AdaptiveTurn(),{(1,1):'Scyther'}))
        self.assertTrue(first(AdaptiveTurn(),{(1,1):'Heracross',(1,0):'Gloom'}))
        for other in (dict(kinds={(1,0):'Gloom'}),dict(kinds={(1,0):None}),dict(kinds={(3,0):'Scyther'}),
                      dict(kinds={(1,0):'Vileplume'},turn=1),dict(kinds={(1,0):'Scyther'},bars=20),
                      dict(kinds={(1,0):'Scyther'},pp=3),dict(kinds={(1,0):'Scyther'},actor='ally')):
            self.assertIsNone(first(AdaptiveTurn(),**other))
        with patch.dict('adaptive_combat.FRAIL',clear=True):            # before any attack of ours has been measured
            for kind in ('Scyther','Heracross'):
                self.assertTrue(first(AdaptiveTurn(),{(1,0):kind},turn=1))
                self.assertTrue(first(AdaptiveTurn(),{(1,0):kind},turn=1,bars=33))
                self.assertIsNone(first(AdaptiveTurn(),{(1,0):kind},turn=1,bars=29))
            self.assertIsNone(first(AdaptiveTurn(),{(1,0):'Vigoroth'},turn=1))
            self.assertIsNone(first(AdaptiveTurn(),{(1,0):'Vigoroth'},turn=2))
        action=AdaptiveTurn()
        action.poison_turn,action.poisoned['Scyther']=2,1
        self.assertIsNone(first(action,{(1,0):'Heracross'},turn=4))
        self.assertTrue(first(action,{(1,0):'Heracross'},turn=7))
        self.assertIsNone(first(action,{(1,0):'Scyther'},turn=7))
        self.assertTrue(first(action,{(1,0):'Scyther',(0,1):'Scyther'},turn=7))

    def test_a_pale_and_large_opponent_is_seen(self):
        """2026-12-24 04:26 to 04:34: a Chansey was found in 26 of 184 pictures, and five turns passed beside her."""
        import any_vision,campaign_battle,rare_look
        for name,spots in (("pale-shaded-tile",((510,234),)),("pale-open",((573,201),(571,219))),("pale-asleep",((540,277),))):
            frame=Image.open(Path(__file__).with_name("fixtures")/f"{name}.png").convert("RGB")
            frame.info["hud"]={"map":"Happy Forest"}
            found=rare_look.look(any_vision.Watch(),frame,campaign_battle.CASTER)
            for x,y in spots:
                self.assertTrue(any(abs(q["x"]-x)<=14 and abs(q["y"]-y)<=12 for q in found),(name,found))
            # She becomes a target, ours do not, and the check before every attack finds her again.
            foes=campaign_battle.adaptive_foes([dict(q,rare=True) for q in found],frame)
            x,y=spots[0]
            self.assertTrue(any(abs(q["x"]-x)<=14 and abs(q["y"]-y)<=12 for q in foes.values()),(name,foes))
            self.assertEqual(len(foes),len(spots),name)
            self.assertTrue(all(campaign_battle.hostile_appearance(frame,q) for q in foes.values()),name)
            # Some of her outline is pure black, which alone is enough to see her by now.
            with patch.object(rare_look,"pale_body",return_value=False), \
                    patch.object(rare_look,"black_lines",lambda patch_,seen:np.zeros_like(seen)):
                self.assertLess(len(rare_look.look(any_vision.Watch(),frame,campaign_battle.CASTER)),len(found))
        # Not without somebody missing, and never a rock, a painted tile or a number.
        yy,xx=np.mgrid[:40,:40]
        disc=(yy-20)**2+(xx-20)**2<=15**2; ring=disc&((yy-20)**2+(xx-20)**2>=13**2)
        def body(inside,rim):
            patch_=np.zeros((40,40,3),np.uint8); patch_[disc]=inside; patch_[ring]=rim
            return rare_look.pale_body(patch_,disc)
        self.assertTrue(body((248,208,208),(176,64,48)))
        self.assertFalse(body((88,184,160),(88,176,152)))
        self.assertFalse(body((205,99,104),(255,255,255)))

    def test_an_opponent_whose_tail_touches_a_stump_is_seen(self):
        """2026-12-24 07:21:16 and 07:21:32: two turns passed beside a Pachirisu in plain view."""
        import any_vision,campaign_battle,rare_look
        for name,tile in (("tail-on-stump-far",(0,-4)),("tail-on-stump",(0,-1))):
            frame=Image.open(Path(__file__).with_name("fixtures")/f"{name}.png").convert("RGB")
            frame.info["hud"]={"map":"Happy Forest"}
            foes=campaign_battle.adaptive_foes([dict(q,rare=True) for q in rare_look.look(any_vision.Watch(),frame,campaign_battle.CASTER)],frame)
            self.assertEqual(set(foes),{tile},name)
            self.assertTrue(campaign_battle.hostile_appearance(frame,foes[tile]),name)
            self.assertTrue(rare_look.LAST["bodies"])                                   # for the log
        # A stump alone stays a stump, and a body alone is not cut.
        patch_=np.zeros((60,60,3),np.uint8); body=np.zeros((60,60),bool); body[5:30,5:30]=True; patch_[body]=(120,176,224)
        self.assertIsNone(rare_look.without_scenery(patch_,body))
        with patch("any_vision.scenery_mask",side_effect=lambda pixels,_:np.ones(pixels.shape[:2],bool)):
            self.assertIsNone(rare_look.without_scenery(patch_,body))

    @patch.dict('adaptive_combat.FRAIL',dict.fromkeys(('Scyther','Heracross','Gloom'),10),clear=True)
    def test_the_partner_uses_the_attack_that_does_most(self):
        """2026-12-24 03:50 to 03:51: Scratch eight times on Scyther and Heracross, at 33 and 18 of 60, and Leech Life never."""
        import adaptive_combat as ac
        phase=SimpleNamespace(actor='ally',caster=lambda _:'Ally Paras')
        action=ac.AdaptiveTurn()
        scratch,leech=ac.Card(1,ac.SLOTS[1],'Scratch',3),ac.Card(3,ac.SLOTS[3],'Leech Life',5)
        spore=ac.Card(2,ac.SLOTS[2],'Stun Spore',5)
        def first(kind,health,pp=6,at=(1,0)):
            return [c.name for c in action.order_mate([scratch,spore,leech],{at},{at:kind}.get,phase,None,pp,health)]
        with patch.dict(ac.MATE_HITS,clear=True):
            # Nothing measured yet: the guide's power, the partner's own types and the target's types.
            self.assertEqual(first('Heracross',.55),['Leech Life','Stun Spore','Scratch'])
            self.assertEqual(first('Heracross',1.)[0],'Scratch')
            self.assertEqual(first('Vigoroth',1.)[0],'Leech Life')
            self.assertEqual(first('Vigoroth',1.,3)[0],'Leech Life')            # what it cannot pay for is left out elsewhere
            self.assertEqual(first('Heracross',.2,at=(2,0)),['Scratch','Stun Spore','Leech Life'])     # one reaches, no choice
            for loss in (14,17):
                action.note_mate('Ally Paras',leech,'Heracross',[60],[60-loss])
            for loss in (5,6,6):
                action.note_mate('Ally Paras',scratch,'Heracross',[60],[60-loss])
            action.note_mate('Ally Paras',scratch,'Heracross',[5],[])          # the end of a bar tells nothing
            self.assertEqual(ac.MATE_HITS['Ally Paras','scratch','Heracross'],[3,17])
            self.assertEqual(first('Heracross',1.)[0],'Leech Life')            # measured: 15 against 2 times 6
            action.misses_by_kind[3,'Heracross']=4
            self.assertEqual(first('Heracross',1.)[0],'Scratch')
            other=SimpleNamespace(actor='ally',caster=lambda _:'Ally Kricketot')
            self.assertEqual(ac.mate_strength('Ally Kricketot',[ac.Card(0,ac.SLOTS[0],'Attack',5),scratch],'Gloom',6,lambda _:1),{})
            self.assertEqual(action.order_mate([scratch,ac.Card(0,ac.SLOTS[0],'Attack',5)],{(1,0)},{}.get,other,None,6,1.)[0],scratch)

    def test_what_an_attack_really_took_counts_more_than_the_table(self):
        """2026-12-31: on Scyther a turn of plain Attack took 9, one Magical Leaf 14 and two Mega Drains 12, and it healed."""
        import tempfile
        from pathlib import Path
        import adaptive_combat as ac
        cards=[ac.Card(0,ac.SLOTS[0],'Attack',5,visible_type='???'),ac.Card(1,ac.SLOTS[1],'Magical Leaf',4,visible_type='Grass'),
               ac.Card(3,ac.SLOTS[3],'Mega Drain',3,visible_type='Grass')]
        table={'attack':50,'magicalleaf':90,'megadrain':150}
        frame=Image.new("RGB",(8,8)); frame.info["hud"]={"playerSpecies":"Roselia"}
        action=ac.AdaptiveTurn()
        def order(kind,hurt=False,pp=6):
            shown=action.own_turns(cards,{(1,0)},lambda _:kind,table,frame,pp)
            return [c.name for c in action.order_probes(cards,{(1,0)},lambda _:kind,table,hurt,shown)]
        with patch.dict(ac.MATE_HITS,clear=True), patch.object(ac,'HITS_FILE',None), \
                patch.object(ac.AdaptiveTurn,"known_offsets",return_value={(1,0)}):
            self.assertEqual(order('Scyther')[0],'Attack')                       # nothing seen yet: the table
            for card,losses in zip(cards,((9,11),(14,15),(6,7))):
                for loss in losses:
                    action.note_mate('me Roselia',card,'Scyther',[60],[60-loss])
            self.assertEqual(order('Scyther')[0],'Mega Drain')                   # 13, and a quarter more for the healing
            self.assertEqual(order('Scyther')[-1],'Attack')
            self.assertEqual(order('Scyther',pp=4)[0],'Magical Leaf')            # one Mega Drain only
            self.assertEqual(order('Gloom')[0],'Attack')                         # nobody has measured a Gloom
            for _ in range(2):
                action.note_mate('me Roselia',cards[2],'Gloom',[60],[53])
            self.assertEqual(ac.MATE_HITS['me Roselia','attack',None],[2,20])
            for _ in range(40):
                action.note_mate('me Roselia',cards[0],'Scyther',[60],[40])
            self.assertEqual(ac.MATE_HITS['me Roselia','attack','Scyther'][0],20)
            self.assertGreater(ac.MATE_HITS['me Roselia','attack','Scyther'][1]/20,18)       # we grew stronger
            with tempfile.TemporaryDirectory() as folder:
                path=Path(folder)/"hits.json"
                ac.remember_hits(path)
                action.note_mate('me Roselia',cards[0],'Heracross',[60],[52])
                known={entry:list(row) for entry,row in ac.MATE_HITS.items()}
                ac.HITS_FILE=None; ac.MATE_HITS.clear()
                ac.remember_hits(path)
                self.assertEqual(ac.MATE_HITS,known)
                path.write_text("nonsense",encoding="utf-8")
                ac.HITS_FILE=None; ac.MATE_HITS.clear()
                ac.remember_hits(path)
                self.assertEqual(ac.MATE_HITS,{})

    def test_one_measured_attack_sets_the_scale_for_the_others(self):
        import adaptive_combat as ac
        leech,scratch=ac.Card(1,ac.SLOTS[1],'Leech Life',5),ac.Card(3,ac.SLOTS[3],'Scratch',3)
        with patch.dict(ac.MATE_HITS,{('Ally Paras','leechlife','Scyther'):[5,100]},clear=True):
            turn=ac.mate_strength('Ally Paras',[leech,scratch],'Scyther',6,lambda c:.5 if c is leech else 1)
            self.assertEqual(turn['leechlife'],20)
            self.assertAlmostEqual(turn['scratch'],2*20*scratch.detail['power']/(leech.detail['power']*1.5*.5))

    def test_no_second_seed_on_the_same_one(self):
        """2026-12-24 03:49:59: Leech Seed on a Scyther that was losing health by it already."""
        import adaptive_combat as ac
        action=ac.AdaptiveTurn()
        one={(1,0):'Scyther',(0,1):'Heracross',(2,0):'Gloom'}
        ask=lambda kinds:{t for t in kinds if action.open_for_seed(t,set(kinds),kinds.get)}
        action.hear(['Wild Scyther used Leer'])
        self.assertEqual(ask(one),{(1,0),(0,1)})
        action.hear(['Wild Scyther used Leer','Ally Paras used Leech Seed','Wild Scyther has their life sapped!'])
        self.assertEqual(ask(one),{(0,1)})
        action.hear(['Wild Scyther has their life sapped!','Wild Heracross used Leer','Wild Scyther has their life sapped!'])
        self.assertEqual(ask({(1,0):'Scyther',(0,1):'Scyther'}),{(1,0),(0,1)})        # one of two: nobody knows which
        action.hear(['Wild Scyther has their life sapped!','Tester defeated Wild Scyther'])
        self.assertEqual(ask(one),{(1,0),(0,1)})

    def test_a_log_that_scrolled_on_completely_is_all_new(self):
        from turn_policy import changed_lines
        new=[f'line {i}' for i in range(8)]
        self.assertEqual(changed_lines(['older'],new),new)
        self.assertEqual(changed_lines(['older','line 0','line 1'],new),new[2:])
        self.assertEqual(changed_lines([],new),new[2:])

    def test_poison_that_left_the_log_before_our_turn(self):
        """2026-12-24 03:32: the line about Toxic was gone after the partner's turn, and the event about it ended the fight."""
        import adaptive_combat as ac
        cards=[ac.Card(3,ac.SLOTS[3],'Mega Drain',3,visible_type='Grass'),ac.Card(2,ac.SLOTS[2],'Toxic',6,visible_type='Poison')]
        second=['Tester used Toxic','Tester Badly Poisoned Wild Scyther!','Wild Scyther used Double Team',
                'Wild Scyther is hurt by the deadly poison for 3']
        third=second[2:]+['Ally Paras used Leech Seed','Wild Pachirisu used Growl',"Tester's Attack LOWERED by one stage",
                          'Wild Pachirisu used Growl',"Tester's Attack LOWERED by one stage",'Wild Pachirisu has their life sapped!']
        busy=third[2:]+['Wild Pachirisu used Growl','Wild Scyther used Leer']          # not even the damage is left
        for heard,last in ((False,third),(True,third),(True,busy)):
            with self.subTest(heard=heard,last=len(last)):
                action=ac.AdaptiveTurn()
                shown=[[]]
                phase=SimpleNamespace(actor='me',target_bar=lambda _:60,log=lambda _:shown[0],record=Mock(),
                                      afflicted=lambda _:{},maybe_copy=lambda _:False)
                kinds={(1,0):'Scyther',(0,2):'Pachirisu'}
                action.personal_turn=1
                self.assertEqual(action.poison_first(cards,set(kinds),phase,kinds.get,6)[0].name,'Toxic')
                action.poison_turn,action.toxic_open=1,('Scyther',1)
                if heard:
                    action.hear(second)
                shown[0]=last
                action.personal_turn=7
                action.poison_first(cards,set(kinds),phase,kinds.get,6)
                self.assertEqual(action.poisoned['Scyther'],1)
                self.assertNotIn((1,0),action.poison_targets)
                self.assertIsNone(action.toxic_open)
                phase.record.assert_not_called()

    def test_toxic_is_counted_by_what_the_game_writes(self):
        import adaptive_combat as ac
        cards=[ac.Card(3,ac.SLOTS[3],'Mega Drain',3,visible_type='Grass'),ac.Card(2,ac.SLOTS[2],'Toxic',6,visible_type='Poison')]
        action,log=ac.AdaptiveTurn(),['Wild Scyther used Leer']
        phase=SimpleNamespace(actor='me',target_bar=lambda _:60,log=lambda _:list(log),record=Mock(),bubbles={},copies=set())
        phase.afflicted=lambda _:phase.bubbles
        phase.maybe_copy=lambda tile:tile in phase.copies
        def first(kinds,turn):
            action.personal_turn=turn
            return action.poison_first(cards,set(kinds),phase,kinds.get,6)[0].name=='Toxic' and action.poison_targets
        two={(1,0):'Scyther',(0,1):'Scyther'}
        self.assertEqual(first(two,2),set(two))
        action.poison_turn,action.toxic_open=2,('Scyther',2)
        log.append('Tester used Toxic')                                 # and nothing else: it missed
        self.assertFalse(first(two,3))                                  # the card needs its time
        self.assertEqual(phase.record.call_args.args[0],'Toxic did not take hold')
        self.assertFalse(action.poison_works(two,two.get))
        self.assertEqual(first({(1,0):'Scyther'},7),{(1,0)})            # the same one again
        self.assertEqual(phase.record.call_args.kwargs,{'target':'Scyther'})
        action.poison_turn,action.toxic_open=7,('Scyther',7)
        log.extend(['Tester used Toxic','Tester Badly Poisoned Wild Scyther!'])
        self.assertFalse(first(two,8))
        self.assertEqual(action.poisoned['Scyther'],1)
        self.assertFalse(action.poison_works(two,two.get))
        self.assertTrue(action.poison_works({(1,0)},two.get))
        phase.bubbles={(1,0):'poisoned'}
        self.assertEqual(first(two,12),{(0,1)})                         # the bubble names the poisoned one
        phase.copies={(0,1)}
        self.assertFalse(first(two,12))                                 # that body may be one of Double Team's
        phase.copies,phase.bubbles=set(),{}
        log.extend(['Wild Scyther is hurt by the deadly poison for 4','Tester defeated Wild Scyther'])
        self.assertEqual(first({(0,1):'Scyther'},13),{(0,1)})           # the poisoned one is gone
        self.assertEqual(action.poisoned['Scyther'],0)

    def test_nobody_is_seen_in_the_turn_start_banner(self):
        """2026-12-23 21:27:08 and 21:19:43: she walked toward the banner's end, and toward a rock it cut in two."""
        def seen(name,extra=()):
            with Image.open(Path(__file__).parent/"fixtures"/(name+".png")) as image:
                frame=battle.daylight(image.convert("RGB"))
            frame.info["hud"]={"map":"Pinchin' Sands"}
            found=[*rare_look.look(battle.V.Watch(None),frame,battle.CASTER),*extra]
            return frame,battle.adaptive_foes(battle.clear_of_banner(frame,found),frame)
        frame,foes=seen("banner-over-a-rock")
        self.assertEqual(set(foes),{(3,-5),(5,-4),(6,-5)})
        end=dict(du=-4,dv=0,x=348,y=176,n=300,sig=[])
        frame,foes=seen("banner-over-an-opponent",[end])
        self.assertEqual(set(foes),{(1,-3)})                            # the other one is still under the banner
        boundary=battle.EncounterBoundary(lambda *a,**k:None)
        with patch.object(battle,"reds",return_value=[60,60]):
            self.assertTrue(boundary.hidden(1,"me",frame,foes))         # so no walk yet
        calm=frame.copy()
        calm.paste((224,200,136),(300,150,700,200))
        self.assertEqual(battle.clear_of_banner(calm,[end]),[end])

    def test_toxic_is_not_wasted_on_a_kind_that_falls_to_one_attack(self):
        """2026-12-23 11:13:22: a resisted Mega Drain for 3 PP beat Yanma. Toxic would have taken the whole turn."""
        import adaptive_combat as ac
        cards=[ac.Card(3,ac.SLOTS[3],'Mega Drain',3,visible_type='Grass'),ac.Card(2,ac.SLOTS[2],'Toxic',6,visible_type='Poison')]
        phase=SimpleNamespace(actor='me',target_bar=lambda _:60)
        with patch.dict(ac.FRAIL,clear=True):
            action=ac.AdaptiveTurn();action.personal_turn=2
            self.assertEqual([c.name for c in action.poison_first(cards,{(1,0)},phase,lambda _:'Vigoroth',6)],['Mega Drain'])
            action.note_hit('Vigoroth',[60,5],[60])               # the last bit of a bar tells nothing
            self.assertNotIn('Vigoroth',ac.FRAIL)
            action.note_hit('Vigoroth',[60,60],[60,49])
            self.assertEqual(action.poison_first(cards,{(1,0)},phase,lambda _:'Vigoroth',6)[0].name,'Toxic')
            action.note_hit('Yanma',[60,60,60],[60,60])
            self.assertEqual([c.name for c in action.poison_first(cards,{(1,0)},phase,lambda _:'Yanma',6)],['Mega Drain'])

    def test_colors_of_a_new_kind_are_learned_from_the_last_one_standing(self):
        import opponents
        scyther=[(8,8,8),(112,184,88),(72,128,56),(168,224,128),(232,232,208),(160,64,56)]
        with patch.dict(opponents.LOOKS,clear=True),patch.object(opponents,'FILE',None):
            self.assertIsNone(opponents.by_look(scyther))
            self.assertTrue(opponents.learn_look('Scyther',scyther))
            self.assertFalse(opponents.learn_look('Scyther',scyther))
            self.assertEqual(opponents.by_look([(120,184,88),(72,128,56),(168,216,128),(160,64,56)]),'Scyther')
            self.assertIsNone(opponents.by_look([(176,48,16),(216,96,32),(240,120,56),(216,192,104)]))

    def test_boss_is_seeded_first_and_not_again_at_once(self):
        from adaptive_combat import AdaptiveTurn
        cards=[SimpleNamespace(name=name) for name in ('Scratch','Leech Seed')]
        action,boss=AdaptiveTurn(),SimpleNamespace(strong=True)
        names=lambda *a:[card.name for card in action.seed_first(cards,*a)]
        self.assertEqual(names({(1,0)},boss)[0],'Leech Seed')
        self.assertEqual(names({(4,0)},boss)[0],'Scratch')
        self.assertEqual(names({(1,0)},SimpleNamespace())[0],'Scratch')
        action.seeded_turn=action.personal_turn
        self.assertEqual(names({(1,0)},boss)[0],'Scratch')

    def test_one_unclear_picture_does_not_cost_the_turn(self):
        from adaptive_combat import AdaptiveTurn,NO_VISIBLE_TARGET,LOOK_AGAIN
        action=AdaptiveTurn()
        now=battle.time.monotonic()
        action.end_reason,action.unseen=NO_VISIBLE_TARGET,(3,now)
        self.assertTrue(action.still_looking([1]))
        self.assertFalse(action.still_looking([]))
        action.unseen=3,now-LOOK_AGAIN-1
        self.assertFalse(action.still_looking([1]))

    def test_no_walk_while_the_turn_banner_hides_the_ground(self):
        """2026-12-30 11:01:36: a rock lay under it, and the walk ended behind that rock."""
        def seen(name):
            with Image.open(LEVELS/'fixtures'/name) as image:
                return image.convert('RGB')
        phase=SimpleNamespace(sheltered=lambda frame,tiles:set())
        banner,clear=seen('banner-over-a-rock.png'),seen('rock-on-sand.png')
        far,near={(0,-6):{}},{(1,0):{},(0,-6):{}}
        self.assertTrue(battle.walk_can_wait(banner,phase,far,3,1.))
        self.assertFalse(battle.walk_can_wait(banner,phase,near,3,1.))     # an attack from here needs no walk
        self.assertFalse(battle.walk_can_wait(banner,phase,far,3,3.5))     # never for long
        self.assertFalse(battle.walk_can_wait(banner,phase,far,0,1.))
        self.assertFalse(battle.walk_can_wait(clear,phase,far,3,1.))

    def test_the_turn_banner_hides_opponents_for_a_moment(self):
        with Image.open(LEVELS/'fixtures'/'turn-banner.png') as image:
            covered=image.convert('RGB')
        with Image.open(LEVELS/'fixtures'/'look-player.png') as image:
            clear=image.convert('RGB')
        self.assertTrue(battle.turn_banner(covered))
        self.assertFalse(battle.turn_banner(clear))
        fight=battle.EncounterBoundary(Mock())
        far,near=dict(du=4,dv=3),dict(du=1,dv=0)
        self.assertEqual(len(battle.reds(covered)),4)
        with patch.object(battle.time,'monotonic',side_effect=[10,12,12,16,20,22]):
            self.assertTrue(fight.hidden(3,'me',covered,{1:far}))
            self.assertTrue(fight.hidden(3,'me',covered,{1:far}))
            self.assertFalse(fight.hidden(3,'me',covered,{1:near}))
            self.assertFalse(fight.hidden(3,'me',covered,{1:far}))     # it never lasts that long
            self.assertTrue(fight.hidden(5,'me',clear,{}))
            self.assertFalse(fight.hidden(5,'me',clear,{}))

    def test_no_boost_while_a_near_opponent_may_be_hidden(self):
        from adaptive_combat import AdaptiveTurn,NO_HIGHLIGHTED_TARGET,LOOK_AGAIN
        action=AdaptiveTurn()
        action.end_reason=NO_HIGHLIGHTED_TARGET
        self.assertFalse(action.still_looking([1,2],1,True))       # the player fainted: the bars stand still
        self.assertTrue(action.still_looking([1,2],0,True))
        self.assertTrue(action.still_looking([1,2],1))
        self.assertFalse(action.still_looking([1,2],2))
        action.missing=action.personal_turn,battle.time.monotonic()-LOOK_AGAIN-1
        self.assertFalse(action.still_looking([1,2],1))

    def test_partner_finds_a_clear_line_past_our_own(self):
        from adaptive_combat import AdaptiveTurn
        cards=[SimpleNamespace(name='Scratch',intent='attack',cost=3,detail={'power':40},disabled=False),
               SimpleNamespace(name='Leech Seed',intent='enemy_status',cost=3,detail={},disabled=False)]
        seed={(u,v) for u in range(-3,4) for v in range(-3,4) if 0<abs(u)+abs(v)<=3}
        def go(foe,friend,mp=3):
            phase=SimpleNamespace(mp=lambda _:mp,own=lambda _:True,step=Mock(return_value=(0,True)),record=Mock(),friendly_tiles={friend})
            tiles=dict(movement=[dict(u=u,v=v,x=u,y=v) for u in range(-3,4) for v in range(-3,4)
                                 if 0<abs(u)+abs(v)<=mp and (u,v)!=friend])
            action=AdaptiveTurn(); action.known_offsets=lambda card:seed if card.name=='Leech Seed' else set()
            action.open_ranged_move(None,phase,tiles,{foe},cards,[{(1,0),(-1,0),(0,1),(0,-1)}])
            return phase.step.call_args.args[1] if phase.step.called else None,action.ranged_now
        step,_=go((0,-5),(0,-4),mp=4)
        self.assertIsNotNone(step)
        self.assertLessEqual(abs(step[0])+abs(-5-step[1]),3)
        self.assertNotEqual(step[0],0)                          # not in line behind the friend
        self.assertEqual(go((1,-2),(0,-1),mp=1),(None,True))    # already has a clear line
        self.assertEqual(go((0,-4),(3,3)),(None,False))         # a direct attack is one walk away

    def test_partner_with_its_points_spent_stays_where_an_attack_already_reaches(self):
        """2026-12-26 20:39:43: Parasect stepped right beside a Wartortle that Leech Life had just hit from two tiles away."""
        from adaptive_combat import AdaptiveTurn
        near={(1,0),(-1,0),(0,1),(0,-1)}
        life=near|{(0,-2),(0,2),(2,0),(-2,0),(1,1),(1,-1),(-1,1),(-1,-1)}
        def go(foe,friends=(),moves=(near,life)):
            action=AdaptiveTurn(); action.partner_tile=(0,0)
            action.equipped=[SimpleNamespace(name=str(i),intent='attack',cost=3,detail={'power':40},disabled=False,shape=s)
                             for i,s in enumerate(moves)]
            action.approach_offsets=lambda card:card.shape
            return action.next_turn_reach(SimpleNamespace(friendly_tiles=set(friends)|{(0,0)}),{},{foe})
        self.assertTrue(go((0,-2))[1])
        self.assertFalse(go((0,-2),friends=[(0,-1)])[1])            # one of ours stands in the line
        self.assertFalse(go((0,-3))[1])
        self.assertFalse(go((0,-2),moves=(near,))[1])               # with close moves alone it still walks up
        self.assertEqual(go((0,-3))[0],[near,life])

    def test_a_tile_behind_our_own_is_out_of_reach_when_the_way_around_is_too_long(self):
        blue=[dict(u=u,v=v) for u in range(-3,4) for v in range(-3,4) if 0<abs(u)+abs(v)<=3 and (u,v)!=(-1,0)]
        left={(p['u'],p['v']) for p in battle.walkable(blue,{(-1,0)})}
        self.assertNotIn((-3,0),left)
        self.assertNotIn((-2,0),left)
        self.assertIn((-2,-1),left)
        # Nobody seen there, but the game did not paint it either: something blocks it.
        self.assertEqual({(p['u'],p['v']) for p in battle.walkable(blue,set())},left)
        blue.append(dict(u=-1,v=0))
        self.assertEqual(len(battle.walkable(blue,set())),len(blue))

    def test_the_log_tells_why_a_blue_tile_with_an_attack_is_not_taken(self):
        # 2026-12-26 19:14:18: a tree on (-1,0), three steps left, and (-3,0) was blue. Around the tree it is five steps away.
        from adaptive_combat import AdaptiveTurn
        shape={(u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2}
        blue=[dict(u=u,v=v,x=u,y=v) for u in range(-3,4) for v in range(-3,4) if 0<abs(u)+abs(v)<=3]
        def go(tree):
            left=battle.walkable([p for p in blue if (p['u'],p['v']) not in tree],tree)
            far={(p['u'],p['v']) for p in blue}-tree-{(p['u'],p['v']) for p in left}
            phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,step=Mock(return_value=(0,True)),record=Mock(),friendly_tiles=set())
            AdaptiveTurn().walk_to_range(None,phase,dict(movement=left,solid=tree,too_far=far),{(-5,0)},[shape])
            return phase.step.call_args.args[1],{c.args[0]:c.kwargs for c in phase.record.call_args_list}
        step,log=go({(-1,0)})
        self.assertNotEqual(step,(-3,0))
        self.assertEqual(log['attack tiles out of reach']['tiles'],[(-3,0)])
        step,log=go(set())
        self.assertEqual(step,(-3,0))
        self.assertNotIn('attack tiles out of reach',log)

    def test_a_way_under_the_edge_of_a_crown_is_open(self):
        """2026-12-28 23:20:04: three blue tiles led straight past a tree to a tile from which a Gloom was in range. The crown
        covers most of the middle one, and the turn was lost. The same happened to Roselia nine seconds before."""
        frame=board('way-past-a-crown','Happy Forest')
        view=battle.adaptive_view(battle.V.Watch(None),{(-1,-4):dict(du=-1,dv=-4)},Mock(plain=0,unheard=[],unsafe=0),lambda _:0,
                                  actor='ally')
        tiles=view.footprint(frame,(480,256))
        self.assertIn((-1,-2),{(p['u'],p['v']) for p in tiles['movement']})
        self.assertNotIn((-1,-2),tiles['too_far'])
        with patch.object(battle,'tile_unseen',return_value=False):
            self.assertIn((-1,-2),view.footprint(frame,(480,256))['too_far'])
        self.assertNotIn((0,1),{(p['u'],p['v']) for p in tiles['movement']})          # the trunk itself
        from adaptive_combat import AdaptiveTurn
        phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,step=Mock(return_value=(0,True)),record=Mock(),friendly_tiles={(-1,1)})
        shape={(u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2}
        AdaptiveTurn().walk_to_range(frame,phase,tiles,{(-1,-4)},[shape])
        self.assertEqual(phase.step.call_args.args[1],(512,208))                      # and it is where Parasect goes

    def test_an_attack_tile_under_a_crown_is_reached_with_an_arrow_key(self):
        """2026-12-29 03:33:05: [4,6] was the only tile from which Parasect could have hit anybody, and a crown covered all of it."""
        from adaptive_combat import AdaptiveTurn
        frame=board('hidden-behind-tree','Happy Forest')
        event=Mock(plain=0,unheard=[],unsafe=0)
        view=battle.adaptive_view(battle.V.Watch(None),{(6,0):dict(du=6,dv=0)},event,lambda _:0)
        tiles=view.footprint(frame,(480,256))
        self.assertNotIn((3,0),{(p['u'],p['v']) for p in tiles['movement']})
        ways=view.hidden_steps(frame,tiles,3)
        self.assertEqual(ways[-1,0],('Left',None))
        name,near=ways[3,0]
        self.assertEqual((near[0]+battle.ARROWS[name][0],near[1]+battle.ARROWS[name][1]),(3,0))
        self.assertIn(near,{(p['u'],p['v']) for p in tiles['movement']})
        self.assertNotIn((3,0),view.hidden_steps(frame,tiles,2))                      # too far with two steps
        self.assertFalse(set(ways)&battle.trunks(frame))
        self.assertEqual(view.hidden_steps(frame,dict(tiles,aim=[dict(u=0,v=0)]),3),{})
        with patch.object(battle.play,'TABS',False):
            self.assertEqual(view.hidden_steps(frame,tiles,3),{})
        def go(foe,shape,mp=3,blocked=(),shown=tiles):
            action=AdaptiveTurn();action.blocked=set(blocked)
            phase=SimpleNamespace(mp=lambda _:mp,own=lambda _:True,step=Mock(return_value=(1,True)),key_step=Mock(return_value=(mp-1,True)),
                                  record=Mock(),friendly_tiles=set(),hidden_steps=view.hidden_steps)
            action.walk_to_range(frame,phase,shown,{foe},[shape])
            return phase
        phase=go((6,0),{(3,0)})                              # only from (3,0): first a click on the tile beside it
        point=next((p['x'],p['y']) for p in tiles['movement'] if (p['u'],p['v'])==near)
        self.assertEqual(phase.step.call_args.args[1],point)
        phase.key_step.assert_not_called()
        phase=go((-3,0),{(-2,0)})                            # right beside us: the key
        self.assertEqual(phase.key_step.call_args.args[1:],('Left',3))
        phase.step.assert_not_called()
        go((-3,0),{(-2,0)},blocked={(-1,0)}).key_step.assert_not_called()             # it did nothing a moment ago
        visible=next(p for p in tiles['movement'] if not p.get('covered'))
        phase=go((visible['u']+9,visible['v']),{(9,0),(10+visible['u'],visible['v'])})      # a tile in sight comes first
        phase.key_step.assert_not_called()

    def test_an_arrow_key_is_only_pressed_in_our_own_turn_with_no_card_open(self):
        frame=board('hidden-behind-tree','Happy Forest')
        for why,own,mp in ((None,True,3),('not our turn',False,3),('movement left differs',True,2)):
            event=Mock(plain=0,unheard=[],unsafe=0)
            with patch.object(battle,'turn_owner',return_value='me' if own else 'ally'),patch.object(battle.fast_io,'move') as move, \
                 patch.object(battle.level_badge,'mp_value',return_value=mp),patch.object(battle.play,'owns_turn',return_value=own):
                view=battle.adaptive_view(battle.V.Watch(None),{},event,lambda _:0,snap=lambda:frame)
                view.mp=lambda _:mp
                view.subject=lambda _:'one'
                view.press=move
                view.settle=None
                view.key_step(frame,'Left',3)
            self.assertEqual(move.call_count,int(why is None),why)
            if why:
                self.assertEqual(event.call_args.kwargs['reason'],why)

    def test_a_neighbor_no_click_reaches_does_not_stop_the_search(self):
        """2026-12-29 00:25:22: the Cherrim beside Parasect was under a crown, Ivysaur missing, and nobody looked behind the tree."""
        frame=board('cherrim-all-under-crown','Happy Forest')
        view=battle.adaptive_view(battle.V.Watch(None),{(-1,-3):dict(du=-1,dv=-3)},Mock(plain=0,unheard=[(514,192),(574,192)],unsafe=0),lambda _:0,
                                  actor='ally')
        self.assertEqual(view.sheltered(frame,{(-1,-3),(2,-3)}),{(-1,-3)})
        phase=SimpleNamespace(sheltered=lambda _,tiles:tiles&{(0,-1)})
        self.assertFalse(battle.within_reach(None,phase,{(0,-1):{},(3,-1):{}}))
        self.assertTrue(battle.within_reach(None,phase,{(0,-1):{},(1,-1):{}}))
        self.assertFalse(battle.within_reach(None,phase,{}))
        self.assertTrue(battle.within_reach(None,SimpleNamespace(),{(0,-1):{}}))

    def test_a_walk_that_only_comes_nearer_leaves_the_way_of_the_other_one_free(self):
        """2026-12-29 02:27:53: Roselia on [3,6], Parasect on [2,5], a Corphish on [1,1]. She stopped on [2,4]."""
        from adaptive_combat import AdaptiveTurn
        shape={(u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2}
        def go(friends,foe=(-2,-5)):
            blue=[dict(u=u,v=v,x=u,y=v) for u in range(-3,4) for v in range(-3,1) if 0<abs(u)+abs(v)<=3 and (u,v) not in friends]
            phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,step=Mock(return_value=(0,True)),record=Mock(),friendly_tiles=friends)
            AdaptiveTurn().walk_to_range(None,phase,dict(movement=blue,solid=set()),{foe},[shape])
            return phase.step.call_args.args[1]
        near=lambda tile:abs(tile[0]+2)+abs(tile[1]+5)
        step=go({(-1,-1)})
        self.assertEqual(near(step),4)                                          # as near as before
        self.assertGreater(abs(step[0]+1)+abs(step[1]+1)+near(step),5)          # but not between Parasect and the Corphish
        self.assertEqual(near(go(set())),4)
        self.assertEqual(go({(-1,-1)},(-2,-3)),go({(3,0)},(-2,-3)))             # an attack at once comes first

    def test_a_pebble_is_no_opponent(self):
        """2026-12-29 01:26:31: with a pebble taken for the second opponent, nobody waited for the banner that hid a Staryu."""
        for name,there in (('staryu-under-banner',{(5,-4),(1,0)}),('pebbles-on-sand',{(-1,-5),(3,-5),(-1,-1)}),
                           ('pebbles-in-evening-light',{(3,-5),(1,-1)})):
            frame=board(name,"Pinchin' Sands")
            look=lambda:{(q['du'],q['dv']) for q in battle.clear_of_banner(frame,rare_look.look(battle.V.Watch(None),frame,battle.CASTER))}
            self.assertEqual(look(),there,name)
            with patch.object(rare_look,'pebbles',return_value=False):
                self.assertGreater(len(look()),len(there),name)
        # The light remembered from another evening picture fits only roughly, and the result must not depend on it.
        import lighting
        for k,c in ((.8536517,(-.06,.037,0)),(.8480651,(.79,.438,.488)),(.8430651,(.79,.438,.488)),(.8480651,(1.99,1.638,1.688))):
            with patch.object(lighting,'_last',(k,np.array(c,np.float32))):
                frame=board('pebbles-in-evening-light',"Pinchin' Sands")
                self.assertAlmostEqual(lighting._last[0],.84814,4)
                self.assertEqual({(q['du'],q['dv']) for q in battle.clear_of_banner(frame,rare_look.look(battle.V.Watch(None),frame,battle.CASTER))},
                                 {(3,-5),(1,-1)},k)
        shades=np.repeat(rare_look.PEBBLES,12,axis=0)
        self.assertTrue(rare_look.pebbles(shades))
        self.assertFalse(rare_look.pebbles(np.concatenate([shades,np.full((14,3),16)])))        # a body has a dark outline
        self.assertFalse(rare_look.pebbles(np.repeat(shades,2,axis=0)))                         # and is larger

    def test_an_opponent_right_below_a_flower_bed_is_seen(self):
        """2026-12-28 23:33:58: more than half of the shape was flowers, so the Chikorita in it was left out and the turn lost."""
        frame=board('chikorita-below-flowers','Happy Forest')
        foes={(q['du'],q['dv']):q for q in rare_look.look(battle.V.Watch(None),frame,battle.CASTER)}
        self.assertIn((-2,0),foes)
        self.assertLess(max(foes[-2,0]['size']),30)
        with patch.object(rare_look,'beside_flowers',lambda _,sl,m:m):
            self.assertNotIn((-2,0),{(q['du'],q['dv']) for q in rare_look.look(battle.V.Watch(None),frame,battle.CASTER)})

    def test_a_rock_is_walked_around_and_blocks_the_line(self):
        # 2026-12-23 04:43:02: two tiles behind a rock was clicked with 3 steps left; the walk ended elsewhere.
        # 04:47:50: walked to the far side of a rock, where no attack could reach a Staryu with 1 health left.
        import battle_roles
        from adaptive_combat import AdaptiveTurn
        from lighting import STRONG
        frame=board('rock-on-sand',"Pinchin' Sands")
        solid=battle_roles.rocks(frame)
        self.assertEqual(solid,{(0,-1),(-3,-5),(-4,-1)})
        watch=battle.V.Watch(None); watch.objects(np.asarray(frame),battle.CASTER)
        blue=battle.analyse(frame,(480,256),tints=battle.V.tints(watch.floor),strong=STRONG)['movement']
        self.assertIn((0,-2),{(p['u'],p['v']) for p in blue})                    # the game does paint it
        for known in (solid,set()):                                               # also when no rock is recognized
            left={(p['u'],p['v']) for p in battle.walkable(blue,known)}
            self.assertNotIn((0,-2),left)
            self.assertIn((1,-2),left)
        # 05:03:30: with 4 steps the way around is just long enough on paper, and it ended a tile short.
        wide=[dict(u=u,v=v) for u in range(-4,5) for v in range(-4,5) if 0<abs(u)+abs(v)<=4]
        left={(p['u'],p['v']) for p in battle.walkable(wide,{(0,-1)})}
        self.assertNotIn((0,-2),left)
        self.assertLessEqual({(1,-2),(1,-3),(-2,-2)},left)
        # A tree can hide the paint of an open tile: what lies behind stays, marked as uncertain.
        kept={(p['u'],p['v']):p.get('covered') for p in battle.walkable(blue,set(),lambda tile:tile==(0,-1))}
        self.assertEqual((kept[0,-2],kept[1,-2]),(True,None))
        phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,step=Mock(return_value=(0,True)),record=Mock(),friendly_tiles=set())
        movement=[dict(u=u,v=v,x=u,y=v) for u in range(-3,4) for v in range(-3,4) if 0<abs(u)+abs(v)<=3 and (u,v)!=(3,1)]
        shape={(u,v) for u in range(-2,3) for v in range(-2,3) if 0<abs(u)+abs(v)<=2}
        self.assertTrue(AdaptiveTurn().walk_to_range(None,phase,dict(movement=movement,solid={(3,1)}),{(4,1)},[shape]))
        post=phase.step.call_args.args[1]
        self.assertTrue((4-post[0],1-post[1]) in shape and post[1]!=1,post)

    def test_a_move_around_the_caster_needs_somebody_next_to_it(self):
        from adaptive_combat import AdaptiveTurn,Card
        action=AdaptiveTurn()
        spore,seed=(Card(i,(0,0),name,3) for i,name in enumerate(('Stun Spore','Leech Seed')))
        self.assertTrue(action.around_caster(spore))
        self.assertFalse(action.around_caster(seed))
        boss=SimpleNamespace(strong=True,log=lambda _:())
        cards=[SimpleNamespace(name='Scratch',intent='attack'),spore]
        self.assertEqual(action.paralyze_first(cards,{(3,0)},boss,None)[0].name,'Scratch')
        self.assertEqual(action.weakened,set())
        self.assertEqual(action.paralyze_first(cards,{(1,0)},boss,None)[0].name,'Stun Spore')

    def test_a_single_target_move_does_not_wait_for_the_teammate(self):
        import adaptive_combat as A
        card=lambda name:A.Card(0,(0,0),name,3)
        for name in ('Scratch','Bug Bite','Attack','Slash','Leech Seed','Mega Drain','Absorb'):
            self.assertTrue(A.location_safe(card(name),set(),1),name)
            self.assertFalse(A.risks_ally(A.aim_shape(card(name)),(1,0),(0,0),set(),1),name)
            self.assertTrue(A.risks_ally(A.aim_shape(card(name)),(1,0),(0,0),{(1,0)},1),name)   # never one of ours
        for name in ('Struggle Bug','Rock Slide'):
            self.assertFalse(A.location_safe(card(name),set(),1),name)

    def test_moves_without_an_own_entry_are_used(self):
        import adaptive_combat as A
        card=lambda name:A.Card(0,(0,0),name,3)
        for name,intent in (('Stun Spore','enemy_status'),('Nasty Plot','self_boost'),('Synthesis','self_heal'),('Leech Seed','enemy_status')):
            self.assertEqual(card(name).intent,intent)
        self.assertTrue(A.can_select(card('Stun Spore'),False))
        for name in ('Solar Beam','Rock Slide','Icy Wind'):
            self.assertFalse(A.can_select(card(name),False))
            self.assertTrue(A.can_select(card(name),False,True))
            # Its size is unknown, so it keeps two tiles away from our own.
            self.assertTrue(A.risks_ally(A.aim_shape(card(name)),(0,-2),(0,0),{(1,-1)},1))
        self.assertFalse(A.can_select(card('Counter'),True,True))
        self.assertFalse(A.can_select(A.Card(0,(0,0),'Icy Wind',None),True,True))

    def test_boss_is_paralyzed_once(self):
        from adaptive_combat import AdaptiveTurn
        cards=[SimpleNamespace(name=name,intent='enemy_status') for name in ('Scratch','Leech Seed','Stun Spore')]
        lines=[]
        action,boss=AdaptiveTurn(),SimpleNamespace(strong=True,log=lambda _:lines)
        first=lambda phase=boss:action.paralyze_first(cards,{(1,0)},phase,None)[0].name
        self.assertEqual(first(SimpleNamespace(log=lambda _:lines)),'Scratch')
        self.assertEqual((first(),first()),('Stun Spore',)*2)
        lines.append('Ally Paras Paralyzed Wild Marill!')
        self.assertEqual(first(),'Stun Spore')
        lines[:]=['Ally Paras Paralyzed Boss Gyarados!']
        self.assertEqual(first(),'Scratch')
        lines.clear()
        action.personal_turn+=1
        self.assertEqual(first(),'Scratch')

    def test_partner_paralyzes_one_that_could_fell_it(self):
        from adaptive_combat import AdaptiveTurn
        cards=[SimpleNamespace(name=name,intent='enemy_status') for name in ('Scratch','Stun Spore')]
        lines=[]
        phase=SimpleNamespace(log=lambda _:lines,caster=lambda _:'Ally Paras')
        first=lambda action,kind,at=(1,0):action.paralyze_first(cards,{at},phase,None,lambda _:kind)[0].name
        self.assertEqual(first(AdaptiveTurn(),'Scyther'),'Stun Spore')
        for kind,at in (('Heracross',(1,0)),('Gloom',(1,0)),(None,(1,0)),('Scyther',(2,0))):
            self.assertEqual(first(AdaptiveTurn(),kind,at),'Scratch')
        action=AdaptiveTurn()
        names=[]
        for action.personal_turn in range(1,5):
            names.append(first(action,'Scyther'))
        self.assertEqual(names,['Stun Spore']*2+['Scratch']*2)
        lines.append('Ally Paras Paralyzed Wild Scyther!')
        self.assertEqual(first(AdaptiveTurn(),'Scyther'),'Scratch')

    def test_step_keeps_a_wounded_opponent_in_reach(self):
        from adaptive_combat import AdaptiveTurn
        foes={(3,0),(-3,0)}
        tiles=dict(movement=[dict(u=u,v=0,x=u,y=0) for u in (2,-2)])
        for wounded,step in (((3,0),2),((-3,0),-2)):
            phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,step=Mock(return_value=(1,True)),record=Mock(),
                                  target_bar=lambda foe,hurt=wounded:20 if foe==hurt else 60)
            self.assertTrue(AdaptiveTurn().walk_to_range(None,phase,tiles,foes,[{(1,0),(-1,0)}]))
            self.assertEqual(phase.step.call_args.args[1],(step,0))

    def test_won_fight_is_left_alone_while_the_game_closes_it(self):
        fight=battle.EncounterBoundary(Mock())
        team=[('green',None,54),('green',None,36)]
        foe=lambda hp:team+[('red',None,hp)]
        now=battle.time.monotonic()
        self.assertFalse(fight.advance(foe(4)))
        self.assertFalse(fight.closing(foe(4),[],now))
        fight('confirmed equipped move',before=[4],after=[])
        won=['1','Someone defeated Wild Qwilfish']
        self.assertTrue(fight.closing(team,won,now+5))
        self.assertTrue(fight.closing(foe(1),won,now+5))
        self.assertFalse(fight.closing(team,won,now+9))
        # No defeat message: the foe may still stand with an empty-looking bar.
        self.assertTrue(fight.closing(team,['It hit'],now+1))
        self.assertFalse(fight.closing(team,['It hit'],now+3))
        self.assertFalse(fight.advance(foe(1)))
        self.assertFalse(fight.closing(foe(60),won,now+1))
        self.assertTrue(fight.advance(foe(60)))

    def test_evolved_partner_is_told_from_the_opponent(self):
        from live_scene import binding
        with patch.object(battle.play,'TABS',True):
            for name,slot,tile in (('reef-parasect-partner',1,(0,-2)),('reef-parasect-player',0,(-1,-2))):
                frame=board(name,'Raging Caelum')
                roster=gauges(frame)
                greens=[face for side,face,_ in roster if side=='green']
                self.assertEqual(battle_roles.centered_party_slot(frame,greens),slot)
                seen=battle.rare_look.look(battle.V.Watch(None),frame,battle.CASTER)
                self.assertEqual(list(battle.adaptive_foes(seen,frame)),[tile])

    def test_teammate_on_the_next_tile_does_not_take_the_turn(self):
        frame=board('reef-teammate-beside','Raging Caelum')
        greens=[face for side,face,_ in gauges(frame) if side=='green']
        self.assertEqual([battle_roles.portrait_name(face) for face in greens],['roselia','paras'])
        self.assertEqual(battle_roles.centered_party_slot(frame,greens),0)

    def test_unfamiliar_teammate_is_learned_on_its_own_turn(self):
        """As if Parasect were not in the table: its first turn must teach its look."""
        def clear():
            battle_roles.LEARNED.clear();battle_roles._first_look.clear()
            battle_roles._portrait_palette.cache_clear();battle_roles._center_match.cache_clear()
        parasect='dd0a4ff706147e25d00f60797183ab4c6e06ad533a3f03cdf1fd4fb900120412'
        table={key:value for key,value in battle_roles.EXTRA_PALETTES.items() if key!=parasect}
        self.addCleanup(clear)
        with patch.object(battle.play,'TABS',True),patch.object(battle_roles,'EXTRA_PALETTES',table),patch('builtins.print'):
            clear()
            own=board('reef-parasect-partner','Raging Caelum')
            greens=[face for side,face,_ in gauges(own) if side=='green']
            slots=[]
            for at in (10.,10.4,11.2):
                own.info['captured']=at
                slots.append(battle_roles.centered_party_slot(own,greens))
            self.assertEqual(slots,[None,None,1])
            frame=board('reef-parasect-player','Raging Caelum')
            seen=battle.rare_look.look(battle.V.Watch(None),frame,battle.CASTER)
            self.assertEqual(list(battle.adaptive_foes(seen,frame)),[(-1,-2)])
            # An opponent's turn, without our countdown, teaches nothing.
            clear()
            own.paste((90,90,90),(376,468,585,574))
            for at in (20.,22.):
                own.info['captured']=at
                self.assertIsNone(battle_roles.centered_party_slot(own,greens))
            self.assertFalse(battle_roles.LEARNED)

    def test_battler_behind_a_teammates_status_bubble_keeps_its_turn(self):
        from live_scene import binding
        frame=board('reef-status-bubble','Raging Caelum')
        roster=gauges(frame)
        greens=[face for side,face,_ in roster if side=='green']
        self.assertIsNone(battle_roles._visible_party_slot(frame,greens))
        with patch.object(battle.play,'TABS',True):
            self.assertEqual(binding(frame,None,roster)[0],'me')
        # Without the teammate in plain sight the bubble proves nothing.
        frame.paste((136,224,160),(380,175,456,300))
        self.assertIsNone(battle_roles.centered_party_slot(frame,greens))

    def test_teammate_is_placed_by_sight_on_both_turns(self):
        with patch.object(battle.play,'TABS',True):
            for name,actor,tile in (('reef-pan-settled','ally',(1,0)),('reef-mate-adjacent','me',(0,-1))):
                frame,watch=self.looked(name)
                # A tile remembered from before the teammate moved is replaced.
                positions={'me':(0,0),'ally':(0,0)}
                self.assertEqual(battle.track_allies(watch,frame,actor,positions),({tile},1))

    def test_owner_change_within_a_turn_needs_more_than_one_picture(self):
        gate=SimpleNamespace(actor='me',ended=False,inactive=None)
        steady=battle.SteadyOwner()
        self.assertFalse(steady.accept('ally',gate,1.))
        self.assertTrue(steady.accept('me',gate,1.1))
        self.assertFalse(steady.accept('ally',gate,1.2))
        self.assertTrue(steady.accept('ally',gate,1.55))
        for change in (dict(ended=True),dict(inactive=.9)):
            handed=SimpleNamespace(**{**vars(gate),**change})
            self.assertTrue(battle.SteadyOwner().accept('ally',handed,1.))

    def test_unfamiliar_body_needs_fresh_pixels(self):
        frame=board('reef-clamperl','Coral Reef')
        foe=found(frame)[4,-3]
        empty=frame.copy()
        empty.info.update(frame.info)
        empty.paste((136,224,160),(foe['x']-26,foe['y']-30,foe['x']+27,foe['y']+20))
        self.assertFalse(battle_roles.lone_body(empty,foe))
        self.assertFalse(battle_roles.hostile_appearance(empty,dict(foe,lone=True)))

    def test_partner_is_never_an_unfamiliar_opponent(self):
        frame=board('reef-horsea-party','Coral Reef')
        self.assertEqual(set(found(frame)),{(0,-1)})
        watch=battle.V.Watch(None)
        ours=[foe for foe in rare_look.look(watch,frame,battle.CASTER)
              if (foe['du'],foe['dv'])!=(0,-1)]
        for foe in ours:
            self.assertFalse(battle_roles.lone_body(frame,foe),foe)

    def test_unknown_partner_species_blocks_guessing(self):
        frame=board('reef-horsea-party','Coral Reef')
        foe=found(frame)[0,-1]
        self.assertTrue(battle_roles.lone_body(frame,foe))
        with patch.object(battle_roles,'sprite_palette',unlisted):
            self.assertFalse(battle_roles.lone_body(frame,foe))

    def test_a_floating_magnemite_keeps_its_tile_while_it_pulls_its_magnets_up(self):
        """2026-12-27 21:48: [1,2], then [0,2], and Roselia walked to the wrong side of it."""
        places=[]
        for name in ('down','up'):
            foes=rare_look.look(battle.V.Watch(None),board(f'cave-magnemite-magnets-{name}','Glimmering Cave'),battle.CASTER)
            places.append(sorted((q['du'],q['dv']) for q in foes if q['n']<200))
        self.assertEqual(places,[[(1,-3)],[(1,-3)]])

    def test_body_is_moved_off_a_tile_beside_it(self):
        ox,oy=grid_origin(battle.CASTER)
        bird=dict(du=-1,dv=-1,x=ox-34,y=oy-41)
        rare_look.settle_tiles([bird],battle.CASTER)
        self.assertEqual((bird['du']-bird['dv']),-1)
        fine=dict(du=0,dv=-1,x=ox+30,y=oy-31)
        rare_look.settle_tiles([fine],battle.CASTER)
        self.assertEqual((fine['du'],fine['dv']),(0,-1))


class Cover(unittest.TestCase):
    def test_player_leaves_a_tree_that_hides_the_next_tile(self):
        frame=board('tree-cover','Blue Nest Pass')
        origin=grid_origin(battle.CASTER)
        tiles={(t['u'],t['v']):(t['x'],t['y'])
               for t in analyse(familiar_overlays(frame),origin)['movement']}
        self.assertTrue(tiles)
        covered=covered_sides(frame,{**tiles,(0,0):origin},
                              ground_colors(frame,list(tiles.values())[:4]),ignore={(0,0)})
        self.assertGreater(covered[0,0],0)
        sight=SightRecovery()
        sight.observe(True,new_turn=True)
        step=sight.leave_cover(covered)
        self.assertEqual(covered[step],0)
        self.assertIsNone(sight.leave_cover(covered),'one attempt per turn')

    def test_open_ground_or_a_visible_opponent_keeps_the_position(self):
        sight=SightRecovery()
        sight.observe(True,new_turn=True)
        self.assertIsNone(sight.leave_cover({(0,0):0,(1,0):0}))
        self.assertIsNone(sight.leave_cover({(0,0):2,(1,0):2}))
        sight.observe(True,opponents=((3,3),),new_turn=False)
        self.assertIsNone(sight.leave_cover({(0,0):2,(1,0):0}))

    def test_search_does_not_stop_after_two_turns(self):
        sight=SightRecovery()
        for turn in range(12):
            sight.observe(True,new_turn=True)
            step=sight.choose({(1,0),(0,1),(1,1)})
            self.assertEqual(step is not None,turn>=2,turn)
        sight.observe(True,opponents=((2,2),),new_turn=False)
        self.assertEqual(sight.remaining,0)


class PartnerBalance(unittest.TestCase):
    def test_leftover_is_ignored_until_the_panel_changes(self):
        # 6 and 1: 2026-12-23 23:21:07, 23:21:17 and 23:21:27, three turns lost.
        for leftover in (dict(pp=0,mp=3),dict(pp=2,mp=0),dict(pp=6,mp=0),dict(pp=6,mp=1),dict(pp=6,mp=2)):
            with self.subTest(leftover):
                balance=ac.PartnerBalance()
                balance.begin_turn()
                for _ in range(3):
                    shown=balance.correct(dict(leftover,name='Ally Paras'))
                    self.assertEqual(shown,dict(pp=6,name='Ally Paras'))
                spent=dict(pp=3,mp=4,name='Ally Paras')
                self.assertEqual(balance.correct(spent),spent)
                # The same numbers later in this turn are a real balance.
                self.assertEqual(balance.correct(leftover),leftover)

    def test_full_or_missing_panel_is_unchanged(self):
        balance=ac.PartnerBalance()
        balance.begin_turn()
        self.assertEqual(balance.correct({}),{})
        self.assertEqual(balance.correct(dict(pp=6,mp=4)),dict(pp=6,mp=4))
        self.assertEqual(balance.correct(dict(pp=0,mp=4)),dict(pp=0,mp=4))

    def test_painted_tiles_correct_the_steps_the_panel_shows(self):
        balance=ac.PartnerBalance()
        balance.begin_turn()
        self.assertEqual(balance.steps(4,lambda:0),4)                             # nothing painted yet
        self.assertEqual(balance.steps(4,lambda:3),3)
        self.assertEqual(balance.steps(4,lambda:0),3)                             # the paint is gone while he walks
        self.assertEqual(balance.steps(1,lambda:1),1)
        balance.begin_turn()
        self.assertEqual(balance.steps(3,lambda:3),3)

    def test_accepted_move_ends_the_correction(self):
        with patch.object(ac,'PARTNER_BALANCE',ac.PartnerBalance()) as balance:
            balance.begin_turn()
            self.assertEqual(balance.correct(dict(pp=3,mp=4)),dict(pp=6))
            ac.AdaptiveTurn().remember_pp_spend(6,3)
            self.assertEqual(balance.correct(dict(pp=3,mp=4)),dict(pp=3,mp=4))


class SlowCaptures(unittest.TestCase):
    def scenes(self,ages):
        now=[100.]
        tracker=SceneTracker(clock=lambda:now[0])
        holds=[]
        for age in ages:
            now[0]+=max(age,.2)+.05
            me=Detection((0,0),"friendly","me","me","me",True,"actor")
            tracker.update(captured=now[0]-age,window=1,area="Coral Reef",mode="battle",turn=1,owner="me",units=[me])
            holds.append(tracker.last.hold)
        return tracker,holds,now[0]

    def test_steadily_slow_pictures_still_allow_control(self):
        tracker,holds,now=self.scenes([.8]*6)
        self.assertEqual(holds[-2:],["",""])
        self.assertIsNotNone(ActionLease.issue(tracker.last))

    def test_one_late_picture_is_still_rejected(self):
        self.assertEqual(self.scenes([.15]*5+[.9])[1][-1],"stale")

    def test_very_old_pictures_never_grant_control(self):
        self.assertTrue(all(self.scenes([2.5]*8)[1]))


class ReefCounter(unittest.TestCase):
    def test_a_target_tile_under_a_tree_still_counts_as_painted(self):
        # 2026-12-23 04:22:45 to 04:23:26: five turns without an attack on a Kricketot at full health.
        frame=board('aim-under-tree','Bug Bite Forest')
        floor=np.array((88,144,0))
        def at(u,v): return 480+32*(u-v),256+16*(u+v)
        for shade in (floor,None):
            point=battle.painted(frame,*at(1,0),shade,familiar=True)
            self.assertIsNotNone(point)
            x,y=point[0]-at(1,0)[0],point[1]-at(1,0)[1]
            self.assertLessEqual(abs(x)/32+abs(y)/16,.88)           # inside this tile, not the next one
            for tile in ((1,1),(2,0),(1,-1),(0,2),(-1,-1),(-2,0)):
                self.assertIsNone(battle.painted(frame,*at(*tile),shade,familiar=True),tile)

    def test_a_ripple_in_the_sand_does_not_hide_the_opponent_from_the_last_check(self):
        # 2026-12-23 05:08:02 to 05:08:08: five attacks on a Wartortle in plain view, with 1 health left, were withheld.
        def load(name):
            frame=board(name,"Pinchin' Sands")
            frame.info['hud'].update(playerPartyIndex=0,playerSpecies='Roselia')
            face=np.asarray(frame.crop((837,132,858,152)))
            frame.info['_critical_bars']={1:('red',face.tobytes())}
            return frame
        plan,target=load('ripple-under-body'),load('ripple-target')
        with patch.object(battle.play,'TABS',True):
            foe=battle.equipped_targets(battle.V.Watch(None),plan,battle.play.state(plan,read_level=False),
                                        battle.rare_look.look(battle.V.Watch(None),plan,battle.CASTER))[1,0]
            self.assertLess(foe['y'],265)                                         # without the ripple below it
            self.assertTrue(battle.exact_occupant(target,foe,battle.CASTER,lambda _:True))
            self.assertFalse(battle.exact_occupant(target,dict(foe,du=0,dv=1),battle.CASTER,lambda _:True))
            self.assertFalse(battle.exact_occupant(target,dict(foe,du=2,dv=0,x=540),battle.CASTER,lambda _:True))

    def test_a_ripple_in_the_sand_is_not_part_of_the_body_above_it(self):
        # 2026-12-23 06:00: with it the Staryu's feet lay on our Roselia, and our partner beside it walked away.
        frame=board('ripple-below-staryu',"Pinchin' Sands")
        frame.info['hud'].update(playerPartyIndex=0,playerSpecies='Roselia')
        with patch.object(battle.play,'TABS',True):
            watch=battle.V.Watch(None)
            seen=battle.equipped_targets(watch,frame,battle.play.state(frame,read_level=False),battle.rare_look.look(watch,frame,battle.CASTER))
        self.assertEqual(set(seen),{(0,-1),(2,-1)})

    def test_white_claws_do_not_tie_an_opponent_to_our_partner(self):
        # 2026-12-23 04:22: the mark of a lasting effect joined both into one shape, and the opponent was not seen.
        frame=board('claws-between','Bug Bite Forest')
        frame.info['hud'].update(playerPartyIndex=0,playerSpecies='Roselia')
        with patch.object(battle.play,'TABS',True):
            watch=battle.V.Watch(battle.V.FOREST)
            seen=battle.equipped_targets(watch,frame,battle.play.state(frame,read_level=False),watch.look(frame,battle.CASTER))
        self.assertEqual(set(seen),{(-3,-2),(1,0),(2,0)})

    def test_partner_without_a_readable_step_count_is_planned_from_the_paint(self):
        # 2026-12-23 05:04: a painted tile out of reach asked for the count, which was read from the painted tiles.
        frame=board('aim-under-tree','Bug Bite Forest')
        watch=battle.V.Watch(None); watch.floor=np.array((88,144,0))
        blue=[dict(u=u,v=0,x=480+32*u,y=256+16*u) for u in (1,3)]
        for panel in (None,([(10,6,"Ally Paras")],None)):
            with patch.object(battle,'analyse',lambda *a,**k:dict(movement=[dict(p) for p in blue],aim=[])), \
                    patch.object(battle,'canopy_at',lambda *a:False), patch.object(battle,'panel_for',lambda f:panel):
                phase=battle.adaptive_view(watch,{},lambda *a,**k:None,lambda _:0,snap=lambda:frame,actor='ally')
                self.assertEqual(phase.mp(frame),1)
                tiles=phase.footprint(frame,grid_origin(battle.CASTER))
                self.assertEqual([(p['u'],p['v']) for p in tiles['movement']],[(1,0)])

    def test_a_tree_trunk_is_nobody(self):
        # 2026-12-26 19:27:10: the open tree on (-1,0) counted as the missing opponent, and three cards were opened for it.
        from PIL import Image
        frame=Image.new('RGB',(960,608)); frame.info['trunks']={(-1,0)}
        foes=[dict(du=-1,dv=0),dict(du=3,dv=0)]
        with patch.object(battle.play,'TABS',True):
            self.assertEqual(battle.off_the_trunks(frame,foes),foes[1:])
            self.assertIsNone(battle.off_the_trunks(frame,None))

    def test_two_looks_at_a_crown_are_enough_to_end_the_turn(self):
        # 2026-12-26 19:27:47: the same answer was asked for four times, and the turn took ten seconds.
        from adaptive_combat import NO_HIGHLIGHTED_TARGET
        frame,asked=object(),[]
        phase=SimpleNamespace(capture=lambda:frame,mp=lambda _:3,pp=lambda _:6,subject=lambda _:'me')
        action=SimpleNamespace(end_reason=NO_HIGHLIGHTED_TARGET,turn=3,under_crown={(3,3):1},ready_to_end=lambda *_:True)
        with patch.object(battle,'retry_attack_before_pass',side_effect=lambda *a:asked.append(1) or True):
            self.assertIsNone(battle.finish_turn_frame(action,phase,None,None))
            action.under_crown={(3,3):2}
            self.assertIs(battle.finish_turn_frame(action,phase,None,None),frame)
            action.under_crown={(3,2):2}                          # after a walk everything is looked at again
            self.assertIsNone(battle.finish_turn_frame(action,phase,None,None))
        self.assertEqual(len(asked),2)

    def test_a_dropped_plan_says_why_and_where(self):
        said=[]
        event=battle.EncounterBoundary(lambda name,**data:said.append((name,data)))
        event.step="start of the turn"
        try:
            raise battle.CombatRecheck("actor-changed")
        except battle.CombatRecheck as why:
            event.started_over(4,'ally',why)
        name,data=said[-1]
        self.assertEqual((name,data['n'],data['who'],data['reason'],data['step']),
                         ("plan started over",4,'ally',"actor-changed","start of the turn"))
        self.assertIn('test_a_dropped_plan_says_why_and_where',data['where'][-1])

    def test_an_error_while_planning_leads_to_a_simpler_plan(self):
        said=[]
        event=battle.EncounterBoundary(lambda name,**data:said.append((name,data)))
        frame=board('aim-under-tree','Bug Bite Forest')
        watch=battle.V.Watch(None); watch.floor=np.array((88,144,0))
        blue=[dict(u=u,v=0,x=480+32*u,y=256+16*u) for u in (1,2)]
        def walk():
            with patch.object(battle,'analyse',lambda *a,**k:dict(movement=[dict(p) for p in blue],aim=[])):
                view=battle.adaptive_view(watch,{},event,lambda _:0,snap=lambda:frame)
                return len(view.footprint(frame,grid_origin(battle.CASTER))['movement'])
        self.assertTrue(event.plan_failed(3,'ally',KeyError('x'),watch))
        with patch.object(battle,'walkable',side_effect=RecursionError):
            self.assertEqual(walk(),2)
            self.assertTrue(event.plan_failed(3,'ally',KeyError('x'),watch))
            self.assertEqual(walk(),0)
        self.assertIn("KeyError",said[0][1]["where"])
        self.assertTrue(event.plan_failed(3,'ally',KeyError('x'),watch))
        self.assertFalse(event.plan_failed(3,'ally',KeyError('x'),watch))
        event("turn",n=4)
        self.assertEqual(event.plain,0)
        self.assertFalse(issubclass(battle.CombatRecheck,battle.PLAN_ERRORS))

    def test_the_covered_target_reaches_the_attack_list(self):
        frame=board('aim-under-tree','Bug Bite Forest')
        watch=battle.V.Watch(None); watch.floor=np.array((88,144,0))
        foes={(1,0):dict(du=1,dv=0,x=508,y=264,sig=[])}
        phase=battle.adaptive_view(watch,foes,lambda *a,**k:None,lambda _:0,snap=lambda:frame,actor='ally')
        aim={(p['u'],p['v']) for p in phase.footprint(frame,grid_origin(battle.CASTER))['aim']}
        self.assertEqual(aim,{(-1,0),(0,-1),(0,1),(1,0)})
        phase=battle.adaptive_view(watch,{(1,1):foes[1,0]},lambda *a,**k:None,lambda _:0,snap=lambda:frame,actor='ally')
        self.assertNotIn((1,1),{(p['u'],p['v']) for p in phase.footprint(frame,grid_origin(battle.CASTER))['aim']})

    def test_the_one_behind_a_tree_is_known_by_the_other_in_plain_view(self):
        # 2026-12-23 04:17 to 04:21: "ended a turn nobody could be matched to". The panel still says Paras.
        panel=([(10,6,"Ally Paras"),(181,28,"6"),(227,45,"3"),(10,66,"Scratch PP 3")],None)
        for name,owner in (('partner-under-tree','ally'),('main-under-tree','me')):
            with Image.open(LEVELS/'fixtures'/f'{name}.png') as image:
                frame=image.convert('RGB')
            frame.info['hud']=dict(map='Bug Bite Forest',playerPartyIndex=0,playerSpecies='Roselia',pp=6,mp=3,hp=82)
            self.assertEqual(binding(frame,panel,gauges(frame))[0],owner)
        own=([(10,6,"Ally Roselia"),(181,28,"6"),(227,45,"3")],None)
        self.assertEqual(binding(frame,own,gauges(frame)),("",""))

    def test_a_walk_avoids_standing_behind_a_tree(self):
        with Image.open(LEVELS/'fixtures/partner-under-tree.png') as image:
            frame=image.convert('RGB')
        frame.info['hud']=dict(map='Bug Bite Forest')
        self.assertTrue(battle_roles.canopy_at(frame,476,241))
        self.assertFalse(battle_roles.canopy_at(frame,476+64,241))
        steps=[]
        phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,record=Mock(),friendly_tiles=set(),
                              step=lambda f,p,mp:(steps.append(p),(1,True))[1])
        def go(*covered):
            tiles=dict(movement=[dict(u=u,v=v,x=u,y=v,covered=(u,v) in covered) for u,v in ((2,0),(1,1),(1,0))])
            ac.AdaptiveTurn().walk_to_range(None,phase,tiles,{(3,0)},[{(1,0),(0,1),(2,0),(1,1)}])
            return steps.pop()
        first=go()
        self.assertNotEqual(go(first),first)

    def test_krabby_is_seen_when_everyone_shares_its_black_outline(self):
        # 2026-12-22 21:57:14: alive in plain view beside Parasect, and three turns in a row passed without an attack.
        frame=board('krabby-on-sand',"Pinchin' Sands")
        self.assertIn((-1,0),[(q['du'],q['dv']) for q in rare_look.look(battle.V.Watch(None),frame,battle.CASTER)])
        self.assertEqual(set(found(frame)),{(-1,0)})

    def test_extra_knockouts_are_complete(self):
        page='Wave Rider Shut down 4 Remoraids! Kill Count: Remoraid {}/4'
        self.assertEqual([coral_reef.counter([page.format(n)]) for n in (0,3,4,6,12)],[0,3,4,4,4])
        self.assertIsNone(coral_reef.counter(['Wave Rider']))


if __name__=='__main__':
    unittest.main()
