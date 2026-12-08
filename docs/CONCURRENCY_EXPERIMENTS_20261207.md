# Concurrent LC and heterogeneous BE detection experiments

Published 2026-12-08 from measurements completed on 2026-12-07.
These are fixed-allocation detection experiments. No RF localization, resource
adjustment, post-action learning, or multi-LC QoS coordinator was enabled.
They do not modify or replace previous B/I/C or real-BE results.

## Code and evidence

| Family | Code | Evidence | Completed runs |
|---|---|---|---:|
| Two LC applications, typed pressure, mixed BE | `runtime/concurrent_detection_20261207/` | `data/concurrency_20261207/concurrent_detection_20261207/` | 5 evaluation + 2 technical |
| Three LC load increases/decreases | `runtime/three_lc_detection_20261207/` | `data/concurrency_20261207/three_lc_detection_20261207/` | 12 calibration + 1 technical + 1 evaluation |

Each recorded run includes raw `perf.txt`, parsed frames, detector outputs,
event acknowledgements, sampled latency reports, effective configurations,
run status and restoration records. Three-LC calibration profiles and their
registry are included. Machine-specific collection roots in exported metadata
are replaced with placeholders; benchmark measurements are unchanged. The
provenance manifest records both original and exported hashes. Private SSH,
server queue/pause utilities, container-inspection backups and benchmark
executables/inputs are not included. External benchmark assets remain required
for hardware collection. This export supports offline verification; it is not
a clean-machine hardware reproduction claim.

## Results and boundaries

Each evaluation scenario has one arrival seed, 7051. Delays below are descriptive
confirmation delays within 15-second event windows, not statistical equivalence
or causal comparisons against experiments with different allocations or loads.

Two-LC experiments use Xapian and Moses with separate physical CPU sets and
8 LLC ways each. Their individual QPS increases produced IIE confirmations in
3.04 s and 3.06 s. Neither produced a new IIE confirmation in the other LC in
the corresponding window. CPU/cache/memory injection produced EIE responses;
Moses was already alarming before cache injection, so its subsequent 4.82 s
confirmation is not a clean first detection. The five scenarios contain three
normal-window EIE onsets and no normal-window IIE onsets.

The mixed-BE scenario runs Xapian with freqmine and streamcluster, with separate
CPU/LLC allocations. EIE confirmed 2.19 s after both workers were observed running.
There was no new IIE or auxiliary-A confirmation in that event window. The
normal baseline had no EIE onset. This is one heterogeneous combination and
does not establish that mixed BE is faster to detect than single BE.

Three-LC experiments add Img-dnn. Each LC has 3 physical cores and 6 disjoint
LLC ways within one NUMA node. Twelve independent profiles recalibrate tau:
two QPS levels per application, two repeats per level. The highest tested
level passing both repetitions' declared sampled-report QoS criterion is
selected; pooled IIE P95 determines tau. Calibration alarm flags use zero as
a diagnostic placeholder and are not evaluation outcomes. Selected tau values
are Xapian 0.07381145363393683, Moses 0.2328689911932127, and Img-dnn
0.05970623479530797. Evaluation data did not select these thresholds.

The 420-second evaluation individually raises each LC's QPS for 30 s, restores
its low load for 60 s, then raises all three at 330 s and restores all at 360 s.
All three individual and all three joint rises produced IIE confirmations.
However, four of six unchanged-peer opportunities also produced IIE onsets.
Settled-low windows contained three IIE onsets and one EIE onset. All six own
downshift opportunities produced IIE onsets, consistent with the unsigned
relative-deviation definition. The separate normal technical check also has
two Xapian IIE onsets and one Moses EIE onset. These observations are retained.

The 1200-QPS calibration thresholds for Xapian and Img-dnn do not cover the
larger normal relative fluctuations measured at 600 QPS: their low-load IIE
P95 values are 0.11460 and 0.10921, respectively. Shared-resource effects on
peer counters and the absolute-value formula also affect source and direction
interpretation. The results demonstrate detection responses, not error-free
identification of which LC increased its own demand. The 8-way/two-LC and
6-way/three-LC conditions cannot isolate the effect of LC count alone.

These measurements are local to a single NUMA node; they provide no cross-NUMA
or cross-socket evaluation. Latency reports are sampled roughly every two
seconds and are not all-request P99 summaries. Fixed allocation under high
offered load does not measure scheduling-policy benefits.

## Offline verification

From the repository root, with NumPy installed:

```bash
python tools/verify_concurrency.py
python -m unittest discover -s runtime/concurrent_detection_20261207 -p 'test_*.py' -v
python -m unittest discover -s runtime/three_lc_detection_20261207 -p 'test_*.py' -v
```

The verifier checks exported hashes, rebuilds every observer stream from raw
perf, independently recomputes formulas without importing LIAS, and reproduces
calibration values. Temporary copies receive audit outputs; original evidence
is preserved. Hardware restoration is checked against recorded recovery
evidence; offline verification does not inspect a live server.

## Hardware entry points

Both runtime directories are self-contained and vendor the measured common
counter-only core. Use a fresh copy, inspect topology and plans, and satisfy
the existing Docker/Tailbench/perf/resctrl prerequisites before collection.
CPU numbering and the benchmark paths are examples. Plans use the portable
lock path `/var/lock/lias-hardware.lock`; all collectors on a machine must use
the same lock. The public adaptation changes this operational path, not signal
formulas. Default invocation validates a plan without touching hardware.

```bash
cd runtime/concurrent_detection_20261207
python design.py
python run.py plans/two_lc_qps.json
# Explicit Linux hardware execution, with a new output directory:
sudo python3 run.py plans/two_lc_qps.json --execute --out runs/new_two_lc
```

For three LCs, collect the twelve `profile_*` plans first, audit each profile,
and call `calibration.freeze` on their output directories. It writes the new
registry/configs and binds the technical/evaluation plans. Unregistered 6-way
tau, changed frozen configs, missing repeats or failed calibration are rejected.
Then run the normal technical plan followed by `three_lc_qps_up_down`.
The existing published measurements are under `data/`, never under these new
collection output directories. No experiment is started by the verifier.
