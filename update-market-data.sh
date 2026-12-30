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
# refuses to overwrite a monthly file with an annual projection or vice versa.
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

echo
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
    echo "aborting: configs/config_returns.csv cannot be compared against the"
    echo "${MODE} projection, left untouched."
    echo "the file is probably on the other grid - rerun with the matching mode:"
    echo "  ./update-market-data.sh $( [ "$MODE" = month ] && echo year || echo month )"
    exit "$check_rc"
fi

if [ "$ASSUME_YES" != yes ]; then
    printf 'Overwrite configs/config_returns.csv (%s grid)? [y/N] ' "$MODE"
    read -r answer
    [ "$answer" = y ] || { echo 'aborted, data file unchanged'; exit 0; }
fi

echo
echo ":: capital_gain emit (${MODE}) -> configs/config_returns.csv"
uv run python -m capital_gain emit "${AGG[@]+"${AGG[@]}"}" \
    --output configs/config_returns.csv

echo
echo ':: capital_gain check (against the fresh data file)'
uv run python -m capital_gain check "${AGG[@]+"${AGG[@]}"}"

echo
echo 'done. review the change:  git diff --stat configs/config_returns.csv'
