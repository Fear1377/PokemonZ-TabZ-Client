"""Requests from a board: "defeat so many of these", for creatures we know our way to on the mainland.

"Cave Resources" from the Daily Sign in Perdido City was the first, on 2026-12-24: 7 Paras, 10 Pidgey and 7 Diglett. The quest
runner knows the way to Paras and Pidgey from the mayor's quests, so each kind here borrows that quest's places. Any other open quest,
one against a boss above all, is not looked at."""
import re
import time

import fast_io
import nav
from campaign_state import STAGES, QuestState, Stage

ORDER = ("Paras", "Weedle", "Pidgey")            # nearest first
PLACES = {kind: next(s.waypoints for s in STAGES if s.species == kind) for kind in ORDER}


def counts(page):
    """{kind: (done, wanted)} of one journal page that counts defeats."""
    head, found, tail = (page or "").partition("Kill Count:")
    if not found:
        return {}
    return {m[1].strip(): (int(m[2]), int(m[3])) for m in re.finditer(r"([A-Z][A-Za-z.' ]*?)\s+(\d{1,3})\s*/\s*(\d{1,3})(?!\d)", tail)}


def find(pages):
    """(title, counts) of the open request with somebody we know the way to, or None."""
    for page in pages or ():
        title = next((line.strip() for line in (page or "").splitlines() if line.strip()), "")
        wanted = counts(page)
        if title not in {s.name for s in STAGES} and any(kind in PLACES for kind in wanted):
            return title, wanted
    return None


def report(title, wanted):
    left = [f"{kind} {done}/{total}" for kind, (done, total) in wanted.items() if done < total]
    if left:
        return f"{title}: all we know the way to is done. Still open: {', '.join(left)}. Please have a look."
    return f"{title}: every count is full. Please hand it in."


def here(seconds=30):
    from campaign import FOREST, KOVE, MEADOW, PASS, TOWN, hud, wait_for
    return wait_for(lambda: hud(fast_io._raw_snap(), "map"), seconds, .24) in (TOWN, MEADOW, FOREST, PASS, KOVE)


def play(run):
    """Do the open request. False when nothing is left in it that we know the way to, so that other quests can go on;
    otherwise the person has the next step."""
    from campaign import Retry, TOWN, hud
    run.stage = run.state = None
    pages = run.read()
    if pages is None:
        pages = run.read()
    if pages is None:
        raise Retry("The active quest journal could not be verified.")
    job = find(pages)
    if job is None:
        return False
    title, wanted = job
    run.event("request found", title=title, counts=wanted)
    run.path = run.main
    run.main.strong = True
    placed = hunted = False
    try:
        for kind in ORDER:
            done, total = wanted.get(kind, (0, 0))
            if done >= total:
                continue
            stage = Stage(title, kind, total, (), PLACES[kind])
            path = run.directory / ("request-" + re.sub("[^a-z]+", "-", f"{title} {kind}".lower()).strip("-") + ".json")
            state = QuestState.reconcile(QuestState.load(path, stage), stage, done)
            state.losses, state.train_to = 0, None
            if not placed:
                run.restore(state.tile)
                placed = True
            run.stage, run.state, run.checkpoint_path = stage, state, path
            run.pending_quest_journal = False
            run.checkpoint()
            hunted = True
            hunt(run)
        pages = run.read() or pages
        title, wanted = find(pages) or (title, wanted)
        run.stage = run.state = None
        if not placed and hud(fast_io._raw_snap(), "map") != TOWN:
            # Started with full counts far from home, as on 2026-12-26 after a pause at 10 of 10 in Blue Nest Pass.
            run.restore()
            placed = True
        if placed:
            for _ in range(3):
                try:
                    run.heal()
                    break
                except nav.Battle:
                    run.battle()
                except Retry as error:
                    run.event("going back was interrupted", reason=str(error))
                    run.restore()
    finally:
        run.main.strong = False
    message = report(title, wanted)
    if not hunted and any(done < total for done, total in wanted.values()):
        # Told already, when the last count we can fill was full. An open Diglett must not hold up every other quest.
        run.event("request left open", title=title, counts=wanted, message=message)
        return False
    run.event("request needs the player", title=title, counts=wanted, message=message)
    run.status(message)
    return True


def hunt(run):
    from campaign import Retry
    attempts = stalls = 0
    while run.state.phase == "hunt":
        if run.state.losses >= 3:
            raise RuntimeError(f"{run.stage.name}: three fights against {run.stage.species} were lost. Please have a look.")
        start = run.path.pos, run.state.progress
        run.status(f"{run.stage.name} · {run.stage.species} {run.state.progress}/{run.stage.total}")
        try:
            run.objective(attempts)
        except nav.Battle:
            run.battle()
        except Retry as error:
            run.event("checkpoint retry", reason=str(error), tile=run.path.pos)
            time.sleep(min(1.2, .2 * (stalls + 1)))
        run.checkpoint()
        attempts += 1
        stalls = stalls + 1 if start == (run.path.pos, run.state.progress) else 0
        if stalls in (3, 7):
            run.corridors.clear()
            run.boss_route_index = None
            run.restore(run.state.tile)
            run.read()
        if stalls >= 12:
            raise Retry(f"{run.stage.name} stalled at {run.stage.species} {run.state.progress}/{run.stage.total}.")
