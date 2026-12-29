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

Two column source kinds are supported:
- wasm annual table columns (default): `"column": "mcftr_rub_growth"`;
- daily price JSONs synced into cache/tickers: `"ticker": "MREFTR"`, annualized
  as last-positive-close-of-year over last-positive-close-of-previous-year,
  the same rule the site uses for its annual figures.
"""

import csv
import io
import json
from pathlib import Path

INFLATION_COLUMN = 'inflation_rub_growth'
INFLATION_MONTH_COLUMN = 'cpi'
FX_COLUMN = 'usdrub_growth'
TICKERS_DIR = 'tickers'
MONTHS_PER_YEAR = 12


def ticker_monthly_growth(json_text: str) -> dict[str, float]:
    """Monthly growth factors from a daily ``/data`` price JSON, keyed by 'YYYY-MM'.

    A month has a factor when it has its own last positive close and the previous
    month has one too (the same baseline rule as annualization).
    """
    rows = json.loads(json_text)
    closes: dict[str, float] = {}
    for row in sorted(rows, key=lambda r: r['date']):
        close = row.get('close')
        if close and close > 0:
            closes[row['date'][:7]] = float(close)
    months = sorted(closes)
    factors = {}
    for previous, current in zip(months, months[1:]):
        factors[current] = closes[current] / closes[previous]
    return factors


def load_monthly_table(csv_text: str) -> dict[str, dict[str, float]]:
    """Parse the wasm monthly CSV (growth factors) into 'YYYY-MM' -> column -> factor."""
    reader = csv.reader(io.StringIO(csv_text))
    rows = [row for row in reader if row]
    columns = rows[0][1:]
    table: dict[str, dict[str, float]] = {}
    for row in rows[1:]:
        factors = {column: float(cell) for column, cell in zip(columns, row[1:]) if cell}
        table[row[0][:7]] = factors
    return table


def _month_growth(month: str, column: dict, monthly_table: dict,
                  annual_table: dict, ticker_factors: dict) -> float | None:
    """Growth factor of one column in one month from its declared source."""
    if 'ticker' in column:
        return ticker_factors[column['name']].get(month)
    if 'month_column' in column:
        return monthly_table.get(month, {}).get(column['month_column'])
    year = month[:4]
    annual = annual_return_pct(annual_table.get(year, {}), column['column'],
                               usd_to_rub=column.get('usd_to_rub', False))
    if annual is None:
        return None
    return (1.0 + annual / 100.0) ** (1.0 / MONTHS_PER_YEAR)


def _monthly_cells(factors: list[float], month: str, monthly_table: dict, real: bool) -> list[str]:
    """Format one month's growth factors into percent cells (deflating by CPI in real mode)."""
    cells = []
    for factor in factors:
        growth = factor / monthly_table[month][INFLATION_MONTH_COLUMN] if real else factor
        value = (growth - 1.0) * 100.0
        if abs(value) < 0.005:  # avoid emitting '-0.00%' for values that round to zero
            value = 0.0
        cells.append(f'{value:.2f}%')
    return cells


def render_csv_monthly(config: dict, annual_table: dict, monthly_table: dict,
                       cache_dir: Path, *, real: bool = True) -> str:
    """Render a monthly-period CSV (rows 'YYYY-MM') from the monthly wasm table,
    ticker JSONs and evenly-spread annual columns. Real mode deflates by monthly CPI."""
    ticker_factors = {}
    for column in config['columns']:
        ticker = column.get('ticker')
        if ticker:
            path = cache_dir / TICKERS_DIR / f'{ticker}.json'
            if not path.exists():
                raise FileNotFoundError(
                    f'ticker {ticker!r} is used by column {column["name"]!r} but '
                    f'{path} is missing - run `python -m capital_gain sync` first')
            ticker_factors[column['name']] = ticker_monthly_growth(
                path.read_text(encoding='utf-8'))
    usable = []
    for month in sorted(monthly_table):
        if real and INFLATION_MONTH_COLUMN not in monthly_table[month]:
            continue
        factors = [_month_growth(month, column, monthly_table, annual_table, ticker_factors)
                   for column in config['columns']]
        if all(factor is not None for factor in factors):
            usable.append((month, factors))
    if config.get('start_year'):
        usable = [entry for entry in usable if entry[0] >= f"{config['start_year']}-01"]
    if not usable:
        raise ValueError('no months have complete data for the configured columns')
    names = [column['name'] for column in config['columns']]
    lines = [config.get('period_header', 'Период') + ',' + ','.join(names)]
    for month, factors in usable:
        lines.append(month + ',' + ','.join(_monthly_cells(factors, month, monthly_table, real)))
    return '\n'.join(lines) + '\n'


def ticker_annual_returns(json_text: str) -> dict[str, float]:
    """Annual nominal percent returns from a daily ``/data`` price JSON.

    Uses the last positive close of each calendar year; the first year without a
    previous-year baseline produces no return (the site applies the same rule).
    """
    rows = json.loads(json_text)
    closes: dict[str, float] = {}
    for row in sorted(rows, key=lambda r: r['date']):
        close = row.get('close')
        if close and close > 0:
            closes[row['date'][:4]] = float(close)
    years = sorted(closes)
    return {current: (closes[current] / closes[previous] - 1.0) * 100.0
            for previous, current in zip(years, years[1:])}


def enrich_with_ticker_data(config: dict, table: dict, cache_dir: Path) -> dict:
    """Copy table and inject annual returns for every column that declares a ticker source."""
    enriched = {year: dict(values) for year, values in table.items()}
    for column in config['columns']:
        ticker = column.get('ticker')
        if not ticker:
            continue
        path = cache_dir / TICKERS_DIR / f'{ticker}.json'
        if not path.exists():
            raise FileNotFoundError(
                f'ticker {ticker!r} is used by column {column["name"]!r} but '
                f'{path} is missing - run `python -m capital_gain sync` first')
        for year, value in ticker_annual_returns(path.read_text(encoding='utf-8')).items():
            enriched.setdefault(year, {})[column['column']] = value
    return enriched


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
