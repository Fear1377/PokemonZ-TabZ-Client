"""Dashboard plan, event visibility and privacy checks without a game."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
import dashboard
import json
import os
import session
from session import Session


class OldRecords(unittest.TestCase):
    def test_a_reused_process_number_is_not_a_running_trainer(self):
        """2026-12-23 10:58: records of ended runs stopped the start, and cost two logins."""
        with TemporaryDirectory() as folder:
            record=Path(folder)/"host.json"
            self.assertFalse(session.transport_alive(record))
            record.write_text(json.dumps({"pid":os.getpid()}),encoding="utf8")
            import ctypes as C
            from ctypes import wintypes as W
            times=[W.FILETIME() for _ in range(4)]
            handle=session.open_process(0x1000,False,os.getpid())
            session.process_times(handle,*map(C.byref,times))
            session.close(handle)
            started=((times[0].dwHighDateTime<<32)+times[0].dwLowDateTime)/1e7-11644473600
            os.utime(record,(started+3,started+3))
            self.assertTrue(session.transport_alive(record))
            for written in (started-86400,started+3600):
                os.utime(record,(written,written))
                self.assertFalse(session.transport_alive(record))
            record.write_text("{",encoding="utf8")
            self.assertFalse(session.transport_alive(record))


class DashboardProgress(unittest.TestCase):
    def test_species_are_forwarded_and_plan_is_unchanged(self):
        for name in ("Pidgey","Paras","Nincada","Weedle"):
            self.assertEqual(dashboard.arguments("Find a Pokémon","Mellow Meadow","30",name,"Both","",""),
                             ["--mode","species","--species",name.lower()])
        self.assertEqual(dashboard.arguments("Quest sequence","","20","","",dashboard.QUESTS[0],dashboard.QUESTS[-1]),
                         ["--mode","quests","--quest-from","0","--quest-to","5"])

    def test_reef_requires_explicit_plan(self):
        args=dashboard.arguments("Wave Rider (experimental)","","","","","","")
        self.assertEqual(args,["--mode","quests","--quest-from","5","--quest-to","5",
                               "--continue-story","--survey-from","Lapras"])

    def test_campaign_activity_is_incremental_and_excludes_journal(self):
        with TemporaryDirectory() as folder:
            s=Session((1,2))
            s.campaign=Path(folder)/"events.jsonl"
            s.offsets={s.campaign:0}
            s.campaign.write_text('{"event":"journal","pages":["unrelated"]}\n'
                '{"event":"quest progress","quest":"Pretty Birdy","progress":3,"total":10,"log":["private"]}\n')
            items=list(s.events())
            self.assertEqual(len(items),1)
            self.assertNotIn("log",items[0])
            self.assertIn("3/10",dashboard.describe(items[0]))
            self.assertFalse(list(s.events()))

    def test_cost_alone_is_no_hit(self):
        self.assertNotIn("Hit",dashboard.describe(dict(event="equipped move spent PP awaiting effect",move="Absorb")))
        self.assertIn("Hit",dashboard.describe(dict(event="confirmed equipped move",move="Absorb")))
        self.assertIn("unequipped",dashboard.describe({"event":"equipped loadout","slots":[],"learnedUnequipped":["charm"]}))


if __name__=="__main__":
    unittest.main()
