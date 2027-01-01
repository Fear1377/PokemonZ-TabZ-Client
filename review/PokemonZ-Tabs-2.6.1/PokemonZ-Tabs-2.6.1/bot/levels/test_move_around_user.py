"""Moves without a target that hit everybody beside the user, played against a small stand-in for the game's rules."""
from types import SimpleNamespace
import time
from dataclasses import replace
import unittest
from unittest.mock import patch

from test_combat_responsiveness import ac,frame
from see_through import Behind


class Field:
    """Tiles are arena tiles. Own-tile moves go off on a right click on the own tile and are closed by one beside it."""
    RANGE=dict(attack=1,megadrain=2,magicalleaf=3,gigadrain=2)

    def __init__(self,me,foe,mate,moves=("Attack PP 5","Petal Dance PP 5","Magical Leaf PP 4","Mega Drain PP 3"),locked=False):
        self.me,self.foe,self.mate,self.moves,self.locked=me,foe,mate,moves,locked
        self.pp,self.mp,self.open=6,3,None
        self.lines,self.used,self.events=[],[],[]
        self.bar=60
        board=frame()
        def capture():
            im=board.copy()
            im.info.update(captured=time.monotonic(),hud=dict(board.info["hud"]))
            return im
        self.phase=SimpleNamespace(actor="me",capture=capture,own=lambda _:True,subject=lambda _:"me",
            read_cards=lambda _:[ac.parse_card(i,ac.SLOTS[i],[text]) for i,text in enumerate(self.moves)],
            pp=lambda _:self.pp,mp=lambda _:self.mp,health=lambda _:1,caster=lambda _:"Tester",
            log=lambda _:list(self.lines),reds=lambda _:[self.bar],record=lambda event,**v:self.events.append((event,v)),
            select_card=self.select,cancel_card=self.close,cast_here=self.cast,click=self.walk_or_fail,click_here=self.hit,
            step=self.step,footprint=lambda *_:self.paint(),confirm=lambda im,point,tile:(im,point),rank=lambda _:0,
            friendly_count=1)
        self.action=ac.AdaptiveTurn()

    def rel(self,tile): return tile[0]-self.me[0],tile[1]-self.me[1]

    def paint(self):
        spot=lambda t:dict(u=t[0],v=t[1],x=480+32*(t[0]-t[1]),y=256+16*(t[0]+t[1]))
        taken={self.rel(self.foe),self.rel(self.mate)}
        if self.open:
            name=ac.key(self.open.name)
            return dict(aim=[spot(t) for t in ([(0,0)] if name not in self.RANGE else ac.ring(self.RANGE[name]))],movement=[])
        return dict(aim=[],movement=[dict(spot(t),step=(0,0)) for t in ac.ring(self.mp)-taken])

    def select(self,card):
        if self.locked and ac.key(card.name)!="petaldance":
            self.lines.append("You can only use Petal Dance!")
        elif card.cost<=self.pp:
            self.open=card

    def close(self,_): self.open=None

    def spend(self,card):
        self.used.append(card.name);self.pp-=card.cost;self.open=None
        self.lines.append(f"Tester used {card.name}")

    def cast(self,card):
        self.spend(card);self.locked=True
        if ac.distance(self.me,self.foe)==1: self.bar-=18
        if ac.distance(self.me,self.mate)==1: raise AssertionError("hit our own partner")

    def hit(self,*_): self.bar-=9;self.spend(self.open)

    def walk_or_fail(self,*_): raise AssertionError("no plain click expected")

    def step(self,_,point,mp):
        a,b=(point[0]-480)/32,(point[1]-256)/16
        u,v=int((a+b)/2),int((b-a)/2)
        self.me=self.me[0]+u,self.me[1]+v
        self.mp-=abs(u)+abs(v)
        return self.mp,True

    def turn(self,number=9):
        self.action.personal_turn=number
        self.phase.friendly_tiles=set()
        with patch.object(ac,"gauges",return_value=[("green",0,60),("green",0,60),("red",0,60)]):
            for _ in range(12):
                self.phase.friendly_tiles={self.rel(self.mate)}
                if not self.action.act(self.phase.capture(),number,{self.rel(self.foe):{}},self.phase):
                    break
        return self.used


class Crowd(Field):
    """Three opponents. Clicks on the covered ones do nothing."""
    def __init__(self,foes,covered,**more):
        super().__init__((4,4),foes[0],(8,8),**more)
        self.foes,self.covered,self.clicked=foes,covered,[]
        self.phase.confirm=self.confirm
        self.phase.target_kind=lambda tile:self.kinds.get((tile[0]+self.me[0],tile[1]+self.me[1]))
        self.kinds={}

    def confirm(self,im,point,tile):
        self.aimed=tile[0]+self.me[0],tile[1]+self.me[1]
        return im,point

    def paint(self):
        tiles=super().paint()
        for p in tiles["aim"]:
            if (p["u"]+self.me[0],p["v"]+self.me[1]) in self.covered: p["inferred"]=self.marked
        return tiles
    marked=False

    def hit(self,*_):
        self.clicked.append((self.open.name,self.aimed))
        if self.aimed not in self.covered: super().hit()

    def turn(self,number=9):
        self.action.personal_turn=number
        self.phase.friendly_tiles={self.rel(self.mate)}
        clock=[0.]
        def tick(seconds=0): clock[0]+=max(seconds,.01)
        def now(): clock[0]+=.01;return clock[0]
        with patch.object(ac,"gauges",return_value=[("green",0,60),("green",0,60),("red",0,60)]), \
                patch.object(ac.time,"monotonic",now),patch.object(ac.time,"sleep",tick):
            for _ in range(12):
                if not self.action.act(self.phase.capture(),number,{self.rel(foe):{} for foe in self.foes},self.phase): break
        return self.used


