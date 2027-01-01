"""Synthetic English mission replays and checked-in map assertions. No game input."""
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch

os.environ["PZ_CLIENT"]="tabs"
import campaign
import progression9 as post


class Continuation(unittest.TestCase):
    def setUp(self):
        tmp=TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.done=[post.POST]
        self.pages=[]
        self.game=SimpleNamespace(directory=Path(tmp.name),stage=None,state=None,
                path=SimpleNamespace(name="main",pos=(3,2),free={(3,2)},frame=object(),scene="Tiny Pueblo"),
                checkpoint=Mock(),event=Mock(),status=Mock(),read=self.journal,
                travel=Mock(),objective=Mock(),quest_patrols={})
        self.enterContext(patch.object(campaign,"wait_for",side_effect=lambda f,*a:f()))
        self.enterContext(patch("talk.dialog",return_value=("",[])))

    def journal(self,completed=False):
        return ["Completed Quests\r\r\n"+"\r\r\n".join(self.done)] if completed else self.pages

    def test_only_mapped_layer_one_contacts_and_walkable_stands(self):
        self.assertEqual(set(post.sites()),{"Lapras","Wailmer","Snorlax",post.MAYOR})
        self.assertEqual(post.sites()["Lapras"].tile,(-41,223))
        self.assertEqual(post.sites()["Wailmer"].tile,(-47,221))
        for site in post.sites().values():
            self.assertEqual(post.world_routing.state(site.stand),1)
            self.assertEqual(post.world.area(site.tile),site.source)
            self.assertEqual(post.world.area(site.stand),site.area)
            self.assertLessEqual(max(abs(x-y) for x,y in zip(site.tile,site.stand)),2)
            self.assertTrue(post.world_routing.route((0,-1),site.stand))

    def test_empty_mayor_journal_survey_is_explicit_and_ordered(self):
        with patch.object(post,"converse",return_value=None) as talk:
            self.assertFalse(post.continue_chain(self.game).completed)
            self.assertEqual([arg.args[1].name for arg in talk.call_args_list],[post.MAYOR])
            talk.reset_mock()
            self.assertFalse(post.continue_chain(self.game,survey_from="Snorlax").completed)
            self.assertEqual([arg.args[1].name for arg in talk.call_args_list],
                             ["Snorlax","Lapras","Wailmer"])
            self.assertFalse(self.game.survey_next)
            talk.reset_mock()
            self.pages=["Wildcards","Ambiguous"]              # open quests without a plan stay open
            self.assertFalse(post.continue_chain(self.game,survey_from="Lapras").completed)
            self.assertEqual([arg.args[1].name for arg in talk.call_args_list],["Lapras","Wailmer"])

    def test_wave_rider_requires_named_journal_and_bounded_counter(self):
        for n in range(5):
            page=f"Wave Rider\r\nShut down 4 Remoraids! \r\nKill Count: Remoraid {n}/4"
            self.assertEqual(post.parse_page(page),post.Mission("reef","Remoraid",4,n,"Wave Rider","Lapras"))
            self.assertIsNone(post.parse_page(page+"\nAlso trade an item"))
            self.assertIsNone(post.parse_page(page.replace("Wave Rider","Side quest")))
            self.assertIsNone(post.parse_page(page.replace("/4","/9")))

    def test_rainbow_lodge_offer_and_coral_reef_location(self):
        import coral_reef as reef
        from PIL import Image
        site=post.sites()["Lapras"]
        self.game.path.pos=site.stand
        self.game.path.scene="Karp Kove"
        start=("Lapras says: "+reef.INTRO,["Ok"])
        offer=("Lapras says: "+reef.OFFER,["No","Yes"])
        quest=("Lapras says: "+reef.REQUEST,["Ok"])
        frame=Image.new("RGB",(960,608))
        frame.info['hud']={'map':reef.AREA}
        with patch.object(post,"_contact",return_value=start),patch("play.roster",return_value=[]), \
             patch("talk.dialog",side_effect=[start,offer,offer,quest,quest,("",[])]), \
             patch("play.press_button",return_value=True) as press,patch("fast_io._raw_snap",return_value=frame):
            self.assertEqual(post.converse(self.game,site,offer=True),post.Mission("reef","Remoraid",4,0,"Wave Rider","Lapras"))
            self.assertEqual([c.args[0] for c in press.call_args_list],["Ok","Yes","Ok"])
        with patch.object(post,"_contact",return_value=offer),patch("play.press_button") as press:
            with self.assertRaises(post.Hold):
                post.converse(self.game,site,offer=True)
            press.assert_not_called()

    def test_reef_pattern_rejects_blank_or_unrelated_maps_and_returns_to_lapras(self):
        import coral_reef as reef
        from PIL import Image
        im=Image.new("RGB",(960,608),(136,224,160))
        im.info["hud"]={"map":"Coral Reef"}
        self.assertIsNone(reef.locate(im))
        im.info["hud"]={"map":"Karp Kove"}
        self.assertIsNone(reef.locate(im))
        for p in [reef.START,(-39,374),(-35,376),(-38,379),(-42,374)]:
            route=reef.reef_route(p,reef.STAND)
            self.assertEqual(route[-1],reef.STAND)
            self.assertNotIn(reef.LAPRAS,route)
            self.assertTrue(all(post.world.area(t)=="UnderWater2" for t in route))
        self.assertIsNone(reef.reef_route((3,2),reef.STAND))

    def test_an_unanswered_box_is_closed_when_the_chain_stops(self):
        with patch("rainbow_lodge.close_leftover") as close,patch.object(post,"_verified",side_effect=post.Hold("stop")):
            post.continue_chain(self.game)
        close.assert_called_once_with(self.game)

    def test_lapras_rides_are_turned_down_and_the_next_giver_asked(self):
        # 2026-12-23 04:29:07: the run stopped at this list and left it open. Wailmer, next to her, had a quest mark.
        site=post.sites()["Lapras"]
        self.game.path.pos=site.stand
        rides=("Lapras says: I can travel almost anywhere in the sea! Just have to make sure I got the right directions.",
               ["Aguaverde Village","Rainbow Lodge","Tiny Pueblo","Nowhere"])
        half=(rides[0],rides[1][:2])
        with patch.object(post,"_contact",return_value=half),patch("time.sleep"), \
             patch("talk.dialog",side_effect=[rides,rides,rides,("",[])]),patch("play.press_button",return_value=True) as press:
            self.assertIsNone(post.converse(self.game,site,offer=True))
        press.assert_called_once_with("Nowhere")

    def test_wailmers_unknown_quest_is_taken_unless_it_costs_something(self):
        site=post.sites()["Wailmer"]
        for text,pressed in (("Could you help me with the noisy ones?","Yes"),("Could you give me 5 coins?",None),
                             ("It is dangerous there. Will you go?",None)):
            page=("Wailmer says: "+text,["No","Yes"])
            with self.subTest(text=text),patch.object(post,"_contact",return_value=page),patch("time.sleep"), \
                 patch("play.press_button",return_value=True) as press, \
                 patch("talk.dialog",side_effect=lambda:("",[]) if press.called else page):
                if pressed:
                    self.assertIsNone(post.converse(self.game,site,offer=True))
                    press.assert_called_once_with(pressed)
                else:
                    with self.assertRaises(post.Hold):
                        post.converse(self.game,site,offer=True)
                    press.assert_not_called()

    def test_no_offer_without_completed_journal(self):
        self.done=[]
        with patch.object(post,"converse") as speak:
            result=post.continue_chain(self.game)
        self.assertFalse(result.completed)
        speak.assert_not_called()

    def test_unknown_hunts_mixed_goals_and_spending_are_never_accepted(self):
        for text in ("Defeat 10 Mew", "Defeat 5 Pidgeys in Tiny Pueblo", "Go to an unknown city",
                     "Go to Lapras and pay 25 coins", "Talk to Wailmer then visit Snorlax",
                     "Visit Lapras for a ride", "Deliver 2 eggs", "Talk to a stranger"):
            self.assertIsNone(post.instruction(text),text)
        for text in ("Kill Count: Pidgey 3/2","Kill Count: Mew 0/2",
                     "Kill Count: Weedle 0/2\nItem Count: Web 1/2",
                     "Defeat 3 Weedle\nKill Count: Pidgey 0/2",
                     "Go to Mellow Meadow\nSpeak to Lapras"):
            self.assertIsNone(post.parse_page("Trial\n"+text),text)

    def test_window_mismatch_transaction_and_unrelated_yes_are_held(self):
        site=post.sites()[post.MAYOR]
        for page in (("Other says: Meet Snorlax",["Yes","No"]),
                     ("Mayor Licky says: Buy a ticket?",["Yes","No"]),
                     ("Mayor Licky says: Are you sure?",["Yes","No"]),
                     ("Mayor Licky says: Meet Snorlax",["Yes","No","Later"])):
            with patch.object(post,"_contact",return_value=page),patch("play.press_button") as press:
                with self.assertRaises(post.Hold):
                    post.converse(self.game,site,offer=True)
                press.assert_not_called()

    def test_named_multi_page_offer_needs_a_second_exact_read(self):
        site=post.sites()[post.MAYOR]
        initial=("Mayor Licky says: Speak to Snorlax.",["Ok"])
        offer=("Mayor Licky says: Do you accept this quest?",["No","Yes"])
        with patch.object(post,"_contact",return_value=initial), \
             patch("talk.dialog",side_effect=[initial,offer,offer,("",[])]), \
             patch("play.press_button",return_value=True) as press:
            parsed=post.converse(self.game,site,offer=True)
        self.assertEqual([c.args[0] for c in press.call_args_list],["Ok","Yes"])
        self.assertEqual(parsed,post.Mission("meet","Snorlax",giver=post.MAYOR))
        with patch.object(post,"_contact",return_value=initial),patch("talk.dialog",return_value=offer), \
             patch("play.press_button") as press:
            with self.assertRaises(post.Hold):
                post.converse(self.game,site,offer=True)
            press.assert_not_called()

    def test_mapped_meeting_requires_verified_completed_journal(self):
        self.pages=["Meeting\nTalk to Snorlax."]
        with patch.object(post,"converse") as speak:
            result=post.continue_chain(self.game,limit=1)
        self.assertEqual(result.pending,"Meeting")
        self.assertFalse(result.completed)
        self.assertEqual(speak.call_args.args[1].name,"Snorlax")
        with patch.object(post,"converse",side_effect=lambda *args:self.done.append("Meeting")):
            result=post.continue_chain(self.game,limit=1)
        self.assertEqual(result.completed,("Meeting",))

    def test_arrival_must_be_source_walkable_and_hud_verified(self):
        area=post.AREAS["Blue Nest Pass"]
        def move(point,*args):
            self.game.path.pos=point
        self.game.travel.side_effect=move
        with self.assertRaises(post.Hold):
            post._go(self.game,*area)
        self.game.path.scene="Blue Nest Pass"
        post._go(self.game,*area)

    def test_a_blocked_way_is_watched_before_giving_up(self):
        # 2026-12-23 04:20:11: a Beedrill closed the only way and the run ended after two seconds.
        area=post.AREAS["Blue Nest Pass"]
        path=self.game.path
        path.scene="Blue Nest Pass"
        path.fix=Mock(); path.known_sightings=Mock(return_value=[("Beedrill",541,153)])
        clock=[0.]
        def sleep(seconds): clock[0]+=seconds
        def opens(point,*args):
            if clock[0]>=5: path.pos=point
        self.game.travel.side_effect=opens
        with patch.object(post.time,"monotonic",side_effect=lambda:clock[0]),patch.object(post.time,"sleep",side_effect=sleep):
            post._go(self.game,*area)
            self.assertEqual(path.pos,area[0])
            self.assertEqual(self.game.event.call_args_list[0].kwargs["creatures"],["Beedrill"])
            path.pos,clock[0]=(3,2),0.
            self.game.travel.side_effect=None
            with self.assertRaises(post.Hold):
                post._go(self.game,*area)
            self.assertLess(clock[0],post.WAY_OPENS+3)

    def test_a_way_shut_by_a_boss_is_passed_closer_and_a_doubtful_tile_is_left(self):
        area=post.AREAS["Blue Nest Pass"]
        path=self.game.path
        path.scene="Blue Nest Pass"
        path.fix=Mock(); path.known_sightings=Mock(return_value=[("Vespiquen",541,153)])
        clock=[0.]
        def sleep(seconds): clock[0]+=seconds
        def opens(point,*args):
            if path.berth==2: path.pos=point
        path.berth=4
        self.game.travel.side_effect=opens
        with patch.object(post.time,"monotonic",side_effect=lambda:clock[0]),patch.object(post.time,"sleep",side_effect=sleep):
            post._go(self.game,*area)
            self.assertEqual(path.pos,area[0])
            self.assertLess(clock[0],20)
            # 2026-12-23 08:14:50: nothing in sight, no way on, and the picture kept agreeing with the wrong tile.
            path.pos,clock[0]=(3,2),0.
            path.known_sightings.return_value=[]
            def step(key):
                if key!="Right": return 0
                path.pos=(4,2)
                return 1
            path.step=Mock(side_effect=step)
            def then(point,*args):
                if path.pos==(4,2): path.pos=point
            self.game.travel.side_effect=then
            post._go(self.game,*area)
            self.assertLess(clock[0],6)

    def test_offer_never_becomes_a_hunt_until_exact_journal_match(self):
        def speak(game,site,offer=False):
            self.pages=["Different\nKill Count: Rattata 0/2"]
            return post.Mission("hunt","Pidgey",2,giver=site.name)
        with patch.object(post,"converse",side_effect=speak):
            result=post.continue_chain(self.game)
        self.assertIn("did not match",result.reason)
        self.game.objective.assert_not_called()

    def test_verified_hunt_then_meeting_resumes_without_reaccepting(self):
        self.pages=["Hunt trial\nGiver: Mayor Licky\nKill Count: Pidgey 1/2"]
        def objective(attempt):
            self.assertEqual(self.game.state.progress,1)
            self.assertEqual(self.game.stage.waypoints,post.STAGE_ROUTES["Pidgey"])
            self.pages=["Hunt trial\nKill Count: Pidgey 2/2"]
        self.game.objective.side_effect=objective
        def speak(game,site,offer=False):
            self.assertFalse(offer)
            if site.name==post.MAYOR:
                self.done.append("Hunt trial")
                self.pages=["Meeting\nTalk to Snorlax"]
            else:
                self.done.append("Meeting")
                self.pages=[]
        with patch.object(post,"converse",side_effect=speak):
            result=post.continue_chain(self.game,limit=2)
        self.assertEqual(result.completed,("Hunt trial","Meeting"))
        self.assertIsNone(self.game.state)
        self.assertIsNone(self.game.stage)

    def test_ambiguous_active_pages_never_click_or_replace_existing_quest(self):
        for pages in (["Hike\nSpeak to Lapras","Meeting\nSpeak to Snorlax"],):
            self.pages=pages
            with patch.object(post,"converse") as speak:
                result=post.continue_chain(self.game)
            self.assertFalse(result.completed)
            speak.assert_not_called()

    def test_a_quest_without_a_plan_does_not_stop_a_known_one(self):
        self.pages=["Unknown\nChoose one","Meeting\nSpeak to Snorlax"]
        self.assertEqual(post._read_active(self.game).title,"Meeting")
        self.pages=["Unknown\nChoose one"]
        self.assertIsNone(post._read_active(self.game))


if __name__=="__main__":
    unittest.main()
