# IIE and frozen SVM: 24 mixed-source recognition runs

**All 12 request increases were confirmed by IIE, and all 18 external-stress onsets enabled the joint external-pressure path. Persistent states and exact class labels during overlap were not always correct.**

24/24 completed, job `mixed_svm_20261114_McFL1uq2`, approximately 106.8 minutes. All 5,184,000 planned requests completed: 5733 SVM diagnostic inputs, 5287 formula frames and 13091 raw perf intervals. The 33 source/model identities, raw counts, formulas/routing, request clocks and CPU/CAT/PID/PMU restoration passed verification. All 5733 inputs also match the original sklearn 1.8 model; maximum decision-value error is approximately 1.89e-13. No models were trained or replaced.

## Onset detection and persistent-state accuracy

First, detect the two input changes: request growth at 60 s and external stress at 90 s. IIE detects growth, then the joint EIE/A/IIE rules enable the external path. One-to-one matching of new confirmation edges within the predeclared 15 s windows gives request 12/12 and external-path 18/18, with no unknown positive windows. IIE delays are 3.44-4.04 s (median 3.72); external shadow-path delays are 3.51-4.50 s (median 3.84).

Second, assess whether both states and the external-stress type remain correct during overlap. CPU, cache and memory mixtures behave differently; onset-detection rates cannot substitute for this assessment.

| Overlap intervals | Correct SVM external type | IIE request-pressure confirmation | Both states and type correct |
|---|---:|---:|---:|
| Request growth + CPU | 165/165（100.00%） | 0/165（0.00%） | 0/165（0.00%） |
| Request growth + Cache | 113/165（68.48%） | 165/165（100.00%） | 113/165（68.48%） |
| Request growth + Memory | 165/165（100.00%） | 165/165（100.00%） | 165/165（100.00%） |

![Overlap scoring results](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/review/01_mixed_overlap_outputs.png)

Each group has three new seeds with 55 valid overlap intervals each, totaling 165 correlated observations rather than 165 independent experiments. Joint unknown counts are zero. CPU mixtures did detect the request increase at 60 s in all runs; CPU contention at 90 s subsequently lowers IIE below tau, preventing persistent high-load confirmation.

In cache mixtures, IIE remains confirmed and SVM assigns an external class in 165/165 observations, but 52 cache inputs are classified as memory. Both-source presence is 165/165, while both-source and exact-type correctness is 113/165. Both measures are 165/165 for memory mixtures.

Cache-mixture type correctness by seed is 2801:32/55, 2802:28/55 and 2803:53/55. CPU and memory type correctness is 55/55 for every seed; concurrent IIE confirmation under CPU stress is 0/55 for every seed.

![Three predetermined examples](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/review/02_mixed_trace_examples.png)

The figure uses the predetermined middle seed 2802. Rows show latency, IIE/tau, SVM/true external type, and external-path eligibility. Orange marks active stress. Under CPU stress, IIE first rises with requests, then falls during contention, and rises again after stress removal while QPS stays high.

## External-only and mixed-stress classification

| External type | Correct during external-only stress | Correct during request/stress overlap |
|---|---:|---:|
| CPU | 161/161（100%） | 165/165（100.00%） |
| Cache | 165/165（100%） | 113/165（68.48%） |
| Memory | 165/165（100%） | 165/165（100.00%） |

All CPU/cache/memory external-only intervals have correct type predictions. Cache mixtures have 52 cache-to-memory errors, rather than no-stress predictions. These remain class errors, but both classes request LLC under the resource mapping; the errors do not establish 52 wrong resource directions. This batch executes no actions.

The following SVM scores cover all preselected windows in eight input groups, including before, during and after stress, so denominators differ from active-stress-only scores.

| Input | Correct/inputs | Accuracy |
|---|---:|---:|
| Only Cache | 512/512 | 100.00% |
| Only CPU | 511/511 | 100.00% |
| Only Memory | 514/514 | 100.00% |
| Requests + Cache | 437/516 | 84.69% |
| Requests + CPU | 421/514 | 81.91% |
| Requests + Memory | 430/510 | 84.31% |
| Normal | 539/539 | 100.00% |
| Request changes only | 406/544 | 74.63% |

## Joint-path gating and diagnostic false positives

