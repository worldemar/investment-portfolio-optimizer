# Consistency test suite

Golden-file tests that compare the DATA behind the plots (the exact circles
payloads: coordinates, sizes, colors, tooltip contents), not the rendered
images. This makes big refactors (new simulation engine, new plotting stack,
new parallelization) verifiable by a fast text diff.

## How it works

- `optimizer.py --output-txt DIR` writes one `.txt` per graph: a header line
  plus one JSON array per plotted circle. No timestamps, no paths — the dump
  is fully deterministic for a fixed input.
- `battery.sh` defines the test cases (named arg-sets: main config and the
  synthetic `configs/alt1` dataset, various years-selectors, hull/edge modes,
  `--min/--max`).
- The legacy pipeline's draw order among coincident circles varies between
  runs, so the runner normalizes each dump by sorting the circle lines
  (`LC_ALL=C sort`, header kept first). Consistency = set-of-circles equality;
  a plain unsorted diff additionally checking z-order is not meaningful.

## Usage

On `main` (truth), regenerate goldens after intentional, reviewed changes:

    test/make-reference.sh

On a refactor branch, compare against goldens:

    test/test-consistent-with-main.sh

Exit code 0 = consistent. Any diff is printed as a unified diff.

Environment:

- `PYTHON` — python executable (default `python3`, falling back to `python`;
  on Windows activate the venv first, or set e.g.
  `PYTHON=.venv/Scripts/python.exe`).
- `CASE_FILTER` — regex, only run matching cases (also filters comparison).
- `CASE_TIMEOUT` — per-case timeout seconds (default 900).

Windows/WSL/Git Bash notes:

- scratch dirs are kept INSIDE the repo (`test/.work.*`, gitignored) with
  relative paths on purpose: Windows `python.exe` run from WSL interop or Git
  Bash cannot resolve absolute POSIX paths like `/tmp/...` (it writes to the
  drive root), but it shares the shell's CWD, so relative paths always agree.
- a case that exits 0 but produces no `.txt` is reported as failed
  (this exact silent symptom was the WSL path problem).

## Adding cases

Append a line to `BATTERY` in `battery.sh` and regenerate references.
Keep cases small for CI (alt1 has 4 assets; main-config cases are capped at
`--precision 5` because of the legacy pipeline's runtime).

## Files

- `reference-data/<case>/<Y axis> - <X axis>.txt` — golden circle data.
- `configs/alt1/` — synthetic 4-asset / 12-year dataset (deterministic,
  intentionally different from the real market data; also exercises the
  `ticker_color()` fallback for tickers absent from the colors config).
