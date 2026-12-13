# Bullish Engulfing Strategy — Design, Discussion & Backtest Record

**Repository:** `akashdnb/algotrade`  
**Working branch:** `research/bullish-engulfing-equity`  
**Base development branch:** `feat/demand-analysis`  
**Status:** Research implementation; latest strategy variant requires a fresh successful run.  
**Last documented:** 2026-12-14

---

## 1. Purpose and scope

This document consolidates the design decisions, implementation history, assumptions, test setup, known results, limitations, and open questions discussed for the Bullish Engulfing equity strategy in this project.

The requested study was to backtest a Bullish Engulfing strategy described in a video across liquid Indian equities. The requested universe was the **Top 300 liquid stocks**. Work was explicitly isolated on a new branch and was not to be merged into another branch.

**Important source limitation:** The video URL or upload was not present in the discussion available for this work. Therefore, the initial strategy was a conventional body-only bullish-engulfing baseline, not a verified transcription of the video's complete rules. Later, a more selective declining-channel / full-range engulfing / limit-entry variant was implemented in the branch. Its rules are documented below. The exact video rules still need confirmation against the source video.

## 2. Decisions and discussion history

### 2.1 User requirements

- Backtest a Bullish Engulfing candlestick strategy.
- Use equity data over approximately the last year available.
- Use the Top 300 liquid stocks.
- Keep the work on a new branch.
- Do not merge the branch.

### 2.2 Branching decision

A separate research branch was created:

- `research/bullish-engulfing-equity`
- Based on `feat/demand-analysis`
- No merge was performed.

All follow-up work for this study should remain on this branch unless explicitly directed otherwise. The repository's `main` branch must not be used as a target for commits or merges.

### 2.3 Initial baseline versus later strategy refinement

The first pass deliberately used a simple body-only pattern to establish a measurable baseline. The initial report is retained as historical context but is now marked stale because the strategy was subsequently refined.

The later implementation adds:
1. A 15-session declining-channel precondition.
2. A full-range engulfing definition (including candle wicks).
3. A limit entry at the previous candle's open, active for three sessions.
4. A stop at the previous candle's low.
5. A time-based exit after a selected holding horizon, unless the stop is hit first.

The later rules are a research refinement, not confirmed video-derived rules.

## 3. Strategy specifications

### 3.1 Initial baseline (historical; not the current strategy)

The original baseline used daily candles and defined a bullish engulfing pattern as:

- Previous candle is bearish: previous close < previous open.
- Signal candle is bullish: current close > current open.
- Current real body engulfs the previous real body, inclusive of the boundaries.

Execution assumptions for the baseline:

- Signal observed at the signal candle close.
- Entry at the next trading session open.
- Exit at the close after N complete trading sessions.
- Tested holding horizons: 1, 3, 5, 10, and 20 sessions.

The baseline report is retained in `research/bullish-engulfing/report.json`, but it is explicitly marked `stale_preliminary_results`. Its metrics must not be presented as performance of the refined strategy.

### 3.2 Current branch implementation: declining channel + full-range engulfing

**Precondition — declining channel**

- Inspect the 15 complete sessions immediately before the signal day.
- The signal day itself is excluded from the precondition window to avoid look-ahead.
- Require negative ordinary-least-squares (OLS) regression slopes for both daily highs and daily lows.
- The 15 sessions must be consecutive in the market-session sequence.
- The precondition window is rejected if it contains an action-gap flag or missing high/low data.

This is an operational definition of a declining channel. It does not independently prove that the market is in a statistically significant trend or that the highs/lows form parallel channel boundaries.

**Signal — full-range bullish engulfing**

- The signal candle must close above its open.
- Its open must be less than or equal to the prior candle's low.
- Its close must be greater than or equal to the prior candle's high.
- Thus, the bullish signal candle covers the entire prior candle range, including wicks.
- Unlike the baseline, this current rule does not explicitly require the previous candle to be bearish; the full-range conditions are the operative pattern test in the script.

**Entry**

