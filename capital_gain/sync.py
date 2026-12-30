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

"""Network layer: refresh the on-disk cache of raw capital-gain.ru data.

Downloads the backtest wasm binary, extracts the embedded annual/monthly tables
and (optionally) raw ``/data/<TICKER>.json`` price histories. Every artifact is
recorded in ``manifest.json`` with source URL, fetch time and sha256, so the
offline ``emit`` step is traceable to an exact upstream snapshot.

The downloader is injectable (`fetcher` argument) which keeps tests offline.
"""

import hashlib
import json
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

from capital_gain.wasm_tables import extract_tables

MANIFEST_NAME = 'manifest.json'
ANNUAL_CACHE_NAME = 'annual_assets.csv'
MONTHLY_CACHE_NAME = 'monthly_assets.csv'
USER_AGENT = 'investment-portfolio-optimizer/capital_gain-sync'


def default_fetcher(url: str) -> bytes:
    """Fetch a URL into memory using stdlib urllib."""
    request = urllib.request.Request(url, headers={'User-Agent': USER_AGENT})
    with urllib.request.urlopen(request, timeout=60) as response:
        return response.read()


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _load_manifest(cache_dir: Path) -> dict:
    manifest_path = cache_dir / MANIFEST_NAME
    if manifest_path.exists():
        return json.loads(manifest_path.read_text(encoding='utf-8'))
    return {'entries': {}}


def _record(manifest: dict, name: str, url: str, data: bytes) -> None:
    manifest['entries'][name] = {
        'source_url': url,
        'fetched_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
        'sha256': _sha256(data),
        'bytes': len(data),
    }


def sync_wasm(config: dict, cache_dir: Path, fetcher=default_fetcher) -> dict:
    """Download the backtest wasm, extract embedded tables into cache, return manifest."""
    url = config['base_url'].rstrip('/') + config['wasm_path']
    wasm = fetcher(url)
    monthly, annual = extract_tables(wasm)
    cache_dir.mkdir(parents=True, exist_ok=True)
    manifest = _load_manifest(cache_dir)
    wasm_sha = _sha256(wasm)
    _record(manifest, ANNUAL_CACHE_NAME, url, annual.encode('utf-8'))
    _record(manifest, MONTHLY_CACHE_NAME, url, monthly.encode('utf-8'))
    manifest['wasm_sha256'] = wasm_sha
    (cache_dir / ANNUAL_CACHE_NAME).write_text(annual, encoding='utf-8', newline='\n')
    (cache_dir / MONTHLY_CACHE_NAME).write_text(monthly, encoding='utf-8', newline='\n')
    return manifest


def sync_tickers(config: dict, cache_dir: Path, manifest: dict, fetcher=default_fetcher) -> None:
    """Download raw daily JSON for configured live tickers into cache/tickers/."""
    tickers_dir = cache_dir / 'tickers'
    for ticker in config.get('live_tickers', []):
        url = f"{config['base_url'].rstrip('/')}/data/{ticker}.json"
        data = fetcher(url)
        json.loads(data)  # fail fast on anything that is not valid JSON (e.g. an error page)
        tickers_dir.mkdir(parents=True, exist_ok=True)
        (tickers_dir / f'{ticker}.json').write_bytes(data)
        _record(manifest, f'tickers/{ticker}.json', url, data)


def sync(config: dict, cache_dir: Path, fetcher=default_fetcher) -> Path:
    """Refresh all configured sources and write the manifest; returns the manifest path."""
    manifest = sync_wasm(config, cache_dir, fetcher)
    sync_tickers(config, cache_dir, manifest, fetcher)
    manifest_path = cache_dir / MANIFEST_NAME
    manifest_path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False) + '\n',
                             encoding='utf-8', newline='\n')
    return manifest_path
