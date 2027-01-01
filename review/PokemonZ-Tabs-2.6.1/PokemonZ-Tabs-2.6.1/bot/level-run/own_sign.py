"""The bubble of a lasting status (paralysis, poison, sleep) beside our own creature on the map.

It hangs at the same place on the screen whoever she is. On 2026-12-24 at 12:26:42 the one of a paralysis was taken for an
unknown creature one tile away, and she fled from it instead of picking crystals.
"""
import numpy as np

SHADES = ((203, 156, 131), (189, 130, 98))
BOX = np.s_[222:268, 486:534]


def shown(frame):
    def like(view, off):
        part = np.asarray(view.convert("RGB"))[BOX].astype(np.int16)
        return all((np.abs(part - shade).max(axis=2) <= off).sum() >= 50 for shade in SHADES)
    if like(frame, 5):
        return True
    from reef_light import bright
    return like(bright(frame), 12)                # in the evening and at night


def hide(body, frame):
    """Take the bubble out of a mask of everything that could be a creature."""
    if shown(frame):
        body[BOX] = False
