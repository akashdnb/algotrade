# Intraday Breakout Event Study — Research Design (H-BRK-1)

**Date:** 2026-12-11
**Branch:** `research/intraday-breakout-v1` (forked from `feat/demand-analysis` @ `4f794b2`; record branch — never merged, no PR)
**Status:** Pre-registration draft. Universe definition resolved 2026-12-11 (U-300T). No event results have been computed. The only data examined so far is the Phase 0 availability/reconciliation audit (§4), which inspected data *quality*, not strategy outcomes.

## 1. Question

Across hundreds of NSE stocks, does analysing price behaviour *before* a breakout identify breakouts that produce larger and more reliable directional moves — net of intraday transaction costs?

This is a cross-sectional historical **event study**, not a trading strategy. No position sizing, no portfolio. The unit of observation is a breakout event; the output is the conditional distribution of forward intraday returns.

## 2. Locked scope

| Dimension | Value |
|---|---|
| Universe | "Nifty 300" operationalised in §3 (NSE publishes no Nifty 300 index) |
| Timeframe | 15-minute completed candles (aggregated from 1-minute where available) |
| Direction | Long and short, evaluated separately |
| Holding | Intraday only; force square-off 15:25 IST |
| First experiments | B1, B2, B3 (§5) |
| Later (only if B1–B3 survive) | B4 pullback/retest, B5 failed-breakout reclaim, B6 combined |

