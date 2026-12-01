#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
session=tpds_rf_cachemem36_1123
if tmux has-session -t "$session" 2>/dev/null || test -e started.json; then
  echo "本批已有会话或启动记录，保留现场。" >&2
  exit 1
fi
/home/yfqiao/miniconda3/bin/python preflight.py
/home/yfqiao/miniconda3/bin/python verify_frozen.py
tmux new-session -d -s "$session" "bash -lc 'set -o pipefail; /home/yfqiao/miniconda3/bin/python -u run_supplement.py 2>&1 | tee supplement_runner.log; rc=\${PIPESTATUS[0]}; echo 结束码=\$rc; exit \$rc'"
tmux set-option -t "$session" remain-on-exit on
echo "已启动36次补跑：$session；日志 supplement_runner.log。"
