#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
export PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
python_bin=/home/yfqiao/miniconda3/bin/python
trap 'code=$?; trap - EXIT; finish=0; "$python_bin" launch_guard.py --finish "$code" || finish=$?; if (( code == 0 && finish != 0 )); then code=$finish; fi; printf "WRAPPER_EXIT=%s\n" "$code"; exit "$code"' EXIT
{
  "$python_bin" launch_guard.py --start || exit $?
  bash run_all.sh
} 2>&1 | tee -a experiment_run.log
