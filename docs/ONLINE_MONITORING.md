# Online monitoring contract

`Signals.update(frame)` consumes PC observations and sampling timestamps.
`Monitor.observe(frame, cores, ways, ...)` also receives the current resource
allocation. Neither API accepts application latency or request-completion
reports. Reference admission does not read a QoS target.

An accepted reference interval must have valid, finite, nonnegative values for
all required counters, a complete physical interval, finite ordered timestamps,
and no overlap with the latest verified resource action. The moving reference
contains the preceding 20 accepted intervals. A current point is evaluated
before it enters the reference. A gap or invalid observation interrupts alarm
confirmation. Zero reference terms are omitted; an empty signal is unknown.

Resource actions retain the reference window. Normal sampling is 1 s. During
post-action threshold learning, IIE consumes ten valid 0.5 s samples while
EIE, A and the moving reference use complete 1 s pairs. After learning, normal
sampling and three-interval confirmation resume. RF inputs, weights, resource
steps and the joint routing table are unchanged.

Offline calibration may use latency to select the qualifying load. The
experiment harness may collect latency for timing validation and evaluation.
The other scheduling baselines retain the feedback required by their own
algorithms. These measurements do not enter the LIAS online monitoring API.

Run the portable checks from the repository root:

```bash
python tools/check_counter_only.py
python runtime/paper_remaining_20261124_v12/paper_remaining_20261123/test_design.py
python runtime/hyperparameter_20261130/test_experiments.py
python tools/validate_release.py
```

The checks cover causal initialization/update, absent and arbitrary report
payloads, invalid counters and clocks, action boundaries, half-second threshold
learning, alarm confirmation and joint routing. They do not execute Docker,
perf or CAT, and do not establish closed-loop latency or throughput on hardware.
Included measurements remain unchanged. Git history retains earlier source
revisions for reproducing the associated records.
