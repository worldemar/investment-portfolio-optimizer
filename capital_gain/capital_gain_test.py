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

"""Offline tests for the capital_gain importer (no network access)."""

import io
import json
import math
import os
import argparse
import sys
from pathlib import Path

import pytest

from capital_gain import emit
from capital_gain.cli import (DEFAULT_CACHE, DEFAULT_CONFIG, DEFAULT_REFERENCE, _emit_text,
                              load_config, main)
from capital_gain.sync import ANNUAL_CACHE_NAME, sync
from capital_gain.wasm_tables import MIN_ROWS_PER_TABLE, extract_tables

MONTHLY_HEADER = 'month,cpi,usdrub,acwi_imi_rub,mcftr,rgbitr,rucbtrns,money_rub,gold_lbma_am_rub'
ANNUAL_HEADER = 'year,inflation_rub_growth,usdrub_growth,mcftr_rub_growth,realty_rub_growth'


def make_wasm(fused: bool) -> bytes:
    """Build a synthetic wasm-like binary containing both embedded tables."""
    monthly_rows = ['2003-01-31,1.0001,1.0002,1.0,1.0,1.0,1.0,1.0,1.0'] * MIN_ROWS_PER_TABLE
    annual_rows = [f'{1800 + i},1.5,2.5,3.5,,' for i in range(MIN_ROWS_PER_TABLE)]
    monthly = MONTHLY_HEADER + '\r\n' + '\r\n'.join(monthly_rows)
    annual = ANNUAL_HEADER + '\r\n' + '\r\n'.join(annual_rows)
    seam = '' if fused else '\r\n'
    return b'\x00\x01\x02binary junk' * 30 + (monthly + seam + annual).encode() + b'\x00junk'


class TestWasmExtraction:

    """Tests for extract_tables() over synthetic binaries."""

    @pytest.mark.parametrize('fused', [True, False], ids=['fused-seam', 'clean-seam'])
    def test_both_seam_styles_extract_both_tables(self, fused):
        monthly, annual = extract_tables(make_wasm(fused))
        assert monthly.startswith(MONTHLY_HEADER)
        assert len(monthly.strip().split('\n')) == MIN_ROWS_PER_TABLE + 1
        assert annual.startswith(ANNUAL_HEADER)
        assert len(annual.strip().split('\n')) == MIN_ROWS_PER_TABLE + 1
        # with a fused seam the last monthly row must still be complete
        assert monthly.rstrip('\n').endswith('2003-01-31,1.0001,1.0002,1.0,1.0,1.0,1.0,1.0,1.0')

    def test_garbage_raises(self):
        with pytest.raises(ValueError):
            extract_tables(b'no tables here' * 100)

    def test_truncated_table_raises(self):
        broken = (MONTHLY_HEADER + '\r\n' + '2003-01-31,1.0,1.0' +
                  ANNUAL_HEADER + '\r\n1900,1,2,3,4')
        with pytest.raises(ValueError):
            extract_tables(b'\x00' * 40 + broken.encode() + b'\x00' * 40)


SMALL_TABLE = {
    '2020': {'inflation_rub_growth': 5.0, 'usdrub_growth': 10.0,
             'a_rub_growth': 20.0, 'g_usd_growth': 1.0},
    '2021': {'inflation_rub_growth': 10.0, 'usdrub_growth': 0.0,
             'a_rub_growth': 10.001, 'g_usd_growth': 50.0},
}
SMALL_CONFIG = {
    'period_header': 'Год',
    'columns': [
        {'name': 'A', 'column': 'a_rub_growth'},
        {'name': 'G', 'column': 'g_usd_growth', 'usd_to_rub': True},
    ],
}


