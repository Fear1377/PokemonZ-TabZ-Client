POKEMON Z TABS 2.6.1 — PHASE 2 AREA TRANSITION ROUTING PATCH

Files changed:
- world-routes/routing.js
- world-routes/macro.js
- world-routes/viewer.js

What changed:
1. Cross-layer route reconstruction now preserves each leg's layer and the warp
   metadata needed to describe the crossing (source warp, approach tile, and
   inferred destination landing tile).
2. Route macro export is enabled for cross-layer routes. The previous code hid
   macro export for every route containing a warp.
3. Exported cross-layer plans use schema tabz-tile-route-v2 and insert an
   explicit transition checkpoint between walking legs.
4. The AutoHotkey export pauses at each checkpoint and asks the player to
   activate the entrance and verify the destination area and inferred landing
   tile before continuing. Cancel stops the macro.
5. The route planner UI explains that transitions require manual verification.

Safety and limitations:
- This is a supervised transition implementation, NOT fully autonomous warp
  activation or computer-vision arrival detection. The current macro runner
  sends movement keys but has no live game-state/area telemetry interface.
- Destination landing tiles are inferred from the compiled map and paired warp
  records. They are estimates; do not continue if the live character appears
  elsewhere. Cancel and re-plan from the confirmed live position.
- Do not use the optional calibrated destination click on a multi-warp route.
- No training, combat, healing, or BYOND runtime code was changed.

Install:
1. Back up the existing PokemonZ-Tabs-2.6.1 folder.
2. Extract this ZIP over a copy of that folder, preserving directory structure.
3. Open world-routes/index.html in the same way as the existing project.
4. Plan a route between two map locations on different layers.
5. Export JSON or AutoHotkey v2. The AHK route requires AutoHotkey v2 and a
   Pokemon Z BYOND window sized 960 x 608, matching the existing macro tool.
6. Test a short, low-risk crossing first. Confirm every checkpoint manually.

Validation performed by the patch builder:
- JavaScript syntax checks.
- Automated tests for route-leg metadata and macro checkpoint ordering.
- Browser-level live transition testing still required on the user's machine.
