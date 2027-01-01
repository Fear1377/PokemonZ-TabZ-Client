"""What the client does while one of our turns goes by without an event.

On 2026-12-27 at 00:46:21, on a busy computer, 5.6 seconds passed between a walk and the next decision, and the log did not say
where. A second thread notes a few times a second which function the fight is in. It reads nothing else and never writes.
"""
import sys
import threading
import time
from collections import Counter
from pathlib import Path

HERE=str(Path(__file__).resolve().parent.parent)
LONG=1.5                   # seconds without an event worth a line in the log


class Gaps:
    def __init__(self,clock=time.monotonic,every=.2):
        self.clock,self.every=clock,every
        self.main=threading.get_ident()
        self.since,self.ours,self.seen,self.thread=clock(),False,Counter(),None

    def where(self):
        frame,names=sys._current_frames().get(self.main),[]
        while frame is not None and len(names)<4:
            file=frame.f_code.co_filename
            if file.startswith(HERE) and "Lib" not in file[len(HERE):]:
                names.append(f"{Path(file).name}:{frame.f_lineno} {frame.f_code.co_name}")
            frame=frame.f_back
        return " < ".join(names)

    def look(self):
        if self.ours and self.clock()-self.since>=.5:
            self.seen[self.where()]+=1

    def _run(self):
        while True:
            time.sleep(self.every)
            self.look()

    def turn(self,ours):
        """ours: one of our two can act now."""
        self.ours=ours
        if ours and self.thread is None:
            self.main=threading.get_ident()
            self.thread=threading.Thread(target=self._run,name="gap watch",daemon=True)
            self.thread.start()

    def event(self):
        """Called before every event of a fight. What went on since the last one, if that was long ago, or None."""
        now,seen=self.clock(),self.seen
        gap,ours,self.since,self.seen=now-self.since,self.ours,now,Counter()
        if ours and gap>=LONG and seen:
            return dict(seconds=round(gap,1),looks=sum(seen.values()),where=seen.most_common(6))
        return None


GAPS=Gaps()
