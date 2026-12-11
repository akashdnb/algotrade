"""Minute-data loading and point-in-time adjustment (spec §5 adjustment discipline).

The public pilot dataset ships back-adjusted prices: empirically (verified
against Bhavcopy opens, Dec 2026)

    P_raw(t) = (P_dataset(t) + D(t)) * F(t)

with multiplicative F(t) stepping at split/bonus/demerger ex-dates and an
additive dividend term D(t) (cumulative future dividends in dataset share
basis) stepping down at dividend ex-dates — despite the dataset's "not
dividend adjusted" label (GNFC: D = 46.5 → 16.5 → 0 exactly).
adjustments.csv cumulative factors proved incomplete (e.g. IRB 2.0 vs
applied 20), so F, D and ex-dates are derived directly from Bhavcopy-open /
dataset-open pairs (open-price convention makes the steps exact) and
cross-checked against the NSE corporate-action feed.

    Q_price(t)  = P_dataset(t) + D(t)   (split-adjusted, dividend-unadjusted;
                                         proportional to raw at every event
                                         date, so breakout/ATR/return
                                         computations equal raw-basis PIT)
    Q_volume(t) = V(t) / cumfactor(t)  if dataset volume is raw
                = V(t)                 if dataset volume is adjusted
    P_raw(t)    = Q_price(t) * F_total / cumfactor(t)
"""
from __future__ import annotations

from pathlib import Path

import polars as pl


def load_factor_totals(path: Path) -> pl.DataFrame:
    """adjustments.csv -> (symbol, factor_total)."""
    df = pl.read_csv(path)
    cols = {c.lower(): c for c in df.columns}
    return df.select(
        pl.col(cols["symbol"]).cast(pl.Utf8).str.strip_chars().alias("symbol"),
        pl.col(cols["factor"]).cast(pl.Float64).alias("factor_total"))


def exdates_from_actions(actions: pl.DataFrame, totals: pl.DataFrame,
                         isin_to_symbol: dict[str, str]) -> pl.DataFrame:
    """Split/bonus ex-dates from classified NSE corporate actions.

    actions: (symbol, isin, ex_date, price_factor) after core.actions.classify.
    Actions are mapped to dataset symbols by ISIN (the feed reports the
    current symbol, so ISIN is the rename-safe key), restricted to symbols
    the dataset actually adjusted (present in `totals`).
    """
    if actions.is_empty():
        return pl.DataFrame(schema={"symbol": pl.Utf8, "ex_date": pl.Date,
                                    "factor": pl.Float64})
    a = actions.filter(pl.col("price_factor").is_not_null()
                       & (pl.col("price_factor") != 1.0))
    a = a.with_columns(
        pl.col("isin").replace_strict(isin_to_symbol, default=None).alias("_ds"))
    a = a.with_columns(pl.coalesce(["_ds", "symbol"]).alias("symbol"))
    a = a.filter(pl.col("symbol").is_in(totals["symbol"].implode()))
    return (a.group_by(["symbol", "ex_date"])
            .agg(pl.col("price_factor").product().alias("factor"))
            .sort(["symbol", "ex_date"]))


def detect_discontinuities(bhav: pl.DataFrame) -> pl.DataFrame:
    """Sessions where raw close-to-close jumps beyond plausible band moves.

    sec_bhavdata_full PREV_CLOSE is the unadjusted prior close, so ex-dates
    show up in close(t)/close(t-1), not in prev_close. Returns
    (symbol, session, f2) with f2 <= 0.85 or >= 1.18.
    """
    b = bhav.sort(["symbol", "session"]).with_columns(
        (pl.col("close") / pl.col("close").shift(1).over("symbol")).alias("f2"))
    return b.filter((pl.col("f2") <= 0.85) | (pl.col("f2") >= 1.18)).select(
        ["symbol", "session", "f2"])


