# Reported issues

A fix needs verification and ten later [update logs](CHANGELOG.md) without a repeat report. The fix itself counts as zero. A repeat reopens the issue immediately and clears the previous verification.

| Issue | Status | Latest report | Latest fix | Updates without a repeat |
| --- | --- | --- | --- | ---: |
| Keep restart, sign out, realign and reconnect accessible throughout a session | Watching | 0.1.0-beta.7 | 0.1.0-beta.8 | 4/10 |
| Use the launcher buttons, text fields and game view from the dashboard | Watching | 0.1.0-beta.8 | 0.1.0-beta.8 | 4/10 |
| Prevent TabZ from interrupting input and focus in other applications | Needs verification | 0.1.0-beta.5 | 0.1.0-beta.5 | 7/10 |
| WebView2 reports breakpoint exception 0x80000003 and prompts for termination | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 8/10 |
| Identify controlled units and partners across switches in both modes | Needs verification | 0.1.0-beta.11 | 0.1.0-beta.11 | 1/10 |
| Share source-backed move rules and persist observed indicators across users of each move | Open | 0.1.0-beta.10 | — | — |
| Resume the selected story quests and recover after encounters | Open | 0.1.0-beta.12 | — | — |
| Recognize and select opponents | Open | 0.1.0-beta.12 | — | — |
| Navigate around trees and other obstacles | Open | 0.1.0-beta.12 | — | — |
| Recognize and use the healer | Open | 0.1.0-beta.11 | — | — |
| Recover the map after a blank screen or failed handshake | Needs verification | 0.1.0-beta.8 | 0.1.0-beta.8 | 4/10 |
| Keep the game large and the activity panel small | Resolved | 0.1.0-beta.1 | 0.1.0-beta.1 | 10/10 |
| Recover when turn processing stalls at zero | Needs verification | 0.1.0-beta.2 | 0.1.0-beta.2 | 10/10 |
| Play and train in a single window | Needs verification | 0.1.0-beta.3 | 0.1.0-beta.3 | 9/10 |
| Limit avoidable gaps between ready actions to 200 ms and log delays and rejected inputs | Open | 0.1.0-beta.11 | — | — |

## Verification evidence

- **Keep restart, sign out, realign and reconnect accessible throughout a session** — Realign and sign-out worked in the sandbox. Native reconnect left a blank map, and signing out and back in restored play.
- **Use the launcher buttons, text fields and game view from the dashboard** — The live dashboard used a saved login, loaded a character, accepted arrow keys and button clicks, and started a recorded plan after the observer fix. The scoped news handler closed the live update log.
- **Keep the game large and the activity panel small** — The rendered WebView2 dashboard and cross-process test showed a 960 × 608 game area and a two-line activity panel.

See the [report history](issue-history.json) and [update procedure](DEVELOPMENT.md#reported-issues).
