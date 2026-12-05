#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
session=tpds_movingref_rf_bic90_1123
if tmux has-session -t "$session" 2>/dev/null; then
  echo "A batch session already exists; preserve the current state and inspect the log." >&2
  exit 1
fi
/home/yfqiao/miniconda3/bin/python preflight.py
/home/yfqiao/miniconda3/bin/python -c 'from design import HERE,read; q=read(HERE/"technical_qualification.json"); assert q["passed"] and q["applications"]==["xapian","moses","img-dnn"]'
tmux new-session -d -s "$session" "bash -lc 'set -o pipefail; /home/yfqiao/miniconda3/bin/python -u run_evaluation.py 2>&1 | tee evaluation_runner.log; rc=\${PIPESTATUS[0]}; echo Exit code=\$rc; exit \$rc'"
tmux set-option -t "$session" remain-on-exit on
echo "Started 90 B/I/C evaluation runs: $session; log: evaluation_runner.log."
