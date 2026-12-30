#!/usr/bin/env bash
# Run the whole test suite (unit tests + consistency battery) in the project
# environment. Extra arguments go to pytest, e.g.:
#   ./run-pytest.sh -k consistency
set -eu
cd "$(dirname "$0")"
exec uv run pytest -vv "$@"
