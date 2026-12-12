# Breakout detection — exact definitions v9 (clarification-only revision)

**Date:** 2026-12-12 · **Status:** APPROVED by Akash 2026-12-12 12:14 IST — frozen. Chart verification run same day (verify/chart-verification-2026-12-12.md); implementation only after verification results approved.
**Purpose:** detect breakouts before the rally ends. Stage 1 detection validation → Stage 2 detection quality (precision/recall) → Stage 3 trading (later, separate).
**Changes from v8:** clarification-only — provenance layers (video principles vs research definitions), overlapping zones, exact candle-touch definition, missing-candle / zero-ATR / invalid-range handling. Thresholds, philosophy and pre-committed chart outcomes unchanged. If an expected chart example fails the finalized definitions, record it honestly; never modify rules to fit a historical example. On approval, this specification freezes and the hard chart-verification gate is next.

## 0. Provenance — two layers, kept separate
- **Video-derived principles** (from "How Pro Trader Do Breakout Trading"): trend alignment / regime awareness, support & resistance, breakout strength vs weakness, studying price approach to a level, failed breakouts/breakdowns, trapped-trader interpretation, support/resistance role reversal, volume as breakout context. The video specifies no mechanical system: no entry prices, stops, targets, position sizing, ATR thresholds, EMA periods or fractal rules.
- **Algorithmic research definitions** (designed here to make the principles testable, NOT attributed to the video): 50-day EMA + 10-session slope, daily/15m fractal rules, 0.5×ATR clustering, 0.25×ATR approach, 1×/2×ATR rejections, virgin-only eligibility, tier age thresholds, 1.5×ATR range, 0.5×ATR displacement, two-thirds close position, 5-session and 3-session sequence windows, 09:30–15:00 eligible window, 100 bps / 2× daily ATR rally thresholds, precision/recall methodology.
- **Naming honesty:** §5A output is a *trap-and-reclaim pattern* — price behaviour consistent with trapped traders, not confirmed trapped-trader activity. Volume is a recorded research variable evaluated separately, not a filter; the detector does not currently test volume confirmation. §5B is a narrower algorithmic interpretation of role reversal, not every role-reversal setup.

## 1. Classes
- **Continuation:** breakout in direction of established daily trend.
- **Transition:** breakout beginning a new trend (§5 sequences).
- Exactly one primary class per detection. **Priority:** if daily regime already matches direction, class = continuation; transition applies only when regime does not already match. Mirror for shorts.
- **Deduplication:** one unique detection ID per (symbol, direction, zone, breakout candle). All qualifying structural evidence stored separately; exactly one primary class assigned. A transition sequence whose regime later turns matching is not counted again as continuation.

## 2. Daily regime (prior-session information only)
Computed at prior session close; nothing from the detection session:
- **Uptrend:** daily close > 50-day EMA AND 50EMA rising over last 10 sessions AND last two confirmed daily swing highs ascending AND last two confirmed daily swing lows ascending.
- **Downtrend:** exact inverse. **Sideways:** everything else.
- Daily swings: 3-bar fractals, recognized only after all 3 confirmation sessions complete.
- Conservative classifier by design; do not loosen to increase detections.
- Longs only if uptrend (continuation) or transition-up (§5); shorts only if downtrend or transition-down. Sideways without transition structure = no detection.

