# Chart verification — v9 frozen definitions vs pre-committed labels

**Date:** 2026-12-12 · **Definitions:** detector-definitions-v9-2026-12-12.md (approved 12:14 IST, frozen)
**Data:** Upstox public historical candles (no auth): daily from 2025-06-01, 15m from Sep/Oct 2026 per symbol, through event day. Instrument keys from Upstox NSE master.
**Implementation notes (interpretations where v9 is silent):** ATR-14 = Wilder smoothing; daily swing = 3 bars each side, usable after 3 confirmation sessions; rejection = post-swing reversal ≥1×ATR (strong ≥2×) before any close beyond the swing, ATR frozen at swing confirmation; §4 ATR = ATR-14 through prior completed candle. Signal times treated as candle-close times; both adjacent candles checked.
**Code:** verify/verify.py · raw data verify/*_daily.json, verify/*_15m.json

## Results

| Example | Pre-committed label | v9 result | Verdict |
|---|---|---|---|
| Lenskart Nov 19 12:15 long | NO detection | NO detection | PASS (reason differs) |
| Jindal Steel Nov 23 12:00 long | NO detection | NO detection | PASS (reason differs) |
| Jindal Steel Nov 26 long | NO detection | NO detection | PASS |
| OLAELEC Dec 4 11:45 long | NO detection | NO detection | PASS |
| Swiggy Dec 11 09:45 long | Transition long | NO detection at 09:45 close; transition detection at **10:15 close** | FAIL as labelled (15 min late) |

## Detail

### Lenskart Nov 19 — NO ✓
Regime (prior session Nov 18): **uptrend** by v9 §2 — close 732.10 > EMA50 678.46, EMA rising (653.95 ten sessions prior), swing highs 699.00→762.75, swing lows 648.15→701.50 ascending. Not the "daily downtrend" in the pre-committed reason — the chart-level read and the conservative classifier disagree; the classifier is what v9 tests.
Candle ending 12:15: range 1.25 = 0.38×ATR, close position 0.60 — §4 fails on range and position. Nearest virgin supply 752.75 (Tier 1, age 2) and 762.75 (Tier 1, age 10), both far above close 745.00. No detection either adjacent candle.

### Jindal Steel Nov 23 — NO ✓
Regime (Nov 20): **uptrend** by §2 — close 1131.90 > EMA50 1107.91 rising, swings ascending (1053.90→1175.50; 1000.80→1132.70). Not sideways as pre-committed reason stated.
12:00-start candle is strong (range 3.21×ATR, close position 0.80, close 1138.90) but nearest virgin supply [1137.50, 1138.30] Tier 1 requires close ≥ 1138.30 + 0.5×5.83 = 1141.22 — displacement fails. Next virgin [1141.40, 1142.00] also unbroken. No detection.

### Jindal Steel Nov 26 — NO ✓
Regime (Nov 25): sideways (close 1105.00 < EMA50 1108.68). Candle range 1.01×ATR — §4 fails; nearest Tier-1 virgin supply 1172.20 far above. No transition sequence. No detection.

### OLAELEC Dec 4 — NO ✓
Regime (Dec 3): sideways by §2 (close 28.84 < EMA50 34.08 falling, but last two daily swing highs ascending 36.46→37.00, so not downtrend). 11:45-start candle strong (2.66×ATR, position 0.99, close 30.56) but nearest virgin supply [31.12, 31.15] Tier 1 requires close ≥ 31.29 — displacement fails; real supply stack 32.43–33.62 virgin above, consistent with the ₹32.97–33.30 read. No detection.

### Swiggy Dec 11 — FAIL as labelled, detection one candle later
Regime (Dec 10): sideways (close 192.80 < EMA50 201.79 falling; swing highs descending, swing lows ascending) — transition is the only possible class. ✓
§5A sequence: demand ~176.2–176.8 broken Dec 9 (session low 169.00), reclaimed same session (close 182.31 daily / intraday closes back above), no completed close back below the reclaimed level afterwards, final breakout within 5 sessions of Dec 9. Steps 1–2 verify; no invalidation.
Step 4 at the labelled candle (09:45 start, close 199.92): range 2.42×ATR ✓, close position 0.89 ✓, but nearest virgin supply is 201.30 (Tier 2, formed Nov 11, age 21 sessions) requiring close ≥ 201.30 + 0.5×2.23 = 202.42. Close 199.92 does not even reach the zone top. **No detection at 09:45/10:00 close.**
Next candle (10:00 start, close 204.70): zone still virgin before it (prior candle high 200.50 < 201.30), range 6.21 ≥1.5×ATR, position 0.88, close ≥ 202.42 ✓ → **transition long detection at 10:15 close**, entry reference 204.70, still ~6% below the session high 219.72 — detected before the rally ended, one candle later than the label.

## Honest summary
- 4 of 5 labels reproduce exactly (Jindal counted twice). The three NOs hold, though two hold for different reasons than pre-committed (regime classifier reads Lenskart and Jindal Nov 23 as uptrend; §4/displacement is what blocks them).
- Swiggy's transition structure verifies exactly as §5A requires, but the labelled 09:45 candle fails displacement against the Tier-2 virgin zone at 201.30. Detection occurs 15 minutes later. Per the frozen-spec principle, rules were not adjusted to fit; the label is recorded as failed-as-timestamped, structure confirmed.
- Interpretation choices (Wilder ATR, rejection mechanics, 3-bar daily fractal) are documented above; none is close enough to a boundary to flip any verdict except possibly Jindal Nov 23 displacement (short by 2.32, ~0.4×ATR — not marginal).
