#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
session=tpds_rf_return_technical_1122
if tmux has-session -t "$session" 2>/dev/null; then
  echo "已有本批会话，保留现场，请查看日志。" >&2
  exit 1
fi
tmux new-session -d -s "$session" "bash -lc 'set -o pipefail; python3 -u run_technical.py 2>&1 | tee technical_runner.log; rc=\${PIPESTATUS[0]}; echo 结束码=\$rc; exit \$rc'"
tmux set-option -t "$session" remain-on-exit on
echo "已启动技术短检查：$session；日志 technical_runner.log。"
