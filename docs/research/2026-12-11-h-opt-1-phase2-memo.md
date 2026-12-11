# H-OPT-1 Phase 2 Memo — Development Event Study: Hypothesis Dead

**Date:** 2026-12-11
**Spec:** `docs/superpowers/specs/2026-12-11-options-divergence-research-design.md` §3, §7, §9
**Trials:** `config/trials.jsonl` 10–16
**Verdict:** **H2 fails its pre-registered gate decisively; per spec §3
and §9, H-OPT-1 is dead.** No Phase 3. The holdout (2024–2026) was not
looked at and remains unspent.

## 1. Design as run

Development era 2021–2023, nearest-expiry (≥1 day) minutes (245,325).
Primary outcome: spot forward return, episode minute t → t+60 min capped
at 15:15 IST (episodes after 15:00 excluded). Episodes merge signal
minutes <30 min apart. Inference: OLS with IV level, 30-min IV change,
drawdown from session high, time-of-day buckets, year fixed effects;
CR1 cluster-robust SEs by date. Gates: cluster-robust t ≥ 2.5, positive
coefficient, per-year signal means positive in ≥2 of 2021/2022/2023,
top-5-removed mean > 0, ≥100 signal episodes, robustness sign
consistency. Frozen thresholds from the development resid3 distribution:
90th pct = +₹0.2674 (ATM), +₹0.4277 (ATM+1).

## 2. Primary results

| Test | n signal | Coef (bps) | SE | t | Signal mean | Control mean | Gates |
|---|---|---|---|---|---|---|---|
| H1 raw divergence | 2,179 | +1.90 | 2.44 | 0.78 | +0.39 | −2.66 | fail (t) |
| H2 residual | 1,782 | **−0.06** | 2.73 | **−0.02** | −0.11 | −3.81 | fail (t, sign, top-5) |
| H3 zone interaction (base) | 35 | −6.00 | 7.76 | −0.77 | −3.58 | −0.66 | fail (all) |

H2 is the load-bearing test and it is a precise zero: −0.06 ± 5.4 bps
(95% CI). With 1,782 signal episodes the study had power to detect
effects above ~7 bps; the futures cost wall alone is ~3–5 bps round
trip, so even the confidence interval's upper bound is economically
marginal, and the point estimate is nil. The unconditional gap
(signal −0.11 vs dip controls −3.81 bps) is fully absorbed by the IV,
drawdown and time-of-day controls — residual strength minutes are
minutes when IV and drawdown already say "bounce likelier," and the
residual adds nothing beyond that.

H1 behaves as the spec predicted (vacuous): raw divergence's small
positive coefficient (+1.90 bps, t = 0.78) is the IV-expansion
confound, not information. H3's point estimate is negative; at base
touches, signal episodes did *worse* than non-signal touches after
controls (−6.0 bps), with per-year signal means −10.0 / +9.1 / −26.7
bps. H3's signal count fell to 35 after the 15:00 cutoff and control
completeness (52 raw), below the 100-event resolvability floor on its
own — but H3 is moot once H2 fails.

## 3. Robustness (all fail; signs flip)

| Variant | Coef (bps) | t |
|---|---|---|
| H2 threshold 80th pct | +0.78 | 0.16 |
| H2 threshold 95th pct | +1.34 | 0.59 |
| H2 horizon 30 min | −0.40 | −0.20 |
| H2 horizon 120 min | −1.89 | −0.54 |
| H2 ATM+1 strike | +2.83 | 1.06 |
| H2 dip-conditioned | +1.72 | 0.88 |
| H2 continuous dose-response | +0.27 /0.1₹ | 0.38 |
| H2 DTE ≥ 2 | +1.04 | 0.31 |
| H3 horizon 30 / 120 min | −7.51 / −1.23 | −1.19 / −0.13 |
| H3 ATM+1 | −6.01 | −0.74 |
| H3 5-min signal window | −10.93 | −1.64 |
| Placebo (bottom decile) | +0.98 | 0.35 |

No variant reaches |t| ≥ 2.5; the largest |t| in the suite is 1.64, in
the *wrong* direction. The bottom-decile placebo is also null, which
is what a well-constructed noise residual should produce in both tails.
MFE/MAE at signal touches (n=52, descriptive): +30.2 / −29.3 bps,
hit rate 55.8% vs 49.5% non-signal — symmetric excursion, no
stop/target asymmetry to rescue.

## 4. Interpretation

The video's core phenomenon is real as arithmetic — call premiums do
rise into index lows — and the verification showed why: implied
volatility expansion (India VIX +61.7% that morning) mechanically
lifts premiums by more than delta drags them down. Phase 2 answers the
follow-up question the video never asks: after removing delta, vega
and theta, does the leftover premium strength predict anything? On
three years of NIFTY data, across ~1,800 signal episodes: **no**. The
residual is microstructure noise around a correctly specified
Black-76 decomposition, in both tails, at every horizon and threshold
tried. The "smart money accumulation" reading of the residual is
unsupported — consistent with the participant-OI evidence from the
verification (retail call longs surged on 5 Aug 2024; institutions
were net call-short).

Classification update for the original fact-check: the video's
*phenomenon* remains Partially genuine (real, IV-explained); its
*strategy* claim — that this signal identifies high risk-reward
reversals — moves to **Misleading**: tested directly, the signal has
zero forward edge before costs, and the presenter's single
cherry-picked example is the IV effect wearing a narrative.

## 5. What was spent and what remains

- Trials 10–16 recorded in `config/trials.jsonl` with results.
- Holdout: **unspent**. No 2024–2026 outcome was computed. Per spec
  §7.3 the holdout look exists only for a hypothesis that survives
  development; this one did not, so the look is not taken. The
  holdout budget is intact for future hypotheses.
- Infrastructure that survives the hypothesis: the public-data pipeline
  with era-conditional reconciliation, parity-forward/Black-76 feature
  code with tests, point-in-time zone builders, and the empirical lot
  calendar. All are reusable for any future intraday options
  hypothesis; none is wired into production.
- The §2 scope exception lapses with the hypothesis: no further
  options/intraday work proceeds under H-OPT-1.

## 6. Limitations of the negative result

- NIFTY-primary: BANKNIFTY weekly data does not exist publicly for
  2021–2024; a BANKNIFTY-specific effect cannot be excluded, but there
  is no mechanism by which the residual would carry information in one
  index and be exact noise in its sibling, and the burden of proof for
  spending on BANKNIFTY data now sits with a new hypothesis.
- 1-minute closes, no bid/ask: residual measurement noise attenuates
  effects toward zero. Attenuation cannot explain a point estimate of
  −0.06 with SE 2.7 across 1,782 episodes unless the true effect is
  itself below the cost wall.
- The residual uses Black-76 with a constant rate and straddle ATM IV;
  richer vol-surface dynamics (skew moves) could in principle hide a
  signal in the smile rather than the level. That is a different
  hypothesis (H-OPT-2 territory), not a rescue of this one.
