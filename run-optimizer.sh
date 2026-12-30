#!/usr/bin/env bash
# Run the optimizer inside the project environment.
# All arguments are passed to python -m modules.optimizer, e.g.:
#   ./run-optimizer.sh --precision=10 --hull=1 --edge=2 --ranges=window-5
set -eu
cd "$(dirname "$0")"
exec uv run python -m modules.optimizer "$@"
