# Parameter experiment implementation

This pipeline studies detection, QoS and resource-cost tradeoffs. All settings,
failed/incomplete runs and interrupted learning epochs are retained. Plans and
offline tests are not evidence of hardware completion.

## Formulas and variants

EIE/IIE use the preceding 20 complete valid PC intervals as a moving reference,
evaluating a point before admission. Resource-action boundaries are excluded.
Both indicators average absolute relative deviations, divide directly by
positive reference means and omit zero-reference terms. An empty set is unknown.
EIE uses EWMA; IIE is unsmoothed. UCL uses the last W smoothed values including
the current point, sample SD (W-1), sqrt(alpha/(2-alpha)), and no epsilon.
EIE/IIE confirmation scans are independent; other runtime mechanisms and RF are unchanged.

Post-action defaults are 0.5 s x 10 valid samples, linear P95 and beta=0.5.
Decision checking resumes on the next valid interval. With no new request, tau
continues toward the same candidate. Monitoring and reference updates remain at 1 s and RF uses
an independent 1 s sample. Beta scans change beta alone; quantile scans change
both initial calibration and post-action candidate quantiles.

| Family | Variants | Evaluation runs, excluding calibration/technical |
|---|---|---:|
| replay | W=10/20/30; alpha=.1/.3/.5; L=2/3/4; separate k=2/3/4; tau x .8/1/1.2 | 13 settings per trace |
| sampling | Actual 500/1000/2000 ms acquisition | 27 |
| pc | Actual 5/8/10/15-counter IIE sets | 36 |
| learning | 500 ms x 10; 1000 ms x 10; 500 ms x 5/20 | 24 |
| threshold | Default; beta=.25/.75; quantile=.90/.99 | 30 |

Families are not automatically chained. Sampling/PC tests use fixed resources;
learning/threshold tests use joint control. Request increases occur at 60/120 s,
decrease at 180 s and nominal end at 210 s. Mixed CPU stress is 90-165 s; normal
load is 600 QPS. Evaluation seeds are 7301/7302/7303, technical 7351, calibration
7201/7202. The 15-counter list needs an explicit ordered JSON list whose first
ten match the existing IIE set, with justification for extra counters. Otherwise
the PC family is blocked. Prefix subsets are not claimed optimal; collection
cost follows the actual union of collected runtime events.

## Offline preparation and replay

```bash
python -m unittest discover -s . -p test_experiments.py -v
python prepare.py --out plans --runtime ../hyperparameter_runtime_20261130
python index_archives.py --calibration CALIBRATION_DIRECTORY --evaluation EVALUATION_DIRECTORY --out archive_index.json
python replay.py --plan plans/replay.json --index archive_index.json --out replay_results
```

Preparation copies a derived runtime and models, writes plans/hashes and invokes
no Docker/perf. Outputs must be new siblings under the runtime root. Regenerate
paths/hashes for another machine. Replay indexes qualified actual 1 s records,
without interpolation; excluded 2 s records remain listed. Each onset is scored
within 15 s with at least 80% valid ready coverage. Unscorable events remain in
the totals. Normal windows begin at ROI+40 s and end ten seconds before the
first input, or at exit for normal controls. Unmatched stress-period alarms are
separate from normal false alarms. Calibration and evaluation directories must
be disjoint. Calibration may retain recorded RF gaps without resource actions;
evaluation does not accept RF gaps. Source hashes accompany results.

## Qualified Linux execution

Use the original dedicated host, shared modules and benchmark assets. Preserve
exclusive ownership, source/model/image identities, PMU gates and restoration.
Use calibration, then technical qualification, then evaluation with matching
plan and derived source identities:

```bash
bash start_stage.sh plans/learning.json ../hyperparameter_runtime_20261130 calibration runs/learning_cal
bash start_stage.sh plans/learning.json ../hyperparameter_runtime_20261130 technical runs/learning_tech runs/learning_cal
bash start_stage.sh plans/learning.json ../hyperparameter_runtime_20261130 evaluation runs/learning_eval runs/learning_cal runs/learning_tech
python3 summarize.py --runs runs/learning_eval --out runs/learning_analysis
```

Check batch_summary.json and final_state_audit.json after each stage. Technical
failure stops execution; performance does not trigger retries. Each distinct
sampling interval/counter set needs independent calibration at
600/1200/1800/2400/3000 QPS with two seeds and 180 s nominal duration. Select the
highest level passing every repetition: P99 <=10 ms in at least 99% of periods,
at least 20 IIE samples and 20 reports. Pool valid IIE samples at the selected
level. No qualifying level stops the configuration rather than borrowing tau.
Resources stay at 3 cores/8 ways during calibration. Learning-length/beta variants
may share calibration only with identical acquisition/formula signatures.

Learning has ten calibration, four technical and 24 evaluation runs: about
128 nominal measurement minutes plus warm-up/startup/drain/audit, with a
2.5-3 h engineering allowance. Other families do not start automatically.

Outputs retain all settings/traces/events, raw perf, frames, requests, actions,
readback, reports, latency and restoration. Candidate-minus-default paired
differences remain by scenario/seed. Learning recovery is first active-ready
observation, not the next action; interrupted epochs remain explicit. P99 uses
all measurement requests; high-phase QoS uses periodic 60-180 s reports.
Core/way seconds integrate actual allocation. Idle BE witnesses do not measure
application throughput. Parameter development is followed by fresh evaluation
seeds; no global-optimality claim is made.
