# Frozen SVM with IIE/EIE/A: fixed-resource mixed-source recognition

Formal24 runs: normal, traffic-only, cpu/cache/memory-only, traffic+cpu/cache/memory;3 fresh seeds2801/2802/2803.
LC3cores0-2,8ways0xff000,10threads,16GiB,NUMA0. Complement witness7cores/12ways. No actual resource actions.
Warmup600QPS15s; ROI240s. Traffic600->1800 at60s, back600 at180s. Pressure on90s/off150s.
CPU3workers0-2;cache1worker16MiB6-9 PID/COS3 shares original8ways;memory2workers512MiB/write64 6-9 complementLLC.
5,184,000 measurement and216,000 warmup requests. Technical4 runs normal+three mixed use2851,ROI150s,traffic60..125,pressure80..110;594000measurement+36000warmup.

One30-event raw perf stream provides independently validated22-event signal and original10-event count projections.
Preserve original scaled counts/order/units for SVM; rates for original EIE, normalized independent auxiliary A and signed IIE.
Twenty valid ROI samples establish frozen initial means; original20raw UCL/EWMA0.3,consecutive3,IIE tau1.2752883031965818.
No resource actions means no R10 post-action learning in this batch; R10 remains the subsequent closed-loop choice.

SVM_candidate.joblib is byte-identical to the final three-training-configuration model. No fitting, scaler update or new labels as features.
NumPy only evaluates exported scaler/support/dual/intercept/gamma parameters.9577 original-runtime parity examples are frozen.
check_offline verifies formula replay, unknown-state routing, matrix and exported inference. local_verify verifies all newly acquired inputs against original sklearn1.8 after download.

Continuous SVM results are diagnostic. Accepted C routing is shadow permission only: A->classifier, otherwise EIE and known-low IIE->classifier, both confirmed->IIE,unknown never low.
Actual alarm-triggered classifier calls remain null/zero and actions empty. A same-interval diagnosis is never claimed to be a fresh call after an alarm.
SVM0 is preserved raw; no fallback/resource decision is executed. No mitigation or BE-performance benefit claimed.

Evaluation: source-onset15s primary/30s supplementary,complete-interval readiness>=80percent,strict3post-event and actual edges both reported.
Diagnostic class scores and simultaneous internal/external correctness use predeclaredROI45..end-2s,2s guards around acknowledged changes.
Unknown/no-call are separate. Pressure withdrawal and high-QPS-after-withdrawal remain explicit. No latency/correctness-based exclusion or automatic retry.

Assistant performs technical qualification and original-runtime verification. User runs long batch in tmux:
cd /home/zhaoanbang/lias_revision/mixed_svm_v3_20261114
bash start.sh
tmux attach -t tpds_mixed_svm_1114
# detach Ctrl-b then d; query:
bash status.sh

Estimated2..2.5h. Repeated attempts/completion are refused. Global acquisition/workflow locks prevent overlap. Existing sessions preserved.
latest_run.txt points to runs/mixed_svm_20261114_XXXXXXXX/data. Logs experiment_run.log.
acquisition_complete:true means full collection/raw/formula/portable inference audit complete; official_model_verification_pending:true is expected until local original-model check.
Notify assistant on completion. Do not rerun old18/24/48/54 batches, train models, deploy a new scheduler or start B/I/C automatically.

The failed main-first30-event technical attempt is retained in mixed_svm_20261114. This independent v2 opens the SAME30events RF10-first to avoid PMU starvation; no feature/scaler/model/threshold changes. Two synthetic20s PMU order probes qualified event-runtime only; actual Xapian qualification remains required.

The same30-event Xapian stream also requires CPU PMU multiplexing1ms (original4ms on this host). This is hardware-counter rotation, NOT a change to one-second observation outputs. PMUScope records original/target, verifies initial/final per-case settings and restores the exact original setting before batch completion, including exception paths. The10percent runtime rule remains unchanged. Prior V1/V2 failed technical acquisitions and the dedicated probe are retained, never pooled with qualified data. No NMI-watchdog changes.
