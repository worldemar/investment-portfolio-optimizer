#!/usr/bin/env bash
# Honest coverage: measures the parent pytest process AND the optimizer
# subprocesses of the consistency battery (see test/README.md), merges the
# per-process data files and prints a report. Artifacts: .coverage,
# coverage.xml (used by the coverage GitHub workflow).
set -eu
cd "$(dirname "$0")"
rm -f .coverage .coverage.*
COVERAGE_PROCESS_START=.coveragerc uv run pytest -q \
    modules/ capital_gain/ test/consistency_test.py
uv run coverage combine
uv run coverage report
uv run coverage xml
