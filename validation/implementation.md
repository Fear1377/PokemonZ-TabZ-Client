# TabZ beta 4 validation notes

This Windows test build is under observation. The current game server, live multitasking and real partner switches have not been verified with this build.

## Background input

The active launcher is start-dashboard.cmd. Default training installs no low-level input hooks. A requested lock installs a filter for that device only while TabZ is active. The callback checks foreground ownership again and the control thread refreshes locks about every 32 ms. F8 is local to the foreground client. Background play requires a restored game window with a fresh image.

The trainer posts messages to the attached controls. It checks window ownership again before releases. If an unrelated application captures or confines the pointer, mouse actions wait. A lost dashboard stops the trainer. Automatic reconnect waits until the player returns to TabZ. No other process's priority or settings are changed.

The Windows tests use a private desktop and two native windows. The second window retains focus and receives no redirected messages during the keyboard and mouse sequence. Separate tests cover a captured pointer, a same-process unrelated window, a recycled handle, F8, device locks and an interrupted key hold. These tests cannot reproduce native game dialogs, GPU contention or third-party software.

## WebView2

The [sanitized timeline](webview-trials.json) records the isolated harness run. Ten cold starts passed. Injected renderer and browser failures recovered. Initialization error, initialization hang and failed recovery stopped safely. The intentional job timeout exited with 124. All 16 trials released their temporary profiles and left zero job processes. These controlled failures do not establish the cause of the reported breakpoint. Live diagnostic records stay in %LOCALAPPDATA%\\TabZ\\Diagnostics.

## Replay and decision evidence

| Evidence | Earlier behavior | Beta 4 behavior |
| --- | --- | --- |
| ui/turn.png | Own-turn indicator present | Wait on the first capture. Bind a solo actor on the second. |
| levels/fixtures/forest-sunset.png | Dusk opponents visible without the player's turn | Hold both captures. |
| Role changes after card selection | Role could be inferred separately from the selection | Revoke the selection before the aim click. |
| Unlabeled field sprite | Appearance could trigger an encounter | Require a unique hostile marker near the target and recheck before the click. |
| Shared move on a different unit | Evidence depended on the unit and slot | Reuse the move definition and keep readiness separate. |

The two stills exercise the real image reader with fresh timestamps. The dispatch test supplies controlled HUD values and a test input sink. Five generated indicator shapes had zero tile-set mismatches. The [generated decision tests](synthetic-control.json) use preclassified tracks. Each mode has 100 actionable decisions, 24 switches and 20 ambiguous cases. Timing covers policy work only. Reproduce with `python -B tools/check_control.py`. No independent live labels are available. The proposed field and battle coverage targets remain unmeasured.

Level training and assist use battle_any.py and the shared adaptive view. Quest encounters use campaign_battle.py. The legacy standalone guest loop is outside this validation. Field targeting can wait indefinitely for a reliable cue on builds without world labels. Full field camera calibration, unseen unit combinations, cooldown tick boundaries and true effect geometry still require labeled sequences. A highlighted tile alone cannot prove damage, range limits or wall behavior.

## Move evidence and recovery

See [source coverage](move-coverage.md) and [field references and disagreements](move-coverage.json). Local data accounts for 904 definitions, 822 workbook titles and 14 disputed fields. Only 23 concrete Skill bodies are present. Exact deployed rules, unavailable implementations and conditional overrides need matching source or live evidence.

Move observations stay in %LOCALAPPDATA%\\PokemonZFastRun\\knowledge\\moves.sqlite3. The observer owns writes. Set PZ_MOVE_OBSERVE=0 to disable observation while retaining scene confirmation, PZ_MOVE_WRITES=0 for read-only storage, and leave PZ_SHARED_ACTIONS=0 for shadow lookup. Opting into shared predictions only affects planning. Fresh control and legality checks remain mandatory.

Run the bundled Python with bot/levels/move_store.py and one of `inspect`, `export FILE`, `restore FILE`, `correct MOVE_ID`, `merge PROVISIONAL_ID MOVE_ID` or `rebuild`. Close the client before maintenance. Export before rollback and preserve newer observations separately. Restoring a backup preserves the prior database.

The package build extracts the exact ZIP and checks its runtime. It adds developer fixtures to the extracted tree and reruns the suite. The restart test saves 100 move records to a temporary profile, copies the store and index to a different installation, starts another process and checks every offset and the single migration. Other tests exercise interrupted writes, contention, corruption, partial masks and disk-full failures. No live profile is required.
