# GOLDBEES previous-day liquidity breakout (research only)

This is a standalone research experiment. It does not import into or alter the production recommendation/rebalance pipeline.

## Data

Public source: [Pavanksudnc/indian-stock-market-minute-data](https://huggingface.co/datasets/Pavanksudnc/indian-stock-market-minute-data), MIT-licensed compilation of NSE minute candles sourced from Upstox historical candles. The source README says minute coverage ends 2026-11-14 and refreshes about monthly. GOLDBEES is in `minute/train-00002.parquet`; the source symbol manifest says its last minute candle is 2026-11-13. The script reads the public Parquet shard remotely with DuckDB `httpfs`, filtering to GOLDBEES rather than downloading the whole shard.

The requested current one-month window (2026-11-12 through 2026-12-12) cannot be fully tested from this public minute source: the data ends on 2026-11-13. The default reproducible run is the latest one-month window available in this dataset, 2026-10-14 through 2026-11-13. The CLI exits with status 2 if the requested end date is beyond source coverage; it still writes the partial/latest-available diagnostic and explicitly marks it incomplete. Do not describe this as a complete current-month backtest.

## Rules operationalised from the supplied video transcript

- Reference levels: previous completed NSE session high and low, calculated from 1-minute bars.
- Short: after price sweeps the previous-day high, wait for a bearish candle; enter only if the next 1-minute candle breaks that candle's low.
- Long: after price sweeps the previous-day low, wait for a bullish candle; enter only if the next 1-minute candle breaks that candle's high.
- Stop: opposite extreme of the confirmation candle.
- First target: nearest already-confirmed intraday swing pivot in the trade direction. A pivot needs two bars on each side, and all right-side confirmation bars must exist before entry, avoiding look-ahead.
- Scale-out: 80% at first target; after that, move the remaining 20% stop to entry and exit the runner at breakeven or session close. If no confirmed swing target exists, the position exits at session close.
- Daily risk guard: no more than three attempts; stop after two full stop-losses.
- Intraday only: every position is closed by the final available session bar. Short trades are paper-simulated, not an assertion that a particular broker permits a specific order workflow.
- If target and stop are both inside one minute candle, assume stop first (conservative OHLC ambiguity handling).

## Known modelling choices / limitations

The video does not formally define "fresh" confirmation candle, swing-pivot detection, exact partial percentage, runner exit, or transaction costs. This implementation makes those explicit as above. The 80/20 split follows the transcript's repeated 20% runner language; the 2-left/2-right pivot and 5 bps/side cost are research assumptions, not statements made by the presenter. Results are sensitive to these choices. A 1-minute OHLC bar cannot establish the intrabar order of events. Zero-volume bars and gaps are retained as provided by the dataset. No live orders are placed.

## Run

```bash
python research/goldbees_liquidity/backtest.py --start 2026-10-14 --end 2026-11-13
```

Outputs go to `reports/research/goldbees_liquidity/` (summary JSON and trade CSV). Use a full 2026-11-12 to 2026-12-12 run only after sourcing complete minute bars for the missing dates.
