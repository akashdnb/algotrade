# Options Divergence at Demand Zones — Research Design (H-OPT-1)

**Status:** **Closed — hypothesis dead (2026-12-11).** Phases 0–2 ran as
approved; H2 failed its pre-registered development gate (coef −0.06 bps,
t = −0.02, 1,782 signal episodes), so per §3/§9 the research stops here:
no Phase 3, no holdout look (holdout unspent). Memo:
`docs/research/2026-12-11-h-opt-1-phase2-memo.md`. The §2 scope exception
lapses with the hypothesis.
**Context:** PROJECT.md §2 (arena decision), §3 (cost wall), §8 (validation
protocol), §11m (holdout status). Motivating event verified 2026-12-11
(§2 below).

> **Scope exception, stated plainly.** §2 puts index intraday and options
> explicitly out of scope for Phase 0 — no F&O experience, historical chain
> data expensive/unavailable, and intraday is where the algos live. This spec
> does not overturn that decision. It proposes a *bounded, research-only*
> exception: one hypothesis, tested under §8 discipline, with pre-registered
> kill criteria, that either dies cheaply or earns a separate arena decision.
> Nothing here touches `momentum_v1`, the deployed paper system, its capital,
> or its holdout budget. The exception was approved 2026-12-11 for
> Phases 0–2 only (§9); Phase 3+ still requires the Phase-2 memo.

## 1. Purpose

A popular "Smart Money Concepts" video claims that when Bank Nifty fell
sharply on 5 Aug 2024, a call option's premium *rose* against the index —
allegedly revealing institutional accumulation at a support zone, ahead of a
~1,000-point reversal. The claim decomposes into a price-action observation
(verifiable, §2), a market-microstructure observation (plausible, unverified
at minute level), and an institutional-flow explanation (unsupported, and
contradicted at day level by participant OI).

This spec turns the middle piece into a falsifiable research hypothesis:

> **When an index falls into a pre-defined higher-timeframe demand zone and
> near-the-money call premiums show strength that cannot be explained by
> delta and implied-volatility changes, the probability and magnitude of a
> subsequent intraday reversal are higher than at matched zone touches
> without that residual strength.**

The italicised clause is the whole research problem. Raw "premium up, index
down" is mostly IV expansion (§2.3) and is not, by itself, information. The
hypothesis only becomes interesting if a residual survives after IV is
accounted for — and the most likely outcome, stated in advance, is that it
does not. That outcome is a success of this spec, not a failure: it closes
the question for the cost of a data pull and an event study.

## 2. The motivating event, as verified

Verified 2026-12-11 from 1-minute BANKNIFTY spot
(`technovusin/banknifty-historical-data`), NSE F&O Bhavcopy for 5 Aug 2024,
and NSE participant-wise OI for 2/5/6 Aug 2024. Full tables are in the
verification note accompanying this spec's drafting; the load-bearing facts:

### 2.1 Price action — supported

- 5 Aug 2024 low **49,719.10 at 11:24 IST**, after a fall from 49,881.35
  (11:20 close) through 49,739.45 (11:23 close).
- The 11:15–11:29 15-minute candle (O 49,922.60, H 49,990.65, L 49,719.10,
  C 49,930.85) is a 211.75-point lower-wick rejection; the next 15-minute
  candle did not retest the low.
- 49,719 was identifiable *ex ante*: the 50% Fibonacci retracement of the
  4 Jun → 4 Jul swing, inside the 10–14 Jun consolidation base (daily lows
  49,530–49,800). Price had not traded below 50,438 since 18 Jun.
- Retest: 6 Aug low 49,659.05 (60 points *below* the 5 Aug low — the zone
  held, the exact price did not); 9 Aug high 50,707.75. Low-to-high:
  1,048.70 points.
- Intraday geometry: entry at the 11:25 close (49,809.15), stop below
  49,719.10 → 90.1 points risk; max favourable excursion to the post-11:24
  high (50,221.25, 14:46) +412.1 (4.6R); close-to-close +282.9. Entry at
  11:26 close → 1.85R MFE. A stop below 49,719 held overnight was hit
  6 Aug 14:16. **One favourable sample. No expectancy can be read from it.**

