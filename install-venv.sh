#!/usr/bin/env bash
# Create/refresh the project environment (.venv) with runtime + dev tools.
# Requires uv: https://docs.astral.sh/uv/getting-started/installation/
set -eu
cd "$(dirname "$0")"
uv sync "$@"
