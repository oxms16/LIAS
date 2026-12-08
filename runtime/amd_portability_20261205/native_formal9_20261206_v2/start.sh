#!/usr/bin/env bash
set -euo pipefail
base=/home/anbang/lias_amd_portability_20261205/native_formal9_20261206_v2
if [ "$(id -u)" != 0 ]; then echo 'Run with sudo'; exit 1; fi
if [ -e "$base/batch" ]; then echo 'Attempt exists; no automatic retry'; exit 1; fi
export PYTHONPATH="$base/tools/numpy_2_2_6"
python3 "$base/formal_readiness.py" --check
"$base/tools/tmux/usr/bin/tmux" -f /dev/null -L tpds_amd_formal9_v2 new-session -d -s tpds_amd_formal9_v2 "bash $base/run_logged.sh"
echo 'Started formal9 paired S/I/C runs; normally90-100 minutes; no automatic retry'
echo "Log: $base/counterloop.log"
echo "Status: $base/batch/status.json"
