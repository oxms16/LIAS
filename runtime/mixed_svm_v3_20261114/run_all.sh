#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
exec 9>workflow.lock
flock -n 9 || { echo 'Mixed SVM workflow active'; exit 1; }
export PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python_bin=/home/yfqiao/miniconda3/bin/python
[[ -n ${TMUX:-} && -f experiment_started.json ]] || { echo 'Use bash start.sh'; exit 1; }
"$python_bin" verify_ready.py --require-smoke
if [[ -f completion.json ]]; then echo 'This phase already completed; inspect status.'; exit 0; fi
"$python_bin" check_offline.py
mkdir -p runs
job_dir=$(mktemp -d "$PWD/runs/mixed_svm_20261114_XXXXXXXX")
printf '%s\n' "$job_dir" > latest_run.txt
"$python_bin" run_batch.py --phase evaluation --out "$job_dir/data" --execute 2>&1 | tee "$job_dir/run.log"
"$python_bin" audit.py "$job_dir/data" --live --out "$job_dir/data/read_only_audit.json"
"$python_bin" analyze.py "$job_dir/data" --out "$job_dir/data/analysis"
"$python_bin" verify_ready.py --evaluation "$job_dir/data"
printf 'DONE:24 fixed-resource runs; official sklearn model verification follows locally. Output:%s\n' "$job_dir"
