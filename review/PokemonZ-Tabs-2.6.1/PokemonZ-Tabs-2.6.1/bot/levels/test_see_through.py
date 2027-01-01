import sys
from pathlib import Path
import unittest
from unittest.mock import patch

sys.path[:0]=[str(Path(__file__).resolve().parents[1]/"level-run")]

import numpy as np
from PIL import Image

import see_through
from see_through import Behind,crowns

GROUND=(88,144,0)


def scene(tree_at=(400,200),level=1,body=True,shift=0):
    """A drawn arena with one rough tree over a creature."""
    a=np.zeros((608,960,3),dtype=np.int16)
    a[100:420,200:780]=GROUND
    if body:
        a[200:222,410+shift:432+shift]=(224,72,104)
        a[206:212,414+shift:428+shift]=(248,248,248)
    if level:
        rng=np.random.default_rng(3)
        leaves=np.array(((96,112,40),(24,96,40),(128,136,80),(48,80,72)),dtype=np.int16)
        yy,xx=np.mgrid[-36:37,-31:32]
        inside=(yy/36)**2+(xx/31)**2<=1
        crown=leaves[rng.integers(0,4,inside.shape)]
        x,y=tree_at
        place=np.s_[y-36:y+37,x-31+shift:x+32+shift]
        patch=a[place]
        patch[inside]=crown[inside] if level==1 else (crown[inside]+patch[inside])//2
    im=Image.fromarray(a.astype(np.uint8))
    im.info["hud"]={"map":"Bug Bite Forest"}
    return im


class Game:
    def __init__(self,answers=True):
        self.time,self.over,self.answers,self.shift,self.hovers=0.,False,answers,0,0

    def snap(self):
        self.time+=.03
        return scene(level=.5 if self.over and self.answers else 1,shift=self.shift)

    def hover(self,x,y):
        self.hovers+=1
        self.over=abs(x-400)<31 and abs(y-200)<36

    def behind(self):
        return Behind(self.snap,self.hover,clock=lambda:self.time,sleep=lambda s:setattr(self,"time",self.time+s))


