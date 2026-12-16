# LIAS research artifact

Code, frozen models, measured source tables, and experiment snapshots for
**Quantifying Colocation Interference via Performance Counters in Multi-tenant Clouds**.

This artifact contains the experiment implementations used in the study. It is
not a production cloud service or a general-purpose deployable scheduler.
Different experiment families retain their actual code/model versions.

## Concurrent LC and mixed-BE evidence

See [the concurrency experiments](docs/CONCURRENCY_EXPERIMENTS_20261207.md) for
two-/three-LC and heterogeneous-BE measurements, limitations, and offline verification.

The [three-LC resource-control runs](data/three_lc_control_20261215/) include
original logs, effective configurations and the matching experiment code for
three request-arrival seeds.

```bash
python tools/verify_concurrency.py
```

## AMD platform validation

See [the AMD experiment and complete raw evidence](docs/AMD_PORTABILITY_20261216.md)
for twelve paired16-core Static/EIE-only/IIE-only/Lias effect runs, raw evidence
and the frozen experimental relative-reference RF. BE completed-job rates are
not QoS-gated IPC.

```bash
python tools/verify_amd.py
```

## Start here

Python 3.11 or later is recommended for the offline tools. The release checks
used Python 3.13, NumPy 2.4.3, matplotlib 3.10.8 and scikit-learn 1.8.0.

```bash
python -m venv .venv
# Activate the environment using your operating system's standard command.
python -m pip install -r requirements.txt
python tools/validate_release.py
python tools/reproduce.py
python tools/verify_models.py
python tools/check_counter_only.py
python output/BC_revision_20261124/analyze_bc.py
```

The first three analysis commands require no Docker, PMU access, SSH account,
private server, or Codex skills. New portable figures are written to `reproduced/`.
They reproduce measured source data; their layout differs from the paper PDFs.
The last command independently checks recorded B/C signals and writes analysis
tables within `output/BC_revision_20261124/`.

## Contents

| Directory | Contents |
|---|---|
| `runtime/` | Experiment entry points, model arrays, training data and configurations |
| `legacy/` | Original characterization, acquisition and RF notebooks/scripts; notebook outputs removed |
| `output/` | B/C evidence, real-BE statistics, joint-control source data, RF matrices and monitoring results |
| `data/baselines/` | The 45-run scheduling comparison tables and plot inputs |
| `data/rf_fresh/` | Independent three-application RF validation results |
| `paper_figures/` | The 20 figure assets referenced by the supplied manuscript snapshot |
| `tools/` | Portable offline reproduction, model verification and package checks |
| `provenance/` | Original file hashes and manuscript-asset identities |
| `historical_analysis/` | Unmodified original plotting scripts retained for traceability |

See [the artifact map](docs/ARTIFACT_MAP.md), [hardware reproduction guide](docs/HARDWARE.md),
[data scope](docs/DATA.md), and [known gaps](docs/KNOWN_GAPS.md).

## Version rules

The reference implementation uses application-specific counter sets, moving
reference means, EIE/IIE, dynamic upper control limits, and
on-demand RF classification. The actual
configuration and model identity for each experiment are recorded with its
source snapshot. Shared code with older directory names is a dependency, not
evidence that a later experiment used an older classifier or reference rule.
For recorded measurements, use the exact source revision identified by their
records. Updating runtime sources does not regenerate those measurements.

Online reference admission uses complete valid PC intervals and resource-action
timestamps. The current observation is evaluated against the preceding 20
accepted intervals before entering the moving window. Intervals spanning a
resource action are excluded. Application latency, completed-request reports,
and QoS targets are not inputs to the online detector or joint policy. Offline
load calibration and experimental latency/QoS evaluation remain separate.
See [the online monitoring contract](docs/ONLINE_MONITORING.md) for the API,
checks and hardware-validation scope.

Do not interpret the filenames B/C/E/F as universal section numbers. In the
experiment code, B/C can denote fixed-resource detection phases; in joint-control
experiments, B/I/C denote alternative control policies. The artifact map separates
these meanings.

Historical README/status files inside snapshots describe their original stage
of development. They are not current release status. In particular, baseline
preparation notes predate the completed 45-run comparison. Its result evidence
is in `data/baselines/` and `data/baselines_review/`.

## Publication status

Hardware experiments have not been rerun from this assembled package on a clean
machine. The original machine-specific acquisition scripts require the documented
environment and
external benchmark assets. Some original selection/figure pipelines have gaps
listed explicitly in `docs/KNOWN_GAPS.md`.

The authors must select and add the project license before describing this as
an open-source release. Third-party software retains its own terms; see
[third-party dependencies](docs/THIRD_PARTY.md). No license is inferred from
source availability.

See [the December 6 experimental data update](docs/EXPERIMENT_DATA_UPDATE_20261206.md) for additional event, classifier, joint-control, parameter and validity evidence.
# Xapian parameter data update

The [60-run parameter experiment and 30 supplementary RF controls](data/parameter_sensitivity_20261211/README.md)
are available with compact traces, RF input/output records, a run index and
SHA256 verification. The batches and their different seed ranges are documented separately.

## Completed experiment update (December 15)

See [the current experiment guide](docs/EXPERIMENT_UPDATE_20261215.md) for the six-LC baseline figures, adapted RF provenance, 48 dynamic LC/BE cases, six FM/SC paired cases and 15 sampling-interval closed loops. Reclamation and sixteen-core AMD development records are separately identified.

```bash
python tools/verify_update_20261215.py
python tools/reproduce_update_20261215.py
```