### 2.2 The option contract — narrowed, not proven

Weekly expiry in play: **7 Aug 2024**. Bhavcopy daily ranges, 5 Aug:

| Strike CE | Low | Close | OI change (qty) |
|---|---|---|---|
| 49,900 | 422.05 | 504.10 | +223,800 |
| 50,000 | **366.85** | 441.20 | +1,169,880 |
| 50,100 | **317.10** | 384.10 | +587,385 |
| 50,200 | 272.10 | 330.20 | +514,275 |

If the video's ~₹343–360 premium is accurate, the 50,000CE is excluded (its
day low was ₹366.85). Black-Scholes reconstruction at 11:23 (spot 49,739.45,
2.17 days to expiry) puts the 50,100CE at ₹340–355 under IV 32–33%; EOD IVs
implied by Bhavcopy closes were 25.2–26.0% across 50,000–50,200CE. The
₹343–360 figure itself is **unverified** (it comes from a prior chat
summary, not from a transcript or chart in hand). Minute-level LTP/IV/OI for
the 7 Aug 2024 weekly was not obtainable from free public sources checked
2026-12-11 (Tradetron replay holds the date behind a free account;
TradingView no longer serves the expired contract; the public Hugging Face
intraday sets cover BANKNIFTY monthlies only, or start Oct 2024).

### 2.3 IV explains the observation without any operator

For a premium to rise ₹343 → ₹360 while spot falls 49,881 → 49,739 requires
an IV rise of ≈5.3 vol points (vega ≈ ₹15/vol-point, delta ≈0.47). Over the
final 20-point dip, ~2 vol points suffice. India VIX rose 61.7% intraday to
23.15 in late morning on 5 Aug and closed at 20.37. IV expansion of the
required size is the mundane explanation. **Any divergence signal that does
not subtract the IV term is mostly a volatility-spike detector.**

### 2.4 Positioning contradicts the accumulation story (day level)

Participant index-option OI change, 2 → 5 Aug 2024 (contracts, all indices):

| Participant | Call long | Call short | Put long | Put short | Fut net |
|---|---|---|---|---|---|
| Client | **+2,049,501** | +1,436,438 | +195,665 | −86,207 | +26,389 |
| FII | +197,157 | **+356,231** | +137,041 | +241,160 | **−34,924** |
| Pro | +150,655 | **+604,644** | −190,978 | +11,074 | +9,068 |
| DII | 0 | 0 | +24,299 | 0 | −533 |

New call longs came overwhelmingly from retail; Pros and FIIs added more
call shorts than longs; FII index-futures net short rose; BANKNIFTY futures
OI rose ~14% on a down day (short build-up). Institutional support that day
was DII cash buying (₹9,156 cr vs FII cash selling ₹10,074 cr). Caveat,
recorded honestly: participant OI is end-of-day and aggregates all indices.
It cannot see an 11:23 flow. It does shift the burden of proof: "institutions
were accumulating calls" is not the default explanation.

### 2.5 Contamination warning

5 Aug 2024 is the motivating example. It is therefore **excluded from all
confirmatory statistics** in this design (§7). It may be used to sanity-check
plumbing (does the pipeline reproduce §2.1–2.2?), never as evidence.

## 3. Hypotheses

All parameters below are *reasoned*, per §8.4 step 1, not optimised. Each
hypothesis has a stated null and a stated kill condition.

- **H1 (raw divergence).** At demand-zone touches, minutes where the ATM call
  premium rises while spot falls are followed by larger 30/60-minute forward
  spot returns than matched zone-touch minutes without that pattern.
  *Expected result: true but vacuous* — it mostly re-detects IV spikes and
  the mechanical fact that spot had just fallen. H1 is a plumbing check,
  not a finding.
