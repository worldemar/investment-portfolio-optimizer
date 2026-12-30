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

"""CLI for the capital-gain.ru importer: sync | catalog | emit | check.

Examples:
    python -m capital_gain sync                 # refresh raw data cache (needs network)
    python -m capital_gain catalog --snippet    # list/pick available asset columns
    python -m capital_gain emit --output out.csv
    python -m capital_gain check --tolerance 1.2   # compare emit with config_returns.csv

`check` exit codes: 0 = within tolerance, 1 = mismatches found (review them),
2 = the CSVs cannot be compared at all (missing file, grid format mismatch).
"""

import argparse
import json
import re
import sys
from pathlib import Path

from capital_gain import emit, sync as sync_module

PACKAGE_DIR = Path(__file__).resolve().parent
DEFAULT_CONFIG = PACKAGE_DIR / 'config_sources.json'
DEFAULT_CACHE = PACKAGE_DIR / 'cache'
DEFAULT_REFERENCE = PACKAGE_DIR.parent / 'configs' / 'config_returns.csv'


def load_config(path: Path) -> dict:
    """Load the column/source configuration JSON.

    Whole-line `#` comments are allowed (and ignored) so the config can carry
    a commented-out catalog of candidate assets: uncomment what you need.
    A comment must start the line - `#` inside values is not supported.
    """
    text = path.read_text(encoding='utf-8')
    body = '\n'.join(line for line in text.splitlines()
                     if not line.lstrip().startswith('#'))
    return json.loads(body)


def cmd_sync(args: argparse.Namespace) -> int:
    """`sync` subcommand: refresh the raw data cache from capital-gain.ru."""
    config = load_config(args.config)
    manifest_path = sync_module.sync(config, args.cache)
    print(f'cache updated: {manifest_path}')
    return 0


def _emit_text(args: argparse.Namespace) -> tuple[str, dict]:
    config = load_config(args.config)
    annual_text = (args.cache / sync_module.ANNUAL_CACHE_NAME).read_text(encoding='utf-8')
    _, table = emit.load_annual_table(annual_text)
    if getattr(args, 'aggregate', 'year') == 'month':
        monthly_text = (args.cache / sync_module.MONTHLY_CACHE_NAME).read_text(encoding='utf-8')
        monthly_table = emit.load_monthly_table(monthly_text)
        text = emit.render_csv_monthly(config, table, monthly_table, args.cache,
                                       real=not args.nominal)
        return text, config
    table = emit.enrich_with_ticker_data(config, table, args.cache)
    return emit.render_csv(config, table, real=not args.nominal), config


def cmd_emit(args: argparse.Namespace) -> int:
    """`emit` subcommand: render config_returns.csv text from the offline cache."""
    text, _ = _emit_text(args)
    if args.output:
        args.output.write_text(text, encoding='utf-8', newline='')
        print(f'written: {args.output}')
    else:
        sys.stdout.write(text)
    return 0


def _grid_format_mismatch(periods, aggregate):
    """Human hint when the reference CSV uses the other period grid, or None."""
    sample = next(iter(sorted(periods)), '')
    if aggregate == 'year' and re.fullmatch(r'\d{4}-\d{2}', sample):
        return (f'reference is a MONTHLY grid (rows like {sample!r}); '
                'rerun with --aggregate month')
    if aggregate == 'month' and re.fullmatch(r'\d{4}', sample):
        return (f'reference is an ANNUAL grid (rows like {sample!r}); '
                'rerun without --aggregate month')
    return None


