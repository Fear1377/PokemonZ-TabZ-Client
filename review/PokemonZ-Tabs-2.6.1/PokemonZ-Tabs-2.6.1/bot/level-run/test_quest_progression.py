"""No host or real input. Replay the map, story state, healer and field decisions."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import time
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import numpy as np
from PIL import Image

os.environ["PZ_CLIENT"]="tabs"
import campaign as game
from campaign_state import QuestState, STAGES
import field_control
import seek
import tab_train

HERE=Path(__file__).resolve().parent


def field(area=game.PASS, **hud):
    image=Image.new("RGB",(960,608),(80,184,24))
    image.info.update(hud=dict(map=area,combatSession="fixture",level=12,hp=34,pp=6,mp=3,**hud),
                      captured=time.monotonic())
    return image


class QuestProgression(unittest.TestCase):
    def setUp(self):
        folder=TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path=Path(folder.name)
        self.game=game.Campaign.__new__(game.Campaign)
        self.game.directory=self.path
        self.game.mode="quests"
        self.game.stage_range=(0,5)
        self.game.quest_patrols={}
        self.game.event=Mock()
        self.game.status=Mock()
        self.game.restore=Mock()
        self.game.path=self.game.main=SimpleNamespace(pos=(3,2),frame=field(game.TOWN),
                              edge_cooldown={},transit_blocks={})

    def test_a_fight_that_begins_while_the_journal_opens_is_played_first(self):
        """2026-12-23 11:29:03 and 11:30:15: the journal could not be read, and the run ended in the middle of a new fight."""
        story=self.game
        story.state=None
        story.battle=Mock(side_effect=lambda:setattr(story,"recent",None))
        with patch.object(game.quest,"read",side_effect=[None,["Quest page"]]) as read, \
                patch.object(game.play,"roster",side_effect=[[],[("green",None,60)]]),patch.object(game.fast_io,"_raw_snap",field):
            self.assertEqual(story.read(),["Quest page"])
            story.battle.assert_called_once()
            self.assertEqual(story.just_read(),["Quest page"])
            self.assertEqual(read.call_count,2)
        # 2026-12-26 17:29:55: started in the middle of a fight, the run tried the journal for 3.4 s first, and the turn ran out.
        story.recent=None
        story.battle.reset_mock()
        with patch.object(game.quest,"read",side_effect=lambda completed:self.assertTrue(story.battle.called) or ["Quest page"]), \
                patch.object(game.play,"roster",return_value=[("green",None,60)]),patch.object(game.fast_io,"_raw_snap",field):
            self.assertEqual(story.read(),["Quest page"])
            story.battle.assert_called_once()
        story.recent=None
        story.in_battle=True                  # a fight reads the journal at its own end and must not start another
        with patch.object(game.quest,"read",return_value=None),patch.object(game.play,"roster",return_value=[1]), \
                patch.object(game.fast_io,"_raw_snap",field):
            self.assertIsNone(story.read())
        story.battle.assert_called_once()

    def test_live_run_reconciles_existing_slot_and_finishes_all_six(self):
        story=self.game
        completed=[]
        active={}
        def journal(done):
            if done:
                return ["Completed Quests\r\n"+"\r\n".join(completed)]
            return [f"{s.name}\nKill Count: {s.species} {active[s.name]}/{s.total}"
                    for s in STAGES if s.name in active]
        def speak(reward=False):
            s=story.stage
            if reward:
                self.assertEqual(active.pop(s.name),s.total)
                completed.append(s.name)
                story.state.reward=time.time()
            else:
                self.assertNotIn(s.name,active)
                active[s.name]=0
                story.state.accepted=time.time()
        def objective(attempt):
            active[story.stage.name]=story.stage.total
            story.read()
        story.dialogue=Mock(side_effect=speak)
        story.objective=Mock(side_effect=objective)
        with patch.object(game.fast_io,"_raw_snap",return_value=field(game.TOWN)), \
             patch.object(game.quest,"read",side_effect=journal):
            story.run()
            self.assertEqual(completed,[s.name for s in STAGES])
            self.assertEqual(story.dialogue.call_count,12)
            story.run()
            self.assertEqual(story.dialogue.call_count,12)
            # The window can be reused, including stale "done" checkpoints.
            completed.pop()
            active[STAGES[-1].name]=3
            story.stage_range=(5,5)
            story.run()
            self.assertEqual(story.dialogue.call_count,13)
            self.assertEqual(story.state.phase,"done")
            self.assertEqual(completed[-1],"Pretty Birdy")

    def test_recovered_single_quest_needs_no_completed_tab_before_hunt(self):
        self.game.stage_range=(5,5)
        self.game.objective=Mock(side_effect=InterruptedError)
        with patch.object(game.fast_io,"_raw_snap",return_value=field()), \
             patch.object(game.quest,"read",return_value=["Pretty Birdy\r\nKill Count: Pidgey 3/10"]) as read:
            with self.assertRaises(InterruptedError):
                self.game.run()
            read.assert_called_once_with(False)
            self.assertEqual((self.game.state.progress,self.game.state.phase),(3,"hunt"))

    def test_unconfirmed_offer_can_retry_after_verified_absence(self):
        self.game.state=QuestState("Pretty Birdy",accepted=1)
        self.game.read=Mock(return_value=[])
        with patch.object(game,"wait_for",side_effect=lambda fn,*args:fn()):
            with self.assertRaises(game.Retry):
                self.game.confirm_offer()
        self.assertIsNone(self.game.state.accepted)
        self.assertIn("I'd like you to go there and teach them a lesson.",STAGES[-1].offer)

    def test_unknown_journal_never_approves_a_duplicate_offer(self):
        self.game.state=QuestState("Pretty Birdy",accepted=1)
        self.game.read=Mock(return_value=None)
        with patch.object(game,"wait_for",side_effect=lambda fn,*args:fn()):
            with self.assertRaises(game.Retry):
                self.game.confirm_offer()
        self.assertEqual(self.game.state.accepted,1)

    def test_reset_old_turn_in_and_preserve_valid_recovery(self):
        old=QuestState("Pretty Birdy","turn-in",10,accepted=5,reward=8)
        current=QuestState.reconcile(old,STAGES[-1],3)
        self.assertEqual((current.phase,current.progress,current.reward),("hunt",3,None))
        for _ in range(3):
            current.loss(True,17)
        self.assertEqual(QuestState.reconcile(current,STAGES[-1],3).train_to,19)
        self.assertFalse(current.recovered(18))
        self.assertTrue(current.recovered(19))

    def test_after_faint_wait_for_late_prompt_and_clear_spawn_cooldown(self):
        runner=self.game
        runner.main.transit_blocks={((0,0),"Down"):2,((18,103),"Up"):9}
        runner.main.edge_cooldown={((0,0),"Right"):5}
        runner.prompt=Mock(side_effect=[("",[]),("All done!\r\nBe safe from now on!",["Ok"])])
        with patch.object(game.time,"sleep"),patch.object(game.fast_io,"_raw_snap",
                side_effect=[field(game.TOWN,ok=True),field(game.TOWN)]) as snap, \
             patch.object(game.recover,"heal_and_return",return_value=True) as confirm:
            runner.settle_healer(field(game.TOWN),True)
        confirm.assert_called_once()
        self.assertEqual(snap.call_count,2)
        self.assertFalse(runner.main.edge_cooldown)
        self.assertEqual(runner.main.transit_blocks,{((18,103),"Up"):9})

    def test_persistent_dialog_does_not_authorize_walking(self):
        self.game.prompt=Mock(return_value=("All done! Be safe from now on!",["Ok"]))
        with patch.object(game.recover,"heal_and_return",return_value=False), \
             patch.object(game.fast_io,"move") as step:
            with self.assertRaises(game.Retry):
                self.game.settle_healer(field(game.TOWN,ok=True))
            step.assert_not_called()


class FieldDecisions(unittest.TestCase):
    def test_rainy_meadow_uses_terrain_instead_of_streaks(self):
        player=game.RunNav("main",Mock())
        player.pos=(9,64)
        screen=field(game.MEADOW)
        with np.load(HERE/"atlas/fixture-rain.npz") as data:
            screen.paste(Image.fromarray(data["field"]),(60,24))
        with patch.object(player,"rawlook",return_value=screen):
            self.assertTrue(player.fix(((9,64),),screen))
        self.assertEqual(player.pos,(4,64))

    def test_pidgey_field_sprites_and_avatar_exclusion(self):
        for kind in ("day","side","night"):
            with self.subTest(kind=kind),Image.open(HERE/f"atlas/fixture-pass-{kind}.png") as sprite:
                im=field()
                im.paste(sprite.getpixel((0,0)),(0,0,960,608))
                im.paste(sprite,(446,211))
                im.paste(sprite,(514,211))
                points=seek.field_targets(im,game.PASS,"pidgey")
                self.assertEqual(len(points),1)
                self.assertLessEqual(abs(points[0][0]-544),7)
                self.assertFalse(seek.field_targets(im,game.PASS,"paras"))

    def test_quest_walks_one_legal_step_to_an_unmarked_bird(self):
        story=game.Campaign.__new__(game.Campaign)
        story.event=Mock()
        player=story.path=game.RunNav("main",Mock())
        player.pos=(14,174)
        player.scene=game.PASS
        player.species="Pidgey"
        with Image.open(HERE/"atlas/fixture-pass-day.png") as im:
            bird=im.convert("RGB")
        def capture():
            image=field()
            image.paste(bird,(482,227))
            return image
        player.raw=player.frame=capture()
        with patch("tabs_io.call",return_value=[]),patch.object(game.fast_io,"snap",side_effect=capture), \
             patch.object(game.fast_io,"click") as click,patch.object(player,"step",return_value=1) as step:
            target=player.target("Pidgey")
            self.assertEqual(target[-1],(15,174))
            self.assertTrue(story.engage_contact("Pidgey",target))
            step.assert_called_once_with("Right",1)
            click.assert_not_called()

    def test_species_training_reaches_the_right_zone(self):
        for species,area in (("pidgey","pass"),("nincada","forest"),("paras","forest"),("weedle","forest")):
            args=tab_train.parse_options(["1","2","--mode","species","--species",species],{})[-1]
            self.assertEqual(args[args.index("--area")+1],area)

    def probe(self,marks,last=(510,258),session="fixture"):
        click=Mock()
        walk=[]
        def newer():
            im=field()
            if snap.call_count==2:
                im.info["hud"]["combatSession"]=session
            return im
        with patch.object(field_control,"index",return_value=field_control.index()), \
             patch("tabs_io.call",side_effect=marks),patch("fast_io.snap",side_effect=newer) as snap, \
             patch("fast_io.click",click):
            field_control.field_click(field(),(508,257),[(508,257)],
                          Mock(side_effect=[[(509,255)],[last]]),lambda:False,approach=walk.append)
        return click,walk

    def test_marker_tracks_animation_and_uses_latest_sprite_position(self):
        click,walk=self.probe([[(508,230,"hostile")]]*3)
        click.assert_called_once_with(510,258)
        self.assertFalse(walk)

    def test_label_free_contact_can_be_approached_but_never_clicked(self):
        click,walk=self.probe([[]]*3)
        click.assert_not_called()
        self.assertEqual(walk,[(510,258)])

    def test_ambiguous_or_changed_field_contact_stops(self):
        hostile=[(508,230,"hostile")]
        for side in ("friendly","neutral"):
            click,walk=self.probe([hostile,hostile,[(508,230,side)]])
            click.assert_not_called()
            self.assertFalse(walk)
        for options in ({"last":(540,273)},{"session":"other"}):
            click,walk=self.probe([hostile]*3,**options)
            click.assert_not_called()
            self.assertFalse(walk)


if __name__=="__main__":
    unittest.main()
