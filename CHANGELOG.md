# Release notes

## 0.1.0-beta.2

- Bug Bite Forest navigation now checks nearby tree positions against the world map, confirms single steps and reroutes around blocked paths.
- The trainer holds input at a red zero. A blank map gets 15 seconds for BYOND to recover. An unchanged zero with no battle progress gets 20 seconds.
- The dashboard shows a countdown and a Reconnect button. An interrupted training run can request one reconnect to the same game tab. Stop cancels a pending request. Check your character and press Start to resume after reconnecting.
- Live testing verified escape from the trees and a forest battle win. The reconnect guards were tested offline. A full live disconnect and recovery remains unverified.

## 0.1.0-beta.1

- Larger game preview, compact activity list and one-battle mode.
- Independent mouse and keyboard locks. F8 stops training and returns control.
- Improved map matching, route recovery, recognition of the healer and handling of disconnected sessions.
- Target checks for sunny battles and obscured opponents. The game victory banner can confirm a win when XP text is unavailable.
- Local recording, versioned Windows packages and offline regression tests.

### Test status

One recorded battle with Ninjask against Rattata and Sentret ended with the game's **YOU WIN!** banner. The trainer paused once during that encounter to correct sunlight handling. The first dashboard report marked the outcome unresolved. The corrected detector recognized the banner in 14 frames of the saved recording. An uninterrupted live run of the revised build and a live healer recovery still need verification.
