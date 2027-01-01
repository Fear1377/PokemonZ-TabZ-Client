# TabZ beta 9 verification

The client is based on GitHub commit 7171e6e. The Windows launcher and embedded runtime were restored from a locally archived release after matching both hashes in release.py. Tests used a private Windows desktop, saved captures and synthetic input sinks. No live account was signed in.

## Town to Blue Nest Pass

The route test follows layer 1 of the compiled map and the saved atlas. The baseline is the source route without the recorded wall-contact penalties. A turn is a change of walking direction. Counts measure routing, not travel time. Live occupants, combat, latency and weather can change the result.

| Route | Tiles before and after | Turns before | Turns after | Repeated wall-contact tiles before | After |
| --- | ---: | ---: | ---: | ---: | ---: |
| Town spawn to (14, 174) | 214 | 35 | 20 | 9 | 0 |
| Return to the healer at (0, −1) | 215 | 35 | 22 | 11 | 0 |

The rainy Meadow capture matched (4, 64) at 0.770 after rain filtering, up from 0.593. The acceptance threshold remains 0.60. The previous run stopped near the Meadow and Forest boundary. Its logs also showed repeated attempts to move before the healer prompt cleared.

## Targeting and move use

- Tests cover friendly and wild Paras, a simulated opposing Rattata, Nincada in the second green slot, an obscured actor, a swapped character, and loss of a target after selecting a card. Ambiguous ownership blocks a cast.
- Archived forest frames previously logged as missing overlays produced 53 aimed views, six movement views and one unpainted view. These counts describe visible tiles. They give no live hit rate.
- The shared index contains 904 definitions. A card eligibility sweep with readable names and adequate PP added 127 guide-backed candidates in team mode. Availability still depends on current cards, PP, cooldowns, move shape, actor and visible tiles. Six self-support rules are handled separately. Unsupported effects and ambiguous attacks are held.
- Shared planning hints use independently bounded, confirmed observations by default. Set PZ_SHARED_ACTIONS=0 to disable the hints. They cannot authorize a click. The older beta 4 notes describe its earlier defaults.
- The story test uses a simulated journal and simulated objectives across all six supported stages. It covers stale checkpoints, missed acceptance, a delayed respawn prompt, and a resume at 3/10. No live quest completion is claimed.

## First live checks

Use a separate extracted folder. Run start-dashboard.cmd with the original trainer and Combat AI off. Confirm a single encounter first. The activity panel should identify equipped moves and distinguish a pending effect from a confirmed hit. For a quest, verify the counter matches the active journal. F8 stops the trainer. A full live run, all species combinations and automatic replacement of unequipped moves are outside this verification.
