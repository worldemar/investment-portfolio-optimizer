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

import sys
import time
import json
import logging
import os
import re
import argparse
from collections import deque
from concurrent.futures import ProcessPoolExecutor
from functools import partial
from multiprocessing import Process
from multiprocessing import Pipe
from modules import data_output
from modules import data_source
from modules import data_filter
from modules import hull_filter
from modules import simulate_numpy
from modules.portfolio import Portfolio
from modules.plotter import plotter_process_func
from modules.simulator import simulator_process_func
from modules.colors import ticker_color


logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s :: %(levelname)s :: %(message)s',
    datefmt='%Y-%m-%d %H:%M:%S'
)


def _parse_args(argv=None):
    fixed_selectors = {
        'first-to-last': data_filter.years_first_to_last,
        'first-to-all': data_filter.years_first_to_all,
        'all-to-last': data_filter.years_all_to_last,
        'all-to-all': data_filter.years_all_to_all,
    }

    def sliding_window(window_size: int):
        # functools.partial of a module-level function: worker processes are
        # spawned (pickled) on Windows, local closures cannot be pickled
        return partial(data_filter.years_sliding_window_capped, window_size=window_size)

    def range_selector(value: str):
        if value in fixed_selectors:
            return fixed_selectors[value]
        match = re.fullmatch(r'window-(\d+)', value)
        if not match or int(match.group(1)) < 2:
            raise argparse.ArgumentTypeError(
                f'unknown range selector {value!r}; expected one of '
                f'{", ".join(fixed_selectors)} or window-N with N >= 2')
        return sliding_window(int(match.group(1)))

    parser = argparse.ArgumentParser(
        prog=argv[0] if argv else None,
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
        epilog=', '.join([
            'Investment Portfolio Optimizer',
            'Copyright (C) 2024  Vladimir Looze'
        ]))
    parser.add_argument(
        '--precision', type=int, default=10,
        help='simulation precision: plot portfolios that have assets allocated\n'
             'to multiple of this percentage')
    parser.add_argument(
        '--hull', type=int, default=0,
        help='filter portfolios: use hull algorithm to plot only given ConvexHull layers '
             'of portfolios in coordinate space. Set to 0 to disable filter.')
    parser.add_argument(
        '--edge', type=int, default=0,
        help='filter portfolios: show edges of portfolio space '
             'by plotting portfolios having up to N assets allocated, '
             '-- Set to 0 to disable filter (will plot a lot, slow). '
             '-- Set to 1 to see pure portfolios (one asset = 100%%). '
             '-- Set to 2 to see lines connecting pure portfolios. ')
    parser.add_argument(
        '--min', action='store_true',
        help='plot theoretical portfolio that uses asset with minimum CAGR '
             'every year. Plotted as red square. ')
    parser.add_argument(
        '--max', action='store_true',
        help='plot theoretical portfolio that uses asset with maximum CAGR '
             'every year. Plotted as green square. ')
    parser.add_argument(
        '--ranges', '--years', dest='ranges', metavar='RANGE',
        type=range_selector, default='first-to-last',
        help='select period ranges to average simulation data from '
             '(a period is one CSV row: a year or a month): '
             + '; '.join(f'{opt} - {(func.__doc__ or "").strip()}' for opt, func in fixed_selectors.items())
             + '; window-N - all possible ranges of N periods, any N >= 2 '
               '(a window not shorter than the history uses the full range); '
               '--years is a legacy alias for --ranges'
    )

    parser.add_argument(
        '--config-colors', default='config_colors.json',
        help='path to json with color map for assets')
    parser.add_argument(
        '--config-portfolios', default='config_portfolios.json',
        help='path to json with static portfolios')
    parser.add_argument(
        '--config-returns', default='config_returns.csv',
        help='path to csv with yearly returns for assets')
    parser.add_argument(
        '--plot-dir', default='result',
        help='path to directory ta save plots')
    parser.add_argument(
        '--chunk', type=int, default=2**16,
        help='chunk size for data pipeline')
    parser.add_argument(
        '--pipeline', choices=['fast', 'legacy'], default='fast',
        help='fast: single-process numpy vectorized simulation and filtering; '
             'legacy: multiprocessing pipes + per-graph plotter processes')
    parser.add_argument(
        '--output-txt', default=None, metavar='DIRECTORY',
        help='instead of plots, save deterministic text dumps of the exact '
             'circles data (one JSON array per line, in draw order) to this '
             'directory; usable to diff pipelines/runs without comparing images')
    parser.add_argument(
        '--sim-jobs', type=int, default=0,
        help='worker processes for the vectorized simulation (0 = auto by cpu '
             'count, 1 = single process); results are bit-identical either way')
    parser.add_argument(
        '--plot-jobs', type=int, default=0,
        help='worker processes for rendering graphs in the fast pipeline '
             '(0 = auto, up to 4, 1 = sequential)')
    args = parser.parse_args(argv[1:] if argv else None)
    return args


