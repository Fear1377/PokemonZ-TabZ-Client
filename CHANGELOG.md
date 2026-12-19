# Release notes

## 0.1.0-beta.1

- Larger game preview, compact activity list and one-battle mode.
- Independent mouse and keyboard locks. F8 stops training and returns control.
- Improved map matching, route recovery, recognition of the healer and handling of disconnected sessions.
- Target checks for sunny battles and obscured opponents. The game victory banner can confirm a win when XP text is unavailable.
- Local recording, versioned Windows packages and offline regression tests.

### Test status

One recorded battle with Ninjask against Rattata and Sentret ended with the game's **YOU WIN!** banner. The trainer paused once during that encounter to correct sunlight handling. The first dashboard report marked the outcome unresolved. The corrected detector recognized the banner in 14 frames of the saved recording. An uninterrupted live run of the revised build and a live healer recovery still need verification.