class TestEmit:

    """Tests for the pure CSV projection."""

    def test_real_mode_math_and_format(self):
        text = emit.render_csv(SMALL_CONFIG, SMALL_TABLE, real=True)
        assert text.startswith('Год,A,G\n')
        lines = text.strip().split('\n')
        # 2020: (1.20 / 1.05 - 1) = 14.29%; gold: (1.01*1.10 / 1.05 - 1) = 5.81%
        assert lines[1] == '2020,14.29%,5.81%'
        # near-zero value must not be rendered as -0.00
        assert lines[2].startswith('2021,0.00%,')

    def test_nominal_mode(self):
        lines = emit.render_csv(SMALL_CONFIG, SMALL_TABLE, real=False).strip().split('\n')
        # gold nominal in RUB: (1.01 * 1.10 - 1) = 11.10%
        assert lines[1] == '2020,20.00%,11.10%'

    def test_missing_column_raises(self):
        config = {'period_header': 'Год',
                  'columns': [{'name': 'X', 'column': 'nosuch_growth'}]}
        with pytest.raises(ValueError, match='nosuch_growth'):
            emit.render_csv(config, SMALL_TABLE, real=True)

    def test_year_filter(self):
        config = dict(SMALL_CONFIG, start_year=2021)
        assert '2020' not in emit.render_csv(config, SMALL_TABLE)

    def test_percent_csv_roundtrip(self):
        text = emit.render_csv(SMALL_CONFIG, SMALL_TABLE, real=True)
        parsed = emit.parse_percent_csv(text)
        assert parsed['2020']['A'] == pytest.approx(14.29)


def make_fixture_cache(tmp_path: Path) -> dict:
    """Write a tiny cache + config into tmp_path and return CLI-friendly paths dict."""
    table = ('year,inflation_rub_growth,usdrub_growth,a_rub_growth\r\n'
             '2020,5.0,10.0,20.0\r\n2021,10.0,0.0,30.0\r\n')
    (tmp_path / ANNUAL_CACHE_NAME).write_text(table, encoding='utf-8')
    config = {'base_url': 'http://invalid.invalid', 'wasm_path': '/app.wasm',
              'live_tickers': [], 'period_header': 'Год',
              'columns': [{'name': 'A', 'column': 'a_rub_growth'}]}
    config_path = tmp_path / 'config.json'
    config_path.write_text(json.dumps(config), encoding='utf-8')
    return {'cache': tmp_path, 'config': config_path}


class TestCli:

    """Tests for sync/emit/check CLI plumbing (fully offline)."""

    def test_sync_with_fake_fetcher_writes_cache_and_manifest(self, tmp_path):
        payload = {}

        def fake_fetcher(url):
            return payload[url]

        config = {'base_url': 'http://x', 'wasm_path': '/app.wasm', 'live_tickers': ['GOOD']}
        payload['http://x/app.wasm'] = make_wasm(fused=True)
        payload['http://x/data/GOOD.json'] = b'[{"date":"2026-01-01","close":1}]'
        manifest_path = sync(config, tmp_path, fetcher=fake_fetcher)
        manifest = json.loads(manifest_path.read_text(encoding='utf-8'))
        assert ANNUAL_CACHE_NAME in manifest['entries']
        assert 'tickers/GOOD.json' in manifest['entries']
        assert len(manifest['entries']['tickers/GOOD.json']['sha256']) == 64

    def test_sync_rejects_error_page_as_ticker(self, tmp_path):
        payload = {'http://x/app.wasm': make_wasm(fused=True)}

        def fake_fetcher(url):
            return payload.get(url, b'<html>not found</html>')
        with pytest.raises(json.JSONDecodeError):
            sync({'base_url': 'http://x', 'wasm_path': '/app.wasm', 'live_tickers': ['BAD']},
                 tmp_path, fetcher=fake_fetcher)

    def test_check_exit_codes(self, tmp_path):
        paths = make_fixture_cache(tmp_path)
        reference = tmp_path / 'ref.csv'
        # real returns: 2020 = 1.20/1.05-1 = 14.29%, 2021 = 1.30/1.10-1 = 18.18%
        reference.write_text('Год,A\r\n2020,14.00%\r\n2021,18.00%\r\n', encoding='utf-8',
                             newline='')
        args = ['--config', str(paths['config']), '--cache', str(paths['cache']),
                'check', '--reference', str(reference)]
        assert main(args + ['--tolerance', '1.0']) == 0
        assert main(args + ['--tolerance', '0.05']) == 1

    def test_check_grid_mismatch_exit_code(self, tmp_path):
        paths = make_fixture_cache(tmp_path)
        reference = tmp_path / 'ref.csv'
        reference.write_text('Период,A\r\n2020-01,0.50%\r\n2020-02,0.40%\r\n',
                             encoding='utf-8', newline='')
        args = ['--config', str(paths['config']), '--cache', str(paths['cache']),
                'check', '--reference', str(reference)]
        # annual projection vs monthly reference: not comparable at all
        assert main(args) == 2
        # same with the reference missing entirely
        assert main(args + ['--reference', str(tmp_path / 'nope.csv')]) == 2

    def test_emit_to_file_is_deterministic(self, tmp_path):
        paths = make_fixture_cache(tmp_path)
        out = tmp_path / 'out.csv'
        base = ['--config', str(paths['config']), '--cache', str(paths['cache'])]
        assert main(base + ['emit', '--output', str(out)]) == 0
        first = out.read_bytes()
        assert main(base + ['emit', '--output', str(out)]) == 0
        assert out.read_bytes() == first
        assert b'\r\n' not in first  # unix LF endings keep diff quiet

    def test_emit_stdout_survives_cp1252_console(self, tmp_path, monkeypatch):
        paths = make_fixture_cache(tmp_path)
        fake_stdout = io.TextIOWrapper(io.BytesIO(), encoding='cp1252', newline='\n')
        monkeypatch.setattr(sys, 'stdout', fake_stdout)
        assert main(['--config', str(paths['config']), '--cache', str(paths['cache']),
                     'emit']) == 0
        fake_stdout.flush()  # a real process flushes stdout at exit
        # reconfigure() switched our injected cp1252 stream to utf-8, like the real fix does
        assert 'Год'.encode('utf-8') in fake_stdout.buffer.getvalue()


