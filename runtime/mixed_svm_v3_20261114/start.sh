#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
session=tpds_mixed_svm_1114
exec 8>launch.lock
flock -n 8 || { echo 'Launcher active; use bash status.sh'; exit 0; }
if tmux has-session -t "=$session" 2>/dev/null; then
  printf 'Session exists. View: tmux attach -t %s\n' "$session"
  exit 0
fi
if [[ -f experiment_started.json || -f completion.json ]]; then
  echo 'Attempt or completion exists. Inspect status; no automatic retry.'
  exit 1
fi
export PYTHONUNBUFFERED=1 OPENBLAS_NUM_THREADS=1 OMP_NUM_THREADS=1 MKL_NUM_THREADS=1
/home/yfqiao/miniconda3/bin/python launch_guard.py --check
tmux new-session -d -s "$session" -c "$PWD"
tmux set-window-option -t "=$session:0" remain-on-exit on
tmux respawn-pane -k -t "=$session:0.0" -c "$PWD" 'exec bash tmux_run.sh'
printf 'Started:%s\nView: tmux attach -t %s\nStatus: bash status.sh\nDetach Ctrl-b then d.\n' "$session" "$session"
