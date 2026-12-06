# Known gaps and release boundaries

1. **License choice is pending.** The assembly does not grant a license on behalf
   of all code owners. Add the agreed license before claiming an open-source
   release. Project permission does not replace third-party permissions.
2. **No clean-machine hardware validation.** Experiment snapshots use existing
   Docker assets and absolute paths. The artifact is not a turnkey cloud system.
3. **Original selection completeness.** The original per-app IIE MI/RF/clustering
   pipeline was not fully recoverable from the older workspace. A later Login
   implementation is included but does not establish how every historical set
   was originally selected. Frozen counter lists remain inspectable.
4. **Original figure completeness.** All 20 active manuscript PDF assets are
   included, but editable drawing sources, the exact old four-panel knee plot
   generator and some original figure data remain unavailable in this assembly.
   Older RF multi-model comparison numbers should not be claimed reproduced
   simply because RF training code is present.
5. **Historical parameter snapshot.** `hyperparameter_source_20261130/source_files.json`
   lists `audit.py` and `start_technical.sh` that were absent from the source
   directory retrieved. The implemented parameter pipeline is supplied, but this
   snapshot must not be advertised as a fully self-contained qualified run pack.
6. **External baselines.** Upstream Orchid and OSML+ repositories are not bundled.
   The frozen adapters require their exact upstream files, and exported OSML+
   weights retain upstream provenance. Read THIRD_PARTY.md. Preparation READMEs
   predate completed comparisons and should not be treated as current evidence.
7. **Raw data.** The repository is sufficient for the documented offline checks
   and source-table reproduction. It does not contain every raw request/perf file
   or all original profiling inputs.
8. **Historical plot scripts.** The original `historical_analysis/` files are
   retained unchanged in `runtime/history_sources.tar.gz` and restored with
   `python tools/restore_history.py`. They may refer to local QA tools or
   unavailable historical layouts.
   Use `tools/reproduce.py` for the tested portable plotting entry.

These are source/packaging findings, not new experiments or changes to the paper.
