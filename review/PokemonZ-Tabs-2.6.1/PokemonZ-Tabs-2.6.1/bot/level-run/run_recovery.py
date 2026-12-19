"""Small helpers that let long training runs recover instead of stopping.

RecoveryBudget  limits how often a run may reset itself. A won fight after a
                recovery shows the reset worked, so it gives the budget back.
ResultsLog      reads level-results.jsonl incrementally and skips a damaged line
                (for example one cut short when the PC shut down) instead of crashing.
"""
import json
import os
import time


class RecoveryBudget:
    def __init__(self, limit=6, base_pause=4.0, max_pause=45.0, clock=time.monotonic):
        self.limit, self.base_pause, self.max_pause, self.clock = limit, base_pause, max_pause, clock
        self.used = 0
        self.reasons = []

    def take(self, reason):
        """Spend one recovery. False when none are left."""
        if self.used >= self.limit:
            return False
        self.used += 1
        self.reasons.append((self.clock(), reason))
        return True

    def pause(self):
        """Wait a little longer after each consecutive recovery."""
        return min(self.max_pause, self.base_pause * (2 ** max(0, self.used - 1)))

    def success(self):
        """A fight was won, so the last reset worked."""
        self.used = 0


class ResultsLog:
    def __init__(self, path, warn=None):
        self.path, self.warn = path, warn
        self._rows, self._offset, self._identity = [], 0, None

    def rows(self):
        try:
            stat = os.stat(self.path)
        except FileNotFoundError:
            self._rows, self._offset, self._identity = [], 0, None
            return []
        identity = getattr(stat, "st_ino", 0) or getattr(stat, "st_ctime_ns", 0)
        if identity != self._identity or stat.st_size < self._offset:
            # Replaced or truncated: start over.
            self._rows, self._offset, self._identity = [], 0, identity
        if stat.st_size > self._offset:
            with open(self.path, "rb") as stream:
                stream.seek(self._offset)
                chunk = stream.read()
            # Leave an unfinished last line for the next read.
            end = chunk.rfind(b"\n") + 1
            for raw in chunk[:end].splitlines():
                line = raw.decode("utf-8", errors="replace").strip()
                if not line:
                    continue
                try:
                    row = json.loads(line)
                except ValueError:
                    row = None
                if isinstance(row, dict):
                    self._rows.append(row)
                elif self.warn:
                    self.warn(line)
            self._offset += end
        return list(self._rows)

    def append(self, row):
        """Write one complete line in a single call, so readers never see half a row."""
        data = (json.dumps(row) + "\n").encode("utf-8")
        with open(self.path, "ab") as stream:
            # If a previous writer died mid-line, start this row on a fresh line.
            if stream.tell() > 0:
                with open(self.path, "rb") as check:
                    check.seek(-1, os.SEEK_END)
                    if check.read(1) != b"\n":
                        data = b"\n" + data
            stream.write(data)