# pylint: disable=too-many-locals
def main(argv):
    cmdline_args = _parse_args(argv)
    coords_tuples = [
        # Y, X
        (Portfolio.STAT_CAGR_PERCENT, Portfolio.STAT_VARIANCE),
        (Portfolio.STAT_CAGR_PERCENT, Portfolio.STAT_STDDEV),
        (Portfolio.STAT_CAGR_PERCENT, Portfolio.STAT_SHARPE),
        (Portfolio.STAT_CAGR_PERCENT, Portfolio.STAT_POP_PERCENT),
        (Portfolio.STAT_CAGR_PERCENT, Portfolio.STAT_DIP_PERCENT),
        (Portfolio.STAT_GAIN, Portfolio.STAT_VARIANCE),
        (Portfolio.STAT_GAIN, Portfolio.STAT_STDDEV),
        (Portfolio.STAT_GAIN, Portfolio.STAT_SHARPE),
        (Portfolio.STAT_GAIN, Portfolio.STAT_POP_PERCENT),
        (Portfolio.STAT_GAIN, Portfolio.STAT_DIP_PERCENT),
        (Portfolio.STAT_SHARPE, Portfolio.STAT_VARIANCE),
        (Portfolio.STAT_SHARPE, Portfolio.STAT_STDDEV),
        (Portfolio.STAT_SHARPE, Portfolio.STAT_POP_PERCENT),
        (Portfolio.STAT_SHARPE, Portfolio.STAT_DIP_PERCENT),
        (Portfolio.STAT_POP_PERCENT, Portfolio.STAT_VARIANCE),
        (Portfolio.STAT_POP_PERCENT, Portfolio.STAT_STDDEV),
        (Portfolio.STAT_POP_PERCENT, Portfolio.STAT_SHARPE),
        (Portfolio.STAT_DIP_PERCENT, Portfolio.STAT_VARIANCE),
        (Portfolio.STAT_DIP_PERCENT, Portfolio.STAT_STDDEV),
        (Portfolio.STAT_DIP_PERCENT, Portfolio.STAT_SHARPE),
        (Portfolio.STAT_CAGR_PERCENT, Portfolio.STAT_ULCER_PERCENT),
        (Portfolio.STAT_GAIN, Portfolio.STAT_ULCER_PERCENT),
        (Portfolio.STAT_SHARPE, Portfolio.STAT_ULCER_PERCENT),
        (Portfolio.STAT_POP_PERCENT, Portfolio.STAT_ULCER_PERCENT),
        (Portfolio.STAT_ULCER_PERCENT, Portfolio.STAT_VARIANCE),
        (Portfolio.STAT_ULCER_PERCENT, Portfolio.STAT_STDDEV),
        (Portfolio.STAT_ULCER_PERCENT, Portfolio.STAT_SHARPE),
    ]

    time_start = time.time()

    market_assets, market_yearly_gain = \
        data_source.read_capitalgain_csv_data(cmdline_args.config_returns)
    with open(cmdline_args.config_colors, 'r', encoding='utf-8') as json_file:
        config_colors = json.load(json_file)
    with open(cmdline_args.config_portfolios, 'r', encoding='utf-8') as json_file:
        config_portfolios = [
            Portfolio.static_portfolio(portfolio) for portfolio in json.load(json_file)
        ]

    colored_assets = {}
    for ticker in market_assets:
        colored_assets[ticker] = config_colors.get(ticker, ticker_color(ticker))

    num_errors = data_output.report_errors_in_portfolios(
        portfolios=config_portfolios, tickers_to_test=market_assets, color_map=colored_assets)
    if num_errors > 0:
        logging.error('Found %d invalid static portfolios', num_errors)
        return

    static_portfolios = config_portfolios
    if cmdline_args.min:
        static_portfolios.append(
            Portfolio.autoallocation_portfolio(allocation_func=min, color=[1,0,0,1], label='Minimum gain'))
    if cmdline_args.max:
        static_portfolios.append(
            Portfolio.autoallocation_portfolio(allocation_func=max, color=[0,1,0,1], label='Maximum gain'))

    static_portfolios_aligned_to_market = list(map(
        partial(Portfolio.aligned_to_market, market_assets=market_assets),
        static_portfolios))
    static_portfolios_simulated = list(map(
        partial(Portfolio.simulated,
                year_range_selector_func=cmdline_args.ranges,
                asset_gain_per_year=market_yearly_gain),
        static_portfolios_aligned_to_market))
    logging.info('%d static portfolios will be plotted on all graphs', len(static_portfolios_simulated))

    if cmdline_args.pipeline == 'fast':
        _run_fast_pipeline(cmdline_args, market_assets, market_yearly_gain,
                           static_portfolios_simulated, colored_assets, coords_tuples, time_start)
        return

    process_wait_list = []

    logging.info('+%.2fs :: preparing portfolio simulation data pipeline...', time.time() - time_start)
    simulated_source, simulated_sink = Pipe(duplex=False)
    process_wait_list.append(Process(
        target=simulator_process_func,
        kwargs={
            'assets': market_assets,
            'percentage_step': cmdline_args.precision,
            'year_range_selector_func': cmdline_args.ranges,
            'asset_gain_per_year': market_yearly_gain,
            'sink': simulated_sink,
            'chunk_size': cmdline_args.chunk,
        }
    ))
    coodr_pair_pipes = {
        coord_pair: dict(zip(('source', 'sink'), Pipe(duplex=False))) for coord_pair in coords_tuples
    }
    process_wait_list.append(Process(
        target=data_filter.queue_multiplexer,
        kwargs={
            'source': simulated_source,
            'sinks': list(pipe['sink'] for pipe in coodr_pair_pipes.values()),
        }
    ))
    for coord_pair in coords_tuples:
        process_wait_list.append(Process(
            target=plotter_process_func,
            kwargs={
                'assets': market_assets,
                'source': coodr_pair_pipes[coord_pair]['source'],
                'persistent_portfolios': static_portfolios_simulated,
                'coord_pair': coord_pair,
                'hull_layers': cmdline_args.hull,
                'edge_layers': cmdline_args.edge,
                'color_map': colored_assets,
                'plots_directory': cmdline_args.plot_dir,
                'output_txt_directory': cmdline_args.output_txt,
            }
        ))

    logging.info('+%.2fs :: data pipeline prepared', time.time() - time_start)

    deque(map(Process.start, process_wait_list), 0)
    logging.info('+%.2fs :: all processes started', time.time() - time_start)

    deque(map(Process.join, process_wait_list), 0)
    logging.info('+%.2fs :: graphs ready', time.time() - time_start)


