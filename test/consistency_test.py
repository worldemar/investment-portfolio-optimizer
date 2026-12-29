#!/usr/bin/env python3

# Investment Portfolio Optimizer
# Copyright (C) 2024  Vladimir Looze

# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.

# This program is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.

# You should have received a copy of the GNU General Public License
# along with this program.  If not, see <https://www.gnu.org/licenses/>.

"""Consistency battery as plain unit tests: every case from test/cases.json
runs python -m modules.optimizer (fast pipeline, --output-txt) against FROZEN test data from
test/configs/ and byte-compares the deterministic circle dumps with the
committed reference in test/reference-data/<case>/.

All test data and configs are frozen in test/ — nothing here reads the working
config_returns.csv. Regenerate reference deliberately on the truth branch:

    UPDATE_REFERENCE=1 pytest test/consistency_test.py

and commit the refreshed reference-data in the same commit as the change
that required it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

TEST_DIR = Path(__file__).resolve().parent
ROOT = TEST_DIR.parent
CASES_FILE = TEST_DIR / 'cases.json'
REFERENCE_DIR = TEST_DIR / 'reference-data'
UPDATE_REFERENCE = bool(os.environ.get('UPDATE_REFERENCE'))
CASE_TIMEOUT = int(os.environ.get('CASE_TIMEOUT', '900'))

CASES = {case['name']: case['args']
         for case in json.loads(CASES_FILE.read_text(encoding='utf-8'))}


def _first_difference(got: bytes, want: bytes) -> str:
    got_lines = got.decode('utf-8').splitlines()
    want_lines = want.decode('utf-8').splitlines()
    for number, (got_line, want_line) in enumerate(zip(got_lines, want_lines), 1):
        if got_line != want_line:
            return (f'line {number}:\n  got:  {got_line[:160]}\n'
                    f'  want: {want_line[:160]}')
    return f'line count differs: got {len(got_lines)}, want {len(want_lines)}'


@pytest.mark.parametrize('name', sorted(CASES))
def test_case_matches_reference(name: str, tmp_path: Path) -> None:
    dump_dir = tmp_path / name
    result = subprocess.run(  # pylint: disable=subprocess-run-check
        [sys.executable, '-m', 'modules.optimizer', *CASES[name],
         '--output-txt', str(dump_dir)],
        cwd=ROOT, capture_output=True, text=True, timeout=CASE_TIMEOUT, check=False)
    assert result.returncode == 0, f'{name}: optimizer failed:\n{result.stderr[-2000:]}'
    produced = sorted(dump_dir.glob('*.txt'))
    assert produced, f'{name}: optimizer exited 0 but produced no dumps'

    case_reference = REFERENCE_DIR / name
    if UPDATE_REFERENCE:
        case_reference.mkdir(parents=True, exist_ok=True)
        for stale in case_reference.glob('*.txt'):
            stale.unlink()
        for dump in produced:
            (case_reference / dump.name).write_bytes(dump.read_bytes())
        pytest.skip(f'{name}: reference data updated from this checkout')

    expected = {path.name for path in case_reference.glob('*.txt')}
    assert {dump.name for dump in produced} == expected, f'{name}: graph file set differs'
    for dump in produced:
        got = dump.read_bytes()
        want = (case_reference / dump.name).read_bytes()
        if got != want:
            pytest.fail(f'{name}/{dump.name} differs from reference:\n'
                        + _first_difference(got, want))