- **H2 (residual divergence) — the real test.** Define, per minute,
  `resid_t = Δpremium_t − delta_t·ΔF_t − vega_t·ΔIV_t − theta_t·Δt`
  (Black-76 on the futures price F, point-in-time Greeks, §5.2). At zone
  touches, cumulative residual over a 3-minute window in the top pre-registered
  band predicts higher forward returns / reversal probability than matched
  controls, *after* controlling for ΔIV, spot drawdown depth, and time of day.
  *Null:* residual carries no incremental information once IV and drawdown
  are controlled. *Kill:* H2 fails its §7 gate on the development set —
  stop, write the memo, do not proceed to a trading backtest.
- **H3 (zone interaction).** The H2 effect, if any, is larger at zone touches
  than at equally deep intraday declines away from zones. *Kill:* effect is
  uniform — then the zone construct adds nothing and the video's framing is
  wrong even if H2 survives.
- **H4 (tradability).** A mechanical rule (§6) built only on H2/H3 survivors
  has positive expectancy after full F&O costs and slippage, out-of-sample,
  under §8.1-style gates adapted in §7.3. *Kill:* any gate fails on the
  single holdout look. Per §8.3: no adjust-and-retry.

Out of scope as hypotheses: "operators trap retail" (unfalsifiable with
public data — no order-flow attribution exists at this granularity), and any
claim about *who* is trading. This research measures prices, IV, volume and
OI. It cannot identify intent, and its outputs must not be described as
doing so.

## 4. Event and zone definitions (point-in-time)

The zone construct is where look-ahead usually enters. Rules:

1. **Zones are built only from confirmed past structure.** A demand zone is a
   cluster of daily swing lows from the prior 60 sessions, where a swing low
   is confirmed only after 3 subsequent sessions (the confirmation lag is
   part of the definition — an unconfirmed swing does not exist yet).
   Lows within 0.3% of each other cluster into one zone [low, high]; zone
   width capped at 0.5% of price. Zones older than 60 sessions expire.
   *Reasoning:* 60 sessions ≈ one quarter — the June base was ~7 weeks old
   on 5 Aug; 0.3% ≈ 150 Bank Nifty points, about one 15-minute range on a
   volatile day. These are starting values for ±20% robustness checks, not
   tuned constants.
2. **Touch event:** intraday 1-minute low enters [zone_low − 0.1%, zone_high]
   after a decline of ≥0.8% from the session high, first touch per zone per
   day only (episodes, not minutes — §8.3 clustering). The 0.8% decline
   filter exists so that drift into a zone on a quiet day is not counted as
   the same phenomenon as a capitulation into it.
3. **Controls:** zone touches *without* the divergence signal, matched on
   drawdown depth (±0.2%), time-of-day bucket (±30 min), expiry distance
   (same DTE bucket), and VIX regime (same tercile). Matching variables are
   pre-registered here; if a control pool is too thin, the event is dropped,
   not re-matched with looser tolerances after seeing outcomes.
4. **Non-zone declines (for H3):** intraday declines ≥0.8% from session high
   whose low is ≥0.5% away from every live zone.

No Fibonacci levels, no hand-drawn support, no presenter zones. If the
mechanical zone definition cannot reproduce a zone near 49,650–49,800 for
5 Aug 2024 from data available on 2 Aug 2024, that is reported as a finding
about the construct, not fixed by hand.

**Phase 1 finding (2026-12-11): it cannot.** The swing-low construct's
live zones on 5 Aug 2024 were 50,438 / 51,749 / 51,997 (plus May lows);
the June base lows (49,530–49,799, 10–14 Jun) are higher lows after the
4 Jun crash low, not fractal swing lows, and 5 Aug registers no swing
touch. A second mechanical construct was therefore implemented as a
variant — **base zones**: maximal sets of ≥4 daily lows within a 0.5%
band over the prior 60 sessions, overlapping sets merged, known from the
session after the 4th qualifying low. It reproduces a June base zone
[49,530.45, 49,900.20] and a touch at 11:18 IST on 5 Aug (low 49,898.80,
decline 1.67%). Neither construct reproduces the presenter's Fibonacci
anchor; the base construct reproduces the consolidation the presenter
pointed at. **Decision required before Phase 2:** primary construct
(swing, base, or both as separate pre-registered variants — each
construct evaluated counts in the §7.4 trial registry). Event counts for
both are in the Phase 1 report; no forward returns were examined in
making this comparison.

