"""Attach one headless control host and start the requested mode."""
import argparse
import json
import msvcrt
import os
from pathlib import Path
import re
import subprocess
import sys
import time

from training_options import (ASSIST_OPTIONS, CAMPAIGN_MODES, EXIT_NEEDS_PLAYER, EXIT_PAUSED, LEVEL_MODES,
                              QUEST_STAGES, SPECIES_AREAS, TRAINING_AREAS, plan_arguments, quest_range)

B=Path(__file__).resolve().parent
NOWIN=0x08000000
# A paused run is restarted this many times, waiting longer each time.
RESTART_PAUSES=(20,60,180)
# A runner that fails this quickly has a setup problem; restarting will not help.
QUICK_FAILURE_SECONDS=45
TOTAL_HOURS=12


def supervise(start, describe, *, alive=lambda: True, clock=time.monotonic, sleep=time.sleep,
              pauses=RESTART_PAUSES, quick=QUICK_FAILURE_SECONDS, hours=TOTAL_HOURS):
    """Run start() and restart it after a recoverable pause.

    start() returns an exit code. 0 is done. EXIT_NEEDS_PLAYER and quick failures are
    returned at once. Other codes are retried after each pause in `pauses`."""
    deadline=clock()+hours*3600
    attempt=0
    while True:
        began=clock()
        code=start()
        if code==0 or code==EXIT_NEEDS_PLAYER or code is None:
            return code or 0
        if clock()-began<quick:
            print(f"{describe} stopped right away (code {code}). See launcher.log.",flush=True)
            return code
        if attempt>=len(pauses) or clock()+pauses[attempt]>=deadline or not alive():
            print(f"{describe} paused after {attempt} restarts. Progress is saved; start it again to resume.",flush=True)
            return code
        wait=pauses[attempt]
        attempt+=1
        print(f"{describe} got stuck. Restarting in {wait} s (restart {attempt} of {len(pauses)}).",flush=True)
        sleep(wait)
        if not alive():
            return code


def parse_options(argv, settings):
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("form")
    parser.add_argument("game")
    parser.add_argument("profile",nargs="?")
    parser.add_argument("--mode",choices=(*CAMPAIGN_MODES,*LEVEL_MODES,"assist"))
    parser.add_argument("--target-level",type=int)
    parser.add_argument("--species",choices=tuple(SPECIES_AREAS))
    parser.add_argument("--assist-roles",choices=ASSIST_OPTIONS)
    parser.add_argument("--area",choices=TRAINING_AREAS)
    parser.add_argument("--one-fight", action="store_true")
    parser.add_argument("--quest-from",type=int,choices=range(len(QUEST_STAGES)))
    parser.add_argument("--quest-to",type=int,choices=range(len(QUEST_STAGES)))
    parser.add_argument("--continue-story",action="store_true",
                        help="Inspect the next story quest after completing Pretty Birdy.")
    parser.add_argument("--survey-from",choices=("Snorlax","Lapras","Wailmer"))
    options=parser.parse_args(argv)
    if options.survey_from and not options.continue_story:
        parser.error("--survey-from requires --continue-story")
    form,game=options.form,options.game
    if not (form.isdecimal() and game.isdecimal()):
        raise ValueError("Expected two launcher window handles")
    profile=options.profile or "window-"+game
    if not re.fullmatch(r"[a-f0-9]{64}|window-[0-9]+",profile):
        raise ValueError("Invalid launcher profile")
    mode=options.mode or settings.get("mode","campaign")
    target=options.target_level if options.target_level is not None else settings.get("targetLevel",30)
    species=options.species or settings.get("species")
    area=options.area or settings.get("area","auto")
    if options.continue_story and mode!="quests":
        parser.error("--continue-story requires Quest sequence ending at Pretty Birdy")
    if options.one_fight:
        if mode != "level":
            parser.error("One battle requires level mode")
        return form,game,profile,mode,["--target","0","--area",area,"--any","--fights","1"]
    if mode=="assist":
        if not options.assist_roles:
            parser.error("Combat assist requires a selected turn owner.")
        return form,game,profile,mode,["--assist-roles",options.assist_roles]
    if mode=="quests":
        first,last=quest_range(options.quest_from,options.quest_to)
        args=["--quest-from",str(first),"--quest-to",str(last)]
        if options.continue_story:
            if last!=len(QUEST_STAGES)-1 or QUEST_STAGES[last]!="Pretty Birdy":
                parser.error("--continue-story requires Quest sequence ending at Pretty Birdy")
            args.append("--continue-story")
            if options.survey_from:
                args.extend(["--survey-from",options.survey_from])
        return form,game,profile,mode,args
    return form,game,profile,mode,plan_arguments(mode,target,species,area)


