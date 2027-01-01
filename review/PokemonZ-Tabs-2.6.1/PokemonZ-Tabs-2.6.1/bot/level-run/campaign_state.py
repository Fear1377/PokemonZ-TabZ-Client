"""Durable quest transitions shared by the live runner and the log replay."""
from dataclasses import asdict, dataclass
import json
import re


@dataclass(frozen=True)
class Stage:
    name: str
    species: str
    total: int
    offer: tuple
    waypoints: tuple
    giver: str = "Mayor Licky"
    tile: tuple = (3,3)


STAGES = (
    Stage("Little Rattie's Siblings", "Rattata", 5,
          ("Rattata", "Why don't you do some jobs for me meanwhile?"),
          ((4,11),(7,13),(3,15),(4,26),(-18,-15),(-21,-15),(-24,-23),(-10,-9))),
    Stage("Harvest Moon Flowers", "flower", 6, ("moon flowers",), ()),
    Stage("Snorlax Hungry!", "Paras", 3, ("hungry",),
          ((11,66),(4,69),(21,70),(22,74),(6,84)), "Snorlax", (0,-7)),
    Stage("Bug Problem", "Weedle", 5, ("Weedle",),
          ((5,65),(9,66),(-1,67),(-1,72),(4,84),(5,93),(6,94),(26,76))),
    Stage("Buzz Buzz Good Night", "Beedrill", 1, ("Beedrill", "Are you ready to venture out?"),
          ((14,164),(15,166),(14,161),(14,156))),
    Stage("Pretty Birdy", "Pidgey", 10, ("Pidgey", "Pretty Birdy", "I'd like you to go there and teach them a lesson."),
          ((15,174),(10,180),(13,185),(14,187),(4,188),(1,187),(7,190),(10,190),(13,180))),
)


def journal_progress(rows, stage):
    for row in rows or ():
        lines = row.splitlines()
        if not lines or lines[0].strip() != stage.name:
            continue
        counted = None                  # the heading a line belongs to: several kinds stand below one another
        for line in lines[1:]:
            match = re.fullmatch(r"(?:(Kill|Loot|Item) Count:)?\s*(?:(.*?)\s*(-?\d+)\s*/\s*(\d+))?", line.strip(), re.I)
            if match is None:
                continue
            counted = match[1] or counted
            if counted is None or match[4] is None or int(match[4])!=stage.total:
                continue
            target = match[2].casefold().strip()
            if counted.lower()=="kill" and not target.startswith(stage.species.casefold()):
                continue
            count = int(match[3])
            if count >= 0:
                return min(count,stage.total)
    return None


def completed_names(rows):
    for row in rows or ():
        lines = [line.strip() for line in row.splitlines() if line.strip()]
        if lines and lines[0]=="Completed Quests":
            return set(lines[1:])
    return None


@dataclass
class QuestState:
    name: str
    phase: str = "offer"
    progress: int = 0
    accepted: float | None = None
    reward: float | None = None
    finished: float | None = None
    losses: int = 0
    train_to: int | None = None
    tile: list | None = None

    @classmethod
    def reconcile(cls, saved, stage, count):
        """Rebase only on session entry. Ordinary in-run observations stay monotonic."""
        if count is None:
            return cls(stage.name)
        if (saved.name!=stage.name or saved.phase=="done" or saved.progress>count
                or saved.phase=="turn-in" and count<stage.total):
            saved=cls(stage.name)
        saved.progress=count
        saved.phase="turn-in" if count==stage.total else "hunt"
        return saved

    def observe(self, rows, stage):
        count = journal_progress(rows, stage)
        if count is None or self.phase in ("turn-in", "done"):
            return False
        before = self.phase,self.progress
        self.progress = min(stage.total,max(count,self.progress))
        self.phase = "turn-in" if self.progress == stage.total else "hunt"
        return before != (self.phase,self.progress)

    def verify_reward(self, rows, now):
        if self.name in (completed_names(rows) or ()):
            self.phase = "done"
            self.finished = now
            return True
        return False

    def loss(self, confirmed_target, current_level):
        if confirmed_target and self.phase=="hunt":
            self.losses += 1
        if self.losses>=3 and current_level is not None and self.train_to is None:
            self.train_to = current_level+2

    def recovered(self, current_level):
        if self.train_to is not None and current_level is not None and current_level>=self.train_to:
            self.losses=0
            self.train_to=None
            return True
        return False

    def save(self, path):
        pending = path.with_suffix(".tmp")
        pending.write_text(json.dumps(asdict(self)), encoding="utf8")
        pending.replace(path)

    @classmethod
    def load(cls, path, stage):
        if path.is_file():
            return cls(**json.loads(path.read_text(encoding="utf8")))
        return cls(stage.name)
