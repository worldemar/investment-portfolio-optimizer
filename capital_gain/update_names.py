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

"""One-off helper: regenerate names.json and tickers.json from the capital-gain.ru JS bundle.

The site keeps two parallel dictionaries in its frontend bundle: short asset
names (as shown in portfolio composition pickers) and long source descriptions.
Legend labels are built as 'SLUG - short name'. It also keeps the catalog of
`/data/<TICKER>.json` price histories it serves (the endpoint does NOT proxy
arbitrary MOEX tickers - only these). Download the bundle manually
(its file name is content-hashed):

    curl -s https://capital-gain.ru/app/ | grep -o 'index-[^"]*\\.js'
    curl -s -o /tmp/app.js https://capital-gain.ru/app/assets/index-<hash>.js

then run:  python capital_gain/update_names.py /tmp/app.js
"""

import json
import re
import sys
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
FIRST_KEY = 'acwiimi:`Акции всего мира'

TICKER_OBJECT = re.compile(r'\{[^{}]*?ticker:`([A-Z0-9]+)`[^{}]*?\}')
TICKER_FIELDS = re.compile(r'(currency|provider|name|group|subgroup|level):`?([^`,}]*)`?')


def extract_dict(js_text: str, start_key: str) -> dict[str, str]:
    """Extract a run of `key:`value`,...` pairs starting at the given key."""
    anchor = js_text.find(start_key)
    if anchor < 0:
        raise ValueError(f'anchor {start_key!r} not found in bundle')
    pairs = {}
    position = anchor
    pair = re.compile(r'([a-z0-9_]+):`((?:[^`\\]|\\.)*)`')
    while True:
        match = pair.match(js_text, position)
        if not match:
            break
        pairs[match.group(1)] = match.group(2)
        position = match.end()
        if js_text[position:position + 1] != ',':
            break
        position += 1
    return pairs


def extract_tickers(js_text: str) -> dict[str, dict]:
    """Extract the catalog of /data/<TICKER>.json histories the site serves."""
    tickers: dict[str, dict] = {}
    for match in TICKER_OBJECT.finditer(js_text):
        block = match.group(0)
        fields = dict(TICKER_FIELDS.findall(block))
        ticker = match.group(1)
        entry = {'currency': fields.get('currency', ''),
                 'provider': fields.get('provider', ''),
                 'name': fields.get('name', ''),
                 'level': fields.get('level', '').split('.')[-1]}
        # keep the richest occurrence (some tickers appear twice in the bundle)
        if ticker not in tickers or len(entry['name']) > len(tickers[ticker]['name']):
            tickers[ticker] = entry
    return dict(sorted(tickers.items()))


def main(bundle_path: str) -> int:
    """Build names.json and tickers.json from a downloaded JS bundle."""
    js_text = Path(bundle_path).read_text(encoding='utf-8')
    names = extract_dict(js_text, FIRST_KEY)
    first_desc = 'acwiimi:`MSCI ACWI IMI Net'
    descriptions = extract_dict(js_text, first_desc)
    combined = {
        slug: {'name': name, 'description': descriptions.get(slug, '')}
        for slug, name in names.items()
    }
    out = PACKAGE_DIR / 'names.json'
    out.write_text(json.dumps(combined, indent=2, ensure_ascii=False) + '\n', encoding='utf-8',
                   newline='\n')
    print(f'{out}: {len(combined)} assets')
    tickers = extract_tickers(js_text)
    out = PACKAGE_DIR / 'tickers.json'
    out.write_text(json.dumps(tickers, indent=2, ensure_ascii=False) + '\n', encoding='utf-8',
                   newline='\n')
    print(f'{out}: {len(tickers)} live tickers')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1]))
