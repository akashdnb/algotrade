# Stage 2 — detection quality on U-300T, dev window 2022–2024

**Date:** 2026-12-12 · **Definitions:** v9 frozen (approved 2026-12-12) · **Detector:** `algotrade/intraday/detector_v9.py` (efa1a2b) + `metrics_v9.py`
**Scoring window:** 2022-04-01 → 2024-12-31 (warmup Jan–Mar 2022 for EMA50/zones; data starts 2022-01). **Holdout 2025–2026 not evaluated.** Outcome window extends to 2025-01-15 only to complete +3-session measurement for late-Dec 2024 detections. Nov 12–Dec 11 2026 descriptive look previously disclosed; not part of this run.

## Data & universe
- U-300T PIT membership rebuilt from NSE Bhavcopy (`scripts/intraday_universe_bhavcopy.py` + rename-normalised `scripts/intraday_universe_u300t.py`): 568 ever-member symbols. Detections/rallies counted only when the symbol was a member on that date.
- Minute data: HF `Radha7/indian-stock-market-minute-data-stockwise` (stockwise mirror of xxparthparekhxx), public, no keys. 550/568 ever-members present; 18 missing upstream (incl. HDFC, PVR, M&M, M&MFIN, J&KBANK — several are `&`-symbol path mismatches); 19 present but no dev-window data (listed later, e.g. LENSKART). 524 symbols produced detections.
- 1m resampled to 15m anchored 09:15; daily bars aggregated from 15m.
- **Adjustment deviation:** dataset back-adjusted prices used as-is (one consistently adjusted series, §3 policy) rather than the repo's empirical PIT reconstruction. Levels are consistent within symbol; additive dividend adjustment slightly distorts percentage moves far from the present. Flagged for any confirmatory run.
- Detector benchmark: RELIANCE 3y in ~1.3s; full run single-process ~15 min (ProcessPool deadlocked on worker, abandoned).

## Headline results (8,646 scored detections)
| Metric | Value |
|---|---|
| Precision intraday (≥100bps close excursion) | **20.6%** |
| Precision multi-session (≥2× daily ATR MFE, +3 sessions) | **18.4%** |
| Recall (one-to-one, before 50% price progress) | **3.0%** (701 / 23,621 rallies) |
| Failure rate (close back inside zone ≤3 sessions) | 73.8% |
| Median MFE +3 sessions | 257 bps |

## By class / direction / tier
| Slice | n | Prec intra | Prec multi | Failure | Median MFE3 |
|---|---|---|---|---|---|
| Continuation | 2,553 | 20.6% | 20.9% | 76.9% | 262 bps |
| Transition 5A | 5,276 | 21.4% | 17.8% | 79.7% | 259 bps |
| Transition 5B | 817 | 15.5% | 13.7% | 25.8% | 234 bps |
| Long | 5,637 | 21.6% | 20.1% | 70.4% | 263 bps |
| Short | 3,009 | 18.8% | 15.0% | 80.3% | 247 bps |
| Tier 1 | 6,647 | 20.3% | 17.0% | 73.6% | 252 bps |
| Tier 2 | 1,999 | 21.6% | 22.9% | 74.7% | 274 bps |

## Reading (descriptive, dev only — no threshold changes made)
- The detector is **not rare** at universe scale: ~8,646 detections ≈ 11 per session across 300 names. Virgin-zone + strong-candle rules admit far more than the 4-symbol sample suggested, driven by transition-5A (61% of detections) — the trap-and-reclaim sequence as defined is common, not exceptional.
- Precision ~1 in 5 either horizon; roughly 3 in 4 detections close back inside the zone within 3 sessions. Median favourable excursion 257 bps coexists with that failure rate — excursions happen, retention doesn't.
- Recall is low (3.0%): most independently labelled ≥2×ATR rallies are not detected before half their price progress. Either rallies mostly start without virgin-zone structure, or detection is late relative to pivot start.
- Tier 2 (major, ≥20-session virgin) beats Tier 1 on multi-session precision (22.9% vs 17.0%) — the only slice separation of note. 5B has far lower failure (25.8%, partly definitional: pullback already held) but lowest precision.
- Longs beat shorts on both precision measures (shorts not F&O-filtered here; §10 flag not yet wired).

## Caveats
Dev window only; no parameter tuning performed or implied. Back-adjusted price basis (above). 18 missing + 19 empty symbols are a coverage gap vs the 568 ever-members. Rally labelling and matching per §9 as implemented in metrics_v9.py. Detections: `detector-stage2-dev-detections-2026-12-12.csv`.
