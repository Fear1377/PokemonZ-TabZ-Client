"""Reject a disconnected Dream Seeker map even when its HUD is still painted."""


class GameUnavailable(RuntimeError):
    pass

def blank_board(pixels):
    # Sample only terrain. The disconnected client retains the clock, chat,
    # map name, portrait and sometimes its previous NPC dialog.
    samples = memoryview(pixels).cast("I")
    for y in range(60,355,28):
        row = samples[y*960+80:y*960+820:20]
        if sum(bool(p & 0xffffff) for p in row) >= 4:
            return False
    return True

def connection_issue(labels):
    lines = [t.casefold() for x,y,t in labels if x < 32 and y >= 445]
    if any("connection failed after handshake" in line for line in lines):
        return "BYOND connection failed after handshake. Waiting for the game to reconnect."
    if any("reconnecting in" in line or "connection closed" in line or "connection lost" in line for line in lines):
        return "BYOND disconnected. Waiting for the game to reconnect."
    return "Map is blank. Waiting for terrain before sending input."
