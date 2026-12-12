# v10 quality-selection — dev results (pre-registered)

**Date:** 2026-12-12 · Prereg `5621d57` committed before run. Dev
2022-04-01..2024-12-31, U-300T PIT, identical data/universe to Stage 2
(8,646 v9 detections and 23,621 rallies reproduced exactly). Holdout
untouched. Core = 1a/1b travel ≤1.0× daily ATR, 6a ≥₹25cr, 6b ≥₹25L,
6d PIT F&O shorts, transition-only-from-sideways.

## Verdict vs pre-registered criteria: FAIL
| Criterion | Required | v9 | v10 core | Pass? |
|---|---|---|---|---|
| Retained detections | ≥500 | 8,646 | 2,349 | yes |
| Precision intraday | improve vs v9 and placebo | 20.6% | 17.8% (placebo 13.6%, +4.3pp [2.4,6.2]) | **no** (down vs v9) |
| Precision multi | improve vs v9 and placebo | 18.4% | 13.9% (placebo 12.8%, +1.1pp [−0.6,2.7]) | **no** |
| Recall | ≥1.0% | 3.0% | 0.94% (222/23,621) | **no** |
| Earliness median travel | decrease | 1.01× | 0.68× | yes |
| Median elapsed share | decrease | 22.2% | 19.1% | yes |
| Liquidity eligibility | improve | 71.3% | 100% | yes |
| Top-10 concentration | ≤25% | 6.1% | 8.8% | yes |

v10 core is earlier and liquid by construction, but **precision falls**:
the travel cap removes exactly the detections most likely to retain a
qualifying move (late/climax detections carry the follow-through), and
multi-session precision no longer clearly beats matched placebo.
Holdout look not warranted.

## Ablation (incremental)
1a alone: n=4,257, prec 18.1%/13.1%, recall 1.81% — the travel cap itself
does the precision damage. +1b: 3,944, 18.0%/12.8%. +6a: 3,331,
18.1%/12.6%. +6b: identical (slot floor non-binding after turnover floor).
+6d: 2,792, 17.4%/13.0%. +transition-from-sideways = core: 2,349,
17.8%/13.9%. Alone: 6a/6b/6d/transition each roughly preserve v9 precision
(20.5–21.0% intra); only travel caps destroy it. Removed-by-transition
signals (n=1,545): prec 20.7%/14.9%, failure 77.4% — not obviously worse.

## Experimental refinements on core (none rescue precision)
1c 18.5%/14.0% (n=1,623, failure 82.9%); 1d 16.6%/12.5%; 2a n=36 only
(33.3% intra, tiny); 2b 12.8%/12.8%; 2c n=56, 8.9%; 2d 17.1%/12.4%;
3a 17.9%/13.4%; 3a_alt 18.1%/14.6%; 3b 18.7%/13.3%; 3b_alt 20.6%/13.2%
(n=136); 3c 16.1%/13.7%; 3d n=0 (no core detection satisfies swing
orderliness as implemented — flagged suspect, not interpreted);
5a 16.5%/11.4% (volume-climax exclusion hurts); 6c 17.4%/13.6%.
Approach combos: 2a+2b n=9, 2a+2c n=0, 2b+2c n=11 — approach filters as
defined almost never co-occur with core; they describe rare structure,
not a selectable subset at this scale.

## Core breakdowns
Class: continuation 887 (17.4%/15.9%), 5A 1,117 (18.9%/12.3%),
5B 345 (15.7%/13.9%, failure 23.5%). Direction: long 1,765
(18.2%/15.1%), short 584 (16.6%/10.1%; placebo diff ≈0 both horizons).
Tier: 1 = 1,977 (18.1%/14.0%), 2 = 372 (16.4%/13.4%) — Tier 2 advantage
from Stage 2 does not survive core selection.

## Deviations / flags
- Back-adjusted HF series as-is (carried from Stage 2).
- v9 rallies matched 696 here vs 701 in Stage 2 report: subset recall
  counts only matches to rallies scored in-window/member; definitional.
- 3d implementation yields zero passes; treat as untested, not evidence.
- F&O PIT: daily F&O Bhavcopy trailing-5-session union, 739 sessions
  2022-01-03..2024-12-31 (197→223 symbols).
- Detections CSV SHA256 a8e8a0ad… (8,646 rows with v10 features/gates).
