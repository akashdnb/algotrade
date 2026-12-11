"""U-300T membership and F&O eligibility lookups (spec §3).

Membership parquet schema (built by scripts/intraday_breakout_study.py
build-universe): key (ISIN or symbol), symbol, effective, until, rank,
avg_turnover, cutoff. F&O intervals parquet: symbol, valid_from, valid_to
(half-open), built from daily F&O Bhavcopy unions.
"""
from __future__ import annotations

from datetime import date

import polars as pl


def members_on(membership: pl.DataFrame, day: date) -> pl.DataFrame:
    return membership.filter(
        (pl.col("effective") <= day) & (pl.col("until") > day))


def attach_membership(events: pl.DataFrame, membership: pl.DataFrame,
                      symbol_key: pl.DataFrame) -> pl.DataFrame:
    """Flag events whose symbol is a U-300T member on the event session.

    symbol_key: (symbol, key) mapping from dataset symbol to ISIN key.
    """
    ev = events.join(symbol_key, on="symbol", how="left").with_columns(
        pl.col("key").fill_null(pl.col("symbol")))
    mem = membership.select(["key", "effective", "until", "rank"])
    ev = ev.join(mem, on="key", how="left").filter(
        (pl.col("effective") <= pl.col("session"))
        & (pl.col("until") > pl.col("session")))
    return ev


def attach_fno(events: pl.DataFrame, fno: pl.DataFrame) -> pl.DataFrame:
    """Flag short-eligibility: F&O interval covers the event session."""
    ev = events.join(fno, on="symbol", how="left").with_columns(
        ((pl.col("valid_from") <= pl.col("session"))
         & (pl.col("valid_to") > pl.col("session"))).fill_null(False)
        .alias("fno_eligible"))
    # a symbol may have several intervals; keep eligible=True if any covers
    return (ev.group_by([c for c in ev.columns
                         if c not in ("valid_from", "valid_to", "fno_eligible")],
                        maintain_order=True)
            .agg(pl.col("fno_eligible").max()))
