# Beta 10 handoff evidence

## What the live development run established

The run resumed Pretty Birdy at 3/10, reached 10/10 and confirmed the turn-in in the journal. The elapsed 1 h 55 min 19 s includes repairs and reconnects. It starts mid-quest and is unsuitable for comparison with acceptance-to-turn-in times. The route continued through Blue Nest Pass to northern Karp Kove and then via Lapras to Coral Reef. Wave Rider advanced from 0/4 to 1/4 to 2/4 Remoraid before the run stopped.

These observations span multiple changes during development. The final Windows package was prepared offline. A continuous run from the dashboard, 4/4, turn-in, later story steps and coverage of all team combinations remain unverified.

## Combat evidence and remaining risks

| Measurement in one development segment | Result |
|---|---|
| Controlled turns | 25 |
| Median time to first command | 240 ms |
| First commands over 200 ms | 16 of 25 |
| Aimed actions | 39 |
| Damage or knockout evidence | 33 |
| Explicit misses | 3 |
| Unconfirmed | 3 |
| Returns to the field without fainting | 6 |

The 200 ms target remains open. The narrower final check took a median 63 ms across 122 samples. That excludes earlier frame acquisition and decisions. In a separate 28-frame replay, packed RGB processing reduced one scan's cumulative CPU time from 844 to 188 ms with matching output. Neither measurement guarantees live reaction time.

## Next checks for the maintainer

1. Compare the selected character and active journal before enabling a plan. Ordinary Quest sequence ends at Pretty Birdy. The separate Wave Rider plan can accept the Lapras quest. Stop with F8 if the area or counters disagree.
2. Verify a progression from 2/4 to 4/4 and require Wave Rider in the completed journal after speaking to Lapras. Check the first route from Karp Kove independently of a Coral Reef resume.
3. Inspect action gaps over 200 ms from the first actionable frame to dispatch. Separate capture, actor recognition, path choice, move selection and input dispatch from server waits, sleep, dodges or blocked terrain. Record skipped turns separately. Do not count PP spend alone as a hit.
4. Check both team roles with identical wild sprites and overhanging trees. Verify the current highlighted tile before each cast. Only equipped moves are available. The player still handles move replacement.

Keep accounts, saves, local logs, captures and game chat private. Report only the build revision, plan, scene, counts and timings needed to reproduce a failure.
