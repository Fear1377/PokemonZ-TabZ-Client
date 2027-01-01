"""Attacks near trees, from the opened card to the click, with the host's own check of where the pointer is."""
import os
os.environ["PZ_CLIENT"]="tabs"
from contextlib import ExitStack
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock,patch
import sys
import time
import unittest

import numpy as np
from PIL import Image

L=Path(__file__).resolve().parent
sys.path[:0]=[str(L),str(L.parent/"level-run"),str(L.parent/"pz-tabs")]
import battle_roles
import campaign_battle as battle
import combat_runtime as runtime
import level_badge
import live_scene
import tabs_io
from adaptive_combat import AdaptiveTurn,NO_VISIBLE_TARGET,ring
from tabs_host import Host

PAINT=(152,89,0)
FACE=np.zeros((2,2,3),dtype=np.uint8)
LEAF=SimpleNamespace(name="Magical Leaf",slot=2,detail={},intent="attack",cost=4,disabled=False,element="grass",point=(875,481))



class Game:
    """A recorded board, and the real host functions for the pointer."""
    def __init__(self,range_=ring(3)):
        with Image.open(L/"fixtures/covered-again.png") as image:
            self.plain=image.convert("RGB")
        a=np.array(self.plain)
        y,x=np.mgrid[:608,:960]
        grass=(a==(88,144,0)).all(2)
        for u,v in range_:
            a[grass&(np.abs(x-480-32*(u-v))/32+np.abs(y-256-16*(u+v))/16<=.97)]=PAINT
        self.lit=Image.fromarray(a)
        self.open,self.hits,self.pointer=False,[],[]
        self.host=host=Host.__new__(Host)
        host.at=None
        host.gentle=lambda:None
        host.target=lambda x,y:(1,(x,y))
        host.post=self.post
        host.release=self.post
        host.watched=lambda act:act()

    def post(self,window,message,keys,where):
        if message==0x200:
            self.pointer.append(where)
        if message==0x201:
            if where[0]>640 or where[1]>446:
                self.open=True
            else:
                self.hits.append(where)
                self.open=False

    def call(self,name,*args):
        try:
            return getattr(self.host,"op_"+name)(*args)
        except ValueError as error:
            raise RuntimeError(str(error)) from None          # what tabs_io makes of a refusal

    def frame(self):
        im=(self.lit if self.open else self.plain).copy()
        im.info.update(captured=time.monotonic(),hud=dict(map="Bug Bite Forest",combatSession="t",pp=6,mp=0,hp=90,level=40,log=[]))
        return im


