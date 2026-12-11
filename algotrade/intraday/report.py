"""Markdown report helpers for the dev event study (spec §10 structure)."""
from __future__ import annotations

import numpy as np
import polars as pl

from algotrade.intraday.evaluation import cluster_bootstrap_mean


def fmt_bps(x: float) -> str:
    return "n/a" if x is None or (isinstance(x, float) and np.isnan(x)) else f"{x * 1e4:+.1f}"


def expectancy_row(df: pl.DataFrame, col: str, label: str) -> str:
    """One table row: label | episodes | mean bps | 95% CI | win rate."""
    sub = df.filter(pl.col(col).is_not_null())
    if sub.is_empty():
        return f"| {label} | 0 | n/a | n/a | n/a |"
    vals = sub[col].to_numpy()
    clusters = (sub["symbol"] + "|" + sub["session"].cast(pl.Utf8)).to_numpy()
    mean, lo, hi, n = cluster_bootstrap_mean(vals, clusters)
    win = float((vals > 0).mean())
    return (f"| {label} | {n} | {fmt_bps(mean)} | "
            f"[{fmt_bps(lo)}, {fmt_bps(hi)}] | {win:.1%} |")
