# Hardware reproduction

## Environment

Acquisition and resource-control code targets Linux, Docker, perf, Intel CAT/pqos,
the recorded Intel Xeon E5 v4 CPU topology, PMU event names and benchmark layouts.
The offline analysis tools are portable; hardware acquisition is not validated
on Windows, AMD or ARM. Native sklearn model files retain their original library
version identity; portable forest arrays avoid using a new fitted model during
inference.

Prepare TailBench v0.9 and its request inputs, PARSEC workloads (FM/SC/FA),
stress-ng, perf, pqos/CAT support and the required privileges on a dedicated test
machine. Source snapshots reference the original container names, image digests,
input paths, CPU IDs, NUMA/socket topology and LLC geometry. These are provenance
values, not credentials or portable defaults. Do not silently relax identity
checks to run a different asset under the old identity.

The source bundle omits third-party benchmark executables, images and inputs.
Rebuild or obtain them from their providers. The app/config JSON and backend
source document expected commands, input identities and work units. Original
TailBench wrappers and reporting format also need matching installation.

## Entry points

* B/C detection, native-BE E and monitoring F: start with
  `runtime/paper_remaining_20261124_v12/paper_remaining_20261123/README.md`,
  `run.py`, `backend.py`, `applications.json`, `vendor_identity.json` and
  `existing_calibration_registry.json`. Versions v8/v10 are preserved because
  measured results used multiple qualified snapshots.
* Mixed-cause B/I/C control: `runtime/moving_ref_rf_bic_20261123/run_batch.py`
  and `integration_protocol.json`; cache/memory extension is separate.
* New RF test: `runtime/d_rf_adaptation_20261128_v1/fresh_D36_protocol.json`,
  `d_recognition_retest.py`, `prepare_native_models.py`, `candidate_source/`.
* Scheduling comparisons: `runtime/modern_baselines_20261129_v5/system_engine.py`,
  `baseline_policy.py`, `modern_policy.py`, `telemetry_mapping.py` and
  `candidate_matrix.json`. The Orchid and OSML+ adapters expose explicit changes
  in their COMPATIBILITY documents. Preparation-stage status files are historical.

Read `--help` and the per-snapshot protocol before using an execution entry.
Plan/preflight and technical-qualification stages must precede new evaluation
runs. Preserve source, model, input, resource and seed identities together.
Use a new output directory; do not overwrite included measured evidence.

## Scope of verification for this release

Assembly checks parse the Python source and verify file identities, offline
tables and model exports. They do not execute Docker/perf/pqos, change resource
partitions, or reproduce a hardware performance claim. Adapting machine paths or
topology creates a new deployment identity and requires separate qualification.
