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

import concurrent.futures
import logging
import multiprocessing
import os
import threading
import time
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
                   year_range_selector_func, block_rows: int = 262144,
                   progress_counter=None) -> numpy.ndarray:
    """Returns (m, 8) float32 array matching Portfolio.serialize() column order.
    Averaging over year ranges is accumulated sequentially in selector order,
    as the scalar code does with sum()/len().
    Portfolios are processed in blocks of `block_rows` rows so peak memory
    stays bounded no matter how large the allocation space is;
    per-row arithmetic and its order do not depend on the block size.
    `progress_counter` (optional multiprocessing.Value) is incremented once per
    completed year range, purely for progress reporting — it never feeds back
    into the numbers."""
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
            if progress_counter is not None:
                with progress_counter.get_lock():
                    progress_counter.value += 1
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


_WORKER = {}


def _worker_init(asset_gain_per_year, year_range_selector_func, progress_counter=None):
    _WORKER['asset_gain_per_year'] = asset_gain_per_year
    _WORKER['year_range_selector_func'] = year_range_selector_func
    _WORKER['progress_counter'] = progress_counter


def _worker_simulate(block):
    return simulate_stats(block, _WORKER['asset_gain_per_year'],
                          _WORKER['year_range_selector_func'],
                          progress_counter=_WORKER.get('progress_counter'))


# pylint: disable=too-many-arguments
# pylint: disable=too-many-positional-arguments
def simulate_stats_parallel(allocations: numpy.ndarray, asset_gain_per_year: dict,
                            year_range_selector_func, jobs: int = 0,
                            worker_memory_budget_bytes: int = 2_000_000_000,
                            min_parallel_rows: int = 65536) -> numpy.ndarray:
    '''Process-parallel wrapper around simulate_stats: splits the allocation
    matrix into row blocks, computes them in worker processes and
    concatenates the results in original order.
    Bit-exact vs the sequential call: every row is computed with the same
    operations in the same order no matter which rows share a block (see
    simulate_stats docstring about block_rows), so results are byte-identical
    regardless of job count or machine core count.
    jobs=0 picks os.cpu_count(); each worker holds a (block_rows x max_years)
    float64 buffer, block size is chosen so that all such buffers together
    stay within worker_memory_budget_bytes.'''
    total_rows = allocations.shape[0]
    if jobs == 0:
        jobs = os.cpu_count() or 1
    years = sorted(asset_gain_per_year.keys())
    ranges = year_range_index_slices(years, year_range_selector_func)
    if not ranges:
        raise ValueError('year range selector produced no ranges')
    logging.info('simulation: %s portfolios x %d ranges', f'{total_rows:,}', len(ranges))
    if len(ranges) > 3000:
        logging.info('runtime grows with the number of ranges: consider --ranges=window-N '
                     'instead of all-to-all for long (e.g. monthly) period grids')
    max_years = max(end - start + 1 for start, end in ranges)
    rows_per_worker = max(1024, worker_memory_budget_bytes // (jobs * max_years * 8))
    # aim for at least `jobs` blocks so no worker idles while whole blocks
    # wait for a single core; the 262144 row cap only protects the sequential
    # path's memory profile and must not decide how many workers we get
    rows_per_job = -(-total_rows // jobs)
    block_rows = min(262144, rows_per_worker, max(1024, rows_per_job), total_rows)
    blocks = [allocations[start:start + block_rows]
              for start in range(0, total_rows, block_rows)]
    logging.debug('simulation parallel: %d jobs, %d blocks of %d rows',
                  jobs, len(blocks), block_rows)
    logging.info('simulation: split into %d blocks', len(blocks))
    time_start = time.time()
    # work unit = one year range simulated for one row block ('range-blocks');
    # len(blocks) blocks each loop over the same len(ranges) ranges
    total_units = len(blocks) * len(ranges)
    counter = multiprocessing.Value('i', 0)

    stop_watch = threading.Event()

    def _watch():
        # workers finish their blocks in a crowd near the end (oversubscribed
        # cores), so block-completion lines alone leave a long silence first;
        # this single heartbeat line reports the shared progress regularly
        while not stop_watch.wait(10.0):
            done = counter.value
            logging.info('+%.1fs :: simulation progress %.1f%% (%d/%d range-blocks)',
                         time.time() - time_start, 100.0 * done / total_units,
                         done, total_units)

    watcher = threading.Thread(target=_watch, daemon=True)
    watcher.start()
    results: list[numpy.ndarray] = []
    try:
        if jobs <= 1 or total_rows < min_parallel_rows:
            for block in blocks:
                results.append(simulate_stats(block, asset_gain_per_year, year_range_selector_func,
                                              progress_counter=counter))
        else:
            results = [None] * len(blocks)  # type: ignore[list-item]
            with concurrent.futures.ProcessPoolExecutor(
                    max_workers=min(jobs, len(blocks)),
                    initializer=_worker_init,
                    initargs=(asset_gain_per_year, year_range_selector_func,
                              counter)) as pool:
                futures = {pool.submit(_worker_simulate, block): index
                           for index, block in enumerate(blocks)}
                for future in concurrent.futures.as_completed(futures):
                    results[futures[future]] = future.result()
    finally:
        stop_watch.set()
        watcher.join(timeout=1.0)
    logging.info('+%.1fs :: simulation progress 100.0%% (%d/%d range-blocks) done',
                 time.time() - time_start, counter.value, total_units)
    return numpy.concatenate(results)