class ClickWithoutEffect(unittest.TestCase):
    """2026-12-23 19:46 to 19:49: four cards a turn on one covered tile, with Gloom and Cherrim beside Roselia in the open."""
    MOVES=("Attack PP 5","Giga Drain PP 5","Magical Leaf PP 4","Mega Drain PP 3")
    FOES=[(5,4),(3,4),(4,3)]

    def test_the_next_card_goes_to_somebody_else(self):
        field=Crowd(self.FOES,{(5,4)},moves=self.MOVES)
        field.phase.rank=lambda tile:tile!=(1,0)                 # the covered one is preferred
        self.assertTrue(field.turn())
        self.assertLessEqual(len([1 for _,tile in field.clicked if tile==(5,4)]),1)
        told=[v for e,v in field.events if e=="click without effect"]
        self.assertEqual([v["tile"] for v in told],[(1,0)])
        self.assertEqual(field.clicked[0][0],field.clicked[1][0])          # the card itself is fine
        # While it stands there the next turn doesn't try it again.
        field=Crowd(self.FOES,{(5,4)},moves=self.MOVES)
        field.phase.rank=lambda tile:tile!=(1,0)
        field.action.turn,field.action.dead=9,{(1,0)}
        self.assertTrue(field.turn(10))
        self.assertNotIn((5,4),[tile for _,tile in field.clicked])

    def test_open_opponents_come_first(self):
        field=Crowd(self.FOES,{(5,4)},moves=self.MOVES)
        field.marked=True
        field.phase.rank=lambda tile:tile!=(1,0)
        self.assertTrue(field.turn())
        self.assertNotIn((5,4),[tile for _,tile in field.clicked])

    def test_the_only_opponent_is_tried_with_every_card(self):
        field=Crowd([(5,4)],{(5,4)},moves=self.MOVES)
        field.turn()
        self.assertGreater(len(field.clicked),1)

    def test_our_own_tile_under_a_crown(self):
        field=Crowd([(5,4)],set(),moves=("Petal Dance PP 5","Magical Leaf PP 4"))
        field.phase.own_spot=lambda _:None
        field.phase.cast_here=lambda _:self.fail("the tree would take this click")
        self.assertEqual(field.turn(5),["Magical Leaf"])
        self.assertIsNone(field.open)

    def test_after_encore_the_last_move_comes_first(self):
        """2026-12-23 20:25:06 and 20:25:48: Mega Drain and Giga Drain were refused before Magical Leaf, twice."""
        field=Crowd([(5,4)],set(),moves=("Mega Drain PP 3","Giga Drain PP 5","Magical Leaf PP 4"))
        field.action.last_used="magicalleaf"
        select,tried=field.phase.select_card,[]
        def refuse(card):
            tried.append(card.name)
            if field.encore and card.name!="Magical Leaf":
                field.lines.append(f"The crowd is booing you as they notice {card.name} :c")
            else: select(card)
        field.phase.select_card=refuse
        field.encore=True
        self.assertEqual(field.turn(5),["Magical Leaf"])
        self.assertLessEqual(tried.index("Magical Leaf"),1)              # one refusal is enough to know
        field.pp,field.used=6,[];tried.clear()
        self.assertEqual(field.turn(6),["Magical Leaf"])
        self.assertEqual(tried[0],"Magical Leaf")
        field.pp,field.used,field.encore=6,[],False;tried.clear()
        self.assertEqual(field.turn(7)[0],"Mega Drain")                  # and then the others get their chance again

    def test_the_last_move_comes_first_once_the_text_names_encore(self):
        for line,first in (("Wild Cleffa used Encore","Magical Leaf"),("Wild Cleffa used Sing","Mega Drain")):
            field=Crowd([(5,4)],set(),moves=("Mega Drain PP 3","Giga Drain PP 5","Magical Leaf PP 4"))
            field.action.last_used="magicalleaf"
            field.lines.append("Wild Riolu used Feint")
            field.action.forced_log=list(field.lines)
            field.lines.append(line)
            self.assertEqual(field.turn(5)[0],first,line)

    def test_the_crowd_boos_our_partner(self):
        """2026-12-23 23:20:56: Parasect's lines name him and don't say "you"."""
        for line,move in (("The crowd is booing Ally Paras as they notice Leech Seed :c","Leech Seed"),
                          ("The crowd is booing you as they notice Mega Drain :c","Mega Drain")):
            self.assertEqual(ac.ENCORED.search(line)[1],move)
        self.assertIsNone(ac.ENCORED.search("The crowd is booing Wild Heracross as they notice Tackle :c"))

    def test_steps_up_for_toxic(self):
        """2026-12-23 23:20:46: Heracross stood three tiles away with 40 of 60, and Magical Leaf took 7."""
        def field(foes,health=1.,bar=40):
            field=Crowd(foes,set(),moves=("Toxic PP 6","Magical Leaf PP 4"))
            field.RANGE=dict(Field.RANGE,toxic=2)
            field.phase.target_kind=lambda _:"Heracross"
            field.phase.target_bar=lambda _:bar
            field.phase.health=lambda _:health
            return field
        with patch.dict("adaptive_combat.FRAIL",clear=True):
            x,y=4,4
            far=field([(x+3,y)])
            self.assertEqual(far.turn(5),["Toxic"])
            self.assertEqual(ac.distance(far.me,(x+3,y)),2)
            self.assertNotIn("Toxic",field([(x+3,y)],health=.4).turn(5))
            self.assertNotIn("Toxic",field([(x+3,y)],bar=25).turn(5))

    def standoff(self,gap,kind="Heracross",mate=(-3,0),actor="me",moves=("Attack PP 5","Giga Drain PP 5"),**more):
        x,y=20,20
        field=Crowd([(x+gap,y)],set(),moves=moves)
        field.mate=(x+mate[0],y+mate[1]);field.me=(x,y)
        field.phase.target_kind=lambda _:kind
        field.phase.actor=actor
        for name,value in more.items(): setattr(field.phase,name,value)
        return field

    def test_no_walk_into_the_reach_of_a_strong_one(self):
        """2026-12-24 00:07:25: from 7 to 4 tiles away from a Heracross without an attack, and his turn took 60 of 102."""
        gap=lambda field:ac.distance(field.me,field.foes[0])
        field=self.standoff(7)
        self.assertEqual(field.turn(1),[])
        self.assertEqual(gap(field),7)
        self.assertEqual(field.action.end_reason,ac.HOLD_OUT_OF_REACH)
        self.assertIn(field.action.end_reason,ac.INTENTIONAL_HOLDS)
        # He comes: now an attack is a walk away, and it is taken.
        field.foes=[(field.me[0]+4,field.me[1])];field.pp,field.mp=6,3
        self.assertTrue(field.turn(2))
        # He stays away: after two such turns she walks up as usual.
        field=self.standoff(8)
        for turn in (1,2):
            field.pp,field.mp=6,3
            field.turn(turn)
            self.assertEqual(gap(field),8)
        field.pp,field.mp=6,3
        field.turn(3)
        self.assertEqual(gap(field),5)
        # Far away: closer, but not too close.
        far=self.standoff(10)
        far.turn(1)
        self.assertEqual(gap(far),8)
        # An attack that a walk opens always comes first, and an ordinary opponent is approached.
        self.assertTrue(self.standoff(5).turn(1))
        plain=self.standoff(7,kind="Gloom")
        plain.turn(1)
        self.assertEqual(gap(plain),4)
        # He is busy with Parasect: help.
        busy=self.standoff(7,mate=(8,0))
        busy.turn(1)
        self.assertEqual(gap(busy),4)

    def forest(self,foes,kinds,me=(4,7),mate=(4,6),moves=("Attack PP 5","Toxic PP 6","Magical Leaf PP 4","Mega Drain PP 3"),health=1,crowns=(),**more):
        """The board of the fight of 2026-12-24 04:19:47, with the tiles of its log."""
        field=Crowd(list(foes),set(),moves=moves)
        field.me,field.mate,field.kinds=me,mate,dict(zip(foes,kinds))
        field.RANGE=dict(Field.RANGE,toxic=2,megadrain=2,magicalleaf=3)
        field.phase.health=lambda _:health
        field.phase.friendly_tiles={field.rel(mate)}
        field.phase.roster_kinds=lambda:list(kinds)
        for name,value in more.items(): setattr(field.phase,name,value)
        element=dict(attack="???",toxic="Poison",magicalleaf="Grass",megadrain="Grass")
        field.action.equipped=[replace(card,visible_type=element[ac.key(card.name)]) for card in field.phase.read_cards(None)]
        field.action.turn=field.action.personal_turn=3
        tiles=field.paint()
        tiles["movement"]=[dict(t,covered=(t["u"]+me[0],t["v"]+me[1]) in crowns) for t in tiles["movement"]
                           if (t["u"]+me[0],t["v"]+me[1]) not in foes]
        return field,tiles,{field.rel(foe) for foe in foes}

    def test_toxic_from_under_a_crown_when_there_is_no_other_place(self):
        for crowns in (set(),{(x,y) for x in range(10) for y in range(10)}):
            field,tiles,visible=self.forest([(5,5)],["Scyther"],crowns=crowns)
            field.action.poison_far=set(visible)
            self.assertTrue(field.action.walk_to_poison(None,field.phase,tiles,visible))
            self.assertEqual(ac.distance(field.me,(5,5)),2)
        # Two tiles away behind Parasect: the card stays closed, and for a Scyther she looks for another place.
        for kind,far in (("Vigoroth",False),("Scyther",True)):
            with patch.dict(ac.FRAIL,{kind:10},clear=True):
                field,tiles,visible=self.forest([(4,5)],[kind])
                cards=field.action.poison_first(field.action.equipped,visible,field.phase,field.phase.target_kind,6)
                self.assertNotIn("Toxic",[card.name for card in cards])
                self.assertEqual(bool(field.action.poison_far),far)

    def test_a_step_to_one_that_does_not_resist(self):
        """04:20:15: two Mega Drains took 4 of 60 from a Scyther, with a Vigoroth two steps away behind Parasect."""
        foes,kinds=[(5,6),(4,5),(7,9)],["Scyther","Vigoroth","Pachirisu"]
        def go(bars=60,pp=6,kinds=kinds,**more):
            field,tiles,visible=self.forest(foes,kinds,target_bar=lambda _:bars,**more)
            return field.action.turn_to_softer(None,field.phase,tiles,visible,field.phase.target_kind,pp),field
        moved,field=go()
        self.assertTrue(moved)
        self.assertNotEqual(field.me,(4,7))
        self.assertIn(field.events[-1][1]["kind"],("Vigoroth","Pachirisu"))
        self.assertFalse(field.action.turn_to_softer(None,field.phase,field.paint(),{(1,1)},field.phase.target_kind,6))     # once a turn
        self.assertFalse(go(bars=10)[0])                                    # finish him instead
        self.assertFalse(go(kinds=["Vigoroth"]*3)[0])                       # this one does not resist
        self.assertFalse(go(kinds=["Scyther"]*3)[0])                        # all of them do
        self.assertFalse(go(kinds=["Scyther",None,None])[0])                # nobody knows about the others
        self.assertFalse(go(pp=2)[0])
        # As it was: a second Vigoroth in Magical Leaf's reach, and Mega Drain reaches only the Scyther.
        foes=[(5,6),(4,5),(5,9)]
        self.assertFalse(go(kinds=["Scyther","Vigoroth","Vigoroth"])[0])
        field,_,_=self.forest(foes,["Scyther","Vigoroth","Vigoroth"],moves=("Magical Leaf PP 4","Mega Drain PP 3"))
        field.action.equipped=[]
        with patch.dict(ac.FRAIL,Vigoroth=24,Scyther=24):
            field.turn(3)
        self.assertEqual(field.clicked[0],("Magical Leaf",(5,9)))

    def test_out_of_reach_after_the_attacks(self):
        """04:21:41: a Scyther took 68 of 102 at once. It had stood under a crown."""
        def go(foes,kinds,health=.66,**more):
            field,tiles,visible=self.forest(foes,kinds,health=health,**more)
            return field.action.leave_reach(None,field.phase,tiles,visible,health,3,field.phase.target_kind),field
        moved,field=go([(4,4)],["Scyther"])
        self.assertTrue(moved)
        self.assertGreaterEqual(ac.distance(field.me,(4,4)),5)
        self.assertEqual(field.action.retreated_turn,3)
        self.assertFalse(go([(4,4)],["Scyther"],health=.9)[0])
        self.assertFalse(go([(4,4)],["Vigoroth"])[0])
        self.assertFalse(go([(4,1)],["Scyther"])[0])                         # already out of reach
        hidden=dict(crowns={(5,7),(5,6)},roster_kinds=lambda:["Vigoroth","Scyther"])
        moved,field=go([(3,3)],["Vigoroth"],**hidden)
        self.assertTrue(moved)
        self.assertTrue(field.events[-1][1]["unseen"])
        self.assertGreaterEqual(min(ac.distance(field.me,t) for t in hidden["crowns"]),3)
        self.assertFalse(go([(3,3)],["Vigoroth"],crowns={(5,7)})[0])         # nobody strong is missing

    def test_no_waiting_while_ordinary_opponents_have_the_partner_to_themselves(self):
        """2026-12-31 12:38:58: two turns eight tiles away from a Heracross, a Vigoroth and a Pachirisu, at full health."""
        def after(health,kinds=("Heracross","Vigoroth","Pachirisu"),mate=(2,7)):
            field=Crowd([(1,2),(6,2),(8,1)],set(),moves=("Leech Seed PP 3","Magical Leaf PP 4","Mega Drain PP 3"))
            field.RANGE=dict(Field.RANGE,leechseed=3,megadrain=2,magicalleaf=3)
            field.me,field.mate=(8,8),mate
            field.phase.friendly_tiles={field.rel(mate)} if mate else set()
            field.phase.actor,field.phase.health="me",lambda _:health
            field.phase.target_kind=lambda tile:dict(zip(map(field.rel,field.foes),kinds)).get(tile)
            field.turn(1)
            return field.action.end_reason==ac.HOLD_OUT_OF_REACH,min(ac.distance(field.me,foe) for foe in field.foes)
        self.assertEqual(after(1.),(False,4))
        self.assertTrue(after(.4)[0])                                        # hurt: let them come
        self.assertTrue(after(1.,kinds=("Heracross","Scyther","Heracross"))[0])

    def test_parasect_does_not_leave_roselia_alone(self):
        moves=("Leech Life PP 5","Scratch PP 3")
        for mate,left in (((-2,0),7),((3,0),4)):             # she is 9 or 4 tiles away from him
            field=self.standoff(7,mate=mate,actor="ally",moves=moves)
            field.RANGE=dict(Field.RANGE,leechlife=2,scratch=1)
            field.action.equipped=[ac.parse_card(i,ac.SLOTS[i],[text]) for i,text in enumerate(moves)]
            field.action.turn,field.action.personal_turn=1,1
            field.phase.friendly_tiles={field.rel(field.mate)}
            back=field.action.stay_back(field.phase.capture(),field.phase,field.paint(),{(7,0)},(0,0),3)
            self.assertIs(back,False if left==7 else None)
        field.phase.friendly_tiles=set()                    # she fainted
        self.assertIsNone(field.action.stay_back(field.phase.capture(),field.phase,field.paint(),{(7,0)},(0,0),3))

    def test_a_walk_counts_every_move(self):
        """2026-12-24 10:14:10: three tiles towards a Pachirisu, and then nothing reached him. Leech Seed would have after two."""
        def go(moves,actor="ally",crowns=(),foes=((6,6),(7,5),(6,3)),**ranges):
            field=Crowd(list(foes),set(),moves=moves)
            field.me,field.mate=(3,8),(6,5)
            field.RANGE=dict(Field.RANGE,leechlife=2,scratch=1,leechseed=3,toxic=2,**ranges)
            field.phase.actor=actor
            field.phase.footprint=lambda *_:paint()
            field.phase.centered_partner=lambda _:actor=="ally"
            def paint():
                tiles=field.paint()
                trunk=field.rel((6,8))
                tiles["solid"]={trunk}
                tiles["movement"]=[t for t in tiles["movement"] if (t["u"],t["v"])!=trunk]
                for t in tiles["movement"]:
                    if (t["u"]+field.me[0],t["v"]+field.me[1]) in crowns: t["covered"]=True
                return tiles
            with patch.object(ac,"partner_hud",return_value=dict(name="Ally Paras",pp=6,mp=3)):
                used=field.turn(3)
            return used,field.me
        crowns={(4,6),(5,7)}                                                   # the only places for Leech Life
        for moves in (("Leech Seed PP 3","Scratch PP 3","Stun Spore PP 5","Leech Life PP 5"),
                      ("Leech Seed PP 3","Scratch PP 3"),("Leech Seed PP 3","Leech Life PP 5")):
            for actor in ("ally","me"):
                with self.subTest(moves=moves,actor=actor):
                    used,_=go(moves,actor,crowns)
                    self.assertTrue(used)
                    # Since 2026-12-31 a tile under a crown counts for an attack, as long as no open one does.
                    self.assertEqual(used[0],"Leech Life" if "Leech Life PP 5" in moves else "Leech Seed")
        used,_=go(("Leech Seed PP 3","Scratch PP 3","Leech Life PP 5"))        # in the open the direct attack comes first
        self.assertEqual(used[0],"Leech Life")

    def test_the_last_one_only_attacks(self):
        """2026-12-24 00:07:59: Roselia fainted, and the game ended the fight 23 seconds later."""
        moves=("Leech Seed PP 3","Stun Spore PP 5","Leech Life PP 5","Scratch PP 3")
        used={}
        for kind in ("Scyther","Heracross"):
            field=self.standoff(1,kind=kind,actor="ally",moves=moves)
            field.RANGE=dict(Field.RANGE,leechlife=2,scratch=1,leechseed=3)
            field.phase.last_stand=True
            field.phase.friendly_count=0
            with patch.object(ac,"partner_hud",return_value=dict(name="Ally Paras",pp=6,mp=3)):
                used[kind]=field.turn(3)
        self.assertEqual(used,{"Scyther":["Scratch","Scratch"],"Heracross":["Scratch","Scratch"]})

    def test_a_step_and_an_attack_before_a_seed(self):
        """2026-12-31 17:12:16: Leech Seed from three tiles away, then a step, and 3 PP were too few for Leech Life."""
        moves=("Stun Spore PP 5","Leech Life PP 5","Giga Drain PP 5","Leech Seed PP 3")
        def used(far,strong=False):
            with patch.object(ac,"partner_hud",return_value=dict(name="Ally Paras",pp=6,mp=3)):
                field=self.standoff(far,kind="Pachirisu",actor="ally",moves=moves)
                field.RANGE=dict(Field.RANGE,leechlife=2,gigadrain=2,leechseed=3)
                field.phase.centered_partner=lambda _:True
                field.phase.strong=strong
                return field.turn(3)
        self.assertIn(used(3),(["Leech Life"],["Giga Drain"]))
        self.assertEqual(used(3,True),["Leech Seed"])                    # a boss gets the seed first

    def test_a_usual_large_one_is_no_boss(self):
        import campaign_battle as battle
        sized=lambda name,**foe:battle.boss_sized({(0,-2):foe},lambda _:name)
        self.assertFalse(sized("Kangaskhan",large=True))
        self.assertFalse(sized("Graveler"))
        self.assertTrue(sized("Golem",large=True))
        self.assertTrue(sized(None,large=True))
        from PIL import Image
        # 19:57:40: a Kangaskhan between two others, and its name was not known.
        def nameless(area,*log):
            frame=Image.new("RGB",(960,608)); frame.info["hud"]=dict(map=area,log=log)
            return battle.boss_sized({(0,-2):dict(large=True)},lambda _:None,frame)
        self.assertFalse(nameless("Gravel Mountain","Wild Kangaskhan used Headbutt"))
        self.assertTrue(nameless("Gravel Mountain","Boss Golem used Rollout"))
        self.assertTrue(nameless("Happy Forest"))
        self.assertTrue(battle.boss_sized({(0,-2):dict(large=True),(3,0):dict(large=True)},{(0,-2):"Onix",(3,0):"Golem"}.get))

    def test_no_seed_while_leech_life_is_a_walk_away(self):
        """2026-12-31 18:28:17 and 18:24:50: a seed each time, and 3 PP left over beside an opponent."""
        def go(me,mate,foes,crowns=(),hidden=()):
            field=Crowd(list(foes),set(),moves=("Stun Spore PP 5","Leech Life PP 5","Giga Drain PP 5","Leech Seed PP 3"))
            field.me,field.mate=me,mate
            field.RANGE=dict(Field.RANGE,leechlife=2,gigadrain=2,leechseed=3)
            field.phase.actor,field.phase.centered_partner="ally",lambda _:True
            def paint():
                tiles=field.paint()
                place=lambda t:(t["u"]+field.me[0],t["v"]+field.me[1])
                tiles["movement"]=[dict(t,covered=place(t) in crowns) for t in tiles["movement"] if place(t) not in hidden and place(t) not in foes]
                return tiles
            def key_step(_,name,mp):
                field.me=field.me[0]+{"Left":-1,"Right":1}.get(name,0),field.me[1]+{"Up":-1,"Down":1}.get(name,0)
                field.mp-=1
                return field.mp,True
            def hidden_steps(_,tiles,mp):
                near={(t["u"],t["v"]) for t in tiles["movement"] if not t.get("covered")}|{(0,0)}
                spots={field.rel(t) for t in hidden}
                return {t:("Up",None if t==(0,-1) else (t[0],t[1]+1)) for t in spots if 0<ac.distance((0,0),t)<=mp and (t[0],t[1]+1) in near}
            field.phase.footprint=lambda *_:paint()
            field.phase.hidden_steps,field.phase.key_step=hidden_steps,key_step
            with patch.object(ac,"partner_hud",return_value=dict(name="Ally Paras",pp=6,mp=3)):
                return field.turn(3)
        drains=(["Leech Life"],["Giga Drain"])
        # The only tiles for an attack lie under a crown, once with their paint in sight, once without.
        self.assertIn(go((4,8),(5,6),[(4,4),(5,4)],crowns={(4,5),(5,6)},hidden={(4,6)}),drains)
        self.assertIn(go((4,8),(5,6),[(4,4),(5,4)],hidden={(4,6),(4,5)}),drains)
        # One stands in range behind Roselia, the other can be reached with a step.
        self.assertIn(go((2,4),(3,4),[(3,2),(4,4)]),drains)

    def test_the_last_one_goes_for_whom_it_can_beat(self):
        """2026-12-31 16:44:59: Roselia had fainted, two Scyther had 10 and 36 left, and the bars stood still from then on."""
        moves=("Leech Life PP 5","Scratch PP 3")
        shown={('Ally Paras','leechlife','Scyther'):[5,100],('Ally Paras','scratch','Scyther'):[5,40]}
        with patch.dict(ac.MATE_HITS,shown,clear=True), patch.object(ac,"partner_hud",return_value=dict(name="Ally Paras",pp=6,mp=3)):
            field=self.standoff(1,kind="Scyther",actor="ally",moves=moves)
            field.RANGE=dict(Field.RANGE,leechlife=2,scratch=1)
            field.phase.last_stand=True
            field.phase.friendly_count=0
            field.phase.target_bar=lambda _:36
            field.phase.caster=lambda _:"Ally Paras"
            self.assertEqual(field.turn(3),["Leech Life"])
            self.assertEqual(field.action.lone_hit(field.action.equipped[0],"Scyther",field.phase,field.phase.capture()),20)
            self.assertEqual(field.action.alone_since,field.action.personal_turn)
            # The bars stand still, so what he takes is counted here.
            field=self.standoff(1,kind="Scyther",actor="ally",moves=moves)
            field.RANGE=dict(Field.RANGE,leechlife=2,scratch=1)
            field.phase.last_stand=True
            field.phase.friendly_count=0
            field.phase.target_bar=lambda _:36
            field.phase.reds=lambda _:[10,36]
            field.phase.caster=lambda _:"Ally Paras"
            field.phase.log=lambda _:[line.replace("Tester","Ally Paras") for line in field.lines]
            field.turn(3)
            self.assertEqual(dict(field.action.dealt),{("Scyther",36):20})

    def test_a_blocked_way_and_a_step_back(self):
        field=self.standoff(5)
        field.action.equipped=[ac.parse_card(0,ac.SLOTS[0],["Attack PP 5"])]      # five tiles, and one attack from beside him
        field.action.turn=field.action.personal_turn=1
        field.phase.friendly_tiles=set()
        self.assertIs(field.action.stay_back(field.phase.capture(),field.phase,field.paint(),{(5,0)},(0,0),3),True)
        self.assertEqual(ac.distance(field.me,field.foes[0]),6)
        self.assertEqual(field.action.kept_back,{1})
        field=self.standoff(5)
        field.action.equipped=[ac.parse_card(0,ac.SLOTS[0],["Attack PP 5"])]
        field.action.turn=field.action.personal_turn=1
        field.phase.step=lambda *_:(3,False)
        field.phase.friendly_tiles=set()
        self.assertIs(field.action.stay_back(field.phase.capture(),field.phase,field.paint(),{(5,0)},(0,0),3),True)
        self.assertEqual(len(field.action.blocked),1)
        near=self.standoff(3)
        near.action.equipped=field.action.equipped
        near.action.turn=near.action.personal_turn=1
        still=dict(aim=[],movement=[])
        self.assertIsNone(near.action.stay_back(near.phase.capture(),near.phase,still,{(3,0)},(0,0),3))      # cornered

    def test_under_the_middle_of_a_crown(self):
        shelter=lambda field:lambda _,tiles:{field.rel(foe) for foe in field.covered}&set(tiles)
        field=Crowd(self.FOES,{(5,4)},moves=self.MOVES)
        field.phase.sheltered=shelter(field)
        self.assertTrue(field.turn())
        self.assertNotIn((5,4),[tile for _,tile in field.clicked])
        alone=Crowd([(5,4)],{(5,4)},moves=self.MOVES)
        alone.phase.sheltered=shelter(alone)
        self.assertEqual(alone.turn(),[])
        self.assertEqual(alone.clicked,[])
        self.assertGreaterEqual(ac.distance(alone.me,(5,4)),3)            # it has to come out to reach us

    def test_nearly_fainted_it_leaves_the_one_under_a_crown(self):
        """2026-12-30 11:54:52: Parasect with 6 of 60 and three steps stayed four tiles from a Heracross, and fell."""
        gone={}
        for health in (.1,1):
            field=Crowd([(4,8)],{(4,8)},moves=self.MOVES)
            field.mp=3
            field.phase.health=lambda _,health=health:health
            field.phase.sheltered=lambda _,tiles:{field.rel(foe) for foe in field.covered}&set(tiles)
            self.assertEqual(field.turn(),[])
            gone[health]=ac.distance(field.me,(4,8))
        self.assertEqual(gone,{.1:7,1:4})

    def test_a_move_without_a_target_for_one_under_a_crown(self):
        """2026-12-24 08:34:45: nobody else was in reach, and the turn passed on a walk away from the Vigoroth."""
        def field(moves,far=(4,12)):
            crowd=Crowd([far,(7,4)],{(7,4)},moves=moves)
            crowd.phase.sheltered=lambda _,tiles:{crowd.rel(foe) for foe in crowd.covered}&set(tiles)
            return crowd
        spore=field(("Leech Seed PP 3","Stun Spore PP 5","Leech Life PP 5","Scratch PP 3"))
        cast,at=spore.phase.cast_here,[]
        spore.phase.cast_here=lambda card:(at.append(ac.distance(spore.me,(7,4))),cast(card))
        self.assertEqual(spore.turn(),["Stun Spore"])
        self.assertEqual(at,[1])
        self.assertEqual((spore.mp,ac.distance(spore.me,(7,4))),(0,2))       # and one step back to draw it out
        self.assertEqual(spore.clicked,[])
        self.assertEqual(field(("Petal Dance PP 5","Scratch PP 3")).turn(),["Petal Dance"])
        reach=field(("Stun Spore PP 5","Attack PP 5"),far=(4,7))
        self.assertEqual(reach.turn(),["Attack"])                            # an attack on somebody comes first
        none=field(("Leech Seed PP 3","Scratch PP 3"))
        self.assertNotIn("Stun Spore",none.turn())

    def test_one_under_a_crown_still_blocks_the_shot_behind_him(self):
        field=Crowd([(5,4),(6,4)],{(5,4)},moves=self.MOVES[2:])
        field.phase.sheltered=lambda _,tiles:{field.rel(foe) for foe in field.covered}&set(tiles)
        opened=[];select=field.phase.select_card
        field.phase.select_card=lambda card:(opened.append((card.name,field.me)),select(card))
        start=field.me
        done=field.turn()
        self.assertTrue(done)
        self.assertNotIn(start,[at for _,at in opened])       # she walks first
        self.assertEqual({tile for _,tile in field.clicked},{(6,4)})

    def test_giga_drain_stays_closed_out_of_reach(self):
        """Opened 17 times for nobody on 2026-12-23. After three steps the closest is still three tiles away."""
        field=Crowd([(4,10)],set(),moves=("Giga Drain PP 5",))
        opened=[];select=field.phase.select_card
        field.phase.select_card=lambda card:(opened.append(card.name),select(card))
        self.assertEqual(field.turn(),[])
        self.assertEqual(opened,[])
        near=Crowd([(4,8)],set(),moves=("Giga Drain PP 5",))
        self.assertEqual(near.turn(),["Giga Drain"])

    def test_spent_pp_without_a_hit_under_a_tree(self):
        for hurt,under,left in ((False,True,{(1,0)}),(True,True,set()),(False,False,set())):
            with self.subTest(hurt=hurt,under=under):
                action=ac.AdaptiveTurn()
                action.pending_cast_receipt=dict(turn=1,slot=0,move="Attack",tile=(1,0),before=[60],log=["a"],ally=False,
                                                 caster=None,owner="me",kind=None,under_tree=under)
                phase=SimpleNamespace(log=lambda _:["a"],reds=lambda _:[50 if hurt else 60],record=lambda *a,**k:None)
                action.resolve_pending_hit(None,phase,2,"me",False)
                self.assertEqual(action.dead,left)

    def test_no_leech_seed_on_grass(self):
        field=Crowd([(5,4),(3,4)],set(),moves=("Leech Seed PP 3",))
        field.RANGE=dict(leechseed=3)
        field.kinds={(5,4):"Gloom",(3,4):"Cherrim"}
        field.turn()
        self.assertEqual(field.clicked,[])
        field.kinds={(5,4):"Gloom",(3,4):"Heracross"}
        field.turn(10)
        self.assertEqual({tile for _,tile in field.clicked},{(3,4)})


