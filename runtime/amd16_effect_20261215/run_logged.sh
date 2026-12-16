#!/usr/bin/env bash
set -euo pipefail
base=/home/anbang/lias_amd16_effect_20261215
export LC_ALL=C
export PYTHONPATH=/home/anbang/lias_amd_portability_20261205/tools/numpy_2_2_6
set +e
python3 -u "$base/prerun.py" 2>&1 | tee "$base/prerun.log"
code=${PIPESTATUS[0]}
set -e
if [ "$code" -ne 0 ]; then echo "PMU BATCH EXIT $code"; exit "$code"; fi
echo 'EFFECT BATCH EXIT 0'