class PointerDispatchTests(unittest.TestCase):
    def setUp(self):
        """A clock of our own: a busy computer must not decide how old a picture is. Two builds of 2026-12-27 failed over that."""
        now=[1000.]
        def later(seconds=.0005):
            now[0]+=seconds
            return now[0]
        for name,value in (("monotonic",later),("sleep",later)):
            stand_in=patch.object(time,name,lambda *a,value=value:value(*a))
            stand_in.start()
            self.addCleanup(stand_in.stop)

    def ready(self,game,foes,covers=lambda x,y:False):
        roster=[("green",FACE,60),("red",FACE+9,60),("red",FACE+20,60)][:1+len(foes)]
        stack=ExitStack()
        self.addCleanup(stack.close)
        for target,name,value in (
                (tabs_io,"call",game.call),(battle,"capture",game.frame),(battle,"gauges",lambda *_:roster),
                (battle_roles,"gauges",lambda *_:roster),(live_scene,"gauges",lambda *_:roster),
                (live_scene,"mode_of",lambda _:"battle"),(live_scene,"binding",lambda *_:("me","mine")),
                (live_scene,"loadout",lambda _:[LEAF]),(live_scene,"processing",lambda _:False),
                (level_badge,"pp_value",lambda _:6),(level_badge,"mp_value",lambda _:0),
                (battle,"turn_owner",lambda _:"me"),(runtime,"panel_ready",lambda _:None),(runtime,"panel_for",lambda _:None),
                (battle.BEHIND,"covers",covers)):
            stack.enter_context(patch.object(target,name,value))
        stack.enter_context(patch.dict(os.environ,PZ_MOVE_DB=""))
        self.events=[]
        emit=battle.EncounterBoundary(lambda event,**data:self.events.append((event,data)))
        emit.stepped=True
        view=battle.adaptive_view(SimpleNamespace(floor=None),foes,emit,lambda _:0)
        boundary=view.boundary
        boundary.tracker.clock=time.monotonic                 # bound when the module was read, before setUp
        action=AdaptiveTurn()
        # The fight asks again when a busy computer was too slow for one plan, and so does this.
        self.plan=lambda:self.assertTrue(any(boundary.plan(action,game.frame(),view,1,foes) is not None for _ in range(4)))
        self.plan()
        return view,boundary,action,emit

    def select(self,view):
        for _ in range(4):
            try:
                return view.select_card(LEAF)
            except runtime.CombatRecheck:
                self.plan()
        self.fail("the card was never opened")

    def strike(self,view,tile):
        self.select(view)
        x,y=480+32*(tile[0]-tile[1]),256+16*(tile[0]+tile[1])
        checked,point=view.confirm(view.capture(),(x,y),tile)
        view.confirmed_tile,view.confirmed_frame=tile,checked
        view.click_here(*point)
        return point

    covered=dict(du=1,dv=-2,x=572,y=224,remembered=True)

    def test_remembered_opponent_under_a_dark_tree(self):
        for opened in (False,True):
            with self.subTest(opened=opened):
                game=Game()
                view,*_=self.ready(game,{(1,-2):self.covered},lambda x,y:opened and (x,y)==(576,240))
                self.assertEqual(self.strike(view,(1,-2)),(576,253))
                self.assertEqual(game.hits,[(576,253)])
                self.assertFalse(game.open)

    def test_one_late_picture_does_not_close_our_card(self):
        """2026-12-26 17:31:37 and 17:31:45: two open cards were given up after one late picture each, and the turn ran out."""
        for change,kept in ((None,True),("late again",True),("points",False),("closed",False),("turn over",False)):
            with self.subTest(change=change):
                game=Game()
                foes={(1,-2):self.covered}
                view,boundary,*_=self.ready(game,foes)
                self.select(view)
                self.assertTrue(boundary.armed)
                time.sleep(1.4)
                late=game.frame()
                late.info["captured"]-=1.
                game.open=change!="closed"
                with ExitStack() as stack:
                    if change=="points":
                        stack.enter_context(patch.object(level_badge,"pp_value",lambda _:2))
                    if change=="turn over":
                        stack.enter_context(patch.object(live_scene,"processing",lambda _:True))
                    if change=="late again":
                        usual,first=boundary.next_capture,[1,1]
                        def slow(phase):
                            frame=usual(phase)
                            if first:
                                first.pop()
                                frame.info["captured"]-=2.5
                            return frame
                        stack.enter_context(patch.object(boundary,"next_capture",slow))
                    if kept:
                        boundary.painted(late,view,foes)
                        self.assertEqual((boundary.armed.slot,boundary.armed.move_id),(LEAF.slot,"magicalleaf"))
                        x,y=480+32*3,256-16
                        checked,point=view.confirm(view.capture(),(x,y),(1,-2))
                        view.confirmed_tile,view.confirmed_frame=(1,-2),checked
                        view.click_here(*point)
                        self.assertEqual(len(game.hits),1)
                    else:
                        with self.assertRaises(runtime.CombatRecheck):
                            boundary.painted(late,view,foes)

    def test_another_opponent_under_an_open_tree_does_not_stop_an_attack(self):
        """2026-12-23 12:56:37: the last check left the pointer on the other tile, and the client stopped."""
        game=Game()
        plain=dict(du=-2,dv=0,x=412,y=224,sig=((1,2,3),))
        with patch.object(live_scene,"hostile_appearance",return_value=True),patch.object(battle,"hostile_appearance",return_value=True), \
                patch.object(battle,"hover_hostile",side_effect=lambda point,frame,*_,**__:(battle.fast_io.hover(*point),(battle.capture(),point))[1]):
            view,*_=self.ready(game,{(-2,0):plain,(1,-2):self.covered},lambda x,y:(x,y)==(576,240))
            point=self.strike(view,(-2,0))
        self.assertEqual(game.hits,[point])
        self.assertIn((576,240),game.pointer)                       # the check did move the pointer away

    def test_an_opponent_that_disappears_under_a_bubble_is_attacked(self):
        """2026-12-23 at 16:18:58: Roselia's own bubble moved over the Wingull beside her. Five attacks were held back."""
        def board(covered):
            game=Game()
            y,x=np.mgrid[:608,:960]
            spot=((x-512)/18)**2+((y-262)/13)**2<=1
            for name in ("plain","lit"):
                a=np.array(getattr(game,name))
                a[spot]=(203,156,131) if covered else (90,60,200)
                setattr(game,name,Image.fromarray(a))
            return game
        foe=dict(du=1,dv=0,x=508,y=256,n=300,lone=True,sig=((90,60,200),(1,2,3),(4,5,6),(7,8,9)))
        for covered in (True,False):
            with self.subTest(covered=covered):
                game=board(covered)
                view,*_=self.ready(game,{(1,0):foe}) if covered else (None,)
                if covered:
                    with patch.object(battle,"gauges",lambda *_:[("green",FACE,60),("green",FACE+40,60),("red",FACE+9,60)]):
                        self.strike(view,(1,0))
                    self.assertEqual(len(game.hits),1)
                else:
                    self.assertFalse(battle_roles.under_a_bubble(game.frame(),(512,272)))

    def test_a_pointer_that_moved_costs_one_attempt_and_not_the_fight(self):
        game=Game()
        view,boundary,action,_=self.ready(game,{(1,-2):self.covered})
        real=game.host.op_click
        def lost(x,y):
            if x>640:
                return real(x,y)
            raise ValueError("Pointer hotspot no longer matches the expected coordinates")
        game.host.op_click=lost
        for tries in (1,2):
            game.open=False
            if tries==2:
                # Asked again as in ready(): on 2026-12-27 at 05:23 a build on a busy computer was too slow for the first plan.
                self.assertTrue(any(boundary.plan(action,game.frame(),view,1,{(1,-2):self.covered}) is not None for _ in range(4)))
            with self.assertRaises(runtime.CombatRecheck):
                self.strike(view,(1,-2))
            self.assertEqual(action.unavailable_turn.get(2),1 if tries==2 else None)
        self.assertEqual(game.hits,[])

    def test_guess_at_a_covered_tile_is_carried_out(self):
        game=Game()
        view,_,action,emit=self.ready(game,{(1,-2):self.covered})
        view.friendly_tiles=set()
        action.equipped,action.end_reason=[LEAF],NO_VISIBLE_TARGET
        spot=lambda q:(5+q["du"],3+q["dv"])
        self.assertTrue(battle.seek_hidden(action,game.frame(),view,[],spot,8,1,emit,"me"))
        self.assertEqual(self.events[-1][0],"trying the tile a tree covers")
        targets=battle.remembered_foes(game.frame(),{},{},(),emit,(1,"me"),(5,3),1)
        self.assertEqual(len(targets),1)
        tile=next(iter(targets))
        view,*_=self.ready(game,targets)
        self.strike(view,tile)
        self.assertEqual(len(game.hits),1)
        # Once a turn, and not when the PP left pay for nothing.
        self.assertFalse(battle.seek_hidden(action,game.frame(),view,[],spot,8,1,emit,"me"))
        emit.guess=None
        view.pp=lambda _:1
        self.assertFalse(battle.seek_hidden(action,game.frame(),view,[],spot,8,1,emit,"me"))

    def test_no_pointer_moves_while_the_turn_start_banner_shows(self):
        moved=[]
        with Image.open(L/"fixtures/turn-banner.png") as image:
            banner=image.convert("RGB")
        self.assertTrue(battle.turn_banner(banner))
        behind=battle.Behind(lambda:banner,lambda *p:moved.append(p),veiled=battle.turn_banner)
        self.assertIsNone(behind.search(banner,"turn"))
        self.assertEqual(moved,[])




