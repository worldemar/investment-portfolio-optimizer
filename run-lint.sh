#!/usr/bin/env bash
# Static analysis with prospector (same invocation as the linter workflow).
set -eu
cd "$(dirname "$0")"
exec uv run prospector --profile=ci/prospector.yml
