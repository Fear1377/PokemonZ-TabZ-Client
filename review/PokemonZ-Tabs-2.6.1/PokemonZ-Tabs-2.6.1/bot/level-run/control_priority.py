"""Serialize actions for one avatar and discard decisions made before manual input."""
from contextlib import contextmanager
from threading import Condition, RLock, local
import time


class ManualIntervention(Exception):
    """The decision belongs to a frame from before the player's latest input."""


class Held(ManualIntervention):
    """A click was held back although nobody took over. The message says why."""


class ClockAtZero(Held):
    """The turn's clock ran out just before the click. Nobody took over, so the fight goes on as it is."""


MANUAL_RECEIPT = {"code": "manual_input"}
CLOCK_RECEIPT = {"code": "clock_zero"}
HELD_RECEIPT = {"code": "held"}


def receipt(stop):
    """What the host sends for a refused action, with the reason, so a log shows which check refused it."""
    base = CLOCK_RECEIPT if isinstance(stop, ClockAtZero) else HELD_RECEIPT if isinstance(stop, Held) else MANUAL_RECEIPT
    return dict(base, why=str(stop))


def refusal(answer):
    """The exception a receipt stands for, or None for any other answer."""
    kinds = {r["code"]: kind for r, kind in ((CLOCK_RECEIPT, ClockAtZero), (HELD_RECEIPT, Held), (MANUAL_RECEIPT, ManualIntervention))}
    kind = kinds.get(answer.get("code")) if isinstance(answer, dict) else None
    return kind(answer.get("why", "")) if kind else None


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
                raise ManualIntervention("the game was used by hand")

    def automatic(self, action, *args):
        with self._action:
            self.check()
            return action(*args)
