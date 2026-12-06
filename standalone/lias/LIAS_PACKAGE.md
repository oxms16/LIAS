# Unified LIAS package

Standalone edition: model assets live in `models/`. References below to
`runtime/`, original-source migration tests and measured replays describe
the full research repository, not dependencies of this folder. Portable
tests here cover engine/interfaces, frozen predictions and bundle integrity.
See README.md for standalone installation and verification.


The installable `lias` package is the common entry point for new integrations.
It extracts the current counter-only moving-reference and joint-control logic
from the recorded runtime modules. It does not import experiment directories,
start Docker/perf, change resources, or load a model at package import time.
Historical `runtime/` directories remain experiment-specific source snapshots.

## Layout

| File | Responsibility |
|---|---|
| `lias/config.py` | Immutable validated application, signal, learning, auxiliary and resource settings |
| `lias/engine.py` | Public `LiasEngine`: observe, resolve, complete, cancel and snapshot |
| `lias/_moving.py`, `_signals.py` | Moving references, EIE/IIE, EWMA, smoothed-window UCL |
| `lias/_auxiliary.py` | Separate fixed-reference, instruction-normalized auxiliary A |
| `lias/_controller.py` | Joint B/I/C routing, capped requests and post-action tau learning |
| `lias/classifier.py`, `_forest.py` | Frozen-array RF, model hash and ordered raw-count validation |
| `lias/service.py` | Collector/resource `Backend` protocol and one synchronous service step |
| `lias/cli.py` | Configuration validation and fixed-allocation offline observation |
| `examples/configs/` | Xapian, Moses and Img-dnn example configuration files |
| `examples/config_origins.json` | RF identities and initial-tau provenance for these examples |
| `tests/test_lias.py` | Migration parity, sampling, configuration and integration tests |

## Install and configure

Python 3.11+ and NumPy are required for the core. Matplotlib and sklearn are not
core dependencies. Use the existing repository requirements for artifact tools.

```bash
python -m pip install -e .
lias validate-config examples/configs/xapian.json
```

JSON rejects unknown keys. Model paths are relative to the JSON file; a supplied
SHA256 pins the model content. A configuration fingerprint accompanies every
observation. With a pinned model, its filesystem location does not affect that
fingerprint. Each application needs its own engine, ordered feature sets and
initial tau. Examples use the December 5 independent counter-only calibration
replay, with sample counts and calibration provenance recorded separately. They
are examples, not a new hardware qualification or a replacement for measured
historical result identities. Changing hardware/features requires matching
calibration and validation before performance claims are made.

| Configuration group | Settings |
|---|---|
| Application | `application`, `eie_features`, `iie_features`, `mode` B/I/C |
| Detection | Reference sample count, UCL window, alpha, width, independent EIE/IIE confirmation counts and gap tolerance |
| Auxiliary | Stall events, instruction denominator, fixed-reference count, UCL window, alpha, width, confirmation, floor and epsilon |
| Learning | Explicit initial tau, valid sample count, quantile, beta, normal and learning sampling intervals |
| Resources | Initial/max core and way counts, IIE CPU step, small/large RF steps and EIE-growth boundary |
| Classifier | Ordered RF features, frozen NPZ path and optional SHA256 |

The defaults preserve the current implementation: moving reference length 20;
EIE/IIE mean absolute relative deviations with direct division and omitted zero
references; EWMA EIE; unsmoothed IIE; W=20 smoothed EIE UCL with sample SD,
L=3, alpha=.3, retained sqrt(alpha/(2-alpha)) factor and no additive epsilon;
three-interval confirmations; 0.5 s x 10 post-action samples, P95 and beta=.5.
There is no online latency, QoS target, request-rate or report admission input.
Offline calibration may still use QoS information.

Auxiliary A deliberately retains its *separate* established calculation: fixed
initial reference of normalized stalls, raw aggregate UCL window, population SD,
floor 1 and epsilon 1e-6. Changing EIE settings does not silently change A.
B enables the external EIE/A route; I enables IIE; C uses the joint table. B is
not a strict historical conference EIE-only ablation. RF class 0 has no fallback.
CPU requests merge by maximum, and cache requests enter the same target.

