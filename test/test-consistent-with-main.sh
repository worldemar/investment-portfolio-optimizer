#!/usr/bin/env bash
# Consistency battery: rerun all cases from test/battery.sh with the CURRENT
# checkout and compare the plotted-circles data (text dumps) against committed
# files in test/reference-data/ (generated on main via test/make-reference.sh).
# Exits non-zero on any difference; prints unified diffs for failing files.
set -uo pipefail
cd "$(dirname "$0")/.."

REF_DIR="test/reference-data"
if [ ! -d "$REF_DIR" ]; then
    echo "reference dir $REF_DIR not found; run test/make-reference.sh on main first" >&2
    exit 2
fi

# RELATIVE work dir (see note in battery.sh): Windows python.exe via WSL
# interop cannot see /tmp, but resolves relative paths from the shared CWD.
WORK_DIR="test/.work.check.$$"
trap 'rm -rf "$WORK_DIR"' EXIT

. test/battery.sh

run_battery "$WORK_DIR" || exit 1

fail=0
for ref_case_dir in "$REF_DIR"/*/; do
    case_name="$(basename "$ref_case_dir")"
    new_case_dir="$WORK_DIR/$case_name"
    if [ ! -d "$new_case_dir" ]; then
        echo "MISSING case output: $case_name"
        fail=1
        continue
    fi
    for ref_file in "$ref_case_dir"*.txt; do
        name="$(basename "$ref_file")"
        new_file="$new_case_dir/$name"
        if [ ! -f "$new_file" ]; then
            echo "MISSING file in $case_name: $name"
            fail=1
            continue
        fi
        if ! diff_out="$(LC_ALL=C diff -u "$ref_file" "$new_file")"; then
            echo "DIFF in $case_name/$name:"
            echo "$diff_out" | head -40
            fail=1
        fi
    done
    for new_file in "$new_case_dir"/*.txt; do
        [ -f "$REF_DIR/$case_name/$(basename "$new_file")" ] || {
            echo "EXTRA file in $case_name: $(basename "$new_file")"; fail=1; }
    done
done

if [ "$fail" -eq 0 ]; then
    echo "ALL CASES CONSISTENT with reference data"
else
    echo "CONSISTENCY CHECK FAILED"
fi
exit "$fail"
