# AMD platform validation

This release includes all nine formal Xapian + freqmine runs on AMD EPYC 7K62,
their raw evidence, frozen runtime, native RF model, input selection and initial
threshold calibration records. These are completed measurements, not simulations.

## Reproduce the offline verification

From the repository root, using Python 3.13 and the repository requirements:

```bash
python tools/verify_amd.py
```

The command checks published hashes, extracts the nine archives under the ignored
`reproduced/` directory, verifies raw latency/perf records and formulas, checks
resource budgets, work completion, decision provenance and learning, recomputes
paired statistics, and compares all 18 RF outputs with the original sklearn
model. It requires no SSH, administrator privileges, private server or benchmark
execution. Runtime-generated audit files are written only under `reproduced/`.

## Protocol and results

Four physical cores in one 16-way L3 domain are managed. SMT remains enabled;
the benchmark tasks use one logical CPU per physical core. LC/BE start with
two cores and eight ways each. LC is bounded at three cores/twelve ways, with
the complementary allocation retained for BE. Original freqmine self-affinity
calls are constrained by a private kernel cgroup cpuset; the binary is unchanged.

Each run has 1,200 warm-up requests and 1,002,000 measurement requests, nominally
600 seconds: 600 QPS for 65 seconds, then 1,800 QPS. One complete 250,000-transaction
FM job (support 11,000, two OpenMP threads) starts at ROI second 45. Seeds
6501/6502/6503 are paired across methods with rotated S/I/C ordering. The initial
tau is 0.056237109642537565. Moving references use previous valid PC intervals,
without a P99 admission gate. All nine complete BE jobs fall within the LC ROI.

| Method (three runs) | Median LC P99 (ms) | Median BE throughput (transactions/s) |
|---|---:|---:|
| Static | 14.686231 | 1384.938068 |
| IIE-only | 4.979382 | 708.146276 |
| Full Lias | 5.075728 | 736.179722 |

All three full-Lias overall P99 values are below the 10-ms target (5.01--9.05 ms).
Median same-seed BE throughput improvement over IIE-only is 5.4202%; this is the
median of three paired ratios, not the ratio of the two group medians. Static
retains higher BE throughput but exceeds the LC target in all three runs.

Seed 6503 is retained: full Lias expands LC cache to twelve ways before increasing
CPU. BE retains two CPU cores throughout its task and completes in 181.15 s;
the later LC CPU expansion occurs after BE completion. Its overall LC P99 is
9.05 ms. The allocation timelines describe observed decisions and do not treat
RF labels as ground-truth bottleneck labels or overall P99 as per-period QoS.

## Published evidence

- `data/amd_portability_20261206/raw/`: nine per-run archives, including `lats.bin`,
  raw perf CSV, reports, frames, decisions, RF inputs/probabilities, BE logs,
  allocation readbacks, cpuset observations and restoration records.
- `data/amd_portability_20261206/audits/`: original server audits and raw-file hashes.
- `server_results.json`, `local_verification.json`, `allocation_timelines.json`:
  summaries, independent local checks and action timing.
- `runtime/amd_portability_20261205/native_formal9_20261206_v2/`: exact frozen
  hardware snapshot, including its original source manifest.
- Sibling runtime folders: native RF training/validation rows, frozen arrays and
  sklearn model, IIE selection and calibration, and prerequisite qualification
  receipts used by the frozen snapshot.
- `provenance/amd_portability_20261206.json`: published file identities.

The original hardware entrypoints preserve historical `/home/anbang/...` paths
and qualification dependencies. They are provenance snapshots, not a command to
run on an arbitrary host. Re-execution requires adapting paths, preparing the
separately licensed benchmark programs/inputs at the recorded hashes, checking
AMD PMU aliases/topology, and administrator-controlled cpuset/resctrl resources.
Third-party benchmark binaries, the 15-GB Xapian input and the FM input are not
redistributed here. No hardware job is launched by the offline verifier.

This experiment covers one LC/BE pair on the evaluated AMD platform. ARM and
hardware-free cache isolation are not part of this dataset. Failed development
candidates are not relabeled as these formal results; all nine formal runs,
including no-action/zero-RF cases, are retained without outcome-based filtering.

The original `analyze_formal.py` contains Chinese report text. Its exact bytes
are retained as `analyze_formal.py.snapshot`, with `snapshot_file_map.json`
recording the original filename. The verifier restores it under `reproduced/`
before checking the original source-manifest identity. No experiment source
bytes have been translated or silently relabeled.

## Development source scope

The runtime root also preserves `detector_feature_audit.py`, `amd_detector_data.py`,
`select_iie_amd.py`, `calibrate_amd_tau.py`, and
`collector_v2_20261206/offline_rf_v2.py`. These are the original development
programs for the native counter selections, model fitting and calibration.
Their historical working-directory dependencies are preserved. The complete raw
development profile corpus is not bundled, so these scripts are source evidence,
not an additional self-contained reproduction command. Frozen training/test rows,
feature rankings, calibration replay outputs and identities are included. The
self-contained offline command above verifies all nine formal raw runs.
