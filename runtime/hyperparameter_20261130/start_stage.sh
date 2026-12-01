#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ $# -lt 4 ]]; then
  echo 'Usage: bash start_stage.sh PLAN RUNTIME calibration|technical|evaluation OUT [CALIBRATION] [QUALIFICATION]' >&2
  exit 2
fi
plan=$1; runtime=$2; stage=$3; out=$4
args=(--plan "$plan" --runtime "$runtime" --stage "$stage" --out "$out" --execute)
if [[ $# -ge 5 ]]; then args+=(--calibration "$5"); fi
if [[ $# -ge 6 ]]; then args+=(--qualification "$6"); fi
if [[ -e "$out" || -e "${out}.console.log" ]]; then
  echo 'Refusing to overwrite an existing attempt.' >&2
  exit 2
fi
mkdir -p -- "$(dirname -- "$out")"
"${PYTHON:-python3}" -u hardware.py "${args[@]}" 2>&1 | tee "${out}.console.log"
