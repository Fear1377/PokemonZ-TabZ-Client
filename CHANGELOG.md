# Release notes

## 0.1.0-beta.8

- Load the move reader before starting the Windows input listener. This fixes a deadlock that left Start unavailable after sign-in.
- Close update log dismisses the game's news browser. Esc also works with focus in that panel. Hidden buttons in the dialog template no longer hide this action.
- If BYOND still reports a disconnected game 20 seconds after reconnect, choosing Reconnect again reopens the launcher after confirmation. Choose the saved login and character manually.
- Added Walk through Blue Nest Pass for travel toward the far beach. It checks movement against the map, avoids seeking battles and stops if it cannot verify an encounter or a route.
- Live checks covered saved sign-in, two wins in Mellow Meadow, pause and resume in Bug Bite Forest, a win in Blue Nest Pass and sign-out. Some targets needed manual clicks. A native reconnect left the map blank. Signing out and back in restored play.
- The character fainted in a later fight and recovered in Tiny Pueblo. The far beach remains unverified. The travel plan now pauses after a win below two-thirds HP.
- Request recording frames again if the reader stops sending them. Flag incomplete recordings and write gaps to the event log.

## 0.1.0-beta.7

- Fixed a Windows job restriction that crashed the BYOND startup renderer and a hit test that skipped browser controls. A blank startup view now shows recovery guidance after six seconds.
- Keep the private input desktop and process checks. The Windows clipboard is shared. The dashboard does not relay clipboard shortcuts.
- Ignore the standalone BYOND hub when showing the game. Reveal Click To Start and the character slots, then expand the map. Character selection stays manual.
- Game menu (F10) stays available during sign-in, training and connection failures. Selecting a game action stops training. Restart and reconnect ask before ending a session. Sign out opens the original launcher menu for the final choice.
- A live sandbox sign-in reached the three character slots. The hub obscured the game during that run. A separate automated test covers the corrected window selection through to a simulated map. Live gameplay was outside this login check.

## 0.1.0-beta.6

- Open game accepts a click or F2 in the dashboard. The game panel accepts its first local click while Windows is still activating the window.
- A password hint or menu shadow can no longer replace the launcher and intercept the next click. Real dialogs such as Training options remain interactive.
- If a private view worker fails, the dashboard offers a fresh sandbox. Both input locks remain local to the game view.
- The launcher check now clicks Open game in WebView2, types into both empty fields on a disposable profile and opens and cancels Training options. It never submits a login.

## 0.1.0-beta.5

- The native launcher, game, observer and trainer run on a private Windows desktop. The dashboard shows a copy of the game window. If isolation fails, the launcher stops.
- Removed global keyboard and mouse hooks in every lock configuration. Each lock filters only deliberate input from the game view. F8 stops training when TabZ is active.
- Closing TabZ ends its sandbox session. A second launch leaves the current window alone. Recovery controls stay inside the dashboard.
- Open start-dashboard.cmd from this build. Older standalone launchers run outside the input sandbox. Clipboard transfers are disabled for the game.
- Tested the launcher with an empty profile and dummy input. Live gameplay and concurrent use with other applications are still under observation.

## 0.1.0-beta.4

- Background training leaves desktop focus with you. The default settings install no input hooks. Each optional lock runs only while TabZ is active. Bring TabZ forward to use F8.
- Inputs are posted to the attached game. Mouse actions wait when another app captures the pointer. A pending reconnect waits for TabZ to return to the foreground. Keep the game restored for capture.
- The trainer and observer run below normal CPU priority. Preview encoding runs only when recording.
- The WebView2 dashboard stops the worker if control is lost. Recovery requires a fresh view and a manual restart.
- Test build with a shared move index, local observations and checks before selecting a card or target. Uncertain units, unmarked field sprites and stale turns can cause the trainer to wait. Learned move indicators are advisory and their use in planning is off by default.
- Verified with isolated Windows fixtures and offline replays. Live multitasking, wild encounters and partner switches still need gameplay testing.

## 0.1.0-beta.3

- The TabZ window uses Microsoft Edge WebView2 and hosts the interactive BYOND game pane. Sign in, play, train and view routes in the same window.
- Open **start-dashboard.cmd** once. Use **Game menu** for character and tab controls, then **Back to game**. Leave the original Combat AI off when using TabZ.
- At smaller window widths choose **Controls** to show the training plan. F8 still stops the trainer and releases both locks.
- Closing TabZ lets you close the game or keep it open separately. BYOND, a Windows x64 installation of Python 3.11 or newer and the Edge WebView2 Runtime are required.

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