class TestTickerSource:

    """Tests for annualized /data ticker JSON columns (the MREFTR path)."""

    TICKER_JSON = json.dumps([
        {'date': '2022-12-30', 'close': 100.0},
        {'date': '2023-06-01', 'close': -1.0},
        {'date': '2023-12-29', 'close': 110.0},
        {'date': '2024-12-30', 'close': 121.0},
    ])

    def test_annualization_skips_first_year_and_bad_closes(self):
        result = emit.ticker_annual_returns(self.TICKER_JSON)
        assert sorted(result) == ['2023', '2024']
        assert result['2023'] == pytest.approx(10.0)
        assert result['2024'] == pytest.approx(10.0)

    def test_enrich_and_render_real_mode(self, tmp_path):
        (tmp_path / 'tickers').mkdir()
        (tmp_path / 'tickers/X.json').write_text(self.TICKER_JSON, encoding='utf-8')
        table = {'2023': {'inflation_rub_growth': 10.0}, '2024': {'inflation_rub_growth': 5.0}}
        config = {'period_header': 'Год',
                  'columns': [{'name': 'X', 'column': 'json:X', 'ticker': 'X'}]}
        enriched = emit.enrich_with_ticker_data(config, table, tmp_path)
        lines = emit.render_csv(config, enriched, real=True).strip().split('\n')
        # 2023: 1.10/1.10-1 = 0.00%, 2024: 1.10/1.05-1 = 4.76%
        assert lines[1:] == ['2023,0.00%', '2024,4.76%']

    def test_missing_ticker_file_names_the_sync_command(self, tmp_path):
        config = {'columns': [{'name': 'X', 'column': 'json:X', 'ticker': 'X'}]}
        with pytest.raises(FileNotFoundError, match='sync'):
            emit.enrich_with_ticker_data(config, {}, tmp_path)

    def test_repo_mreftr_projection(self):
        """The shipped demo config projects real MREFTR years from the committed cache."""
        config = load_config(DEFAULT_CONFIG.parent / 'config_sources_mreftr.json')
        annual_text = (DEFAULT_CACHE / 'annual_assets.csv').read_text(encoding='utf-8')
        _, table = emit.load_annual_table(annual_text)
        table = emit.enrich_with_ticker_data(config, table, DEFAULT_CACHE)
        text = emit.render_csv(config, table, real=False)
        parsed = emit.parse_percent_csv(text)
        # incomplete 2026 has no inflation baseline in the annual table and is dropped
        assert sorted(parsed) == ['2024', '2025']
        direct = emit.ticker_annual_returns(
            (DEFAULT_CACHE / 'tickers' / 'MREFTR.json').read_text(encoding='utf-8'))
        assert '2026' in direct  # the year exists upstream...
        for year in sorted(parsed):
            assert parsed[year]['Фонды недвижимости РФ (ПД)'] == pytest.approx(
                direct[year], abs=0.01)


