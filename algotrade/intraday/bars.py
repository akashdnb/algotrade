"""1m -> 15m resampling with the spec's validity policy (§4.3.5).

Bars start 09:15, 25 per session. A bar is valid with >=12 of its 15 minutes
present. Symbol-sessions with >2 invalid bars are dropped. Special sessions
(Muhurat / extended hours: any minute outside 09:15-15:30, or <300 minutes)
are enumerated and excluded from event detection.
"""
from __future__ import annotations

import polars as pl

from algotrade.intraday.config import BreakoutConfig

SESSION_OPEN_MIN = 9 * 60 + 15
SESSION_CLOSE_MIN = 15 * 60 + 30


def annotate_sessions(minutes: pl.DataFrame) -> tuple[pl.DataFrame, pl.DataFrame]:
    """Return (minutes with session flags, special-session table)."""
    m = minutes.with_columns(
        (pl.col("ts").dt.hour().cast(pl.Int32) * 60
         + pl.col("ts").dt.minute().cast(pl.Int32)).alias("minute_of_day"))
    sess = (m.group_by(["symbol", "session"]).agg(
        pl.len().alias("n_minutes"),
        pl.col("minute_of_day").min().alias("first_min"),
        pl.col("minute_of_day").max().alias("last_min"))
        .with_columns(
            ((pl.col("first_min") < SESSION_OPEN_MIN)
             | (pl.col("last_min") >= SESSION_CLOSE_MIN)
             | (pl.col("n_minutes") < 300)).alias("is_special")))
    special = sess.filter(pl.col("is_special")).sort(["session", "symbol"])
    m = m.join(sess.select(["symbol", "session", "is_special"]),
               on=["symbol", "session"], how="left")
    return m, special


def resample_15m(minutes: pl.DataFrame, cfg: BreakoutConfig) -> pl.DataFrame:
    """Aggregate PIT-adjusted minutes to valid 15m bars.

    Input minutes must carry q_open/q_high/q_low/q_close/q_volume and the
    is_special flag from annotate_sessions. Output columns:
    symbol, session, session_idx, bar_start (HH:MM), bar_idx (0..24),
    open, high, low, close, volume, n_minutes, is_exdate.
    Only valid bars of non-special, non-dropped sessions are returned;
    bar_idx preserves the slot so gaps are visible to the detector.
    """
    m = minutes.filter(~pl.col("is_special")).with_columns(
        ((pl.col("minute_of_day") - SESSION_OPEN_MIN) // 15).alias("bar_idx"))
    bars = (m.group_by(["symbol", "session", "bar_idx"]).agg(
        pl.col("q_open").first().alias("open"),
        pl.col("q_high").max().alias("high"),
        pl.col("q_low").min().alias("low"),
        pl.col("q_close").last().alias("close"),
        pl.col("q_volume").sum().alias("volume"),
        pl.len().alias("n_minutes"),
        pl.col("is_exdate").first().alias("is_exdate"))
        .filter(pl.col("n_minutes") >= cfg.min_valid_minutes_per_bar))
    # drop symbol-sessions with >2 invalid bars (of 25 slots)
    counts = bars.group_by(["symbol", "session"]).agg(pl.len().alias("n_valid"))
    bars = bars.join(counts, on=["symbol", "session"], how="left").filter(
        pl.col("n_valid") >= 23)
    bars = bars.with_columns(
        (SESSION_OPEN_MIN + pl.col("bar_idx") * 15).alias("_start_min"))
    bars = bars.with_columns(
        pl.format("{}:{}",
                  (pl.col("_start_min") // 60).cast(pl.Utf8).str.zfill(2),
                  (pl.col("_start_min") % 60).cast(pl.Utf8).str.zfill(2)
                  ).alias("bar_start"))
    sessions = (bars.select(["symbol", "session"]).unique().sort(["symbol", "session"])
                .with_columns(pl.int_range(pl.len()).over("symbol").alias("session_idx")))
    return (bars.join(sessions, on=["symbol", "session"], how="left")
            .sort(["symbol", "session", "bar_idx"])
            .select(["symbol", "session", "session_idx", "bar_start", "bar_idx",
                     "open", "high", "low", "close", "volume", "n_minutes",
                     "is_exdate"]))
