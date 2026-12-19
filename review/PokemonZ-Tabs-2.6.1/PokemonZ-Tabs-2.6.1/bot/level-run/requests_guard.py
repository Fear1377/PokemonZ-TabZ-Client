"""Other players' requests (trade, duel, party ...): always press No, and decide what to answer in chat.

First request of a player: "No thank you". Again within an hour: a message asking them to stop, at most once every ten minutes.
Only the TRADE text has been seen in the game so far; the other wordings are guesses and are logged when they match.
Answers go to a queue: how this game sends chat is not confirmed yet, so nothing is typed anywhere (see waiting())."""
import json, os, re, time
from pathlib import Path
F = Path(__file__).resolve().parent / "player-requests.json"
AGAIN, QUIET = 3600, 600
ASK = re.compile(r"^\s*(?P<who>[^:\r\n]{1,40}?) (?:is asking to|wants to|would like to|has asked to|is challenging you|has challenged you|challenges you|has invited you|is inviting you|invites you)\b(?P<what>.*)", re.I | re.S)
NO = ("No", "Decline", "Cancel")


def parse(text, buttons):
    """(player, what they want) when this is a request from a player that can be refused, else None."""
    if not text or " says:" in text: return None
    no = next((b for b in buttons if b in NO), None); m = ASK.match(text)
    if not m or not no or len(buttons) < 2 or not re.search(r"\byou\b", text, re.I): return None
    w = re.search(r"trade|duel|battle|fight|party|team|shop|guild|clan", text[len(m["who"]):], re.I)
    return m["who"].strip(), (w.group(0).lower() if w else "request"), no


def dialog(labels):
    btn = [s.strip() for x, y, s in labels if 240 <= x < 430 and 340 <= y <= 446 and s.strip()]
    txt = [s for x, y, s in labels if x < 40 and 370 <= y <= 384]
    return (txt[0].strip() if txt else None), btn


def load():
    try: return json.loads(F.read_text(encoding="utf-8"))
    except (OSError, ValueError): return dict(players={}, queue=[], log=[])


def save(d):
    a = F.with_suffix(".j~"); a.write_text(json.dumps(d, indent=1), encoding="utf-8")
    for _ in range(20):
        try: os.replace(a, F); return
        except PermissionError: time.sleep(.05)


def answer(who, what, now=None):
    """Note the request and return the chat message for it, or None when that player was answered only just now."""
    now = now or time.time(); d = load(); p = d["players"].setdefault(who, dict(asked=[], stop=0))
    again = any(now - t < AGAIN for t in p["asked"]); p["asked"] = (p["asked"] + [now])[-20:]
    if not again: msg = "No thank you"
    elif now - p["stop"] >= QUIET: msg = f"{who}, please stop sending me requests."; p["stop"] = now
    else: msg = None
    if msg: d["queue"] = (d["queue"] + [dict(at=now, to=who, text=msg)])[-20:]
    d["log"] = (d["log"] + [dict(at=time.strftime("%m-%d %H:%M:%S", time.localtime(now)), who=who, what=what, answer=msg)])[-200:]
    save(d); return msg


def waiting(now=None):
    """Answers not sent yet. Older than two minutes they would only confuse, so those are left out."""
    now = now or time.time(); return [q for q in load()["queue"] if now - q["at"] < 120]


def refuse(call, labels=None, wait=.4):
    """Press No on every player request on the screen. True when there was one."""
    done = False
    for _ in range(3):
        l = labels if labels is not None else call("labels"); labels = None; r = parse(*dialog(l))
        if not r: break
        if not call("press_dialog", r[2]): break
        time.sleep(wait)
        if parse(*dialog(call("labels"))) != r: done = True; answer(r[0], r[1])   # only when it really closed
    return done