- Place a limit buy at the previous candle's open.
- Keep the order active for the next three trading sessions (D+1 through D+3).
- An entry is considered triggered on a session when that session's low is less than or equal to the limit price.
- If the limit is never reached during the three-session window, the signal expires without a trade.
- The model uses the limit price as the entry price; it does not model queue priority, partial fills, liquidity constraints, or intraday order-book behaviour.

**Stop-loss**

- Stop price is the previous candle's low.
- If a session opens at or below the stop, the assumed stop fill is the session open (gap-through treatment).
- If the session opens above the stop but trades down to or through it, the assumed fill is the stop price.
- Daily OHLC data cannot establish the sequence of intraday events. If the stop is touched on the entry session, the script assumes entry occurred first and stop second. This is an explicit path-order assumption, not observed tick-level sequencing.

**Exit**

- If the stop is not triggered, exit at the close after N sessions from entry.
- Horizons: 1, 3, 5, 10, and 20 sessions.
- A holding window is omitted for a horizon if required sessions are missing/non-consecutive or any session in the window is flagged for a possible corporate-action discontinuity.

## 4. Universe construction

The strategy uses a point-in-time Top 300 NSE equity universe:

- Source series: NSE `EQ`.
- Liquidity ranking: trailing 20-session median turnover.
- Membership size: 300 symbols.
- Membership refresh: monthly, with the most recently effective membership carried forward between refresh dates.
- Existing exclusions from `algotrade.core.universe.DEFAULT_EXCLUSIONS` are applied (the repository describes these as ETF exclusions).

This is intended to avoid using a single current constituent list for the entire historical period. The ranking is based on historical turnover and is refreshed through the period.

## 5. Data and test window

The committed market-data archive inspected for the first study contained:

- 512 sessions.
- 1,145,296 rows.
- First available session: 2024-09-20.
- Last available session: 2026-10-16.
- No rejected sessions recorded in the prior report.

The requested rolling one-year window as of 2026-12-13 would extend through 2026-12-13. The archive did not contain data through that date. Therefore, the tested period in the archived study was the latest complete 12-month window available:

- **Start:** 2025-10-16
- **End:** 2026-10-16

The data window must be updated when later daily bhavcopy files become available. Do not label the existing archive window as a full year through 2026-12-13.

## 6. Costs and sizing assumptions

The implementation uses:

- Notional budget per event: ₹20,000.
- Whole-share sizing: floor(₹20,000 / entry price), with a minimum of one share.
- Delivery brokerage/statutory charges: repository delivery rate card from `config/costs.yaml`.
- Spread/slippage proxy: 5 basis points one-way on entry value and 5 basis points one-way on exit value.
- No market-impact estimate.

Net return is computed from the simulated trade P&L after the delivery rate-card charges and the spread proxy, divided by actual deployed entry value. These costs are estimates and can differ materially from actual fills and broker-specific charges.

## 7. Corporate-action and discontinuity handling

The archive does not include a complete corporate-action adjustment-factor feed. The implementation therefore uses a conservative data-quality proxy rather than claiming fully adjusted prices.

A candle is flagged when:
- NSE `PREV_CLOSE` differs from the previous session's close by more than 0.5%, or
- The current open or close differs from `PREV_CLOSE` by more than 20%.

Signals are excluded when the signal candles are flagged. Trade outcomes are excluded for a horizon when the relevant holding window contains a flagged candle. The declining-channel lookback is also rejected if it contains a flagged candle.

**Residual risk:** This is not a complete corporate-action adjustment process. Smaller dividends or other corporate actions may not be identified by these thresholds and can still bias returns. Before treating results as production-grade, integrate authoritative split/bonus/dividend adjustment factors or a validated adjusted-price series and rerun.

## 8. Historical baseline results (body-only; stale)

These are the results from the original body-only baseline report, not the refined strategy currently implemented in the script.

