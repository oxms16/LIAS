#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
session=tpds_rf_cachemem36_1123
if tmux has-session -t "$session" 2>/dev/null || test -e started.json; then
  echo "A session or start record already exists; preserve the current state." >&2
  exit 1
fi
/home/yfqiao/miniconda3/bin/python preflight.py
/home/yfqiao/miniconda3/bin/python verify_frozen.py
tmux new-session -d -s "$session" "bash -lc 'set -o pipefail; /home/yfqiao/miniconda3/bin/python -u run_supplement.py 2>&1 | tee supplement_runner.log; rc=\${PIPESTATUS[0]}; echo Exit code=\$rc; exit \$rc'"
tmux set-option -t "$session" remain-on-exit on
echo "Started 36 supplement runs: $session; log: supplement_runner.log."
