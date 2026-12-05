#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
session=tpds_rf_return_technical_1122
if tmux has-session -t "$session" 2>/dev/null; then
  echo "A batch session already exists; preserve the current state and inspect the log." >&2
  exit 1
fi
tmux new-session -d -s "$session" "bash -lc 'set -o pipefail; python3 -u run_technical.py 2>&1 | tee technical_runner.log; rc=\${PIPESTATUS[0]}; echo Exit code=\$rc; exit \$rc'"
tmux set-option -t "$session" remain-on-exit on
echo "Started technical checks: $session; log: technical_runner.log."
