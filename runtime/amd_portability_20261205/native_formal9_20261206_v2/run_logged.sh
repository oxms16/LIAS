#!/usr/bin/env bash
set -euo pipefail
base=/home/anbang/lias_amd_portability_20261205/native_formal9_20261206_v2
export PYTHONPATH="$base/tools/numpy_2_2_6"
set +e
python3 -u "$base/run_formal.py" 2>&1 | tee "$base/counterloop.log"
code=${PIPESTATUS[0]}
if [ "$code" -eq 0 ]; then
  python3 "$base/analyze_formal.py" 2>&1 | tee -a "$base/counterloop.log"
  code=${PIPESTATUS[0]}
fi
set -e
echo "FORMAL9 EXIT $code"
exit "$code"
