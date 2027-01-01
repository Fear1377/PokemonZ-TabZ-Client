"""Double Team in Happy Forest, 2026-12-23: three Leech Seeds went to copies while a status bubble marked the real Scyther."""
import unittest
from pathlib import Path
from unittest.mock import Mock

from PIL import Image


from test_keep_known_opponents import battle,opponents,patch,picture
from battle_roles import status_owners


def seen_from(name,friends,expected=1):
    frame=picture(name)
    frame.info["friends_at"]=friends,expected
    return frame,opponents(frame)


class Marked(unittest.TestCase):
    def setUp(self):
        part=patch.object(battle.play,"TABS",True);part.start();self.addCleanup(part.stop)

    def test_the_bubble_names_its_owner_and_not_whom_it_covers(self):
        self.assertEqual(status_owners(picture("scyther-on-flowers")),{(-2,0):"paralyzed",(-1,0):"other"})
        self.assertEqual(status_owners(picture("scyther-behind-tree")).get((0,0)),None)

    def test_the_real_one_is_the_only_target(self):
        frame,found=seen_from("scyther-copies",((1,1),))
        self.assertEqual(set(found),{(-1,-2)})
        self.assertTrue(battle.hostile_appearance(frame,found[-1,-2]))
        self.assertIn((-1,2),found[-1,-2]["also"])                     # attacked at 19:06:38; nobody can walk there
        self.assertFalse(battle.hostile_appearance(frame,dict(du=0,dv=-1,x=0,y=0,marked=True)))

    def test_behind_a_tree(self):
        frame,found=seen_from("scyther-behind-tree-marked",((0,-1),))
        self.assertEqual(set(found),{(-1,1)})
        self.assertTrue(battle.hostile_appearance(frame,found[-1,1]))

    def test_our_own_bubble_marks_nobody(self):
        self.assertEqual(set(seen_from("scyther-on-flowers",((-1,0),))[1]),{(-2,0)})
        frame=picture("scyther-on-flowers")
        frame.info["friends_at"]=(),1                                  # the partner has not been found: no guessing
        self.assertEqual(battle.marked_foes([],frame,1),{})


class SameBodies(unittest.TestCase):
    """2026-12-31 from 13:59:28: a wing and a foot of each Scyther counted as two creatures, one of them on the next tile."""
    def setUp(self):
        part=patch.object(battle.play,"TABS",True);part.start();self.addCleanup(part.stop)

    def bodies(self,name):
        import rare_look
        frame=picture(name)
        frame.info["hud"]={"map":"Happy Forest","log":["Wild Scyther used Double Team"]}
        return frame,rare_look.look(battle.V.Watch(None),frame,battle.CASTER)

    def test_three_scythers_stand_on_their_own_tiles(self):
        for name,where in (("scyther-copies-three",{(-2,2),(0,1),(2,2)}),("scyther-copies-by-roselia",{(-1,0),(1,-1),(3,0)})):
            frame,seen=self.bodies(name)
            self.assertEqual({(q["du"],q["dv"]) for q in seen if q["n"]>=500},where,name)
            left=[q for q in seen]
            for _ in range(3):                                          # one after the other, and never the ground beside them
                (tile,),=[battle.adaptive_foes([dict(q) for q in left],frame)]
                self.assertIn(tile,where)
                where=where-{tile}
                left=[q for q in left if (q["du"],q["dv"])!=tile]
            self.assertEqual(battle.adaptive_foes(left,frame),{})

    def test_an_opponent_we_know_by_its_colors_does_not_vanish_among_its_copies(self):
        frame,seen=self.bodies("scyther-copies-by-roselia")
        with patch.object(battle,"hostile_appearance",lambda frame,foe,*_:foe["n"]>=500):
            self.assertEqual(set(battle.adaptive_foes(seen,frame)),{(-1,0)})


