#!/usr/bin/env python3

# Investment Portfolio Optimizer
# Copyright (C) 2024  Vladimir Looze
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# it at your option any later version. See LICENSE.
"""
Bit-exactness tests: numpy vectorized pipeline must produce the same
float32 payloads as the pure-Python Portfolio.simulate()+serialize() path.
"""

import random
import struct
import unittest

import numpy

from modules import data_filter, data_source, simulate_numpy
from modules.hull_filter import multilayer_hull_indices
from modules.portfolio import Portfolio

TEST_YEARS = [str(y) for y in range(2003, 2026)]
TEST_ASSETS = ['A', 'B', 'C', 'D', 'E', 'F', 'G', 'H']


def make_gains():
    rng = random.Random(42)
    return {year: [rng.uniform(-0.4, 0.6) + 1 for _ in TEST_ASSETS] for year in TEST_YEARS}


SELECTORS = [
    data_filter.years_first_to_last,
    data_filter.years_first_to_all,
    data_filter.years_all_to_last,
    data_filter.years_all_to_all,
] + [
    lambda years, w=w: data_filter.years_sliding_window(years, window_size=w)
    for w in (3, 5, 10, 20)
]


class TestBitExactSimulation(unittest.TestCase):

    def setUp(self):
        self.gains = make_gains()
        rng = random.Random(7)
        # 300 random allocations in 5% steps over 8 assets: sample uniformly
        # among compositions of 20 units into 8 parts (stars and bars) —
        # rejection-sampling the sum was ~22s of pure RNG per test
        self.allocations = []
        for _ in range(300):
            cuts = sorted(rng.sample(range(1, 28), 7))
            parts, prev = [], 0
            for cut in cuts:
                parts.append(cut - prev)
                prev = cut
            parts.append(28 - prev)
            self.allocations.append([part * 5 for part in parts])

    def test_allocations_matrix_matches_generator_order_and_values(self):
        matrix = simulate_numpy.allocations_matrix(4, 25)
        generated = list(data_source.all_possible_allocations(4, 25))
        self.assertEqual(len(generated), matrix.shape[0])
        self.assertEqual(generated, list(matrix.tolist()))

    def test_stats_bit_exact_for_all_selectors(self):
        weights_np = numpy.array(self.allocations, dtype=numpy.int32)
        for selector in SELECTORS:
            with self.subTest(selector=selector.__name__ or 'window'):
                stats_f32 = simulate_numpy.simulate_stats(weights_np, self.gains, selector)
                for idx, weights in enumerate(self.allocations):
                    scalar = Portfolio(assets=TEST_ASSETS, weights=list(weights))
                    scalar.simulate(year_range_selector_func=selector,
                                    asset_gain_per_year=self.gains)
                    packed_scalar = scalar.serialize()[:32]
                    packed_numpy = struct.pack('8f', *stats_f32[idx])
                    if packed_scalar != packed_numpy:
                        scalar_vals = struct.unpack('8f', packed_scalar)
                        numpy_vals = struct.unpack('8f', packed_numpy)
                        diff_cols = [i for i, (a, b) in enumerate(zip(scalar_vals, numpy_vals))
                                     if a != b]
                        self.fail(f'{selector}: row {idx} differs in cols {diff_cols}: '
                                  f'scalar={scalar_vals} numpy={numpy_vals}')

    def test_parallel_wrapper_bit_exact(self):
        # 8 copies of the 300 allocations so the matrix spans several blocks
        weights_np = numpy.array(self.allocations * 8, dtype=numpy.int32)
        for selector in (data_filter.years_first_to_last, data_filter.years_all_to_all):
            sequential = simulate_numpy.simulate_stats(weights_np, self.gains, selector)
            parallel = simulate_numpy.simulate_stats_parallel(
                weights_np, self.gains, selector, jobs=2, min_parallel_rows=64)
            self.assertEqual(sequential.tobytes(), parallel.tobytes(),
                             f'parallel wrapper changed bits for {selector}')

    def test_from_row_matches_deserialize_roundtrip(self):
        portfolio = Portfolio(assets=TEST_ASSETS, weights=[10, 20, 30, 40, 0, 0, 0, 0])
        portfolio.simulate(year_range_selector_func=data_filter.years_first_to_last,
                           asset_gain_per_year=self.gains)
        packed = portfolio.serialize()
        one = Portfolio.deserialize(packed, assets=TEST_ASSETS)
        row_stats = list(struct.unpack('8f', packed[:32]))
        row_weights = list(struct.unpack('8i', packed[32:]))
        rebuilt = Portfolio.from_row(row_stats, row_weights, TEST_ASSETS)
        self.assertEqual(one.stat, rebuilt.stat)
        self.assertEqual(one.weights, rebuilt.weights)
        self.assertEqual(list(one.stat.keys()), list(rebuilt.stat.keys()))


class TestHullFilterEquivalence(unittest.TestCase):
    """multilayer_hull_indices must keep the same point set as pyhull-based
    data_filter.multilayer_convex_hull on the same input."""

    def test_same_kept_set_as_pyhull(self):
        rng = random.Random(123)
        n = 5000
        raw = [(rng.gauss(0, 1), rng.gauss(0, 1)) for _ in range(n)]
        # add duplicates to exercise duplicate handling
        raw += raw[:200]
        num_assets = [rng.randint(1, 8) for _ in raw]

        class CountedPortfolio:
            # pylint: disable=too-few-public-methods
            def __init__(self, cnt):
                self._cnt = cnt

            def number_of_assets(self):
                return self._cnt

        class XY(data_filter.PortfolioXYTuplePoint):
            # pylint: disable=super-init-not-called, unused-argument
            def __new__(cls, xy, cnt):
                obj = tuple.__new__(cls, xy)
                obj._cnt = cnt
                return obj

            def __init__(self, xy, cnt):
                self._cnt = cnt

            def portfolio(self):
                return CountedPortfolio(self._cnt)

        for hull_layers, edge_layers in [(3, 2), (1, 0), (0, 2), (5, 3), (1, 1)]:
            with self.subTest(hull=hull_layers, edge=edge_layers):
                scalar_points = [XY(xy, cnt) for xy, cnt in zip(raw, num_assets)]
                kept_scalar = data_filter.multilayer_convex_hull(
                    scalar_points, hull_layers, edge_layers)
                scalar_multiset = sorted((round(p[0], 9), round(p[1], 9)) for p in kept_scalar)
                xy_np = numpy.array(raw, dtype=numpy.float64)
                kept_idx = multilayer_hull_indices(
                    xy_np, numpy.array(num_assets), hull_layers, edge_layers)
                numpy_multiset = sorted((round(float(xy_np[i, 0]), 9), round(float(xy_np[i, 1]), 9))
                                        for i in kept_idx)
                self.assertEqual(len(scalar_multiset), len(numpy_multiset),
                                 'kept count differs')
                # coordinate multisets equal (duplicates collapse ambiguity tolerated)
                self.assertEqual(scalar_multiset, numpy_multiset)


if __name__ == '__main__':
    unittest.main()
