#!/usr/bin/env bash
# Full capital-gain.ru data update ritual:
#   1. sync     - refresh the embedded tables cache (sha256-manifested)
#   2. check    - diff the generated projection against the CURRENT
#                 configs/config_returns.csv (review gate)
#   3. emit     - overwrite configs/config_returns.csv (review with git diff)
#   4. check    - re-run the gate, now against the fresh file (must pass)
#
# Two modes, one per period grid of configs/config_returns.csv:
#   ./update-market-data.sh          - annual grid (default)
#   ./update-market-data.sh month    - monthly grid
# The mode must match the grid the data file currently holds: the script
# refuses to silently regrid. To switch grids deliberately, delete the data
# file first - the script then skips the comparison gate and creates it anew.
# Pass --yes to skip the confirmation before step 3.
set -eu
cd "$(dirname "$0")"

MODE=year
ASSUME_YES=no
for arg in "$@"; do
    case "$arg" in
        year)          MODE=year ;;
        month)         MODE=month ;;
        -y|--yes)      ASSUME_YES=yes ;;
        *) echo "usage: $0 [year|month] [--yes]" >&2; exit 2 ;;
    esac
done

if [ "$MODE" = month ]; then
    AGG=(--aggregate month)
else
    AGG=()
fi

echo ":: updating configs/config_returns.csv (${MODE} grid)"
echo
echo ':: capital_gain sync'
uv run python -m capital_gain sync

DATA_FILE=configs/config_returns.csv
echo
if [ -f "$DATA_FILE" ]; then
    echo ':: capital_gain check (against the current data file)'
    # check exit codes: 0 = identical, 1 = differences to review (that is the
    # point of this gate), >=2 = nothing to compare - a hard stop: we must not
    # overwrite a file we cannot diff (a wrong-grid overwrite destroys data)
    set +e
    uv run python -m capital_gain check "${AGG[@]+"${AGG[@]}"}"
    check_rc=$?
    set -e
    if [ "$check_rc" -ge 2 ]; then
        echo
        echo "aborting: $DATA_FILE cannot be compared against the"
        echo "${MODE} projection, left untouched."
        echo "the file is probably on the other grid: rerun with the matching"
        echo "mode, or delete it first if you intend to switch grids:"
        echo "  ./update-market-data.sh $( [ "$MODE" = month ] && echo year || echo month )"
        exit "$check_rc"
    fi
else
    echo ":: $DATA_FILE does not exist yet - nothing to compare,"
    echo "emit below will create it with the ${MODE} grid"
fi

if [ "$ASSUME_YES" != yes ]; then
    if [ -f "$DATA_FILE" ]; then
        printf 'Overwrite %s (%s grid)? [y/N] ' "$DATA_FILE" "$MODE"
    else
        printf 'Create %s (%s grid)? [y/N] ' "$DATA_FILE" "$MODE"
    fi
    read -r answer
    [ "$answer" = y ] || { echo 'aborted, data file unchanged'; exit 0; }
fi

echo
echo ":: capital_gain emit (${MODE}) -> $DATA_FILE"
uv run python -m capital_gain emit "${AGG[@]+"${AGG[@]}"}" \
    --output "$DATA_FILE"

echo
echo ':: capital_gain check (against the fresh data file)'
uv run python -m capital_gain check "${AGG[@]+"${AGG[@]}"}"

echo
echo "done. review the change:  git diff --stat $DATA_FILE"