class IllCopies(unittest.TestCase):
    """2026-12-31 16:25:06: Stun Spore had paralyzed two copies, and their bubbles were taken for the real Scyther's."""
    def setUp(self):
        part=patch.object(battle.play,"TABS",True);part.start();self.addCleanup(part.stop)

    def test_the_log_tells_whose_bubble_it_is(self):
        copies=battle.Copies()
        self.assertIsNone(copies.marks(["Wild Scyther used Double Team","Ally Paras Paralyzed Wild Gloom!"]))
        copies=battle.Copies()
        self.assertIsNone(copies.marks(["Wild Scyther used Double Team","Wild Gloom Badly Poisoned Ally Paras!",
                                        "Ally Paras is hurt by the deadly poison for 5","Wild Pachirisu Paralyzed Tester!"]))
        self.assertEqual(copies.marks(["Ally Paras used Stun Spore","Ally Paras Paralyzed DoubleTeam!"]),"copies")
        self.assertEqual(copies.marks(["Tester used Magical Leaf"]),"copies")              # also when the line has left the log
        self.assertEqual(copies.marks(["Ally Paras Paralyzed Wild Scyther!"]),"unsure")
        self.assertEqual(battle.Copies().marks(["Wild Gloom puts DoubleTeam to Sleep!"]),"copies")
        self.assertEqual(copies.marks(["Wild Scyther is affected by the paralysis!"]),"unsure")

    def test_the_one_without_a_bubble_is_attacked(self):
        import rare_look
        frame=picture("scyther-copy-with-bubble")
        self.assertIn((2,-1),status_owners(frame))
        seen=rare_look.look(battle.V.Watch(None),frame,battle.CASTER)
        frame.info["friends_at"]=((1,0),),1
        for marks,target,other in ((None,(2,-1),(0,-1)),("copies",(0,-1),(2,-1)),("unsure",(0,-1),(2,-1))):
            frame.info["copy_marks"]=marks
            found=battle.adaptive_foes([dict(q) for q in seen if (q["du"],q["dv"])!=(1,0)],frame)
            self.assertEqual(set(found),{target},marks)
            again=battle.adaptive_foes(list(found.values()),frame)                          # the fight asks twice
            self.assertEqual(set(again),{target},marks)
            self.assertIn(other,again[target]["also"],marks)                                # nobody can walk there
        frame.info["copy_marks"]="copies"
        only=[dict(q) for q in seen if (q["du"],q["dv"])==(2,-1)]
        self.assertEqual(set(battle.adaptive_foes(only,frame)),{(2,-1)})                    # better than no attack