class SeeThroughTests(unittest.TestCase):
    def test_finds_the_tree_and_not_the_creature(self):
        self.assertEqual(len(crowns(scene())),1)
        self.assertEqual(crowns(scene(level=0)),[])

    def test_shows_who_stands_behind_and_keeps_showing_them(self):
        game=Game();behind=game.behind()
        self.assertEqual(behind.search(game.snap(),1),(1,1,1))
        open_view=np.asarray(behind.clear(game.snap())).astype(int)
        plain=np.asarray(scene(level=0)).astype(int)
        self.assertLessEqual(np.abs(open_view-plain).max(),2)
        game.hover(0,0)
        later=np.asarray(behind.clear(game.snap())).astype(int)
        self.assertLessEqual(np.abs(later[200:222,410:431]-plain[200:222,410:431]).max(),2)
        self.assertGreater(np.abs(later[170:190,390:410]-plain[170:190,390:410]).max(),20)      # the rest of the tree stays

    def test_the_pointer_already_rests_on_the_tree(self):
        """2026-12-23 11:13:13: the tree was see-through before the search began, and nothing seemed to answer."""
        game=Game();behind=game.behind();game.hover(400,200)
        self.assertEqual(behind.search(game.snap(),1),(1,1,1))
        game.hover(0,0)
        self.assertLessEqual(np.abs(np.asarray(behind.clear(game.snap())).astype(int)[200:222,410:431]
                                    -np.asarray(scene(level=0)).astype(int)[200:222,410:431]).max(),2)

    def test_no_second_look_where_the_pointer_was_not(self):
        """Until 2026-12-27 the first tree that stayed solid took a second instead of half a second, 127 times for nothing."""
        spent={}
        for rests in (None,(400,200),(120,60),(480,210)):
            game=Game(answers=False);behind=game.behind();behind.pointer=lambda:rests
            behind.search(game.snap(),1)
            spent[rests]=behind.log[0][3]
        self.assertGreater(spent[None],.8)
        self.assertGreater(spent[400,200],.8)
        self.assertLess(spent[120,60],.6)
        self.assertLess(spent[480,210],.6)

    def test_the_camera_still_glides(self):
        """2026-12-23 11:13:17: five trees were tried while the picture was moving, and none could be compared."""
        game=Game();behind=game.behind();snap=game.snap
        def gliding():
            game.shift=max(0,24-int(game.time*60))
            return snap()
        behind.snap=gliding
        self.assertEqual(behind.search(gliding(),1),(1,1,1))

    def test_the_labels_travel_along(self):
        game=Game();behind=game.behind();behind.search(game.snap(),1)
        self.assertEqual(behind.clear(game.snap()).info["hud"]["map"],"Bug Bite Forest")

    def test_forgets_the_tree_when_the_camera_moves(self):
        game=Game();behind=game.behind();behind.search(game.snap(),1)
        game.hover(0,0);game.shift=32
        frame=game.snap()
        self.assertIs(behind.clear(frame),frame)
        self.assertEqual(behind.trees,[])

    def test_nobody_there_changes_nothing(self):
        game=Game();game.snap=lambda:(setattr(game,"time",game.time+.03),scene(level=.5 if game.over else 1,body=False))[1]
        behind=game.behind()
        self.assertEqual(behind.search(game.snap(),1),(1,1,0))

    def test_a_turn_searches_twice_at_most(self):
        game=Game();behind=game.behind()
        self.assertTrue(behind.search(game.snap(),1))
        self.assertIsNone(behind.search(game.snap(),1))
        game.time+=3
        self.assertTrue(behind.search(game.snap(),1))
        game.time+=3
        self.assertIsNone(behind.search(game.snap(),1))

    def test_goes_on_looking_where_nothing_answered(self):
        """2026-12-23 11:56:30: eight looks at the wrong moment had ended all looks on this map."""
        game=Game(answers=False);behind=game.behind()
        for turn in range(9):
            behind.search(game.snap(),turn)
        self.assertEqual(behind.areas,{"Bug Bite Forest":9})
        game.answers=True
        self.assertEqual(behind.search(game.snap(),99),(1,1,1))
        self.assertEqual(behind.areas,{"Bug Bite Forest":0})

    def test_a_light_tree_opens_under_the_pointer(self):
        """The player's own pictures of 2026-12-23 12:06:12: pointer on the trunk, then on the crown."""
        solid,open_=(np.asarray(Image.open(Path(__file__).with_name("fixtures")/f"light-tree-{name}.png").convert("RGB")).astype(np.int16)
                     for name in ("solid","open"))
        self.assertEqual(see_through.fade(solid,solid),1)
        self.assertEqual(see_through.fade(solid,open_),.5)

    def test_no_look_after_a_walk_or_under_the_banner(self):
        import campaign_battle as battle
        from unittest.mock import Mock
        tell=battle.EncounterBoundary(Mock())
        with patch.object(battle.play,"TABS",True),patch.object(battle.BEHIND,"search",return_value=(1,1,1)) as search, \
                patch.object(battle,"turn_banner",return_value=False) as banner:
            self.assertTrue(battle.look_behind(scene(),tell,1,"x"))
            tell("walk clicked",tile=(0,1))
            self.assertFalse(battle.look_behind(scene(),tell,1,"x"))
            tell("turn",n=2)
            self.assertTrue(battle.look_behind(scene(),tell,1,"x"))
            banner.return_value=True
            self.assertFalse(battle.look_behind(scene(),tell,1,"x"))
            self.assertEqual(search.call_count,2)


