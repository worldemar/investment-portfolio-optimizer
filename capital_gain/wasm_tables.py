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

"""Extraction of datasets embedded in the capital-gain.ru backtest binary.

The site's backtest calculator is a Go/WASM binary (``/app/app.wasm``) with two
CSV tables embedded into it:

- monthly growth factors for a few assets plus Russian CPI and USD/RUB, since 2003;
- annual nominal percent returns for the whole 56-column asset catalog, since 1871
  (including series that have no standalone ``/data/<TICKER>.json`` endpoint at all,
  e.g. secondary housing prices and bank deposits).

In current builds the two tables are stored back-to-back and the last row of the
monthly table is fused with the header of the annual table without a line break.
`extract_tables` tolerates both fused and clean seams and validates what it got.
"""

import re

PRINTABLE_BLOCK = re.compile(rb'[\x20\x2c\x2d\x2e\r\n0-9a-zA-Z_\-]{200,}')
MONTHLY_HEADER_PREFIX = 'month,cpi,'
ANNUAL_HEADER_PREFIX = 'year,inflation_rub_growth'
MONTHLY_ROW = re.compile(r'^\d{4}-\d{2}-\d{2}(?:,[\d.]+)+$')
ANNUAL_ROW = re.compile(r'^\d{4}(?:,[\d.\-]*)*$')
MIN_ROWS_PER_TABLE = 100


def _find_data_block(wasm: bytes) -> str:
    """Locate the printable region of the binary that holds the embedded CSV tables."""
    for match in PRINTABLE_BLOCK.finditer(wasm):
        if b'\r\n' in match.group():
            return match.group().decode('ascii')
    raise ValueError('no embedded CSV block found in wasm binary')


def _split_tables(block: str) -> tuple[str, str]:
    """Split the data block into monthly and annual CSV texts.

    Both tables are located by their header literals: this trims any printable
    junk that shares a binary region with the tables, and works regardless of
    whether the build fused the last monthly row into the annual header
    (no line break) or kept a clean seam.
    """
    start = block.find(MONTHLY_HEADER_PREFIX)
    anchor = block.find(ANNUAL_HEADER_PREFIX, start)
    if start < 0 or anchor < 0:
        raise ValueError('embedded table headers not found in wasm binary')
    return block[start:anchor], block[anchor:]


def _trim_junk_tail(text: str, row_pattern: re.Pattern) -> str:
    """Drop trailing lines that stopped matching the table row pattern (binary tail junk)."""
    rows = text.split('\r\n')
    while rows and rows[-1] and not row_pattern.match(rows[-1]):
        rows.pop()
    return '\r\n'.join(rows)


def _validate(text: str, header_prefix: str, row_pattern: re.Pattern, name: str) -> None:
    """Raise ValueError unless the table starts with the expected header and has enough rows."""
    rows = [row for row in text.replace('\r\n', '\n').split('\n') if row]
    if not rows or not rows[0].startswith(header_prefix):
        raise ValueError(f'{name} table header does not start with {header_prefix!r}')
    data_rows = rows[1:]
    if len(data_rows) < MIN_ROWS_PER_TABLE:
        raise ValueError(f'{name} table has only {len(data_rows)} rows, expected >= {MIN_ROWS_PER_TABLE}')
    if not all(row_pattern.match(row) for row in data_rows):
        raise ValueError(f'{name} table contains malformed rows')


def _normalize(text: str) -> str:
    """Normalize CRLF and drop empty lines, ending with exactly one newline."""
    return '\n'.join(row for row in text.replace('\r\n', '\n').split('\n') if row) + '\n'


def extract_tables(wasm: bytes) -> tuple[str, str]:
    """Extract (monthly_csv, annual_csv) texts from wasm bytes; both are LF-normalized."""
    block = _find_data_block(wasm)
    monthly, annual = _split_tables(block)
    monthly = _trim_junk_tail(monthly, MONTHLY_ROW)
    annual = _trim_junk_tail(annual, ANNUAL_ROW)
    _validate(monthly, MONTHLY_HEADER_PREFIX, MONTHLY_ROW, 'monthly')
    _validate(annual, ANNUAL_HEADER_PREFIX, ANNUAL_ROW, 'annual')
    return _normalize(monthly), _normalize(annual)