| Holding horizon | Trades | Win rate | Average gross return | Average net return | Profit factor |
|---:|---:|---:|---:|---:|---:|
| 1 session | 2,886 | 32.8% | -0.22% | -0.62% | 0.43 |
| 3 sessions | 2,839 | 38.5% | -0.26% | -0.66% | 0.60 |
| 5 sessions | 2,806 | 38.1% | -0.32% | -0.72% | 0.65 |
| 10 sessions | 2,712 | 40.1% | -0.45% | -0.86% | 0.70 |
| 20 sessions | 2,483 | 40.9% | -0.64% | -1.05% | 0.74 |

Interpretation of the baseline only:

- Average gross and net returns were negative at all five horizons.
- Win rates were below 41%.
- Profit factor was below 1 at all horizons.
- This suggests the simple body-only pattern, with next-session-open entry and time exits, did not show positive expectancy in this sample under the stated cost assumptions.
- It does **not** establish that the refined strategy is ineffective, because the refined entry, stop, trend filter, and engulfing definition are materially different.

The initial baseline diagnostic reported 2,940 body-only pattern signals in the Top 300 universe and 7 signal events excluded for candle-level action-gap flags. Horizon-specific trade counts were lower because some windows were not eligible.

## 9. Current implementation and artifacts

The research branch contains:

- `scripts/backtest_bullish_engulfing.py` — implementation of the refined backtest.
- `research/bullish-engulfing/report.json` — prior baseline report, marked stale and carrying a note that a rerun is required.
- `research/bullish-engulfing/trades.csv` — trade-level output from the earlier run; must be regenerated for the refined strategy.

The script is intended to be run from the repository root:

```bash
python scripts/backtest_bullish_engulfing.py
```

The script writes:
- `research/bullish-engulfing/report.json`
- `research/bullish-engulfing/trades.csv`

**Execution status (updated 2026-12-14):** The refined script was successfully compiled and run in a fresh GitHub-hosted worker after fixing malformed literal newline escapes in the script. The run regenerated the report and trade CSV. The run used the archived 512-session dataset ending 2026-10-16. The refined results are now recorded in `report.json` and summarized below. This supersedes the earlier statement that the refined run was pending.

### 9.1 Refined strategy run results

| Holding horizon | Trades | Win rate | Average gross return | Average net return | Profit factor |
|---:|---:|---:|---:|---:|---:|
| 1 session | 87 | 27.6% | -0.18% | -0.58% | 0.34 |
| 3 sessions | 86 | 20.9% | -0.17% | -0.57% | 0.54 |
| 5 sessions | 84 | 20.2% | -0.26% | -0.66% | 0.48 |
| 10 sessions | 81 | 12.3% | -0.71% | -1.11% | 0.28 |
| 20 sessions | 78 | 7.7% | -0.92% | -1.32% | 0.22 |

Signal funnel: 357 full-range engulfing patterns found in the Top 300 universe; 201 rejected for no qualifying 15-session declining channel; 5 excluded for action-gap flags; 151 remained for entry evaluation; 87 triggered the limit within three sessions and 64 expired without entry. The generated trade CSV contains 87 rows.

The refined sample is small relative to the baseline. All five horizons show negative average gross and net returns and profit factors below 1 in this sample. The win rate declines as the holding horizon lengthens. This is a negative preliminary result for this exact parameterization, not proof that all variants of the concept fail. It remains subject to the execution, corporate-action, universe, and sample limitations documented elsewhere.

## 10. Evaluation methodology and interpretation

The implementation is an event-level study. Each qualifying signal produces a separate hypothetical trade outcome for each horizon. Outcomes can overlap in calendar time and can involve the same symbol.

Consequently:
- These results are not a compounded portfolio equity curve.
- They do not represent capital allocation across simultaneous signals.
- They do not provide portfolio drawdown, exposure, turnover, or capacity.
- Per-event ₹20,000 sizing is not the same as a portfolio constrained to a fixed total capital pool.
- Profit factor is computed over the set of per-trade net returns/P&L ratios as implemented; it is not a portfolio-level performance statistic.