class AroundUser(unittest.TestCase):
    def test_not_opened_out_of_reach(self):
        # 2026-12-23 at 19:06:28: Scyther three tiles away and Parasect right beside Roselia.
        field=Field((4,4),(4,9),(4,5),moves=("Petal Dance PP 5",))
        self.assertEqual(field.turn(),[])
        self.assertIsNone(field.open)

    def test_used_beside_an_opponent_with_the_partner_away(self):
        field=Field((4,4),(4,5),(8,8),moves=("Petal Dance PP 5",))
        self.assertEqual(field.turn(),["Petal Dance"])
        self.assertIn("confirmed equipped move",[e for e,_ in field.events])

    def test_never_beside_the_partner(self):
        for mate in ((4,3),(5,5),(3,3)):
            with self.subTest(mate=mate):
                self.assertEqual(Field((4,4),(4,5),mate,moves=("Petal Dance PP 5",)).turn(),[])

    def test_partner_of_unknown_place(self):
        field=Field((4,4),(4,5),(8,8),moves=("Petal Dance PP 5",))
        field.phase.friendly_count=2
        self.assertEqual(field.turn(),[])

    def test_another_attack_comes_first(self):
        self.assertNotIn("Petal Dance",Field((4,4),(4,5),(8,8)).turn())

    def test_the_only_allowed_move_is_used_after_a_walk(self):
        # 19:07:40: the game refused three other cards for twelve seconds.
        for foe,mate in (((4,6),(8,8)),((4,5),(4,3)),((4,5),(3,4))):
            with self.subTest(foe=foe,mate=mate):
                field=Field((4,4),foe,mate,locked=True)
                self.assertEqual(field.turn(),["Petal Dance"])
                self.assertLessEqual(len(field.lines),2)

    def test_locked_and_nobody_in_reach_walks_and_ends(self):
        field=Field((1,1),(9,9),(1,2),locked=True)
        self.assertEqual(field.turn(),[])
        self.assertTrue(field.action.burst_safe((0,0),{field.rel(field.mate)}))
        self.assertIn(field.action.end_reason,ac.PASS_REASONS)

    def test_the_lock_ends(self):
        field=Field((4,4),(4,5),(8,8),locked=True)
        field.turn(9)
        self.assertEqual(field.action.forced[0],"petaldance")
        field.lines.append("Tester has Confused themself!")
        field.locked,field.pp,field.used=False,6,[]
        self.assertNotIn("Petal Dance",field.turn(10))
        self.assertTrue(field.used)
        self.assertIsNone(field.action.forced)

    def test_the_lock_is_expected_on_the_next_turn(self):
        field=Field((4,4),(4,5),(8,8),moves=("Attack PP 5","Petal Dance PP 5"),locked=True)
        field.turn(9)
        before=len(field.lines);field.pp,field.used=6,[]
        self.assertEqual(field.turn(10),["Petal Dance"])
        self.assertFalse([line for line in field.lines[before:] if "only use" in line])

    def test_lines_of_an_earlier_fight_mean_nothing(self):
        field=Field((4,4),(4,5),(8,8))
        field.lines.append("You can only use Petal Dance!")
        self.assertNotIn("Petal Dance",field.turn())
        self.assertTrue(field.used)

    def test_a_drain_of_unknown_range_is_measured_and_used(self):
        for foe in ((4,6),(4,9)):
            with self.subTest(foe=foe):
                field=Field((4,4),foe,(3,4),moves=("Attack PP 5","Giga Drain PP 5","Magical Leaf PP 4","Mega Drain PP 3"))
                field.turn()
                self.assertTrue(field.used,field.events)
        alone=Field((4,4),(4,8),(3,4),moves=("Attack PP 5","Giga Drain PP 5"))
        self.assertEqual(alone.turn(),["Giga Drain"])
        self.assertEqual(alone.action.shapes["gigadrain"],ac.ring(2))

    def test_unknown_move_that_lights_only_our_tile_is_closed(self):
        field=Field((4,4),(4,6),(4,5),moves=("Rock Slide PP 5",))
        field.phase.friendly_tiles=set()
        self.assertEqual(field.turn(),[])
        self.assertIsNone(field.open)

    def test_closing_click_lies_beside_our_lit_tile(self):
        board=frame()
        x,y=Behind(None,None).free_point(board,lambda x,y:False,own_lit=True)
        self.assertGreater(abs(x-480)/32+abs(y-256)/16,1)


if __name__=="__main__":
    unittest.main()
