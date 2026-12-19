"""Isolated recovery, migration and replay tests. Never touch the live profile."""
from contextlib import closing
from hashlib import sha256
import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import move_index
import move_store as ms

HERE=Path(__file__).resolve().parent


def seed(version="r1", hash_a="a"):
    return SimpleNamespace(
        ruleset=version,
        definitions={"a":{"rule_hash":hash_a}, "b":{"rule_hash":"b"}},
        aliases={"a":["a"],"b":["b"],"ambiguous":["a","b"]})


def sample(event, **fields):
    value=dict(event_id=str(event),move_id="a",mode="battle",phase="aim",complete=True,
               highlighted=[[0,0],[1,0],[0,-9]],transform=[480,256,32,16])
    value.update(fields)
    return value


def aim(store,move="a",**options):
    return store.prediction(move,"battle","aim",**options)


class MoveStoreTests(unittest.TestCase):
    def setUp(self):
        self.folder=Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.path=self.folder/"shared cache"/"moves.sqlite3"
        self.enterContext(patch.dict(os.environ,LOCALAPPDATA=str(self.folder),
                                    PZ_MOVE_DB=str(self.path),PZ_MOVE_WRITES="1"))
        self.index=seed()

    def test_partial_wall_then_partner_clean_no_union(self):
        short=[[1,0],[2,0]]
        full=short+[[3,0]]
        with ms.Store(index=self.index) as s:
            self.assertTrue(s.enqueue(sample("near-wall",highlighted=short,blocked=[[3,0]])))
            self.assertTrue(s.flush())
            self.assertEqual(aim(s)["offsets"],short)
            self.assertEqual(aim(s)["complete_samples"],0)
        with ms.Store(index=self.index) as s:
            self.assertEqual(aim(s)["trust"],"provisional")
            self.assertTrue(s.save(sample("open",highlighted=full)))
            self.assertFalse(s.save(sample("open",highlighted=full)))
            self.assertEqual(aim(s)["samples"],2)
            self.assertEqual(aim(s)["offsets"],full)
            self.assertTrue(s.save(sample("open2",highlighted=full)))
            self.assertEqual(aim(s)["trust"],"confirmed")
            self.assertTrue(s.save(sample("contradiction",highlighted=[[1,1]])))
            self.assertEqual(aim(s)["trust"],"disputed")
            self.assertEqual(aim(s)["offsets"],[])
            self.assertEqual(len(s.inspect("a")["observations"]),4)

    def test_context_detector_and_privacy_boundaries(self):
        with ms.Store(index=self.index) as s:
            private="PRIVATE_UNRELATED_TEXT"
            event=sample(private,portrait=b"never persist",actor=private,chat=private,character=private)
            s.save(event)
            s.save(sample(2,result="cancelled"))
            self.assertEqual(aim(s)["trust"],"confirmed")
            self.assertIn([0,0],aim(s)["offsets"])
            self.assertIn([0,-9],aim(s)["offsets"])
            for phase in ("effect","cast"):
                s.save(sample(phase,phase=phase,result="cancelled"))
                self.assertIsNone(s.prediction("a","battle",phase))
            self.assertIsNone(s.prediction("a","field","aim"))
            s.save(sample("field",mode="field",highlighted=[[1,1]],result="ambiguous"))
            self.assertIsNone(s.prediction("a","field","aim"))
            s.save(sample("condition",condition_key="west",highlighted=[[1,1]]))
            self.assertEqual(aim(s,condition_key="west")["offsets"],[[1,1]])
            self.assertEqual(aim(s)["trust"],"confirmed")
            s.save(sample("upgrade",detector_version="2",highlighted=[[1,2]]))
            self.assertIsNone(aim(s,detector_version="1"))
            self.assertEqual(aim(s)["trust"],"provisional")
            self.assertEqual(aim(s)["offsets"],[[1,2]])
            self.assertNotIn(private,json.dumps(s.inspect("a")))
            self.assertNotIn(private.encode(),self.path.read_bytes())
            self.assertFalse(s.save(sample("unknown",move_id=private)))
            self.assertIn("knowledge not saved",s.warning)

    def test_rule_upgrade_and_audited_correction(self):
        with ms.Store(index=self.index) as s:
            for n in range(2):
                s.save(sample(n))
                s.save(sample(n+2,move_id="b"))
        with ms.Store(index=seed("r2","changed")) as s:
            self.assertIsNone(aim(s))
            self.assertEqual(aim(s,"b")["trust"],"confirmed")
            backups=list(self.path.parent.glob("*.bak"))
            self.assertEqual(len(backups),1)
            with ms.Store(backups[0],self.index,writable=False) as backup:
                self.assertEqual(aim(backup)["trust"],"confirmed")
            self.assertEqual(s.correct("b"),2)
            self.assertTrue(s.rebuild())
            self.assertIsNone(aim(s,"b"))
            self.assertEqual(s.inspect()["corrections"],1)
            self.assertEqual(s.inspect()["observations"],4)

    def test_unknown_id_does_not_promote_until_explicit_merge(self):
        provisional=move_index.MoveIndex.provisional("Testing")
        with ms.Store(index=self.index) as s:
            for n in range(2):
                s.save(sample(n,move_id=provisional))
            self.assertEqual(aim(s,provisional)["trust"],"provisional")
            self.assertIsNone(aim(s))
            with self.assertRaises(ValueError):
                s.merge("a","b")
            self.assertEqual(s.merge(provisional,"a"),2)
            self.assertEqual(s.merge(provisional,"a"),0)
            self.assertIsNone(aim(s,provisional))
            self.assertEqual(aim(s)["trust"],"confirmed")
            self.assertEqual(s.inspect("a")["corrections"][0][1],"merge")

    def test_legacy_archive_and_matching_active_tuple_only(self):
        identity=("actor",b"private portrait")
        known=(identity,"a",4)
        disputed=(identity,"ambiguous",3)
        shapes={sha256(repr(token).encode()).hexdigest():[[1,0],[0,1]]
                for token in [known,disputed]}
        old=self.folder/"combat-footprints.json"
        old.write_text(json.dumps({"session":"test-session","moves":shapes}))
        untouched=old.read_bytes()
        with ms.Store(index=self.index) as s:
            self.assertEqual(s.migrate_legacy(old,"another",[known]),dict(imported=0,archived=2))
            self.assertEqual(s.migrate_legacy(old),dict(imported=0,archived=0))
            self.assertEqual(s.migrate_legacy(old,"test-session",[known,disputed]),
                             dict(imported=1,archived=0))
            self.assertEqual(s.migrate_legacy(old,"test-session",[known,disputed]),
                             dict(imported=0,archived=0))
            self.assertEqual(s.inspect()["observations"],1)
            self.assertIsNone(aim(s))
            self.assertIsNone(aim(s,condition_key="legacy"))
            self.assertNotIn(b"test-session",self.path.read_bytes())
            self.assertNotIn(b"private portrait",self.path.read_bytes())
            self.assertEqual(old.read_bytes(),untouched)

    def test_writer_exclusion_transient_lock_and_readers(self):
        with ms.Store(index=self.index) as s, ms.Store(index=self.index) as second:
            self.assertTrue(s.writable)
            self.assertFalse(second.writable)
            self.assertIn("knowledge not saved",second.warning)
            with closing(sqlite3.connect(self.path)) as blocker:
                blocker.execute("BEGIN IMMEDIATE")
                self.assertTrue(s.enqueue(sample(1)))
                time.sleep(.22)
                blocker.rollback()
            self.assertTrue(s.flush())
            self.assertEqual(aim(second)["samples"],1)
        with patch.dict(os.environ,PZ_MOVE_WRITES="0"), ms.Store(index=self.index) as reader:
            self.assertFalse(reader.writable)
            self.assertFalse(reader.save(sample(2)))
            self.assertEqual(aim(reader)["samples"],1)

    def test_queue_bounded_does_not_block_and_drains_on_close(self):
        gate=threading.Event()
        entered=threading.Event()
        with ms.Store(index=self.index,capacity=1) as s:
            original=s._append
            def stall(db, event):
                entered.set()
                gate.wait(2)
                return original(db,event)
            with patch.object(s,"_append",side_effect=stall):
                self.assertTrue(s.enqueue(sample(1)))
                self.assertTrue(entered.wait(2))
                self.assertTrue(s.enqueue(sample(2)))
                self.assertFalse(s.enqueue(sample(3)))
                self.assertIn("queue full",s.warning)
                gate.set()
        with ms.Store(index=self.index,writable=False) as s:
            self.assertEqual(aim(s)["samples"],2)

    def test_disk_full_rolls_back_observation_and_preserves_reader(self):
        with ms.Store(index=self.index) as s:
            self.assertTrue(s.save(sample(1)))
            def full(db,*unused):
                pages=db.execute("PRAGMA page_count").fetchone()[0]
                db.execute(f"PRAGMA max_page_count={pages}")
                db.execute("UPDATE observations SET evidence=zeroblob(500000)")
            with patch.object(s,"_project",side_effect=full):
                self.assertFalse(s.save(sample(2)))
            self.assertFalse(s.writable)
            self.assertIn("knowledge not saved",s.warning)
            self.assertEqual(s.inspect()["observations"],1)
            self.assertEqual(aim(s)["samples"],1)

    def test_corruption_preserved_export_restore(self):
        export=self.folder/"export.sqlite3"
        with ms.Store(index=self.index) as s:
            s.save(sample("ok"))
            s.export(export)
            with self.assertRaises(FileExistsError):
                s.export(export)
        broken=b"not a move database"
        self.path.write_bytes(broken)
        with ms.Store(index=self.index) as s:
            self.assertFalse(s.writable)
            self.assertIsNone(aim(s))
            self.assertIn("knowledge not saved",s.warning)
        self.assertEqual(self.path.read_bytes(),broken)
        backup=ms.restore(export,self.path)
        self.assertEqual(backup.read_bytes(),broken)
        with ms.Store(index=self.index) as s:
            self.assertEqual(aim(s)["samples"],1)

    def test_aborted_worker_cannot_commit_a_half_write(self):
        script="""
from move_store import Store
import os
with Store() as s:
    assert s.save(dict(event_id='1', move_id='secretpower', mode='battle', phase='aim', offsets=[[0,0]]))
    s._project=lambda *args: os._exit(49)
    s.save(dict(event_id='2', move_id='secretpower', mode='battle', phase='aim', offsets=[[2,0]]))
"""
        run=subprocess.run([sys.executable,"-B","-s","-c",script],cwd=HERE,timeout=20)
        self.assertEqual(run.returncode,49)
        with ms.Store() as s:
            self.assertTrue(s.writable)
            self.assertEqual(s.inspect()["observations"],1)
            self.assertEqual(aim(s,"secretpower")["offsets"],[[0,0]])

    def test_100_moves_across_reinstall_and_new_process(self):
        index=move_index.index()
        with ms.Store() as s:
            for n,move in enumerate(sorted(index.definitions)[:100]):
                self.assertTrue(s.enqueue(sample(n,move_id=move,highlighted=[[n%7,-(n%9)]])))
            self.assertTrue(s.flush())
            self.assertEqual(s.inspect()["projections"],100)
            self.assertEqual(s.inspect()["migrations"],1)
        # A different install directory has no session or profile files.
        new=self.folder/"new installation"
        new.mkdir()
        for name in ("move_index.py","move_store.py","pz-move-index.json"):
            shutil.copyfile(HERE/name,new/name)
        script="""
import move_store
with move_store.Store() as s:
    for n,move in enumerate(sorted(s.index.definitions)[:100]):
        assert s.prediction(move,'battle','aim')['offsets']==[[n%7,-(n%9)]]
    assert s.inspect()['migrations']==1
    print('restored',s.inspect()['observations'])
"""
        p=subprocess.run([sys.executable,"-B","-s","-c",script],cwd=new,timeout=20,
                         text=True,capture_output=True,check=True)
        self.assertEqual(p.stdout.strip(),"restored 100")


if __name__=="__main__":
    unittest.main()
