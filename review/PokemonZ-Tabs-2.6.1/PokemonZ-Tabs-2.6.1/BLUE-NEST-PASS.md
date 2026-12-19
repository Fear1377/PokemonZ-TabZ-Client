# Blue Nest Pass, Pidgeys and combat notes

Written 2026-12-06, 9:40 PM CST, when the player stopped the bots.

**State when stopped**
- Roselia reached **level 30** in a fight won at 9:36 PM.
- She was inside Blue Nest Pass at about (-8,198).
- Stopped: questloop, keep, frontier, goroute, battle_any, tab_train and guardwatch. The flags `stop-keep`, `stop-frontier` and `stop-level-tab` are set in `work/level-run`. Delete them before restarting.
- Still open: the game and the PokemonZ Tabs app on the hidden desktop "PZTabsPlay", plus the attach hosts.

Tiles are (r,u) on the atlas map. Up on the map is up-right on screen, and Right is down-right. The healer is (0,0).

---

## 1. Path from town to Blue Nest Pass

### Saved route `healer-to-beedrill` (routes.json, 220 tiles)
These are the turning points from the Tiny Pueblo healer to the Beedrill clearing:

(0,0) → (1,0) → (1,7) → (7,7) → (7,22) → (5,22) → (5,40) → (3,40) → (3,42) → (5,42) → (5,44) → (6,44) → (6,54) → (7,54) → (7,58) → (8,58) → (8,64) → (10,64) → (10,65) → (13,65) → (13,74) → (12,74) → (12,76) → (8,76) → (8,95) → (9,95) → (9,96) → (10,96) → (10,97) → (12,97) → (12,98) → (19,98) → (19,100) → (23,100) → (23,104) → (24,104) → (24,109) → (23,109) → (23,113) → (24,113) → (24,128) → (29,128) → (29,136) → (27,136) → (27,144) → (25,144) → (25,145) → (16,145) → (16,156) → (15,156)

