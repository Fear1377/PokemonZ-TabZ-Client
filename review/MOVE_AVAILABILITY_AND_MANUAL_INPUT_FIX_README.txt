POKEMON Z TABS - MOVE AVAILABILITY AND PLAYER INPUT FIX

Based on the Emergency Stop Control package. This is a separate test build;
keep all previously working folders unchanged.

CHANGES
1. Removed the unreliable amber-pixel cooldown guess in adaptive_combat.py.
   Move availability is now based on explicit game-provided disabled/cooldown
   text, not decorative or stale pixels on the move card. This prevents false
   cooldown classifications such as the reported Bug Buzz / Silver Wind issue.
2. Changed the attached-game manual relay in tabs_host.py so manual clicks,
   drags, and movement do not wait for the automation's host-wide lock. Manual
   input raises the priority flag first; the automation's movement loop checks
   that flag and yields. Manual actions remain serialized with each other.
3. Preserved the Emergency Stop command from the previous package.

VALIDATION
- Python AST/syntax validation performed for the two modified Python files.
- ZIP CRC/integrity validation performed.
- Static checks confirm visual cooldown inference is disabled and attached
  manual actions no longer acquire the automation host-wide lock.

LIMITATIONS
This cannot be tested against the live Windows BYOND client in this environment.
Please test in a safe area. If the game UI itself displays a cooldown overlay,
that is controlled by the game; this patch only prevents the trainer from
mistaking amber card pixels for an authoritative cooldown.
