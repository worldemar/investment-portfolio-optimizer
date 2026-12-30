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


def years_first_to_last(years: list):
    '''single range, first year to last year'''
    yield years[0], years[-1]


def years_first_to_all(years: list):
    '''from first year to all later years'''
    for i in range(1, len(years)):
        yield years[0], years[i]


def years_sliding_window(years: list, window_size: int):
    '''all possible ranges of specified N years'''
    for i in range(len(years) - window_size):
        yield years[i],years[i + window_size]


def years_sliding_window_capped(years: list, window_size: int):
    '''all ranges of window_size periods; a window not shorter than the whole
    history yields a single full range (plain sliding window would yield none).
    Module-level function (not a closure) so worker processes can pickle it'''
    if window_size >= len(years):
        if len(years) >= 2:
            yield years[0], years[-1]
        return
    yield from years_sliding_window(years, window_size=window_size)


def years_all_to_last(years: list):
    '''all possible ranges ending at last year'''
    for i in range(len(years) - 1):
        yield years[i], years[-1]


def years_all_to_all(years: list):
    '''all possible year ranges (min 2 years)'''
    for idx_from in range(len(years) - 1):
        for idx_to in range(idx_from + 1, len(years)):
            yield years[idx_from], years[idx_to]
