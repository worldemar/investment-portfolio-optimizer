#!/usr/bin/env python3

# Investment Portfolio Optimizer
# Copyright (C) 2024  Vladimir Looze
#
# This program is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# it at your option any later version. See LICENSE.
"""
Vectorized (numpy) portfolio simulation.

Produces exactly the same float32 stat columns as
Portfolio.simulate() + Portfolio.serialize() do one-by-one,
including the order of float operations (sequential loops
over years and year-ranges instead of BLAS reductions),
so the packed results are bit-identical to the pure-Python path.
"""

import numpy

# column order matches Portfolio.serialize(): 8f
COL_GAIN = 0
COL_POP_PERCENT = 1
COL_DIP_PERCENT = 2
COL_CAGR_PERCENT = 3
COL_VARIANCE = 4
COL_STDDEV = 5
COL_SHARPE = 6
COL_ULCER_PERCENT = 7


def allocations_matrix(assets_n: int, step: int) -> numpy.ndarray:
    """All allocations of 100 into assets_n parts with given step,
    same enumeration order as data_source.all_possible_allocations."""
    if 100 % step != 0:
        raise ValueError(f'cannot use step={step}, must be a divisor of 100')
    units = 100 // step

    def _compositions(parts: int, budget: int):
        # yields lists of length `parts` summing to budget (in units),
        # last part first-fixed order matching the recursive generator
        if parts == 1:
            yield [budget]
            return
        for first in range(budget + 1):
            for rest in _compositions(parts - 1, budget - first):
                yield [first] + rest

    result = numpy.fromiter(
        (u for alloc in _compositions(assets_n, units) for u in alloc),
        dtype=numpy.int32,
        count=-1).reshape(-1, assets_n)
    return result * step


def year_range_index_slices(years: list[str], year_range_selector_func) -> list[tuple[int, int]]:
    """Translate (year_from, year_to) name pairs to inclusive index slices."""
    index_of = {year: idx for idx, year in enumerate(years)}
    return [(index_of[start], index_of[end]) for start, end in year_range_selector_func(sorted(years))]


# pylint: disable=too-many-locals
def _simulate_range(allocations_w: numpy.ndarray, gain_matrix: numpy.ndarray,
                    start: int, end: int,
                    annual: numpy.ndarray) -> numpy.ndarray:
    """Vectorized copy of Portfolio._simulate_y2y for one year range.
    allocations_w: (m, n) int32 weights. gain_matrix: (years, n) float64 cash multipliers.
    annual: preallocated (m, Y) float64 scratch buffer.
    Returns (m, 6): gain, pop, dip, cagr, var, ulcer — in float64,
    performing the same sequence of float ops as the scalar code.
    Memory-wise: ulcer is computed before `annual` is overwritten with
    centered values for the variance pass, so no second (m, Y) copy is needed."""
    sub = gain_matrix[start:end + 1]          # (Y, n)
    years_n = end - start + 1
    # annual_gains[i, y] = sumprod(gain_matrix[y], weights_i) / 100
    # sequential over assets to match scalar summation order
    annual[:] = 0.0
    for asset_idx in range(allocations_w.shape[1]):
        annual[:, :years_n] += allocations_w[:, asset_idx:asset_idx + 1] * sub[:, asset_idx]
    annual[:, :years_n] /= 100.0

    # stat_gain = math.prod(annual_gains): sequential left-to-right
    stat_gain = numpy.ones(annual.shape[0], dtype=numpy.float64)
    for col in range(years_n):
        stat_gain *= annual[:, col]

    stat_pop = annual[:, :years_n].max(axis=1)
    stat_pop = numpy.where(stat_pop > 1, stat_pop - 1, 0.0)
    stat_dip = annual[:, :years_n].min(axis=1)
    stat_dip = numpy.where(stat_dip < 1, stat_dip - 1, 0.0)

    stat_cagr = stat_gain ** (1.0 / years_n) - 1.0

    # ulcer: sequential over years, vectorized over portfolios
    # (must run BEFORE annual is overwritten with centered values below)
    value = numpy.ones(annual.shape[0], dtype=numpy.float64)
    peak = numpy.ones(annual.shape[0], dtype=numpy.float64)
    sum_sq = numpy.zeros(annual.shape[0], dtype=numpy.float64)
    for col in range(years_n):
        value *= annual[:, col]
        numpy.maximum(peak, value, out=peak)
        drawdown = value / peak - 1.0
        sum_sq += drawdown * drawdown
    stat_ulcer = (sum_sq / years_n) ** 0.5

    # var = sum((ag - cagr - 1)**2) / (Y - 1): sequential summation over years.
    # keep scalar grouping: (ag - cagr) - 1, not ag - (cagr + 1);
    # center in-place in the annual buffer to avoid a second (m, Y) allocation
    annual[:, :years_n] -= stat_cagr[:, None]
    annual[:, :years_n] -= 1.0
    stat_var = numpy.zeros(annual.shape[0], dtype=numpy.float64)
    for col in range(years_n):
        stat_var += annual[:, col] * annual[:, col]
    stat_var /= (years_n - 1)

    return numpy.column_stack((stat_gain, stat_pop, stat_dip, stat_cagr, stat_var, stat_ulcer))