## 5. Signal construction

### 5.1 Instruments and universe

- **Primary: NIFTY weekly options.** BANKNIFTY weeklies were discontinued
  after 13 Nov 2024; a BANKNIFTY-only result would be a museum piece.
  NIFTY weeklies continue, with the deepest liquidity.
- **Secondary (transfer test): BANKNIFTY monthlies** on public data
  (§8 amendment — BANKNIFTY *weekly* 1-minute data is not publicly
  available; the weekly transfer test runs only if a paid/API source is
  later approved). A signal that works only in the discontinued weekly
  contract has no deployment path and is recorded as such.
- Strikes: ATM ± 2 strikes (100-point BANKNIFTY / 50-point NIFTY spacing as
  applicable per era), nearest weekly expiry with ≥1 day to expiry at signal
  time (0-DTE excluded from the primary test — expiry-day gamma and pinning
  are a different phenomenon; a 0-DTE variant may be logged as a separate
  trial, §7.4).
- Underlying for Greeks: Black-76 on the **put-call-parity implied
  forward**, computed per minute from the ATM call/put pair
  (`F = K + e^{rT}(C − P)`, median across the three strikes nearest ATM
  where both legs traded that minute). Public 1-minute futures data does
  not exist (§8), and the parity forward is arguably cleaner than a
  futures print anyway: it is the forward the option market itself is
  pricing. Basis on 5 Aug 2024 was ~123 points; using raw spot misprices
  delta by enough to manufacture fake "residuals" near the money. Minutes
  where no ATM pair traded are ineligible (§5.3). Sanity bound: implied
  forward must sit within ±1% of spot or the minute is dropped and counted.

### 5.2 Greeks and IV, point-in-time

- IV per strike per minute by inverting Black-76 on the minute's traded
  price (volume > 0 required; stale prints excluded, §5.3). Where bid/ask
  snapshots exist in the source, invert on mid and carry the spread as a
  data-quality field.
- Delta/vega/theta from the same inversion (no vendor Greeks — they are
  model outputs, and the model must be ours to audit).
- IV change ΔIV_t is the ATM strike's IV change (ATM defined on futures,
  re-struck only at 15-minute boundaries to avoid strike-switching noise
  contaminating ΔIV).
- Unit tests before any research run: put-call parity within tolerance on
  real minutes; IV inversion round-trip; Greeks vs finite differences;
  reproduction of §2.2's EOD IVs (25.2–26.0%) from Bhavcopy closes.

### 5.3 Stale-print and liquidity rules

A minute is signal-eligible only if the option traded that minute
(volume > 0) and the previous eligible minute is ≤2 minutes old. Premium
"rises" printed by a single lot after a gap are exactly the artefact class
this research must not chase. Events whose signal window contains >1
ineligible minute are dropped and counted.

### 5.4 Signal variable

`resid3_t` = sum of `resid` over minutes t−2..t for the ATM call, and
separately for the strike nearest +100 (BANKNIFTY) / +50 (NIFTY) above ATM
(the 50,100CE analogue). Signal bands pre-registered from the *development*
set's distribution before any forward-return look: top decile = signal,
bottom half = control-eligible. Bands are then frozen for holdout.

## 6. Trading rule (only if H2/H3 survive)

Specified now so it cannot be reverse-engineered from results later:

- **Entry:** first minute after signal confirmation (signal uses data through
  minute t close; entry at t+1 open — the §10.5 next-open convention).
  Instrument, primary: index future (isolates the directional claim from IV
  exit risk). Secondary: the signal strike's call.
- **Stop:** zone_low − 0.1% (futures points converted for options via delta
  at entry; option stop also capped at −40% of premium).
- **Target/exit:** 1.5R, or 60 minutes, or 15:15 IST, whichever first.
  One position per episode; no re-entry same day.
