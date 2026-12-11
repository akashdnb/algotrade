# H-OPT-1 Phase 1 Report — Features, Zones, and the Construct Finding

**Date:** 2026-12-11
**Spec:** `docs/superpowers/specs/2026-12-11-options-divergence-research-design.md` §4–§5, §9
**Verdict:** Feature pipeline built and unit-tested (23/23). One
construct-level finding requires a decision before Phase 2: the
pre-registered swing-low zone definition cannot reproduce the motivating
event's zone and yields too few development events to resolve H3; a
mechanical base-zone variant reproduces the June 2024 base and has
adequate counts. No forward returns were computed in this phase.

## 1. What was built

`algotrade/research/options_divergence/` (research-only, imported by
nothing in production):

- `black76.py` — Black-76 price/Greeks/IV on the parity forward. Units
  are in the function names (`vega_per_vol_point`, `theta_per_day`)
  because a unit slip manufactures fake residuals.
- `zones.py` — point-in-time swing-low zones (spec §4), base zones
  (variant, §3 below), touch events (§4.2).
- `features.py` — per-expiry minute pipeline: parity forward (median of
  3 strikes nearest spot with both legs traded, ±1% sanity), ATM strike
  re-struck at 15-minute boundaries, straddle ATM IV, per-strike IV by
  vectorised bisection, residual `resid_t` and `resid3` for the ATM call
  and ATM+1 call, eligibility per §5.3, raw-divergence flags for H1.
- `scripts/research/options_divergence/build_features.py` — builds all
  expiries + both zone-event tables.
- `scripts/research/options_divergence/pin_lot_eras.py` — empirical
  lot-size calendar (§4).

Design choices recorded: ATM IV is the **straddle mean** (CE+PE), not the
call leg alone — with call-only IV the vega control absorbs exactly the
call-specific strength H2 tests for (a synthetic test caught this: an
injected +₹8 call mispricing left resid ≈ 0 under call-IV, ≈ +₹4 under
straddle-IV). Re-strike boundary minutes are ineligible (they compare
two contracts). r = 6.5% constant; T to expiry-day 15:30 IST.

## 2. Tests (23 passed)

- Put-call parity identity; forward recovery exact.
- IV round-trip across moneyness/maturity/vol grid; below-intrinsic
  prints rejected as NaN.
- Greeks vs finite differences (caught a theta carry-sign bug:
  −20.217 vs −20.168; fixed, now exact).
- **§2.2 reproduction:** BANKNIFTY 5 Aug 2024 EOD — parity forward
  50,095.1 from Bhavcopy closes; Black-76 IVs 26.5 / 26.1 / 25.7 for
  50000/50100/50200CE vs the verification's spot-BS 26.0 / 25.6 / 25.2
  (within 0.75 vol points, skew ordering preserved).
- Zones: confirmation lag enforced (a swing does not exist until 3
  sessions later); appending future bars leaves `zones_asof` unchanged;
  clustering and 0.5% width cap; touch requires the ≥0.8% decline.
- Features on synthetic Black-76 markets: resid ≈ 0 under pure forward
  moves and under a pure IV jump (while the raw-divergence flag fires —
  the H1/H2 distinction works as designed); injected call mispricing
  survives in resid; zero-volume minutes ineligible.

## 3. The construct finding

Spec §4 pre-registered this check: reproduce a zone near 49,650–49,800
for 5 Aug 2024 from data available on 2 Aug, or report the failure.

**Swing-low construct: fails.** Live zones on 5 Aug 2024: 50,438.30
(26 Jul swing), 51,749.45, 51,996.65, plus May lows. The June base lows
(49,530–49,799 over 10–14 Jun) are higher lows after the 4 Jun crash
low of 46,077.85 — they are not 3-3 fractal swing lows. 5 Aug registers
**no swing touch** (price slices through 50,438 before the 0.8% decline
condition can be met inside its band). The motivating event is not an
event under this construct.

