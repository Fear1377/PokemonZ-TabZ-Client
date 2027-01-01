"""Shared options for the TabZ launcher and level runner."""

# Runner exit codes, shared with tab_train.py's restart loop.
EXIT_DONE = 0          # target reached or the run finished
EXIT_PAUSED = 2        # stuck after recovery attempts: the supervisor may restart it
EXIT_OLD_CLIENT = 3    # an older client was replaced
EXIT_NEEDS_PLAYER = 4  # needs the player (wrong starting place, bad settings): do not restart

SPECIES_AREAS = {
    "magikarp": "kove",
    "feebas": "kove",
    "wild_rattata": "meadow",
    "bidoof": "meadow",
    "paras": "forest",
    "weedle": "forest",
    "nincada": "forest",
    "wurmple": "forest",
    "ledyba": "forest",
    "kricketot": "forest",
    "pidgey": "pass",
}
QUEST_MODES = ("campaign", "full-campaign", "pretty-birdy", "quests")
# Zones the level trainer can be pinned to. "auto" moves up with the character's level.
TRAINING_AREAS = ("auto", "kove", "meadow", "forest", "pass", "north-shore")
# The surveyed quest chain, in order. "quests" mode runs any contiguous part of it.
QUEST_STAGES = ("Little Rattie's Siblings", "Harvest Moon Flowers", "Snorlax Hungry!",
                "Bug Problem", "Buzz Buzz Good Night", "Pretty Birdy")
LEVEL_MODES = ("level", "kove-10", "species")
CAMPAIGN_MODES = (*QUEST_MODES, "pidgey")
ASSIST_OPTIONS=("player","partner","both")


def plan_arguments(mode, target_level=30, species=None, area="auto"):
    if mode not in (*CAMPAIGN_MODES, *LEVEL_MODES):
        raise ValueError("Unknown trainer mode.")
    if mode == "level":
        if type(target_level) is not int or not 1 <= target_level <= 100:
            raise ValueError("Choose a target level from 1 to 100.")
        if area not in TRAINING_AREAS:
            raise ValueError("Choose a supported training area.")
        arguments = ["--target", str(target_level), "--any"]
        return arguments if area == "auto" else arguments + ["--area", area]
    if mode == "species":
        if species not in SPECIES_AREAS:
            raise ValueError("Choose a supported target Pokémon.")
        return ["--target", "0", "--area", SPECIES_AREAS[species], "--species", species, "--any"]
    if mode == "kove-10":
        return ["--target", "10", "--area", "kove", "--any"]
    return None


def quest_range(first=None, last=None):
    """Validate a quest stage range (0-based, inclusive). Defaults to the whole chain."""
    first = 0 if first is None else first
    last = len(QUEST_STAGES) - 1 if last is None else last
    if type(first) is not int or type(last) is not int or not 0 <= first <= last < len(QUEST_STAGES):
        raise ValueError("Choose a first and last quest in story order.")
    return first, last
