# Move evidence coverage

Ruleset [`dm-1049516a58cddde77b709180`](move-coverage.json) has 904 shared definitions. The local source snapshot has no verified match to the deployed game.

| Input | Rows | Range | Shape | Cooldown | Line of sight |
| --- | ---: | ---: | ---: | ---: | ---: |
| pz-move-catalog.json | 902 | 228 | 239 | 81 | 231 |
| pz-move-mechanics.json | 51 | 24 | 2 | 14 | 0 |
| targeted-move-hints.json | 330 | 0 | 0 | 0 | 0 |

The workbook has 822 rows and 822 distinct compact titles. There are 0 blanks, 0 duplicate keys and 0 unmatched titles. Priority and availability never define combat rules.

The index contains 0 compact and 0 exact alias collisions. 14 fields are disputed. Only 23 concrete Skill bodies appear in the supplied DM. The rest require source or live evidence.

## Secret Power

| Field | Value | State | Source |
| --- | --- | --- | --- |
| range | 1 | corroborated | Attacks.dm:86, pz-move-mechanics.json#secretpower.range |
| pp | 5 | corroborated | Attacks.dm:83, pz-move-mechanics.json#secretpower.source_pp |
| cooldown | 2 | corroborated | Attacks.dm:92, pz-move-mechanics.json#secretpower.cooldown |
| clock | — | unknown | No tick logic found |

The counter assignment follows the parent call and precedes the target and accuracy tests. The snapshot does not establish the tick boundary, the server's handling of a failed cast or target permissions.

## Remaining evidence

- Obtain matching server-side target validation and cooldown decrement logic or time-ordered cast and readiness receipts.
- Confirm area expansion and obstacle behavior in live selections. The dependency file includes a no-op AOE method, a stubbed SameTeam and a GetArea helper with line, square and wall checks.
- Resolve each disputed field independently using the exact references in the [audit](move-coverage.json). Conditional assignments, unresolved expressions and default values remain distinct.
- Rebuild with `python -B tools/build_move_index.py`. Use `--check` to compare all artifacts against the source.