A portfolio simulation would need explicit rules for:
- Maximum simultaneous positions.
- Capital allocation and cash constraints.
- Signal ranking when more than the available slots trigger.
- Re-entry rules and duplicate signals in the same symbol.
- Portfolio-level fees, slippage, exposure, and daily mark-to-market.
- Portfolio equity curve and drawdown.

No NIFTY 50 benchmark series was available in the inspected archive for the prior run, so no benchmark-relative performance claim is made.

## 11. Known limitations and risks

1. **Video strategy not yet verified:** No video source was supplied in the discussion. The rules in this document are the implemented research specification, not a claim about the video's exact instructions.
2. **Data end date:** The committed archive ends 2026-10-16, short of the requested period through 2026-12-13.
3. **Corporate actions:** Threshold-based discontinuity exclusion is not a substitute for full adjustment factors.
4. **Daily-bar execution:** Daily OHLC cannot determine intraday event order, exact limit fills, or stop execution quality.
5. **Limit-fill realism:** A low touching the limit is treated as a fill at the limit; queue position and partial fills are ignored.
6. **Spread and impact:** A fixed 5 bps one-way proxy is used; market impact is not modelled.
7. **Universe survivorship and point-in-time integrity:** Monthly turnover-based membership is intended to be point-in-time, but the source universe/exclusion methodology should be independently audited before production use.
8. **Overlapping events:** Trade-level outcomes are not a portfolio backtest and should not be interpreted as investable compounded returns.
9. **No benchmark:** No benchmark-relative alpha or beta is established.
10. **No robustness study yet:** No walk-forward, out-of-sample, parameter sensitivity, regime, sector, or statistical significance analysis is documented as completed.

## 12. Open questions and next steps

Priority order:

1. **Obtain the source video** (URL or upload) and extract its exact entry, exit, stop, trend, volume, support/resistance, and confirmation rules. Reconcile each rule against the current implementation explicitly.
2. **Rerun the refined script** in an environment with the repository archive and dependencies available. Verify the run completes and inspect the newly generated report and trades file.
3. **Refresh market data** through the intended end date (or clearly report the newest available date).
4. **Validate implementation** with unit tests for channel slope, consecutive sessions, engulfing boundaries, order expiry, limit fill, stop-gap fill, and stop-on-entry-day assumptions.
5. **Improve corporate-action handling** using authoritative adjustment data.
6. **Add execution realism** for limit fills, spread, slippage, partial fills, and market impact.
7. **Build a portfolio simulation** with capital limits, concurrent positions, and portfolio drawdown.
8. **Add benchmark comparison** once a correctly aligned benchmark series is available.
9. **Run robustness checks**: parameter sensitivity, out-of-sample/walk-forward, market regimes, sector splits, and statistical confidence intervals.
10. **Keep all work isolated** on `research/bullish-engulfing-equity`; do not merge unless explicitly requested.

## 13. Decision log

| Topic | Decision / current state |
|---|---|
| Market | NSE equities, `EQ` series |
| Universe | Point-in-time Top 300 by trailing 20-session median turnover |
| Refresh | Monthly |
| Initial pattern | Body-only bullish engulfing (historical baseline) |
| Current pattern | Bullish candle fully engulfs prior candle high-low range |
| Trend filter | 15 prior complete sessions; OLS slopes of highs and lows both negative |
| Entry | Limit at previous candle open, active for 3 sessions |
| Stop | Previous candle low; gap-through fills at open |
| Exit | Stop or close after 1/3/5/10/20 sessions |
| Event notional | ₹20,000 |
| Costs | Delivery rate card + 5 bps one-way spread proxy |
| Corporate actions | Threshold discontinuity exclusions; incomplete adjustment |
| Requested end | 2026-12-13 |
| Last available archive end in prior inspection | 2026-10-16 |
| Branch | `research/bullish-engulfing-equity` |
| Merge | Not performed; explicitly not requested |
| Refined run | Pending verification |
| Video rules | Pending source video |

---

**Research-use disclaimer:** This document records a backtest design and its limitations. It is not a recommendation to trade. Results are sensitive to data quality, execution assumptions, costs, and strategy definitions.