- Areas along the way: Tiny Pueblo (u up to about 14), then Mellow Meadow, then Bug Bite Forest. The corridor runs at r 29–30, then along row u 145, then north to the Beedrill clearing at (15,156).
- **From the clearing into the Pass:** the entrance is at **(14,170)**. It is the light-grass gap at the east edge of the dark trees (from the player's picture). Go Up (screen up-right) into the light-green trees. The first Pass tile seen was (14,171). Other confirmed Pass tiles: (13,181), (12,185), (15,173), (14,187), (16,211), (-2,205), (-11,202), (-16,215).

### Travel times measured today
- Healer to (15,156) on the saved route: **about 50 minutes** (2,975 s at 8:42 PM, 16 min from mid-Meadow at 1:34 PM). Almost all of that time is fights. In the forest there is one every 1–2 minutes, and she wins nearly all of them at full health.
- The general path-finder (`s.go`) without the saved route: over an hour and often fails to arrive ("straight to (14,170) False in 950–1,100 s"). **Use the saved route.**
- The worst run: an overnight trip took over 37 minutes and still wasn't there, because of a 14-minute fight on the old fight code.

### Hazards on the way
- **Vespiquen** (boss, 4 fights, 4 losses) wanders near the route: (26,131), (27,135), (28,132), (16,159), (15,162), and around (17,106) and (8,110). The route code says "keeping away" when it sees it.
- The "blocked at … going round" detour sometimes triggers near (28,136) and (1,0).
- She often "loses track" after 5-tile runs in the Pass (the forest picture there looks alike). Relocating by probing recovers it.

---

## 2. Pidgeys and the "Pretty Birdy" quest

- The quest comes from **Mayor Lickitung** at (3,3) in Tiny Pueblo: beat 10 Pidgeys. It was given after the Beedrill (the "Buzz Buzz Good Night" boss at (14,156)) was handed in on 2026-12-04.
- Pidgeys live in **Blue Nest Pass**, not the forest. the player's screenshot confirmed this; Hoothoot, Murkrow and Venomoth were seen there too.
- Pidgey seen or fought at: (13,185), (12,185), (1,187), (10,180), (15,173), (14,187), (16,211), (24,205).
- Fight record against Pidgeys: 50 fights, 46 won (fights that included a Pidgey).
- The last count I had was **8 of 10**. I haven't confirmed the current count from the quest screen, so check it in the game.
- Other Blue Nest Pass Pokemon and records: Butterfree 29 fights (25 won), Hoothoot 26 (26), Starly 16 (16), Chatot 11 (10), plus Wurmple, Weedle and Kricketot near the entrance.

**Danger zone:** the west part of the Pass, around (-7..-16, 198..216). Two of today's losses were there (2:16 AM and 5:22 PM), and a 4:55 AM fight there ended at 18% health. These are groups of 3–4 flying Pokemon. They resist Grass and dodge a lot, so Mega Drain heals less and fights run to 15+ turns.

---

## 3. What combat taught us today

Fights in route.log: 426 won, 7 lost. Today's losses were at 12:24, 1:01, 2:17, 3:31 AM and 2:57, 5:22 PM. A 62-fight streak with no losses ran between 3:50 and 5:44 AM.

| Problem seen | Cause | Change |
|---|---|---|
| Walked into the next fight at 20% health and fainted | No health check between fights | Under 40% after a fight she stops exploring and heals (`WEAK=.4` in trek.py). On a route, under 35% returns "heal" (`LOW=.35`). |
| Halved damage and healing | Only one Mega Drain per turn | She keeps attacking while PP ≥ 3, so two Mega Drains a turn |
| Growth used while dying | No health gate | Growth only at the start of a fight (health ≥ 50%), or every 5 turns past turn 10 (health ≥ 60%) |
| Stepping out from behind a tree ended her turn | The step counted as her action | The step no longer ends the turn |
| Sentret's head over a tree was missed | Slivers under 10 px were ignored | rare_look accepts slivers down to 7 px. If fewer foes are seen than red gauges, rare_look's finds are added. |
| Rain broke targeting | Tint and streaks confused the arena reader | Rain tint fitted, forest colours added, rain streaks filtered (`lighting.derain`) |
| Turn wasted after a failed click on a hidden foe | The failed click reset the turn and looped | The tile is marked bad, and the **probe** clicks Mega Drain on nearby tiles until a red gauge drops ("probe hit") |
| Our own Pokemon looked like foes | Same look as wild ones | **Own-tile tracking:** each of our Pokemon's tile is logged on its turn and foes on those tiles are ignored (`own-tiles.json`) |
| Foes lost behind trees | No memory of where they were | **Foe tracker (the player's idea):** every foe's starting tile is logged and followed as it moves ("foe first seen / moved / gone"). A hidden foe is attacked at its last known tile. |
| Nobody in sight, she wandered | Walked toward the arena centre | **Far corner (the player's idea):** she walks to the arena corner furthest from her and lets them come. The corner is chosen once per fight; at first it flipped every turn. |
| 5:22 PM loss: last foe at a 1-px health sliver for 5 turns | A sliver can't be seen to drop, so each hit counted as a miss and that tile was skipped for 2 turns | A "sliver left" foe is struck again every turn (backup `battle_any.py.bak-sliver`). Not yet seen in a fight. |
| 2:57 PM loss | **My mistake:** two copies of the loop ran at once and their clicks clashed ("Pointer hotspot no longer matches") | questloop.sh waits until no other loop is running |

Still open: flying groups in the west Pass take 15+ turns and wear her down. A move flying types don't resist, or simply avoiding the west Pass until the Pidgey count is done, would help.

---

## 4. Changes to the standalone setup (PokemonZ Tabs + trainer)

**Running it**
- The game runs on the **hidden desktop "PZTabsPlay"** so it never touches the player's mouse or front window.
  - Start: `start-hidden.sh` → `run-hidden.cmd` → `tabs_host.py --exe`, which starts the app.
  - First delete stale `tabs-host-<num>.json` files, because the newest one is picked.
  - Run `tabs_join.py` with `PZ_TABS_INFO` unset.
- My own attach host: `PZ_HIDDEN=1 tabs_host.py --attach <ids>` → `tabs-host-mine.json`. The new `on_hidden_desk()` puts its threads on the hidden desktop; without it the host exits at once.
- `PZ_HIDDEN=1` is needed by win.py and clipguard (otherwise WinError 87).
- One duplicate app ("PokemonZ Tabs is already open") sits harmlessly on the hidden desktop.

**Mouse guard (`tabs_host.watched`)**
- It used to make a full stop on any free mouse. Now:
  - a 3-second pause, then carry on if the player's game holds the mouse again;
  - a full stop only when a Pokemon Z, BYOND or Tabs window is in front, or after 3 trips in 10 minutes;
  - with the player's own window in front, it logs "not caused by Pokemon Z" and carries on.
- `guardwatch.py` stops everything if a game window ever appears on the real screen. Log: `guard.log`, trips in `mouse-trips.log`.

**Loop control**
- `questloop.sh` repeats until `stop-keep` or `mouse-trouble` exists: `goroute.py healer-to-beedrill` (heal, then the saved route), then `PZ_BEYOND=14,170 frontier.py 240` (explore past the Pass entrance for 4 hours).
- Without it the loop ended at 5:44 AM. The app's trainer then took over and spent hours at Karp Kove.
- frontier.py uses the saved route when far from the Pass. If it finds no edge past the entrance, it relocates and retries 3 times instead of walking home.
- `tab_train.py` gives way (kills level.py) while `quest-mode` is fresh.

**Routes (`routes.py`)**
- A progress index with a forward window, and straight steps to nearby tiles. Runs are capped at 3 tiles.
- After 3 non-moving steps it detours.

**Disk:** pictures are capped (newest kept, oldest deleted). Facts go in .md and knowledge.json instead of images.

**Backups of every changed file** sit next to it:
- `battle_any.py.bak-owntiles / .bak-heal / .bak-probe / .bak-track / .bak-sliver`
- `routes.py.bak-walk`, `trek.py.bak-weak`, `lighting.py.bak-rain`, `rare_look.py.bak-flat`
- `tabs_host.py.bak-guard / .bak-hiddenguard`, `tab_train.py.bak-yield`, `frontier.py.bak-town`


---

## Added from the second run (the separate run that reached Pidgey 0/10 at level 20)

**Route, as seen in that run**
- The full town-to-Pass route is about 230–240 steps, entering at about (15,174). That matches (14,170).
- Don't go north along the far-west forest strip (6,114)–(6,118). It is a dead end. Cross east through the middle: (10,97) → (17,98) → (23,100) → (24,107) → (24,113). Then go up the east lane: (24,121) → (25,128) → (29,132) → (29,140) → (26,145). Turn west along row 145: (17,145) → (16,146) → (16,150) → (16,155). The saved route `healer-to-beedrill` already follows this line.
- From (16,155) to the Pass: (17,158) → (19,164) → (15,168) → (15,174), or (19,160) → (17,166) → (15,172).
- Places where a level-20 Roselia fainted: (8,68), (13,75), (8,93), (14,98), (10,101). Fights also often started at (9,100), (11,98), (12,98), (12,100) and (6,94).
  - Going about 2 tiles around these spots keeps a path open; a 3-tile berth cuts the route off.
  - At level 30 she won almost every fight along there, so the route doesn't avoid them. Give them a wide berth with a weaker Pokemon.
- More Pidgey spots: (15,159), (15,160), (15,168), (14,169), (15,173–175), (12,177), (3,183), (15,183), (5,191), (7,190), (9,190), (10,190), (7,192).

**Combat**
- Absorb and Mega Drain cost 3 PP; Growth costs 4. With 6 PP, Growth leaves too little for an attack, so the bot only uses it when nobody is in reach.
- The game names the boss "Boss Beedrill", not "Wild Beedrill". Both names are counted.
- Health bars are not in a fixed order. With a partner, the first green bar may be the partner's. The bot reads her own health from the game's display and only uses a green bar when it is the only one.
- A slow action, such as a walk or a probe taking more than 3 seconds, no longer counts as the start of a new turn. Before this fix it could wipe what the bot remembered about the turn.
- The real cost on the way is the constant random fights in the forest, not slow fighting.

**Quest loop**
- `pidgey.py` runs Pretty Birdy. It keeps the quest start time in `pidgey-state.json`, so a restart keeps the same clock. It reads the Pidgey count from the quest window and hands the quest in at 10/10.
- After Budew evolved, the saved-character picker from that run failed, because it compared pictures of the old portrait. This package doesn't pick the character: you pick it yourself in the launcher's tab, and training starts after that.
