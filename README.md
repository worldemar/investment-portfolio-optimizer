[![Prospector](https://github.com/worldemar/investment-portfolio-optimizer/actions/workflows/linter.yml/badge.svg)](https://github.com/worldemar/investment-portfolio-optimizer/actions/workflows/linter.yml)
[![Code QL](https://github.com/worldemar/investment-portfolio-optimizer/actions/workflows/codeql.yml/badge.svg)](https://github.com/worldemar/investment-portfolio-optimizer/actions/workflows/codeql.yml)
[![Coverage](https://github.com/worldemar/investment-portfolio-optimizer/actions/workflows/coverage.yml/badge.svg)](https://github.com/worldemar/investment-portfolio-optimizer/actions/workflows/coverage.yml)

### Investment portfolio optimizer

This simple script will simulate rebalancing portfolios with given set of assets and display statistics.

### How to use

- Install [uv](https://docs.astral.sh/uv/) and run `./install-venv.sh` — it creates `.venv`
  with runtime and dev tools from [pyproject.toml](pyproject.toml). All commands below
  assume uv (`uv run ...` works identically to the provided `*.sh` scripts).

- Get market data into [configs/config_returns.csv](configs/config_returns.csv): each row
  is one rebalancing period (a year or a month), each column is revenue from a
  corresponding asset. Two ways, pick one:

  **Bring your own data.** Copy
  [configs/config_returns.csv.example](configs/config_returns.csv.example) over and fill
  it in from any source you trust. The optimizer does not care where the numbers came
  from; keep line endings LF. This is the shortest path to your first graph.

  **Import from [capital-gain.ru](https://capital-gain.ru)** using the bundled importer.
  The imported asset set is *configured, not hardcoded*: the columns and their source
  series live in [capital_gain/config_sources.json](capital_gain/config_sources.json)
  (and [capital_gain/config_sources_monthly.json](capital_gain/config_sources_monthly.json)
  for the monthly grid). The available `"column"` values are the header of
  [capital_gain/cache/annual_assets.csv](capital_gain/cache/annual_assets.csv) - site
  series like `mcftr_rub_growth`; [capital_gain/names.json](capital_gain/names.json)
  gives a human-readable name for each. The files checked into this repo reflect the
  owner's picks (mostly Russian assets, inflation-adjusted), so **edit them first** -
  keep the columns you actually invest in and the projection shortens to the history
  they share. Then run one of:

  ```
  ./update-market-data.sh          # annual rebalancing grid
  ./update-market-data.sh month    # monthly grid (rebalancing "by salary")
  ```

  The script syncs the site's data, shows a review gate comparing the new projection
  against your current file, and only rewrites it after you confirm. It refuses to
  overwrite a file whose grid does not match the mode. The underlying primitives are
  `uv run python -m capital_gain sync|emit|check` - see
  [Updating market data from capital-gain.ru](#updating-market-data-from-capital-gainru)
  for details (asset list, tickers, nominal vs real returns).

- Open [configs/config_colors.json](configs/config_colors.json) and edit asset colors to your taste. Colors are defined by floating-point RGB values in range [0, 1].
- Open [configs/config_portfolios.json](configs/config_portfolios.json) and add portfolios that you'd like to plot at all times, they will be marked with an `X` on plots.
- Run `./run-optimizer.sh` (i.e. `uv run python -m modules.optimizer`) with parameters:
  - `--precision=10` - Precision is specified in percent. Asset allocation will be stepped according to this value, i.e. each asset will be allocated by multiple of 10%.
  - `--hull=1` - Use ConvexHull algorithm to select only edge-case portfolios. This considerably speeds up plotting.
    In most cases edge portfolios are most interesting anyway. `1` is the fastest, but does not plot too deep into portfolio cloud.
    If cloud edge is not very well resolved, try higher values. More portfolios will be plotted at the cost of plotting speed.
    Values higher than `3` are not very useful.
  - `--edge=2` - Use number of assets to select edge-case portfolios. `1` will plot only pure portfolios, i.e. havnig only 1 asset. `2` will plot portfolios having up to 2 assets and so on.
    Values higher than `3` are not very useful.
  - `--ranges=...` (legacy alias `--years`) - specify period range selection
    algorithm: `first-to-last`, `first-to-all`, `all-to-last`, `all-to-all` or
    `window-N` with any N >= 2 (a period is one CSV row - a year or a month;
    a window not shorter than the whole history uses the full range)
    - `first-to-last` - simulate single investment from first to last year in data
    - `first-to-all` - average of investments from starting year to all later years
    - `window-N` - average of all possible investment ranges of N periods
      (e.g. `window-3`: 3-year ranges for yearly data, 3-month ranges for monthly data)
    - `all-to-last` - average of investments from all years to last year
    - `all-to-all` - average of all possible investment ranges regardless of length
  - `--min` - Plot theoretical portfolio that allocates only one asset with worst GAGR every year
  - `--max` - Plot theoretical portfolio that allocates only one asset with best GAGR every year

Check PNG and SVG graphs in `result` folder for all portfolios performances.

### Development

Everything runs through uv; the GitHub workflows execute the very same scripts:

- `./run-pytest.sh` - unit tests + consistency battery (see [test](test/README.md))
- `./run-coverage.sh` - coverage including the optimizer subprocesses, writes `coverage.xml`
- `./run-lint.sh` - prospector with [ci/prospector.yml](ci/prospector.yml)

### Updating market data from capital-gain.ru

[capital_gain](capital_gain) package imports market data from
[capital-gain.ru](https://capital-gain.ru) instead of filling `configs/config_returns.csv` by hand:

- `python -m capital_gain sync` downloads the site's backtest calculation binary
  (`/app/app.wasm`) which has the full annual asset catalog embedded (50+ series since 1871,
  including secondary housing prices and bank deposits that have no standalone JSON endpoint),
  and stores extracted tables into `capital_gain/cache/` with a sha256 manifest.
- `python -m capital_gain emit` renders `config_returns.csv`-style text from the cache offline,
  deterministically. Default projection is inflation-adjusted (real) annual returns;
  add `--nominal` for full returns. Columns and source series are defined
  in [capital_gain/config_sources.json](capital_gain/config_sources.json).
- `python -m capital_gain check` compares the generated projection with `configs/config_returns.csv`
  and fails if any cell moved more than `--tolerance` percentage points (default 1.5).
  Use it as a review gate before overwriting your data file. Exit codes: `0` within
  tolerance, `1` differences to review, `2` nothing to compare (missing file, unreadable
  data or a different period grid) - `update-market-data.sh` treats `2` as a hard stop.

To keep an annual and a monthly file side by side, emit to a separate path
(`emit --aggregate=month --output configs/config_returns_monthly.csv`) and point the
optimizer at it with `--config-returns`.

All three steps at once: `./update-market-data.sh` - annual grid by default,
`./update-market-data.sh month` for the monthly one (sync, check, confirm, emit,
check; `--yes` for unattended use). The mode must match the grid the data file
currently holds - the script refuses to overwrite a monthly file with an annual
projection or vice versa. The primitives are the same:
`uv run python -m capital_gain ...`.

`capital_gain/names.json` holds short asset names and source descriptions extracted from
the site, to label graph legends like `REALTY - Жильё в РФ`; regenerate with
`python capital_gain/update_names.py <downloaded-bundle.js>`.

**Adding an asset:** run `python -m capital_gain catalog` (offline) - it lists every
importable column with its human name, description and available history, and marks the
ones the current config already uses. `catalog --aggregate month` lists true monthly
series; `catalog --snippet` prints ready-made JSON entries as comments. The source
configs allow whole-line `#` comments and ship with the full catalog commented out at
the bottom - uncomment an entry inside the `columns` array, then `emit` and `check`.

`catalog` also lists the live tickers of the second data source, daily-price histories
served as `https://capital-gain.ru/data/<TICKER>.json` (the `json:` columns). Note the
endpoint only answers for those ~64 tickers - it is not a general MOEX proxy, arbitrary
symbols 404. The list lives in [capital_gain/tickers.json](capital_gain/tickers.json)
and is extracted from the site bundle together with `names.json` by
`python capital_gain/update_names.py <downloaded-bundle.js>`.

Columns can also come from daily price JSONs: list the ticker in `live_tickers`
(downloaded into `cache/tickers/` by `sync`) and add `"ticker": "MREFTR"` to a column.
Such columns are annualized as last-close-of-year over last-close-of-previous-year,
so their history length equals the ticker's (e.g. [config_sources_mreftr.json](capital_gain/config_sources_mreftr.json)
adds Moscow Exchange real estate funds index TR - rental income included - but its
full years are only 2024..2025, which shortens the whole projection).

`emit --aggregate month` projects monthly periods (rows `2003-01`, header `Период`) for
monthly-rebalancing runs. Each column picks its monthly source: `month_column` takes true
monthly growth factors from the embedded monthly table (mcftr, money_rub, gold, ... since
2003), `ticker` takes month-over-month closes from the daily JSON, otherwise the annual
return is spread evenly across 12 months (`(1+annual)^(1/12)-1`, an approximation marked
by its source config, e.g. [config_sources_monthly.json](capital_gain/config_sources_monthly.json)).
Real mode deflates every month by the embedded monthly CPI. The grid spans only months
where all columns have data, so it ends at the last complete year - the same full-period
rule as the annual projection.

### What does it actually do?

Script will generate all possible investment portfolios with every asset allocated from 0 to 100% stepping according to `--precision` parameter.

Then every portfolio is simulated through market history, rebalancing at every step. Rebalancing assumes selling all assets with new prices and buying them back according to portfolio's asset allocation. For example:

| Asset1  | Asset2  | Asset1 (20%)           | Asset2 (80%)           | Portfolio value            |
| ------- | ------- | ---------------------- | ---------------------- | -------------------------- |
| (start) | (start) | 0.2                    | 0.8                    | 1                          |
| -10%    |  25%    | 0.2 - 10% = 0.18       | 0.8 + 25% = 1          | 0.18 + 1 = 1.18            |
|         |         | 1.18 * 20% = 0.236     | 1.18 * 80% = 0.944     | 1.18 = 0.236 + 0.944       |
|  15%    |  -5%    | 0.236 + 15% = 0.2714   | 0.944 - 5% = 0.8968    | 0.2714 + 0.8968 = 1.1682   |
|         |         | 1.1682 * 20% = 0.23364 | 1.1682 * 80% = 0.93456 | 1.1682 = 0.23364 + 0.93456 |

If `--hull` is specified and is not zero, script will use ConvexHull algorithm to select only edge-case portfolios. Edge cases are calculated separately for each plot.
If `--edge` is specified and is not zero, script will filter portfolios by number of assets, plotting only those that have specified number of them or less.

### Metrics

Every simulated portfolio gets scored with these values. They are used as graph axes
and are all listed in the tooltip of every plotted point.

Given the portfolio's value multiplier for every year of an investment range:

| Metric | Meaning |
| ------ | ------- |
| `Gain(x)` | Final portfolio value after the whole range, starting from `1`. `2.5` means the capital grew 2.5x. |
| `CAGR(%)` | Compound annual growth rate: constant yearly return that would produce the same `Gain`. |
| `Pop(%)` | Largest single-year gain in the range. `0` if every year was flat or negative. |
| `Dip(%)` | Largest single-year loss in the range (negative). `0` if no year was negative. |
| `Variance` | Sample variance of yearly returns around `CAGR`. |
| `Stddev` | Square root of `Variance` - the classic volatility number. |
| `Sharpe` | `CAGR / Stddev`. Return per unit of volatility. No risk-free rate is subtracted, so treat it as a relative ranking between portfolios, not an absolute quality score. |
| `Ulcer(%)` | Ulcer index: root-mean-square drawdown of the portfolio value from its own running peak over the range. See below. |

`Stddev` (and therefore `Sharpe` and `Variance`) treats an upswing exactly like a crash,
because a square does not care about the sign. `Dip` only sees the single worst year and
does not care whether the portfolio recovered in the next year or stayed at the bottom
for years. `Ulcer` is designed to fill that gap - it measures how deep **and** how long
the portfolio stayed under its previous peak:

```
Ulcer = sqrt( mean( Di^2 ) )         Di = value(i) / max(value(0)..value(i)) - 1
```

`value(0)` is the initial investment, so falling below the entry price counts as a
drawdown too. A sharp V-shaped crash that fully recovers gets a small `Ulcer`; a slow
grinding decline that ends at the same place gets a much larger one. `Ulcer` is expressed
in percent, like `Dip`.

Dividing `CAGR(%)` by `Ulcer(%)` gives a Sharpe-like ranking that penalizes actual pain
instead of symmetric volatility; on the `CAGR vs Ulcer` and `Sharpe vs Ulcer` graphs the
best portfolios are the ones closest to the top-left corner.

### Notes on averaging

Some graphs display `Pop`, `Dip` and `Ulcer` values for portfolios, meaning largest
yearly gain, largest yearly loss and average drawdown pain.
Since year selection algorithm could select more than one year, these values are averaged among all investment periods.
For example, consider two 3-year investment periods for asset within 4-year market data:
| Year | Asset1 | 3y-period 1 | 3y-period 2 |
| ---- | ------ | ----------- | ----------- |
| 2000 |  -10%  | ✅ | |
| 2001 | 10%    | ✅ | ✅ |
| 2002 | 10%    | ✅ | ✅ |
| 2003 | -5%    | | ✅ |

Two periods have largest dip of `-10%` and `-5%` respectively. If there were no dips (all gains are positive), largest dip is considered equal to `0%`.
|             | 3y-period 1 | 3y-period 2 |
| ----------- | ----------- | ----------- |
| Largest Dip | -10%        | -5%         |

Since there are two periods, **average largest dip** is `(-10% + -5%)/2 = -7.5%`
That is not the same as `10%` which is the largest dip overall, but expected largest dip in a random 3-year period within this year range.

### Demo SVGs

You need to download these SVGs to enable interactivity. Generated using `--precision=5 --hull=1 --edge=2`.

<img src="./image-demos/cagr_variance.svg" width="50%"><img src="./image-demos/cagr_stdev.svg" width="50%">
<img src="./image-demos/gain_sharpe.svg" width="50%"><img src="./image-demos/sharpe_variance.svg" width="50%">
