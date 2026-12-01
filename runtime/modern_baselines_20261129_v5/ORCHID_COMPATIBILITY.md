# Orchid local adapter and fidelity record

Status: offline decision engine runnable; hardware closed loop NOT verified. No server writes or hardware workloads were performed for this integration. Upstream remains pristine at commit `1fb018442e4a962bd9cd99ea779aa53f0b79c5ec` from `https://github.com/happydayeach/Orchid` (OpenSourceOrchid redirect).

## What runs

`python check_orchid.py` executes the author's actual `Morp_LinUCB.update` and `.play`, and actual `pareto.fast_non_dominated_sort`. It exercises dual fairness/throughput UCB scores for all three resource dimensions, the author's normalized objective-gap/Pareto selection, alpha attenuation, and multiple-version selection/replacement. No replacement classifier, fake model, or hand-coded shortcut action policy is used.

The loader reads only `gen_MorpLinUCB.py` and `pareto.py`; it never imports `train.py` or `tools.py`, whose acquisition and hardware functions are incomplete. Original files are not modified.

## Explicit integration and compatibility choices

1. Six `theta.T.dot(context)` expressions return one-element arrays. The in-memory source uses `.item()` for NumPy2 scalar assignment compatibility. All UCB equations, Pareto ordering, stochastic choices and decay factors remain the author code.
2. Released `train.py` assigns challengers/proposals/scores by index into empty lists. The wrapper allocates actual lists/models before indexing; this enables the intended multiple-version branch rather than disabling it.
3. Replacement statistics are shaped `(number_of_versions,number_of_resources)`. Released `sum(axis=0)` indexes resource totals using version IDs. Wrapper reduces `axis=1` to select the challenger with the largest total votes over resources, preserving earliest tie handling. This correction is explicit, not a performance tuning decision.
4. First action is common experimental initial allocation3 cores/8 LLC ways, rather than author's equal partition initialization. Each real observation updates only the previously issued, confirmed allocation. Unmatched allocations and repeated sample IDs are rejected. Version votes select the next action; no reward from the next action is attributed before execution.
5. CPU arms are `(LC,BE)=(1,9)..(6,4)` and LLC arms `(1,19)..(12,8)`. BE always receives the full complement. No post-selection clipping changes the action or its feedback identity.
6. Current executable exposes the **CPU/LLC slice with MBA fixed100% for both workloads**. MBA bandit has one actual constant arm; this is not the full adaptive CPU/LLC/MBA evaluation. It must be named accordingly in any comparison. Fixed100/100 is CAT MBA throttling disabled, not a claim that additive bandwidth shares sum to200%.
7. Parameters retain released defaults: main alpha fairness0.08/throughput0.018, challenger0.04/0.009; both attenuation0.98; Pareto random probability0.3; multi-version begins after round40; replacement threshold15. Released entrypoint passes `num_bandit_version=3-1`, so default adapter has two challengers plus main. Tests temporarily shorten the activation/replacement thresholds to exercise those branches and are clearly synthetic.
8. The wrapper keeps a private saved Python/NumPy RNG state per instance and restores surrounding RNG states. This provides seeded reproducibility without changing the author random/Pareto tie rule or consuming request-input randomness.

## Telemetry contract and remaining author-artifact gaps

`observation(ipc,isolated_ipc,contexts,fair_reward,th_reward,reward_definition,context_definition,sample_id)` requires:

- IPC and independently obtained isolated IPC for LC/BE, preserving application identities and measurement semantics. Positive real isolated IPC is mandatory; normalized speedups are returned as `IPC_shared/IPC_isolated` for audit.
- Three explicit resource contexts, shape `(3,1,18)`, finite and nonzero, derived from actually collected features. No padding with invented18 counters, repetition of unrelated features, or replacement with CPU allocation is performed.
- Measured fairness/throughput rewards with an explicit definition/provenance. They are passed directly to author update logic. The adapter does not substitute LC P99, QoS reward, sum IPC, or a guessed fairness ratio for Orchid's objective.
- The allocation under which the sample was obtained and a unique sample ID.

Released `tools.get_now_cntx_reward` calls undefined `get_PMCs_reward_from_realtime()` and `cacul()`. Released `train.py` lists `evne=[PMCs]` as a placeholder. The concrete18 PMC selection, feature normalization/context construction, isolated-IPC acquisition, and reward acquisition are therefore **not recoverable from this released code alone**. These must be supplied from the original paper/author materials and validated on hardware before reporting an Orchid system result. Requiring explicit inputs makes the local decision engine runnable without pretending that its hardware collector exists.

## Checks and limits

`check_orchid.py` produces `orchid_offline_identity.json`: source/adapter hashes, tested checks, and an18-round synthetic trace. It checks exact author regression-matrix update, correct previous-action feedback, legal budgets, deterministic identical traces, unchanged external RNGs, and actual multi-version creation/replacement. The synthetic values do not establish hardware performance, model quality, an18-PC selection, or measured IPC references.

Example contract:

```python
policy = Orchid(seed=7601)
allocation = policy.action()  # apply and verify through common executor later
obs = observation(real_ipc, independent_ipc, measured_contexts,
                  measured_fair_reward, measured_throughput_reward,
                  recorded_reward_definition, recorded_context_definition,
                  unique_interval_id)
record = policy.observe((allocation['cores'], allocation['ways'], 100), obs)
next_allocation = record['next_action']
```

This is a local integration artifact. The paused VII.E legacy comparison and other server experiments are unchanged.

## JSON replay entry point

`python orchid_adapter.py orchid_synthetic_trace_input.json --output orchid_replay_output.json`

The supplied input is explicitly synthetic and generated by `check_orchid.py`, not a hardware trace. For real collected replay, the JSON root has `settings` (optional constructor settings) and `observations` (ordered list). Each observation contains `measured_allocation:[lc_cores,lc_ways,100]`, `ipc:[lc_ipc,be_ipc]`, `isolated_ipc:[lc_alone_ipc,be_alone_ipc]`, `contexts` (3×1×18 numbers), `fair_reward`, `th_reward`, `reward_definition`, `context_definition`, and unique `sample_id`. The recorded allocation must equal the last requested action; trace disagreement fails explicitly instead of assigning feedback to a different action. Output records all updates, version proposals/votes and next actions, with hardware verification remaining false. Existing hardware traces from a different policy generally cannot be treated as on-policy Orchid trajectories; use them only when the explicit action-pairing checks pass.
