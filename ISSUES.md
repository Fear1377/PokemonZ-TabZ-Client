# Reported issues

A fix needs verification and ten later [update logs](CHANGELOG.md) without a repeat report. The fix itself counts as zero. A repeat reopens the issue immediately and clears the previous verification.

| Issue | Status | Latest report | Latest fix | Updates without a repeat |
| --- | --- | --- | --- | ---: |
| Recognize and select opponents | Needs verification | 0.1.0-beta.1 | 0.1.0-beta.1 | 2/10 |
| Navigate around trees and other obstacles | Watching | 0.1.0-beta.2 | 0.1.0-beta.2 | 1/10 |
| Recognize and use the healer | Needs verification | 0.1.0-beta.1 | 0.1.0-beta.1 | 2/10 |
| Recover the map after a blank screen or failed handshake | Needs verification | 0.1.0-beta.2 | 0.1.0-beta.2 | 1/10 |
| Keep the game large and the activity panel small | Watching | 0.1.0-beta.1 | 0.1.0-beta.1 | 2/10 |
| Recover when turn processing stalls at zero | Needs verification | 0.1.0-beta.2 | 0.1.0-beta.2 | 1/10 |
| Play and train in a single window | Needs verification | 0.1.0-beta.3 | 0.1.0-beta.3 | 0/10 |

## Verification evidence

- **Navigate around trees and other obstacles** — In Bug Bite Forest the live trainer localized the character behind a tree, rerouted a blocked step and continued. The game later showed Blue Nest Pass.
- **Keep the game large and the activity panel small** — The rendered WebView2 dashboard and cross-process test showed a 960 × 608 game area and a two-line activity panel.

See the [report history](issue-history.json) and [update procedure](DEVELOPMENT.md#reported-issues).
