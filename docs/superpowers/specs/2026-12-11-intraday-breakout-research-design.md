# Intraday Breakout Event Study — Research Design (H-BRK-1)

**Date:** 2026-12-11
**Branch:** `research/intraday-breakout-v1` (forked from `feat/demand-analysis` @ `4f794b2`; record branch — never merged, no PR)
**Status:** Pre-registration draft. No event results have been computed. The only data examined so far is the Phase 0 availability/reconciliation audit (§4), which inspected data *quality*, not strategy outcomes.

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

**Primary (U-300T):** at each semi-annual cut-off (31 Jan / 31 Jul, effective last trading day of Mar / Sep, mirroring Nifty 500's calendar):

- Eligible: top 800 by *both* 6-month average daily turnover and 6-month average daily full market cap where mcap history is available; traded ≥90% of sessions in the prior 6 months; listed ≥1 month. Where PIT shares-outstanding history is unavailable, eligibility is top-800 by turnover alone (documented deviation).
- Universe: top 300 eligible by 6-month average daily **turnover**. Turnover ranking is chosen over mcap ranking because (a) it is exactly reproducible from Algotrade's daily bhavcopy panel (`core/universe.py` pattern), (b) intraday tradeability is a turnover property, not a size property.
- Membership is point-in-time, keyed by ISIN with the repo's rename chains; delisted names keep historical membership and exit on their last traded date.

**Validation:** reconstructed membership is checked against the independent PIT reconstruction `marketcalls/india-index-pit-universe` (Nifty 500, 2015–2026): U-300T should be ≥95% contained in PIT Nifty 500 on every review date; residuals investigated and reported.

**Short universe (U-300S):** U-300T ∩ PIT F&O-eligible securities (SEBI short-selling framework: F&O-segment securities are short-eligible; ~218 names as of Dec 2026). Non-F&O shorts are a labelled sensitivity only, never pooled.

**Tradeability layer (PIT, daily):** price band, EQ/BE series, ASM/GSM/ESM stage, F&O eligibility, tick-size regime. Signals on untradeable stock-days are recorded as events but excluded from tradeable expectancy; both numbers are reported.

**Pilot universe (Phase 0–2 on public data):** U-300T itself, built from Bhavcopy turnover, on the public 2022–2026 1-minute dataset (§4) — 3,182 symbols upstream, so the full turnover-ranked 300 is covered with volume. Residual bias: names delisted before the dataset's Jan-2026 build are absent upstream; missing PIT member-days are quantified and reported per review period. The pre-2022 price-only dataset (§4) serves as a labelled robustness pilot on ~99 large caps.

## 4. Data

### 4.1 Phase 0 audit findings (2026-12-11)

| Source | Finding |
|---|---|
| Yahoo Finance chart API | 15m history hard-capped at 60 days (verified live: 1,501 bars for RELIANCE.NS; 6mo+ requests return HTTP 422). Pipeline smoke-test only. |
| HF `lavish5555/nse-intraday-parquet` | Mislabelled: daily OHLCV 2005–2024-07, not intraday. Rejected. |
| HF `Tiru8055/NSE_top100_OHLC_1min_tf` | 63.95M 1-min rows, 99 stocks + NIFTY 50 + NIFTY BANK, 2015-02-02 → 2022-10-25, **OHLC only — no volume**. Back-adjusted (RELIANCE Sep-2017 bonus continuity verified). Reconciliation vs NSE Bhavcopy (15 symbol-sessions, 2021–2022): daily open exact, high/low within ≤₹0.9, close differs only by the official-close (VWAP) convention. Median 375 bars/day. Anomalies: 7 Diwali Muhurat sessions (17:38–18:45) and 2021-02-24 extended session — flagged/excluded. No licence stated: research use only, no redistribution. |
| Broker historical APIs | See §4.2 (audit appended to the Phase 0 report). |

**Consequence (updated after the broker audit, §4.2):** a second public dataset — HF `xxparthparekhxx/indian-stock-market-minute-data` (Upstox-sourced 1m, 2022-01-03 → 2026-11-14, 3,182 symbols, OHLCV, MIT compilation licence; stock-wise layout `Radha7/indian-stock-market-minute-data-stockwise`) — carries the primary pilot on U-300T *with* volume. A live reconciliation sample (RELIANCE 2024-06-03: 375/375 minutes, prices exact ×2 vs Bhavcopy after the Oct-2024 1:1 bonus back-adjustment, volume 1.1% light = closing-auction gap) supports it pending the §4.3 gate. The Tiru dataset becomes the pre-2022 price-only robustness pilot.

### 4.2 Confirmatory data path (broker-API audit, 2026-12-11; decision: public-only)

| Source | 15m depth | Cost | Notes |
|---|---|---|---|
| Kite Connect | minute from 2015 (15m ≤200d/request, 3 req/s) | ₹500/mo | Deepest broker history; back-adjusted (splits/bonuses/rights/spin-offs, not ordinary dividends); current instrument master only. 300 symbols ≈ 6,300 requests. **Recommended confirmatory primary.** |
| Upstox v3 | minutes from Jan 2022 (1-month requests, 2,000/30min) | free | Splits/bonuses adjusted, dividends/demergers not; delisted unavailable. **Recommended free second-vendor cross-check** (and upstream of the public pilot dataset). |
| FYERS Prime | intraday from Dec 2017 | ₹499+GST/mo | 500 req/min; free tier = 1y only. Co-primary if Kite friction binds. |
| DhanHQ | rolling 5y | ₹499/30d (Data API) | Dominated by Kite/Upstox unless already a customer. |
| Angel One | claims 2016+, **unadjusted** | free | Unverified depth; tertiary check only with own CA ledger. |
| NSE archives | EOD only | — | No free intraday archive; Bhavcopy is the reconciliation + PIT-membership layer. |
| Paid vendors | — | ₹1.7k+/mo | Not needed at 15m/Nifty-300 scale; only for pre-2015, delisted intraday, or bid/ask. |

All broker sources share the survivorship constraint: current instrument masters, delisted names unrecoverable. PIT membership is therefore always Algotrade's own build (§3), and missing member-days are audited per source. **Confirmatory decision (user, 2026-12-11, superseding the brief Upstox-key plan): PUBLIC-ONLY confirmation — no API key ever.** The confirmatory path is (a) the HF snapshot holdout 2025-01 → 2026-11, evaluated ONCE after the §7 dev survival criteria pass; (b) pre-2022 robustness on Tiru (price-only) and BharathPESU (volume, large caps); and (c) a pre-registered FORWARD window: sessions after 2026-11-14 taken from the dataset author's monthly refreshes — data that did not exist at registration — evaluated once when ≥60 sessions have accumulated. Refreshes run through `scripts/intraday_hf_refresh.py` (SHA-256 manifest verification, adjustments.csv diffing, §4.3 gate re-run on new sessions before append; no credentials). **Accepted limitations:** the snapshot is frozen at 2026-11-14 between refreshes; names delisted before Jan 2026 are absent from the compilation; Upstox-upstream vendor errors are shared across pilot and holdout, mitigated only by the §4.3 Bhavcopy gate and the independent-source pre-2022 robustness pilots.

### 4.3 Data gate (must pass before any event is computed)

1. Aggregate 1m → daily OHLC; reconcile against NSE Bhavcopy on 20 seeded sessions × stratified symbols (≥900 symbol-sessions). Pass requires **all** of: (a) open within 10 bps on ≥99% and exact on ≥90%; (b) high/low jointly within 10 bps on ≥90% of symbol-sessions (pooled sample); (c) median signed high and low error within ±1 bp of 0; (d) inward tails bounded: dh p1 ≥ −35 bps, dl p99 ≤ +60 bps. Error statistics are reported by turnover tercile. Disclosure: these thresholds were set on 2026-12-11 after inspecting data-quality statistics (observed: open ≤10 bps 99.4%, H/L ≤10 bps 90.7%, median 0, dh p1 −28.5, dl p99 +50.0) and **before any event outcome was computed**; the 0.7 pp margin on (b) is within sampling noise (SE ≈ 0.9 pp), so protection rests on the §7 robustness gate, not on threshold precision. HF refreshes (§4.2) append sessions only while the pooled gate sample still satisfies (a)–(d), with each new batch reported separately.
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

**Pre-registered sensitivities (logged as exploration records, not new trials):** **S1** Level-widening +10 bps: resistance raised 10 bps, support lowered 10 bps, all else frozen. **S2** Level-widening +25 bps, same construction. **S3** Close-based swing levels: swings defined on 15m closes (near-exact in this dataset), trigger unchanged. S1–S3 rerun the full B1–B3 dev pipeline. Results are reported by turnover tercile alongside the pooled result.

**Adjustment discipline:** structure is detected on point-in-time adjusted prices — a price at time *t* is scaled only by corporate-action factors with ex-date ≤ *t* (equivalently: raw prices, with levels carried across ex-dates by the cumulative factor between level date and event date). Full-history back-adjustment is banned for level detection because it embeds future factors. Ex-date sessions are flagged; multi-day lookbacks spanning an ex-date use the PIT-scaled series. Dividend ex-dates are *not* adjusted (real overnight gaps; handled by the recorded gap feature).

**Volume features (primary pilot, 2022+ data):** relative volume = signal-bar volume ÷ median volume of the same 15m time-slot over the trailing 20 sessions (same-slot baseline, never daily-average). Recorded for every event; the pre-registered secondary split is rel-volume ≥1.5 vs <1.5 within B3. Relative volume is *not* part of the B3 definition in v1 — adding it as a filter requires a new registered trial. Minute volume excludes closing-auction volume (~1% of daily); baselines are built within the intraday series only.

**Recorded per event:** symbol, ISIN, session, signal bar time, direction, level, level age, swing structure flags, pullback depth, displacement/ATR, time-of-day bucket, gap vs prior close, opening-range position, regime flags (stock + index), tradeability flags, F&O eligibility.

**Time-of-day buckets (pre-registered):** 09:30–10:30, 10:30–12:30, 12:30–14:00, 14:00–15:00. The 09:15 opening bar never generates a signal (opening auction noise; gap behaviour is a recorded feature). No signals after 15:00 (insufficient horizon before square-off).

**Outcomes:** forward returns at +1, +2, +4, +8, +16 bars and to the 15:25 square-off, direction-adjusted (shorts inverted). MFE/MAE over the same horizons from the 1-minute path where available (15m high/low otherwise, labelled). Entry at next-bar open; exit pricing at 15:25 uses the 1-minute 15:24 close (never the official CAS/VWAP close). Limit-locked entries/exits are marked unfilled; a stress variant prices locked short exits at the SEBI close-out formula.

**Costs:** `config/costs.yaml` intraday card (verified against zerodha.com/charges, Dec 2026: brokerage 0.03%/₹20 cap, STT 0.025% sell, NSE txn 0.00307%, stamp 0.003% buy, SEBI ₹10/cr, GST 18%). Explicit round-trip ≈ 8.3 bps at ₹1L/order, ≈10.7 bps at ₹25k; plus slippage by liquidity tier (repo model: liquid 4 / mid 10 bps half-spread per leg). **Cost wall ≈ 16–19 bps (liquid) to 28–31 bps (mid).** Net expectancy is reported at both slippage tiers.

## 6. Sample split and trial discipline

- Primary pilot (public 2022–2026, U-300T): dev = 2022-01 → 2024-12; holdout = 2025-01 → 2026-11, untouched until §7 survival criteria pass on dev. Disclosure: the daily study inspected 2022+ for drawdown diagnostics; intraday event returns are different measurements on overlapping days, but the overlap is stated, not hidden — the pre-registered forward window below (data not in existence at registration) is the clean look.
- Robustness pilot (Tiru 2015–2022, price-only, ~99 large caps): same B1–B3 definitions minus volume features; reported separately, never pooled with the primary. Its role is to check the phenomenon is not a 2022+ artefact.
- Confirmatory (public-only, amended 2026-12-11): (a) HF snapshot holdout 2025-01 → 2026-11 on U-300T with the frozen v1 config, **one look**, only after §7 dev survival passes; (b) pre-2022 robustness on Tiru (price-only) and BharathPESU (volume, large caps), reported separately, never pooled; (c) pre-registered forward window of post-2026-11-14 sessions from the author's monthly HF refreshes (data not in existence at registration), evaluated once when ≥60 sessions accumulate; each refresh must pass the §4.3 gate on its new sessions before append (`scripts/intraday_hf_refresh.py`). Accepted limitations: snapshot frozen at 2026-11-14 between refreshes, pre-Jan-2026 delisted names absent, Upstox-upstream vendor errors shared across pilot/holdout (mitigated by the Bhavcopy gate + pre-2022 independent-source robustness).
- Trials registered in `config/trials.jsonl` via `backtest/registry.register` with name prefix `intraday_breakout_` (trial ids on this branch will collide with the zones branch's 10–12; harmless while never merged, names carry the disambiguation). Primary comparisons: exactly 3 (B2−B1, B3−B2, B3−B1), Holm-corrected. Every additional configuration explored is logged as an exploration record with its count.

## 7. Statistics and kill criteria

- Inference: cluster-robust standard errors clustered by (symbol × session); overlapping episodes within a session are one cluster. Report raw event counts and independent-episode counts side by side.
- **Kill criteria (pre-registered):** the hypothesis is dead if, on dev, the 95% CI for (B3 − B1) net expectancy at the +8-bar horizon includes 0 *and* its upper bound is below the liquid cost wall (16 bps); or if B3's net expectancy is ≤0 at both slippage tiers. A dead result is recorded and the branch stops — no parameter rescue.
- **Survival criteria:** B3 − B1 > 0 with Holm-adjusted p < 0.05 on dev, monotone dose–response in displacement, and the effect present in ≥2 of 3 dev sub-periods (2022, 2023, 2024) and in both directions separately (longs and shorts need not both pass, but a one-direction effect is reported as such).
- **Robustness gate:** survival (§7) additionally requires B3−B1 to keep its sign under S1 and to remain positive in the top two turnover terciles pooled. If B3−B1 flips sign under S1, the verdict is recorded as **data-limited**, not survival, regardless of the primary result. S2/S3 are reported as supporting evidence. MFE/MAE are reported under S1 widening as well as primary.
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

1. Primary-pilot data (2022+) misses names delisted before its Jan-2026 upstream build; missing PIT member-days are quantified, and effect sizes may be upper-biased if breakout quality correlates with survival. The pre-2022 robustness pilot is survivorship-biased outright (2022 top-100).
2. Volume is testable on the primary pilot (2022+) but not pre-2022; the video's volume claim therefore gets a 2022+ test first and a pre-2022 test only via the broker pull.
3. Back-adjusted pilot prices embed full-history adjustment factors; ratio-defined features cancel this, absolute-level features are banned by design.
4. 15m OHLC MFE/MAE overstates achievable excursion vs 1m path; pilot uses 1m path.
5. Regime breaks inside the sample (tick reform Jun-2024/Apr-2025, sliding operating range Nov-2024, CAS Aug/Dec-2026) affect only the confirmatory window; era splits are pre-registered there.
