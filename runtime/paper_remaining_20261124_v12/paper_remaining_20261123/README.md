# Detection, native-BE and monitoring experiment entry points

The package provides B/C detection, native-BE E and monitoring F entry points.
Recorded preparation notes do not imply that a newly assembled deployment has
hardware qualification. Use new output directories and match source, model,
input and asset identities before starting a new batch.

| Stage | Design | Planned evaluation units |
|---|---|---:|
| B | Six LC x SC/FA/FM x three seeds, fixed-resource EIE/CPI | 54 |
| C | Six LC x three seeds, 20/60/100% load phases | 18 |
| E | Three LC x three native BE x external/joint x three seeds | 54 |
| F | Three LC x off/EIE+A+RF/full x three seeds, fixed resources | 27 |
| D | Independent RF evidence supplied separately | 0 |

The 153-unit design excludes independent profiles/baselines and technical runs.
Availability/completion is established by actual result records, not this design.
The B/I/C control matrix is separate and is not rescheduled by this entry point.

## Modules and monitoring

`design.py` builds matrices and request integrals; `run.py` manages planning,
preflight, locks, qualification and isolated workers; `backend.py` controls the
six LC adapters, native BE and CPU/CAT restoration; `engine.py` collects and
records; `policy.py` adapts shared formulas/controller; `audit.py` independently
checks counters, formulas, RF vectors, plans, tau and native work.

Online signals use absolute relative deviations from a moving 20-interval PC
reference, direct division by positive means, zero-term omission, smoothed-EIE
UCL with sample SD and three-interval confirmation. Reference admission uses
complete valid PC observations and action timestamps. Current points are
evaluated before admission. A retains its independent reference/UCL. RF model
weights and feature order remain unchanged. Calibration requires a matching
application, initial resource allocation and reference request profile.

Actual joint-control actions start ten valid 0.5 s IIE samples; normal collection
then resumes at 1 s. EIE/A/reference use complete 1 s intervals during learning.
F executes no resource actions and does not invent post-action learning cost.
P99 and completed-request reports remain available to offline calibration and
experiment evaluation, independently of the online policy.

B repeats native BE as timed 30 s detection pressure and makes no completed-task
throughput claim. E runs a complete task: FM 250,000 transactions, SC 1,000,000
points with verified output weights, or FA 500 frames with valid output.
Throughput is completed work divided by monotonic wall time, in transactions/s,
points/s or frames/s. BE must overlap the actual request rise. B allows shared
LLC visibility; E partitions the common 10-core/20-way budget complementarily.

F uses independent workers and records runner plus reaped CLI/perf CPU,
peak RSS, algorithm/inference CPU and the off-harness cost. Compare paired
differences, not forced zero overhead. Stop RSS accounting before latency-array
analysis. Request P99 covers all measurement requests, including reference
initialization but excluding harness warm-up. Periodic QoS uses reports with
completed requests and separately records empty reports; requests are not removed
based on periodic QoS.

## Preparation, qualification and calibration

```bash
python test_design.py
python run.py plan --registry existing_calibration_registry.json --out resolved_plan.json
python3 run.py prepare-assets
python3 run.py preflight --stages E F --out preflight.json
python3 calibrate.py PROFILE_REPEAT_1 PROFILE_REPEAT_2 --out registry.json
python3 run.py plan --registry registry.json --out resolved_plan.json
bash start.sh --stages E F --phase technical --out runs/technical_NEW
bash start.sh --stages E F --phase evaluation --qualification runs/technical_NEW/technical_qualification.json --out runs/evaluation_NEW
```

Use an experiment Python with NumPy, optionally selected with LIAS_PYTHON.
Prepare existing native assets/wrappers without pulling replacement images.
Profile/baseline gaps must be resolved first. Qualification must cover matching
components, workloads, resources, tau, sources, models and assets. Joint-control
technical checks must exercise actual RF, actions and half-second learning.
Stop and retain incomplete attempts on technical failure; no silent output
overwrite or performance-based seed replacement is allowed.

Independent baseline and IIE-profile pools have different purposes and are not
merged. Two independent calibration repetitions must meet the specified QoS
criterion with sufficient valid samples/reports. Initial-reference QPS matters:
system reference starts are Xapian 600, Moses 200 and Img-dnn 1200, while the
20%-maximum detection design starts at 1200/260/1400. A mismatched profile is not
silently reused. No qualifying level stops the configuration.

## Replay and Login selection

```bash
python3 analyze.py runs/evaluation_NEW --out results.json
python3 sensitivity.py FIXED_RESOURCE_RUN --windows 10 20 30 --out window_replay.json
python3 counter_sampling_replay.py OLD_FIXED_RESOURCE_RUN --counts 5 8 10 --qos-ms 10 --physical-interval-ms 1000 --calibration-spec independent_windows.json --out pc_count_replay.json
```

Replay uses actual physical intervals, never dropped-frame substitutes for 2 s
acquisition. Every PC-set/interval pair needs matching independent calibration;
the calibration specification contains folder/qps/seed/begin_seconds/end_seconds.
A 20-sample reference/window at 2 s spans more wall time than at 1 s.

Login IIE selection uses independent seeds 6801/6803, not evaluation seeds
6501/6503/6505. Configured implementation details are five-frame stride-one
windows, mean/variance/P25/P50/P75, MI/RF top-30 intersection, ten correlation-
distance clusters with average linkage, and 100 RF trees/seed 42. The initial
42-counter pool is the deduplicated union from five existing applications;
selection uses Login measurements rather than another application's ranking.
These explicit implementation choices are not claimed recovered original values
or globally optimal. All training features need synchronous valid observations;
failed PMU gates do not justify inventing samples. Missing features block runs.

```bash
python3 login_selection.py plan --events login_candidate_events.txt --out login_selection_matrix.json
python3 run.py run --resolved-input login_selection_matrix.json --phase technical --out runs/login_selection_technical_NEW
python3 run.py run --resolved-input login_selection_matrix.json --phase evaluation --qualification runs/login_selection_technical_NEW/technical_qualification.json --out runs/login_selection_NEW
python3 login_selection.py select --events login_candidate_events.txt --config selection_config.json --runs SELECTION_SEED_6801 SELECTION_SEED_6803 --out login_selection.json --freeze
```

Reject single-label training, invalid counters, cross-level windows and an
insufficient intersection; do not broaden cutoffs or fill missing counters with
zeros automatically. Retain rankings, clusters, source hashes and chosen counters.
New counter identities require matching calibration/technical qualification.
Masstree retains its original five IIE counters; not every application has ten.

## Supervision and bounded engineering recovery

The 153-unit design has 8.1375 nominal measurement/warm-up hours; 51 technical
coverage units add 2.7125 h. Training, missing profiles, drain, audits and faults
are additional; a 14-20 h allowance is an estimate, not observed completion.
Supervision runs only for an explicitly started task, at 3600 s intervals
(1800 s optional), with process-exit wakeups.

```bash
python3 supervise.py --stages B C E F --registry registry.json --qualification technical_qualification.json --out runs/supervised_NEW --poll-seconds 3600 --max-retries 2
```

SSH loss does not restart a live runner. Only declared transient owned-perf or
read-only Docker/report RPC failures may retry, at most twice, after worker exit
and complete file/resource/PMU restoration with unchanged source/input settings.
Poor performance and misclassification remain results. Deadlines, insufficient
coverage, native-output errors, failed restoration, changed identities and unknown
failures stop the batch. Supervisors do not edit algorithms. Source repairs need
new qualification. Completed verified units are not rerun. watch_status.json,
watch_events.jsonl, completed_cases.json and failed_attempts.json retain state.
