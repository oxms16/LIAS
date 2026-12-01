#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
exec 9>workflow.lock
flock -n 9 || { echo 'Another core workflow is running.'; exit 1; }
export PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python_bin=/home/yfqiao/miniconda3/bin/python
"$python_bin" verify_ready.py
mkdir -p runs
job_dir=$(mktemp -d "$PWD/runs/run_$(date +%Y%m%d)_XXXXXXXX")
printf '%s\n' "$job_dir" > latest_run.txt
"$python_bin" verify_ready.py --manifest "$job_dir/workflow_sources.json"
printf 'Output directory: %s\n' "$job_dir"
trap 'result=$?; if (( result != 0 )); then printf "STOPPED: exit=%s. Preserve directory; do not retry automatically.\n" "$result"; fi' EXIT
"$python_bin" run_cases.py --phase calibration --out "$job_dir/calibration" --execute 2>&1 | tee "$job_dir/calibration.log"
"$python_bin" freeze_tau.py "$job_dir/calibration" --out "$job_dir/tau.json"
"$python_bin" run_cases.py --phase evaluation --out "$job_dir/evaluation" --tau "$job_dir/tau.json" --execute 2>&1 | tee "$job_dir/evaluation.log"
"$python_bin" analyze.py "$job_dir/evaluation"
printf 'DONE:6calibration +12actual A/B/C/I cases. Output directory: %s\n' "$job_dir"