- **Costs:** F&O card added to `config/costs.yaml` in Phase 0, verified
  against zerodha.com/charges on 2026-12-11 (futures STT 0.05% sell;
  options STT 0.15% sell on premium; NSE txn 0.00183% futures / 0.03553%
  options premium; brokerage 0.03%/₹20 futures, flat ₹20 options; SEBI
  ₹10/crore; stamp 0.002%/0.003% buy; GST 18%). STT rose over the research
  window (futures 0.0125% → 0.02% on 1 Oct 2024 → 0.05% current; options
  0.0625% → 0.1% → 0.15%); Phase 3 applies era-correct STT with the
  current (highest) rates as the conservative sensitivity. Public data has
  no bid/ask (§8), so slippage is a pre-registered 1-tick/2-tick
  sensitivity pair, not half-spread. **Hard filter (§3):** gross expectancy
  must clear full modelled costs by a wide margin or the rule is dead on
  first measurement.

## 7. Validation protocol (§8 applied)

### 7.1 Splits

- **Development:** Jan 2021 – Dec 2023 (NIFTY + BANKNIFTY weeklies).
  Unlimited exploration, walk-forward inside it (§8.3).
- **Holdout:** Jan 2024 – Dec 2026, **excluding Aug 2024 entirely**
  (motivating-event contamination, §2.5). One look, for H4 only, after
  H2/H3 pass development gates. The project's equity holdout (§11m, already
  opened) is a different budget and is not touched.
- Event-count reality check, stated in advance: zone touches with ≥0.8%
  declines are not daily events. If development yields <100 signal events,
  statistical power is inadequate and the correct output is "unresolvable
  with available data", not looser definitions.

### 7.2 Event-study gates (H2/H3, development set)

- Forward 60-min return difference (signal − matched control) > 0 with
  cluster-robust (by day) t ≥ 2.5.
- Effect survives IV/drawdown/time controls in a pre-registered regression;
  the raw-divergence coefficient (H1) is reported beside it so the IV
  contribution is visible, not hidden.
- Sign-stable under ±20% perturbation of zone width, decline threshold, and
  residual window (3-min → 2/4-min).
- Remove the top 5 events: effect remains positive (§8.1 concentration rule).
- Present in ≥2 of {2021, 2022, 2023} individually (regime rule, §8.1).

### 7.3 Trading gates (H4, single holdout look)

Adapted from §8.1, unchanged in spirit:

- Net expectancy > 0 after full costs, profit factor ≥ 1.3.
- Daily-aggregated OOS Sharpe > 0.8; max drawdown < 20% of allocated
  research capital (allocation fixed in the Phase-3 plan, before the look).
- Positive in ≥65% of rolling 3-month windows with ≥5 trades.
- Top-5-trade removal still positive; ±20% parameter perturbation
  sign-stable.
- **If in-sample Sharpe > ~2.5, treat as a bug report** (§8.1). At 1-minute
  frequency with these costs, that number means look-ahead somewhere.

### 7.4 Trial accounting

Every configuration evaluated — including H1, the 0-DTE variant, each
strike choice, each window — is logged in a trial registry (extend
`backtest/registry.py` conventions; the registry enforces budgets, §11c).
Results are reported as "Sharpe X from N trials" with N attached (§8.2).
The holdout look is spent once; a fail kills H4 permanently. A *new*
hypothesis (different mechanism, not re-tuned parameters) may be proposed
afterwards as H-OPT-2 with its own budget — that is the §8.3-compliant path,
and it requires its own approval.

## 8. Data plan

**Decision (user, 2026-12-11): public-first.** No broker account, no paid
archive for Phases 0–2. Basis: the public-data audit of 2026-12-11.

**Primary source: Hugging Face `YuktK86/india-index-options-1m`**
(CC-BY-NC 4.0, educational; "verify against exchange data" — hence the
reconciliation gate below stays mandatory).

- 267 NIFTY weekly expiry files, 2021-05 → 2026-08 (52/year), 1-min OHLC +
  volume + OI per strike; matching 1-min NIFTY spot file (2021-05 →
  2026-07). Covers development and holdout with no spend.
