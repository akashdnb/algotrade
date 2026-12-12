# Detector placebo / base-rate check — PRE-REGISTRATION

**Date:** 2026-12-12 · **Approved by user 14:46 IST** ("pre-register and run
the matched-placebo check, dev only"). Committed BEFORE running.
**Context:** Stage 2 (commit 5a18d91) reported precision 20.6% intraday /
18.4% multi, recall 3.0% (701/23,621), failure 73.8%, Tier 2 multi 22.9%
vs Tier 1 17.0% — with no base rate. This check asks whether the frozen
v9 detector beats ordinary structure. **No threshold tuning. Holdout
2025–2026 untouched. Dev window scored 2022-04-01..2024-12-31, U-300T PIT
membership on detection date, same data basis as Stage 2** (HF stockwise
minute data, 1m→15m, daily from 15m, back-adjusted series as-is).

## Design (fixed now, before running)
1. For each scored detection, draw **1 matched control per seed, 5 seeds:
   20261212, 20261213, 20261214, 20261215, 20261216** (Python `random`,
   seeded per seed; candidates sorted by symbol before sampling).
2. Control matching: **same session, same time-of-day (candle start),
   same direction, same daily regime class** (regime for that session from
   prior-session close, §2), **same ATR bucket** where bucket = quintile
   of (prior-session daily ATR-14 / prior-session close) among PIT members
   that session, **different symbol**, PIT member that session, and **no
   detector detection on that symbol that session in the same direction**.
   Control reference price = control candle close.
3. Controls scored with identical §8 metrics: intraday precision
   (≥100 bps closing excursion to session close), multi precision
   (≥2× prior-session daily ATR MFE over remainder of session + 3
   sessions), MFE/MAE +3. **Failure proxy for controls** (no zone):
   long = a completed 15m close below the control candle's low within
   3 sessions; short = close above control candle's high.
4. Report detector-minus-placebo (placebo averaged over 5 seeds) with
   **session-clustered intervals** (cluster bootstrap over sessions,
   2,000 resamples, seed 20261212; paired by detection: diff of detector
   outcome minus mean control outcome), overall and by class / tier /
   direction.
5. **Unconditional base rates:** share of all eligible PIT-member
   symbol-sessions (scored window) reaching ≥100 bps intraday favourable
   closing excursion from each eligible candle start time pooled, and
   ≥2× daily ATR MFE within +3 sessions, by direction. (Computed over
   eligible candle starts 09:30–15:00; stated as candle-level base rate.)
6. **Gap decomposition:** multi-session-precise detections split into
   matched-to-rally / late (overlaps a same-direction rally but at ≥50%
   price progress or after peak) / duplicate (eligible for a rally that
   another detection matched) / unmatched (no same-direction rally
   overlap), explaining ~1,591 precise vs 701 matched.

## Decision rule (agreed before running)
Tier-2 (or any slice) earns a new pre-registered hypothesis **only if it
beats its matched placebo** — detector-minus-placebo > 0 with the
session-clustered 95% interval excluding 0 on at least one precision
horizon — not merely by beating other slices. Otherwise the detector
question closes at Stage 2.

## Deviations policy
Any deviation from this note is reported in the results report with reason.