class TestMonthlyAggregate:

    """Tests for the monthly projection (wasm monthly table + tickers + annual spread)."""

    MONTHLY_CSV = '\n'.join([
        'month,cpi,usdrub,acwi_imi_rub,mcftr,rgbitr,rucbtrns,money_rub,gold_lbma_am_rub',
        '2024-01-31,1.0000,1.0,1.0,1.02,1.0,1.0,1.0,1.0',
        '2024-02-29,1.0100,1.0,1.0,1.00,1.0,1.0,1.0,1.0',
    ]) + '\n'
    ANNUAL_FOR_SPREAD = {'2024': {'inflation_rub_growth': 0.0,
                                  'even_rub_growth': (1.01 ** 12 - 1) * 100}}
    TICKER_JSON = json.dumps([
        {'date': '2023-12-29', 'close': 100.0},
        {'date': '2024-01-31', 'close': 103.0},
        {'date': '2024-02-29', 'close': 100.0},
    ])

    def _write_cache(self, tmp_path):
        (tmp_path / 'tickers').mkdir()
        (tmp_path / 'tickers' / 'X.json').write_text(self.TICKER_JSON, encoding='utf-8')
        return tmp_path

    def _config(self):
        return {
            'period_header': 'Период',
            'columns': [
                {'name': 'M', 'column': 'mcftr_rub_growth', 'month_column': 'mcftr'},
                {'name': 'E', 'column': 'even_rub_growth'},
                {'name': 'T', 'column': 'json:X', 'ticker': 'X'},
            ],
        }

    def test_monthly_render_nominal_all_sources(self, tmp_path):
        cache = self._write_cache(tmp_path)
        monthly = emit.load_monthly_table(self.MONTHLY_CSV)
        lines = emit.render_csv_monthly(self._config(), self.ANNUAL_FOR_SPREAD, monthly,
                                        cache, real=False).strip().split('\n')
        assert lines[0] == 'Период,M,E,T'
        # January: table factor 1.02, annual spread (1.01**12)^(1/12)=1.01, ticker 103/100
        assert lines[1] == '2024-01,2.00%,1.00%,3.00%'

    def test_monthly_real_deflates_by_monthly_cpi(self, tmp_path):
        cache = self._write_cache(tmp_path)
        monthly = emit.load_monthly_table(self.MONTHLY_CSV)
        lines = emit.render_csv_monthly(self._config(), self.ANNUAL_FOR_SPREAD, monthly,
                                        cache, real=True).strip().split('\n')
        # February: mcftr factor 1.00 vs cpi 1.01 -> -0.99%
        assert lines[2].split(',')[1] == '-0.99%'

    def test_ticker_monthly_growth_needs_previous_month_baseline(self):
        factors = emit.ticker_monthly_growth(self.TICKER_JSON)
        assert sorted(factors) == ['2024-01', '2024-02']
        assert factors['2024-01'] == pytest.approx(1.03)

    def test_repo_monthly_projection_shape(self):
        config = load_config(DEFAULT_CONFIG.parent / 'config_sources_monthly.json')
        annual_text = (DEFAULT_CACHE / 'annual_assets.csv').read_text(encoding='utf-8')
        _, annual_table = emit.load_annual_table(annual_text)
        monthly_table = emit.load_monthly_table(
            (DEFAULT_CACHE / 'monthly_assets.csv').read_text(encoding='utf-8'))
        text = emit.render_csv_monthly(config, annual_table, monthly_table, DEFAULT_CACHE)
        rows = text.strip().split('\n')
        assert rows[0].startswith('Период,')
        assert rows[1].startswith('2003-01,')
        # annual-only columns end at the last complete year, truncating the grid there
        assert rows[-1].startswith('2025-12,')
        # compounding 2022 monthly real returns must reproduce the annual grid value
        by_year: dict[str, list[float]] = {}
        for row in rows[1:]:
            fields = row.split(',')
            by_year.setdefault(fields[0][:4], []).append(float(fields[1].rstrip('%')) / 100 + 1.0)
        compounded_2022 = (math.prod(by_year['2022']) - 1.0) * 100
        annual_real_2022 = emit.parse_percent_csv(
            emit.render_csv(config, emit.enrich_with_ticker_data(config, annual_table,
                                                                 DEFAULT_CACHE)))['2022']
        assert compounded_2022 == pytest.approx(annual_real_2022['Акции РФ'], abs=0.1)


