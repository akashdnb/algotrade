"""Per-event features: relative volume, gap, opening-range position (spec §5)."""
from __future__ import annotations

import polars as pl

from algotrade.intraday.config import BreakoutConfig


def add_bar_features(bars: pl.DataFrame, cfg: BreakoutConfig) -> pl.DataFrame:
    """Add rel_volume (same-slot trailing-20-session median), gap_pct and
    or_pos (position within the 09:15 opening range) to 15m bars.

    All features at bar t use only data from bars <= t (rel_volume's
    baseline uses strictly prior sessions).
    """
    b = bars.sort(["symbol", "session_idx", "bar_idx"])
    # same-slot trailing median volume (prior sessions only)
    med = (b.group_by(["symbol", "bar_idx", "session_idx"]).agg(
        pl.col("volume").first().alias("_vol"))
        .sort(["symbol", "bar_idx", "session_idx"])
        .with_columns(
            pl.col("_vol").shift(1).rolling_median(
                window_size=cfg.relvol_lookback_sessions, min_samples=cfg.relvol_min_obs)
            .over(["symbol", "bar_idx"]).alias("_slot_med")))
    b = b.join(med.select(["symbol", "bar_idx", "session_idx", "_slot_med"]),
               on=["symbol", "bar_idx", "session_idx"], how="left")
    b = b.with_columns(
        (pl.col("volume") / pl.col("_slot_med")).alias("rel_volume"))
    # session open gap vs prior session close; opening range = first bar
    sess = (b.group_by(["symbol", "session_idx"]).agg(
        pl.col("open").first().alias("_sopen"),
        pl.col("close").last().alias("_sclose"),
        pl.col("high").first().alias("_or_high"),
        pl.col("low").first().alias("_or_low"))
        .sort(["symbol", "session_idx"])
        .with_columns(pl.col("_sclose").shift(1).over("symbol").alias("_prev_close")))
    b = b.join(sess, on=["symbol", "session_idx"], how="left").with_columns(
        ((pl.col("_sopen") / pl.col("_prev_close")) - 1).alias("gap_pct"),
        pl.when(pl.col("_or_high") > pl.col("_or_low"))
        .then((pl.col("close") - pl.col("_or_low"))
              / (pl.col("_or_high") - pl.col("_or_low")))
        .otherwise(None).alias("or_pos"))
    return b.drop(["_slot_med", "_sopen", "_sclose", "_or_high", "_or_low",
                   "_prev_close"])
