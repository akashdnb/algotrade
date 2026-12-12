# Detection lateness quantification — v9 detector

**Date:** 2026-12-12 · Descriptive only; no rules tested/tuned; holdout untouched.
**Prompt:** user chart verdict (AMBER/HAL): breakout identified after it is done,
charts not clean; quality over quantity; consider liquidity.

## Definitions
- Elapsed share = |detection close − zone edge| / (that + remaining favourable
  excursion to +3 sessions) — complement of v9 §8 RemainingShare.
- Travel = |detection close − prior close| (or session open) / daily ATR-14
  (Wilder, prior session). Candle range / ATR-15 through prior candle.
- Session-range share = range elapsed up to detection candle / full session
  range (descriptive; uses full session).

## Dev 2022-04..2024-12 (8,646 detections, Stage 2 set)
| slice | n | elapsed share p25/med/p75/p90 | >50% | >75% | travel prior-close med | >1 ATR | >2 ATR | candle range med (×ATR15) | session range elapsed med |
|---|---|---|---|---|---|---|---|---|---|
| overall | 8646 | .11/.22/.45/.74 | 21.6% | 9.5% | 1.01 | 50.9% | 12.8% | 3.00 | 82% |
| continuation | 2553 | .10/.18/.36/.62 | 15.0% | 5.6% | 1.00 | 49.9% | 11.1% | 3.13 | 82% |
| transition-5A | 5276 | .10/.20/.39/.67 | 17.0% | 7.5% | 1.06 | 54.1% | 14.2% | 3.12 | 83% |
| transition-5B | 817 | .47/.65/.81/.91 | 71.5% | 35.1% | 0.72 | 33.4% | 9.3% | 2.07 | 84% |
| long | 5637 | .11/.22/.45/.71 | 21.3% | 8.6% | 1.07 | 55.6% | 11.8% | 3.23 | 82% |
| short | 3009 | .11/.22/.46/.78 | 22.1% | 11.2% | 0.88 | 42.2% | 14.8% | 2.64 | 82% |
| Tier 1 | 6647 | .11/.22/.44/.72 | 20.6% | 8.7% | 0.95 | 45.4% | 8.2% | 2.98 | 82% |
| Tier 2 | 1999 | .12/.25/.50/.81 | 24.8% | 12.5% | 1.36 | 69.1% | 28.2% | 3.07 | 84% |

daily ATR, 46.3% >1, 11.4% >2. Elapsed displacement median 1.18×ATR-15 (p90 4.8×).

Reading: median detection is not extreme on elapsed share (22%), but (i) the
detection candle is typically a climax candle (3.0× ATR-15 vs §4 floor 1.5×),
(ii) half of detections arrive after >1 daily ATR of travel from prior close,
(iii) 82% of the session's range has typically already elapsed, and (iv) a fat
late tail: ~1 in 5 detections >50% elapsed, 1 in 10 >75%. 5B elapsed share is
inflated by construction (edge = old base top, far below detection).

## Liquidity terciles (dev, median daily turnover prior 60 sessions)
| tercile | n | turnover med | elapsed share med | >50% | travel med | >2 ATR | prec intra | prec multi | failure |
|---|---|---|---|---|---|---|---|---|---|
| low | 2882 | ₹24cr | .230 | 23.8% | 1.05 | 13.4% | 22.0% | 19.8% | 71.7% |
| mid | 2882 | ₹72cr | .216 | 21.1% | 1.01 | 11.8% | 20.2% | 17.3% | 74.9% |
| high | 2882 | ₹218cr | .218 | 19.7% | 0.99 | 13.3% | 19.6% | 18.0% | 74.8% |

Liquidity does not buy earliness or precision in dev (low tercile marginally
best) — a liquidity gate is a tradability/quality choice, not an alpha claim.

## Last month 2026-11-12..12-11 (164 detections, descriptive, window seen)
Elapsed share median .24, >50% 27.4%, >75% 14.0%; travel prior-close median
0.98 daily ATR, >1 47.6%, >2 13.4%; candle range median 2.46×ATR-15;
session-range elapsed median 83%. (24 detections lack full +3 window;
complete-only figures nearly identical.)
- **AMBER 2026-11-13 11:15 long 5A:** travel 2.55 daily ATR from prior close,
  3.22 from session open, session range 82% elapsed. Elapsed share only .16
  because price extended further within +3 sessions before failing — travel
  metrics, not elapsed share, capture this lateness.
- **HAL 2026-11-12 13:15 short 5A:** detection candle range 15.9× ATR-15,
  travel 1.24 daily ATR, session range 100% elapsed, elapsed share .34.
