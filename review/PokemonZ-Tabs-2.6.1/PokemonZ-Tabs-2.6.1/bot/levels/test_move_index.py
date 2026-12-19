"""Deterministic evidence and runtime identity tests. Never load or execute DM."""
from pathlib import Path
import json
import sys
import unittest

import move_index

ROOT = Path(__file__).resolve().parents[5]
sys.path.insert(0,str(ROOT/"tools"))
import build_move_index as build


class MoveEvidence(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.index = move_index.index()
        cls.report = json.loads(build.REPORT.read_bytes())

    def test_rebuild_is_reproducible_including_reports(self):
        outputs = build.outputs()
        self.assertEqual(outputs,build.outputs())
        for path,data in outputs.items():
            with self.subTest(path=path.name):
                self.assertEqual(path.read_bytes().replace(b"\r\n", b"\n"),data)
        self.assertEqual(self.report["dm_includes"],["Abilities.dm","Attacks.dm","Dependencies.dm","Main.dm"])

    def test_all_source_names_accounted_for(self):
        catalog,mechanics,hints = [json.loads((build.LEVELS/n).read_bytes()) for n in build.TABLES]
        self.assertEqual((len(catalog),len(mechanics),len(hints)),(902,51,330))
        self.assertEqual(set(self.index.definitions),set(catalog)|set(mechanics))
        self.assertFalse(self.report["unmatched_hints"])
        for mid,rule in [*catalog.items(),*mechanics.items()]:
            self.assertEqual(self.index.resolve(rule["name"]),mid)
        book = list(build.workbook(build.WORKBOOK))
        self.assertEqual(len(book),822)
        missing = {v["row"] for v in self.report["workbook"]["unmatched"]}
        for number,record in book:
            key = self.index.resolve(record["Move"])
            if number in missing:
                self.assertIsNone(key)
            else:
                self.assertEqual(self.index.definitions[key]["priority"]["Move"],record["Move"])
        self.assertEqual(self.index.definitions["sleeptalk"]["priority"]["Total"],"2184")
        self.assertNotIn("Total", self.index.definitions["sleeptalk"]["fields"])

    def test_unicode_aliases_and_unknowns(self):
        for name in ["Double-Edge"," Double   Edge ","DOUBLE\u2011EDGE","\uff24ouble\u2014Edge"]:
            self.assertEqual(self.index.resolve(name),"doubleedge")
        self.assertEqual(self.index.resolve("Bite*"),self.index.resolve("Bite"))
        self.assertNotEqual(self.index.resolve("Sword Dance"),self.index.resolve("Swords Dance"))
        self.assertIsNone(self.index.resolve("???"))
        self.assertIsNone(self.index.resolve("Unknown card"))
        provisional = self.index.provisional("Unknown card")
        self.assertEqual(provisional,self.index.provisional("UNKNOWN   CARD"))
        self.assertNotIn(provisional,self.index.definitions)
        self.assertFalse(self.report["compact_alias_conflicts"])

    def test_exact_alias_wins_or_collision_needs_evidence(self):
        demo = move_index.MoveIndex({"schema":move_index.SCHEMA,"ruleset":"fixture","sources":{},
            "definitions":{"one":{"aliases":["A-B"],"glyph":[2,3,"one"]},
                           "two":{"aliases":["A B"],"glyph":[1,2,"two"]}}})
        self.assertEqual(demo.resolve("a-b"),"one")
        self.assertEqual(demo.resolve("A B"),"two")
        self.assertIsNone(demo.resolve("AB"))
        self.assertEqual(demo.resolve("AB",receipt="A-B"),"one")
        self.assertEqual(demo.resolve("AB",glyph=(1,2,"two")),"two")
        self.assertIsNone(demo.resolve("AB",glyph=(1,2,"new")))
        self.assertIsNone(demo.resolve("unseen",receipt="A-B"))

    def test_secret_power_counter_assignment_and_unknown_clock(self):
        mid = self.index.resolve("Secret Power")
        self.assertEqual([self.index.fact(mid,k) for k in ("range","pp","cooldown","clock")],[1,5,2,None])
        proof = self.index.definitions[mid]["fields"]["cooldown"]["evidence"]
        self.assertEqual((proof[0]["source"],proof[0]["proc"]),("Attacks.dm:92","Skill"))
        self.assertTrue(any(e["value"]==0 and e["state"]=="shadowed" for e in proof))
        trace=self.report["dm_trace"]
        self.assertEqual(trace["decrement"],[])
        self.assertTrue(any(s[1]=="/Pokemon/AOE" for s in trace["stubs"]))
        self.assertTrue(any(s[1]=="/GetArea" for s in trace["wall"]))
        self.assertTrue(any(s[0]=="Attacks.dm:91" for s in trace["parent"]))
        self.assertTrue(any(s[0]=="Attacks.dm:94" for s in trace["target"]))

    def test_unknown_zero_condition_disagreement_and_hints(self):
        d=self.index.definitions
        self.assertEqual(self.index.fact("recover","range"),0)
        self.assertEqual(self.index.fact("wish","lineOfSight"),False)
        self.assertIsNone(self.index.fact("attack","range"))
        self.assertEqual(d["fly"]["fields"]["cooldown"]["state"],"conditional")
        self.assertIsNone(self.index.fact("fly","cooldown"))
        self.assertEqual(d["heatcrash"]["fields"]["range"]["state"],"disputed")
        self.assertIsNone(self.index.fact("heatcrash","range"))
        self.assertEqual(self.index.fact("heatcrash","type"),"Fire")
        self.assertEqual(d["secretpower"]["fields"]["targetPolicy"]["state"],"unknown")
        self.assertEqual(d["accelerock"]["fields"]["implemented"]["value"],False)
        self.assertIsNone(self.index.fact("accelerock","range"))
        self.assertEqual(d["tackle"]["fields"]["certain"]["value"],True)
        self.assertIsNone(self.index.fact("surf","cooldown"))  # Commented assignment.
        self.assertEqual(build.resolve_field("power",[dict(value=60,state="hint",condition="")])["state"],"hint")

    def test_dm_inheritance_new_procedure_and_dynamic_expression(self):
        source = """techs
    var/tmp
        Range = 0
        uninitialized
    Default
        Range = 4
    Example
        parent_type = /techs/Default
        proc
            Other()
                ..()
                if(U.Charging)
                    src.Cooldown = rand(1,5)
                /* fake
                Cooldown = 2 */
"""
        moves, trace = build.trace_dm({"Synthetic.dm":source})
        self.assertEqual(set(moves),{"default","example"})
        fields = build.fields_for("example",moves["example"],{key:{} for key in build.TABLES})
        self.assertEqual(fields["range"]["value"],4)
        self.assertEqual(fields["range"]["state"],"inherited")
        self.assertEqual(fields["cooldown"]["state"],"unresolved")
        self.assertEqual(fields["cooldown"]["evidence"][0]["condition"],"if(U.Charging)")
        self.assertEqual(trace["unsupported"][0][1],"/techs/Example/Other")

    def test_bad_sources_fail_closed(self):
        with self.assertRaises(ValueError):
            json.loads('{"a":123,"a":456}',object_pairs_hook=build.unique)
        with self.assertRaises(ValueError):
            build.trace_dm({"Test.dm":"techs\n\tA\n\ta\n"})
        with self.assertRaises(ValueError):
            build.trace_dm({"Test.dm":"techs\n\tA\n\t\tparent_type=/techs/A"})
        with self.assertRaises(FileNotFoundError):
            list(build.workbook(ROOT/"non-existing-source.xlsx"))