Out of scope: overnight holds, options, the monthly factor portfolio, demand/supply zones (PR #3's branch is not inherited by this fork).

## 3. Universe definition

"Nifty 300" is not an official NSE Indices product (verified against the Oct 2026 Benchmark Riskometer index list). It is used by NSE Indices only as a strategy-index eligible universe ("top 300 by 6-month average free-float mcap and turnover"). The study therefore pre-registers its own reproducible definition:

**Primary (U-300T) — CHOSEN by the user 2026-12-11** over mcap rank-300 and the repo monthly liquid-300: at each semi-annual cut-off (31 Jan / 31 Jul, effective last trading day of Mar / Sep, mirroring Nifty 500's calendar):

- Eligible: top 800 by *both* 6-month average daily turnover and 6-month average daily full market cap where mcap history is available; traded ≥90% of sessions in the prior 6 months; listed ≥1 month. Where PIT shares-outstanding history is unavailable, eligibility is top-800 by turnover alone (documented deviation).
- Universe: top 300 eligible by 6-month average daily **turnover**. Turnover ranking is chosen over mcap ranking because (a) it is exactly reproducible from Algotrade's daily bhavcopy panel (`core/universe.py` pattern), (b) intraday tradeability is a turnover property, not a size property.
- Membership is point-in-time, keyed by ISIN with the repo's rename chains; delisted names keep historical membership and exit on their last traded date.

**Validation:** reconstructed membership is checked against the independent PIT reconstruction `marketcalls/india-index-pit-universe` (Nifty 500, 2015–2026): U-300T should be ≥95% contained in PIT Nifty 500 on every review date; residuals investigated and reported.

**Short universe (U-300S):** U-300T ∩ PIT F&O-eligible securities (SEBI short-selling framework: F&O-segment securities are short-eligible; ~218 names as of Dec 2026). Non-F&O shorts are a labelled sensitivity only, never pooled.

**Tradeability layer (PIT, daily):** price band, EQ/BE series, ASM/GSM/ESM stage, F&O eligibility, tick-size regime. Signals on untradeable stock-days are recorded as events but excluded from tradeable expectancy; both numbers are reported.

**Pilot universe (Phase 0–2 on public data):** the 99 stocks in the public 1-minute dataset (§4) — approximately the 2022 Nifty 100. This is survivorship-biased and is labelled as such everywhere; pilot results can kill the hypothesis cheaply but cannot confirm it. Confirmatory runs require the §4 broker-data path with U-300T/U-300S.

## 4. Data

### 4.1 Phase 0 audit findings (2026-12-11)

| Source | Finding |
|---|---|
| Yahoo Finance chart API | 15m history hard-capped at 60 days (verified live: 1,501 bars for RELIANCE.NS; 6mo+ requests return HTTP 422). Pipeline smoke-test only. |
| HF `lavish5555/nse-intraday-parquet` | Mislabelled: daily OHLCV 2005–2024-07, not intraday. Rejected. |
| HF `Tiru8055/NSE_top100_OHLC_1min_tf` | 63.95M 1-min rows, 99 stocks + NIFTY 50 + NIFTY BANK, 2015-02-02 → 2022-10-25, **OHLC only — no volume**. Back-adjusted (RELIANCE Sep-2017 bonus continuity verified). Reconciliation vs NSE Bhavcopy (15 symbol-sessions, 2021–2022): daily open exact, high/low within ≤₹0.9, close differs only by the official-close (VWAP) convention. Median 375 bars/day. Anomalies: 7 Diwali Muhurat sessions (17:38–18:45) and 2021-02-24 extended session — flagged/excluded. No licence stated: research use only, no redistribution. |
| Broker historical APIs | See §4.2 (audit appended to the Phase 0 report). |

**Consequence:** public data can carry a price-only pilot (B1–B3 structure/trend features; **no relative-volume features**). The full specification — 300 symbols, volume, post-2022 — requires a broker API pull.

### 4.2 Confirmatory data path

[PENDING broker-API audit: Kite / Upstox / Dhan / Fyers depths, costs, rate limits.]

### 4.3 Data gate (must pass before any event is computed)

1. Aggregate 1m → daily OHLC; reconcile against NSE Bhavcopy on 20 seeded sessions × all available symbols: open exact ≥99%, high/low within 1 tick ≥99%.
2. Bars-per-day distribution: ≥99% of normal sessions have exactly 375 1-min bars (09:15–15:29); Muhurat/extended sessions enumerated and excluded.
3. No duplicate (symbol, timestamp); no bars outside 09:15–15:30 except enumerated special sessions.
4. Corporate actions: verify back-adjustment continuity on 5 known split/bonus ex-dates; all level features defined as ratios (distance-to-level in ATR units), so full-history adjustment factors cancel.
5. Missing-candle policy: a 15m bar is valid only if ≥12 of its 15 1-min bars exist; sessions with >2 invalid bars are dropped for that symbol.

## 5. Event definitions (pre-registered)

All definitions use **completed** 15m candles only. A swing high at bar *t* is confirmed at *t+2* (two lower highs after it); nothing is knowable before its confirmation bar closes. The truncation look-ahead checker is adapted to `(timestamp, symbol)` keys with event-set comparison before any result is trusted.

- **Level:** the most recent confirmed swing high (resistance) / swing low (support) strictly before the signal bar, within the same session or the prior 5 sessions (levels older than 5 sessions are stale and dropped). Same-session and prior-session levels are recorded separately.
- **B1 (basic):** signal bar closes beyond the level. Entry = next bar's open. One event per (symbol, direction, level) episode; a level that is re-broken after ≥4 bars back inside generates a new episode.
- **B2 (trend-aligned):** B1 plus intraday trend agreement: for longs, price above the 15m EMA-20 and EMA-20 slope over the last 4 bars > 0, *and* the last two confirmed swing lows are ascending (mirror for shorts). Market-trend variant (NIFTY 50 15m EMA-20 agreement) is a pre-registered secondary split, not a separate trial.
- **B3 (pre-breakout structure):** B2 plus constructive pullback: after the last impulse leg (swing-to-swing move ≥1.5×ATR-14 on 15m), price retraced 20–60% of the leg, formed a higher low (longs), and the signal bar's displacement (close − level) ≥0.25×ATR-14. Displacement and pullback depth are also recorded as continuous features for dose–response analysis.
- **B4/B5/B6:** specified only if B3 beats B1 under §7 gates. B5 (failed breakout → reclaim) is a reversal family and is never pooled with continuation events.

**Recorded per event:** symbol, ISIN, session, signal bar time, direction, level, level age, swing structure flags, pullback depth, displacement/ATR, time-of-day bucket, gap vs prior close, opening-range position, regime flags (stock + index), tradeability flags, F&O eligibility.

**Time-of-day buckets (pre-registered):** 09:30–10:30, 10:30–12:30, 12:30–14:00, 14:00–15:00. The 09:15 opening bar never generates a signal (opening auction noise; gap behaviour is a recorded feature). No signals after 15:00 (insufficient horizon before square-off).

**Outcomes:** forward returns at +1, +2, +4, +8, +16 bars and to the 15:25 square-off, direction-adjusted (shorts inverted). MFE/MAE over the same horizons from the 1-minute path where available (15m high/low otherwise, labelled). Entry at next-bar open; exit pricing at 15:25 uses the 1-minute 15:24 close (never the official CAS/VWAP close). Limit-locked entries/exits are marked unfilled; a stress variant prices locked short exits at the SEBI close-out formula.

**Costs:** `config/costs.yaml` intraday card (verified against zerodha.com/charges, Dec 2026: brokerage 0.03%/₹20 cap, STT 0.025% sell, NSE txn 0.00307%, stamp 0.003% buy, SEBI ₹10/cr, GST 18%). Explicit round-trip ≈ 8.3 bps at ₹1L/order, ≈10.7 bps at ₹25k; plus slippage by liquidity tier (repo model: liquid 4 / mid 10 bps half-spread per leg). **Cost wall ≈ 16–19 bps (liquid) to 28–31 bps (mid).** Net expectancy is reported at both slippage tiers.

## 6. Sample split and trial discipline

- Pilot (Tiru 2015–2022): dev = 2015-02 → 2019-12; holdout = 2020-01 → 2022-10. The pilot holdout is *not* the project holdout (the daily study's 2022+ window was inspected for drawdown diagnostics; intraday event returns on overlapping days are different measurements, but the overlap is disclosed, not hidden).
- Confirmatory (broker data): dev = pilot dev years re-run on U-300T; confirmation = 2023-01 → latest, **one look**, registered before the pull.
- Trials registered in `config/trials.jsonl` via `backtest/registry.register` with name prefix `intraday_breakout_` (trial ids on this branch will collide with the zones branch's 10–12; harmless while never merged, names carry the disambiguation). Primary comparisons: exactly 3 (B2−B1, B3−B2, B3−B1), Holm-corrected. Every additional configuration explored is logged as an exploration record with its count.

## 7. Statistics and kill criteria

- Inference: cluster-robust standard errors clustered by (symbol × session); overlapping episodes within a session are one cluster. Report raw event counts and independent-episode counts side by side.
- **Kill criteria (pre-registered):** the hypothesis is dead if, on dev, the 95% CI for (B3 − B1) net expectancy at the +8-bar horizon includes 0 *and* its upper bound is below the liquid cost wall (16 bps); or if B3's net expectancy is ≤0 at both slippage tiers. A dead result is recorded and the branch stops — no parameter rescue.
- **Survival criteria:** B3 − B1 > 0 with Holm-adjusted p < 0.05 on dev, monotone dose–response in displacement, and the effect present in ≥2 of 3 dev sub-periods (2015–16, 2017–18, 2019) and in both directions separately (longs and shorts need not both pass, but a one-direction effect is reported as such).
- Minimum resolvability: ≥300 independent B3 episodes on dev, else the pilot is declared underpowered rather than null.

## 8. Implementation plan

```
algotrade/intraday/
    __init__.py  config.py  data.py  universe.py  bars.py
    structure.py  events.py  features.py  evaluation.py
    validation.py  report.py
config/intraday/breakout_v1.yaml
scripts/intraday_breakout_study.py
tests/intraday/
reports/intraday/
```

Pure-function detector (`detect_events(bars, config, as_of) -> list[Event]`), polars throughout (repo convention), no imports from `domain/` or `brokers/`, no order placement. Phases: **0** data gate (§4.3) → **1** detector + features + unit tests + adapted look-ahead check → **2** B1–B3 event study on dev → **3** holdout/confirmation only if §7 survival criteria pass.

## 9. Known limitations (stated before results)

1. Pilot universe is survivorship-biased (2022 top-100); pilot effect sizes are upper-biased if breakout quality correlates with survival.
2. No volume in pilot data: the video's volume-confirmation claim is untestable until the broker pull. B3's displacement term partially proxies participation but is not volume.
3. Back-adjusted pilot prices embed full-history adjustment factors; ratio-defined features cancel this, absolute-level features are banned by design.
4. 15m OHLC MFE/MAE overstates achievable excursion vs 1m path; pilot uses 1m path.
5. Regime breaks inside the sample (tick reform Jun-2024/Apr-2025, sliding operating range Nov-2024, CAS Aug/Dec-2026) affect only the confirmatory window; era splits are pre-registered there.
