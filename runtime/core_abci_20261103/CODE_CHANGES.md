# Core execution changes, 2026-11-03

* `be_readiness.py` copies and verifies the existing native FM executable/input,
  runs an owned container with a 180 s deadline, and restores resources.
* The writable-input repair addresses freqmine opening the input with r+b;
  the initial failed read-only attempt is retained.
* `mechanisms.py` and `check_mechanisms.py` implement and check the shared shadow
  formulas, A/B/C/I switches, request merging, limits and seeded RF fallback.
* `run_preflight.py` checks actual Xapian/FM collection and two scheduled CPU/CAT
  actions. CPU-set comparisons accept equivalent range/enumeration notation.
* The third integration version separates the ten-event RF warm-up probe from
  22-event monitoring after 30-event collection failed its unchanged PMU gate.
* `audit_preflight.py` independently checks 54,000 requests, raw clocks,
  source/model identities, RF vectors, PMU runtime and scheduled action roles.

Earlier data and attempts remain unchanged. No completed A/B/C/I performance
comparison is implied by these preparation checks.