**Base construct: reproduces it.** Maximal sets of ≥4 daily lows within
a 0.5% band over the prior 60 sessions, overlaps merged, known from the
session after the 4th low. Live on 5 Aug 2024: **[49,530.45, 49,900.20]**
(June 10–14 + 18 Jun lows), touch at **11:18 IST**, low 49,898.80,
decline 1.67% — six minutes before the 49,719.10 low. Neither construct
reproduces the presenter's Fibonacci anchor; the base construct
reproduces the consolidation he pointed at.

Event counts (touch events, all years / development 2021–2023):

| Construct | All | Dev | Dev signal-ready* | Dev top-decile resid3 |
|---|---|---|---|---|
| Swing | 192 | 50 | 50 | 17 |
| Base | 476 | 149 | 144 | 52 |

\* resid3 valid at the touch minute in the nearest-expiry (≥1 day)
feature file.

Spec §7.2: fewer than 100 development signal events → the correct output
is "unresolvable with available data." Swing (50) is below that line
before Phase 2 starts; base (144) clears it, though 52 top-decile
events still demand a large effect for cluster-robust t ≥ 2.5.

**Recommendation:** base zones as the primary H3 construct; swing zones
reported descriptively only (or dropped). Each construct actually
evaluated in Phase 2 counts in the §7.4 trial registry. This choice was
made on construct fidelity and event counts only — no outcomes examined.

Caveats on the base construct: merged zones can chain wide (one live
5 Aug zone spans 51,748–52,483 from 17 lows), and base touches are
frequent (median decline at touch 0.93% vs swing 1.20%) — the matched
controls in Phase 2 carry the burden of separating "zone" from "any
1% dip." 2025 event counts jump under both constructs (base 170 in
2025); snapshot-era spot lows (Phase 0 report §4) may contribute, and
Phase 2 must check era balance in controls.

## 4. Lot-size calendar (pinned empirically)

Median public-quantity/Bhavcopy-contracts ratio, monthly samples
bisected to the session (`reports/options_divergence/lot_eras.json`):

| From | Lot |
|---|---|
| 2021-05-27 | 75 |
| 2021-07-23 | 50 |
| 2024-04-26 | 25 |
| 2024-12-27 | 75 |
| 2025-12-31 | 65 |

## 5. Feature coverage

All 267 expiries built: 1,062,410 minutes, 797,388 eligible (75.1%),
815,047 with valid resid3. Coverage concentrates in each expiry's final
~9 days (far-dated monthly strikes are listed far from spot and trade
thinly; parity forwards are correctly invalid there — the
nearest-expiry rule in Phase 2 uses exactly the covered minutes).
Development nearest-expiry minutes: 245,325, of which resid3 valid
241,034 (98.3%).

resid3 (ATM call, development): deciles −0.185 / −0.068 / +0.011 /
+0.118 / +0.267 (10/25/50/75/90th pct), 99th pct +0.797. Residuals are
sub-rupee and near-symmetric — Greeks explain most premium movement, as
they should if the plumbing is right. The 90th percentile (+₹0.267) is
the pre-registered top-decile threshold candidate for Phase 2 bands.

## 6. What Phase 1 did not do

- No forward returns, no event outcomes, no band optimisation. The
  deciles above are feature distribution only.
- No holdout data touched beyond feature construction (features are
  mechanical transforms; holdout *outcomes* remain unexamined).
- BANKNIFTY features not built (monthly-only public data, spec §8).

## 7. Next (Phase 2, on approval of the construct decision)

Pre-register in the trial registry, then: H1 raw-divergence event study
(expected vacuous), H2 residual event study vs matched controls
(cluster-robust t ≥ 2.5, IV/drawdown/time controls, ±20% robustness,
top-5 removal, ≥2 of 2021/2022/2023 positive), H3 zone interaction
under the chosen construct. Kill criteria per spec §7.2.