class HiddenOpponentTests(unittest.TestCase):
    """2026-12-23 11:56:36: Hoothoot lived, nobody was in sight, and Parasect passed with three steps left."""

    def seek(self,foes=(),turn=2,mp=3,friends=((1,-2),)):
        import campaign_battle as battle
        from types import SimpleNamespace
        from unittest.mock import Mock
        with Image.open(Path(__file__).with_name("fixtures")/"nobody-in-sight.png") as image:
            frame=image.convert("RGB")
        steps=[dict(u=u,v=v,x=480+32*(u-v),y=256+16*(u+v)) for u in range(-2,4) for v in range(-3,3) if 0<abs(u)+abs(v)<=3]
        phase=SimpleNamespace(mp=lambda _:mp,own=lambda _:True,health=lambda _:1,record=Mock(),friendly_tiles=set(friends),
                              footprint=lambda *_:dict(aim=[],movement=steps,solid=set()),step=Mock(return_value=(0,True)))
        action=battle.AdaptiveTurn()
        action.end_reason=battle.NO_VISIBLE_TARGET
        emit=Mock()
        done=battle.seek_hidden(action,frame,phase,list(foes),lambda q:(2+q["du"],5+q["dv"]),8,turn,emit)
        return done,emit.call_args and emit.call_args.kwargs["place"],phase.record.call_args and phase.record.call_args.kwargs["tile"]

    def test_walks_toward_the_tree_on_the_opponents_side(self):
        done,place,tile=self.seek()
        self.assertTrue(done)
        self.assertEqual(place,(3,-4))                     # arena tile (5,1), where a fight can begin
        self.assertEqual(abs(tile[0]-3)+abs(tile[1]+4),4)  # as near as three steps lead

    def test_prefers_the_tree_beside_the_last_sighting(self):
        self.assertEqual(self.seek([dict(du=-1,dv=-3,hidden=True)],turn=4)[1],(-2,-4))

    def test_stays_without_steps(self):
        self.assertFalse(self.seek(mp=0)[0])


    def test_a_step_the_game_refuses_shows_where_somebody_stands(self):
        """2026-12-24 07:21:42: the missing Pachirisu stood on that very tile, and the turn passed without an attack."""
        import battle_roles,campaign_battle as battle
        from types import SimpleNamespace
        from unittest.mock import Mock
        with Image.open(Path(__file__).with_name("fixtures")/"nobody-in-sight.png") as image:
            frame=image.convert("RGB")
        steps=[dict(u=u,v=v,x=480+32*(u-v),y=256+16*(u+v)) for u,v in ((0,-1),(1,0),(0,1),(-1,0))]
        for moved in (False,True):
            phase=SimpleNamespace(mp=lambda _:3,pp=lambda _:6,own=lambda _:True,health=lambda _:1,record=Mock(),friendly_tiles=set(),
                                  footprint=lambda *_:dict(aim=[],movement=steps,solid=set()),step=Mock(return_value=(2 if moved else 3,moved)))
            action=battle.AdaptiveTurn()
            action.end_reason=battle.NO_VISIBLE_TARGET
            emit=Mock(guess=None,began=0)
            with patch.object(battle,"affordable",return_value=True):
                self.assertTrue(battle.seek_hidden(action,frame,phase,[],lambda q:(2+q["du"],5+q["dv"]),8,3,emit,"me"))
            u,v=phase.record.call_args.kwargs["tile"]
            self.assertEqual(emit.guess,None if moved else ((3,"me"),(2+u,5+v),True))
        found=battle.remembered_foes(frame,{},{},(),Mock(guess=((3,"me"),(2,4),True),began=0),(3,"me"),(2,5),1)
        self.assertEqual(list(found),[(0,-1)])
        self.assertTrue(battle_roles.hostile_appearance(frame,found[0,-1],[("green",1,60),("red",2,60)]))
        self.assertFalse(battle_roles.hostile_appearance(frame,dict(found[0,-1],bumped=False),[("green",1,60),("red",2,60)]))


