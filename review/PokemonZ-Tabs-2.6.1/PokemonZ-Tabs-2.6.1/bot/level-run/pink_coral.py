"""Coral Quarrel: pick up Pink Coral on both sides of Rainbow Lodge, then report to Tentacruel.
Heigh-Ho!: pick up Pink Crystals around Glimmering Camp in the same way, then report to Miner Machoke.

The spots are fixed plants in the world map data (/obj/Resource/Plants/Coral). The west side comes first: it is
nearer the healer and away from the groups east of the lodge.
"""
import os, re, time
from pathlib import Path
import numpy as np

SITES = ((1, 370), (1, 374), (0, 381), (-7, 357), (-9, 366), (-9, 381), (-14, 371), (-19, 381),
         (39, 366), (45, 368), (40, 378), (39, 358))
GIVER = ("Tentacruel", (26, 379))
FULL = 75                                      # a full coral shows about 101 pink pixels, a harvested one about 49
AGAIN = 90                                     # seconds before an empty spot is tried again

# /obj/Resource/Plants/Crystal, the nine within 45 steps of the camp's healer, as one round. The world map lists 45.
CRYSTALS = ((387, 186), (377, 189), (374, 183), (376, 197), (373, 206), (366, 208), (364, 200), (383, 174), (393, 175))


