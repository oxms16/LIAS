# LIAS research artifact

Code and measured evidence for **Quantifying Colocation Interference via
Performance Counters in Multi-tenant Clouds**.

## Use the algorithm

For an independent delivery, download [the complete LIAS source ZIP](standalone/lias-0.1.0.zip).
It includes the algorithm, three frozen RF models, configurations, examples,
portable tests and documentation. Extract it elsewhere and follow its README.
See [standalone delivery](standalone/README.md).

For development in this repository (Python 3.11+):

```bash
python -m pip install -e .
python -m lias validate-config examples/configs/xapian.json
python examples/run_observer.py
python -m unittest discover -s tests -v
```

Maintain `src/lias/` as the single algorithm source. Rebuild the independent
folder and ZIP when code, configuration or delivery templates change:

```bash
python tools/build_standalone.py --archive standalone/lias-0.1.0.zip
```

## Five categories

| Category | Locations | Purpose |
|---|---|---|
| Algorithm | `src/lias/`, `examples/`, `tests/`, `standalone/` | Reusable monitoring/control API and complete standalone delivery |
| Experiments | `runtime/` | Formal experiment implementations, configurations, frozen models and archived historical sources |
| Data and results | `data/`, `output/`, `paper_figures/` | Measured evidence, statistics and the 20 manuscript figure assets |
| Analysis and reproduction | `tools/`, analysis scripts in `data/` and `output/` | Recalculate results, verify models and reproduce source-table figures |
| Documentation and provenance | `docs/`, `provenance/` | Environment, usage, experiment-to-result mapping and source identities |

The [layout guide](docs/REPOSITORY_LAYOUT.md) explains the retained material and
removed duplication. The [artifact map](docs/ARTIFACT_MAP.md) maps paper topics
to experiments. Every tracked file is categorized in
`provenance/repository_inventory.json`.

Early notebooks and old plotting scripts are preserved in
`runtime/history_sources.tar.gz`. Restore their original paths only when needed:

```bash
python tools/restore_history.py
```

## Verify and reproduce results

Install analysis dependencies, then run from the repository root:

```bash
python -m pip install -r requirements.txt
python tools/verify_layout.py
python tools/validate_release.py
python tools/verify_models.py
python tools/verify_experiment_data.py
python tools/check_counter_only.py
python tools/reproduce.py
python output/BC_revision_20261124/analyze_bc.py
```

These commands do not launch hardware workloads. Portable plots and recomputed
B/C statistics go to ignored `reproduced/`, preserving the published result files.
Its 60-run evidence is read directly from `BC_evidence.json.gz`; the duplicate
plaintext file is omitted. Existing figures are measured-data artifacts, not
new experimental results. Read [data scope](docs/DATA.md),
[models](docs/MODELS.md) and [the December 6 data update](docs/EXPERIMENT_DATA_UPDATE_20261206.md).

## Experimental identity and limits

Different experiment families retain their actual code/model versions. Use the
source revision identified by each measurement, rather than substituting the
latest core or classifier. B/C detection phases differ from B/I/C control modes;
B control includes auxiliary A and is not a strict historical EIE-only ablation.

Online LIAS consumes valid, complete PC intervals and verified resource-action
timestamps. Latency, request reports and QoS targets are not online detector or
joint-policy inputs. Offline calibration and performance evaluation are separate.
See [the monitoring contract](docs/ONLINE_MONITORING.md) and
[algorithm guide](docs/LIAS_PACKAGE.md).

This is a research artifact, not a qualified production scheduler. The unified
core is offline-tested; historical Linux drivers have not been switched to it.
Hardware reruns require the documented environment and external benchmark assets.
See [hardware requirements](docs/HARDWARE.md) and [known gaps](docs/KNOWN_GAPS.md).
Not every original raw request/perf file or profiling input is included.

Project license selection remains pending. Source availability does not imply a
license grant. Third-party dependencies retain their own terms; see
[third-party attribution](docs/THIRD_PARTY.md).
