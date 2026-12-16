# Completed experiment update (2026-12-15)

This additive update publishes the completed experiments listed below. Historical
measurements, models and figure assets remain available under their original
paths. No hardware experiment was run to prepare this update.

| Experiment | Published location | Identity and scope |
|---|---|---|
| Six-LC baseline comparison | `data/baseline_comparison_six_lc_20261215/` | Six applications x five methods, combined request-rate changes and CPU/cache/memory contention; single declared arrival seed 7601. Two Lias traces/rows use the separately frozen adapted RF models described below. |
| Dynamic LC and BE control | `data/dynamic_lc_be_20261215/` | Completed 48-case batch: 45 LC cases and three real-BE cases. Original server identity: `online_lc_be_20261214`. |
| FM-only versus FM+SC | `data/be_fm_sc_paired_20261215/` | Six cases: two conditions x three matched seeds. Original server identity: `be_sc_paired_20261215`. |
| Sampling interval, closed loop | `data/sampling_interval_closedloop_20261215/` | 15 formal cases: five intervals x three seeds. Original server identity: `sampling_closedloop15_20261215_v2`. |
| Resource reclamation development | `data/resource_reclamation_development_20261215/` | Original trajectory and 30s/15s and 10s/5s reclamation comparisons. Development evidence, separate from the published original resource-allocation figure. |
| Sixteen-core AMD development | `data/amd_sixteen_core_development_20261215/` | Nine fixed-resource qualification cases, 4,031,999 requests. This is not a new formal Static/IIE-only/Lias policy comparison. The current completed16-core four-policy effect comparison supersedes the older four-core AMD main result; see [the current AMD guide](AMD_PORTABILITY_20261216.md). |

## Figures and metrics

The three supplied current PDFs are under `paper_figures/current_20261215/`:

| Descriptive filename | Manuscript filename used when supplied |
|---|---|
| `baseline_latency_six_lc.pdf` | `figure13.pdf` |
| `baseline_qos_be_instruction_throughput_six_lc.pdf` | `figure14.pdf` |
| `baseline_resource_allocation_xapian.pdf` | `figure15_qps_external_darker.pdf` |

The figure labels use **Orchid**, without an asterisk. Orchid uses the authors'
decision components, with contexts and rewards constructed from measured
application states. Removing the label marker changes no experimental result.

The baseline metric table retains both QoS-gated cumulative IPC and QoS-gated
instruction throughput in GIPS (billions of instructions per second). The current
baseline PDF plots GIPS. These are instruction metrics, not completed-input
application throughput. Its QoS violation ratio counts violating periodic P99
reports. Full-request P99 is a separate metric.

For real BE tasks, report FM throughput in transactions/s and SC throughput in
points/s, using successful work units divided by each task's wall time. The
sampling batch instead reports stress-ng bogo ops/s (real time), without QoS
gating. It lacks per-worker instruction/cycle traces for the baseline figure's
QoS-gated IPC calculation. `corrected_metrics.json` is the current sampling
summary; `original_analysis.json` is retained as historical analysis and must not
be used to relabel LC completed requests/s as BE throughput.

## Model and run provenance

The six-application baseline table changes only the Img-dnn/Lias and SPECjbb/Lias
rows relative to `prior_inputs/`. The matching latency traces change with those
rows; the other 28 application/method pairs retain their supplied observations.
The adapted RF files have SHA256 identities:

| Application | Native model SHA256 |
|---|---|
| Img-dnn | `d4f4f844f447e403f71cf32dd0097b91d03e351e1b3b42bdd356cf580ff77951` |
| SPECjbb | `735b0fd882d0fab9dbfa7e9774119ce65716c85010c9b04787df358b8d5a6f49` |

The original model versions and prior rows are retained. The replacement closed
loops do not constitute a complete rerun of all 30 baseline combinations. The
resource-allocation PDF uses the original Xapian trajectory; it does not depict
the reclamation development candidates.

## Archive contents and reproduction

`runtime/completed_experiments_20261215/original_sources.tar.gz` contains exact
server source, configuration and model files from the experimental directories
and their shared dependencies. `member_sha256.json` identifies every member.
`original_analysis_sources.tar.gz` retains the local analysis entrypoints.
Source snapshots retain original comments, messages and machine paths, including
original-language text; the public guide and offline entrypoints are in English.
Archived acquisition scripts target the original Linux environment and should
not be executed as an offline verification step.

Each experiment's `original_evidence*.tar.gz` archives contain the retained original
measurement and review files, including binary latency records and perf records
where available in the local archive. Excluded files are benchmark input assets,
application binaries, bytecode, process locks/PIDs and transient files. Larger
families are split into numbered archives to stay below GitHub's file size limit. In
particular, the repeated FM input dataset is not redistributed. The two adapted
baseline loops' locally available evidence consists of recorded signals, worker
counters, summaries and review receipts; it is not a full raw-perf/latency export
for all 30 plotted baseline combinations.

Earlier attempt records retain their original subdirectories and status values.
For the dynamic batch, the archive-root `batch_status.json` records the completed
48 cases; nested `attempts/` status files describe earlier execution stages.

`provenance/experiment_update_20261215.json` records SHA256 identities for the
publication files and retained archive members. Source paths and run names are
preserved for traceability. The public topic names do not change original batch
identities. Model pickles are historical artifacts; offline checks do not load
them.

```bash
python tools/verify_update_20261215.py
python tools/reproduce_update_20261215.py
```

The first command verifies exported bytes, all retained archive member hashes,
source inventory, run counts and consistency of baseline tables and latency
traces. It independently recomputes paired real-BE throughput and sampling
periodic violation ratios from the recorded summary inputs. It does not claim a
fresh independent replay of every raw perf stream. The second command generates
portable baseline plots from the published CSV inputs under `reproduced/`; the
supplied paper layouts remain available as PDFs.

The local manuscript still contains some earlier three-application baseline
descriptions. This update maps supplied figure assets and experimental evidence;
it does not revise or approve manuscript wording.
