"""Fail-safe verification for map/area transitions in the live game client."""

import time


class TransitionVerificationError(RuntimeError):
    """Raised when a new area or its landing position cannot be verified."""


class TransitionVerifier:
    """Require a stable new area and two nearby visual position matches.

    Callbacks keep the state machine independent of the game client, allowing its
    safety behavior to be unit-tested without launching BYOND.
    """

    def __init__(self, *, observe, locate, commit, emit=None, clock=None, sleep=None):
        self.observe = observe
        self.locate = locate
        self.commit = commit
        self.emit = emit or (lambda *args, **kwargs: None)
        self.clock = clock or time.monotonic
        self.sleep = sleep or time.sleep

    @staticmethod
    def _near(a, b):
        return abs(a[0] - b[0]) + abs(a[1] - b[1]) <= 1

    def verify(self, previous_area, *, expected_area=None, timeout=8, stable_frames=2):
        deadline = self.clock() + max(0, timeout)
        candidate_area = None
        stable_count = 0
        previous_match = None
        while self.clock() < deadline:
            frame, area = self.observe()
            if not area or area == previous_area:
                candidate_area = None
                stable_count = 0
                previous_match = None
            elif expected_area and area != expected_area:
                candidate_area = area
                stable_count = 0
                previous_match = None
            else:
                if area != candidate_area:
                    candidate_area = area
                    stable_count = 1
                    previous_match = None
                else:
                    stable_count += 1
                if stable_count >= stable_frames:
                    match = self.locate(frame, area)
                    if match is not None:
                        score, tile = match
                        if previous_match is not None and self._near(previous_match[1], tile):
                            self.commit(frame, tile)
                            self.emit("area transition verified", from_area=previous_area,
                                      area=area, tile=tile, score=round(score, 3))
                            return {"area": area, "tile": tile, "score": score}
                        previous_match = (score, tile)
                    else:
                        previous_match = None
            self.sleep(.09)
        raise TransitionVerificationError(
            "The new area or landing position did not produce two consistent visual matches."
        )
