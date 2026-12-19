"""Serialize actions for one avatar and discard decisions made before manual input."""
from contextlib import contextmanager
from threading import Condition, RLock, local
import time


class ManualIntervention(Exception):
    """The decision belongs to a frame from before the player's latest input."""


MANUAL_RECEIPT = {"code": "manual_input"}


class ControlPriority:
    def __init__(self, quiet=.25):
        self._state = Condition()
        self._action = RLock()
        self._thread = local()
        self._pending = 0
        self._generation = 0
        self._quiet = quiet
        self._until = 0.

    @contextmanager
    def manual(self):
        with self._state:
            self._generation += 1
            self._pending += 1
            self._state.notify_all()
        try:
            with self._action:
                yield
        finally:
            with self._state:
                self._pending -= 1
                self._generation += 1
                self._until = time.monotonic() + self._quiet
                self._state.notify_all()

    def observation(self, read):
        with self._state:
            self._thread.generation = self._generation
        return read()

    def check(self):
        with self._state:
            observed = getattr(self._thread, "generation", 0)
            if self._pending or observed != self._generation or time.monotonic() < self._until:
                raise ManualIntervention()

    def automatic(self, action, *args):
        with self._action:
            self.check()
            return action(*args)
