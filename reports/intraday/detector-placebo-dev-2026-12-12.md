# Detector matched-placebo / base-rate check — dev results

**Date:** 2026-12-12 · **Pre-registration:** `detector-placebo-prereg-2026-12-12.md`
(committed a17fe44 BEFORE running) · **Stage 2:** 5a18d91, dev scored
2022-04-01..2024-12-31, U-300T PIT, holdout untouched, no tuning.
Reproduced Stage 2 exactly: 8,646 scored detections. 8,627 had ≥1 control;
43,134 controls scored (5 seeds, 95 unmatched draws). Intervals:
session-cluster bootstrap, 2,000 resamples, paired detector − mean control.

## Detector vs matched placebo (precision)
| Slice | n | Intra det | Intra pla | Diff [95% CI] | Multi det | Multi pla | Diff [95% CI] |
|---|---|---|---|---|---|---|---|
| Overall | 8,627 | 20.5% | 13.7% | **+6.8pp [5.6, 8.1]** | 18.4% | 12.9% | **+5.5pp [4.4, 6.6]** |
| Continuation | 2,540 | 20.3% | 12.8% | +7.5pp [5.4, 9.6] | 20.9% | 13.6% | +7.4pp [5.3, 9.5] |
| Transition 5A | 5,270 | 21.4% | 14.4% | +7.1pp [5.5, 8.7] | 17.8% | 12.7% | +5.2pp [3.7, 6.6] |
| Transition 5B | 817 | 15.5% | 12.6% | +2.9pp [0.0, 6.0] | 13.7% | 11.9% | +1.8pp [−1.5, 5.2] |
| Tier 1 | 6,635 | 20.3% | 14.1% | +6.2pp [4.9, 7.5] | 17.0% | 12.8% | +4.2pp [3.1, 5.3] |
| Tier 2 | 1,992 | 21.3% | 12.6% | +8.8pp [6.1, 11.6] | 22.8% | 13.1% | **+9.8pp [7.0, 12.7]** |
| Long | 5,630 | 21.6% | 11.9% | +9.7pp [8.1, 11.3] | 20.1% | 13.8% | +6.4pp [5.0, 7.7] |
| Short | 2,997 | 18.6% | 17.2% | +1.4pp [−0.5, 3.2] | 15.0% | 11.2% | +3.8pp [2.0, 5.6] |

Failure: detector 73.9% vs placebo proxy 84.6% (diff −10.7pp [−12.4, −9.1]);
5B failure diff −60.3pp is definitional (pullback already held vs candle-low
proxy) — do not read as edge. Median MFE+3: detector 257 bps vs placebo
279 bps — controls start undisplaced, so raw excursion is easier for them;
precision (threshold retention) is the comparable metric.

## Unconditional base rates (eligible candles, PIT members, 4.55M candles/direction)
Long: intraday ≥100bps closing excursion 11.5%, multi ≥2×ATR 12.3%.
Short: intraday 13.1%, multi 9.2%. Detector precision (20.5%/18.4%) sits
well above unconditional rates; matched placebo (13.7%/12.9%) sits above
unconditional too — matching on session/regime/ATR already selects
livelier-than-average contexts, which is why the matched comparison is
the honest one.

## Gap decomposition (1,587 multi-precise vs matched)
Of 1,587 multi-session-precise detections: **matched 379 (24%), late 546
(34%), duplicate 148 (9%), unmatched 514 (32%)**. Most precise detections
either arrive after half the labelled rally's progress or don't correspond
to a labelled ≥2×ATR rally at all (move real but rally labelling/pivot
rules don't capture it, or excursion straddles rally boundaries).
Note: matched detections here = 708 vs Stage 2's 701 matched rallies —
Stage 2 counted matched rallies starting in-window/member; this counts
scored detections matched (a detection can match a rally that started
before window/membership). Definitional, flagged.

## Verdict per pre-registered decision rule
A slice earns a new hypothesis only if detector−placebo > 0 with 95% CI
excluding 0 on ≥1 precision horizon.
- **Overall detector beats placebo on both horizons** — Stage 2's low
  absolute precision was partly a base-rate illusion: ordinary matched
  structure retains qualifying moves only ~13% of the time.
- **Tier 2 earns it most clearly** (+9.8pp multi, CI [7.0, 12.7], largest
  slice diff) — a Tier-2-focused hypothesis is justified by the rule.
- Continuation, 5A, Tier 1, longs also beat placebo both horizons.
- **5B does not clearly earn it** (multi CI includes 0; intra CI lower
  bound 0.02pp — borderline). **Shorts intraday does not** (CI includes
  0); shorts multi does.
- Caveat: beating placebo ≠ tradable. Precision ~1-in-5, failure ~3-in-4,
  recall 3% unchanged. This says the structure carries information, not
  that a mechanical strategy profits after costs (H-BRK-1 cost wall).

## Deviations
None from prereg design. Data regenerated identically to Stage 2 (568
ever-members, 550 in HF, same 18 missing). 19 detections had no control
in any seed (empty matched pool); 95/43,230 draws unmatched.
Files: `detector-placebo-dev-summary-2026-12-12.json`,
`detector-placebo-dev-rows-2026-12-12.csv` (SHA256 c68a5c10…).
