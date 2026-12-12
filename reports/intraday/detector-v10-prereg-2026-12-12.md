# v10 quality-selection — pre-registration

**Date:** 2026-12-12 · **Approved by user 2026-12-12 16:57 IST** (draft v2 as
written). v9 remains frozen baseline, untouched. Branch
`research/intraday-breakout-v1`, never merge, no PR. Public-only data.
Holdout 2025–2026 untouched until dev + placebo meet criteria below.
Spec: clean-chart-definitions-draft-v2-2026-12-12.md (workspace), definitions
§1–§6 exactly as written there.

## Defaults adopted where draft offered alternatives (stated before run)
- Travel caps 1a/1b: **1.0× daily ATR** (not 1.5×). **Explicit consequence:
  Swiggy Dec 11 detection (travel 1.25×) is excluded by core; this cost is
  accepted by approval of the draft as written. Threshold not fitted to
  Swiggy.**
- Turnover floor 6a: **₹25 crore** median daily turnover, prior 60 completed
  sessions, PIT. 6b slot turnover floor **₹25 lakh** (same-slot median,
  prior 20 valid sessions).
- Core (mandatory): 1a, 1b, 6a, 6b, 6d (PIT F&O for shorts),
  transition-only-from-sideways.
- Experimental (separate, on top of core): 1c, 1d, 2a, 2b, 2c, 2d, 3a (ADX),
  3a_alt (EMA slope), 3b (overlap), 3b_alt (efficiency), 3c, 3d, 5a, 6c.
  Approach combos pre-registered (≤3): 2a+2b, 2a+2c, 2b+2c.
- Success criteria defaults: **minimum retained core detections ≥500** (dev),
  **recall floor ≥1.0%** (v9: 3.0%), **top-10 stock concentration ≤25%**.
  Plus draft §8: precision intraday/multi must improve vs v9 AND vs matched
  placebo; median travel and elapsed share must decrease; liquidity
  eligibility share must improve; class/direction/tier separate; signals
  removed by transition-from-sideways reported separately.
- Placebo: identical construction to Stage 2 prereg a17fe44 (same session,
  time-of-day, direction, regime class, daily-ATR-ratio quintile bucket,
  different PIT symbol, no same-direction detection that session; seeds
  20261212–20261216; session-cluster bootstrap 2,000), applied to core
  detections.
- Ablation: incremental core order 1a → +1b → +6a → +6b → +6d →
  +transition-from-sideways (= core); each core filter alone; each
  experimental refinement on top of core.
- Data/universe/window identical to Stage 2: U-300T PIT, HF minute data
  15m resample, scored 2022-04-01..2024-12-31, back-adjusted series as-is
  (flagged deviation carried from Stage 2), +3-session outcome window.
  F&O eligibility: PIT from daily F&O Bhavcopy, trailing-5-session union
  (same construction as repo build-fno), dev window only.
- Chart verification (detector-v10-chart-verification-2026-12-12.md)
  committed with this prereg, before the dev run.