class UnderACrownTests(unittest.TestCase):
    """2026-12-24 08:34:45: Vigoroth stood under a crown where no click goes, Gloom out of reach, and Parasect walked away."""

    def setUp(self):
        import any_vision,campaign_battle as battle,rare_look
        from types import SimpleNamespace
        from unittest.mock import Mock
        with Image.open(Path(__file__).with_name("fixtures")/"vigoroth-all-under-crown.png") as image:
            self.frame=image.convert("RGB")
        self.frame.info["hud"]={"map":"Happy Forest","playerPartyIndex":0}
        watch=any_vision.Watch()
        rare_look.look(watch,self.frame,battle.CASTER)
        view=battle.adaptive_view(watch,{(2,-1):{"du":2,"dv":-1}},Mock(unheard=((546,272),(606,272))),lambda _:1,actor="ally")
        self.tiles=view.footprint(self.frame,(480,256))
        self.action=battle.AdaptiveTurn()
        self.action.turn=self.action.personal_turn=2
        self.card=lambda name,slot,cost,intent:SimpleNamespace(name=name,slot=slot,cost=cost,intent=intent,disabled=False,element=None)
        self.action.equipped=[self.card("Leech Seed",0,3,"enemy_status"),self.card("Scratch",1,3,"attack"),
                              self.card("Stun Spore",2,5,"enemy_status"),self.card("Leech Life",3,5,"attack")]
        self.phase=SimpleNamespace(mp=lambda _:3,own=lambda _:True,friendly_tiles={(1,-1)},friendly_count=1,sheltered=view.sheltered,
                                   step=Mock(return_value=(1,True)),record=Mock(),target_kind=lambda _:None)

    def choose(self,here=(),gloom=(3,-4),vigoroth=(2,-1),pp=6):
        return self.action.around_a_crown(self.frame,self.phase,self.tiles,{gloom},{vigoroth},pp)

    def test_steps_beside_it_when_nothing_else_reaches_anybody(self):
        self.assertEqual(self.phase.sheltered(self.frame,{(2,-1)}),{(2,-1)})
        self.assertEqual(self.choose(),"walked")
        self.assertEqual(self.phase.step.call_args.args[1],(544,288))                # two steps, Roselia is not beside it

    def test_any_move_without_a_target_and_damage_first(self):
        self.assertEqual(self.choose(vigoroth=(0,1)).name,"Stun Spore")
        self.assertEqual(self.action.fired_at_crown,2)
        self.action.equipped.append(self.card("Petal Dance",4,6,"attack"))
        self.assertTrue(self.action.bursts(self.action.equipped[-1]))
        self.phase.friendly_tiles={(-2,-1)}
        self.assertEqual(self.choose(vigoroth=(0,1)).name,"Petal Dance")
        self.action.equipped=[card for card in self.action.equipped if card.name in ("Scratch","Leech Life")]
        self.assertIsNone(self.choose(vigoroth=(0,1)))

    def test_when_it_is_left_alone(self):
        self.assertIsNone(self.choose(gloom=(-2,-1)))                                # Leech Life reaches the other one
        self.assertIsNone(self.choose(pp=1))
        self.phase.afflicted=lambda _:{(2,-1):"paralyzed"}
        self.assertIsNone(self.choose())
        del self.phase.afflicted
        self.phase.friendly_tiles=set()                                              # Roselia is not placed
        self.assertIsNone(self.choose())
        self.phase.friendly_tiles={(1,0)}
        self.assertIsNone(self.choose())                                             # she would be hit as well
        self.phase.friendly_tiles={(1,-1)}
        self.action.dusted={0,1}
        self.assertIsNone(self.choose())
        self.phase.step.assert_not_called()


class RefusedStepTests(unittest.TestCase):
    """2026-12-24 07:57:12: a copy of Scyther refused Parasect a diagonal step, and 15 seconds passed without an attack."""

    def test_whoever_refuses_a_step_is_attacked_also_diagonally(self):
        import campaign_battle as battle
        from types import SimpleNamespace
        from unittest.mock import Mock
        with Image.open(Path(__file__).with_name("fixtures")/"nobody-in-sight.png") as image:
            frame=image.convert("RGB")
        phase=SimpleNamespace(own=lambda _:True,pp=lambda _:6,friendly_tiles=set())
        spot=lambda q:(7+q["du"],4+q["dv"])
        leech=SimpleNamespace(slot=4,cost=5,disabled=False)
        def strike(blocked,guess=None,reach={(-1,1),(-1,0),(0,1),(-2,0)},**state):
            action=SimpleNamespace(blocked=set(blocked),equipped=[leech],unavailable_turn={},available_pp=lambda *_:6,
                                   approach_offsets=lambda card:set(reach))
            action.__dict__.update(state)
            emit=Mock(guess=guess)
            with patch.object(battle,"affordable",return_value=True),patch.object(battle,"damage_card",return_value=True):
                return battle.strike_refused(action,frame,phase,spot,6,emit,"ally"),emit.guess
        aimed=(6,"ally"),(6,5),True
        self.assertEqual(strike({(-1,1)}),(True,aimed))
        self.assertEqual(strike({(-1,1)},aimed),(False,aimed))                       # once in a turn
        self.assertEqual(strike(()),(False,None))
        self.assertEqual(strike({(-2,2)}),(False,None))                              # out of reach
        self.assertEqual(strike({(-1,1)},unavailable_turn={4:6}),(False,None))       # cooling down
        phase.friendly_tiles={(-1,1)}
        self.assertEqual(strike({(-1,1)}),(False,None))
        # Two bars are matched to bodies, and the third body is still tried.
        bodies={(-5,1):{},(-3,1):{}}
        emit=Mock(guess=aimed,began=0)
        self.assertEqual(list(battle.remembered_foes(frame,bodies,{},(),emit,(6,"ally"),(7,4),2)),[(-1,1)])
        self.assertEqual(battle.remembered_foes(frame,bodies,{},(),emit,(6,"me"),(7,4),2),{})

    def test_an_undecided_last_check_does_not_run_on(self):
        import campaign_battle as battle
        from types import SimpleNamespace
        from unittest.mock import Mock
        action=battle.AdaptiveTurn()
        phase=SimpleNamespace(own=lambda _:True,capture=Mock(),actor="ally",friendly_tiles=set(),friendly_count=0,
                              read_cards=lambda _:[SimpleNamespace(name="Leech Life",cost=5,disabled=False)])
        watch=SimpleNamespace(scenery=True,look=lambda *_:[])
        def undecided(self,*_):
            self.end_reason="waiting for control confirmation"
            return False
        with (patch.object(battle.AdaptiveTurn,"available_pp",return_value=6),patch.object(battle,"damage_card",return_value=True),
              patch.object(battle.play,"state",return_value={}),patch.object(battle,"equipped_targets",return_value={(-3,1):{}}),
              patch.object(battle,"adaptive_view",return_value=SimpleNamespace()),
              patch.object(battle,"track_allies",return_value=(set(),0)),patch.object(battle.AdaptiveTurn,"act",undecided)):
            answers=[battle.retry_attack_before_pass(action,None,phase,watch,Mock()) for _ in range(4)]
        self.assertEqual(answers,[True,True,False,False])