class CopiesTest(unittest.TestCase):
    def fight(self,after,bars=(40,),move="Attack",start=("Wild Scyther used Double Team",)):
        copies,emit=battle.Copies(),Mock()
        copies.observe(start)
        copies.attacked((0,6),move,[40],start,10.)
        copies.judge(list(bars),[*start,*after],10.5,emit)
        self.assertEqual(copies.empty,{})                              # too early to tell
        copies.judge(list(bars),[*start,*after],11.5,emit)
        return copies

    def test_an_attack_without_any_effect_leads_to_another_body(self):
        copies=self.fight(["Player used Attack"])
        self.assertEqual(set(copies.empty),{(0,6)})
        spot=lambda q:q["at"]
        both=[dict(at=(0,6)),dict(at=(0,3))]
        self.assertEqual(copies.without(both,spot),both[1:])
        self.assertEqual(copies.without([dict(at=(0,6),marked=True)],spot),[dict(at=(0,6),marked=True)])
        copies.observe(["Wild Scyther used Double Team","Player used Attack","Wild Scyther used Leer"])
        self.assertEqual(copies.without(both,spot),both)               # they have moved since

    def test_an_empty_tile_stays_empty_while_nobody_moves(self):
        """13:59:38 to 13:59:55: Leech Life twice on the same bare tile, with a Leer in between."""
        copies,emit=battle.Copies(),Mock()
        log=["Wild Scyther used Double Team"]
        bodies={(1,7),(3,6),(5,7)}
        copies.observe(log,bodies)
        copies.attacked((0,7),"Leech Life",[24],log,10.)
        copies.attacked((4,7),"Mega Drain",[24],[*log,"Ally Paras used LeechLife"],11.)
        after=[*log,"Ally Paras used LeechLife","Tester used Mega Drain","Wild Scyther used Leer",
               "Tester's Defense LOWERED by one stage"]
        copies.judge([24],after,12.5,emit,bodies=bodies)
        self.assertEqual(set(copies.empty),{(0,7),(4,7)})
        later=[*after,"Wild Scyther used Leer"]
        copies.observe(later,bodies)
        self.assertEqual(set(copies.empty),{(0,7),(4,7)})
        self.assertEqual(copies.without([dict(at=(0,7))],lambda q:q["at"]),[dict(at=(0,7))])    # better than nobody
        copies.observe(later,{(1,7),(3,6),(0,7)})
        self.assertFalse(copies.empty)
        copies.attacked((3,6),"Mega Drain",[24],after,20.)
        copies.judge([24],[*after,"Tester used Mega Drain","Wild Scyther used Leer"],22.,emit,bodies=bodies)
        self.assertFalse(copies.empty)                                  # somebody stands there, and may have come since

    def test_the_bubble_tells_poison_from_confusion(self):
        with Image.open(Path(__file__).parent/"fixtures/poisoned-and-confused.png") as image:
            self.assertEqual(status_owners(image.convert("RGB")),{(-1,-2):"poisoned",(0,0):"other"})

    def test_a_damage_number_is_nobody(self):
        """2026-12-23 20:39:06: a 4 beside a stump counted as an opponent.."""
        import numpy as np,rare_look
        def seen(name):
            with Image.open(Path(__file__).parent/"fixtures"/(name+".png")) as image:
                pixels=np.array(image.convert("RGB"))
            frame=Image.fromarray(pixels);frame.info["hud"]={"map":"Happy Forest"}
            return pixels,set(battle.adaptive_foes(rare_look.look(battle.V.Watch(None),frame,battle.CASTER),frame))
        pixels,foes=seen("small-damage-number")
        self.assertEqual(foes,{(-2,-1),(1,0)})
        mask=rare_look.number_pixels(pixels)
        self.assertGreater(mask.sum(),200)
        # 21:52:05: a red number, and Leech Life's sparks hung on the Corphish.
        pixels,foes=seen("red-number-and-sparks")
        self.assertEqual(foes,{(1,-1)})
        self.assertTrue(battle.WOUND.beside(Image.fromarray(pixels),(1,-1)))
        for name in ("poisoned-and-confused","own-tile-under-the-edge-of-a-crown"):
            plain,before=seen(name)
            self.assertFalse(rare_look.number_pixels(plain).any(),name)  # Krabby, Parasect and Roselia have no such rim

    def test_a_damage_number_proves_a_hit_that_no_bar_shows(self):
        with Image.open(Path(__file__).parent/"fixtures/small-damage-number.png") as image:
            frame=image.convert("RGB")
        self.assertTrue(battle.WOUND.beside(frame,(1,0)))              # 4 points
        for tile in ((-1,0),(0,1),(1,-2),(-1,-1)):
            self.assertFalse(battle.WOUND.beside(frame,tile),tile)
        copies,emit=battle.Copies(),Mock()
        log=["Wild Scyther used Double Team"]
        copies.observe(log)
        copies.attacked((0,6),"Scratch",[40],log,10.)
        copies.judge([40],log+["Ally Paras used Scratch"],11.5,emit,True)
        self.assertEqual(copies.empty,{})

    def test_hits_misses_and_fights_without_copies_prove_nothing(self):
        self.assertFalse(self.fight(["Player used Attack"],bars=(31,)).empty)
        self.assertFalse(self.fight(["Player used Attack","It's not very effective..."]).empty)
        self.assertFalse(self.fight(["Player used Attack","Wild Scyther dodged the attack!"]).empty)
        self.assertFalse(self.fight(["Player used Attack"],start=("Wild Scyther used Leer",)).empty)
        self.assertFalse(self.fight([]).empty)
        self.assertTrue(battle.status_move("Leech Seed"))
        self.assertFalse(battle.status_move("Attack") or battle.status_move("Giga Drain"))


if __name__=="__main__":
    unittest.main()
