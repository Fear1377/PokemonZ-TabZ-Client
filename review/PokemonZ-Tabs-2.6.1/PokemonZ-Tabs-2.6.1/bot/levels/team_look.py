"""Learn what the player's own battler and the partner look like, from the game alone.

No list of species is involved. The creature on the map and the one in a fight are the same picture, only darker on the
map in the evening, by one common factor. So the player's battler is learned while walking. In a fight the countdown runs
only on our turns and the camera centers whoever acts: it is either that creature or the partner.
"""
import time

import numpy as np

STEADY = 1.2                 # seconds a bar and the health number must agree
LAGGING = 4                  # the same while the number has not moved since a bar did, as it may still be the old one
CENTER = (slice(219, 255), slice(456, 504))


def _center(frame):
    return np.asarray(frame)[CENTER][..., :3].astype(np.int16).reshape(-1, 3)


def _shared(one, two, scale=1.0, near=5):
    """Colors of `one`, brightened by 1/scale, that are among `two`."""
    if one is None or two is None or not len(one) or not len(two):
        return 0
    return int((np.abs(one[:, None] / scale - two[None]).max(axis=2) <= near).any(axis=1).sum())


def _colors(pixels):
    """Colors with some area in the middle of the view, dark outlines and white left out."""
    values, counts = np.unique(pixels, axis=0, return_counts=True)
    keep = (counts >= 5) & (values.max(axis=1) >= 40) & (values.min(axis=1) <= 235)
    return values[keep]