def reconcile_exdates(exdates: pl.DataFrame, totals: pl.DataFrame,
                      bhav: pl.DataFrame) -> pl.DataFrame:
    """Close residual factor gaps (demergers/rights the subject parser skips).

    Where the product of action factors misses the dataset total by >2%,
    assign the residual factor to the discontinuity session whose f2 is
    closest to 1/residual. Symbols with no plausible session stay
    mismatched and are flagged by validate_factors.
    """
    val = validate_factors(exdates, totals)
    bad = val.filter(~pl.col("matches"))
    if bad.is_empty():
        return exdates
    disc = detect_discontinuities(bhav)
    extra = []
    known = {(r["symbol"], r["ex_date"]) for r in exdates.iter_rows(named=True)}
    for r in bad.iter_rows(named=True):
        residual = r["factor_total"] / r["detected"]
        if residual <= 0:
            continue
        target = 1.0 / residual
        cands = disc.filter(pl.col("symbol") == r["symbol"]).with_columns(
            ((pl.col("f2") / target).log().abs()).alias("_d"))
        cands = cands.filter(pl.col("_d") < 0.35).sort("_d")
        for c in cands.iter_rows(named=True):
            if (r["symbol"], c["session"]) not in known:
                extra.append({"symbol": r["symbol"], "ex_date": c["session"],
                              "factor": residual})
                break
    if not extra:
        return exdates
    return pl.concat([exdates, pl.DataFrame(extra)]).sort(["symbol", "ex_date"])


def validate_factors(exdates: pl.DataFrame, totals: pl.DataFrame) -> pl.DataFrame:
    """Per-symbol: product of detected factors vs dataset cumulative factor."""
    prod = exdates.group_by("symbol").agg(pl.col("factor").product().alias("detected"))
    out = totals.join(prod, on="symbol", how="left").with_columns(
        pl.col("detected").fill_null(1.0))
    return out.with_columns(
        ((pl.col("detected") / pl.col("factor_total") - 1).abs() <= 0.02)
        .alias("matches"))


