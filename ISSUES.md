# Reported issues

A fix needs verification and ten later [update logs](CHANGELOG.md) without a repeat report. The fix itself counts as zero. A repeat reopens the issue immediately and clears the previous verification.

| Issue | Status | Latest report | Latest fix | Updates without a repeat |
| --- | --- | --- | --- | ---: |
| Keep restart, sign out, realign and reconnect accessible throughout a session | Needs verification | 0.1.0-beta.7 | 0.1.0-beta.7 | 0/10 |
| Use the launcher buttons, text fields and game view from the dashboard | Watching | 0.1.0-beta.7 | 0.1.0-beta.7 | 0/10 |
| Prevent TabZ from interrupting input and focus in other applications | Needs verification | 0.1.0-beta.5 | 0.1.0-beta.5 | 2/10 |
| WebView2 reports breakpoint exception 0x80000003 and prompts for termination | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 3/10 |
| Identify controlled units and partners across switches in both modes | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 3/10 |
| Share source-backed move rules and persist observed indicators across users of each move | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 3/10 |
| Recognize and select opponents | Needs verification | 0.1.0-beta.4 | 0.1.0-beta.4 | 3/10 |
| Navigate around trees and other obstacles | Watching | 0.1.0-beta.2 | 0.1.0-beta.2 | 5/10 |
| Recognize and use the healer | Needs verification | 0.1.0-beta.1 | 0.1.0-beta.1 | 6/10 |
| Recover the map after a blank screen or failed handshake | Watching | 0.1.0-beta.7 | 0.1.0-beta.7 | 0/10 |
| Keep the game large and the activity panel small | Watching | 0.1.0-beta.1 | 0.1.0-beta.1 | 6/10 |
| Recover when turn processing stalls at zero | Needs verification | 0.1.0-beta.2 | 0.1.0-beta.2 | 5/10 |
| Play and train in a single window | Needs verification | 0.1.0-beta.3 | 0.1.0-beta.3 | 4/10 |

## Verification evidence

- **Use the launcher buttons, text fields and game view from the dashboard** — In an isolated desktop the real launcher accepted a saved account selection and a live sign-in reached the three character slots. The browser dashboard also restarted an empty launcher, accepted typing in both fields and opened and closed Training options.
- **Navigate around trees and other obstacles** — In Bug Bite Forest the live trainer localized the character behind a tree, rerouted a blocked step and continued. The game later showed Blue Nest Pass.
- **Recover the map after a blank screen or failed handshake** — The real BYOND startup browser rendered after removing incompatible job UI limits. A separate desktop fixture reproduced the competing BYOND hub and verified title, slot and map selection.
- **Keep the game large and the activity panel small** — The rendered WebView2 dashboard and cross-process test showed a 960 × 608 game area and a two-line activity panel.

See the [report history](issue-history.json) and [update procedure](DEVELOPMENT.md#reported-issues).