def spike(frame, dx, dy):
    """How many pixels of a Pink Crystal's one pink spike show. The other crystals of the cave are plain ice."""
    x, y = 480 + dx, 256 + dy
    if not (14 <= x < 946 and 54 <= y < 372):
        return None
    a = np.asarray(frame.convert("RGB").crop((x - 14, y - 30, x + 14, y + 8)), np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return int(((r > g + 15) & (b > g + 10) & (a.max(2) > 60)).sum())


def pink(frame, dx, dy):
    """How many coral-coloured pixels show where a plant `dx`, `dy` pixels away stands."""
    x, y = 480 + dx, 256 + dy
    if not (12 <= x < 948 and 40 <= y < 372):
        return None
    a = np.asarray(frame.convert("RGB").crop((x - 12, y - 16, x + 12, y + 8)), np.int16)
    r, g, b = a[..., 0], a[..., 1], a[..., 2]
    return int(((r > g + 35) & (r > b + 15) & (r > 120)).sum())


def own_lines():
    """The game's latest messages about this character ("You ..."). Other players' chat is not recorded."""
    import tabs_io
    text = " \n".join(t for x, y, t in tabs_io.call("labels", True) if x < 40 and 370 <= y <= 400)
    return [l.strip() for l in re.split(r"[\r\n]+", text) if re.match(r"\s*You\b", l)][-4:]


# What to pick: its places, who wants it, how many pixels a full one shows at least, and how to count them. Picked
# twice on 2026-12-24: a full crystal shows 32 pixels, 21 to 27 under the ring, and none after 11 seconds. It was full again
# after 95 seconds. "rest" is the share that is left when it is picked, "again" how long an empty one stays empty.
KINDS = {"pink coral": dict(sites=SITES, giver=GIVER, full=FULL, name="coral", see=pink, rest=.6, again=AGAIN),
         "pink crystal": dict(sites=CRYSTALS, giver=("Miner Machoke", (397, 196)), full=30, name="crystal", see=spike, rest=.3, again=AGAIN)}


def gather(game, pages, what="pink coral"):
    import fast_io, nav, play
    import coast
    import rainbow_lodge as rl
    from campaign_state import completed_names
    sites, giver, full, name, see = (KINDS[what][k] for k in ("sites", "giver", "full", "name", "see"))
    rest, again = KINDS[what]["rest"], KINDS[what]["again"]
    home = rl.LODGE if what == "pink coral" else "Glimmering Camp"
    pages = rl.about(pages, what)
    title, count, total = rl.progress(pages)
    if count is None:
        game.event("quest without a plan", pages=pages)
        return False
    if count < total and not rl._gauges and fast_io._raw_snap().info.get("hud", {}).get("map") == home:
        rl.heal(game)
    empty = {}
    end = time.monotonic() + 2400
    enough = lambda p: (rl.progress(rl.about(p, what))[1] or 0) >= total

    def reread():
        nonlocal pages
        fresh = game.read()
        if fresh is None and rl.finish_fight(game):
            fresh = game.read()
        pages = rl.about(fresh, what) or pages

    def calm(site):
        """Wait a little for a creature close by to leave: a pick takes 11 seconds, and a fight ends it with nothing.

        On 2026-12-24 at 12:39:38 a Machop right behind her attacked 2.8 seconds after the click. False: a fight began."""
        until, waited = time.monotonic() + 10, False
        while what == "pink crystal" and time.monotonic() < until:
            now = fast_io._raw_snap()
            if play.roster(now):
                return False
            near = [spot for spot in coast.crowd(now) if abs(spot[0]) + abs(spot[1]) <= 3]
            if not near:
                break
            if not waited:
                game.event("waiting for creatures to leave the " + name, site=site, creatures=near)
            waited = True
            time.sleep(.4)
        return True

    def pick(site, pos):
        """Collect one coral. A fight in between roots the character to the spot, so repeat it."""
        nonlocal pages
        dx, dy = nav.px(site[0] - pos[0], site[1] - pos[1])
        for turn in range(8):
            rl.finish_fight(game)
            if turn and what == "pink crystal" and rl.weak():
                return                        # to the healer first, and then this one again
            time.sleep(.3)
            before, was = see(fast_io._raw_snap(), dx, dy), rl.progress(pages)[1]
            if before is not None and before < full:
                game.event(name + " not there", site=site, tile=pos, pink=before)
                break
            if not calm(site):
                continue
            fast_io.click(480 + dx, 256 + dy - 5)
            gone = fought = False
            began = time.monotonic()
            while time.monotonic() - began < 16:      # a ring fills for about 12 s, then the plant shrinks
                time.sleep(.2)
                now = fast_io._raw_snap()
                if play.roster(now):
                    fought = True
                    break
                left = see(now, dx, dy)
                if left is not None and left < before * rest:
                    gone = True
                    break
            if fought:
                game.event(name + " pick interrupted", site=site, tile=pos, attempt=turn + 1)
                if what == "pink coral":
                    rooted.add(site)          # in the cave she could walk on after such a fight: 12:40:13
                continue
            said = own_lines()
            reread()
            count = rl.progress(pages)[1]
            game.event(name + " picked" if (count or 0) > (was or 0) else name + " pick unclear", site=site, tile=pos,
                       pink=before, gone=gone, said=said, count=count, total=total,
                       seconds=round(time.monotonic() - began, 1))
            if gone:
                break
        empty[site] = time.monotonic() + again

    def stay(site, pos):
        """Beside a coral and perhaps rooted: it can still be collected each time it regrows."""
        dx, dy = nav.px(site[0] - pos[0], site[1] - pos[1])
        game.event("staying at a " + name, site=site, tile=pos)
        while not enough(pages) and time.monotonic() < end:
            rl.finish_fight(game)
            area = fast_io._raw_snap().info.get("hud", {}).get("map")
            if area == home:
                rooted.clear()
                return                            # a faint brought us back
            if rl._gauges and rl._gauges[0] < 25:
                break
            there = see(fast_io._raw_snap(), dx, dy)
            if there is not None and there >= full:
                pick(site, pos)
            time.sleep(1)
        rooted.clear()
        nonlocal held
        held = site

    def relogin(reason):
        """No step works after an interrupted pickup. Only a new login has freed the character."""
        count = rl.progress(pages)[1]
        game.event("asking for a new login", site=held, count=count, gauges=list(rl._gauges), reason=reason)
        relog = os.environ.get("PZ_RELOG_FILE")
        if relog:                                 # an unattended driver signs in again and restarts this runner
            game.status(f"{title}: {count}/{total}, logging in again to free the character")
            Path(relog).touch()
            time.sleep(60)
            raise rl.Lost("The new login did not happen.")
        raise rl.Choice("The game is holding the character in place after an interrupted pickup. "
                        "Choose Reconnect in the Game menu, then start quests again.")

    def go(walk, *args, **kw):
        nonlocal held
        try:
            out = walk(game, *args, **kw)
        except rl.Lost as e:
            if held and "No open route" in str(e):
                relogin(str(e))
            raise
        held = None
        return out

    rooted, held = set(), None
    here = fast_io._raw_snap()
    if here.info.get("hud", {}).get("map") in rl.WATERS and what == "pink coral":      # started beside a coral: perhaps rooted there
        tile = rl.sure(rl.scores(here))
        for site in sites:
            if tile and abs(tile[0] - site[0]) + abs(tile[1] - site[1]) == 1:
                held = site
                stay(site, tile)

    while not enough(pages):
        if time.monotonic() > end:
            raise rl.Lost(f"{name}: {rl.progress(pages)[1]}/{total} after 40 minutes.")
        if rl.weak():
            game.event("healing before the next fight", gauges=list(rl._gauges))
            go(rl.heal)
            reread()
            continue
        ready = [s for s in sites if empty.get(s, 0) <= time.monotonic()]
        if not ready:
            if rl.rest(3):
                rl.finish_fight(game)
            continue
        site = ready[0]
        game.status(f"{title}: {rl.progress(pages)[1]}/{total}, walking to a {name} at {site}")
        try:
            pos = go(rl.travel, site, near=1, until=lambda p: enough(p) or rl.weak())
        except rl.Lost as e:
            game.event(name + " not reached", site=site, reason=str(e))
            empty[site] = time.monotonic() + 300
            if "No open route" in str(e):
                continue
            raise
        if pos is None or abs(pos[0] - site[0]) + abs(pos[1] - site[1]) > 1:
            continue                              # a fight sent her to heal, or the count is complete
        pick(site, pos)
        if rooted:
            stay(site, pos)
    game.status(f"{title}: reporting to {giver[0]}")
    go(rl.ask, *giver)
    done = completed_names(game.read(completed=True))
    if not done or not any(title == d or title.split(",")[0] == d.split(",")[0] for d in done):
        raise rl.Lost(f"The completed journal has not confirmed {title}.")
    game.event("follow-up turn-in verified", title=title, area=home)
    return True


# Sprite colours in daylight, measured by palette.py; none of them occurs elsewhere in the measured scenes.
FISH = {"Qwilfish": ((88, 136, 200), (72, 88, 168), (56, 72, 96), (192, 176, 80), (136, 168, 232), (104, 80, 48),
                     (224, 216, 112), (208, 80, 96)),
        "Chinchou": ((96, 120, 208), (136, 152, 248), (64, 88, 168), (160, 200, 248), (0, 56, 112), (136, 96, 24),
                     (208, 176, 88), (176, 136, 56))}
wanted = set(FISH)                             # those still short of their count
