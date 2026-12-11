"""Adapted truncation look-ahead check for intraday events (spec §5).

Principle (repo backtest/lookahead.py): compute events on the full panel and
on a panel truncated at T; events with signal time <= T must be identical
(existence, level, features). Keys are (symbol, session, bar_idx, direction).
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date

import polars as pl

COMPARE_COLS = ["level", "signal_close", "entry_open", "atr",
                "displacement_atr", "b2", "b3"]


@dataclass
class IntradayLookaheadReport:
    clean: bool
    cutoffs: list[date] = field(default_factory=list)
    failures: list[str] = field(default_factory=list)

    def summary(self) -> str:
        if self.clean:
            return f"clean: {len(self.cutoffs)} cutoff(s) matched exactly"
        return "LOOK-AHEAD DETECTED:\n" + "\n".join(self.failures[:10])


def check_events(bars: pl.DataFrame, detect_fn, cutoffs: list[date],
                 tol: float = 1e-9) -> IntradayLookaheadReport:
    """detect_fn(bars) -> events frame (all symbols)."""
    keys = ["symbol", "session", "bar_idx", "direction"]

    def _norm(ev):
        # detect_fn returns a column-less empty frame when a symbol has
        # no bars/events; normalize to an empty keyed frame
        if "session" not in ev.columns:
            return pl.DataFrame(schema={"symbol": pl.Utf8,
                                        "session": pl.Date,
                                        "bar_idx": pl.Int64,
                                        "direction": pl.Utf8})
        return ev

    full = _norm(detect_fn(bars))
    failures: list[str] = []
    for cutoff in cutoffs:
        trunc_bars = bars.filter(pl.col("session") <= cutoff)
        trunc = _norm(detect_fn(trunc_bars))
        f = full.filter(pl.col("session") <= cutoff)
        f_keys = set(map(tuple, f.select(keys).iter_rows()))
        t_keys = set(map(tuple, trunc.select(keys).iter_rows()))
        if f_keys != t_keys:
            failures.append(
                f"cutoff {cutoff}: event-set mismatch "
                f"(full-only {len(f_keys - t_keys)}, trunc-only {len(t_keys - f_keys)})")
            continue
        joined = f.join(trunc, on=keys, suffix="_t")
        for col in COMPARE_COLS:
            if col not in joined.columns or f"{col}_t" not in joined.columns:
                continue
            if joined[col].dtype == pl.Boolean:
                bad = joined.filter(pl.col(col) != pl.col(f"{col}_t")).height
            else:
                bad = joined.filter(
                    (pl.col(col) - pl.col(f"{col}_t")).abs() > tol).height
            if bad:
                failures.append(f"cutoff {cutoff}: {bad} mismatched {col} values")
    return IntradayLookaheadReport(clean=not failures, cutoffs=cutoffs,
                                   failures=failures)