class TeamLook:
    LOOK_EVERY = .8          # seconds between two looks on the map

    def __init__(self):
        self.reset()

    def reset(self):
        self.field = None        # the player's battler as seen on the map
        self.player = None       # the same at full light, as in a fight
        self._rescaled = -9
        self.sharp = False       # player colors read in a fight, not computed from the map
        self.partner = None
        self.full = {}           # level -> the most health seen
        self.proved = set()      # pairs of portraits told apart by health
        self.votes = {}          # pair of portraits -> portrait -> the health numbers that fitted its bar only
        self.faces = {}          # portrait digest -> "me" or "ally"
        self._last = None
        self._looked = 0
        self._partner_first = None
        self.new_fight()

    def new_fight(self):
        self.order = None        # who held our first turn of this fight
        self._answer = None
        self._turns_from = None  # when our countdown was first seen in this fight
        self._steady = None
        self._seen = None        # the bars and the health number of the last look
        self._old_number = None  # the number shown when a bar last moved
        self._alone = None

    # ---- on the map
    def walk(self, frame, now):
        self.new_fight()
        if now - self._looked < (self.LOOK_EVERY if self.field is None else 15):
            return
        self._looked = now
        from battle_roles import body_colors
        seen = body_colors(frame)
        if seen is None:
            return
        before, self._last = self._last, seen
        if before is None:
            return
        for scale in np.arange(.6, 1.67, .01) if _shared(before, seen) < 4 else (1.0,):
            # Dusk falls between two looks as well.
            if _shared(before, seen, scale) >= 4:
                both = seen[(np.abs(before[:, None] / scale - seen[None]).max(axis=2) <= 5).any(axis=0)]
                if self.field is not None and self._scale(self.field, both, low=.4, high=2.5) is None:
                    self.player = self.partner = None         # another battler was chosen
                    self.sharp = False
                    self.faces.clear()
                self.field = both
                return

    @staticmethod
    def _scale(dark, full, low=.35, high=1.03):
        """The one factor that turns the map colors into those of the fight."""
        # Several neighboring factors fit equally many colors. The one that fits them most closely is right.
        best = max(((_shared(dark, full, scale), _shared(dark, full, scale, near=2), -abs(1 - scale), scale)
                    for scale in np.arange(low, high, .01)), default=None)
        return best[3] if best and best[0] >= max(3, round(.6 * len(dark))) else None

    # ---- in a fight, while our countdown runs and both of ours stand
    def acting(self, frame, now):
        """Return "me", "ally" or None for the centered battler."""
        if self._turns_from is None:
            self._turns_from = now
        from battle_roles import body_colors, bubble_over, support, tree_canopy
        if self.field is None:
            return None
        pixels = _center(frame)
        key = pixels.tobytes()
        if self._answer and self._answer[0] == key:
            return self._answer[1]
        role = None
        covered = bubble_over(frame) or tree_canopy(frame)
        if self.player is None:
            scale = self._scale(self.field, _colors(pixels))
            if scale is not None:
                bright = np.clip(np.rint(self.field / scale), 0, 255).astype(np.int16)
                amount, kinds = support(pixels, bright)
                if amount < 40 or kinds < 3:
                    return None      # a few colors fit by chance, or most of the body is covered
                self.player = bright
        mine, kinds = support(pixels, self.player) if self.player is not None else (0, 0)
        if self.player is not None and (mine < 40 or kinds < 3) and not covered and now - self._rescaled > .5:
            # The arena fades in at the start of a fight. Colors computed from a picture in that moment are too dark, and
            # on 2026-12-24 the player's battler was recognized in 1 of 48 looks after it. A fade never makes them too
            # bright, so a brighter fit of most colors is the right one.
            self._rescaled = now
            seen = _colors(pixels)
            scale = self._scale(self.field, seen)
            if scale is not None and _shared(self.field, seen, scale) >= 4:
                bright = np.clip(np.rint(self.field / scale), 0, 255).astype(np.int16)
                amount, found = support(pixels, bright)
                if amount >= 40 and found >= 3 and bright.max() > self.player.max() + 2:
                    self.player, self.sharp = bright, False
                    mine, kinds = amount, found
                    if self.partner is not None and _shared(self.partner, bright, near=6) >= 3:
                        self.partner = None        # it was the player's battler, taken for the other one
        if mine >= 40 and kinds >= 3:
            role = "me"
            if not self.sharp and (seen := body_colors(frame)) is not None:
                # Colors that are covered in this picture stay as computed. Dropping them left four of eight behind a
                # bubble in the pictures of 2026-12-24, and later turns were then matched to the wrong one of ours.
                apart = np.abs(self.player[:, None] - seen[None]).max(axis=2)
                close = apart.min(axis=1) <= 6
                if close.sum() >= 4:
                    exact = np.where(close[:, None], seen[apart.argmin(axis=1)], self.player)
                    self.player, self.sharp = np.unique(exact, axis=0).astype(np.int16), True
        elif mine <= 12:
            seen = body_colors(frame)
            if self.partner is not None:
                amount, kinds = support(pixels, self.partner)
                role = "ally" if amount >= 40 and kinds >= 3 else None
            if role is None and seen is not None and not covered:
                # The camera may still be gliding over an opponent. Two looks a second apart must agree.
                first = self._partner_first
                if first is None or not .8 <= now - first[0] <= 60 or _shared(first[1], seen) < 4:
                    if first is None or now - first[0] > .8:
                        self._partner_first = now, seen
                else:
                    self.partner = seen[(np.abs(seen[:, None] - first[1][None]).max(axis=2) <= 5).any(axis=1)]
                    self._partner_first = None
                    role = "ally"
        if role:                 # an undecided picture needs its second look, also of a body that stands still
            self._answer = key, role
        return role

    # ---- which bar belongs to whom
    def slot(self, digests, widths, role, hp, level, now):
        """Index of the player's bar among our two, or None while nothing tells them apart."""
        # Whoever is recognized late may be the second to act.
        if role and self.order is None and self._turns_from is not None and now - self._turns_from < 6:
            self.order = role
        if digests[0] == digests[1]:
            return None
        fits = self._by_health(widths, hp, level, now)
        if fits is not None:
            pair = frozenset(digests)
            votes = self.votes.setdefault(pair, {name: set() for name in digests})
            votes[digests[fits]].add(hp)
            mine, other = len(votes[digests[fits]]), len(votes[digests[1 - fits]])
            # One number can be a late one. Only two different ones may outweigh the portraits.
            if mine >= 2 and mine > other:
                self.proved.add(pair)
            elif mine == other:
                self.proved.discard(pair)
            if mine >= other:
                return self._bind(digests, fits)
        known = [self.faces.get(name) for name in digests]
        if known.count("me") == 1:
            return known.index("me")
        if known.count("ally") == 1:
            return self._bind(digests, 1 - known.index("ally"))
        if self.order:
            # The bars stand in turn order, so our first turn of a fight belongs to the first one.
            return self._bind(digests, 0 if self.order == "me" else 1)
        return None

    def refute(self, digests, index):
        """The game refused the moves of the battler at this bar: it is the other one's turn, so the bars are swapped."""
        right = 1 - index
        self.votes[frozenset(digests)] = {digests[index]: set(), digests[right]: {"refused", "twice"}}
        self.proved.add(frozenset(digests))
        return self._bind(digests, right)

    def last_one(self, digest, hp, now):
        """Whose the only bar left is: "me", "ally" or None. The health number is always the player's."""
        view = digest, bool(hp)
        if self._alone is None or self._alone[0] != view:
            self._alone = view, now
        if hp is None or now - self._alone[1] < STEADY:
            return None                    # bars come up one after the other at the start of a fight
        return "me" if hp > 0 else "ally"

    def _by_health(self, widths, hp, level, now):
        """The one bar that fits the player's health number.

        A bar moves a moment before the number does. The picture must stay the same for a while before it counts.
        """
        if hp is None or level is None:
            return None
        view = tuple(widths), hp, level
        if self._seen and self._seen[0] != view[0]:
            self._old_number = self._seen[1]
        self._seen = view[0], hp
        if self._steady is None or self._steady[0] != view:
            self._steady = view, now
        if now - self._steady[1] < (LAGGING if hp == self._old_number else STEADY):
            return None
        if min(widths) >= 60 or hp == 2 * level + 10:
            self.full[level] = max(hp, self.full.get(level, 0))
        full = self.full.get(level)
        if not full:
            return None                    # the most this battler can have is not known yet
        expected = 60 if hp >= full else 60 * hp / full - 2.5       # the game draws a worn bar a little short
        off = [abs(width - expected) for width in widths]
        return off.index(min(off)) if min(off) <= 4 and max(off) - min(off) >= 4 else None

    def _bind(self, digests, index):
        self.faces[digests[index]] = "me"
        self.faces[digests[1 - index]] = "ally"
        return index