def cmd_check(args: argparse.Namespace) -> int:
    """`check` subcommand: diff the generated projection against a reference CSV."""
    text, _ = _emit_text(args)
    generated = emit.parse_percent_csv(text)
    reference = emit.parse_percent_csv(args.reference.read_text(encoding='utf-8'))
    common = sorted(set(generated) & set(reference))
    if not common:
        print('check ERROR: generated and reference CSVs have no common periods',
              file=sys.stderr)
        hint = _grid_format_mismatch(reference, args.aggregate)
        if hint:
            print(f'check ERROR: {hint}', file=sys.stderr)
        return 2
    problems, worst = [], 0.0
    for year in common:
        for column, want in reference[year].items():
            got = generated[year].get(column)
            if got is None:
                problems.append(f'{year} {column}: missing in generated data')
                continue
            diff = abs(got - want)
            worst = max(worst, diff)
            if diff > args.tolerance:
                problems.append(f'{year} {column}: generated {got:.2f}% vs reference {want:.2f}%')
    years = f'{common[0]}..{common[-1]}'
    print(f'compared years {years}, worst difference {worst:.3f} p.p. (tolerance {args.tolerance})')
    for problem in problems:
        print('MISMATCH:', problem)
    if problems:
        print('check FAILED')
        return 1
    print('check OK')
    return 0


# the site names some monthly columns differently from the annual slugs that
# names.json is keyed by; map monthly column -> names.json slug
MONTHLY_NAME_ALIASES = {
    'cpi': 'inflation',
    'money_rub': 'money',
    'acwi_imi_rub': 'acwiimi',
    'gold_lbma_am_rub': 'gold',
    'rucbtrns': 'rucbitr',
}


def _source_label(column_name: str, names: dict) -> str:
    """Human-readable label for a raw table column via names.json asset slugs."""
    slug = MONTHLY_NAME_ALIASES.get(column_name)
    if slug is None:
        slug = re.sub(r'_(?:rub|usd)_growth$', '', column_name)
        slug = re.sub(r'_growth$', '', slug)
    entry = names.get(slug) or names.get(column_name)
    if not entry:
        return column_name
    label = entry.get('name', column_name)
    description = entry.get('description')
    return f'{label} [{description}]' if description else label


def _periods_by_column(args: argparse.Namespace) -> dict[str, tuple[str, str]]:
    """column -> (first period with data, last period with data) for one table."""
    if args.aggregate == 'month':
        text = (args.cache / sync_module.MONTHLY_CACHE_NAME).read_text(encoding='utf-8')
        periods = {period: sorted(values)
                   for period, values in emit.load_monthly_table(text).items()}
    else:
        text = (args.cache / sync_module.ANNUAL_CACHE_NAME).read_text(encoding='utf-8')
        _, table = emit.load_annual_table(text)
        periods = {period: sorted(values) for period, values in table.items()}
    spans: dict[str, tuple[str, str]] = {}
    for period, columns in periods.items():
        for column in columns:
            first, last = spans.get(column, (period, period))
            spans[column] = (min(first, period), max(last, period))
    return spans


def _print_ticker_section(args: argparse.Namespace, used: set) -> None:
    """List (or snippet) the /data/<TICKER>.json histories the site serves."""
    tickers_path = PACKAGE_DIR / 'tickers.json'
    if not tickers_path.exists():
        return
    tickers = json.loads(tickers_path.read_text(encoding='utf-8'))
    if not args.snippet:
        print('\nLive tickers (the ONLY histories the site serves from '
              '/data/<TICKER>.json; needs sync, any other ticker 404s):')
    for ticker, meta in tickers.items():
        label = f"{meta['name']} [{meta['provider']}, {meta['level']}]"
        cached = 'd' if (args.cache / 'tickers' / f'{ticker}.json').exists() else ' '
        if args.snippet:
            print(f'# {ticker}  {meta["currency"]}  {label}')
            print(f'# also add "{ticker}" to "live_tickers" and run sync')
            print(f'# {{ "name": "{meta["name"]}", "column": "json:{ticker}", '
                  f'"ticker": "{ticker}" }},')
        else:
            mark = '*' if ticker in used else ' '
            print(f'{mark}{cached} {ticker:12} {meta["currency"]}  {label}')


