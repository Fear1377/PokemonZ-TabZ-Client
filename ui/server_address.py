"""The game address the launcher falls back to when the public page lists no server.

The launcher remembers the last address of the public page, byond://BYOND.world.<number>. A server restart ends that
number. On 2026-12-30 the server was back, the page still listed none, and every login ended without a game window.
The server's own address stays valid, so it replaces a remembered number before the launcher starts.
"""
import json
import os
from pathlib import Path
import re
import socket
import time

SERVER=("207.180.218.157",55290)
DIRECT="byond://%s:%d"%SERVER


def answers(seconds=2):
    try:
        with socket.create_connection(SERVER,seconds):
            return True
    except OSError:
        return False


def folder(args=()):
    """The launcher's data folder: the one it is started with, or its usual one."""
    args=[str(a) for a in args]
    if "--data" in args[:-1]:
        return Path(args[args.index("--data")+1])
    return Path(os.environ["LOCALAPPDATA"])/"PokemonZTabs"


def prepare(args=()):
    """Replace a remembered world number while the launcher is closed. True when it was changed; never raises."""
    try:
        path=folder(args)/"settings.json"
        settings=json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}
        if not isinstance(settings,dict) or not re.fullmatch(r"(byond://BYOND\.world\.\d+)?",settings.get("LastPokemonZ") or "",re.I):
            return False
        # If the server has moved, or is down, the remembered number is the better guess.
        if not answers():
            return False
        settings["LastPokemonZ"]=DIRECT
        path.parent.mkdir(parents=True,exist_ok=True)
        fresh=path.with_name("settings.json.new")
        fresh.write_text(json.dumps(settings),encoding="utf-8")
        os.replace(fresh,path)
        # Without this line nobody could tell later whether a login went through the page or the direct address.
        with path.with_name("server-address.log").open("a",encoding="utf-8") as log:
            log.write(time.strftime("%Y-%m-%d %H:%M:%S")+" the remembered world number was replaced by the direct address\n")
        return True
    except (OSError,ValueError,KeyError,TypeError):
        return False