def main():
    if os.environ.get("PZ_DASH_STOP"):
        # The dashboard places us in its cleanup job before permitting children.
        if sys.stdin.buffer.read(1)!=b"G":
            return EXIT_NEEDS_PLAYER
    settings=json.loads((B/"bot-settings.json").read_text(encoding="utf8"))
    form,game,profile,mode,training=parse_options(sys.argv[1:],settings)
    store=Path(os.environ["LOCALAPPDATA"])/"PokemonZFastRun"
    directory=store/profile
    directory.mkdir(parents=True,exist_ok=True)
    with (directory/"runner.lock").open("a+b") as mutex:
        mutex.seek(0)
        try:
            msvcrt.locking(mutex.fileno(),msvcrt.LK_NBLCK,1)
        except OSError:
            print("A runner is already using this profile.",flush=True)
            return 2
        if training is not None and mode not in ("assist","quests"):
            with (store/"legacy-level.lock").open("a+b") as shared:
                shared.seek(0)
                try:
                    msvcrt.locking(shared.fileno(),msvcrt.LK_NBLCK,1)
                except OSError:
                    print("Another level trainer is already running.",flush=True)
                    return 2
                return attach(form,game,mode,directory,training)
        return attach(form,game,mode,directory,training)


def attach(form,game,mode,directory,training):
    info=directory/"host.json"
    info.unlink(missing_ok=True)
    os.environ.update(PZ_TABS_INFO=str(info),PZ_MOVE_GAME=str(game),PZ_CLIENT="tabs",PYTHONDONTWRITEBYTECODE="1",
                      PYTHONNOUSERSITE="1",PZ_RUN_DIRECTORY=str(directory))
    os.chdir(B)
    with (directory/"launcher.log").open("ab") as log:
        started=time.monotonic()
        host=subprocess.Popen([sys.executable,"-s","-B","-u",str(B/"tabs_host.py"),"--attach",form,game],
                              stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=NOWIN)
        try:
            # Cold Windows imports and file scanning can exceed five seconds.
            # The host publishes its ready file atomically after opening the pipe.
            while time.monotonic()-started<25:
                if info.exists() and info.stat().st_size:
                    print(f"Attached game transport in {time.monotonic()-started:.2f}s.",flush=True)
                    break
                if host.poll() is not None:
                    print("The game transport stopped. See launcher.log.",flush=True)
                    return 2
                time.sleep(.04)
            else:
                print(f"The game transport did not become ready after {time.monotonic()-started:.2f}s. See launcher.log.",flush=True)
                return 2
            stop_path=os.environ.get("PZ_DASH_STOP")
            def host_alive():
                return host.poll() is None and not (stop_path and Path(stop_path).exists())
            if training is not None and mode!="quests":
                entry=B.parent/"levels/battle_any.py" if mode=="assist" else B/"level.py"
                labels={"assist":"Combat assist is watching selected turns.","species":"Species training started."}

                if "--area" in training and "north-shore" in training:
                    labels["level"]="Walking to the north shore through Blue Nest Pass."

                def run_once():
                    runner=subprocess.Popen([sys.executable,"-s","-B","-u",str(entry),*training],
                                            stdin=subprocess.DEVNULL,stdout=log,stderr=log,creationflags=NOWIN)
                    try:
                        print(labels.get(mode,"Level training started."),flush=True)
                        while runner.poll() is None and host_alive():
                            time.sleep(.35)
                        if stop_path and Path(stop_path).exists():
                            print("Manual control restored.",flush=True)
                            return 0
                        if not host_alive():
                            print("The game transport stopped. See launcher.log.",flush=True)
                            return EXIT_NEEDS_PLAYER
                        if runner.returncode==0:
                            print("Training finished.",flush=True)
                        return runner.returncode if runner.returncode is not None else EXIT_PAUSED
                    finally:
                        if runner.poll() is None:
                            runner.terminate()
                            runner.wait()
                if mode=="assist" or "--fights" in training:
                    return run_once()
                return supervise(run_once,"Training",alive=host_alive)
            import campaign
            sys.argv=[str(B/"campaign.py"),"--mode",mode,"--directory",str(directory),*(training or ())]
            return supervise(campaign.main,"The quest runner",alive=host_alive)
        finally:
            if host.poll() is None:
                host.terminate()
                host.wait()
            info.unlink(missing_ok=True)


if __name__=="__main__":
    raise SystemExit(main())