class RememberedOpponentTests(unittest.TestCase):
    """2026-12-23 12:24:55: the look had found Kricketot on (6,1). Roselia stood on (5,3), in range, and passed."""

    def arena(self,lit):
        with Image.open(Path(__file__).with_name("fixtures")/"covered-again.png") as image:
            a=np.array(image.convert("RGB"))
        y,x=np.mgrid[:608,:960]
        grass=(a==(88,144,0)).all(2)
        for u,v in lit:
            a[grass&(np.abs(x-480-32*(u-v))/32+np.abs(y-256-16*(u+v))/16<=.97)]=(152,89,0)
        frame=Image.fromarray(a)
        frame.info["hud"]={"map":"Bug Bite Forest"}
        return frame

    def test_found_by_a_look_and_covered_again(self):
        import time
        from types import SimpleNamespace
        from unittest.mock import Mock
        import campaign_battle as battle
        now=time.monotonic()
        emit=SimpleNamespace(began=now-9,guess=None)
        seen={1:dict(tile=(6,1),seen=now-5,foe=dict(du=1,dv=-5,x=670,y=184,kind="wild_kricketot",sig=((1,2,3),)))}
        frame=self.arena(())
        recall=lambda **k:battle.remembered_foes(frame,k.get("targets",{}),k.get("seen",seen),k.get("used",()),emit,(1,"me"),
                                                 k.get("here",(5,3)),1)
        self.assertEqual(list(recall()),[(1,-2)])
        self.assertEqual(recall()[1,-2]["hover_species"],"wild_kricketot")
        self.assertEqual(recall(used={1}),{})
        self.assertEqual(recall(targets={(0,3):{}}),{})
        self.assertEqual(recall(here=(4,4)),{})                # no tree over that tile
        self.assertEqual(recall(seen={1:dict(seen[1],seen=now-20)}),{})                     # they have moved since
        emit.guess=(1,"me"),(6,1)
        self.assertEqual(list(recall(seen={})),[(1,-2)])

    def test_attacked_only_where_the_game_paints_its_tile(self):
        from types import SimpleNamespace
        import campaign_battle as battle
        from adaptive_combat import ring
        foe=dict(du=1,dv=-2,x=572,y=224,remembered=True)
        face=np.zeros((2,2,3),dtype=np.uint8)
        roster=[("green",face,60),("red",face+9,60)]
        walked=battle.EncounterBoundary(lambda *a,**k:None)
        walked.stepped=True
        for lit in (ring(3),ring(2)):
            frame=self.arena(lit)
            with patch.object(battle,"gauges",return_value=roster),patch.object(battle,"turn_owner",return_value="me"), \
                    patch("battle_roles.gauges",return_value=roster),patch.object(battle.fast_io,"hover") as hover:
                view=battle.adaptive_view(SimpleNamespace(floor=None),{(1,-2):foe},walked,lambda q:0,snap=lambda:frame)
                view.own=lambda frame:True
                self.assertEqual((1,-2) in {(p["u"],p["v"]) for p in view.footprint(frame,(480,256))["aim"]},len(lit)==24)
                done=view.confirm(frame,(576,240),(1,-2))
            self.assertEqual(bool(done and done[0]),len(lit)==24)
            if done and done[0]:
                self.assertEqual(done[1],(576,253))             # the foot of the trunk: this tree covers the whole tile

    def test_the_click_that_closes_a_card_misses_the_crown(self):
        """2026-12-23 12:24:01: Parasect stood under a tree, and closing Leech Life spent its PP."""
        with Image.open(Path(__file__).with_name("fixtures")/"parasect-under-tree.png") as image:
            frame=image.convert("RGB")
        self.assertTrue(see_through.covers_body(frame,(0,0)))
        lit=lambda x,y:(abs(x-480)/32+abs(y-256)/16)<=4                  # his range, painted all around him
        x,y=Behind(None,None).free_point(frame,lit)
        self.assertFalse(lit(x,y))
        self.assertEqual(Behind(None,None).free_point(self.arena(()),lit),(480,256))

    def test_beside_a_crown_the_click_lands_on_our_own_ground(self):
        """2026-12-23 13:20:07: the edge of the crown lay over the middle of Roselia's tile, and Magical Leaf was cast."""
        with Image.open(Path(__file__).with_name("fixtures")/"crown-beside-roselia.png") as image:
            frame=image.convert("RGB")
        x,y=Behind(None,None).free_point(frame,lambda x,y:True)
        self.assertEqual(frame.getpixel((x,y)),(80,184,24))
        self.assertLessEqual(abs(x-480)/32+abs(y-256)/16,.7)

    def test_a_bubble_over_the_chosen_pixel_moves_the_pointer(self):
        """2026-12-23 13:20:07: Hoothoot slept on a lit tile, and its bubble covered the pixel chosen a moment before."""
        from types import SimpleNamespace
        import campaign_battle as battle
        with Image.open(Path(__file__).with_name("fixtures")/"crown-beside-roselia.png") as image:
            frame=image.convert("RGB")
        foe=dict(du=-1,dv=-2,x=510,y=200,sig=())
        at=lambda q:(480+32*(q["du"]-q["dv"]),256+16*(q["du"]+q["dv"]))
        moves=[]
        with patch.object(battle.fast_io,"hover",side_effect=lambda *p:moves.append(p)),patch.object(battle,"same_occupant",return_value=True):
            found,point=battle.hover_hostile((508,214),frame,foe,battle.CASTER,SimpleNamespace(floor=None),at,False,
                                             snap=lambda:frame,familiar=True)
        self.assertIsNotNone(found)
        self.assertEqual(moves,[(508,214),point])
        self.assertEqual(frame.getpixel(point),(147,113,15))


