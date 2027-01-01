"""No live client or input. Fixtures are native crops with both logs removed."""
from pathlib import Path
import os
import sys
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image

LEVELS=Path(__file__).resolve().parent
sys.path[:0]=[str(LEVELS),str(LEVELS.parent/'level-run')]
os.environ['PZ_CLIENT']='tabs'
import campaign_battle as battle
from battle_roles import active_actor,field_portrait,hostile_appearance
from combat_identity import PlayerIdentity
from forest_priority import player_health
from live_scene import binding,snapshot
from move_index import index
from precise_hit import gauges
from scene_state import SceneTracker,ActionLease


def board(name,**hud):
    with Image.open(LEVELS/'fixtures'/f'{name}.png') as image:
        frame=image.convert('RGB')
    frame.info.update(hud={'combatProfile':True,'map':'Bug Bite Forest',**hud})
    return frame


def targets(frame,watch=None):
    watch=watch or battle.V.Watch(battle.V.FOREST)
    return battle.equipped_targets(watch,frame,battle.play.state(frame,read_level=False),
                                   watch.look(frame,battle.CASTER))


class TeamIdentity(unittest.TestCase):
    def test_wild_paras_only_when_friendly_lookalike_is_visibly_centered(self):
        frame=board('team-paras',playerPartyIndex=0)
        self.assertEqual(battle.turn_owner(frame,panel=True),'ally')
        self.assertEqual(set(targets(frame)),{(-1,0)})
        # Two otherwise identical candidates on the player's turn. Neither
        # one is conclusively wild without a separate team cue.
        ambiguous=board('two-paras',playerPartyIndex=0)
        self.assertEqual(battle.turn_owner(ambiguous,panel=True),'me')
        self.assertEqual(targets(ambiguous),{})

    def test_lost_body_or_camera_cannot_reuse_a_signature(self):
        for name,tile in [('team-paras',(-1,0)),('ledyba-party',(3,0))]:
            frame=board(name,playerPartyIndex=0)
            foe=targets(frame)[tile]
            x,y=foe['x'],foe['y']
            empty=frame.copy()
            empty.paste((88,144,0),(x-14,y-12,x+15,y+13))
            self.assertFalse(hostile_appearance(empty,foe))
            hidden=frame.copy()
            hidden.paste((88,144,0),(455,215,502,256))
            self.assertIsNone(battle.turn_owner(hidden,panel=True))
            if name=='team-paras':
                self.assertFalse(hostile_appearance(hidden,foe))

    def test_split_team_rattata_must_stay_disambiguated_through_hover(self):
        # Replay a synthetic handoff using the real Rattata pixels. Replace
        # one fish's gauge and body. The friendly Rattata now acts at (0,0).
        frame=board('nincada-party',playerPartyIndex=1)
        frame.paste(Image.fromarray(field_portrait('wild_rattata')),(837,164))
        frame.paste((224,200,136),(495,216,524,240))
        frame.paste(frame.crop((527,229,554,251)),(463,229))
        state=battle.play.state(frame,read_level=False)
        self.assertEqual(state['redOnlyRattata'],0)
        self.assertEqual(battle.turn_owner(frame,panel=True),'ally')
        visible=battle.local_foes(frame,state)
        self.assertNotIn((0,0),visible)
        foe=visible[(1,-1)]
        self.assertEqual(foe['kind'],'wild_rattata')
        self.assertTrue(battle.same_occupant(frame,foe,battle.CASTER,None,False))
        frame.paste((224,200,136),(463,229,490,251))
        self.assertFalse(battle.same_occupant(frame,foe,battle.CASTER,None,False))

    def test_stale_floor_reacquired_from_forest_interior(self):
        frame=board('ledyba-party',playerPartyIndex=0)
        watch=battle.V.Watch(battle.V.FOREST)
        watch.floor=np.array([224,200,136])
        self.assertEqual(set(targets(frame,watch)),{(3,0)})
        self.assertEqual(tuple(watch.floor),(88,144,0))

    def test_reverse_roster_binds_by_name_without_assuming_slot_zero(self):
        frame=board('nincada-party')
        roster=gauges(frame)
        self.assertIsNone(active_actor(frame,True,roster))
        self.assertIsNone(battle.turn_owner(frame,panel=True))
        self.assertIsNone(battle.turn_owner(frame,panel=False))
        panel=([(10,6,'Little Rattie')],None)
        self.assertEqual(binding(frame,panel,roster)[0],'me')
        self.assertEqual(frame.info['hud']['playerPartyIndex'],1)
        self.assertEqual(battle.turn_owner(frame,panel=True),'me')
        self.assertEqual(set(battle.local_foes(frame,battle.play.state(frame,False))),
                         {(0,-1),(2,-1),(2,0)})
        frame.info['hud']['turnRole']='ally'
        self.assertIsNone(battle.turn_owner(frame,panel=True))

    def test_a_restart_in_mid_fight_still_knows_which_bar_is_ours(self):
        """2026-12-23 15:09:59: Roselia stood in plain sight, but nobody knew her bar, and her turn ran out."""
        def seen(identity,**hud):
            frame=board('joined-in-mid-turn',map='Happy Forest',hp=93,level=42,**hud)
            frame.info.update(captured=1.,game_window_active=True)
            identity.observe(frame)
            return frame
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/'profile.json'
            before=PlayerIdentity('s',path)
            before.remember('Roselia')
            self.assertEqual(seen(before).info['hud']['playerPartyIndex'],0)
            before.remember(None)                       # the map picture was unclear as the fight ended
            PlayerIdentity('s',path).publish({'species':None})     # another process of ours writes the same file
            after=seen(PlayerIdentity('s',path))
            self.assertEqual(after.info['hud'].get('playerPartyIndex'),0)
            with patch.object(battle.play,'owns_turn',return_value=True):
                self.assertEqual(binding(after,False,gauges(after))[0],'me')
            swapped=PlayerIdentity('s',path)
            self.assertTrue(swapped.wrong_battler(seen(swapped)))        # the game says it is the other one's turn
            self.assertEqual(seen(PlayerIdentity('s',path)).info['hud'].get('playerPartyIndex'),1)
            # Every start of the trainer is a session of its own: 2026-12-24 12:53:23.
            self.assertEqual(seen(PlayerIdentity('the next start',path)).info['hud'].get('playerPartyIndex'),1)
            before=PlayerIdentity('s',path)
            before.remember('Roselia')
            seen(before)
            seen(PlayerIdentity('s',path),chooser=True)
            self.assertIsNone(seen(PlayerIdentity('s',path)).info['hud'].get('playerPartyIndex'))

    def test_the_one_behind_a_crown_acts_and_attacks(self):
        """2026-12-23 15:25 to 15:28: Parasect stood behind a tree in Happy Forest and lost six turns, four of them with a
        card open and three opponents beside him."""
        import live_scene
        import rare_look
        panel=([(10,6,'Ally Paras'),(181,28,'6'),(227,45,'3'),(10,66,'Leech Life PP 5')],None)
        for name,mate,expected in (('hidden-by-a-crown',(2,-2),{(1,-2),(-3,-4),(2,-3)}),
                                   ('hidden-among-three',(2,0),{(-1,0),(0,-1),(1,0)})):
            frame=board(name,playerPartyIndex=0,playerSpecies='Roselia',map='Happy Forest',hp=62)
            live_scene.PLACES.clear()
            with self.subTest(name=name),patch.object(battle,'panel_for',lambda f:panel), \
                    patch.object(battle,'panel_ready',lambda f:True):
                self.assertEqual(battle.turn_owner(frame),'ally')
                watch=battle.V.Watch(None)
                foes=rare_look.look(watch,frame,battle.CASTER)
                self.assertEqual(battle.track_allies(watch,frame,'ally',live_scene.PLACES),({mate},1))
                self.assertEqual(live_scene.PLACES['ally'],(5,7))
                self.assertEqual(set(battle.adaptive_foes([q for q in foes if (q['du'],q['dv'])!=mate],frame)),expected)
                # Now somebody hides Roselia too. Both still stand where they were last seen.
                both=frame.copy()
                both.info['hud']=dict(frame.info['hud'])
                x,y=476+32*(mate[0]-mate[1]),241+16*(mate[0]+mate[1])
                both.paste((80,184,24),(x-18,y-22,x+19,y+19))
                self.assertEqual(battle.turn_owner(both),'ally')
                self.assertEqual(both.info['hud']['occludedMainTile'],mate)
                live_scene.PLACES.clear()
                self.assertIsNone(battle.turn_owner(both))
                live_scene.PLACES.update(me=(5,7),ally=(1,1))
                self.assertEqual(battle.turn_owner(both),'me')
                live_scene.PLACES.clear()

    def test_a_bubble_of_a_neighbor_does_not_hide_who_acts(self):
        """2026-12-23 23:43:52: the bubble of the Heracross beside her covered Roselia, and a turn with 6 PP ran out."""
        import live_scene
        def owner(panel=False,places=(),**hud):
            frame=battle.daylight(board('bubble-over-our-own',map='Happy Forest'))
            frame.info['hud']={'combatProfile':True,'map':'Happy Forest','playerPartyIndex':0,**hud}
            with patch.dict(live_scene.PLACES,dict(places),clear=True):
                return binding(frame,panel,gauges(frame))[0]
        here,there=(8,7),(5,6)
        self.assertEqual(owner(places={'me':here,'ally':there}),'me')
        self.assertEqual(owner(places={'me':here,'ally':there},lookRole='me'),'me')
        self.assertEqual(owner(True,{'ally':here,'me':there}),'ally')
        self.assertEqual(owner(False,{'ally':here,'me':there}),'')              # his panel is not open
        self.assertEqual(owner(places={'me':here,'ally':there},lookRole='ally'),'me')   # the tile and the visible partner outweigh colors beside a bubble
        self.assertEqual(owner(places={'me':here,'ally':there},turnRole='ally'),'')
        self.assertEqual(owner(places={'me':here,'ally':there},chooser=True),'')
        self.assertEqual(owner(),'me')                                          # Parasect stands in plain sight elsewhere
        self.assertEqual(owner(lookRole='me'),'me')

    def test_partial_or_duplicate_party_is_not_a_switch(self):
        frame=board('team-paras',playerPartyIndex=0)
        roster=gauges(frame)
        self.assertFalse(binding(frame,True,[roster[0],roster[0],roster[2]])[0])
        frame.info['hud']['playerRosterMissing']=True
        self.assertFalse(binding(frame,True,roster[1:])[0])

    def test_health_follows_bound_owner_when_roselia_is_the_partner(self):
        frame=board('team-paras',playerPartyIndex=1)
        self.assertAlmostEqual(player_health(frame,gauges),16/60)
        frame.info['hud']={'combatProfile':True,'health':.2}
        self.assertEqual(player_health(frame,gauges),.2)

    def test_chooser_revokes_identity_in_worker_and_shared_session(self):
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'profile.json'
            observer=PlayerIdentity('a',path)
            observer.remember('Nincada')
            observer.share_solo_entry(gauges(board('nincada-party'))[1][1])
            chooser=board('nincada-party',chooser=True,playerPartyIndex=1,playerSpecies='Nincada')
            observer.observe(chooser)
            self.assertNotIn('playerPartyIndex',chooser.info['hud'])
            self.assertIsNone(observer.remembered())
            self.assertEqual(PlayerIdentity('a',path).saved(),{'species':None,'session':'a'})

    def test_real_team_target_must_survive_two_frames_and_final_capture(self):
        frame=board('team-paras',playerPartyIndex=0)
        team=targets(frame)
        now=10.
        tracker=SceneTracker(clock=lambda:now)
        panel=([(10,6,'Ally Paras'),(181,28,'6'),(227,45,'4')],None)
        def read(image):
            nonlocal now
            now+=.04
            image.info['captured']=now
            return snapshot(tracker,image,index(),window='team',turn=3,panel=panel,targets=team)[0]
        self.assertTrue(read(frame).hold)
        current=read(frame)
        self.assertEqual(current.owner,'ally')
        self.assertEqual(current.at((-1,0)).unit.side,'hostile')
        lease=ActionLease.issue(current,target=(-1,0))
        absent=frame.copy()
        absent.paste((88,144,0),(428,215,462,244))
        latest=read(absent)
        self.assertEqual(lease.check(latest,latest.captured),'target-changed')

    def test_field_colors_transfer_to_new_worker_only_with_same_session(self):
        palette=[(190,64,30),(162,48,12),(244,186,38)]
        face=np.zeros((20,21,3),dtype=np.uint8)
        for i,color in enumerate(palette):
            face[3+i*4:7+i*4,4:16]=color
        field=Image.new('RGB',(960,608))
        field.paste(Image.fromarray(face),(466,231))
        field.info['hud']={'map':'Mellow Meadow'}
        partner=np.zeros_like(face)
        partner[3:17,4:16]=(58,162,186)
        party=[('green',partner,60),('green',face,60)]
        with tempfile.TemporaryDirectory() as root:
            path=Path(root)/'profile.json'
            observer=PlayerIdentity('a',path)
            with patch('combat_identity.gauges',return_value=[]):
                observer.observe(field)
                observer.observe(field)
            with patch('combat_identity.gauges',return_value=party):
                own=board('nincada-party')
                PlayerIdentity('a',path).observe(own)
                self.assertEqual(own.info['hud']['playerPartyIndex'],1)
                other=board('nincada-party')
                PlayerIdentity('b',path).observe(other)
                self.assertNotIn('playerPartyIndex',other.info['hud'])


if __name__=='__main__':
    unittest.main(verbosity=2)
