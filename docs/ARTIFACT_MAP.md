# Manuscript-to-artifact map

The manuscript source used for this assembly is identified by SHA256 in
`provenance/manuscript_assets.json`. This map uses figure filenames rather than
potentially changing rendered figure numbers.

| Paper topic / asset | Main source / evidence | Scope |
|---|---|---|
| EIE/IIE moving references and EWMA/UCL | `runtime/moving_ref_rf_bic_20261123/moving_signals.py`, `signals_live.py` | Original experiment implementation |
| Joint decisions and post-action tau | Same directory, `controller.py`, `case_engine.py`, `sampling.py`, `actor.py` | Preserves observed control/learning rules |
| Self-contained vendor form of those mechanisms | `runtime/paper_remaining_20261124_v12/paper_remaining_20261123/vendor/` | Used by remaining B/C/E/F experiments |
| Fixed-resource EIE/IIE detection | `runtime/paper_remaining_20261124_v8`, `_v10`, `_v12`; `output/BC_revision_20261124/` | 60 completed runs, five apps; Login is separate |
| Login EIE detection | `runtime/login_B_20261128_v1/` | Separate version; do not merge its identity with earlier 60 runs |
| PC selection and calibration | Paper-remaining `login_selection.py`, `selection_config.json`, `calibrate.py`, `feature_sources.json`; original `legacy/test_inter/RF/` | Login selector is a later explicit implementation, not recovered original selection for every app |
| `RF_six_lc_row.pdf` | `output/D_RF_sixLC_row_20261128/source_data.json`, `source_counts.csv` | Six confusion matrices; Xapian displayed subset has 402 inputs, not pooled 2813 |
| RF training for Xapian/Moses/Img-dnn | `runtime/hyperparameter_source_20261130/models/*/training_dataset.npz`; `runtime/rf_return_20261122/` | Frozen system RF models; 1206/153/384 training rows |
| Adapted RF for Masstree/Specjbb/Login | `runtime/d_rf_adaptation_20261128_v1/models`, `native_models`, `candidate_source`, `protocol.json` | 120 training rows per app; new D36 results in `data/rf_fresh/` |
| Joint B/I/C experiments and `fig16_compact.pdf` | `runtime/moving_ref_rf_bic_20261123`, `moving_ref_rf_cachemem_20261123`; `output/figures/bic90_fig13_style`, `fig16_compact_20261128` | Source archive covers 126 runs; main common comparison uses 108, as recorded |
| Real FM/SC/FA comparisons | Paper-remaining snapshots; `output/e_revision_20261124/real_be54_statistics.json` | 54 real-BE runs; raw request/perf files not all included |
| `figure13.pdf`, `figure14.pdf`, `figure15.pdf` | `runtime/modern_baselines_20261129_v5/`; `data/baselines/` | 45 runs, one declared arrival seed, 3 apps × 3 scenarios × 5 methods |
| `overhead_six_lc_current.pdf` | `runtime/six_lc_df_20261124_v1`, paper-remaining snapshots; `output/F_overhead_revision_20261125/` | Six apps, 54 runs across off/EIE/full; request-distribution summaries included |
| Historical parameter figure | `output/hyperparameters_20261128/` | Historical summary observations; not the Nov 30 prospective experiment |
| New parameter implementation | `runtime/hyperparameter_20261130`, `hyperparameter_source_20261130` | Code/protocol only unless independent completion evidence is supplied |
| Original characterization, RF feature ranking, collection overhead, knee scans | `legacy/test_inter`, `legacy/inter_pcm`, `legacy/perf_metrics`, `legacy/data_qps_lat`, `legacy/data_tailbench_lats` | Source notebooks/scripts retain original path dependencies; no claim of complete raw-data packaging |
| System/selection/venn diagrams and other older figures | `paper_figures/`, `provenance/manuscript_assets.json` | PDF assets included; editable diagram originals and some exact generation pipelines not recovered |

Original snapshots are organized by experimental provenance rather than rewritten
into one supposed system version. Never replace frozen models or input lists in
one result family with the latest files from another family.

See [the December 6 experimental data update](EXPERIMENT_DATA_UPDATE_20261206.md) for additional event, classifier, joint-control, parameter and validity evidence.

Concurrent LC and heterogeneous BE detection evidence: see [the experiment guide](CONCURRENCY_EXPERIMENTS_20261207.md), `data/concurrency_20261207/`, and the two corresponding runtime directories. This fixed-allocation evidence is separate from the closed-loop B/I/C and real-BE studies.

## AMD platform evidence

The twelve formal 16-core AMD Xapian+freqmine effect runs, four technical runs,
complete traces and frozen experimental RF are described in [AMD platform validation](AMD_PORTABILITY_20261216.md).
This replaces the earlier four-core main dataset. BE completed-job rates are not QoS-gated IPC.
Offline entrypoint: `python tools/verify_amd.py`.

## December 15 completed experiments and current figures

The [December 15 update](EXPERIMENT_UPDATE_20261215.md) maps the supplied current six-LC baseline figures to descriptive names in `paper_figures/current_20261215/`. Historical figure paths above remain unchanged. It also maps dynamic LC/BE, FM/SC pairs, sampling closed loops, and separately identified development evidence to topic-named data directories and exact archived sources.