def derive_applied_factors(pairs: pl.DataFrame,
                           mult_dates: dict | None = None,
                           div_dates: dict | None = None,
                           ) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Applied adjustments from (Bhavcopy open, dataset open) pairs.

    The dataset's adjustment is empirically P_raw = (P_dataset + D(t)) * F(t):
    multiplicative F(t) stepping at split/bonus/demerger ex-dates, plus an
    additive dividend term D(t) (cumulative future dividends in dataset
    share basis) stepping down at dividend ex-dates — despite the dataset's
    "not dividend adjusted" label (GNFC: D = 46.5 -> 16.5 -> 0 exactly).

    Step dates come from the NSE corporate-action feed (mult_dates /
    div_dates: symbol -> ex-dates), augmented by >5% ratio steps the feed
    misses. Within each multiplicative segment, bo = a*o + b_k is fit
    robustly (a = F, b_k/a = D on dividend sub-segment k) by alternating
    trimmed medians; fitted F ratios across boundaries give the factors,
    so cumfactor telescopes exactly. Boundaries whose fitted factor is
    ~1 (feed action the dataset did not apply) produce no step.

    pairs: (symbol, session, bo, o). Returns
    (exdates[symbol, ex_date, factor], totals[symbol, factor_total],
     divsteps[symbol, start_date, d_level]).
    """
    import statistics

    def trimmed_level(seg: list[float]) -> float:
        med = statistics.median(seg)
        tight = [r for r in seg if abs(r / med - 1) < 0.002] if med else seg
        return statistics.median(tight) if tight else med

    def ratio_steps(vals: list[float]) -> list[int]:
        steps, i = [], 10
        while i < len(vals) - 5:
            before = statistics.median(vals[i - 10:i])
            after = statistics.median(vals[i:i + 10])
            if abs(after / before - 1) > 0.05 and abs(vals[i] / after - 1) < 0.03:
                steps.append(i)
                i += 15
            else:
                i += 1
        return steps

    mult_dates = mult_dates or {}
    div_dates = div_dates or {}
    ex_rows, tot_rows, div_rows = [], [], []
    for (sym,), g in pairs.sort(["symbol", "session"]).group_by(
            ["symbol"], maintain_order=True):
        ss = g["session"].to_list()
        bo = g["bo"].to_list()
        o = g["o"].to_list()
        n = len(ss)
        if not n:
            continue
        idx = {d: i for i, d in enumerate(ss)}
        ratio = [b / x if x else 1.0 for b, x in zip(bo, o)]
        m_idx = sorted({idx[d] for d in mult_dates.get(sym, []) if d in idx}
                       | set(ratio_steps(ratio)))
        d_idx = sorted({idx[d] for d in div_dates.get(sym, []) if d in idx})
        mbounds = [0] + [i for i in m_idx if 0 < i < n] + [n]
        bounds = sorted(set(mbounds) | {i for i in d_idx if 0 < i < n})
        seg_of = [sum(1 for b in mbounds[1:-1] if b <= bounds[k])
                  for k in range(len(bounds) - 1)]
        n_mseg = len(mbounds) - 1
        # Fit bo = a*o + b_k per multiplicative segment by golden-section
        # search on the median absolute residual (b_k profiled out as the
        # per-sub-segment median). Alternating medians stick in local
        # optima when D is large; the residual surface in `a` is sharp and
        # unimodal, so direct search is exact.
        def fit_a(m: int) -> float:
            subs = [k for k in range(len(bounds) - 1) if seg_of[k] == m]

            def resid(a: float) -> float:
                rs = []
                for k in subs:
                    seg = [bo[t] - a * o[t]
                           for t in range(bounds[k], bounds[k + 1])]
                    b = statistics.median(seg)
                    rs.extend(abs(x - b) for x in seg)
                return statistics.median(rs)

            a0 = trimmed_level(ratio[mbounds[m]:mbounds[m + 1]])
            lo, hi = a0 * 0.5, a0 * 2.0
            gr = (5 ** 0.5 - 1) / 2
            c, d = hi - gr * (hi - lo), lo + gr * (hi - lo)
            for _ in range(60):
                if resid(c) < resid(d):
                    hi, d = d, c
                    c = hi - gr * (hi - lo)
                else:
                    lo, c = c, d
                    d = lo + gr * (hi - lo)
            return (lo + hi) / 2

        a_vals = [fit_a(m) for m in range(n_mseg)]
        b_vals = [0.0] * (len(bounds) - 1)
        for k in range(len(bounds) - 1):
            a = a_vals[seg_of[k]]
            b_vals[k] = statistics.median(
                [bo[t] - a * o[t] for t in range(bounds[k], bounds[k + 1])])
        # Snap fitted F levels to exact rationals when within 0.1%
        # (split/bonus factors are exact rationals; f32 source prices limit
        # fitted precision to ~1e-4, which breaks tick-exact reconstruction
        # for high-priced names). Demerger factors stay fitted.
        def snap(a: float) -> float:
            best, best_err = a, 0.001
            for q in range(1, 21):
                p = round(a * q)
                if p >= 1 and abs(p / q / a - 1) < best_err:
                    best, best_err = p / q, abs(p / q / a - 1)
            return best

        a_vals = [snap(a) for a in a_vals]
        kept_m, kept_a = [], [a_vals[0]]
        for m in range(1, n_mseg):
            if abs(a_vals[m] / kept_a[-1] - 1) > 0.02:
                kept_m.append(mbounds[m])
                kept_a.append(a_vals[m])
            else:
                a_vals[m] = kept_a[-1]
        for k, s in enumerate(kept_m, start=1):
            ex_rows.append({"symbol": sym, "ex_date": ss[s],
                            "factor": kept_a[k - 1] / kept_a[k]})
        tot_rows.append({"symbol": sym, "factor_total": float(kept_a[0])})
        for k in range(len(bounds) - 1):
            div_rows.append({"symbol": sym, "start_date": ss[bounds[k]],
                             "d_level": float(b_vals[k] / a_vals[seg_of[k]])})
    exdates = pl.DataFrame(ex_rows, schema={"symbol": pl.Utf8,
                                            "ex_date": pl.Date,
                                            "factor": pl.Float64})
    totals = pl.DataFrame(tot_rows, schema={"symbol": pl.Utf8,
                                            "factor_total": pl.Float64})
    divsteps = pl.DataFrame(div_rows, schema={"symbol": pl.Utf8,
                                              "start_date": pl.Date,
                                              "d_level": pl.Float64})
    return exdates.sort(["symbol", "ex_date"]), totals, divsteps.sort(
        ["symbol", "start_date"])


def cumfactors(exdates: pl.DataFrame, totals: pl.DataFrame) -> pl.DataFrame:
    if exdates.is_empty():
        return pl.DataFrame(schema={"symbol": pl.Utf8, "ex_date": pl.Date,
                                    "cumfactor": pl.Float64, "total": pl.Float64})
    cf = (exdates.with_columns(
        pl.col("factor").cum_prod().over("symbol").alias("cumfactor"))
        .join(totals, on="symbol", how="left")
        .with_columns(pl.col("factor_total").alias("total")))
    return cf.select(["symbol", "ex_date", "cumfactor", "total"])


def apply_pit_adjustment(minutes: pl.DataFrame, exdates: pl.DataFrame,
                         totals: pl.DataFrame,
                         vol_adjusted: frozenset = frozenset(),
                         divsteps: pl.DataFrame | None = None) -> pl.DataFrame:
    """Add q_* PIT series + ex-date flags. minutes: (symbol, ts, ohlc, volume).

    q_price = P_dataset + D(t): the dataset's additive dividend adjustment
    is undone, leaving split/bonus-adjusted, dividend-unadjusted prices —
    proportional to raw prices at every event date, so breakout/ATR/return
    computations equal raw-basis PIT computations. q_volume divides raw
    dataset volume by cumfactor; symbols in `vol_adjusted` ship adjusted
    volume and pass through.
    """
    cf = cumfactors(exdates, totals)
    df = minutes.sort(["symbol", "ts"]).with_columns(
        pl.col("ts").dt.date().alias("session"))
    df = df.join(totals, on="symbol", how="left").with_columns(
        pl.col("factor_total").fill_null(1.0).alias("adj_total"))
    if not cf.is_empty():
        df = df.join_asof(
            cf.select(["symbol", "ex_date", "cumfactor"]),
            left_on="session", right_on="ex_date", by="symbol", strategy="backward")
    else:
        df = df.with_columns(pl.lit(1.0).alias("cumfactor"))
    df = df.with_columns(pl.col("cumfactor").fill_null(1.0))
    if divsteps is not None and not divsteps.is_empty():
        df = df.join_asof(
            divsteps.select(["symbol", "start_date", "d_level"]),
            left_on="session", right_on="start_date", by="symbol",
            strategy="backward")
    else:
        df = df.with_columns(pl.lit(0.0).alias("d_level"))
    df = df.with_columns(pl.col("d_level").fill_null(0.0).alias("div_adj"))
    ex_frames = []
    if not exdates.is_empty():
        ex_frames.append(exdates.select(["symbol", "ex_date"]))
    if divsteps is not None and not divsteps.is_empty():
        ex_frames.append(divsteps.select(
            ["symbol", pl.col("start_date").alias("ex_date")]))
    if ex_frames:
        ex = pl.concat(ex_frames).unique().with_columns(
            pl.lit(True).alias("is_exdate"))
        df = df.join(ex, left_on=["symbol", "session"],
                     right_on=["symbol", "ex_date"], how="left")
    else:
        df = df.with_columns(pl.lit(False).alias("is_exdate"))
    df = df.with_columns(pl.col("is_exdate").fill_null(False))
    d = pl.col("div_adj")
    return df.with_columns(
        (pl.col("open") + d).alias("q_open"),
        (pl.col("high") + d).alias("q_high"),
        (pl.col("low") + d).alias("q_low"),
        (pl.col("close") + d).alias("q_close"),
        pl.when(pl.col("symbol").is_in(list(vol_adjusted)))
        .then(pl.col("volume").cast(pl.Float64))
        .otherwise(pl.col("volume").cast(pl.Float64) / pl.col("cumfactor"))
        .alias("q_volume"))


def reconstruct_raw(minutes: pl.DataFrame) -> pl.DataFrame:
    """Undo back-adjustment for Bhavcopy reconciliation.

    P_raw(t) = (P_dataset(t) + D(t)) * F_total / cumfactor(t); needs
    adj_total, cumfactor and div_adj from apply_pit_adjustment.
    """
    f = pl.col("adj_total") / pl.col("cumfactor")
    d = pl.col("div_adj")
    return minutes.with_columns(
        ((pl.col("open") + d) * f).alias("raw_open"),
        ((pl.col("high") + d) * f).alias("raw_high"),
        ((pl.col("low") + d) * f).alias("raw_low"),
        ((pl.col("close") + d) * f).alias("raw_close"))
