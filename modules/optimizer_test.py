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

import functools
import pickle
import pytest
from modules import data_filter
from modules.optimizer import _parse_args

YEARS = [str(2000 + i) for i in range(23)]
ARGV0 = ['optimizer.py']


def parse(*flags):
    return _parse_args(ARGV0 + list(flags))


class TestRangeSelector:
    """--ranges accepts fixed selectors and arbitrary window-N values"""

    def test_legacy_years_alias_still_parses(self):
        args = parse('--years', 'window-5')
        assert list(args.ranges(YEARS)) == list(data_filter.years_sliding_window(
            YEARS, window_size=5))

    def test_arbitrary_window_matches_data_filter(self):
        args = parse('--ranges', 'window-7')
        legacy = functools.partial(data_filter.years_sliding_window, window_size=7)
        assert list(args.ranges(YEARS)) == list(legacy(YEARS))

    def test_window_not_shorter_than_history_uses_full_range(self):
        args = parse('--ranges', 'window-36')
        assert list(args.ranges(YEARS)) == [(YEARS[0], YEARS[-1])]

    def test_fixed_selectors_still_work(self):
        args = parse('--ranges', 'all-to-all')
        assert list(args.ranges(YEARS)) == list(data_filter.years_all_to_all(YEARS))

    @pytest.mark.parametrize('value', ['window-1', 'window-0', 'window-x', 'window', 'bogus'])
    def test_invalid_values_rejected(self, value):
        with pytest.raises(SystemExit):
            parse('--ranges', value)

    def test_selector_is_picklable_for_spawn_workers(self):
        # Windows worker processes are spawned via pickle (closures fail there:
        # "Can't get local object ..."), so window selectors must be picklable
        unpickled = pickle.loads(pickle.dumps(parse('--ranges', 'window-5').ranges))
        assert list(unpickled(YEARS)) == list(data_filter.years_sliding_window(YEARS, 5))