- BANKNIFTY files are **monthly expiries only** (62 files). The BANKNIFTY
  weekly transfer test is therefore deferred (§5.1); the 5 Aug 2024 weekly
  minute claim remains publicly unverifiable.
- No bid/ask, no futures. Forward from put-call parity (§5.1); slippage
  modelled (§6).
- Audit reconciliation (NIFTY 8 Aug 2024 expiry, 5 Aug 2024, vs NSE
  Bhavcopy): daily open/high/low **exact on 165/165 contracts**; volume
  ratio exactly 25.0 (lot size — units differ, consistently); OI median
  ratio 1.004. Daily close differs from the official close (last 1-min
  close vs NSE's weighted close; median abs diff ₹1.35) — expected, and
  why Bhavcopy remains the EOD ground truth. Some 2023 files contain
  exact-duplicate rows (identical values; dedupe in curation, counted in
  the manifest).

**Rejected:** `rissin/nse-options-intraday` — sparse and mislabelled
coverage on audit (year files containing other years' expiries; zero rows
for 5 Aug 2024). **Optional, only if the BANKNIFTY weekly transfer test is
later approved:** DhanHQ expired-options API or a paid archive (any spend
user-approved). **Tradetron** remains relevant only to prove the video's
minute claim (§12.3), not as a research source.

**Reconciliation gate (Phase 0 exit) — PASSED 2026-12-11, with era
conditions.** 20 seeded, year-stratified sampled sessions (Aug 2024
excluded), per-contract daily aggregates vs NSE F&O Bhavcopy. The first
run's all-contracts gate failed 18/20; artifact analysis (Phase 0 report)
showed two documented causes, and the gate was revised to evaluate what
the research consumes, with the original metrics still reported:

- **≤2024 (trade-based bars):** liquid contracts (≥100 bhavcopy contracts)
  daily open/high/low exact on **100%** in all 15 sampled sessions;
  volume ratio = era lot size (inferred: 75 → 50 → 25) within 2% on
  ≥98% of liquid contracts (the public set overstates quantity by ~1 unit
  on single-contract prints — 51 vs 50 — hence the liquid filter); OI
  median ratio 1.002–1.015.
- **≥2025 (snapshot-based bars):** intrabar high/low degraded (liquid
  exact shares 0.45–0.92) and OI flickers to zero (67% of minutes on the
  sampled day) — **2025+ OI is unusable and intrabar extremes are not
  trade-true**. Closes and volumes reconcile (close median abs diff
  ≤₹0.20; volume ratio exact). Research use of 2025+ data is therefore
  restricted to close-based features; OI overlays run on ≤2024 only.
  This restriction is pre-registered here, before any Phase 1 result.

Full per-session numbers: `reports/options_divergence/reconciliation.json`;
narrative: `docs/research/2026-12-11-h-opt-1-phase0-report.md`.

**Storage:** raw public files are *re-pullable*, so git carries the
manifest, not the gigabytes: snapshots at
`reports/options_divergence/manifest.json` and
`reports/options_divergence/reconciliation.json` (per-file SHA-256, rows,
days, duplicates removed, pull date) — `reports/` is the repo's committed
home for data-quality snapshots; `data/` stays gitignored. Curated
parquet (deduped, per expiry) is regenerated by
`scripts/research/options_divergence/pull_public.py` into
`data/research/options_divergence/` and kept out of git. Research code under `scripts/research/` (hand-run, never
workflows). No changes to `jobs/`, `brokers/` (the order-submission
allow-list stays empty), or any production path.

## 9. Phases and kill gates

| Phase | Work | Exit / kill |
|---|---|---|
| 0. Data | Pull public NIFTY set (§8), curate + manifest, reconcile 20 sampled sessions vs Bhavcopy, add F&O cost card | **Done 2026-12-11: gate passed with era conditions (§8)** |
| 1. Features | Zone builder (point-in-time), Black-76 Greeks/IV, residual series; unit tests incl. §2.2 reproduction | **Done 2026-12-11: 23/23 tests; swing construct fails §4 check, base variant added — primary-construct decision pending (§4)** |
| 2. Event study | H1/H2/H3 on development set vs matched controls | **Done 2026-12-11: H2 coef −0.06 bps, t=−0.02 → hypothesis dead; memo written; holdout unspent** |
| 3. Tradability | §6 rule on development set, walk-forward; fix research-capital allocation | Gross expectancy doesn't clear costs widely (§3) → dead |
| 4. Holdout | One look, §7.3 gates | Fail → H4 dead permanently (§8.3) |
| 5. Decision memo | Results with trial count N, regime splits, failure modes; recommendation | Goes to arena decision — deployment, if ever, is a new spec |

Timebox: Phases 0–2 are the cheap falsification path and are the scope of
the initial approval this spec requests. Phase 3+ requires the Phase-2 memo
to exist and be read first.

## 10. Risks and known bias traps

- **Zone look-ahead:** swing confirmation lag (§4.1) is mandatory; a zone
  drawn with knowledge of the bounce is the presenter's method, not ours.
- **IV-inversion artefacts:** inverting stale or wide-spread prints creates
  residual noise correlated with illiquidity, which correlates with stress,
  which correlates with reversals. §5.3 exists for this; spread is carried
  as a covariate, not ignored.
- **Event clustering:** volatile weeks produce correlated touches. All
  inference clusters by day; episodes, not minutes, are the unit.
- **Expiry/regime drift:** BANKNIFTY weekly discontinuation (Nov 2024),
  lot-size changes (15 → 30 → 35 → 30 across 2023–2026), and expiry-weekday
  changes (Thu → Wed in Sep 2023) are handled by an explicit contract
  calendar, tested against Bhavcopy expiry lists — never assumed.
- **The motivating-event trap:** 5 Aug 2024 was a global crash day (Nikkei
  −12%, VIX +62%). Even a true residual effect measured mostly on crash
  days may be a crash-day effect. VIX-regime splits are pre-registered
  (§4.3, §7.2), and Aug 2024 is excluded from confirmation (§2.5).
- **Survivorship of the narrative:** the video shows two successes from one
  zone. The event study counts every zone touch, including the ones that
  sliced through. Base rates first, stories second.
- **Capacity/execution realism:** 1-minute closes are not fills. Entry at
  t+1 open with tick-model slippage (§6) is the minimum honesty; a result
  that needs close-price fills is reported as untradeable, not adjusted.

## 11. Non-goals

- No live or paper trading of this signal; no broker order code; the
  `brokers/` allow-list remains empty.
- No short-option structures (§2: fat left tail, out of scope).
- No changes to `momentum_v1`, its config hash, jobs, or the deployed
  paper system. No shared capital.
- No "operator/smart-money" attribution claims in any output. Flow language
  is limited to what participant OI actually shows, with its EOD/all-index
  caveat attached.
- No merging this signal into any demand/supply scoring system before H2
  survives Phase 2 — signals earn combination rights by independent
  predictive value, not by narrative fit.

## 12. Decisions

Resolved 2026-12-11:

1. **Scope exception: approved** for Phases 0–2, research-only, §9 timebox.
2. **Data source: public-first** (§8). Dhan/paid routes only if the
   BANKNIFTY weekly transfer test is later approved as its own decision.
3. **Primary underlying: NIFTY** (§5.1). BANKNIFTY monthly variant only on
   public data.
4. **Time budget:** Phases 0–2 as specced; Phase 3+ gated on the Phase-2
   memo.

Still open:

5. **Tradetron sign-in:** approve a free-account sign-in in the browser to
   extract the 5 Aug 2024 minute chain for the §2.2 plumbing check? (Not
   required for Phases 0–2; required to ever *prove* the video's minute
   claim.)

## 13. What success looks like

Most likely: H2 dies in Phase 2 — the residual is IV noise — and the
deliverable is a short memo saying the video's observation is real, its
explanation is wrong, and the residual carries no tradeable information.
That is a good outcome: a seductive narrative falsified for the price of a
data pull, with the trial count on record.

If H2 survives: a narrow, cost-aware, pre-registered intraday event effect
with known regimes and known failure modes, ready for a separate arena
decision. Either way, nothing in this spec authorises trading it.
