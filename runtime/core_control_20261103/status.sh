#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
job_dir=$(cat latest_run.txt)
printf 'Output directory: %s\n' "$job_dir"
for stage in calibration evaluation; do
  if [[ -f "$job_dir/$stage/progress.json" ]]; then
    printf '%s\n' "$stage"
    cat "$job_dir/$stage/progress.json"
  fi
done
