#!/usr/bin/env bash
set -Eeuo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
task_python=/home/yfqiao/miniconda3/bin/python
export PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
"$task_python" verify_sources.py
exec 9>workflow.lock
flock -n 9 || { printf 'A continuation is already running.\n'; exit 1; }
mkdir -p runs
task_out=$(mktemp -d "$PWD/runs/resume_20261103_XXXXXXXX")
printf '%s\n' "$task_out" > latest_run.txt
exec > >(tee -a "$task_out/runner.log") 2>&1
task_success=0
finish() {
 task_exit=$?
 if (( task_success == 1 && task_exit == 0 )); then
   printf 'DONE:5carried+19new cases; original failed attempt retained.\n' | tee "$task_out/DONE.txt"
 else
   printf 'STOPPED:exit=%s; preserve output for review.\n' "$task_exit" | tee "$task_out/FAILED.txt"
 fi
 printf 'Output directory:%s\n' "$task_out"
}
trap finish EXIT
printf 'Output directory:%s\n' "$task_out"
"$task_python" resume_batch.py --out "$task_out"
task_success=1
