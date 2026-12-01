#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ ! -f latest_run.txt ]]; then echo 'No new independent closed-loop batch has been started.'; exit 0; fi
IFS= read -r job_dir < latest_run.txt
printf 'Output: %s\n' "$job_dir"
if [[ -f "$job_dir/evaluation/progress.json" ]]; then cat -- "$job_dir/evaluation/progress.json"; fi
if [[ -f "$job_dir/evaluation/batch_summary.json" ]]; then cat -- "$job_dir/evaluation/batch_summary.json"; fi
