#!/usr/bin/env bash
set -euo pipefail
cd -- "$(dirname -- "$0")"
if [[ $# -lt 1 ]]; then
  echo 'Usage: bash start.sh --stages B C E F --phase technical|evaluation --registry registry.json --out NEW_DIRECTORY [--qualification technical_qualification.json]' >&2
  exit 2
fi
python_bin="${LIAS_PYTHON:-python3}"
exec "$python_bin" run.py run "$@"
