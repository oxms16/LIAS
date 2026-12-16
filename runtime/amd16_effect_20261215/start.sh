#!/usr/bin/env bash
set -euo pipefail
base=/home/anbang/lias_amd16_effect_20261215
if [ "$(id -u)" != 0 ]; then echo 'Run with sudo'; exit 1; fi
if [ -e "$base/runs" ]; then echo 'Attempt exists; no automatic retry'; exit 1; fi
/home/anbang/lias_amd_portability_20261205/tools/tmux/usr/bin/tmux -f /dev/null -L lias_amd16_effect new-session -d -s lias_amd16_effect "bash $base/run_logged.sh"
echo "Started topology/load qualification only. Log: $base/prerun.log"
