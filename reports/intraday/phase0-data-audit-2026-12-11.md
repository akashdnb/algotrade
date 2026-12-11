# Phase 0 — Intraday Data Availability & Reconciliation Audit

**Date:** 2026-12-11 · **Branch:** `research/intraday-breakout-v1` · **Spec:** `docs/superpowers/specs/2026-12-11-intraday-breakout-research-design.md` (H-BRK-1)

Question: can historical 15-minute OHLCV for a ~300-stock NSE universe support a credible intraday breakout event study, and from where?

## Verdict

**Public data can carry a price-only pilot, not the confirmatory study.** One public 1-minute dataset passes reconciliation but covers ~99 large stocks (2015–2022) with no volume. The locked specification (300 PIT symbols, volume features, post-2022 confirmation) requires a broker historical-API pull. Details below; broker options in §3.

## 1. Sources probed (live, 2026-12-11)

### Yahoo Finance chart API
`RELIANCE.NS` 15m: `range=60d` returns 1,501 bars (2026-09-15 → 2026-12-11); `6mo`, `2y`, `5y` all return HTTP 422. 15m history is hard-capped at ~60 days. Daily history is deep but irrelevant here. **Use: pipeline smoke tests only.**

### HF `lavish5555/nse-intraday-parquet`
Yearly parquet 2005–2024-07, but schema is `symbol, date, open, high, low, close, volume, turnover` with date-only timestamps — **daily data under an intraday name**. Rejected.

### HF `Tiru8055/NSE_top100_OHLC_1min_tf` — the pilot candidate
- 63,950,736 rows; 101 series = 99 stocks + NIFTY 50 + NIFTY BANK; 2015-02-02 → 2022-10-25.
- Schema: `stock_name, date (IST), open, high, low, close`. **No volume column.**
- Symbol list ≈ 2022 Nifty 100 (includes HDFC pre-merger, LTI pre-merger, YESBANK, VEDL…). Survivorship-biased by construction; IPO'd names start at listing (LICI 2022-05, DMART 2017-03…).
- Bars/day: median 375, mean 373.4 (5,391 symbol-days over 5 sampled symbols); zero duplicate timestamps.
- Special sessions present and identifiable: 7 Diwali Muhurat sessions (60–62 bars, 17:38–18:45) and 2021-02-24 (NSE outage, extended hours). Both flagged for exclusion.
- Corporate actions: back-adjusted — RELIANCE trades ~₹800 continuously across the 2017-09-07 1:1 bonus ex-date (unadjusted would halve ~₹1,600 → ₹800).
- Licence: none stated. Research use only; do not redistribute.

### Reconciliation vs NSE Bhavcopy (the gate)
1m bars aggregated to daily OHLC vs `sec_bhavdata_full` Bhavcopy, 15 symbol-sessions (RELIANCE, SBIN, TCS, HDFCBANK, INFY × 2021-03-31, 2021-11-16, 2022-06-15):

- **Open: exact on 15/15.**
- **High/Low: within ₹0.9 on 15/15** (≤0.06%; residual is auction/rounding prints in Bhavcopy extremes).
- Close: differs by up to 0.8% — expected: Bhavcopy `CLOSE_PRICE` is the official VWAP-based close, the dataset's last 1m close is the last trade. The event study never uses the official close as a fill price.
- Pre-2020 Bhavcopy in this format 404s; the 2021–2022 sample is sufficient to establish the dataset is genuine trade-based 1m data.

**Gate result: PASS for price-based features**, with the §4.3 conditions in the spec (20-session seeded recon on the full symbol set before events are computed, Muhurat/outage exclusion, ≥12/15 valid minutes per 15m bar).

## 2. What the pilot can and cannot answer

Can: B1 vs B2 vs B3 price-structure comparisons, time-of-day effects, MFE/MAE on the 1m path, long/short splits (all 99 names are F&O-eligible in this era, so the short universe constraint barely binds), cost-wall arithmetic.

Cannot: relative-volume features (no volume), mid/small-cap behaviour (top-100 only), post-2022 regimes (tick reform, CAS), survivorship-free estimates. A pilot null kills the hypothesis cheaply; a pilot positive is a reason to fund the broker pull, not a result.

## 3. Confirmatory data path (broker APIs, audited 2026-12-11)

A second public dataset changes the pilot: HF `xxparthparekhxx/indian-stock-market-minute-data` — Upstox-sourced 1m, 2022-01-03 → 2026-11-14, 3,182 symbols (EQ/BE/BZ + ETFs + indices), OHLCV, split/bonus-adjusted, MIT compilation licence, monthly refresh; stock-wise layout at `Radha7/indian-stock-market-minute-data-stockwise`. Live sample (RELIANCE 2024-06-03): 375/375 minutes, no duplicates; aggregated prices exactly ×2 Bhavcopy (Oct-2024 1:1 bonus back-adjustment), close matches Bhavcopy *Last*, volume 1.1% light (closing-auction volume outside minute candles). Author's caveat: names delisted before the Jan-2026 build are absent — survivorship residue to quantify. **This becomes the primary pilot source (U-300T, with volume, dev 2022–2024 / holdout 2025–2026)**; Tiru is demoted to pre-2022 price-only robustness. `BharathPESU/nifty50-1min-data` (MIT, volume, 2015+) is a possible pre-2022 large-cap volume cross-check.

Broker options for confirmation: **Kite Connect ₹500/mo** (minute data from 2015; 15m ≤200d/request; ~6,300 requests for 300 symbols — recommended primary); **Upstox free** (2022+, 2,000 req/30min — recommended second-vendor cross-check); FYERS Prime ₹499+GST/mo (2017+, 500/min); Dhan ₹499/30d (5y, dominated); Angel One free but unadjusted/unverified. NSE publishes no free intraday archive (Bhavcopy is EOD-only and remains the reconciliation/PIT layer). Paid vendors (TrueData ~₹1.7–3.3k/mo, NSE D&A institutional) are unnecessary at this scale. Every broker source is current-master-only: PIT membership stays Algotrade's build, missing member-days audited per source.

## 4. Universe note

"Nifty 300" is not an official NSE index (Oct 2026 Riskometer index list has no such product). The spec operationalises it as U-300T (semi-annual top-300 by 6-month average turnover, PIT, ISIN-keyed), validated against the `marketcalls/india-index-pit-universe` Nifty 500 reconstruction (2015–2026, MIT). Shorts are restricted to PIT F&O-eligible names. Algotrade's existing `core/universe.py` (monthly top-300 by 20-session median turnover, ≥₹5cr/day) is the code pattern; no PIT index-membership history exists in the repo today.

## 5. Cost wall (verified 2026-12-11)

`config/costs.yaml` intraday card matches zerodha.com/charges (Dec 2026): brokerage 0.03% or ₹20/order, STT 0.025% sell-side, NSE txn 0.00307%, stamp 0.003% buy-side, SEBI ₹10/cr, GST 18% on (brokerage+txn+SEBI).

Round-trip explicit cost: **≈8.3 bps** at ₹1L/order (brokerage cap binds), **≈10.7 bps** at ₹25k. With repo slippage tiers (liquid 4 bps, mid 10 bps half-spread per leg): **cost wall ≈16–19 bps liquid, 28–31 bps mid**. Any breakout expectancy below this is not a strategy, whatever its t-statistic. Square-off realism: Zerodha MIS auto-square-off 15:25 (from 7 Dec 2026; F&O stocks were 15:12 during the Aug–Dec 2026 CAS regime) — the spec forces exit at 15:25 and never prices exits at the official close.
