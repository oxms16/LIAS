# AMD16-core effect evaluation

This is the current AMD experiment. It replaces the earlier four-core AMD result
at the public entrypoint; the earlier release remains in Git history (commit
99634f715dfc61cfe7ddeaf4d4d31555dde92a4d). The canceled QoS-gated BE IPC rerun is
not included as a result.

## Verify offline

```bash
python tools/verify_amd.py
```

The verifier extracts archives into ignored `reproduced/`, checks original file
hashes, all latency identities/counts/P99, raw perf event values, moving references
and IIE, CPU budgets and two-core steps, threshold quantiles, relative RF inputs,
portable-versus-sklearn inference, and completed FM logs. It launches no workloads
and needs no SSH, root access or resctrl changes. Install repository requirements.

## Setup and version

AMD EPYC7K62, sixteen physical cores within one NUMA node and four L3 domains;
one logical CPU per physical core. Each domain has sixteen ways. LC/BE start with
eight cores each and eight ways per domain. LC can expand in two-core increments
to twelve cores and twelve ways per domain, drawing from the fixed budget.
All three full-Lias runs actually finish at ten cores/twelve ways, not twelve cores.

Xapian uses sixteen threads and 36,000 warm-up requests. Target rate rises from
3,600 to 8,100 QPS at measured second 65. Nominal formal duration is 600 s, with
4,567,500 requested measurements per run; overloaded execution can take longer.
At second 45, four two-thread freqmine jobs start and replenish continuously,
each processing 250,000 transactions with support 11,000.

Static(S), external/EIE-only(B, including the same auxiliary A), IIE-only(I),
and full Lias(C) use paired seeds 6801/6802/6803 in rotated orders SBIC/BICS/ICSB.
Four earlier 120 s technical checks with seed 6809 are archived separately and do
not enter the three-run table.

This effect batch freezes the experimental relative-reference RF trained once
on the 2571 paired-development frames from seeds 6741/6742 (100 trees, seed 42,
class-balanced weights). Its ten event RATES use abs((rate-mu_RF)/mu_RF), with
zero-reference inputs mapped to0. mu_RF is the first 20 valid same-process normal
ROI intervals, frozen within the run; BE starts later. EIE/IIE retain their
separate previous 20-valid-frame moving reference without a P99 admission gate.
This classifier variant has NOT passed the broad independent classification
acceptance gate; effect results are not an independent classifier accuracy proof.
Initial tau=0.10641201137027867. Post-action IIE learning uses ten valid 0.5 s
samples, linear P95 and beta 0.5, returning to 1 s monitoring.

## Results

Values are medians of three run-level values.

| Scheme | LC P99(ms) | Requests over10ms(%) | BE completed-job rate(transactions/s) |
|---|---:|---:|---:|
| Static |63095.97|94.79|1330.57|
| EIE-only(+A) |7888.90|94.74|1303.01|
| IIE-only |39.25|2.30|1012.92|
| Lias |11.95|1.12|999.88|

Lias P99 is 17.03/8.44/11.95ms: one of three runs meets the whole-run 10 ms target.
Same-seed P99 improvements over IIE-only are 73.77/78.50/27.96%; completed-job
rate reductions are 0.90/0.60/1.98%. Do not confuse medians of paired ratios with
ratios of group medians.

**The BE column is NOT QoS-gated and is NOT aggregate parallel throughput.**
For every fully completed job calculate 250000/full wall seconds; take its median
within a run, then the median across runs. Four in-flight jobs at each run's end
are explicitly right-censored and excluded from complete-job rates. This can
produce completion-selection effects. Per-interval BE instructions/cycles were
not collected in this batch; the original paper's QoS-gated cumulative IPC cannot
be reconstructed from these whole-job durations. No QoS-gated IPC result is
claimed. Earlier canceled supplementary collection contributes no measurements.

## Artifacts

- `data/amd_portability_20261216/raw/`: all 16 measured run archives plus batch
  records, including raw latency/perf, reports, frames, actions, RF inputs and
  references/probabilities, CPU traces, complete BE logs and censoring metadata.
- `RF_training_phase_vectors.json`: the2571 exact paired-development RF inputs;
  these are training/development rows, not independent classification test data.
- `verification.json`, `formal_results.csv`, `raw_hashes.json`, `archives.json`:
  independent offline checks, all twelve outcomes, and original identities.
- `runtime/amd16_effect_20261215/`: exact frozen source manifest, owned native
  wrappers, model and arrays. Hardware paths and Chinese historical handoff text
  are preserved as provenance. Raw benchmark programs/datasets are not redistributed.

Runtime snapshots are not turnkey commands for an arbitrary machine. Hardware
reruns require original hashed benchmark assets, matching topology/AMD events,
administrator-controlled private cgroups/resctrl and path configuration. The
offline verifier does not execute hardware scripts. ARM/software-only cache
isolation and successful all-platform QoS guarantees are not established here.
