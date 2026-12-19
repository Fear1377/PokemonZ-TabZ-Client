PokemonZ TabZ 2.6.1
==================

Windows launcher for Pokemon Z on BYOND, with a bundled local trainer.
Requires Windows 10 or 11 with .NET Framework 4.8, BYOND, and your own
BYOND account. The launcher is unsigned. The ZIP contains no account
details. The trainer needs no separate Python install or hosted AI.

1. Extract the entire ZIP. Keep the bot and world-routes folders next to PokemonZTabs.exe.
2. Open PokemonZTabs.exe and sign in. Click the game's title prompt or
   the launcher's Click To Start button. Pick Slot 1, Slot 2, or Slot 3.
3. Open Training options to choose a mode. You can save options before
   signing in. If you start training before character selection, training
   begins when the field loads.
4. Click the game pane during world training to pause AI and send that
   click to the game. Use Pause AI and Resume AI to keep the current
   plan and combat selections. Stop automation clears the active AI
   selections, keeping the game open. To log out, use Menu > Sign out.
5. Open Combat AI to enable your Pokémon's combat, the partner's turns,
   or both independently. The helper acts during recognized turns only and does not drive
   the overworld. Partner assist checks live party portraits and the
   owned partner move panel, then reads the moves in that panel. It can
   use different equipped slots and move closer when the target is out
   of range. It waits when a turn or target cannot be distinguished.

Training modes

- Train until level. Set a target from 1 to 100 and a training zone.
  Auto starts in Karp Kove and moves up through Mellow Meadow, Bug Bite
  Forest and Blue Nest Pass as the character levels. Pick a zone to stay
  there. The runner stops when the character reaches the target.
- Quest Progression. Pick the first and last quest of the surveyed
  chain: Little Rattie's Siblings, Harvest Moon Flowers, Snorlax Hungry!,
  Bug Problem, Buzz Buzz Good Night, Pretty Birdy. The runner does them
  in story order, skips any the journal shows as completed, and saves
  checkpoints. Resume with the same BYOND profile and character.
- Train on Pokemon. Choose Magikarp or Feebas in Karp Kove, or Rattata
  or Bidoof in Mellow Meadow. The Karp Kove preset stops at level 10.
  The Blue Nest Pass preset seeks three confirmed Pidgey wins and
  leaves quest progress alone. Mixed and incidental encounters may
  still need to be resolved.

Your last choice is remembered between launches.

When the trainer gets stuck (a blocked exit, a stalled fight, no target
found, a failed healing route) it resets itself: it walks to the Tiny
Pueblo healer, heals and carries on. A won fight refills its recovery
allowance. If it still cannot continue, it waits and restarts up to three
times (after 20 s, 1 min and 3 min) before pausing with progress saved.
It never restarts when it needs you, for example when a species run
starts outside its training area.

Level and species runs have a 12-hour limit per start. The trainer reads
the current move cards and ranks them using live results, the game's own
move code where available, and the game guide's power, accuracy, PP,
shape and range for every other move. Status moves are never spent as
attacks. It verifies highlighted targets before casting and refreshes
when your equipped moves change, including after a level-up. If the game
asks you to replace a move, choose that replacement in game. Selected
plans stay with their own tabs while the launcher is open. Only one level
or species trainer may run at a time. The server controls which game
sessions can connect. The bundled launcher mutes its game audio.

Zone atlas

Open Menu > Zone atlas or world-routes/zones.html. Built from the game map
and guide, it lists all 24 training zones with their level ranges, spawns,
rare Pokemon and bosses (the trainer avoids bosses), whether each is
reachable on foot from Tiny Pueblo, every quest giver and service NPC
(healers, teleporters, move tutors) with map tiles, and the warps.

World Routes

Open Menu > World Routes or open world-routes/index.html. The planner
works offline. Set a start layer and BYOND tile coordinates, then
choose a known quest step or search the map catalog. It plots cardinal
walking routes, avoids marked transition and hazard tiles, and can give
spawns and bosses a wider berth. The early quest runner also uses the
source hazard list when planning ordinary movement.
Harvest Moon Flowers uses map placements to guide searches and verifies
the flower on screen before attempting a pickup.

The map indexes placed quest givers, service NPCs, resources, bosses,
encounter sites, gates and transition markers. The supplied combat code
defines Spikes as a battle trap. Its positions arise during combat.
Shortest walking route is the default. Every adjacent walkable tile costs
one step, with no turn surcharge. You can enter a destination by exact
X/Y/layer or select a mapped location and use its walkable approach. The
quest itinerary optimizes over all of its selected checkpoints together.
The optional encounter preference can add steps. Route planning reads
the source map grid without game screenshots.

Use Export route macro to save every tile as JSON or an AutoHotkey v2
script with arrow keys or WASD. Use WASD only if configured in the game.
The generated script runs in a verified 960 x 608 Pokemon Z Dream Seeker
window when you confirm the listed starting tile and press F8. F9 or
leaving the game window stops movement. An optional calibrated end click
uses the client pixel you supply. Other interactions become checkpoints
with the mapped object coordinates and prefab when known. The example
route is in world-routes/examples. AutoHotkey is only required to run the
.ahk export. Verify your position before running an open-loop macro and
stop if a fight, door, or other live event changes your position.

The live quest runner uses the same shortest-step rule for overworld
travel. Live position checks still use the game capture. An image-free
closed-loop controller requires a server/client interface exposing the
current X/Y/Z and confirmed movement. The supplied map has transition
placements and names warps in pairs (for example ToMansion and
LeaveMansion). World Routes uses those pairs to route through walls and
between layers. The server decides the exact landing tile, so the route
lands beside the paired warp; check your position after each crossing.
Macro export is turned off for routes that use a warp.
Automation supports the six surveyed quests listed in the trainer.
Later quest objectives, portal destinations, unlock requirements and
scripted hazards require their server-side definitions. Unassigned map
areas may contain staging placements. Static routes should be compared
with the current in-game terrain and any applicable movement abilities.

Checkpoints and launcher logs are under %LOCALAPPDATA%\PokemonZFastRun.
BLUE-NEST-PASS.md covers the route from town to the Pretty Birdy area.
