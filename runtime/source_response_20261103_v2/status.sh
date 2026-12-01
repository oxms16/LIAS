#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "${BASH_SOURCE[0]}")"
if [[ ! -f latest_run.txt ]]; then printf 'Continuation not started.\n'; exit 0; fi
task_out=$(cat latest_run.txt)
printf 'Output:%s\nCarried valid cases:5; planned new cases:19\n' "$task_out"
for task_marker in DONE FAILED; do
 if [[ -f "$task_out/$task_marker.txt" ]]; then cat "$task_out/$task_marker.txt"; fi
done
if [[ -f "$task_out/acquisition/progress.json" ]]; then cat "$task_out/acquisition/progress.json"; fi
printf '\nRecent log:\n'
tail -n 8 "$task_out/runner.log"
