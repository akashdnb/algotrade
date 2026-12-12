# v10 chart verification — core rules applied exactly

**Date:** 2026-12-12 · Core = 1a/1b travel ≤1.0× daily ATR, 6a turnover
≥₹25cr, 6b slot turnover ≥₹25L, 6d PIT F&O for shorts,
transition-only-from-sideways. Recent data: Upstox public daily (from
2026-03-01) + 15m (from 2026-08-01). Selection of clean-early examples:
three lowest travel-1a detections in last-month 164 (distinct symbols,
transition-from-sideways satisfied), chosen by that stated rule before
core verdicts were read. Dev valid-rejected: earliest precise-multi
detection per direction with travel >1.0× in lateness_dev.csv.

| Example | Pre-committed label | Result | Verdict |
|---|---|---|---|
| AMBER Nov 13 11:15 long 5A | excluded | travel 2.55×/3.22×, transition in downtrend → excluded | PASS |
| HAL Nov 12 13:15 short 5A | excluded | travel 1.24×/1.35×, range 15.9×, transition in uptrend → excluded | PASS |
| Swiggy Dec 11 10:00 long 5A | excluded by 1a/1b, passes 1c/1d | travel 1.25×/1.29× excluded; disp 1.39×, range 2.53× pass bands; liquidity passes | PASS (cost as pre-committed) |
| HAVELLS Nov 12 10:30 long 5B tier2 | clean early, expect retained | travel 0.02×/0.20×, turn ₹79.5cr, slot ₹158L → retained | PASS |
| PIDILITIND Nov 23 09:30 long 5B | clean early, expect retained | travel 0.04×/0.06×, turn ₹96.9cr, slot ₹411L → retained | PASS |
| FIRSTCRY Dec 11 12:30 short 5B | clean early, expect retained | travel 0.15×/0.10×, liquidity passes, **but not F&O-eligible (6d)** → excluded | FAIL (6d) |
| ALKYLAMINE Apr 1 2022 long 5A (dev, precise-multi) | valid move rejected | travel 1.01×, turn ₹16.5cr → excluded 1a+6a | as expected (cost) |
| GODREJPROP Apr 12 2022 short 5A (dev, precise-multi) | valid move rejected | travel 1.02×, transition in uptrend → excluded | as expected (cost) |

Notes, honestly:
- All three clean-early picks are transition-5B with zone displacement
  4.1–8.8× ATR-15 (old base top far below detection) — experimental 1c
  would reject all three. Earliness by travel ≠ earliness by displacement
  for 5B; recorded, not adjusted.
- FIRSTCRY shows 6d biting on a clean early short; that is the quality-set
  design, recorded as a label fail.
- Last-month core pass rate (ex-6d): 63/164.