## Algorithm API

```python
from lias import Allocation, LiasConfig, LiasEngine

config = LiasConfig.load("examples/configs/xapian.json")
engine = LiasEngine(config)

# Called by your collector with rates in native units per second:
result = engine.observe({
    "rates": rates,
    "valid": True,
    "full_interval": True,
    "begin_seconds": begin,
    "end_seconds": end,
    "observed_seconds": observed,
})
```

`rates`, `begin`, `end` and `observed` above come from a hardware adapter; they
are not variables provided by the package. Every input timestamp must use the
same monotonic clock. The collector supplies scaled event rates, validity and
physical completeness after its event-runtime checks. Missing/invalid counters
are not replaced by zero. Missing A counters interrupt A without invalidating
an otherwise usable primary reference. Intervals must not overlap or arrive
out of order. Frames with the wrong phase duration are not used as evidence.

`LiasEngine` executes the following lifecycle:

1. `observe(sample)` updates references/signals and returns either no request or
   a `ticket`. The point is evaluated before reference admission.
2. If a ticket needs RF, pause detection and collect an independent complete
   normal-length raw-count sample starting after the localization request.
   `RandomForest.predict` returns a timestamped `Classification`.
3. `resolve(classification)` creates the capped allocation plan. For an IIE-only
   request, use `resolve()` without a classification.
4. The hardware adapter applies the target and reads actual resources back.
   `complete(Allocation(cores, ways), verified_seconds)` verifies that read-back
   agrees with the plan. Only an actual verified change starts learning.
5. On collection/action failure, `cancel()` clears the pending request. It does
   not restore hardware or assume that a partially executed action succeeded.
   The owning adapter must stop, recover resources and verify recovery.

No second observation may enter while a ticket is pending. Rejected read-back
does not start learning. Neither `resolve` nor `complete` executes OS commands.
Multiple LC instances require an external allocator: this package does not
arbitrate competing application budgets, migrate cores, or reclaim allocations.

## Sampling and post-action learning

Always acquire at `engine.requested_interval_seconds`. After a verified action,
it changes to the configured learning interval. Each complete valid half-frame
contributes an IIE learning sample evaluated against the current reference.
Adjacent half-frames are duration-weighted into a normal interval before EIE,
A and the reference update. They are never added individually to the moving
reference. Invalid/gapped half-frames cannot form a pair. With an odd learning
sample count, the unfinished trailing pair is discarded when normal sampling
resumes. The reference itself is retained across an action.

When learning finishes, return to normal acquisition; IIE confirmation restarts
from zero. Later ready decisions with no control request continue smoothing
toward the same candidate. A further verified action restarts learning.

## Hardware adapters

`Backend` in `service.py` defines `collect_detection`, `collect_classification`,
`read_allocation`, `apply`, and `monotonic`. `LiasService(config, backend).step()`
connects them to the engine and frozen RF. The adapter owns perf lifecycle,
process identity, locks, event-runtime validity, complementary BE partitions,
total resource limits and cleanup. It must honor requested sampling changes.

The package has no built-in deployment command. Existing experiment collectors
and executors remain in `runtime/`; they have not been automatically rewired to
this API. The service is exercised with a fake backend in offline tests, not
claimed hardware-qualified. This avoids changing source identities associated
with published measurements during a package refactor.

## Offline observation and example

```bash
python examples/run_observer.py
lias replay examples/configs/xapian.json fixed_resource_frames.jsonl --output observed.jsonl
python -m unittest discover -s tests -v
```

Replay accepts JSONL PC frames and refuses to overwrite an existing output.
RF, suppressed and pre-ROI frames are skipped. It does not apply resource
actions, consume recorded latency, or reproduce a controller's historical
closed-loop P99. Feed fixed-allocation traces; use the API and verified action
records for a dedicated closed-loop replay. Output is recalculated by the
current configuration, which may differ from historical P99-gated references.

Tests compare default signal calculations, auxiliary A, route states, resource
requests, half-second learning and future tau updates against the existing
current-source implementation. They also compare measured PC-input replays and
the three original frozen RF exports. Parameter changes and failure cases are
tested separately. These checks do not replace Linux perf/CAT validation.
