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

"""Pure functions turning cache + column config into config_returns.csv text.

The projection is fully offline and deterministic: given the same cache files
and config it produces byte-identical output. No network access happens here.
"""

import csv
import io

INFLATION_COLUMN = 'inflation_rub_growth'
FX_COLUMN = 'usdrub_growth'


def load_annual_table(csv_text: str) -> tuple[list[str], dict[str, dict[str, float]]]:
    """Parse annual percent-returns CSV text into (columns, year -> column -> value).

    Empty cells become absent keys, so callers can test membership to detect missing data.
    """
    reader = csv.reader(io.StringIO(csv_text))
    rows = [row for row in reader if row]
    columns = rows[0][1:]
    table: dict[str, dict[str, float]] = {}
    for row in rows[1:]:
        values = {}
        for offset, column in enumerate(columns, start=1):
            cell = row[offset] if offset < len(row) else ''
            if cell:
                values[column] = float(cell)
        table[row[0]] = values
    return columns, table


def annual_return_pct(values: dict[str, float], column: str, *, usd_to_rub: bool) -> float | None:
    """Nominal percent return of one column for one year, compounded into RUB if needed."""
    if column not in values:
        return None
    nominal = values[column] / 100.0
    if usd_to_rub:
        if FX_COLUMN not in values:
            return None
        nominal = (1.0 + nominal) * (1.0 + values[FX_COLUMN] / 100.0) - 1.0
    return nominal * 100.0


def real_pct(nominal: float, values: dict[str, float]) -> float | None:
    """Deflate a nominal RUB percent return by the table's Russian CPI column."""
    if INFLATION_COLUMN not in values:
        return None
    return ((1.0 + nominal / 100.0) / (1.0 + values[INFLATION_COLUMN] / 100.0) - 1.0) * 100.0


def available_years(table: dict[str, dict[str, float]], columns: list[dict]) -> list[str]:
    """Sorted years where every configured column and the CPI column have values."""
    required = [column['column'] for column in columns]
    required.append(INFLATION_COLUMN)
    years = [year for year, values in table.items() if all(name in values for name in required)]
    return sorted(years)


def render_csv(config: dict, table: dict[str, dict[str, float]], *, real: bool = True) -> str:
    """Render config_returns.csv text (LF, two decimals, percent sign) from the annual table.

    Unix LF endings on purpose: Windows CRLF makes plain `diff` noisy. Readers use
    universal newlines, so both endings parse identically.
    """
    columns = config['columns']
    names = [column['name'] for column in columns]
    lines = [config.get('period_header', 'Год') + ',' + ','.join(names)]
    years = available_years(table, columns)
    if config.get('start_year'):
        years = [year for year in years if year >= str(config['start_year'])]
    if config.get('end_year'):
        years = [year for year in years if year <= str(config['end_year'])]
    if not years:
        required = ', '.join(c['column'] for c in columns)
        raise ValueError(f'no years have complete data for columns: {required}')
    for year in years:
        values = table[year]
        cells = []
        for column in columns:
            nominal = annual_return_pct(values, column['column'],
                                        usd_to_rub=column.get('usd_to_rub', False))
            result = real_pct(nominal, values) if real and nominal is not None else nominal
            if result is None:
                raise ValueError(f'column {column["column"]} has no value for year {year}')
            if abs(result) < 0.005:  # avoid emitting '-0.00%' for values that round to zero
                result = 0.0
            cells.append(f'{result:.2f}%')
        lines.append(year + ',' + ','.join(cells))
    return '\n'.join(lines) + '\n'


def parse_percent_csv(csv_text: str) -> dict[str, dict[str, float]]:
    """Parse a config_returns.csv-style text into year -> column -> float percent value."""
    reader = csv.reader(io.StringIO(csv_text.replace('\r\n', '\n')))
    rows = [row for row in reader if row]
    columns = rows[0][1:]
    result: dict[str, dict[str, float]] = {}
    for row in rows[1:]:
        result[row[0]] = {
            column: float(row[offset + 1].rstrip('%'))
            for offset, column in enumerate(columns)
        }
    return result
