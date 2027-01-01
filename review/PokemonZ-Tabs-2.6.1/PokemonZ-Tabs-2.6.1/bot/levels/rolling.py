"""Opponents that use Rollout: they roll through a whole line of the arena, again and again, and every hit is harder.

On 2026-12-31 at 04:43 Golem went from (9,3) to (7,11), then to (7,1), to (7,11) and to (7,1). Roselia stood in his column on
every turn and took 59, 83 and 315. He kept to it even when only Parasect was left, right beside him in the next column."""
import re

USED=re.compile(r"^\s*(?:wild|boss)\b.*\bused\s+(.+?)\s*!?\s*$",re.I)


class Line:
    """The line he will take next, seen from whoever's turn it is."""
    def __init__(self,foe,axis,ahead):
        self.foe,self.axis,self.ahead=foe,axis,ahead

    def exposed(self,tile):
        axes=(0,1) if self.axis is None else (1-self.axis,)
        return any(tile[k]==self.foe[k] for k in axes)


class Rolling:
    def __init__(self):
        self.active,self.place,self.axis,self.turn=False,None,None,None
        self.before=self.known=self.doubt=None           # where he was the turn before, the axis known then, and a tile that differs

    def observe(self,lines,turn,tile):
        """Once in a turn, when everybody stands still: where he is now. tile: his place in the arena, None when out of sight."""
        moves=[m[1] for line in lines if (m:=USED.search(line))]
        if moves:
            self.active=re.sub(r"[^a-z]","",moves[-1].lower())=="rollout"
        if not self.active:
            self.axis=None
        if tile is None:
            return
        tile=tuple(tile)
        if turn==self.turn:
            # The banner can cover him at the first look: at 11:49:37 he was read at (0,1) and stood at (0,7). Twice the same counts.
            if tile==self.place or tile!=self.doubt:
                self.doubt=None if tile==self.place else tile
                return
        else:
            self.before,self.known=self.place,self.axis
        self.doubt,self.axis=None,self.known if self.active else None
        if self.before and self.active:
            way=[abs(a-b) for a,b in zip(self.before,tile)]
            axis=way.index(max(way))
            if way[axis]>=4 and way[1-axis]<=3:        # he may take a few steps before he rolls
                self.axis=axis
        self.turn,self.place=turn,tile

    def line(self,here,size):
        """None while nobody rolls. He rolls on until the edge of the arena."""
        if not self.active or not self.place:
            return None
        ahead=list(self.place)
        if self.axis is not None:
            ahead[self.axis]=1 if self.place[self.axis]>size/2 else size-1
        rel=lambda place:(place[0]-here[0],place[1]-here[1])
        return Line(rel(self.place),self.axis,rel(ahead))
