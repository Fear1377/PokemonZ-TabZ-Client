POKEMON Z TABS — SAFE COMBAT TARGETING FIX

Built from the previously working Phase 3 Arrival Detection package.
Only bot/levels/adaptive_combat.py is changed.

The self-targeting move path now uses the existing atomic fast_io.click(x, y)
operation after the current battler, target overlay, move slot, and PP checks.
It does not split mouse hover and click into separate operations. This avoids
the extra pointer-state round trip introduced by the prior Combat Targeting Fix.

Validation performed: Python AST parse, exact single-site patch check, and ZIP
integrity test. Not tested against the user's live Windows BYOND client.

Keep the old working folder untouched. Extract this package into a NEW folder
and test manual Slot 1 login before starting the trainer. If manual clicks fail,
close this package and return to the old working folder.
