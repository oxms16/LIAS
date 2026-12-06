# LIAS standalone algorithm package

Portable implementation of counter-only interference detection and joint CPU/cache
decisions for *Quantifying Colocation Interference via Performance Counters in
Multi-tenant Clouds*. Version 0.1.0, packaged December 6, 2026.

This entire directory can be copied to another machine. It contains the algorithm,
three frozen RF models, configurations, examples, tests and provenance. No sibling
research repository, Docker, perf, sklearn or matplotlib is needed for these steps.

## Install and run

Use Python 3.11+ and run from this directory. Create and activate a virtual
environment first if desired (`python -m venv .venv`).

```bash
python -m pip install .
python -m lias validate-config examples/configs/xapian.json
python examples/run_observer.py
python examples/run_service.py
python -m unittest discover -s tests -v
```

Installation requires NumPy and setuptools; an offline environment must provide
these in advance. The service example prints verified simulated resource actions
and a completed threshold-learning epoch. It uses synthetic IIE inputs and an
in-memory backend. The observer example exercises signals without actions.
Neither example measures hardware performance or reproduces paper P99 values.

The source ZIP/folder is the complete delivery, including configurations, models
and tests. `pip install .` installs the Python library and CLI; keep this folder
to access its example assets. Do not expect models or examples in the installed
library wheel.

## Use your own inputs

```python
from lias import LiasConfig, LiasEngine

config = LiasConfig.load("examples/configs/xapian.json")
engine = LiasEngine(config)
# sample contains scaled counter rates, complete/valid flags and monotonic times.
# result = engine.observe(sample)
```

Provide detection rates in native units per second. A ticket requiring RF needs
a fresh, independent full normal-length sample of raw counts in the configured
feature order. Resolve the ticket, apply its target through your own resource
adapter, read actual resources back, and call `complete`. See
[the algorithm guide](LIAS_PACKAGE.md) and [the backend contract](docs/BACKEND.md).

Always honor `engine.requested_interval_seconds`. Missing counters are not zero.
Online latency, request rate and QoS targets are not detector inputs. Each
application requires its own engine. A multi-application allocator must enforce
global budgets, ownership and complementary partitions outside this package.

## Contents and configuration

* `lias/`: importable engine, signal calculations, controller, frozen RF and CLI.
* `examples/configs/`: Xapian, Moses and Img-dnn settings, with local model paths.
* `models/`: original NPZ arrays and their original model identity metadata.
* `tests/`: independent engine/interface checks and 300 frozen RF regression vectors.
* `provenance/`: algorithm origins and a byte-level payload manifest.

Model paths resolve relative to the JSON file. SHA256 pins the original model;
relocating a pinned configuration does not change its fingerprint. Example tau
values come from the December 5 counter-only calibration replay described in
`examples/config_origins.json`. New hardware or counter sets require matching
calibration and validation before performance claims.

## Verification scope and provenance

The full research repository retains the original 18 migration/integration tests,
historical implementations and measured inputs. This standalone bundle contains
the portable subset plus model-regression and distribution-integrity checks.
The reference RF outputs are generated with the archived inference implementation,
not with the new wrapper. The integrity check detects missing or changed payload
files; after intentional edits, regenerate the manifest with the repository builder.

This bundle does not provide a qualified Linux perf/CAT adapter or reproduce
historical closed-loop results. The full experiment artifact is available at
[TPDS_interference](https://github.com/oxms16/TPDS_interference).
Source paths in provenance and model metadata identify historical origins; they
are not runtime dependencies of this folder.

License selection remains pending. See [NOTICE.md](NOTICE.md); no license grant
is inferred from publication of this source.
