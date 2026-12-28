#!/usr/bin/env bash
# Regenerate golden reference data (test/reference-data/) from the CURRENT checkout.
# Run this on the branch that defines truth (main), after intentional changes
# to simulation/plot data were reviewed. See test/README.md.
set -euo pipefail
cd "$(dirname "$0")/.."

REF_DIR="test/reference-data"
WORK_DIR="test/.work.make-reference.$$"
trap 'rm -rf "$WORK_DIR"' EXIT

. test/battery.sh

run_battery "$WORK_DIR"

rm -rf "$REF_DIR"
mkdir -p "$REF_DIR"
find "$WORK_DIR" -mindepth 1 -maxdepth 1 -type d ! -name .logs | while read -r case_dir; do
    case_name="$(basename "$case_dir")"
    mkdir -p "$REF_DIR/$case_name"
    cp "$case_dir"/*.txt "$REF_DIR/$case_name"/
done
echo "reference data written to $REF_DIR"
