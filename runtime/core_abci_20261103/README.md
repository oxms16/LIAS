# Core A/B/C/I execution checks

This directory records the first native-BE and shared execution checks from
2026-11-03. It is preparation code, not an independent system-performance result.
Existing application binaries, inputs and earlier data are preserved.

The native check copies the existing freqmine binary and native input after
verifying hashes. A private, labeled container runs one 20-thread task with no
network and a 180 s technical deadline. Exit status, completed work, wall time
and peak cgroup memory are recorded. The initial read-only mount failed because
freqmine opens its input with r+b; the second attempt uses a private writable
copy. The failed attempt is retained.

The joint preflight uses Xapian at 600 QPS with ten threads and 54,000 requests,
initially 3 cores/8 ways for LC and 7 cores/12 ways for BE. FM begins at about
45 s; scheduled actuator checks change LC to 5 cores at about 55 s and 12 ways
at about 65 s. CPU, CAT and files are read back and restored. These scheduled
actions are execution checks, not detector-triggered scheduling results.

The shadow A/B/C/I definitions switch fixed EIE T versus UCL and enable/disable
IIE. The original implementation uses absolute EIE, an unsmoothed aggregate UCL
window with population SD plus 1e-6, and signed IIE without EWMA. The first 20
valid samples establish a fixed causal reference. Historical RF class-zero
fallback and resource steps are retained here. This is not the later moving
reference implementation.

`check_mechanisms.py` checks switches, confirmation, missing-frame resets,
request merging, limits and seeded fallback. `audit_preflight.py` checks raw
request counts/clocks, source/model hashes, real RF vectors, PMU validity,
action roles and restoration without changing collection.

The first integration attempt stopped before launch on CPU-set string syntax;
the next collected only 3 fully valid frames out of 47 under 30-event sampling.
The qualified third attempt separates the ten RF events into a warm-up probe
and retains the 22-event detection stream, with 25 s warm-up. Warm-up RF values
are explicitly shadow inputs and are not fresh online classification results.
`be_native_02` and `integration_03` completed their tasks and two scheduled
resource checks. Earlier failures and restoration records are retained.
Do not treat these checks as a completed four-policy performance batch.
