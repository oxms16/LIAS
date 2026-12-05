# Bounded A/B/C/I development control with native FM

This development comparison uses Xapian, a fixed native freqmine task, initial
3 cores/8 LLC ways, and a total 10-core/20-way budget. It examines the effects
of replacing fixed EIE T with UCL and enabling IIE under common inputs.

| Policy | External branch | Internal branch |
|---|---|---|
| A | Fixed T=0.15 | Disabled |
| B | Original raw-window UCL | Disabled |
| C | Same UCL as B | Enabled |
| I | Disabled, no RF calls | Enabled |

All policies use absolute EIE, raw-window UCL and signed IIE without EWMA.
The first 20 valid ROI samples establish a fixed causal reference, retained
through resource actions. There is no in-run shrinking. Final shares remain
through any BE drain and are restored afterwards. These bounded development
rules do not claim a complete moving-window or production reclamation system.

Three valid adjacent samples confirm alarms. Invalid frames and RF gaps reset
confirmation. External alarms pause 22-event detection, collect a new complete
roughly 1 s ten-event RF sample, run the existing RF and resume detection.
Warm-up RF values do not drive control. CPU/cache requests retain historical
steps; IIE requests +2 cores, simultaneous CPU requests use the maximum, and
LLC requests merge. LC limits are 5 cores/12 ways; the owned BE gets the rest.
Class zero uses the historical last-five majority and seeded CPU/cache fallback.

Two A/I technical checks use seeds 551/552, FM at 60 s and QPS 600 to 3000
at 90 s, with 234,000 measurement requests and a 480 s deadline. Their borrowed
tau checks execution only. Six independent observer calibrations use seeds
601/602 at 600/1200/1800 QPS. The highest tested load meeting the preset 10 ms,
95%-of-periods criterion supplies the pooled IIE P95. No qualifying level stops
the batch; T remains 0.15. Evaluation uses seeds 701/702/703, all four policies,
and common workloads/resources with shuffled cyclic order (12 runs).

An independent input driver keeps QPS/BE events from waiting on RF calls.
Version 2 also moves latency evaluation into an independent Reporter after
version 1 synchronous RF blocked reporting (50 versus 58 high-phase reports).
The controller does not consume QoS. Maximum reporter polling gap is 0.9 s.
Earlier technical data remain separate.

`controller.py` separates alarm tickets from resource plans; `runtime.py`
handles collection, actuation and the input driver; `run_cases.py` records and
restores; `freeze_tau.py` uses calibration only; `analyze.py` checks raw data;
`verify_ready.py` requires matching technical qualification.

```bash
cd /home/zhaoanbang/lias_revision/core_control_20261103
bash run_all.sh
bash status.sh
```

These commands document the original workflow. Use a new output directory and
matching qualification for any new execution. Failures, timeouts, high latency
and misclassifications are retained; technical failures stop the batch rather
than triggering performance-based retries. Arrival seeds do not randomize query
content. Native FM completion time is recorded directly, without converting IPC
into application throughput.