All 18 external onsets have new joint-path edges, without additional edges under 15 s matching. For CPU-only stress EIE detects 2/3 and A the other 1/3; for CPU mixtures EIE detects 0/3 and A 3/3; for memory mixtures EIE detects 1/3 and A 3/3. Both external signals and the IIE routing rules contribute.

A short confirmed edge can provide a classification opportunity; the path need not stay enabled for the full 60 s stress period. Per-second correct-type/closed-path counts are not onset miss rates; actual event edges are scored here.

The 18 path activations last 2-5 frames. Each follows three complete consecutive post-onset threshold exceedances by EIE or A, with the third confirmation on the activation frame: all 18/18 pass source-signal confirmation checks.

The generic strict scorer reports 0/18 shadow-path detections plus 18 FP and 18 FN because it requires a new edge on or after the third active frame, whereas a new edge exists only on the first frame. Applying this additional confirmation to an already-confirmed composite path structurally rejects all edges. That score does not describe 18 actual missed activations. Original files are retained with a separate edge audit. Strict IIE/EIE/A scores remain TP/FP/FN=12/3/0, 11/18/7 and 16/0/2.

| Observations without controlled external stress | SVM stress predictions | Shadow external-path eligibility |
|---|---:|---:|
| High-QPS request-only intervals | 138/344（40.12%） | 0/344 |
| Post-stress mixed intervals with high QPS | 135/224（60.27%） | 0/224 |

SVM outputs alone do not identify pressure sources reliably. Under controlled source labels these diagnostic outputs are external false positives, but the joint rules keep the external path closed. These are shadow results, not measured zero false actions. All 539 pure-normal inputs are classified normal, without IIE or external-path confirmations.

Each of three CPU-mixture runs has one IIE reconfirmation after stress removal while QPS remains 1800. CPU contention had lowered IIE, which then rises again. These three unmatched edges have no new request-growth event, but do not represent alarms under low request load. They are retained.

## Differences from the earlier 48 runs

Earlier classification used fixed QPS/resource configurations. Here QPS changes while allocation stays at 3 cores/8 ways; 1800 QPS/3 cores differs from the training configuration of 1800/4 cores. Collection changes from ten RF events to 30 joint events, and PMU multiplexing temporarily changes from 4 ms to 1 ms. Models, ten-feature representation and thresholds are retained, but cross-batch score differences cannot be attributed to one factor.

External-only and mixed groups share collection/resource settings within this batch, enabling comparison of cache-type changes. All high-latency runs, misclassifications and request-only stress predictions are retained. The complete 15/30 s and actual-edge/strict-three-frame scores are preserved; the composite-path scoring issue and source confirmations are documented separately.

## Follow-up validation

The request-growth and external-onset paths support proceeding to small real on-demand SVM integration checks on request-only and three mixed inputs before defining a new B/I/C comparison. Check R10 transitions, class-zero handling, CPU contention and whether cache/memory confusion changes actual resource direction.

If continuous source-presence states are required, retention of previously confirmed request information under CPU contention needs separate treatment. The actual request-onset detections remain valid. No state-retention rule is changed here.

This fixed-resource batch has zero new post-alarm classification calls and zero resource actions. Correct shadow routing does not establish fresh post-alarm sampling, actuation or latency benefits; same-frame diagnostic inputs are not new on-demand samples.

## Complete records

- [Independent analysis recomputation](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/recomputed_analysis/summary.json); [Original SVM per-input verification](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/official_model_verified.json).
- [Mixed-state statistics](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/review/mixed_states.csv); [False positives and routing by phase](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/review/by_context.csv); [Event statistics](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/review/event_summary.csv).
- [Composite-path scoring audit](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/review/gate_scoring_audit.json).
- [Raw data](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/original/original_job/data); [Full review files](H:/TPDS_%E5%B8%88%E5%85%84%E6%AF%95%E8%AE%BE/revision%E5%87%86%E5%A4%87/%E5%AE%9E%E9%AA%8C%E8%AE%B0%E5%BD%95/20261114_IIE_SVM%E8%81%94%E5%90%88%E8%AF%86%E5%88%AB24%E6%AC%A1%E7%BB%93%E6%9E%9C/review/review.json).
Original archive SHA256: `369d86de0b260bd28fa8d7dc947548bf037a45795deb4a267b6cba464870d2f0`.
