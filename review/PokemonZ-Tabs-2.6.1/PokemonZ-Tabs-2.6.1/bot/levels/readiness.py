"""Evidence-bounded cooldowns keyed by encounter, roster instance and canonical move."""
from dataclasses import dataclass,field


@dataclass
class Readiness:
    status: str = "unknown"
    last_cast: int | None = None
    last_blocked: int | None = None
    first_ready: int | None = None
    duration: int | None = None
    basis: str | None = None
    ticks: set = field(default_factory=set)
    checked_turn: object = None

    def begin_turn(self, turn):
        # A "cooling down" reply is authoritative for that turn only. The
        # next owned turn can recheck the same card, subject to all normal
        # PP, card and any known duration checks in observe().
        if turn!=self.checked_turn:
            self.checked_turn=turn
            self.last_blocked=self.first_ready=None

    def observe(self,seq,*,rights,pp,cost,disabled=False,ready=None,cooling=False):
        if not rights or disabled or pp is not None and cost is not None and pp<cost:
            self.status="blocked"
        elif cooling or ready is False:
            self.status="cooling"
            self.last_blocked=seq
            self.first_ready=None
        elif pp is None or cost is None:
            self.status="unknown"
        elif ready is True:
            if self.first_ready is None:
                self.first_ready=seq
            self.status="ready"
        elif self.last_cast is not None and self.duration is not None and self.basis in ("own","round") and len(self.ticks)<self.duration:
            self.status="cooling"
        elif self.last_blocked is not None and self.first_ready is None:
            self.status="unknown"
        else:
            self.status="ready"
        return self.status

    def select(self):
        if self.status!="ready":
            return False
        self.status="selecting"
        return True

    def receipt(self,seq,*,accepted,duration=None,basis=None):
        if not accepted:
            self.status="unknown"
            return
        self.last_cast=seq
        self.duration=duration
        self.basis=basis
        self.ticks.clear()
        self.last_blocked=self.first_ready=None
        self.status="accepted"

    def tick(self,seq,basis):
        if self.last_cast is not None and seq>self.last_cast and basis==self.basis and basis in ("own","round"):
            self.ticks.add(seq)


class UnitTimers:
    def __init__(self):
        self.entries={}

    def get(self,epoch,instance,move_id):
        if not instance:
            return Readiness()
        return self.entries.setdefault((epoch,instance,move_id),Readiness())

    def tick(self,epoch,seq,actor=None):
        for (e,u,_),timer in self.entries.items():
            if e==epoch:
                if u==actor:
                    timer.tick(seq,"own")
                timer.tick(seq,"round")

    def remove(self,epoch,instance=None):
        self.entries={k:t for k,t in self.entries.items() if k[0]!=epoch or instance is not None and k[1]!=instance}
