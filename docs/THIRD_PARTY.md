# Third-party dependencies and attribution

The artifact depends on NumPy, matplotlib, scikit-learn, joblib and threadpoolctl.
They are installed through the package manager and are not vendored here.
Linux perf, Intel PCM/pqos/CAT, Docker, TailBench, PARSEC and stress-ng retain their
own distribution and usage terms. Benchmark binaries, containers and inputs are
not included.

Baseline adapters reference these upstream identities recorded in the source:

* OSML+ from `Sys-Inventor-Lab/AI4System-OSML`, commit
  `bd0eaa480a6a8bb67100f479dbd612fd5d0ce189`, specifically the E5-2697v4 OSML+
  branch directory. The adapter expects it below
  `runtime/modern_baselines_20261129_v5/upstream/AI4System-OSML/`.
* Orchid from `happydayeach/Orchid`, commit
  `1fb018442e4a962bd9cd99ea779aa53f0b79c5ec`. The adapter expects `pareto.py`
  and `gen_MorpLinUCB.py` below
  `runtime/modern_baselines_20261129_v5/upstream/Orchid/`.

Acquire exact upstream commits separately. Read their licenses/permission terms
before redistribution. The included OSML+ arrays are exported pretrained author
weights, not models trained by LIAS; their identity and conversion are recorded
in `osml_plus_models/identity.json` and `OSML_PLUS_COMPATIBILITY.md`. Permission
for publishing these derived weights still needs author review. If not cleared,
omit the arrays and provide the conversion route instead; never substitute
random weights while retaining the original identity.

See the two COMPATIBILITY.md files for frozen-evaluation choices, CPU/LLC slices,
telemetry acquisition assumptions and adaptation differences. Synthetic adapter
fixtures are checks, not measured system results.
