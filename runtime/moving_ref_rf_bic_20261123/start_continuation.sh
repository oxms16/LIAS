#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
session=tpds_movingref_rf_bic90_continue_1123
if tmux has-session -t "$session" 2>/dev/null; then
  echo "A continuation session already exists; preserve the state and inspect the log." >&2
  exit 1
fi
/home/yfqiao/miniconda3/bin/python preflight.py
tmux new-session -d -s "$session" "bash -lc 'set -o pipefail; /home/yfqiao/miniconda3/bin/python -u continue_evaluation.py 2>&1 | tee continuation_runner.log; rc=\${PIPESTATUS[0]}; echo Exit code=\$rc; exit \$rc'"
tmux set-option -t "$session" remain-on-exit on
echo "Continued evaluation for Moses and Img-dnn: $session; log: continuation_runner.log."
