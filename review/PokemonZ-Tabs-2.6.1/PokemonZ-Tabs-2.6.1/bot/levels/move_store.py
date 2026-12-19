"""Durable, local move evidence. One observer writes, any worker can inspect.

The game never needs a database lock in order to act. A prediction describes
a historical indicator, never permission to dispatch an action.
"""
from __future__ import annotations

import argparse
from concurrent.futures import Future
from contextlib import ExitStack, closing, contextmanager
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import re
import sqlite3
import tempfile
import threading
import time
import zlib


SCHEMA = 1
APP_ID = 0x545A4D56  # TZMV
PROVISIONAL = re.compile(r"provisional-[0-9a-f]{24}")
SAFE_TOKEN = re.compile(r"[a-zA-Z0-9._:-]{1,80}")
RESULTS = {
    "observed", "accepted", "miss", "missed", "cancelled", "canceled", "hit", "highlighted",
    "selected", "confirmed", "spent", "pending", "blocked", "denied", "failed", "ambiguous",
    "incomplete", "unknown", "legacy", "rejected", "ready", "instant", "stale", "interrupted",
}
IGNORED = {"ambiguous", "stale", "legacy", "interrupted", "rejected", "denied", "failed"}
MASKS = ("highlighted", "visible", "blocked", "occluded", "unknown")
DDL = """
CREATE TABLE definitions(
  ruleset TEXT, move_id TEXT, rule_hash TEXT NOT NULL, facts BLOB NOT NULL,
  PRIMARY KEY(ruleset,move_id));
CREATE TABLE aliases(
  ruleset TEXT, normalized_alias TEXT, move_id TEXT,
  PRIMARY KEY(ruleset,normalized_alias,move_id),
  FOREIGN KEY(ruleset,move_id) REFERENCES definitions);
CREATE TABLE observations(
  seq INTEGER PRIMARY KEY, event_id TEXT UNIQUE NOT NULL, ruleset TEXT NOT NULL,
  move_id TEXT NOT NULL, mode TEXT NOT NULL, phase TEXT NOT NULL, condition_key TEXT NOT NULL,
  detector_version TEXT NOT NULL, complete INTEGER NOT NULL, result TEXT NOT NULL,
  evidence BLOB NOT NULL, offsets TEXT, created TEXT DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE links(
  seq INTEGER PRIMARY KEY REFERENCES observations, move_id TEXT NOT NULL, rule_hash TEXT NOT NULL);
CREATE INDEX lookup ON links(move_id,rule_hash,seq);
CREATE TABLE projections(
  ruleset TEXT, move_id TEXT, mode TEXT, phase TEXT, condition_key TEXT, prediction TEXT NOT NULL,
  PRIMARY KEY(ruleset,move_id,mode,phase,condition_key));
CREATE TABLE migrations(
  schema_version INTEGER, kind TEXT, ruleset TEXT, input_digest TEXT,
  completed TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
  PRIMARY KEY(schema_version,kind,ruleset,input_digest));
CREATE TABLE legacy_archive(
  input_digest TEXT, key_digest TEXT, offsets BLOB NOT NULL,
  PRIMARY KEY(input_digest,key_digest));
CREATE TABLE corrections(
  revision INTEGER PRIMARY KEY, ruleset TEXT NOT NULL, operation TEXT NOT NULL,
  source TEXT NOT NULL, target TEXT, count INTEGER NOT NULL, created TEXT DEFAULT CURRENT_TIMESTAMP);
"""


def default_path():
    root = Path(os.environ["LOCALAPPDATA"])/"PokemonZFastRun"/"knowledge"
    return Path(os.environ.get("PZ_MOVE_DB", root/"moves.sqlite3")).resolve()


