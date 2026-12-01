# S0/S2/S3/S4 tau smoothing and ratio-step experiment

Updated2026-11-07. **All24evaluation trials completed and passed remote re-audit and local numerical replay.** Run:`eval_20261106_O4pr956Y`;6048000measurement requests,43actual actions,3083formula frames,3565policy observations. Resources restored;819archive files and13runtime source identities matched. [正式结果与全部IIE/τ图](../../revision准备/实验记录/20261107_动态τ与倍数增核四组结果.md), [四组方案](../../revision准备/16_IIE动态τ与倍数增核四组方案_20261106.md), [原启动交接与预检图](../../revision准备/实验记录/20261106_动态τ与倍数增核运行交接.md). Completed18prior trials and this24trial dataset stay frozen. Commands below record the completed procedure;do not rerun the batch.

All policies retain initialmu0. S0 keeps tau0. S2 fits20post-transition valid frames and replaces tau with linearQ95. S3 uses the same fitting rule and beta0.5:publish one half-step at fitting completion,then test each future valid frame against its previously published tau and publish the next half-step toward the fixed candidate. On a new action,freeze trigger tau and start a fresh epoch. S0/S2/S3 request+1core. S4 has S2's tau rule and round-half-up(IIE_trigger/tau_trigger) CPU increments,with no independent per-action cap;only the remaining total budget clamps the step. Initial3/max6cores,fixed8ways,10threads,16GiB,NUMA0,noBE/noRF,no shrink.

```powershell
python experiments/iie_tau_steps_20261106/check_tau.py
python experiments/iie_tau_steps_20261106/run_batch.py --phase evaluation --describe
```

24evaluation trials:2loads×4strategies×3fresh seeds1301/1302/1303;6048000measurement requests plus216000warmup. Separate8case hardware check uses1351 and identical duration. Each policy owns its physical application,counters,actions and P99. Near-balanced cyclic order,not full4position balance per load with3seeds.

Deployment and qualification are complete in `/home/zhaoanbang/lias_revision/iie_tau_steps_20261106`. The completed8case check is `checks/preflight_20261106_v1`:2016000measurement requests,72000warmup,15actual actions,1033formula frames and1193policy observations. Resource restoration passed. The local archive recheck matched275data files and13runtime sources and repeated raw request/clock/formula/policy/action audits. S4physically used3->5at1800and3->6at3000; S3exercised future smoothing and continued scaling at both loads. These checks validate execution,not final strategy ranking.

Qualification SHA256:`036e552f7e3d4e45b412af62aa4f3d42e201f3d5c8e79377088be0f2b0f1e185`. To inspect readiness without starting a batch:

```bash
/home/yfqiao/miniconda3/bin/python verify_ready.py
```

For provenance only,the qualification procedure was as follows;do not repeat the completed8case check. It required a fresh absolute `new_check_output` chosen by the operator:

```bash
python_bin=/home/yfqiao/miniconda3/bin/python
"$python_bin" check_tau.py
"$python_bin" run_batch.py --phase preflight --execute --out "$new_check_output"
"$python_bin" audit_batch.py "$new_check_output" --out "$new_check_output/read_only_audit.json"
"$python_bin" analyze_tau.py "$new_check_output"
"$python_bin" verify_ready.py --qualify "$new_check_output"
```

Define `new_check_output` as a fresh absolute path before running. Qualification requires all8physical paths,a complete fit for each adaptive load,S3future smoothing at both loads,and an actual S4multi-core action. It does not select favorable QoS or force final cores. All attempts retained;no automatic retry.

The user started the now-completed24trial batch with:

```bash
tmux new -s tpds_taustep_1106
cd /home/zhaoanbang/lias_revision/iie_tau_steps_20261106
bash run_all.sh
```

It checks sources,calibration,previous12+12+18completed datasets,idle state and qualification,then sequentially runs24trials,audit andplots. Expected duration65-85minutes. `bash status.sh` reads progress;`latest_run.txt` points to the output root. Success prints `DONE:24 independent S0/S2/S3/S4 physical trials.` Existing experiment locks and restoration are preserved. No CPU-utilization gate is added;decisions use PC-based IIE,current tau andallocation only.