class CoveredTileTests(unittest.TestCase):
    """2026-12-23 at 16:42 and 16:43: Scyther stood beside Roselia, its body above the crown that covered its tile. All three
    moves reached it, all were held back in both of her turns, and she fell."""
    def board(self,name):
        with Image.open(L/"fixtures"/(name+".png")) as image:
            board=image.convert("RGB")
        board.info["hud"]={"map":"Happy Forest"}
        return board

    def test_a_move_on_ourselves_goes_past_the_crown(self):
        """2026-12-30 19:11:09: the crown over the middle of our own tile took the click, and Synthesis failed."""
        import see_through
        with Image.open(Path(__file__).with_name("fixtures")/"own-tile-under-a-crown.png") as image:
            board=image.convert("RGB")
        x,y=see_through.around_a_crown(board,(480,256))
        self.assertNotEqual((x,y),(480,256))
        self.assertLess(abs(x-480)/32+abs(y-256)/16,1)                      # still inside the tile
        rows,cols=see_through.tree_pixels(board)
        self.assertFalse(((abs(rows-y)<=1)&(abs(cols-x)<=1)).any())
        self.assertEqual(see_through.around_a_crown(Image.new("RGB",(960,608)),(480,256)),(480,256))

    def test_only_a_trunk_lets_the_click_through(self):
        """2026-12-23 15:10:58: Leech Life on (-1,1) hurt a hidden opponent. One row farther back only leaves are left."""
        board=self.board("hidden-behind-trunk")
        x,y=battle.click_through(board,(416,256))
        self.assertLessEqual(abs(x-416)/32+abs(y-256)/16,.85)               # on this tile and not on the next
        self.assertGreaterEqual(y,266)                                    # below the leaves
        self.assertNotEqual(battle.click_through(board,(416,256),[(x,y)]),(x,y))
        self.assertIsNone(battle.click_through(board,(416,224)))

    def test_our_own_tile_under_the_edge_of_a_crown(self):
        """2026-12-23 20:37:49: the right click for Stun Spore went to (480,256), two pixels inside the leaves."""
        board=self.board("own-tile-under-the-edge-of-a-crown")
        x,y=battle.click_through(board,(480,256))
        self.assertGreater(x,484)
        self.assertLessEqual(abs(x-480)/32+abs(y-256)/16,.85)
        self.assertEqual(battle.click_through(self.board("small-damage-number"),(480,256)),(480,256))

    def test_a_move_on_our_own_tile_goes_all_the_way_to_the_click(self):
        """2026-12-23 21:57:21: Stun Spore failed in planning. Nothing before had run this path with the client's own values."""
        import fast_io
        from adaptive_combat import Card,SLOTS
        open_ground=Game([(0,0)]).lit
        open_ground.info["hud"]={"map":"Happy Forest"}
        spore=Card(2,SLOTS[2],"Stun Spore",6)
        for board,right in ((open_ground,False),(self.board("own-tile-under-the-edge-of-a-crown"),True)):
            board.info["hud"]={"map":"Happy Forest"}
            watch,events=battle.V.Watch(None),[]
            boundary=battle.EncounterBoundary(lambda event,**data:events.append(event))
            watch.boundary=SimpleNamespace(wrap=lambda *_:None)                                # proof of who acts needs a whole fight: see test_control_replay
            foe={(0,1):dict(du=0,dv=1,x=444,y=256,n=300,sig=[])}
            with patch.object(fast_io,"_raw_snap",return_value=board),patch.object(battle.play.tabs_io,"right_click") as click:
                view=battle.adaptive_view(watch,foe,boundary,lambda _:0,snap=lambda:board)
                view.own=lambda _:False                                 # the turn is over once the move is out
                action=AdaptiveTurn()
                self.assertTrue(action.cast_around(view,spore,[],1,6,{(0,1)}))
                self.assertIn("equipped move targeted",events)
                self.assertEqual(click.call_count,1)
                x,y=click.call_args.args
                self.assertLessEqual(abs(x-480)/32+abs(y-256)/16,.85)
                self.assertEqual(x>=486,right)
                # No room at all: close the card by a click elsewhere, and plan again.
                click.reset_mock()
                boundary.unheard=[(i,j) for i in range(450,512,6) for j in range(240,274,6)]
                self.assertTrue(action.cast_around(view,spore,[],2,6,{(0,1)}))
                self.assertIn("no click reaches our own tile under a crown",events)
                self.assertEqual(click.call_count,1)
                x,y=click.call_args.args
                self.assertGreater(abs(x-480)/32+abs(y-256)/16,.99)      # on the tile it would have used the move
                # The other questions a plan asks, with the same real values.
                self.assertIsInstance(view.sheltered(board,set(foe)),set)
                self.assertEqual(view.afflicted(board),{})
                self.assertIs(view.maybe_copy((0,1)),False)
                self.assertEqual(action.poison_first([spore],set(foe),view,view.target_kind,6,board),[spore])
                boundary("equipped move targeted",move="Scratch",tile=[0,1])
                battle.WOUND.look(board)
                self.assertFalse(battle.WOUND.seen)

    def test_ground_that_lights_up_during_the_look_is_nobody(self):
        """2026-12-23 23:12:58: the walking range appeared while a tree turned see-through. Leech Seed went to an empty tile."""
        import rare_look
        solid,opened=self.board("own-tile-lit-under-a-crown"),self.board("range-lit-behind-an-open-tree")
        now=[solid]
        behind=battle.Behind(lambda:now[0],lambda x,y:now.__setitem__(0,opened if x>0 else solid),sleep=lambda s:None)
        self.assertEqual(behind.look([(501,229)]),(1,1))
        for frame in (solid,opened):
            clear=behind.clear(frame)
            clear.info["hud"]={"map":"Happy Forest"}
            seen=battle.adaptive_foes(rare_look.look(battle.V.Watch(None),clear,battle.CASTER),clear)
            self.assertEqual(set(seen),{(0,-1),(1,-2)})

    def test_our_own_tile_is_lit_under_a_crown(self):
        """2026-12-23 23:13:00: only a thin edge of it was in sight, and Stun Spore's card was given up."""
        for name,lit in (("own-tile-lit-under-a-crown",True),("own-tile-under-the-edge-of-a-crown",True),
                         ("range-lit-behind-an-open-tree",False),("red-number-and-sparks",False)):
            board=self.board(name)
            board.info["hud"]={"map":"Happy Forest"}
            self.assertIs(battle.own_tile_lit(board,(480,256),None),lit,name)
            view=battle.adaptive_view(battle.V.Watch(None),{},Mock(plain=0,unheard=[]),lambda _:0,snap=lambda:board)
            self.assertEqual({(p["u"],p["v"]) for p in view.footprint(board,(480,256))["aim"]},{(0,0)} if lit else set(),name)

    def test_no_click_on_a_crown_nor_on_a_body_above_the_tile(self):
        """2026-12-23 19:47: clicks on the crown over Heracross's tile did nothing. 20:25:35: Gloom's head counted for the
        tile behind it. Since 2026-12-30 the free corner of the tile is tried first, and what is left when that did nothing."""
        for name,tile in (("scyther-over-a-crown-lit",(-1,0)),("scyther-over-a-crown-2-lit",(-1,1)),("heracross-under-crown-lit",(1,0))):
            with self.subTest(name=name):
                board=self.board(name)
                watch=battle.V.Watch(None)
                found=battle.adaptive_foes(battle.rare_look.look(watch,board,battle.CASTER),board)
                self.assertIn(tile,found)
                event=battle.EncounterBoundary(lambda *a,**k:None)
                view=battle.adaptive_view(watch,found,event,lambda _:0,snap=lambda:board)
                x,y=480+32*(tile[0]-tile[1]),256+16*(tile[0]+tile[1])
                self.assertEqual(view.sheltered(board,set(found)),set())
                self.assertEqual(battle.click_through(board,(x,y),corner=True),(x-30,y))
                self.assertIsNone(battle.click_through(board,(x,y)))              # not for a guess
                for side in (-30,30):
                    event("click without effect",slot=1,move="Scratch",tile=tile,point=[x+side,y],others=[])
                self.assertEqual(view.sheltered(board,set(found)),{tile})
                aim={(p["u"],p["v"]) for p in view.footprint(board,(480,256))["aim"]}
                self.assertNotIn(tile,aim)
        self.assertTrue({(-1,0),(0,-1)}<=aim)                             # Gloom and Cherrim, in the open

    def test_nobody_walks_onto_a_body_that_is_one_too_many(self):
        """2026-12-23 15:33:13: Double Team shows six bodies for four health bars."""
        with Image.open(L/"fixtures/six-bodies-four-bars.png") as image:
            board=image.convert("RGB")
        board.info["hud"]={"map":"Happy Forest"}
        watch=battle.V.Watch(None)
        found=battle.adaptive_foes(battle.rare_look.look(watch,board,battle.CASTER),board)
        self.assertEqual(set(found),{(0,-1),(1,0),(1,-3),(1,-2)})          # the four nearest
        view=battle.adaptive_view(watch,found,lambda *a,**k:None,lambda _:0,snap=lambda:board)
        steps={(p["u"],p["v"]) for p in view.footprint(board,(480,256))["movement"]}
        self.assertFalse(steps&{(0,-1),(1,-2),(1,0),(1,-3)})
        self.assertEqual({other for foe in found.values() for other in foe["also"]},{(2,-4),(3,-4)})
        self.assertEqual(steps,{(-1,0),(-1,-1),(-1,-2)})               # they close off everything else

    def test_covered_is_unknown_and_not_unlit(self):
        with Image.open(L/"fixtures/scyther-over-a-crown-lit.png") as image:
            board=image.convert("RGB")
        self.assertTrue(battle.tile_unseen(board,(-1,0)))
        for tile in ((-1,1),(-2,0),(1,0),(2,1),(-2,-4)):               # half covered, lit, and plain grass
            self.assertFalse(battle.tile_unseen(board,tile),tile)
        from adaptive_combat import whole_shape
        self.assertIn((-1,0),whole_shape({(0,-1),(1,0)}))              # what was left to see of Attack
        self.assertEqual(whole_shape({(1,0)}),{(1,0)})

    def test_the_same_opponent_is_not_doubted_twice_in_a_turn(self):
        """Its colors were not found again, and the next plan sees somebody on that tile once more: attack."""
        foe=lambda:dict(du=1,dv=0,x=508,y=256,n=300,lone=True,sig=((9,9,9),(8,8,8),(7,7,7),(6,6,6)))
        emit=battle.EncounterBoundary(lambda *a,**k:None)
        watch=SimpleNamespace(floor=None)
        held=dict(move="Attack",occupied=[(1,0)])
        def trusted():
            foes={(1,0):foe()}
            battle.adaptive_view(watch,foes,emit,lambda _:0)
            return bool(foes[1,0].get("trusted"))
        self.assertFalse(trusted())
        emit("attack withheld",check="tile not highlighted",**held)
        self.assertFalse(trusted())
        emit("attack withheld",check="colors not found",**held)
        self.assertTrue(trusted())
        with patch.object(battle_roles,"gauges",lambda *_:[("green",FACE,60),("red",FACE+9,60)]):
            board=Game().plain
            self.assertTrue(battle_roles.hostile_appearance(board,dict(foe(),trusted=True)))
            self.assertFalse(battle_roles.hostile_appearance(board,foe()))
        emit("walk clicked",tile=(0,1))
        self.assertFalse(trusted())


class LeavingCoverTests(unittest.TestCase):
    def test_a_step_out_of_cover_goes_where_an_attack_is_possible(self):
        """2026-12-23 12:32:50: one step left cover first, and Magical Leaf reached nobody afterwards."""
        action=SimpleNamespace(equipped=[LEAF],approach_offsets=lambda _:ring(3))
        paint=dict(aim=[],movement=[dict(u=u,v=v,x=480+32*(u-v),y=256+16*(u+v),step=(480+32*(u-v),256+16*(u+v)),coverage=1.)
                                    for u,v in ring(3)])
        foes={(-2,-4)}
        posts=battle.attack_posts(action,foes,foes|{(-1,0)})
        tile=battle.escape_tile(paint,3,{(-1,0)},foes,posts)
        self.assertIn((tile["u"],tile["v"]),posts)
        self.assertEqual(abs(tile["u"])+abs(tile["v"]),3)
        # Out of reach this turn: no step may lead away from the way there.
        far={(0,-7)}
        tile=battle.escape_tile(paint,2,{(-1,0)},far,battle.attack_posts(action,far,far))
        self.assertEqual((tile["u"],tile["v"]),(0,-1))


if __name__=="__main__":
    unittest.main()