# pylint: disable=too-many-locals
def simulate_stats(allocations_w: numpy.ndarray, asset_gain_per_year: dict[str, list[float]],
                   year_range_selector_func, block_rows: int = 262144) -> numpy.ndarray:
    """Returns (m, 8) float32 array matching Portfolio.serialize() column order.
    Averaging over year ranges is accumulated sequentially in selector order,
    as the scalar code does with sum()/len().
    Portfolios are processed in blocks of `block_rows` rows so peak memory
    stays bounded no matter how large the allocation space is;
    per-row arithmetic and its order do not depend on the block size."""
    years = sorted(asset_gain_per_year.keys())
    gain_matrix = numpy.array([asset_gain_per_year[y] for y in years], dtype=numpy.float64)
    ranges = year_range_index_slices(years, year_range_selector_func)
    if not ranges:
        raise ValueError('year range selector produced no ranges')
    max_years = max(end - start + 1 for start, end in ranges)

    out = numpy.empty((allocations_w.shape[0], 8), dtype=numpy.float32)
    annual = numpy.empty((min(block_rows, allocations_w.shape[0]), max_years), dtype=numpy.float64)
    for row_start in range(0, allocations_w.shape[0], block_rows):
        block = allocations_w[row_start:row_start + block_rows]
        sums = numpy.zeros((block.shape[0], 6), dtype=numpy.float64)
        for start, end in ranges:
            sums += _simulate_range(block, gain_matrix, start, end, annual[:block.shape[0]])
        avg = sums / len(ranges)
        # the scalar code unpacks with: (sum(v)/len(s) for v in zip(*stats))
        # and stores each column divided independently — identical per column.
        stat_gain, stat_pop, stat_dip, stat_cagr, stat_var, stat_ulcer = \
            (avg[:, col] for col in range(6))
        stddev = stat_var ** 0.5
        block_out = out[row_start:row_start + block.shape[0]]
        with numpy.errstate(invalid='ignore'):
            sharpe = numpy.where(stddev != 0.0, stat_cagr / stddev, 0.0)
        block_out[:, COL_GAIN] = stat_gain
        block_out[:, COL_POP_PERCENT] = stat_pop * 100
        block_out[:, COL_DIP_PERCENT] = stat_dip * 100
        block_out[:, COL_VARIANCE] = stat_var
        block_out[:, COL_STDDEV] = stddev
        block_out[:, COL_SHARPE] = sharpe
        block_out[:, COL_CAGR_PERCENT] = stat_cagr * 100
        block_out[:, COL_ULCER_PERCENT] = stat_ulcer * 100
    return out
