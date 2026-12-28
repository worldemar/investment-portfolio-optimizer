#!/usr/bin/env bash
# Shared battery of consistency cases.
# Sourced by make-reference.sh and test-consistent-with-main.sh.
# Must be run with CWD = repository root.
#
# Each case: "<name> <optimizer args...>" (--output-txt is appended by the runner).
# Keep every case small enough for CI and for git storage of reference-data:
# prefer alt1 configs (4 assets) for high-precision cases, cap main-config
# cases at --precision 5, and NEVER use --hull 0 with the main config (it
# dumps the full ~19k-portfolio cloud into all 27 graphs, 100+ MB of text);
# the hull=0 semantics are covered by the small alt1-p10-hull0-edge2 case.

BATTERY=(
    "main-p10-first-to-last --precision 10 --hull 1 --edge 2 --years first-to-last"
    "main-p10-window5 --precision 10 --hull 1 --edge 2 --years window-5"
    "main-p10-window20 --precision 10 --hull 2 --edge 1 --years window-20"
    "main-p10-all-to-all --precision 10 --hull 3 --edge 2 --years all-to-all"
    "main-p10-window3-edge0 --precision 10 --hull 1 --edge 0 --years window-3"
    "main-p10-minmax-first-to-all --precision 10 --hull 1 --edge 2 --years first-to-all --min --max"
    "main-p5-window10-heavy --precision 5 --hull 3 --edge 2 --years window-10"
    "alt1-p10-first-to-last --config-returns test/configs/alt1/config_returns.csv --config-colors test/configs/alt1/config_colors.json --config-portfolios test/configs/alt1/config_portfolios.json --precision 10 --hull 1 --edge 2 --years first-to-last"
    "alt1-p5-all-to-all --config-returns test/configs/alt1/config_returns.csv --config-colors test/configs/alt1/config_colors.json --config-portfolios test/configs/alt1/config_portfolios.json --precision 5 --hull 2 --edge 0 --years all-to-all"
    "alt1-p10-hull0-edge2 --config-returns test/configs/alt1/config_returns.csv --config-colors test/configs/alt1/config_colors.json --config-portfolios test/configs/alt1/config_portfolios.json --precision 10 --hull 0 --edge 2 --years all-to-all"
    "alt1-p10-minmax-window3 --config-returns test/configs/alt1/config_returns.csv --config-colors test/configs/alt1/config_colors.json --config-portfolios test/configs/alt1/config_portfolios.json --precision 10 --hull 3 --edge 2 --years window-3 --min --max"
)

PYTHON="${PYTHON:-python3}"
command -v "$PYTHON" >/dev/null 2>&1 || PYTHON="${PYTHON_FALLBACK:-python}"
CASE_TIMEOUT="${CASE_TIMEOUT:-900}"

# run_battery <output_dir>: run all cases, each into <output_dir>/<case-name>/
# NOTE: <output_dir> must be a path RELATIVE to the repository root:
# Windows python.exe via Git Bash/WSL interop does not understand absolute
# POSIX paths like /tmp/... (it resolves them against the drive root), but it
# resolves relative paths against the same CWD as the shell, so both agree.
run_battery() {
    local out_dir="$1"
    local logs_dir="$out_dir/.logs"
    local case_line name
    mkdir -p "$logs_dir"
    for case_line in "${BATTERY[@]}"; do
        read -r -a argv <<< "$case_line"
        name="${argv[0]}"
        if [ -n "${CASE_FILTER:-}" ] && [[ ! "$name" =~ $CASE_FILTER ]]; then
            echo "-- skip (CASE_FILTER): $name"
            continue
        fi
        mkdir -p "$out_dir/$name"
        echo "== case: $name"
        timeout "$CASE_TIMEOUT" "$PYTHON" optimizer.py "${argv[@]:1}" \
            --output-txt "$out_dir/$name" > "$logs_dir/$name.log" 2>&1
        if [ $? -ne 0 ]; then
            echo "CASE FAILED (see $logs_dir/$name.log): $name"
            return 1
        fi
        if ! ls "$out_dir/$name"/*.txt >/dev/null 2>&1; then
            echo "CASE FAILED: no .txt produced into $out_dir/$name (see $logs_dir/$name.log)" \
                 "(is PYTHON=$PYTHON the right interpreter with requirements installed?)"
            return 1
        fi
        normalize_dir "$out_dir/$name"
    done
}

# normalize_dir <dir>: sort circle lines (keep header line first).
# Draw order of coincident circles is not stable in the legacy pipeline,
# so consistency is defined as set-of-circles equality, not line order.
normalize_dir() {
    local f
    shopt -s nullglob
    for f in "$1"/*.txt; do
        { head -n 1 "$f"; tail -n +2 "$f" | LC_ALL=C sort; } > "$f.norm" && mv "$f.norm" "$f"
    done
    shopt -u nullglob
}
