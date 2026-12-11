"""Minute-data loading and point-in-time adjustment (spec §5 adjustment discipline).

The public pilot dataset ships back-adjusted prices (full-history factors)
and a cumulative factor per symbol (adjustments.csv: symbol, factor) with
no ex-dates. Ex-dates are therefore derived from Bhavcopy: on a split/bonus
ex-date the exchange's PREV_CLOSE is the adjusted prior close, so
close(t-1)/prev_close(t) jumps by the action factor. Detected factors are
validated against the dataset's cumulative factor.

PIT series (only factors with ex-date <= t are used at time t):

    Q_price(t)  = P_adj(t) * cumfactor(t)
    Q_volume(t) = V(t) / cumfactor(t)

Q is continuous across ex-dates and proportional (per event date) to
prices in the event date's share basis, so levels/ATR/returns on Q equal
event-basis computations. Dividend ex-dates are not adjusted.
Raw reconstruction for the gate: P_raw = P_adj * F_total.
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


def derive_exdates(bhav: pl.DataFrame, totals: pl.DataFrame) -> pl.DataFrame:
    """Detect split/bonus ex-dates from Bhavcopy prev_close discontinuities.

    bhav: (symbol, session, close, prev_close) raw, EQ only, rename-normalised
    symbols. Returns (symbol, ex_date, factor) for actions with factor >=1.2
    or <=0.85 (split/bonus scale; rights/dividend adjustments are smaller
    and excluded), restricted to symbols in `totals`.
    """
    b = bhav.sort(["symbol", "session"]).with_columns(
        pl.col("close").shift(1).over("symbol").alias("_prev_actual"))
    b = b.with_columns(
        (pl.col("_prev_actual") / pl.col("prev_close")).alias("_f"))
    acts = b.filter(
        pl.col("symbol").is_in(totals["symbol"].implode())
        & ((pl.col("_f") >= 1.2) | (pl.col("_f") <= 0.85)))
    return acts.select(
        pl.col("symbol"), pl.col("session").alias("ex_date"),
        pl.col("_f").alias("factor")).sort(["symbol", "ex_date"])


def validate_factors(exdates: pl.DataFrame, totals: pl.DataFrame) -> pl.DataFrame:
    """Per-symbol: product of detected factors vs dataset cumulative factor."""
    prod = exdates.group_by("symbol").agg(pl.col("factor").product().alias("detected"))
    out = totals.join(prod, on="symbol", how="left").with_columns(
        pl.col("detected").fill_null(1.0))
    return out.with_columns(
        ((pl.col("detected") / pl.col("factor_total") - 1).abs() <= 0.02)
        .alias("matches"))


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
                         totals: pl.DataFrame) -> pl.DataFrame:
    """Add q_* PIT series + ex-date flags. minutes: (symbol, ts, ohlc, volume)."""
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
    if not exdates.is_empty():
        ex = exdates.select(["symbol", "ex_date"]).unique().with_columns(
            pl.lit(True).alias("is_exdate"))
        df = df.join(ex, left_on=["symbol", "session"],
                     right_on=["symbol", "ex_date"], how="left")
    else:
        df = df.with_columns(pl.lit(False).alias("is_exdate"))
    df = df.with_columns(pl.col("is_exdate").fill_null(False))
    return df.with_columns(
        (pl.col("open") * pl.col("cumfactor")).alias("q_open"),
        (pl.col("high") * pl.col("cumfactor")).alias("q_high"),
        (pl.col("low") * pl.col("cumfactor")).alias("q_low"),
        (pl.col("close") * pl.col("cumfactor")).alias("q_close"),
        (pl.col("volume").cast(pl.Float64) / pl.col("cumfactor")).alias("q_volume"))


def reconstruct_raw(minutes: pl.DataFrame) -> pl.DataFrame:
    """Undo back-adjustment for Bhavcopy reconciliation (needs adj_total)."""
    return minutes.with_columns(
        (pl.col("open") * pl.col("adj_total")).alias("raw_open"),
        (pl.col("high") * pl.col("adj_total")).alias("raw_high"),
        (pl.col("low") * pl.col("adj_total")).alias("raw_low"),
        (pl.col("close") * pl.col("adj_total")).alias("raw_close"))
