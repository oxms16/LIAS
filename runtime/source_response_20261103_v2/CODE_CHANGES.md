# Perf shutdown repair and explicit continuation

The 2026-11-03 v2 code preserves v1 records. Original job
`run_20261103_He5w5lR8` completed six calibration runs and five valid evaluations;
the sixth evaluation stopped when stopping perf PID 906437 returned an error.
Checking /proc and sending a signal can race with process exit. The archive lacks
the original stderr, so it does not establish that particular errno.

`perf_lifecycle.py` verifies process name and full output path before signaling.
Missing/zombie processes and ProcessLookupError are treated as ended; permission,
identity and unrelated errors propagate. Actual return codes and shutdown events
are retained. `run_response.py` records application/perf return codes and error
stage/stderr separately. Detector, timing, budget and resource rules are unchanged.

The original protocol, formulas, parser, collector and threshold procedure remain
identical. Continuation requires the specified original job/source identity and
unchanged calibration. Tau stays 1.2660074623438902. Five valid evaluations are
retained; the reviewed shutdown failure plus 18 unexecuted units produce 19 new
acquisitions, following the original order. There are 25 total attempts across
the segments, not 24 consecutive successes. Original failure records are retained.

`check_lifecycle.py` covers missing/zombie processes, exit races, permission
errors, unrelated processes/output paths and recorded return codes.
`check_resume_guards.py` rejects changed sources/settings before creating output
or changing resources. The cache technical check completed exactly 19,800
requests, application exit 0 and perf exit -2, with restoration verified.
`resume_last.sh` documents the qualified continuation; it does not recalibrate
or retry arbitrary new failures. `status.sh` reports progress.

Analysis used the norman-paper-reading skill (author: N; social account: N).