class SeeThroughTreeTests(unittest.TestCase):
    def picture(self,name):
        with Image.open(Path(__file__).with_name("fixtures")/name) as image:
            frame=image.convert("RGB")
        frame.info["hud"]={"map":"Happy Forest"}
        return frame

    def test_a_tree_drawn_half_through_still_stands_on_its_tile(self):
        """2026-12-31 16:13:55: a walk onto the tile of such a tree was refused, and a second of Roselia's turn was gone."""
        frame=self.picture("see-through-tree-beside-roselia.png")
        self.assertEqual(see_through.trunks(frame),{(-6,-1),(-6,3),(-4,-2),(-1,-1),(-1,1),(-1,3)})
        self.assertIn((3,3),see_through.trunks(self.picture("tail-on-stump.png")))

    def test_a_walk_does_not_click_into_a_see_through_crown(self):
        """2026-12-31 17:51:44: the tile was lit and free, the tree took the click, and three seconds of Parasect's turn were gone."""
        from types import SimpleNamespace
        import campaign_battle as battle
        frame=self.picture("see-through-crown-over-lit-tiles.png")
        self.assertEqual(see_through.glass_trees(frame),{(1,1)})
        self.assertIn((1,1),see_through.trunks(frame))
        self.assertIsNone(see_through.shaded_step(frame,(480,224),(480,224)))
        self.assertEqual(see_through.shaded_step(frame,(544,224),(544,224)),(544,224))
        view=battle.adaptive_view(SimpleNamespace(floor=None),{(-1,-4):dict(du=-1,dv=-4,x=576,y=176)},lambda *a,**k:None,
                                  lambda q:0,snap=lambda:frame)
        view.friendly_tiles=set()
        tiles=view.footprint(frame,(480,256))
        steps={(p["u"],p["v"]):p["step"] for p in tiles["movement"]}
        self.assertNotIn((-1,-1),steps)
        self.assertNotIn((1,1),steps)
        self.assertIn((0,-2),steps)                                     # where the second walk went
        # The client plans on a picture with the opened tree taken out. The tree still takes the click.
        behind=Behind(None,None)
        y,x,colors=max(see_through.tree_sprites(),key=lambda sprite:len(sprite[0]))
        solid=np.array(frame); solid[y+288-84,x+480-40]=colors
        place=np.s_[184:284,436:524]
        behind.trees=[dict(x=436,y=184,solid=solid[place].astype(np.int16),trunks={(1,1)})]
        cleared=behind.clear(frame)
        self.assertEqual(cleared.getpixel((480,224)),(49,162,112))       # plain walking paint, as it was planned with
        view=battle.adaptive_view(SimpleNamespace(floor=None),{(-1,-4):dict(du=-1,dv=-4,x=576,y=176)},lambda *a,**k:None,
                                  lambda q:0,snap=lambda:cleared)
        view.friendly_tiles=set()
        tiles=view.footprint(cleared,(480,256))
        self.assertIn((-1,-1),tiles["shaded"])
        self.assertNotIn((-1,-1),{(p["u"],p["v"]) for p in tiles["movement"]})
        self.assertIn((-1,-1),view.hidden_steps(cleared,tiles,3))        # an arrow key still leads there
        # Away from a see-through tree nothing changes.
        solid=self.picture("parasect-alone.png")
        self.assertTrue(see_through.trunks(solid))
        self.assertEqual(see_through.glass_trees(solid),set())

    def test_a_covered_or_lone_partner_stands_in_the_middle(self):
        """2026-12-31 17:47:52: Parasect under a crown, one step short of Cherrim. No walk was planned, all PP and steps were left."""
        from types import SimpleNamespace
        import tabs_io
        import campaign_battle as battle
        panel=([(10,6,"Ally Paras"),(181,28,"6"),(227,45,"3"),(10,66,"Leech Life PP 5")],None)
        for name,hud in (("parasect-covered-one-step-short.png",dict(playerPartyIndex=0,hp=113)),("parasect-alone.png",dict(hp=0))):
            for ready in (True,False):
                with self.subTest(name=name,ready=ready):
                    frame=self.picture(name)
                    frame.info["hud"].update(hud)
                    with patch.object(tabs_io,"ally_ready",return_value=ready),patch.object(tabs_io,"ally_moves",return_value=panel if ready else ([],None)):
                        view=battle.adaptive_view(SimpleNamespace(floor=None),{(-2,1):dict(du=-2,dv=1,x=384,y=240)},
                                                  lambda *a,**k:None,lambda q:0,actor="ally",snap=lambda:frame)
                        self.assertIs(view.centered_partner(frame),ready)

    def test_no_step_onto_it_and_no_attack_past_the_partner(self):
        from types import SimpleNamespace
        import campaign_battle as battle
        from adaptive_combat import clear_shot,steps_to
        frame=self.picture("see-through-tree-beside-roselia.png")
        view=battle.adaptive_view(SimpleNamespace(floor=None),{(-3,0):dict(du=-3,dv=0,x=382,y=187)},lambda *a,**k:None,
                                  lambda q:0,snap=lambda:frame)
        view.friendly_tiles={(-2,0)}
        tiles=view.footprint(frame,(480,256))
        steps={(p["u"],p["v"]) for p in tiles["movement"]}
        self.assertIn((-1,0),steps)
        self.assertFalse(steps&{(-1,-1),(-1,1)})
        # Magical Leaf reaches three tiles, but from none she could get to that turn.
        shut=tiles["solid"]|{(-2,0),(-3,0)}
        self.assertFalse(any(abs(u+3)+abs(v)<=3 and clear_shot((u,v),(-3,0),shut) for u,v in steps|{(0,0)}))


