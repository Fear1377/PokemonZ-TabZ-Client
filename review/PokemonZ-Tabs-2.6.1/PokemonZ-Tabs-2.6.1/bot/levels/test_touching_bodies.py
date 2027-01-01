"""Recorded reef fights in which opponents touch each other, a rock, a tile line or a thought bubble."""
import os
import unittest
from pathlib import Path
os.environ.setdefault("PZ_CLIENT","tabs")
from PIL import Image
import any_vision as V
import campaign_battle as cb
import combat_identity
import play
import rare_look
from lighting import daylight

FIXTURES=Path(__file__).resolve().parent/"fixtures"


class TouchingBodies(unittest.TestCase):
    def setUp(self):
        self.tabs,play.TABS=play.TABS,True
        self.addCleanup(setattr,play,"TABS",self.tabs)

    def found(self,name):
        with Image.open(FIXTURES/f"{name}.png") as image:
            frame=image.convert("RGB")
        frame.info.update(captured=1.,game_window_active=True,hud=dict(map="Raging Caelum",level=35,hp=60))
        combat_identity.PlayerIdentity("t").observe(frame)
        light=daylight(frame)
        light.info["hud"]=frame.info["hud"]
        bodies=rare_look.look(V.Watch(None),light,cb.CASTER)
        return set(cb.adaptive_foes([q for q in bodies if cb.body_fits(light,q)],light))

    def test_two_neighbors_joined_by_a_tile_line(self):
        self.assertEqual(self.found("touching-neighbors"),{(1,0),(2,1),(3,0),(7,1)})

    def test_opponent_beside_our_thought_bubble(self):
        self.assertEqual(self.found("beside-bubble"),{(0,-1)})

    def test_two_that_cover_each_other(self):
        self.assertEqual(self.found("overlapping-pair"),{(2,-1),(3,0)})

    def test_opponent_under_our_thought_bubble(self):
        # Only the arms and the rim of a Tentacool show. The empty bubble in "beside-bubble" must stay nobody.
        self.assertEqual(self.found("own-bubble"),{(-1,-1),(1,0)})

    def test_feet_under_a_teammates_bubble(self):
        """2026-12-23 13:20:07: Parasect slept, his bubble covered the Hoothoot beside Roselia. It stood on (0,-1)."""
        with Image.open(FIXTURES/"crown-beside-roselia.png") as image:
            frame=image.convert("RGB")
        frame.info.update(captured=1.,hud=dict(map="Mellow Meadow"))
        for look in (V.Watch.look,rare_look.look):
            watch=V.Watch(V.MEADOW)
            watch.look(frame,cb.CASTER)
            tiles={(q["du"],q["dv"]) for q in look(watch,frame,cb.CASTER)}
            self.assertNotIn((-1,-2),tiles)
            if look is rare_look.look:
                self.assertIn((0,-1),tiles)

    def test_only_the_wings_beside_a_bubble(self):
        """2026-12-23 14:43:27: the bubble of Roselia's confusion covered the Wingull on (1,0) for 11 seconds."""
        import battle_roles
        with Image.open(FIXTURES/"wings-beside-bubble.png") as image:
            frame=image.convert("RGB")
        frame.info["hud"]=dict(map="Pinchin' Sands",level=41,hp=84)
        foe,=[q for q in rare_look.look(V.Watch(None),frame,cb.CASTER) if q.get("veiled")]
        self.assertEqual((foe["du"],foe["dv"]),(1,0))
        roster=[("green",None,0),("red",None,0)]
        self.assertTrue(battle_roles.lone_body(frame,foe,roster))
        clean=frame.copy(); clean.paste((224,200,136),(496,238,520,262)); clean.info["hud"]=frame.info["hud"]
        self.assertFalse(battle_roles.lone_body(clean,foe,roster))          # the bubble is gone: look again

    def test_a_small_rock_is_no_creature(self):
        """2026-12-23 14:43:02: it was taken for an opponent, for two cards and three seconds."""
        with Image.open(FIXTURES/"rocks-under-banner.png") as image:
            frame=image.convert("RGB")
        frame.info["hud"]=dict(map="Pinchin' Sands",level=41,hp=84)
        self.assertNotIn((0,-1),{(q["du"],q["dv"]) for q in rare_look.look(V.Watch(None),frame,cb.CASTER)})

    def test_opponent_that_lights_up(self):
        self.assertIn((-2,-1),self.found("glowing-opponent"))

    def test_corphish_at_the_end_of_a_tile_line(self):
        # 2026-12-23 06:37: the edge of a painted tile ended on it, and Roselia lost her turn.
        with Image.open(FIXTURES/"line-beside-corphish.png") as image:
            frame=image.convert("RGB")
        frame.info["hud"]=dict(map="Pinchin' Sands",level=39,hp=88)
        self.assertIn((2,0),{(q["du"],q["dv"]) for q in rare_look.look(V.Watch(None),frame,cb.CASTER)})

    def test_seeded_opponent_is_not_replaced_by_the_sprout(self):
        self.assertEqual(self.found("seed-sprout"),{(0,-2),(2,0)})


class SharedShapes(unittest.TestCase):
    """2026-12-23, Happy Forest and the beach: what stands beside an opponent was measured as a part of it."""
    def seen(self,name,area,main):
        import campaign_battle as battle, rare_look, any_vision
        with Image.open(Path(__file__).resolve().parent/'fixtures'/name) as image:
            frame=image.convert('RGB')
        frame.info['hud']={'combatProfile':True,'map':area,'playerPartyIndex':main,'hp':18}
        bodies=rare_look.look(any_vision.Watch(None),frame,battle.CASTER)
        return frame,{(q['du'],q['dv']) for q in bodies},battle.adaptive_foes(bodies,frame)

    def test_double_team_beside_a_tree(self):
        _,bodies,targets=self.seen('double-team-by-a-tree.png','Happy Forest',0)
        self.assertEqual(bodies,{(1,0),(0,-1),(1,-2),(1,-3),(2,-4),(3,-4)})
        self.assertTrue({(1,0),(0,-1)}&set(targets))

    def test_an_opponent_under_the_bubble_of_one_of_ours(self):
        """2026-12-23 at 16:11 and 16:18: Roselia was confused, and her bubble covered the Wingull beside her."""
        _,_,targets=self.seen('wingull-under-a-bubble.png',"Pinchin' Sands",0)
        self.assertEqual(set(targets),{(-2,-3),(0,-1)})
        frame,_,_=self.seen('wingull-mostly-covered.png',"Pinchin' Sands",0)
        import campaign_battle as battle
        self.assertTrue(battle.under_a_bubble(frame,(512,272)))      # her wing tips are gone, the bubble is not
        self.assertFalse(battle.under_a_bubble(frame,(448,240)) or battle.under_a_bubble(frame,(480,224)))

    def test_a_rock_is_no_part_of_the_one_before_it(self):
        _,bodies,targets=self.seen('scyther-before-a-rock.png',"Pinchin' Sands",None)
        self.assertEqual((bodies,set(targets)),({(0,1)},{(0,1)}))

    def test_the_tile_under_the_pointer_is_in_range(self):
        from lighting import STRONG
        from move_footprint import analyse
        frame,_,targets=self.seen('pointer-on-a-covered-tile.png','Happy Forest',0)
        self.assertIn((-1,0),targets)
        self.assertIn((-1,0),{(t['u'],t['v']) for t in analyse(frame,(480,256),strong=STRONG)['aim']})


if __name__=="__main__":
    unittest.main()
