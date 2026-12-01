#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
exec 9>workflow.lock
flock -n 9 || { echo 'Another IIE tau-step workflow is running.'; exit 1; }
export PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python_bin=/home/yfqiao/miniconda3/bin/python
"$python_bin" verify_ready.py
mkdir -p runs
job_dir=$(mktemp -d "$PWD/runs/eval_20261106_XXXXXXXX")
printf '%s\n' "$job_dir" > latest_run.txt
printf 'IIE tau-step output: %s\n' "$job_dir"
trap 'result=$?; if (( result != 0 )); then printf "STOPPED: exit=%s; retain every attempt; no automatic retry.\n" "$result"; fi' EXIT
"$python_bin" run_batch.py --phase evaluation --out "$job_dir/evaluation" --execute 2>&1 | tee "$job_dir/evaluation.log"
"$python_bin" audit_batch.py "$job_dir/evaluation" --out "$job_dir/evaluation/read_only_audit.json"
"$python_bin" analyze_tau.py "$job_dir/evaluation"
printf 'DONE:24 independent S0/S2/S3/S4 physical trials. Output directory: %s\n' "$job_dir"
