POKEMON Z TABS 2.6.1 — PHASE 3 ARRIVAL DETECTION & POSITION RECOVERY

Files changed/added:
- bot/level-run/campaign.py
- bot/level-run/transition_verify.py (new)
- bot/level-run/test_transition_verify.py (new)

What changed:
1. The live campaign navigation now watches for a map/HUD area change while
   travelling. A changed label alone is not treated as proof of arrival.
2. The new area label must remain stable across observations.
3. The live navigation atlas is searched for the landing position. Two separate
   visual matches must agree within one tile before the position is committed.
4. If the area or landing position cannot be verified, the travel operation stops
   safely instead of continuing with a stale position estimate.
5. Once verified, the route can resume from the newly committed position.
6. A small standalone test suite covers stable-area detection, expected-area
   filtering, repeated position agreement, and fail-safe behavior.

Validation:
- Python syntax compilation for the changed and added modules.
- Four unit tests for the transition-verification state machine.
- Archive integrity check.

Limitations:
- This improves the Python live campaign navigation path. It does not add live
  screenshot/telemetry to the separate AutoHotkey route exporter; those exported
  macros still require the Phase 2 manual transition confirmation.
- Actual BYOND client testing is still required. The atlas must contain enough
  visual coverage of the destination area for whole-map relocalization.
- If visual matches are ambiguous, the bot intentionally stops rather than guess.

Testing:
From bot/level-run run:
  python -m unittest test_transition_verify.py

Keep the existing working installation backed up. Extract this archive into a
separate folder for testing before replacing any existing files.