def cmd_catalog(args: argparse.Namespace) -> int:
    """`catalog` subcommand: list available source columns with names and history."""
    names_path = PACKAGE_DIR / 'names.json'
    names = json.loads(names_path.read_text(encoding='utf-8')) if names_path.exists() else {}
    config = load_config(args.config)
    used = set()
    for column in config.get('columns', []):
        for key in ('column', 'month_column', 'ticker'):
            if column.get(key):
                used.add(column[key])

    spans = _periods_by_column(args)
    for column in sorted(spans):
        first, last = spans[column]
        mark = '*' if column in used else ' '
        if args.snippet:
            print(f'# {column}  {_source_label(column, names)}  ({first}..{last})')
            print(f'# {{ "name": "{_source_label(column, names)}", '
                  f'"column": "{column}" }},')
        else:
            print(f'{mark} {column:34} {first}..{last}  {_source_label(column, names)}')

    _print_ticker_section(args, used)

    if args.snippet:
        print('#\n# uncomment a pair (or write your own) in', args.config)
    else:
        print('\n* = already used by', args.config.name,
              '| d = daily JSON already in cache/tickers/')
        if args.aggregate == 'month':
            print('These are ALL true monthly series the site publishes; every other')
            print('asset gets monthly projection by spreading its ANNUAL return')
            print('(1+a)^(1/12)-1 - see `catalog` without --aggregate for the full list.')
        print('add an asset: copy a "column" value into a config entry, '
              'see the section "Updating market data" in README.md')
    return 0


def build_parser() -> argparse.ArgumentParser:
    """Assemble the argparse tree for all subcommands."""
    parser = argparse.ArgumentParser(prog='capital_gain',
                                     description='capital-gain.ru data importer')
    parser.add_argument('--config', type=Path, default=DEFAULT_CONFIG,
                        help='column/source configuration (default: %(default)s)')
    parser.add_argument('--cache', type=Path, default=DEFAULT_CACHE,
                        help='raw data cache directory (default: %(default)s)')
    sub = parser.add_subparsers(dest='command', required=True)

    sub.add_parser('sync', help='download raw data into the cache (network)')

    catalog_parser = sub.add_parser('catalog',
                                    help='list available source columns (offline)')
    catalog_parser.add_argument('--aggregate', choices=['year', 'month'], default='year',
                                help='which table to list (default: %(default)s)')
    catalog_parser.add_argument('--snippet', action='store_true',
                                help='print commented JSON entries to paste into the config')

    emit_parser = sub.add_parser('emit', help='render CSV from cache (offline, deterministic)')
    emit_parser.add_argument('--aggregate', choices=['year', 'month'], default='year',
                             help='row period of the projection (default: %(default)s)')
    emit_parser.add_argument('--nominal', action='store_true',
                             help='nominal returns instead of inflation-adjusted (real) ones')
    emit_parser.add_argument('--output', type=Path, help='write to file instead of stdout')

    check_parser = sub.add_parser('check', help='compare emit output with a reference CSV')
    check_parser.add_argument('--aggregate', choices=['year', 'month'], default='year',
                              help='row period of the projection (default: %(default)s)')
    check_parser.add_argument('--reference', type=Path, default=DEFAULT_REFERENCE,
                              help='reference config_returns.csv (default: %(default)s)')
    check_parser.add_argument('--tolerance', type=float, default=1.5,
                              help='max allowed per-cell difference, p.p. (default: %(default)s)')
    check_parser.add_argument('--nominal', action='store_true',
                              help='compare nominal projection (reference must be nominal too)')
    return parser


def _force_utf8_output() -> None:
    """Ensure Cyrillic output survives Windows consoles (default cp1252)."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, 'reconfigure', None)
        if reconfigure is not None:
            reconfigure(encoding='utf-8')


def main(argv: list[str] | None = None) -> int:
    """Entry point: parse arguments and dispatch to a subcommand."""
    _force_utf8_output()
    args = build_parser().parse_args(argv)
    handlers = {'sync': cmd_sync, 'emit': cmd_emit, 'check': cmd_check,
                'catalog': cmd_catalog}
    try:
        return handlers[args.command](args)
    except (OSError, ValueError) as exc:
        # CLI-facing failures (missing cache/reference, bad data): one clean
        # message and a distinct exit code instead of a traceback
        print(f'{args.command} ERROR: {exc}', file=sys.stderr)
        return 2


if __name__ == '__main__':
    sys.exit(main())
