# GOLDBEES previous-day liquidity breakout — preliminary backtest

**Research branch:** `research/goldbees-liquidity-backtest`
**Instrument:** NSE: GOLDBEES
**Execution:** 1-minute, intraday only; both directions simulated
**Status:** preliminary / data-limited; not a production signal

## Data coverage gate

The requested period was **2026-11-12 through 2026-12-12**. The public Hugging Face minute dataset used here has GOLDBEES 1-minute rows only through **2026-11-13 15:29 IST**. The exact requested window therefore contains only **2 sessions / 4 trades** in the source and is **incomplete**. The run is stored in `goldbees_liquidity_requested_window/summary.json` and deliberately exits with status 2 to signal incomplete coverage.

Requested-window partial result (not a valid one-month result): 4 trades, all long, 4 losses, -4.00R gross and -10.71R after the configured 5 bps per-side cost assumption. There are no short signals in these two available sessions. Do not infer performance from this tiny slice.

## Latest complete one-month sample in the public source

Because the requested current month is unavailable, the code also tests the **latest complete one-month window available from this source: 2026-10-14 through 2026-11-13** (22 NSE sessions). This is a stale proxy sample, not the requested November–December period.

| Metric | Result |
|---|---:|
| Sessions | 22 |
| Trades | 43 |
| Long / short | 24 / 19 |
| Gross win rate | 6.98% (3 / 43) |
| Gross total | -28.78R |
| Average gross trade | -0.669R |
| Gross profit factor | 0.281 |
| Long gross result | -24.00R (0% gross wins) |
| Short gross result | -4.78R (15.8% gross wins) |

### Cost sensitivity

| Assumed all-in cost per side | Net total | Average net trade | Profit factor |
|---:|---:|---:|---:|
| 0 bps | -28.78R | -0.669R | 0.281 |
| 1 bp | -46.62R | -1.084R | 0.177 |
| 5 bps | -117.98R | -2.744R | 0.047 |

The 5 bps/side input is an explicit sensitivity assumption, not a broker-specific fee quote. The gross result is already negative before costs; transaction costs worsen it materially because confirmation-candle stops are often very narrow relative to the ETF price.

## Interpretation

On this latest available month, the operationalised rules show **no positive edge**. The result is especially weak on long signals; all 24 long trades lost at the gross level. The short side was less poor but still negative in aggregate. This is a reason not to paper/live trade the rules as-is.

This is not proof the strategy can never work: the sample is only 22 sessions, and several rules absent from the video had to be operationalised. It is, however, sufficient to reject the video's extraordinary accuracy / reward claims as established for GOLDBEES.

## Assumptions needed to turn the video into executable rules

- A candle crossing the previous-day level can also be the confirmation candle.
- Only the next 1-minute candle can trigger entry by breaking the confirmation candle's low/high.
- First target is the nearest already-confirmed 2-left/2-right intraday pivot in the trade direction; pivots are not used until their right-side bars have closed.
- 80% exits at the first target; 20% runner stop moves to entry and is otherwise closed at the session's final available candle.
- No more than three attempts per day; stop after two full stop-outs.
- If a stop and target both occur within one 1-minute bar, assume stop first.
- The transcript's phrase “fresh candle” and swing-target logic are not mathematically defined; these are reproducible approximations, not guaranteed exact reproductions.

## Reproduction

```bash
python research/goldbees_liquidity/backtest.py --start 2026-10-14 --end 2026-11-13 --cost-bps-per-side 0
python research/goldbees_liquidity/backtest.py --start 2026-10-14 --end 2026-11-13 --cost-bps-per-side 1
python research/goldbees_liquidity/backtest.py --start 2026-10-14 --end 2026-11-13 --cost-bps-per-side 5
python research/goldbees_liquidity/backtest.py --start 2026-11-12 --end 2026-12-12
```

The last command writes an incomplete-window diagnostic and returns exit code 2 until public 1-minute data covers the requested end date.
