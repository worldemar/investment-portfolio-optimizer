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

import struct
from functools import partial
from math import prod as math_prod
from math import sumprod as math_sumprod


# pylint: disable=too-many-instance-attributes
class Portfolio:
    STAT_GAIN = 'Gain(x)'
    STAT_POP_PERCENT = 'Pop(%)'
    STAT_DIP_PERCENT = 'Dip(%)'
    STAT_CAGR_PERCENT = 'CAGR(%)'
    STAT_VARIANCE = 'Variance'
    STAT_STDDEV = 'Stddev'
    STAT_SHARPE = 'Sharpe'
    STAT_ULCER_PERCENT = 'Ulcer(%)'

    @staticmethod
    def static_portfolio(allocation: dict[str, int]):
        assets = list(allocation.keys())
        weights = list(allocation.values())
        return Portfolio(assets=assets, weights=weights, plot_always=True, plot_marker='X')

    @staticmethod
    def autoallocation_portfolio(plot_marker='s', allocation_func=None, color=None, label=''):
        return Portfolio(
            weights=[], assets=[],
            plot_always=True, plot_marker=plot_marker, color=color, label=label,
            allocation_func=allocation_func)

    # pylint: disable=too-many-arguments
    # pylint: disable=too-many-positional-arguments
    def __init__(self,
                 weights: list[int], assets: list[str],
                 plot_always=False, plot_marker='o', color=None, label='',
                 allocation_func=None):
        self.plot_marker = plot_marker
        self.plot_always = plot_always
        self.assets = assets
        self.weights = weights
        self.stat = {}
        self._number_of_assets = None
        self._allocation_func = allocation_func
        self._base_color = color
        self._label = label

    def aligned_to_market(self, market_assets: list):
        assets = self.assets
        weights = self.weights
        self.assets = market_assets
        self.weights = [0] * len(market_assets)
        for asset_idx, asset_name in enumerate(assets):
            self.weights[market_assets.index(asset_name)] = weights[asset_idx]
        return self

    @staticmethod
    def deserialize_iter(serialized_data, assets: list[str]):
        for portfolio_unpack in struct.iter_unpack(f'8f{len(assets)}i', serialized_data):
            portfolio = Portfolio(assets=assets, weights=[])
            portfolio.stat[Portfolio.STAT_GAIN], \
                portfolio.stat[Portfolio.STAT_POP_PERCENT], \
                portfolio.stat[Portfolio.STAT_DIP_PERCENT], \
                portfolio.stat[Portfolio.STAT_CAGR_PERCENT], \
                portfolio.stat[Portfolio.STAT_VARIANCE], \
                portfolio.stat[Portfolio.STAT_STDDEV], \
                portfolio.stat[Portfolio.STAT_SHARPE], \
                portfolio.stat[Portfolio.STAT_ULCER_PERCENT], \
                *portfolio.weights = portfolio_unpack
            yield portfolio

    @staticmethod
    def deserialize(serialized_data, assets: list[str]):
        portfolio = Portfolio(assets=assets, weights=[])
        portfolio.stat[Portfolio.STAT_GAIN], \
            portfolio.stat[Portfolio.STAT_POP_PERCENT], \
            portfolio.stat[Portfolio.STAT_DIP_PERCENT], \
            portfolio.stat[Portfolio.STAT_CAGR_PERCENT], \
            portfolio.stat[Portfolio.STAT_VARIANCE], \
            portfolio.stat[Portfolio.STAT_STDDEV], \
            portfolio.stat[Portfolio.STAT_SHARPE], \
            portfolio.stat[Portfolio.STAT_ULCER_PERCENT], \
            *portfolio.weights = struct.unpack(f'8f{len(assets)}i', serialized_data)
        return portfolio

    # stat assignment order in deserialize_iter/deserialize == serialize column order
    _SERIALIZED_STAT_ORDER = (STAT_GAIN, STAT_POP_PERCENT, STAT_DIP_PERCENT, STAT_CAGR_PERCENT,
                              STAT_VARIANCE, STAT_STDDEV, STAT_SHARPE, STAT_ULCER_PERCENT)

    @staticmethod
    def from_row(stats_8_values: list[float], weights: list[int], assets: list[str]):
        '''Rebuild a portfolio the same way deserialize_iter does from packed float32 rows.'''
        portfolio = Portfolio(assets=assets, weights=[])
        for stat_name, value in zip(Portfolio._SERIALIZED_STAT_ORDER, stats_8_values):
            portfolio.stat[stat_name] = value
        portfolio.weights = weights
        return portfolio

    def serialize(self):
        return struct.pack(
            f'8f{len(self.assets)}i',
            self.stat[Portfolio.STAT_GAIN],
            self.stat[Portfolio.STAT_POP_PERCENT],
            self.stat[Portfolio.STAT_DIP_PERCENT],
            self.stat[Portfolio.STAT_CAGR_PERCENT],
            self.stat[Portfolio.STAT_VARIANCE],
            self.stat[Portfolio.STAT_STDDEV],
            self.stat[Portfolio.STAT_SHARPE],
            self.stat[Portfolio.STAT_ULCER_PERCENT],
            *self.weights,
        )

    def number_of_assets(self):
        '''
        Number of asset weights that are not zero
        '''
        if self._number_of_assets is None:
            self._number_of_assets = len(list(filter(lambda weight: weight != 0, self.weights)))
        return self._number_of_assets

    def asset_allocation_error(self, market_assets: list, color_map: dict[str, tuple[int, int, int]]):
        if not all(asset in market_assets for asset in self.assets):
            return f'some tickers in portfolio are not in market data: {set(self.assets) - set(market_assets)}'
        if sum(value for value in self.weights) != 100:
            return f'sum of weights is not 100: {sum(self.weights)}'
        if not all(asset in color_map.keys() for asset in self.assets):
            return 'some tickers have no color defined, ' + \
                f'add them to asset_colors.py: {set(self.assets) - set(color_map.keys())}'
        return ''

    @staticmethod
    def _ulcer_percent(annual_gains):
        '''Ulcer index: root-mean-square drawdown of portfolio value from its running peak'''
        value = 1.0
        peak = 1.0
        sum_sq_drawdown = 0.0
        for gain in annual_gains:
            value = value * gain
            peak = max(peak, value)
            drawdown = value / peak - 1
            sum_sq_drawdown = sum_sq_drawdown + drawdown * drawdown
        return (sum_sq_drawdown / len(annual_gains)) ** 0.5

    # pylint: disable=too-many-locals
    @staticmethod
    def _simulate_y2y(year_range, allocation, asset_gain_per_year):
        year_start, year_end = year_range
        years_list = list(asset_gain_per_year.keys())
        years_range = years_list[years_list.index(year_start):years_list.index(year_end) + 1]
        annual_gains = [
            math_sumprod(asset_gain_per_year[year], allocation) / 100 for year in years_range
        ]
        stat_gain = math_prod(annual_gains)
        stat_pop = max(annual_gains)
        stat_pop = stat_pop - 1 if stat_pop > 1 else 0
        stat_dip = min(annual_gains)
        stat_dip = stat_dip - 1 if stat_dip < 1 else 0
        stat_cagr = stat_gain ** (1 / len(annual_gains)) - 1
        stat_var = sum(map(lambda ag: (ag - stat_cagr - 1) ** 2, annual_gains)) / (len(annual_gains) - 1)
        stat_ulcer = Portfolio._ulcer_percent(annual_gains)
        return stat_gain, stat_pop, stat_dip, stat_cagr, stat_var, stat_ulcer

    # pylint: disable=too-many-locals
    @staticmethod
    def _simulate_y2y_allocation_func(year_range, allocation_func, asset_gain_per_year):
        year_start, year_end = year_range
        years_list = list(asset_gain_per_year.keys())
        years_range = years_list[years_list.index(year_start):years_list.index(year_end) + 1]
        annual_gains = [
            allocation_func(asset_gain_per_year[year]) for year in years_range
        ]
        stat_gain = math_prod(annual_gains)
        stat_pop = max(annual_gains)
        stat_pop = stat_pop - 1 if stat_pop > 1 else 0
        stat_dip = min(annual_gains)
        stat_dip = stat_dip - 1 if stat_dip < 1 else 0
        stat_cagr = stat_gain ** (1 / len(annual_gains)) - 1
        stat_var = sum(map(lambda ag: (ag - stat_cagr - 1) ** 2, annual_gains)) / (len(annual_gains) - 1)
        stat_ulcer = Portfolio._ulcer_percent(annual_gains)
        return stat_gain, stat_pop, stat_dip, stat_cagr, stat_var, stat_ulcer

    def simulate(self, year_range_selector_func, asset_gain_per_year):
        if self._allocation_func:
            stats_per_year_range = list(map(
                partial(Portfolio._simulate_y2y_allocation_func,
                    allocation_func=self._allocation_func,
                    asset_gain_per_year=asset_gain_per_year),
                year_range_selector_func(sorted(asset_gain_per_year.keys()))
            ))
        else:
            stats_per_year_range = list(map(
                partial(Portfolio._simulate_y2y,
                    allocation=self.weights,
                    asset_gain_per_year=asset_gain_per_year),
                year_range_selector_func(sorted(asset_gain_per_year.keys()))
            ))
        stat_gain, stat_pop, stat_dip, stat_cagr, stat_var, stat_ulcer = \
            (sum(stat_values) / len(stats_per_year_range) for stat_values in zip(*stats_per_year_range))
        self.stat[Portfolio.STAT_GAIN] = stat_gain
        self.stat[Portfolio.STAT_POP_PERCENT] = stat_pop * 100
        self.stat[Portfolio.STAT_DIP_PERCENT] = stat_dip * 100
        self.stat[Portfolio.STAT_VARIANCE] = stat_var
        self.stat[Portfolio.STAT_STDDEV] = stat_var ** 0.5
        self.stat[Portfolio.STAT_SHARPE] = \
            stat_cagr / self.stat[Portfolio.STAT_STDDEV] if self.stat[Portfolio.STAT_STDDEV] else 0
        self.stat[Portfolio.STAT_CAGR_PERCENT] = stat_cagr * 100
        self.stat[Portfolio.STAT_ULCER_PERCENT] = stat_ulcer * 100

    def simulated(self, year_range_selector_func, asset_gain_per_year):
        self.simulate(year_range_selector_func=year_range_selector_func, asset_gain_per_year=asset_gain_per_year)
        return self

    def __repr__(self):
        weights_without_zeros = []
        for ticker, weight in zip(self.assets, self.weights):
            if weight == 0:
                continue
            weights_without_zeros.append(f'{ticker}: {weight}%')
        str_weights = ' - '.join(weights_without_zeros)
        return f'{self.stat} :: {str_weights}'

    def __weights_without_zeros(self):
        weights_without_zeros = []
        for ticker, weight in zip(self.assets, self.weights):
            if weight == 0:
                continue
            weights_without_zeros.append(f'{ticker}: {weight}%')
        return weights_without_zeros

    def plot_circle_tooltip_stats(self):
        return '\n'.join([f'{key:8s}: {value:.3f}' for key, value in self.stat.items()])

    def plot_circle_tooltip_assets(self):
        return '\n'.join(self.__weights_without_zeros())

    def plot_circle_color(self, color_map):
        color = self._base_color
        if color is None:
            color = [0, 0, 0, 1]
        for ticker, weight in zip(self.assets, self.weights):
            if ticker in color_map:
                color[0] = color[0] + color_map[ticker][0] * weight / 100
                color[1] = color[1] + color_map[ticker][1] * weight / 100
                color[2] = color[2] + color_map[ticker][2] * weight / 100
            else:
                raise RuntimeError(f'color map does not contain asset "{ticker}", add it to asset_colors.py')
        return (color[0] / max(color), color[1] / max(color), color[2] / max(color))

    def plot_circle_data(self, coord_pair: tuple[str, str], color_map: dict[str, tuple[int, int, int]]):
        if self._label:
            text = '\n'.join([
                self._label,
                '—' * len(self._label),
                self.plot_circle_tooltip_stats()
            ])
        else:
            text = '\n'.join([
                self.plot_circle_tooltip_assets(),
                '—' * max(len(x) for x in self.plot_circle_tooltip_assets().split('\n')),
                self.plot_circle_tooltip_stats()
            ])
        return {
            'x': self.stat[coord_pair[1]],
            'y': self.stat[coord_pair[0]],
            'text': text,
            'marker': self.plot_marker,
            'color': self.plot_circle_color(color_map),
            'size': 100 if self.plot_always else 50 / self.number_of_assets(),
            'linewidth': 0.5 if self.plot_always else 1 / self.number_of_assets(),
        }
