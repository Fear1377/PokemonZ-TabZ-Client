"""Run by PokemonZ Tabs before a login: waits until the old client has finished its fight and left the game."""
import json, msvcrt, sys, time
from pathlib import Path
B = Path(__file__).resolve().parent
def supervisor():
    try:
        with open(B / "train.lock", "a+") as f:
            f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1); f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
        return False
    except OSError: return True
def busy():
    try: return supervisor() and not json.loads((B / "train-state.json").read_text(encoding="utf8"))["text"].startswith("Waiting")
    except (OSError, ValueError): return True
end = time.time() + 600
while busy() and time.time() < end:
    print("Waiting for the background training to finish its fight and free the character. This can take a few minutes.", flush=True); time.sleep(2)