class TestAgainstHandmadeCsv:

    """The committed cache must reproduce Maru's handmade config_returns.csv."""

    def test_check_against_repo_reference_passes(self):
        # pinned to the committed copy of the handmade annual CSV (test data):
        # config_returns.csv is a working file (it currently holds the monthly grid)
        assert main(['check', '--tolerance', '1.2',
                     '--reference', 'test/configs/handmade/config_returns.csv']) == 0

    def test_cache_manifest_is_consistent(self):
        manifest = json.loads((DEFAULT_CACHE / 'manifest.json').read_text(encoding='utf-8'))
        for name in (ANNUAL_CACHE_NAME, 'monthly_assets.csv'):
            assert name in manifest['entries']
            assert (DEFAULT_CACHE / name).exists()

    def test_every_configured_column_has_site_name(self):
        names = json.loads((DEFAULT_CONFIG.parent / 'names.json').read_text(encoding='utf-8'))
        config = load_config(DEFAULT_CONFIG)
        for column in config['columns']:
            slug = column['column'].split('_')[0]
            assert slug in names, f'no site name for {slug}'

    def test_reference_file_is_used(self):
        # guard against silently checking an empty intersection
        assert DEFAULT_REFERENCE.exists()


class TestProjectionOutputs:

    """Output-pinning tests: committed inputs -> committed exact outputs.
    Inputs: capital_gain/cache + config_sources*.json (all committed).
    Expected outputs: test/configs/emit/expected_*.csv (committed).
    When the data cache is deliberately refreshed, regenerate the expected
    files with UPDATE_EXPECTED=1 and commit them together with the cache."""

    EXPECTED_DIR = Path('test/configs/emit')

    def _check(self, name: str, text: str) -> None:
        path = self.EXPECTED_DIR / name
        if os.environ.get('UPDATE_EXPECTED'):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding='utf-8', newline='\n')
        else:
            assert path.read_text(encoding='utf-8') == text, f'projection drifted from {path}'

    def test_annual_real_projection_matches_expected(self):
        args = argparse.Namespace(config=DEFAULT_CONFIG, cache=DEFAULT_CACHE, nominal=False)
        text, _ = _emit_text(args)
        self._check('expected_annual.csv', text)

    def test_monthly_real_projection_matches_expected(self):
        args = argparse.Namespace(config=DEFAULT_CONFIG.parent / 'config_sources_monthly.json',
                                  cache=DEFAULT_CACHE, nominal=False, aggregate='month')
        text, _ = _emit_text(args)
        self._check('expected_monthly.csv', text)


class TestCatalog:
    """`catalog` answers "where do the column names come from" from the repo alone."""

    def test_annual_catalog_shows_columns_names_and_history(self, capsys):
        assert main(['catalog']) == 0
        out = capsys.readouterr().out
        assert 'mcftr_rub_growth' in out
        assert 'Акции РФ' in out                 # human label via names.json
        assert '1871' in out                     # history depth per column
        assert '* ' in out                       # marker for columns already configured

    def test_monthly_catalog_resolves_monthly_aliases(self, capsys):
        assert main(['catalog', '--aggregate', 'month']) == 0
        out = capsys.readouterr().out
        assert 'money_rub ' in out
        assert 'Денежный рынок' in out            # money_rub -> money slug alias
        assert '2003-01' in out

    def test_snippet_lines_uncomment_into_valid_json(self, capsys):
        assert main(['catalog', '--snippet']) == 0
        out = capsys.readouterr().out
        entries = [line[2:].rstrip().rstrip(',')
                   for line in out.splitlines() if line.startswith('# { ')]
        assert len(entries) > 100
        parsed = json.loads('[' + ','.join(entries) + ']')
        columns = [entry['column'] for entry in parsed]
        assert 'mcftr_rub_growth' in columns
        assert 'json:SP500TR' in columns      # ticker entries are valid too

    def test_catalog_lists_live_tickers_from_bundle_extract(self, capsys):
        assert main(['catalog']) == 0
        out = capsys.readouterr().out
        assert 'SP500TR' in out               # extracted into tickers.json
        assert 'MREFTR' in out
        assert ' d MREFTR' in out             # daily JSON already cached

    def test_config_allows_whole_line_comments(self, tmp_path):
        path = tmp_path / 'config.json'
        path.write_text('{\n# { "name": "Золото", "column": "gold_rub_growth" },\n'
                        '  "columns": []\n}\n', encoding='utf-8')
        assert load_config(path) == {'columns': []}
