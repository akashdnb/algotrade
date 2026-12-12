# Stage 1 — detector implementation & validation (v9 frozen)

**Date:** 2026-12-12 · Code: detector.py · Tests: test_detector.py (all pass)

## Implemented
Daily regime §2 (prior-session), zones §3 (clustering, anchor ATR, rejection
freezing, virgin/tested/broken, tiers, eligibility immediately before candle),
strong candle §4, continuation §6, transition §5A trap-and-reclaim and §5B base-break-retracement (5-session
window from initial break, invalidation), detection timing §7, dedup §1,
class priority §1.

## Not yet implemented

- §8/§9 rally measurement, precision/recall (Stage 2).
- §10 PIT F&O flag (needs F&O eligibility table wired in).

## Validation
- Reproduces chart verification exactly: no Lenskart Nov 19, Jindal Nov 23/26,
  OLAELEC Dec 4 detections; Swiggy transition-5A at Dec 11 10:00 candle
  (10:15 close, 204.70, Tier-2 zone 201.30), none at 09:45.
- Look-ahead truncation test: for each symbol, detections on truncated series
  (1/3, 1/2, 3/4, minus-25-bars) exactly match full-series detections up to
  the cutoff — no future information enters any detection.
- Descriptive run (Sep–Dec 2026, 4 symbols): Lenskart 0, OLAELEC 0,
  Jindal 2 (Oct 8 short continuation, Nov 4 long transition-5A),
  Swiggy 4 (Oct 21 short continuation; Nov 5, Dec 9, Dec 11 long transition-5A).
  Detector is selective: ~6 detections / 4 symbols / ~2.5 months.

## Next
1. Implement §5B + tests.
2. Commit to branch research/intraday-breakout-v1 (never merge).
3. Stage 2: precision/recall on U-300T — needs 15m data pull for universe
   (HF snapshot through 2026-11-14 on worker, or Upstox public pull).
   Data-contamination disclosure: Nov 12–Dec 11 2026 descriptive look already seen.
