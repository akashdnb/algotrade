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
                           div_amounts: dict | None = None,
                           ) -> tuple[pl.DataFrame, pl.DataFrame, pl.DataFrame]:
    """Applied adjustments from (Bhavcopy open, dataset open) pairs — v2.

    Repair of the v1 derivation after the amended population gate failed
    criterion (a) (98.66% vs >=99%, 2026-12-12). Root causes found in v1,
    each fixed here by a general rule (no per-symbol patches):

    1. Rights-issue factors (0.9-4.2%) were missed: feed step dates excluded
       rights (classify gives them no price_factor) and the ratio-step
       detector required >5%. v2 takes rights ex-dates as multiplicative
       boundaries (caller includes them in mult_dates) and detects residual
       level shifts down to ~20 bps from the data itself.
    2. v1 forced the additive-dividend model bo = a*o + b_k with a shared
       per multiplicative segment. The dataset's dividend adjustment is
       additive for some symbols (GNFC: D = 46.5 -> 16.5 -> 0 exactly) and
       multiplicative for others (GODFRYPHLP/SOBHA/TATACONSUM: bo/o ratio
       constant across dividend eras). v2 fits bo = A_k*o + B_k freely per
       dividend sub-segment, which nests both models, and anchors the
       multiplicative level a_mseg per segment by model selection
       (additive: A_k constant; multiplicative: B_k = 0, A_k = a*g_k with
       g_k from feed dividend amounts; free: last-sub-segment anchor).
    3. v1 dropped boundaries whose fitted factor was within 2% of 1 and
       snapped levels to rationals within 0.1% — the snap alone could
       inject up to 10 bps of systematic error, the whole gate budget.
       v2 keeps boundaries by a significance test on A ratios and snaps
       factors only within fit uncertainty.
    4. Misdated boundaries (dataset applies an adjustment days after the
       feed ex-date, e.g. PCJEWELLER split) contaminated segment medians.
       v2 refines each boundary +-7 sessions by residual improvement and
       adds data-detected boundaries (e.g. EMAMILTD's bounded May-Jun 2023
       offset window) until no sustained >20 bps residual shift remains.

    pairs: (symbol, session, bo, o) with identity-resolved Bhavcopy opens.
    Returns (exdates[symbol, ex_date, factor], totals[symbol, factor_total],
             substeps[symbol, start_date, g_level, d_level]) where the PIT
    price is q(t) = g_level * P_dataset(t) + d_level (proportional to raw
    within each multiplicative segment) and raw reconstruction is
    P_raw(t) = q(t) * a_mseg(t), a_mseg from totals/cumfactor.
    """
    import math
    import statistics

    def med(xs):
        return statistics.median(xs) if xs else 0.0

    def fit_ab(bo_s: list[float], o_s: list[float]):
        """Robust bo = A*o + B. Returns (A, B, se_A_rel, resid_bps list)."""
        n = len(bo_s)
        if n == 0:
            return 1.0, 0.0, 1.0, []
        if n < 8:
            a = med([b / x for b, x in zip(bo_s, o_s) if x])
            return a, 0.0, 0.05, [ (b - a * x) / b * 1e4 for b, x in zip(bo_s, o_s)]
        # Theil-Sen slope on pair subsample
        mo = med(o_s)
        slopes = []
        step = max(1, n // 60)
        for i in range(0, n, step):
            for j in range(i + step, n, step):
                do = o_s[j] - o_s[i]
                if abs(do) > 0.02 * mo:
                    slopes.append((bo_s[j] - bo_s[i]) / do)
        a0 = med(slopes) if slopes else med([b / x for b, x in zip(bo_s, o_s) if x])
        if not a0 or a0 <= 0:
            a0 = med([b / x for b, x in zip(bo_s, o_s) if x]) or 1.0

        def resid_med(a: float) -> float:
            b = med([bo_s[t] - a * o_s[t] for t in range(n)])
            return med([abs(bo_s[t] - a * o_s[t] - b) for t in range(n)])

        # narrow price range => A/B tradeoff ill-determined; constrain A
        # near the median ratio so B absorbs the level (general guard for
        # short sub-segments, e.g. bounded dataset offset windows)
        o_sorted = sorted(o_s)
        p10 = o_sorted[len(o_sorted) // 10]
        p90 = o_sorted[min(len(o_sorted) - 1, 9 * len(o_sorted) // 10)]
        a_ratio = med([b / x for b, x in zip(bo_s, o_s) if x]) or a0
        if len(o_s) < 40 or (mo and (p90 - p10) / mo < 0.06):
            lo, hi = a_ratio * 0.985, a_ratio * 1.015
        else:
            lo, hi = a0 * 0.9, a0 * 1.1
        gr = (5 ** 0.5 - 1) / 2
        c, d = hi - gr * (hi - lo), lo + gr * (hi - lo)
        for _ in range(30):
            if resid_med(c) < resid_med(d):
                hi, d = d, c
                c = hi - gr * (hi - lo)
            else:
                lo, c = c, d
                d = lo + gr * (hi - lo)
        a = (lo + hi) / 2
        b = med([bo_s[t] - a * o_s[t] for t in range(n)])
        resid = [(bo_s[t] - a * o_s[t] - b) / bo_s[t] * 1e4 for t in range(n)]
        mad = med([abs(r - med(resid)) for r in resid])
        sd_o = statistics.pstdev(o_s) if n > 1 else mo
        se = (1.4826 * mad / 1e4) / (math.sqrt(n) * (sd_o / mo)) if sd_o > 0 else 0.05
        return a, b, max(se, 1e-5), resid

    mult_dates = mult_dates or {}
    div_dates = div_dates or {}
    div_amounts = div_amounts or {}
    ex_rows, tot_rows, sub_rows = [], [], []
    pairs = pairs.filter((pl.col("bo") > 0) & (pl.col("o") > 0))
    _sym_i = 0
    for (sym,), g in pairs.sort(["symbol", "session"]).group_by(
            ["symbol"], maintain_order=True):
        _sym_i += 1
        if _sym_i % 100 == 0:
            print(f"derive_applied_factors: {_sym_i} symbols", flush=True)
        ss = g["session"].to_list()
        bo = [float(x) for x in g["bo"].to_list()]
        o = [float(x) for x in g["o"].to_list()]
        n = len(ss)
        if not n:
            continue
        idx = {d: i for i, d in enumerate(ss)}
        bounds = sorted({0, n}
                        | {idx[d] for d in mult_dates.get(sym, []) if d in idx and 0 < idx[d] < n}
                        | {idx[d] for d in div_dates.get(sym, []) if d in idx and 0 < idx[d] < n})

        _fit_cache: dict = {}

        def fit_all(bnds):
            fits, resid = [], [0.0] * n
            for k in range(len(bnds) - 1):
                key = (bnds[k], bnds[k + 1])
                if key not in _fit_cache:
                    _fit_cache[key] = fit_ab(bo[bnds[k]:bnds[k + 1]],
                                             o[bnds[k]:bnds[k + 1]])
                a, b, se, r = _fit_cache[key]
                fits.append((a, b, se))
                for t, rv in enumerate(r):
                    resid[bnds[k] + t] = rv
            return fits, resid

        def cost(bnds, fits, resid):
            return med([abs(x) for x in resid])

        fits, resid = fit_all(bounds)
        for _it in range(6):
            changed = False
            # boundary refinement +-7 sessions (first 3 passes only)
            if 3 <= _it < 5:
                pass
            else:
                for bi in range(1, len(bounds) - 1):
                    b0 = bounds[bi]
                    best_b, best_c = b0, None
                    for cand in range(max(bounds[bi - 1] + 10, b0 - 7),
                                      min(bounds[bi + 1] - 10, b0 + 7) + 1):
                        if cand == b0:
                            continue
                        trial = bounds[:bi] + [cand] + bounds[bi + 1:]
                        tf, tr = fit_all(trial)
                        seg = tr[bounds[bi - 1]:bounds[bi + 1]]
                        c = med([abs(x) for x in seg])
                        if best_c is None or c < best_c:
                            best_b, best_c = cand, c
                    base_seg = med([abs(x) for x in resid[bounds[bi - 1]:bounds[bi + 1]]])
                    if best_b != b0 and best_c is not None and best_c < 0.92 * base_seg:
                        bounds[bi] = best_b
                        fits, resid = fit_all(bounds)
                        changed = True
            # residual step detection
            best = None
            for k in range(len(bounds) - 1):
                s0, s1 = bounds[k], bounds[k + 1]
                if s1 - s0 < 36:
                    continue
                w = 12
                for s in range(s0 + w, s1 - w):
                    shift = med(resid[s:s + w]) - med(resid[s - w:s])
                    if abs(shift) > 18:
                        if best is None or abs(shift) > best[1]:
                            best = (s, abs(shift))
            if best is not None:
                bounds = sorted(bounds + [best[0]])
                fits, resid = fit_all(bounds)
                changed = True
            if not changed:
                break
        # merge indistinguishable adjacent sub-segments
        merged = True
        while merged and len(bounds) > 2:
            merged = False
            for k in range(len(bounds) - 2):
                a1, b1, se1 = fits[k]
                a2, b2, se2 = fits[k + 1]
                se_r = math.sqrt(se1 ** 2 + se2 ** 2)
                mb = med(bo[bounds[k]:bounds[k + 2]])
                if (abs(a2 / a1 - 1) < max(0.0015, 2 * se_r)
                        and abs(b2 - b1) / mb < 0.0008):
                    bounds = bounds[:k + 1] + bounds[k + 2:]
                    fits, resid = fit_all(bounds)
                    merged = True
                    break
        # classify multiplicative boundaries: a split/bonus/rights step
        # scales both A and B (B = a*D, D unchanged across the boundary);
        # a dividend step leaves A unchanged (additive) or moves A by the
        # dividend factor with B ~ 0 (multiplicative). Feed adjacency is
        # the primary signal; the B/A constancy test covers steps the
        # feed misses.
        feed_mult_idx = {idx[d] for d in mult_dates.get(sym, []) if d in idx}
        feed_div_idx = {idx[d] for d in div_dates.get(sym, []) if d in idx}

        def _near(s: set, b: int) -> bool:
            return any(abs(b - x) <= 3 for x in s)

        mult_at = []
        for k in range(len(bounds) - 2):
            a1, b1, se1 = fits[k]
            a2, b2, se2 = fits[k + 1]
            se_r = math.sqrt(se1 ** 2 + se2 ** 2)
            bnd = bounds[k + 1]
            a_test = abs(a2 / a1 - 1) > max(0.0025, 3 * se_r)
            mb = med(bo[bounds[k]:bounds[k + 2]])
            ba_const = abs(b2 / a2 - b1 / a1) * a1 / mb < 0.0015
            if _near(feed_mult_idx, bnd) and a_test:
                mult_at.append(k + 1)
            elif a_test and ba_const and not _near(feed_div_idx, bnd):
                mult_at.append(k + 1)
        seg_starts = [0] + mult_at + [len(bounds) - 1]
        # feed multiplicative dividend factors g_k per sub-segment
        divs = sorted(div_amounts.get(sym, []))
        g_feed = []
        for k in range(len(bounds) - 1):
            start_d = ss[bounds[k]]
            gf = 1.0
            for ex_d, amt in divs:
                if ex_d > start_d and amt:
                    j = idx.get(ex_d)
                    pc = bo[j - 1] if j and j > 0 else None
                    if pc and pc > amt:
                        gf *= max(0.8, 1.0 - amt / pc)
            g_feed.append(gf)
        # per-segment anchor a_mseg by model selection
        a_segs, se_segs = [], []
        for si in range(len(seg_starts) - 1):
            ks = list(range(seg_starts[si], seg_starts[si + 1]))
            a_vals = [fits[k][0] for k in ks]
            b_vals = [fits[k][1] for k in ks]
            se_vals = [fits[k][2] for k in ks]
            # additive model: A constant (a by golden search, B_k profiled)
            def seg_resid_add(a: float) -> float:
                rs = []
                for k in ks:
                    b = med([bo[u] - a * o[u]
                             for u in range(bounds[k], bounds[k + 1])])
                    rs.extend(abs(bo[t] - a * o[t] - b)
                              for t in range(bounds[k], bounds[k + 1]))
                return med(rs)

            def seg_resid_mult(a: float) -> float:
                return med([abs(bo[t] - a * g_feed[k] * o[t])
                            for k in ks for t in range(bounds[k], bounds[k + 1])])

            def golden(f, a0):
                lo, hi = a0 * 0.95, a0 * 1.05
                gr = (5 ** 0.5 - 1) / 2
                c, d = hi - gr * (hi - lo), lo + gr * (hi - lo)
                for _ in range(30):
                    if f(c) < f(d):
                        hi, d = d, c
                        c = hi - gr * (hi - lo)
                    else:
                        lo, c = c, d
                        d = lo + gr * (hi - lo)
                return (lo + hi) / 2

            a_add = golden(seg_resid_add, med(a_vals))
            res_add = seg_resid_add(a_add)
            # multiplicative model: B=0, A = a*g_feed
            a_mult = golden(seg_resid_mult,
                            med([a_vals[i] / g_feed[ks[i]] for i in range(len(ks))]))
            res_mult = seg_resid_mult(a_mult)
            res_free = med([abs(bo[t] - fits[k][0] * o[t] - fits[k][1])
                            for k in ks for t in range(bounds[k], bounds[k + 1])])
            if res_add <= 1.15 * res_free and res_add <= res_mult:
                a_m = a_add
            elif res_mult <= 1.15 * res_free and res_mult < res_add:
                a_m = a_mult
            else:
                mb_seg = med([bo[t] for k in ks
                              for t in range(bounds[k], bounds[k + 1])])
                a_m = (a_vals[-1] if abs(b_vals[-1]) / mb_seg < 0.002
                       else a_vals[-1] / g_feed[ks[-1]])
            a_segs.append(a_m)
            se_segs.append(1.0 / math.sqrt(sum(1.0 / max(s, 1e-5) ** 2 for s in se_vals)))
        # factors + snap within uncertainty, anchored at last segment
        def _seg_resid_with_a(si: int, a_m: float) -> float:
            rs = []
            for k in range(seg_starts[si], seg_starts[si + 1]):
                a_k, b_k, _ = fits[k]
                scale = a_m / a_segs[si]
                rs.extend(abs(bo[t] - a_k * scale * o[t] - b_k * scale)
                          for t in range(bounds[k], bounds[k + 1]))
            return med(rs)

        factors = []
        for si in range(len(a_segs) - 1):
            f = a_segs[si] / a_segs[si + 1]
            se_f = math.sqrt(se_segs[si] ** 2 + se_segs[si + 1] ** 2)
            best, best_err = f, max(0.0005, 4 * se_f)
            for q in range(1, 25):
                p = round(f * q)
                if p >= 1 and abs(p / q / f - 1) < best_err:
                    best, best_err = p / q, abs(p / q / f - 1)
            if best != f:
                # accept the snap only if reconstruction does not degrade
                base = _seg_resid_with_a(si, a_segs[si])
                snapped = _seg_resid_with_a(si, a_segs[si + 1] * best)
                if snapped > 1.05 * base:
                    best = f
            factors.append(best)
        a_adj = [0.0] * len(a_segs)
        a_adj[-1] = a_segs[-1]
        for si in range(len(a_segs) - 2, -1, -1):
            a_adj[si] = a_adj[si + 1] * factors[si]
        for si, f in enumerate(factors):
            ex_rows.append({"symbol": sym, "ex_date": ss[bounds[seg_starts[si + 1]]],
                            "factor": float(f)})
        tot_rows.append({"symbol": sym, "factor_total": float(a_adj[0])})
        for si in range(len(seg_starts) - 1):
            for k in range(seg_starts[si], seg_starts[si + 1]):
                sub_rows.append({"symbol": sym, "start_date": ss[bounds[k]],
                                 "g_level": float(fits[k][0] / a_adj[si]),
                                 "d_level": float(fits[k][1] / a_adj[si])})
    exdates = pl.DataFrame(ex_rows, schema={"symbol": pl.Utf8,
                                            "ex_date": pl.Date,
                                            "factor": pl.Float64})
    totals = pl.DataFrame(tot_rows, schema={"symbol": pl.Utf8,
                                            "factor_total": pl.Float64})
    substeps = pl.DataFrame(sub_rows, schema={"symbol": pl.Utf8,
                                              "start_date": pl.Date,
                                              "g_level": pl.Float64,
                                              "d_level": pl.Float64})
    return exdates.sort(["symbol", "ex_date"]), totals, substeps.sort(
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
                         substeps: pl.DataFrame | None = None) -> pl.DataFrame:
    """Add q_* PIT series + ex-date flags. minutes: (symbol, ts, ohlc, volume).

    q_price = g_level * P_dataset + d_level per dividend sub-segment
    (derive_applied_factors v2): undoes the dataset's dividend adjustment
    under either the additive (g=1) or multiplicative (d=0) model, leaving
    split/bonus/rights-adjusted, dividend-unadjusted prices proportional
    to raw prices within each multiplicative segment. q_volume divides raw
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
            cf.sort(["symbol", "ex_date"]).select(["symbol", "ex_date", "cumfactor"]),
            left_on="session", right_on="ex_date", by="symbol", strategy="backward")
    else:
        df = df.with_columns(pl.lit(1.0).alias("cumfactor"))
    df = df.with_columns(pl.col("cumfactor").fill_null(1.0))
    if substeps is not None and not substeps.is_empty():
        df = df.join_asof(
            substeps.sort(["symbol", "start_date"]).select(
                ["symbol", "start_date", "g_level", "d_level"]),
            left_on="session", right_on="start_date", by="symbol",
            strategy="backward")
    else:
        df = df.with_columns(pl.lit(1.0).alias("g_level"),
                             pl.lit(0.0).alias("d_level"))
    df = df.with_columns(pl.col("g_level").fill_null(1.0),
                         pl.col("d_level").fill_null(0.0).alias("div_adj"))
    ex_frames = []
    if not exdates.is_empty():
        ex_frames.append(exdates.select(["symbol", "ex_date"]))
    if substeps is not None and not substeps.is_empty():
        ex_frames.append(substeps.select(
            ["symbol", pl.col("start_date").alias("ex_date")]))
    if ex_frames:
        ex = pl.concat(ex_frames).unique().with_columns(
            pl.lit(True).alias("is_exdate"))
        df = df.join(ex, left_on=["symbol", "session"],
                     right_on=["symbol", "ex_date"], how="left")
    else:
        df = df.with_columns(pl.lit(False).alias("is_exdate"))
    df = df.with_columns(pl.col("is_exdate").fill_null(False))
    gl, dl = pl.col("g_level"), pl.col("d_level")
    return df.with_columns(
        (gl * pl.col("open") + dl).alias("q_open"),
        (gl * pl.col("high") + dl).alias("q_high"),
        (gl * pl.col("low") + dl).alias("q_low"),
        (gl * pl.col("close") + dl).alias("q_close"),
        pl.when(pl.col("symbol").is_in(list(vol_adjusted)))
        .then(pl.col("volume").cast(pl.Float64))
        .otherwise(pl.col("volume").cast(pl.Float64) / pl.col("cumfactor"))
        .alias("q_volume"))


def reconstruct_raw(minutes: pl.DataFrame) -> pl.DataFrame:
    """Undo back-adjustment for Bhavcopy reconciliation.

    P_raw(t) = q_price(t) * a_mseg(t), a_mseg = adj_total / cumfactor;
    needs q_* columns, adj_total and cumfactor from apply_pit_adjustment.
    """
    f = pl.col("adj_total") / pl.col("cumfactor")
    return minutes.with_columns(
        (pl.col("q_open") * f).alias("raw_open"),
        (pl.col("q_high") * f).alias("raw_high"),
        (pl.col("q_low") * f).alias("raw_low"),
        (pl.col("q_close") * f).alias("raw_close"))