def _json(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _hash(value):
    return hashlib.sha256(value.encode("utf8")).hexdigest()


def _pack(value):
    return zlib.compress(_json(value).encode("utf8"), 3)


def _tiles(points):
    out = set()
    for pair in points:
        if len(pair) != 2 or not all(type(n) is int and abs(n) <= 512 for n in pair):
            raise ValueError("Invalid grid offset")
        out.add(tuple(pair))
    if len(out) > 8192:
        raise ValueError("Uncalibrated viewport")
    return sorted(out)


def _condition(value):
    # The calling code may include actor-specific details by accident.
    return "default" if value == "default" else _hash(_json(value))


def _sample(event, index):
    """Allowlist numeric evidence and machine codes. Never serialize input dictionaries."""
    move = event["move_id"]
    mode, phase = event["mode"], event["phase"]
    if move not in index.definitions and not PROVISIONAL.fullmatch(move):
        raise ValueError("Unknown stable move ID")
    if mode not in ("field", "battle") or phase not in ("aim", "effect", "cast"):
        raise ValueError("Unknown observation context")
    if event.get("ruleset", index.ruleset) != index.ruleset:
        raise ValueError("Wrong game ruleset")
    if not event["event_id"]:
        raise ValueError("Missing selection event")
    result = event.get("result", "observed")
    detector = str(event.get("detector_version", "1"))
    if result not in RESULTS or not SAFE_TOKEN.fullmatch(detector):
        raise ValueError("Unsupported result or detector")
    masks = {k: _tiles(event.get(k, ())) for k in MASKS}
    if "highlighted" not in event:
        masks["highlighted"] = _tiles(event.get("offsets", ()))
    transform = event.get("transform") or []
    if (len(transform) > 16 or not all(type(n) in (int, float) and math.isfinite(n)
                                       and abs(n) < 1000000 for n in transform)):
        raise ValueError("Invalid numeric transform")
    masks["transform"] = list(transform)
    complete = event.get("complete") is True and not any(
        masks[k] for k in ("blocked","occluded","unknown"))
    positive = masks["highlighted"]
    if set(positive).intersection(masks["blocked"]) or (
            masks["visible"] and not set(positive).issubset(masks["visible"])):
        result = "ambiguous"
    if phase=="cast" or result in IGNORED or (phase=="effect" and result in ("cancelled","canceled")):
        positive = []
    return (_hash(str(event["event_id"])), index.ruleset, move, mode, phase,
            _condition(event.get("condition_key","default")), detector, int(complete), result,
            _pack(masks), _json(positive) if positive else None)


def _connect(path, read_only=False):
    uri = path.resolve().as_uri()+("?mode=ro" if read_only else "?mode=rwc")
    db = sqlite3.connect(uri, timeout=.15, uri=True, check_same_thread=False, isolation_level=None)
    try:
        db.execute("PRAGMA foreign_keys=ON")
        db.execute("PRAGMA trusted_schema=OFF")
        if read_only:
            db.execute("PRAGMA query_only=ON")
        else:
            db.execute("PRAGMA synchronous=FULL")
        return db
    except Exception:
        db.close()
        raise


def _check(db):
    if (db.execute("PRAGMA application_id").fetchone()[0] != APP_ID
            or db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA):
        raise sqlite3.DatabaseError("Unrecognized knowledge schema")
    if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise sqlite3.DatabaseError("Integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise sqlite3.DatabaseError("Invalid reference")


@contextmanager
def _writer_lock(path):
    # The OS releases this advisory lock even on abnormal process termination.
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.with_suffix(path.suffix+".writer").open("a+b") as handle:
        handle.seek(0)
        if os.name == "nt":
            import msvcrt
            msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


def _backup(db, target):
    target = Path(target).resolve()
    target.parent.mkdir(parents=True, exist_ok=True)
    with target.open("xb"):
        pass
    try:
        with closing(_connect(target)) as copy:
            db.backup(copy)
            _check(copy)
    except Exception:
        target.unlink(missing_ok=True)
        raise
    return target


def _snapshot(path):
    return path.with_name(f"{path.name}.before-{time.time_ns()}.bak")


def restore(source, destination):
    """Offline restore. Preserve the replaced file, even when it was corrupt."""
    source, dest = Path(source).resolve(), Path(destination).resolve()
    if source == dest:
        raise ValueError("Select a different export file")
    with _writer_lock(dest), closing(_connect(source, True)) as db:
        _check(db)
        if any(Path(str(dest)+suffix).exists() for suffix in ("-wal","-shm","-journal")):
            raise OSError("Close all workers and recover pending transactions first")
        with tempfile.TemporaryDirectory(dir=dest.parent) as stage:
            temp = _backup(db, Path(stage)/"restored.db")
            saved = None
            if dest.exists():
                saved = _snapshot(dest)
                dest.replace(saved)
            try:
                temp.replace(dest)
            except OSError:
                if saved:
                    saved.replace(dest)
                raise
        return saved


def _transaction(db, fn):
    for attempt in range(4):
        try:
            db.execute("BEGIN IMMEDIATE")
            result = fn(db)
            db.commit()
            return result
        except sqlite3.OperationalError as exc:
            db.rollback()
            if attempt == 3 or getattr(exc, "sqlite_errorcode", 0) & 255 not in (
                    sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
                raise
            time.sleep(.025 * 2**attempt)
        except Exception:
            db.rollback()
            raise


def _prediction(rows, provisional):
    """Compare whole masks from the most recent detector without combining them."""
    detector = rows[0][0]
    samples = [(full, offsets) for d, full, offsets in rows if d==detector]
    whole = [offsets for full, offsets in samples if full]
    offsets = json.loads(whole[0] if whole else samples[0][1])
    conflict = False
    if whole:
        allowed = set(map(tuple,offsets))
        conflict = len(set(whole))>1 or any(
            not set(map(tuple,json.loads(part))).issubset(allowed)
            for full,part in samples if not full)
    trust = "confirmed" if len(whole)>=2 and not provisional else "provisional"
    return dict(offsets=[] if conflict else offsets, trust="disputed" if conflict else trust,
                detector_version=detector, samples=len(samples), complete_samples=len(whole))


class Store:
    def __init__(self, path=None, index=None, *, writable=True, capacity=128):
        if index is None:
            import move_index
            index = move_index.index()
        self.index = index
        self.ruleset = index.ruleset
        self.path = Path(path).resolve() if path else default_path()
        self.warning = ""
        self.writable = False
        self._read = self._thread = None
        self._closed = False
        self._stack = ExitStack()
        self._queue = queue.Queue(maxsize=max(1,capacity))
        self._state = threading.Lock()
        writer = writable and os.environ.get("PZ_MOVE_WRITES", "1") != "0"
        if writer:
            try:
                self._stack.enter_context(_writer_lock(self.path))
                fresh = not self.path.exists()
                db = self._stack.enter_context(closing(_connect(self.path)))
                self._bootstrap(db,fresh)
                self.writable = True
                self._thread = threading.Thread(target=self._worker,args=(db,),
                                                name="TabZ move storage", daemon=True)
                self._thread.start()
            except (sqlite3.Error,OSError,ValueError,KeyError,TypeError):
                self._stack.close()
                self.warning = "knowledge not saved (storage unavailable)"
        self._reader()

    def _reader(self):
        if not self._read and not self._closed and self.path.is_file():
            try:
                db = _connect(self.path,True)
                try:
                    _check(db)
                except Exception:
                    db.close()
                    raise
                self._read = db
                self._stack.callback(db.close)
            except (sqlite3.Error,OSError):
                self.warning = "knowledge not saved (database unavailable)"
        return self._read

    def _fingerprint(self, move):
        if PROVISIONAL.fullmatch(move):
            return self.ruleset
        return self.index.definitions[move]["rule_hash"]

    def _bootstrap(self, db, fresh):
        if not fresh:
            _check(db)
        digest = _hash(_json([self.index.definitions,self.index.aliases]))
        if not fresh:
            last = db.execute("SELECT input_digest FROM migrations WHERE kind='seed' "
                              "AND ruleset=? ORDER BY rowid DESC LIMIT 1", (self.ruleset,)).fetchone()
            if last == (digest,):
                return
            _backup(db,_snapshot(self.path))
        def seed(db):
            if fresh:
                db.execute(f"PRAGMA application_id={APP_ID}")
                db.execute(f"PRAGMA user_version={SCHEMA}")
                for statement in DDL.strip().split(";"):
                    if statement.strip():
                        db.execute(statement)
            db.execute("DELETE FROM aliases WHERE ruleset=?", (self.ruleset,))
            db.execute("DELETE FROM definitions WHERE ruleset=?", (self.ruleset,))
            db.executemany("INSERT INTO definitions VALUES(?,?,?,?)", (
                (self.ruleset,mid,self._fingerprint(mid),_pack(data))
                for mid,data in self.index.definitions.items()))
            db.executemany("INSERT INTO aliases VALUES(?,?,?)", (
                (self.ruleset,alias,mid) for alias,mids in self.index.aliases.items() for mid in mids))
            self._rebuild(db)
            db.execute("INSERT OR REPLACE INTO migrations(schema_version,kind,ruleset,input_digest) "
                       "VALUES(?,?,?,?)", (SCHEMA,"seed",self.ruleset,digest))
        _transaction(db,seed)

    def _project(self, db, move, mode, phase, condition):
        key = self.ruleset,move,mode,phase,condition
        rows = db.execute(
            "SELECT detector_version,complete,offsets FROM links l JOIN observations o USING(seq) "
            "WHERE l.move_id=? AND rule_hash=? AND mode=? AND phase=? AND condition_key=? "
            "AND offsets IS NOT NULL ORDER BY o.seq DESC",
            (move,self._fingerprint(move),mode,phase,condition)).fetchall()
        if rows:
            value = _prediction(rows, bool(PROVISIONAL.fullmatch(move)))
            db.execute("INSERT OR REPLACE INTO projections VALUES(?,?,?,?,?,?)", (*key,_json(value)))
        else:
            db.execute("DELETE FROM projections WHERE ruleset=? AND move_id=? AND mode=? "
                       "AND phase=? AND condition_key=?",key)

    def _rebuild(self, db):
        # Only equivalent rule hashes carry evidence across game versions.
        db.execute("DELETE FROM projections WHERE ruleset=?", (self.ruleset,))
        keys = db.execute("SELECT DISTINCT l.move_id,mode,phase,condition_key FROM links l "
                          "JOIN observations o USING(seq) WHERE offsets IS NOT NULL").fetchall()
        for move,mode,phase,condition in keys:
            if move in self.index.definitions or PROVISIONAL.fullmatch(move):
                self._project(db,move,mode,phase,condition)
        return True

    def _append(self, db, sample):
        cursor = db.execute(
            "INSERT INTO observations(event_id,ruleset,move_id,mode,phase,condition_key,"
            "detector_version,complete,result,evidence,offsets) VALUES(?,?,?,?,?,?,?,?,?,?,?) "
            "ON CONFLICT(event_id) DO NOTHING",sample)
        if not cursor.rowcount:
            return False
        mid = sample[2]
        db.execute("INSERT INTO links VALUES(?,?,?)", (cursor.lastrowid,mid,self._fingerprint(mid)))
        if sample[-1]:
            self._project(db,*sample[2:6])
        return True

    def _worker(self, db):
        while True:
            task = self._queue.get()
            try:
                if task is None:
                    return
                action, result = task
                try:
                    value = _transaction(db,action) if self.writable else False
                except Exception:
                    # Never serialize the SQLite error. It might contain a local path.
                    self.writable = False
                    self.warning = "knowledge not saved (write failed, read-only mode)"
                    value = False
                result.set_result(value)
            finally:
                self._queue.task_done()

    def _submit(self, action, wait=True):
        with self._state:
            if not self.writable or self._closed:
                return False
            result = Future()
            try:
                self._queue.put_nowait((action,result))
            except queue.Full:
                self.warning = "knowledge not saved (queue full)"
                return False
        return result.result() if wait else True

    def save(self, event, *, wait=True):
        if not self.writable:
            return False
        try:
            sample = _sample(event,self.index)
        except (TypeError,ValueError,KeyError,OverflowError):
            self.warning = "knowledge not saved (invalid observation)"
            return False
        return self._submit(lambda db: self._append(db,sample),wait)

    def enqueue(self, event):
        return self.save(event,wait=False)

    def flush(self):
        self._queue.join()
        return not self.warning

    def close(self):
        with self._state:
            if self._closed:
                return
            self._closed = True
            if self._thread:
                self._queue.put(None)
                self._thread.join()
            self.writable = False
            self._stack.close()
            self._read = None

    def __enter__(self):
        return self

    def __exit__(self,*args):
        self.close()

    def prediction(self, move_id, mode, phase, condition_key="default", *, detector_version=None):
        db = self._reader()
        if db is None:
            return None
        try:
            row = db.execute(
                "SELECT prediction FROM projections WHERE ruleset=? AND move_id=? AND mode=? "
                "AND phase=? AND condition_key=?",
                (self.ruleset,move_id,mode,phase,_condition(condition_key))).fetchone()
            if row:
                value = json.loads(row[0])
                if detector_version is None or str(detector_version)==value["detector_version"]:
                    return value
        except (sqlite3.Error,ValueError,KeyError,TypeError):
            self.warning = "knowledge not saved (lookup failed)"
        return None

    def rebuild(self):
        return self._submit(self._rebuild)

    def _correct(self, db, source, target):
        # Keep original samples immutable. Only their active attribution changes.
        key = source,self._fingerprint(source)
        if target:
            changed = db.execute("UPDATE links SET move_id=?,rule_hash=? WHERE move_id=? AND rule_hash=?",
                                 (target,self._fingerprint(target),*key)).rowcount
        else:
            changed = db.execute("DELETE FROM links WHERE move_id=? AND rule_hash=?", key).rowcount
        if changed:
            db.execute("INSERT INTO corrections(ruleset,operation,source,target,count) VALUES(?,?,?,?,?)",
                       (self.ruleset, "merge" if target else "exclude",source,target,changed))
            # Invalidate matching historical projections too, for rollback safety.
            db.execute("DELETE FROM projections WHERE move_id IN (?,?)",(source,target))
            self._rebuild(db)
        return changed

    def correct(self, move_id):
        """Exclude the current move's compatible evidence, preserving an audit trail."""
        if move_id not in self.index.definitions and not PROVISIONAL.fullmatch(move_id):
            raise ValueError("Expected a move ID")
        return self._submit(lambda db: self._correct(db,move_id,None))

    def merge(self, provisional, move_id):
        """Only an explicitly adjudicated unknown ID can be reassigned."""
        if not PROVISIONAL.fullmatch(provisional) or move_id not in self.index.definitions:
            raise ValueError("Expected one provisional and one defined ID")
        return self._submit(lambda db: self._correct(db,provisional,move_id))

    def export(self, destination):
        self.flush()
        db = self._reader()
        if not db:
            raise OSError("No readable move store")
        return _backup(db,Path(destination))

    def inspect(self, move_id=None):
        db = self._reader()
        if db is None:
            return {"warning":self.warning or "No move store yet"}
        data = {"ruleset":self.ruleset,"sqlite":sqlite3.sqlite_version,
                "schema":SCHEMA,"warning":self.warning}
        if not move_id:
            for table in ("definitions","aliases","observations","projections","migrations",
                          "legacy_archive","corrections"):
                data[table] = db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
            return data
        key = self.ruleset,move_id
        fact = db.execute("SELECT facts FROM definitions WHERE ruleset=? AND move_id=?",key).fetchone()
        data["definition"] = json.loads(zlib.decompress(fact[0])) if fact else None
        data["projections"] = [dict(mode=m,phase=p,condition_key=c,**json.loads(value)) for m,p,c,value in
            db.execute("SELECT mode,phase,condition_key,prediction FROM projections WHERE ruleset=? "
                       "AND move_id=?",key)]
        data["observations"] = [dict(seq=s,mode=m,phase=p,result=r,complete=bool(full),
                                     detector_version=v,**json.loads(zlib.decompress(payload)))
            for s,m,p,r,full,v,payload in db.execute(
                "SELECT seq,mode,phase,result,complete,detector_version,evidence FROM observations "
                "WHERE ruleset=? AND move_id=? ORDER BY seq DESC LIMIT 50",key)]
        data["corrections"] = db.execute("SELECT revision,operation,source,target,count FROM corrections "
                                         "WHERE ruleset=? AND (source=? OR target=?)",
                                         (*key,move_id)).fetchall()
        return data

    def migrate_legacy(self, path, session=None, tuples=()):
        """Archive old unions. Only exact active-session preimages may attribute them."""
        path = Path(path)
        empty = dict(imported=0,archived=0)
        if not self.writable or path.name!="combat-footprints.json" or not path.is_file():
            return empty
        try:
            if path.stat().st_size > 2_000_000:
                raise ValueError("Invalid legacy file")
            raw = json.loads(path.read_bytes())
            records = raw["moves"]
            input_digest = _hash(_json(records))
            known = {}
            if session and raw.get("session")==session:
                for identity,name,cost in tuples:
                    ids = self.index.aliases.get(name,())
                    if identity and len(ids)==1:
                        known[_hash(repr((identity,name,cost)))] = ids[0]
            matched = {key:known[key] for key in records if key in known}
            digest = _hash(_json([input_digest,matched]))
            marker = (SCHEMA,"legacy",self.ruleset,digest)
            if self._read.execute("SELECT 1 FROM migrations WHERE schema_version=? AND kind=? "
                                  "AND ruleset=? AND input_digest=?",marker).fetchone():
                return empty
            rows = []
            for key,points in records.items():
                cells = _tiles(points)
                if not re.fullmatch("[0-9a-f]{64}",key):
                    raise ValueError("Invalid legacy key")
                key_digest = _hash(key)
                if key in matched:
                    sample = _sample(dict(event_id="legacy:"+_hash(_json([key,cells])),
                        move_id=matched[key],mode="battle",phase="aim",condition_key="legacy",
                        highlighted=cells,complete=False,result="legacy",detector_version="legacy"),
                        self.index)
                    rows.append((key_digest,None,sample))
                else:
                    rows.append((key_digest,_pack(cells),None))
            self.flush()
            _backup(self._read,_snapshot(self.path))
        except (sqlite3.Error,OSError,AttributeError,ValueError,KeyError,TypeError):
            self.warning = "knowledge not saved (legacy archive unavailable)"
            return empty

        def archive(db):
            imported = archived = 0
            for key_digest,points,sample in rows:
                if sample:
                    imported += int(self._append(db,sample))
                else:
                    archived += db.execute("INSERT OR IGNORE INTO legacy_archive VALUES(?,?,?)",
                                           (input_digest,key_digest,points)).rowcount
            db.execute("INSERT OR IGNORE INTO migrations(schema_version,kind,ruleset,input_digest) "
                       "VALUES(?,?,?,?)",marker)
            return dict(imported=imported,archived=archived)
        return self._submit(archive) or empty


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",type=Path,default=default_path())
    actions = parser.add_subparsers(dest="action",required=True)
    actions.add_parser("inspect").add_argument("move_id",nargs="?")
    for name in ("export","restore"):
        actions.add_parser(name).add_argument("file",type=Path)
    actions.add_parser("correct",help="Exclude evidence for one move").add_argument("move_id")
    merge = actions.add_parser("merge",help="Attribute a provisional ID after verification")
    merge.add_argument("provisional")
    merge.add_argument("move_id")
    actions.add_parser("rebuild")
    args = parser.parse_args()
    if args.action=="restore":
        print("Previous data backup",restore(args.file,args.db))
        return
    with Store(args.db,writable=args.action not in ("inspect","export")) as store:
        if args.action=="inspect":
            print(json.dumps(store.inspect(args.move_id),indent=2,ensure_ascii=True))
        elif args.action=="export":
            print(store.export(args.file))
        else:
            if not store.writable:
                raise SystemExit(store.warning or "Move writes disabled")
            if args.action=="correct":
                value=store.correct(args.move_id)
            elif args.action=="merge":
                value=store.merge(args.provisional,args.move_id)
            else:
                value=store.rebuild()
            if store.warning:
                raise SystemExit(store.warning)
            print(value)


if __name__=="__main__":
    main()
