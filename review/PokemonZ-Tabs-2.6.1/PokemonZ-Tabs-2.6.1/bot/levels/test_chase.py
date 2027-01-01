"""Golem hits hard at any distance: Leech Seed first, then damage on every turn. A stand-in for his fights on 2026-12-31."""
import unittest
from unittest.mock import patch

from rolling import Rolling
from test_move_around_user import Field,ac

BAR=("Leech Seed PP 3","Magical Leaf PP 4","Synthesis PP 6","Mega Drain PP 3")
OLD=("Attack PP 5",*BAR[1:])


class Fight(Field):
    RANGE=dict(Field.RANGE,leechseed=3)

    def __init__(self,me,foe,moves=BAR):
        super().__init__(me,foe,(0,11),moves=moves)
        self.left,self.number=1.,1
        self.phase.health=lambda _:self.left
        self.phase.target_kind=lambda _:"Golem"
        self.phase.target_bar=lambda _:self.bar

    def hit(self,*_):
        if ac.key(self.open.name)!="leechseed": self.bar-=9
        self.spend(self.open)

    def play(self):
        self.pp,self.mp,self.used=6,3,[]
        self.action.personal_turn=self.number
        with patch.object(ac,"gauges",return_value=[("green",0,60),("green",0,60),("red",0,60)]):
            for _ in range(14):
                self.phase.friendly_tiles={self.rel(self.mate)}
                self.action.hear(self.lines)
                if not self.action.act(self.phase.capture(),self.number,{self.rel(self.foe):{}},self.phase):
                    break
        self.number+=1
        return list(self.used)


class Golem(unittest.TestCase):
    def test_leech_seed_goes_first_and_only_once(self):
        field=Fight((6,8),(4,8))
        self.assertEqual(field.play(),["Leech Seed","Mega Drain"],field.events)
        field.lines.append("Boss Golem has their life sapped!")
        for _ in range(4):
            used=field.play()
            self.assertTrue(used)
            self.assertNotIn("Leech Seed",used,field.events)

    def test_a_seed_that_did_not_take_hold_is_sown_again(self):
        field=Fight((6,8),(4,8))
        field.play()
        self.assertNotIn("Leech Seed",field.play())
        self.assertIn("Leech Seed",[name for _ in range(3) for name in field.play()])

    def test_the_partners_seed_is_enough(self):
        field=Fight((6,8),(4,8))
        field.action.personal_turn=0
        field.action.hear([])
        field.lines.append("Ally Paras used LeechSeed")
        self.assertEqual(field.play(),["Mega Drain","Mega Drain"],field.events)

    def test_the_partner_uses_giga_drain_before_seed_and_spores(self):
        for foe,expected in (((6,10),"Giga Drain"),((6,9),"Giga Drain"),((6,11),"Leech Seed")):
            field=Fight((6,8),foe,("Leech Seed PP 3","Giga Drain PP 5","Leech Life PP 5","Stun Spore PP 5"))
            field.mate=0,0
            field.phase.actor,field.phase.caster,field.phase.subject="ally",lambda _:"Ally Paras",lambda _:"ally"
            self.assertEqual(field.play()[:1],[expected],(foe,field.events))

    def test_she_walks_up_and_attacks_instead_of_waiting(self):
        field=Fight((6,8),(1,8),OLD)
        self.assertTrue(field.play(),field.events)

    def test_no_step_closer_for_an_attack_that_cannot_be_paid_for(self):
        field=Fight((6,8),(3,8),OLD)
        self.assertEqual(field.play(),["Magical Leaf"])
        self.assertEqual(field.me,(6,8))

    def test_low_health_is_no_reason_to_skip_an_attack(self):
        field=Fight((5,8),(4,8),OLD)
        field.left=.2
        self.assertEqual(field.play(),["Mega Drain","Mega Drain"])

    def test_an_unnamed_opponent_in_his_fight_is_him(self):
        with patch.object(ac,"EXPECTED",("Golem",)):
            self.assertTrue(ac.race(None))
            self.assertFalse(ac.race("Gloom"))
        self.assertFalse(ac.race(None))


class Banner(unittest.TestCase):
    def test_a_tile_read_under_the_banner_is_corrected(self):
        rolling=Rolling()
        rolling.observe([],2,(5,7))
        roll=["Boss Golem used Rollout"]
        rolling.observe(roll,3,(0,1))
        for _ in range(2): rolling.observe(roll,3,(0,7))
        line=rolling.line((3,7),12)
        self.assertEqual((line.foe,line.axis),((-3,0),0))
        self.assertTrue(line.exposed((-1,0)))


if __name__=="__main__":
    unittest.main()