class CoveredTargetTests(unittest.TestCase):
    def test_an_opponent_in_sight_on_a_tile_under_leaves_is_known_as_out_of_reach_for_clicks(self):
        """2026-12-23 11:25:29: a Zigzagoon in full view, its tile (2,0) under a crown. Eleven attacks were withheld.

        Looking behind the tree was no cure: with a card open no tree ever became see-through, and at 16:42 it cost a turn."""
        from types import SimpleNamespace
        import campaign_battle as battle
        solid=Image.open(Path(__file__).resolve().parent/"fixtures/zigzagoon-above-a-crown.png").convert("RGB")
        solid.info["hud"]={"map":"Mellow Meadow"}
        events,moved=[],[]
        with patch.object(battle.fast_io,"hover",lambda *at:moved.append(at)):
            event=lambda kind,**k:events.append(kind)
            event.unheard=[(514,288),(574,288)]                                  # the corners of its tile were tried
            view=battle.adaptive_view(SimpleNamespace(floor=None),{(2,0):dict(du=2,dv=0,x=540,y=257)},
                                      event,lambda q:0,snap=lambda:solid)
            aim={(p["u"],p["v"]):p for p in view.footprint(solid,(480,256))["aim"]}
            self.assertEqual(view.sheltered(solid,{(2,0)}),{(2,0)})
        self.assertNotIn((2,0),aim)               # only leaves over the tile: no click arrives there
        self.assertNotIn("inferred",aim[1,-1])
        self.assertEqual((events,moved),([],[]))


