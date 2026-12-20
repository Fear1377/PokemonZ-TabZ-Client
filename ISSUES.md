# Reported issues

A fix needs verification and ten later [update logs](CHANGELOG.md) without a repeat report. The fix itself counts as zero. A repeat reopens the issue immediately and clears the previous verification.

| Issue | Status | Latest report | Latest fix | Updates without a repeat |
| --- | --- | --- | --- | ---: |
| Keep restart, sign out, realign and reconnect accessible throughout a session | Watching | 0.1.0-beta.7 | 0.1.0-beta.8 | 0/10 |
| Use the launcher buttons, text fields and game view from the dashboard | Watching | 0.1.0-beta.8 | 0.1.0-beta.8 | 0/10 |
| Prevent TabZ from interrupting input and focus in other applications | Needs verification | 0.1.0-beta.5 | 0.1.0-beta.5 | 3/10 |
| WebView2 reports breakpoint exception 0x80000003 and prompts for termination | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 4/10 |
| Identify controlled units and partners across switches in both modes | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 4/10 |
| Share source-backed move rules and persist observed indicators across users of each move | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 4/10 |
| Recognize and select opponents | Watching | 0.1.0-beta.4 | 0.1.0-beta.4 | 4/10 |
| Navigate around trees and other obstacles | Watching | 0.1.0-beta.2 | 0.1.0-beta.8 | 0/10 |
| Recognize and use the healer | Needs verification | 0.1.0-beta.1 | 0.1.0-beta.1 | 7/10 |
| Recover the map after a blank screen or failed handshake | Needs verification | 0.1.0-beta.8 | 0.1.0-beta.8 | 0/10 |
| Keep the game large and the activity panel small | Watching | 0.1.0-beta.1 | 0.1.0-beta.1 | 7/10 |
| Recover when turn processing stalls at zero | Needs verification | 0.1.0-beta.2 | 0.1.0-beta.2 | 6/10 |
| Play and train in a single window | Needs verification | 0.1.0-beta.3 | 0.1.0-beta.3 | 5/10 |

## Verification evidence

- **Keep restart, sign out, realign and reconnect accessible throughout a session** — Realign and sign-out worked in the sandbox. Native reconnect left a blank map, and signing out and back in restored play.
- **Use the launcher buttons, text fields and game view from the dashboard** — The live dashboard used a saved login, loaded a character, accepted arrow keys and button clicks, and started a recorded plan after the observer fix. The scoped news handler closed the live update log.
- **Recognize and select opponents** — A live Mellow Meadow battle recorded three targeted Leech Life attacks confirmed by PP spend, followed by a win for 33 XP.
- **Navigate around trees and other obstacles** — The live route crossed Bug Bite Forest into Blue Nest Pass and continued after a 351 XP victory. A later defeat interrupted the trip before the beach.
- **Keep the game large and the activity panel small** — The rendered WebView2 dashboard and cross-process test showed a 960 × 608 game area and a two-line activity panel.

See the [report history](issue-history.json) and [update procedure](DEVELOPMENT.md#reported-issues).
