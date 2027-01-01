"""Out of the way of Rollout, played against a stand-in for the fight with Golem on 2026-12-31 at 04:43."""
import unittest
from unittest.mock import patch

from test_move_around_user import Field,ac
from rolling import Rolling

ROLL="Boss Golem used Rollout"
SIZE=12


class Watching(unittest.TestCase):
    def test_his_column_is_known_after_the_first_roll(self):
        rolling=Rolling()
        rolling.observe([],1,(9,3))
        self.assertIsNone(rolling.line((7,7),SIZE))
        rolling.observe([ROLL],2,(7,11))                       # two steps aside first, then the whole column
        line=rolling.line((7,4),SIZE)
        self.assertEqual((line.axis,line.foe,line.ahead),(1,(0,7),(0,-3)))
        self.assertTrue(line.exposed((0,3)))
        self.assertFalse(line.exposed((-1,0)))
        rolling.observe([ROLL],2,(0,5))                        # the light of an attack was taken for him
        rolling.observe([ROLL],3,(7,1))
        self.assertEqual(rolling.line((6,6),SIZE).ahead,(1,5))
        rolling.observe([ROLL,"Boss Golem used Rock Throw"],4,(7,1))
        self.assertIsNone(rolling.line((6,6),SIZE))

    def test_nobody_else_is_affected(self):
        rolling=Rolling()
        rolling.observe(["Wild Chansey used Bestow","Tester used Magical Leaf"],1,(2,2))
        rolling.observe(["Tester used Rollout"],2,(2,9))
        self.assertIsNone(rolling.line((5,5),SIZE))


class Golem(Field):
    """He rolls up and down his column after each of our turns."""
    def __init__(self,**more):
        super().__init__((7,7),(9,3),(4,9),moves=("Attack PP 5","Magical Leaf PP 4","Synthesis PP 6","Mega Drain PP 3"),**more)
        self.rolling,self.hits,self.number=Rolling(),0,1
        self.phase.health=lambda _:.9

    def paint(self):
        tiles=super().paint()
        tiles["movement"]=[t for t in tiles["movement"] if all(0<=a+b<SIZE for a,b in zip(self.me,(t["u"],t["v"])))]
        return tiles

    def play(self):
        self.pp,self.mp,self.used=6,3,[]
        self.rolling.observe(self.lines,self.number,self.foe)
        self.action.personal_turn=self.number
        with patch.object(ac,"gauges",return_value=[("green",0,60),("green",0,60),("red",0,60)]):
            for _ in range(14):
                self.phase.friendly_tiles={self.rel(self.mate)}
                self.phase.rolling=self.rolling.line(self.me,SIZE)
                if not self.action.act(self.phase.capture(),self.number,{self.rel(self.foe):{}},self.phase):
                    break
        self.number+=1
        column=7
        self.hits+=self.me[0]==column
        self.foe=(column,1 if self.foe[1]>6 else 11)
        self.lines.append(ROLL)
        return list(self.used)


class Fight(unittest.TestCase):
    def test_only_the_first_roll_can_hit_her_and_she_goes_on_attacking(self):
        field=Golem()
        turns=[field.play() for _ in range(8)]
        self.assertLessEqual(field.hits,1,(turns,field.events))
        self.assertGreaterEqual(sum(bool(t) for t in turns),4,(turns,field.events))

    def test_she_heals_only_on_a_turn_without_an_attack(self):
        for health,healed in ((.7,True),(.9,False)):
            field=Golem()
            field.phase.health=lambda _,health=health:health
            self.assertEqual(field.play(),["Magical Leaf"])
            self.assertEqual(field.play(),[])                  # he is at the far end
            field.phase.rolling=field.rolling.line(field.me,SIZE)
            field.phase.click=lambda *_:field.spend(field.open)    # Synthesis takes a click on the own tile
            field.action.try_support(field.number-1,field.phase)
            self.assertEqual(field.used,["Synthesis"] if healed else [],field.events)
            field.locked=False
            self.assertEqual(field.play(),["Magical Leaf"])
        weak=Golem()
        weak.play()
        weak.phase.health=lambda _:.2
        weak.play()
        self.assertEqual(weak.play(),["Magical Leaf"])         # out of his line, an attack beats a heal

    def test_a_shot_from_the_column_is_followed_by_the_step_out_of_it(self):
        field=Golem()
        field.me,field.foe=(7,9),(7,11)
        field.rolling.active,field.rolling.place,field.rolling.axis,field.rolling.turn=True,(7,1),1,0
        self.assertTrue(field.play())
        self.assertEqual(field.hits,0,field.events)


if __name__=="__main__":
    unittest.main()