# pylint: disable=too-many-locals
# pylint: disable=too-many-arguments
# pylint: disable=too-many-positional-arguments
def _run_fast_pipeline(cmdline_args, market_assets, market_yearly_gain,
                       static_portfolios_simulated, colored_assets, coords_tuples, time_start):
    """Single-process numpy pipeline: simulate all allocations as one matrix,
    filter with multilayer convex hull per coordinate pair, render with the
    same matplotlib code path as the legacy pipeline."""
    # pylint: disable=import-outside-toplevel
    import numpy
    time_sim_start = time.time()
    allocations = simulate_numpy.allocations_matrix(len(market_assets), cmdline_args.precision)
    logging.info('+%.2fs :: %s allocations generated',
                 time.time() - time_start, f'{allocations.shape[0]:,}')
    stats = simulate_numpy.simulate_stats_parallel(
        allocations, market_yearly_gain, cmdline_args.ranges, jobs=cmdline_args.sim_jobs)
    time_sim_end = time.time()
    logging.info('+%.2fs :: simulated %s portfolios (vectorized), %d year ranges',
                 time.time() - time_start, f'{stats.shape[0]:,}',
                 len(simulate_numpy.year_range_index_slices(
                     sorted(market_yearly_gain.keys()), cmdline_args.ranges)))
    num_assets = (allocations != 0).sum(axis=1)

    plot_jobs = cmdline_args.plot_jobs
    if plot_jobs == 0:
        plot_jobs = min(4, os.cpu_count() or 1)
    render_jobs = []
    for coord_pair in coords_tuples:
        # PortfolioXYTuplePoint stored (stat[y], stat[x]) — keep same axes for hull
        xy = numpy.column_stack((stats[:, _stat_column(coord_pair[0])],
                                 stats[:, _stat_column(coord_pair[1])])
                                ).astype(numpy.float64)
        kept_indices = hull_filter.multilayer_hull_indices(
            xy, num_assets, cmdline_args.hull, cmdline_args.edge)
        portfolios_for_plot = [
            Portfolio.from_row(stats[row].tolist(),
                               [int(w) for w in allocations[row]], market_assets)
            for row in kept_indices]
        portfolios_for_plot.extend(static_portfolios_simulated)
        portfolios_for_plot.sort(key=lambda x: -x.number_of_assets())
        plot_circles = list(map(
            partial(Portfolio.plot_circle_data,
                    coord_pair=coord_pair, color_map=colored_assets),
            portfolios_for_plot))
        if cmdline_args.output_txt:
            data_output.save_circles_txt(
                circles=plot_circles,
                xlabel=coord_pair[1],
                ylabel=coord_pair[0],
                title=f'{coord_pair[0]} vs {coord_pair[1]}',
                directory=cmdline_args.output_txt,
                filename=f'{coord_pair[0]} - {coord_pair[1]}',
            )
        elif plot_jobs > 1:
            render_jobs.append({
                'circles': plot_circles,
                'xlabel': coord_pair[1],
                'ylabel': coord_pair[0],
                'title': f'{coord_pair[0]} vs {coord_pair[1]}',
                'directory': cmdline_args.plot_dir,
                'filename': f'{coord_pair[0]} - {coord_pair[1]}',
                'asset_color_map': colored_assets,
            })
        else:
            data_output.draw_circles_with_tooltips(
                circles=plot_circles,
                xlabel=coord_pair[1],
                ylabel=coord_pair[0],
                title=f'{coord_pair[0]} vs {coord_pair[1]}',
                directory=cmdline_args.plot_dir,
                filename=f'{coord_pair[0]} - {coord_pair[1]}',
                asset_color_map=colored_assets,
            )
    if render_jobs:
        with ProcessPoolExecutor(
                max_workers=min(plot_jobs, len(render_jobs)),
                initializer=data_output.render_worker_init) as pool:
            deque(pool.map(data_output.render_circles_job, render_jobs, chunksize=1), 0)
    logging.info('+%.2fs :: graphs ready (fast pipeline, simulation took %.2fs)',
                 time.time() - time_start, time_sim_end - time_sim_start)


def _stat_column(stat_name):
    return {
        Portfolio.STAT_GAIN: simulate_numpy.COL_GAIN,
        Portfolio.STAT_POP_PERCENT: simulate_numpy.COL_POP_PERCENT,
        Portfolio.STAT_DIP_PERCENT: simulate_numpy.COL_DIP_PERCENT,
        Portfolio.STAT_CAGR_PERCENT: simulate_numpy.COL_CAGR_PERCENT,
        Portfolio.STAT_VARIANCE: simulate_numpy.COL_VARIANCE,
        Portfolio.STAT_STDDEV: simulate_numpy.COL_STDDEV,
        Portfolio.STAT_SHARPE: simulate_numpy.COL_SHARPE,
        Portfolio.STAT_ULCER_PERCENT: simulate_numpy.COL_ULCER_PERCENT,
    }[stat_name]


if __name__ == '__main__':
    if sys.version_info <= (3, 12):
        logging.error('Python 3.12 or higher required')
        sys.exit(1)
    main(sys.argv)