## 3. Zones — states, formation, tiers
- **Supply zone:** cluster of 15m swing highs (2-bar fractals, confirmed after 2 subsequent candles) with ≥2 rejections (approach within 0.25×ATR, turn down ≥1×ATR) or 1 strong rejection (turn down ≥2×ATR). Zone = [lowest swing, highest swing].
- **Rejection ATR reference:** each rejection is measured with ATR-14 (15m) frozen at that swing's confirmation — both the approach distance (≤0.25×ATR) and the subsequent reversal (≥1×ATR / ≥2×ATR) use that swing's frozen ATR, never ATR at the rejection event or later.
- **Cluster lifecycle:** once a zone is formed, it is immutable — boundaries, tier and availability timestamp never change. A later qualifying swing near a formed zone does not join or modify it; it starts a new candidate cluster or joins another **unformed** candidate cluster only — never an already formed zone. Each candidate may form its own zone with its own availability timestamp and virginity evaluated independently.
- **Exact clustering algorithm:** sort confirmed swings chronologically. Each cluster's ATR reference is the frozen ATR of its **anchor swing** (the first swing that started the cluster). A new swing joins the cluster only if its distance from the cluster's lowest swing ≤ 0.5× the **anchor swing's** frozen ATR — the candidate swing's own ATR plays no role. No transitive merging — separate clusters never combine if total range would exceed the threshold; rejection criteria must be satisfied by the cluster as a whole; boundaries and availability timestamp freeze once formed.
- **Virgin status vs formation:** candles that establish a zone (the swings and rejections forming the cluster) are formation interactions, recorded separately, and do **not** count as tests — otherwise virtually every two-rejection zone would be ineligible by construction. Virginity is evaluated from the zone's **availability timestamp** onward: virgin = no candle touches the zone after availability; tested = price enters the zone after availability without a completed close beyond the far edge; broken = completed close beyond the far edge after availability. A completed close beyond the far edge *during* formation prevents the zone from forming at all (the cluster is discarded, not labelled broken).
- **Virgin eligibility timing:** zone eligibility is evaluated **immediately before the breakout candle begins** — the zone must be virgin at that point. The breakout candle itself is permitted to touch the zone and close beyond the far edge; that event changes the zone's state to broken after detection. A zone tested or broken by any earlier candle is ineligible.
- **Candle touch, exactly:** a candle touches a supply zone if its high ≥ zone bottom (demand: low ≤ zone top). Touch after availability without a completed close beyond the far edge → tested. Wicks count as touches; only closes break.
- **Overlapping zones:** multiple formed zones may overlap in price; each keeps its own identity, tier and state. A breakout candle is evaluated against every virgin zone it closes beyond; deduplication (§1) still yields one detection per (symbol, direction, zone, candle), and if several zones qualify on the same candle, each produces its own detection record linked to its zone — counts reported both per-detection and per-candle to avoid inflation.
- **Adjustment policy:** all prices (daily regime, zones, candles) on one consistently adjusted series: split/bonus factors applied multiplicatively with ex-dates, dividend handling documented per data source and applied uniformly; a corporate action or symbol rename never resets virgin status or zone identity; zone boundaries are restated by the same factors as prices, so relative position is preserved. Adjustment method and factor source recorded with any dataset used.
- **ATR freezing:** clustering ATR is the ATR-14 (15m) at the moment the relevant swing is confirmed; historical zone boundaries never change with future volatility.
- **Zone availability timestamp:** the later of (swing confirmation, rejection confirmation, cluster criteria satisfied). Detector must not use an incomplete rejection.
- **States:** **Virgin** = no subsequent candle has touched the zone. **Tested** = price entered the zone but no completed candle closed beyond the far edge. **Broken** = completed candle closed beyond far edge.
- **Eligibility:** virgin zones only. Tested zones recorded for later study, not eligible.
- **Tier 1 (intraday):** formed ≥2 sessions ago, virgin. **Tier 2 (major):** formed ≥20 sessions ago, virgin. **Precedence:** a zone satisfying Tier 2 is labelled Tier 2 (not both). Zone age tagged per detection.
- Mirror for demand zones.

## 4. Strong-move breakout candle (exact formulas)
ATR-14 computed from the last 14 **completed** 15m candles **excluding** the breakout candle.
- Range = High − Low ≥ 1.5 × ATR-14.
- Long: Close ≥ ZoneTop + 0.5 × ATR-14. Short: Close ≤ ZoneBottom − 0.5 × ATR-14.
- Candle position: long (Close−Low)/(High−Low) ≥ 2/3; short ≤ 1/3.
- Volume: recorded only, not a condition.

