"""Connection and turn safeguards for native 960x608 Dream Seeker frames."""
import time
import numpy as np

RETRY_SECONDS = 15
STALLED_SECONDS = 20


class GameUnavailable(RuntimeError):
    pass


def blank_board(pixels):
    # The disconnected client can retain the previous location, chat and NPC.
    samples = memoryview(pixels).cast("I")
    for y in range(60,355,28):
        row = samples[y*960+80:y*960+820:20]
        if sum(bool(p & 0xffffff) for p in row) >= 4:
            return False
    return True


def connection_issue(labels):
    lines = [t.casefold()[-1200:] for x,y,t in labels if x < 32 and y >= 445]
    if any("connection failed after handshake" in line for line in lines):
        return "BYOND connection failed after handshake."
    if any("reconnecting in" in line or "connection closed" in line or "connection lost" in line for line in lines):
        return "BYOND disconnected."
    return "Map is blank. Waiting for terrain before sending input."


def zero_panel(rgb):
    """The red 0 is drawn as two white strokes with a diagonal red hole.
    The last playable second can also be red. Require the zero itself.
    """
    if rgb.shape != (106,209,3):
        return False
    r,g,b = rgb[::3,::3].transpose(2,0,1)
    if ((r>225) & (g<82) & (b<62)).mean() < .47:
        return False
    white = rgb.min(axis=2) > 211
    # A thick stroke on each side at the centre, joined at top and bottom.
    bands = ((43,62,79,94),(43,62,123,136),(12,23,109,125),(91,101,87,103))
    return (all(white[y:Y,x:X].mean() > .68 for y,Y,x,X in bands)
            and white[46:61,103:112].mean() < .17)


def processing(frame):
    return frame.size == (960,608) and zero_panel(np.asarray(frame.crop((376,468,585,574)).convert('RGB')))


def fight_bytes(data):
    """Whether raw BGRA pixels of the game show two health bars or more, so an arena is open."""
    if len(data)!=960*608*4:
        return False
    a=np.frombuffer(data,np.uint8).reshape(608,960,4)[65:295,868:890,:3]
    lit=((a==(74,239,173)).all(2)|(a==(48,96,240)).all(2)).sum(1)>3
    return int(np.count_nonzero(lit&~np.r_[False,lit[:-1]]))>=2


def processing_bytes(pixels):
    return zero_panel(np.frombuffer(pixels,np.uint8).reshape(608,960,4)[468:574,376:585,2::-1])


class TurnWatch:
    def __init__(self, clock=time.monotonic):
        self.clock=clock
        self.since=None
        self.marker=None

    def update(self, zero, marker=None):
        now=self.clock()
        if not zero:
            self.since=self.marker=None
            return False
        if self.since is None or marker!=self.marker:
            self.since=now
            self.marker=marker
        return now-self.since >= STALLED_SECONDS
