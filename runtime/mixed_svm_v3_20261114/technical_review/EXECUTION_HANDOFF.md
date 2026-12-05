# Mixed-source recognition execution handoff

This preparation handoff records the qualified `mixed_svm_v3_20261114` entry.
At handoff, the four technical checks and original SVM checks had passed and
the 24-run evaluation had not started. Later completion is established by its
separate result records, not this earlier handoff.

Eight conditions use seeds 2801/2802/2803, fixed 3 cores/8 ways, ten threads,
16 GiB and NUMA0. Warm-up is 15 s at 600 QPS; measurement lasts nominally 240 s.
QPS changes at 60/180 s; external stress starts/stops at 90/150 s. The design
has 5,184,000 measurement plus 216,000 warm-up requests, and covers request-first
ordering. CPU/cache/memory workers retain their original intensity/placement.

Continuous SVM diagnostics and shadow joint routing are separate. Actual new
post-alarm classifier calls and actions are zero in this fixed-resource batch.
EIE/A retain independent references/EWMA/UCL and three-frame confirmation.
IIE uses fixed initial mu, signed deviations and tau=1.2752883031965818, without
post-action learning. The frozen SVM SHA256 is
`d4d115b005e524340180f3ceaae7196ced828c8c87315d0a8199455e0d45d298`.
Training uses only 1206 earlier inputs from seeds 2501-2503. No new fitting or
scaler updates occur. The NumPy export preserves scaler, support vectors, kernel
parameters, coefficients, intercepts and voting. All 9577 compatibility inputs
match original sklearn 1.8 labels; maximum decision error is about 1.42e-13.

The 30-event stream has separate 22/10-event validity projections. Two earlier
collector attempts failed coverage and remain archived. A short 1 ms PMU check
gave 78/78 main and 77/78 classifier frames; its short-ROI postprocessing error
does not make it a complete technical run. Final v3 uses 1 ms PMU multiplexing,
1 s output and unchanged 10% runtime gates, restoring the original setting and
retaining NMI watchdog state. See Linux perf's multiplexing definition:
https://github.com/torvalds/linux/blob/v5.15/kernel/events/core.c

```bash
cd /home/zhaoanbang/lias_revision/mixed_svm_v3_20261114
bash start.sh
tmux attach -t tpds_mixed_svm_1114
bash status.sh
```

The original 24-run estimate is 2-2.5 h. Existing session/start records prevent
duplicate launch; no automatic retry is allowed. Exit 0, completed:24 and
acquisition_complete:true indicate collection/audit completion. An original-model
verification-pending flag requires later per-input validation; it is not a class
prediction failure. Do not start the older collectors or unrelated B/I/C jobs.

Final technical job `smoke_20261114_5i5kCaCc` covers normal and three mixed inputs
at seed 2851: request changes at 60/125 s, stress 80-110 s, and 150 s measurement.
It completed 594,000 measurement plus 36,000 warm-up requests, 592 SVM inputs,
517 formula frames and 1396 perf intervals. All 33 source/model identities,
30-to-22/10 projections, formulas/routing, clocks, placements and restoration
passed. PMU returned to 4 ms and NMI watchdog stayed at 1. The 592 inputs match
original sklearn 1.8 labels with maximum decision error about 1.31e-13.
Main coverage is 100% in all four runs; classifier coverage is approximately
98.65%, 99.35%, 98.65% and 100%, respectively. Coverage is not accuracy.

Technical archive SHA256:
`ff7b1346c05145c32d4a16e33720f39864d1d2adb92bce955f3265c79daf5c56`.
Deployment package SHA256:
`3ce66fe06141faf9a4fd37dd78e66637e7172d343233825e1764e16ae2e0057b`.