## 5. Transition sequences
### 5A. Trap-and-reclaim (two separate events)
1. Price breaks below an identified demand zone or confirmed swing low (failed-breakdown setup).
2. Price reclaims that broken level: a completed 15m candle closes back above it (reclaim confirmation; strong-move candle NOT required for the reclaim itself).
3. Price approaches an identified virgin supply zone. **"Approaches" is recorded context, not a required condition:** record the minimum distance between price and zone bottom between reclaim and breakout, normalized by ATR-14 (15m) frozen at the reclaim candle's close — one fixed denominator for the whole interval, not per-candle ATR. No threshold gates the sequence. The required events are steps 1, 2 and 4.
4. A §4 strong-move candle closes beyond the supply-zone top → **transition detection** (timestamp = that candle's close).
- Sequence window: 5 trading sessions measured from the **initial failed breakdown** (step 1) to the final supply breakout (step 4) — not from the reclaim.
- **Invalidation:** once a completed candle closes back below the reclaimed demand level, that trap-and-reclaim sequence is invalidated; a later supply breakout does not revive it. Mirror for transition-down.
- Swiggy must satisfy this sequence exactly as written; rules are not fitted to the chart.
### 5B. Base-break-retracement
- **Base:** ≥5 trading sessions sideways (daily regime sideways throughout), range bounded by an identified virgin supply zone at top.
- **Base break:** §4 candle closes beyond zone top.
- **First pullback:** identified as the first confirmed intraday swing low (2-bar fractal) after the base-break candle that is lower than the base-break session's post-break high and forms within 3 sessions of the base break. **Proximity:** no minimum approach to the zone is required — any confirmed decline qualifying as above is the first pullback; its depth and closest distance to zone top (in ATR, frozen at base-break candle close) are recorded. **Complete** when that swing low is confirmed (2 subsequent candles) without any completed 15m candle closing below zone top. **Holding** = no completed 15m candle closes below zone top throughout (wicks may penetrate). A close below zone top before pullback completion invalidates the sequence.
- **Pullback timing:** the pullback pivot candle must form within 3 sessions of the base break; its two confirmation candles may fall after that window. Detection waits for confirmation — no detection before the pullback is confirmed.
- **Detection:** first intraday swing high that **forms after the first pullback pivot low** (2-bar fractal) and is **confirmed before the breakout candle** breaks with a §4 candle. Detection timestamped at that candle's close, never retrospectively at the swing candle.
- **Candle roles explicit:** initial base breakout = §4 strong-move candle; first pullback holds above zone top; subsequent swing-high break = **another** §4 strong-move candle; detection = close of the subsequent candle. The first breakout is never the detection.
- **Time-window scope:** §7's eligible candle window (starts 09:30–15:00 IST) applies to **both** the initial base-breakout candle and the later detection candle. A base break outside the window does not start a sequence.
- Mirror for transition-down.

## 6. Continuation
- Regime matches direction (§2); breakout of Tier 1 or Tier 2 virgin zone with §4 candle. No pullback/higher-low shape required.

## 7. Detection timing
- Detection time = close of the breakout candle. Candle timestamps = start times.
- Eligible candles: starts 09:30 through 15:00 IST (09:15 candle excluded; 15:00–15:15 last eligible; 15:15–15:30 excluded).
- Opening gap beyond zone without an intraday §4 candle = no detection.
- **Session endpoint:** 15:30 close (last 15m candle). No assumed 15:25 candle. (Finer-grained 15:25 measurement only if 1m data explicitly used and labelled.)

## 8. Rally measurement (two objectives, reported independently)
**Objective A — detection quality.** For each detection, horizons: remaining session, +1, +2, +3 sessions.
- Long MFE_h = (MaxHigh_h − DetectionClose) / DetectionClose; short mirrored. MAE computed independently, same horizons.
- ElapsedMove (long) = DetectionPrice − ZoneEdge; short mirrored. RemainingShare_h = RemainingMove_h / (ElapsedMove + RemainingMove_h), reported per horizon, consistent price units, rally endpoint defined before calculation.
- **Measurement labels (never conflated):** *maximum favourable excursion* = whether price reached the threshold at any point (max high / min low); *closing-price excursion* = whether price retained the move at the session close. §8 outcomes use maximum excursion; §9 intraday precision uses closing-price excursion. Results carry separate labels for each.
- **Intraday rally:** ≥100 bps maximum favourable excursion within detection session, measured from detection close. **Multi-session rally:** ≥2× daily ATR favourable excursion measured from detection close over the remainder of the detection session plus the next 3 trading sessions; **daily ATR reference frozen at the prior session close** before detection (ATR-14 on daily bars, point-in-time). Reported separately, never combined into one headline. Multi-session follow-through is a research outcome, not overnight-holding permission.
- **Failure:** long = subsequent 15m close below supply-zone top; short = close above demand-zone bottom. Also record whether failure close is inside the zone or beyond its opposite boundary.

## 9. Recall denominator (independent of detector)
- Significant rallies labelled independently of detector zones: direction-aware excursions from a confirmed intraday pivot low to subsequent peak, minimum favourable movement 2× daily ATR within 3 sessions; mirrored for declines. **Pivot confirmation:** intraday pivots are 2-bar fractals confirmed after 2 subsequent candles, same rule as detector swings; a rally's start is its pivot candle, usable for matching only after confirmation. **Daily ATR reference:** ATR-14 on daily bars frozen at the session close prior to the rally start pivot — fixed and point-in-time, never recomputed as the rally develops.
- **Rally separation:** a new rally requires a confirmed intervening pullback pivot (minimum pivot separation: pullback of ≥0.5× daily ATR from the prior peak) before the next excursion can be labelled separately; simultaneous up/down excursions labelled by their own pivots; overlapping 3-session windows resolved by pivot order, each excursion counted once.
- **Matching (recall):** one-to-one between detections and significant rallies. A detection may match only a rally of the **same symbol and same direction**. Matching window: detection timestamp after rally start pivot confirmation and before 50% of eventual excursion elapsed, where **50% means price progress** — (detection price − start pivot price) / (peak price − start pivot price) < 0.5 for longs, mirrored for shorts — never elapsed time. **Order and tie-breaks:** process rallies in chronological order of start pivot; each rally takes the earliest unmatched eligible detection; if two detections share a timestamp, lower detection ID wins; a detection already matched is unavailable to later rallies. One detection cannot claim multiple rallies; one rally cannot be claimed by multiple detections.
- **Recall** = significant rallies matched to a detection before 50% price progress / total significant rallies. **Precision** is a separate test: a detection counts as precise if it produces a qualifying favourable move **relative to detection close** within the predefined forward window — intraday: ≥100 bps favourable excursion from detection close to the 15:30 session close; multi-session: ≥2× daily ATR (frozen at prior session close, §8) favourable excursion from detection close over the remainder of the detection session plus the next 3 trading sessions. Reported separately per §8. Precision does **not** use the one-to-one rally matching; a detection can be precise without matching a significant rally, and a rally can be detected too late to count toward recall. Report both, never conflated.
- Report precision and recall by: class (continuation/transition), direction, tier, stock, time of day.

## 10. Short eligibility (detection vs tradability)
- Short detections recorded for all stocks. F&O eligibility is **point-in-time**: taken from the historical F&O list as of the detection date, never today's universe applied backwards. Eligible on that date: flagged eligible for further evaluation. Not eligible on that date: flagged not tradable under current rule. Detection research loses no bearish-structure information.

## 11. Exclusions and data integrity
Sideways regime without transition structure; tested/broken zones (virgin only); marginal candles (§4 unmet); opening gaps without intraday §4 candle; detections outside eligible candle window.
- **Missing candles:** never interpolated. A symbol-session with gaps in the eligible window is flagged; detections requiring the missing candles (swing confirmation, ATR) are not emitted for that symbol-session; gaps counted and reported.
- **Zero/undefined ATR:** insufficient history or flat series → no zone formation and no detection for that symbol until ATR is defined and positive.
- **Invalid candle ranges:** high < low, open/close outside [low, high], or non-positive prices → candle rejected, symbol-session flagged, no detection derived from it.

## 12. Chart verification (pre-committed, labels unchanged) — HARD GATE
Replay with full-resolution charts + historical 15m/daily OHLCV; every prerequisite must have been available at the exact candle close. This is a hard gate, not a documentation step: implementation begins only after verification results are recorded and approved.
- **Lenskart Nov 19 12:15 long:** NO detection (daily downtrend, minor swing, non-virgin zone).
- **Jindal Steel Nov 23/26 longs:** NO detection (sideways regime).
- **Swiggy Dec 11 09:45 long:** Transition long — only if §5A sequence (failed breakdown → reclaim → virgin supply breakout) verifies exactly.
- **OLAELEC Dec 4 11:45 long:** NO detection (minor swing, downtrend, unbroken supply above).
No implementation, parameter optimization or backtesting until v9 approved and verification passes.
