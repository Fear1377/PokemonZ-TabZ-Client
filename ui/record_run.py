"""Optional recorder for game frames already displayed by the dashboard."""
import base64
from datetime import datetime
from pathlib import Path
import time

class Recording:
    def __init__(self, root):
        import cv2
        import numpy
        self.cv,self.np = cv2,numpy
        self.folder=Path(root)/"recordings"
        self.folder.mkdir(exist_ok=True)
        stamp=datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        self.path=self.folder/f"TabZ-{stamp}.mp4"
        self.video=cv2.VideoWriter(str(self.path),cv2.VideoWriter_fourcc(*'mp4v'),4,(960,608))
        if not self.video.isOpened():
            raise RuntimeError("Windows could not start the MP4 recorder.")
        self.start=time.monotonic()
        self.index=0
        self.events=self.path.with_suffix(".txt").open("w",encoding="utf-8")
        self.area=None
        self.last=None
        self.gap=False
        self.last_frame=self.start

    def event(self,message):
        self.events.write(f"{time.monotonic()-self.start:7.2f}s   {message}\n")
        self.events.flush()

    def add(self,data):
        if data.get("area")!=self.area:
            self.area=data.get("area")
            self.event(self.area or "Transition")
        now=time.monotonic()
        target=int(4*(now-self.start))
        if target<self.index:
            return
        raw=self.np.frombuffer(base64.b64decode(data["preview"]),dtype=self.np.uint8)
        game=self.cv.imdecode(raw,self.cv.IMREAD_COLOR)
        if game is None or game.shape[:2]!=(608,960):
            return
        # Chat and the text entry box are outside the play area.
        game[448:,:405]=(36,23,15)
        self.cv.putText(game,"TabZ   /   "+(self.area or "Game"),(18,498),self.cv.FONT_HERSHEY_SIMPLEX,
                        .68,(190,231,98),1,self.cv.LINE_AA)
        self.cv.putText(game,datetime.now().strftime("%H:%M:%S"),(18,536),self.cv.FONT_HERSHEY_SIMPLEX,
                        .64,(250,240,230),1,self.cv.LINE_AA)
        if now-self.last_frame>3:
            self.gap=True
            self.event(f"Missing frames for {now-self.last_frame:.1f}s. Recording resumed.")
            # Never stall the controls encoding a long frozen section.
            self.index=target
        self.last_frame=now
        while self.index<target and self.last is not None:
            self.video.write(self.last)
            self.index+=1
        self.video.write(game)
        self.index=target+1
        self.last=game

    def finish(self):
        self.video.release()
        if self.last is None or time.monotonic()-self.last_frame>3:
            self.gap=True
            self.event("Recording ended without a recent frame.")
        self.events.close()
        return not self.gap