class HiddenActorTests(unittest.TestCase):
    def test_rocks_are_no_trees_in_any_light(self):
        """2026-12-23: six looks behind the beach's rocks took 8.9 seconds, and a rock never opens."""
        L=Path(__file__).with_name("fixtures")
        with Image.open(L/"wings-beside-bubble.png") as image:
            day=image.convert("RGB")
        day.info["hud"]={"map":"Pinchin' Sands"}
        dim=day.point(lambda v:int(v*.55+12))
        for frame in (day,dim):
            self.assertEqual(see_through.stones(frame),{(-1,1):0,(0,-3):1,(3,1):1})
            self.assertEqual(crowns(frame),[])
        self.assertLessEqual({(-1,1),(0,-3),(3,1)},see_through.trunks(day))
        with Image.open(L/"rocks-under-banner.png") as image:
            self.assertEqual(see_through.stones(image.convert("RGB")),{(0,-1):0,(4,-1):1})
        front=day.copy()                       # somebody stands in front of the large one
        front.paste((216,64,40),(530,300,546,324))
        self.assertIn((3,1),see_through.stones(front))
        moved=[]
        self.assertIsNone(Behind(lambda:day,lambda x,y:moved.append((x,y)),sleep=lambda s:None).search(day,"turn"))
        self.assertEqual(moved,[])
        with Image.open(L/"covered-again.png") as image:
            forest=image.convert("RGB")
        self.assertFalse(see_through.stones(forest))
        self.assertTrue(crowns(forest))

    def test_trees_and_stumps_block_the_way(self):
        """2026-12-23 08:24:11: the painted tile behind a tree was farther than it looked, and the walk ended out of reach."""
        from campaign_battle import walkable
        from see_through import trunks
        frame=Image.open(Path(__file__).parent/"fixtures/hidden-behind-tree.png").convert("RGB")
        blocked=trunks(frame)
        self.assertEqual(blocked,{(-1,-2),(-1,3),(0,1),(1,-3),(3,-4),(5,2),(6,-2)})
        paint=[dict(u=u,v=v) for u in range(-3,4) for v in range(-3,4) if 0<abs(u)+abs(v)<=3]
        ways={(p["u"],p["v"]) for p in walkable([p for p in paint if (p["u"],p["v"]) not in blocked],blocked)}
        self.assertNotIn((0,3),ways)
        self.assertIn((0,-3),ways)

    def test_the_whole_body_on_the_next_tile_is_not_the_one_acting(self):
        """2026-12-23 08:03:03: a tree hid Roselia, whose turn it was. Parasect stood beside her and was taken for her."""
        from battle_roles import centered_party_slot
        from precise_hit import gauges
        frame=Image.open(Path(__file__).parent/"fixtures/hidden-behind-tree.png").convert("RGB")
        frame.info["hud"]={"map":"Bug Bite Forest","combatProfile":True}
        ours=[face for side,face,_ in gauges(frame) if side=="green"]
        self.assertEqual(centered_party_slot(frame,ours),0)


if __name__=="__main__":
    unittest.main()
