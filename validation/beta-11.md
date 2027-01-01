# Beta 11 test report

Recorded frames and offline tests only. No live fight has used this version yet.

## Turns that still found no opponent

Counts are own-turn frames with a red gauge, from the December 20 run and this morning's Coral Reef fights. The December rows use every fifth frame.

| Sample | Frames | Opponents | Beta 10 found | Beta 11 found | Beta 10: no target | Beta 11: no target |
| --- | --- | --- | --- | --- | --- | --- |
| Blue Nest Pass, alone | 156 | 284 | 242 | 268 | 15 | 8 |
| Bug Bite Forest, alone | 25 | 46 | 44 | 44 | 2 | 2 |
| Coral Reef, alone | 22 | 35 | 17 | 35 | 9 | 0 |
| Coral Reef, with a partner | 53 | 53 | 24 | 53 | 29 | 0 |

Counts show how many opponents were found, never more than the red gauges. Most positions were not checked one by one by eye.

The remaining Pass and Forest cases have the opponent behind a tree. In each of the ten hidden cases checked, the new cover step was available in nine and chose a tile with open neighbors. Whether the opponent then came into view can only be seen live.

The new rule for unlisted species was also run by itself on frames where the older rules had already found every opponent. In the December sample it picked one wrong body in 156 Pass frames and none in the Forest.

## Known limits

- With a partner whose species has no color table, unlisted opponents are still skipped, so the partner cannot be attacked by mistake.
- A faded tree stump was accepted once during a turn banner. It was five tiles away.
- The partner PP correction is covered by unit tests built from logged values, not by a recorded fight.
- Rainbow Lodge, sunset light in Coral Reef and walks that do not move are unchanged.
