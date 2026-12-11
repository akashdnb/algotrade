"""Breakout event detection B1/B2/B3 (spec §5, pre-registered).

Pure function over one symbol's 15m bars. Signals use completed candles
only; entry is the next bar's open. One event per (direction, level)
episode; a level re-arms after >= rearm_bars_inside consecutive closes back
inside it.
"""
from __future__ import annotations

import numpy as np
import polars as pl

from algotrade.intraday.config import BreakoutConfig, bucket_of
from algotrade.intraday.structure import atr, ema, swings


class _SwingCursor:
    """Advancing pointer over swings sorted by confirm_idx."""

    def __init__(self, sw: list):
        self.sw = sw
        self.i = 0  # first not-yet-confirmed index

    def advance(self, s: int) -> None:
        while self.i < len(self.sw) and self.sw[self.i][2] < s:
            self.i += 1

    def last(self):
        return self.sw[self.i - 1] if self.i > 0 else None

    def last_two(self):
        return self.sw[max(0, self.i - 2):self.i]


def detect_events(bars: pl.DataFrame, cfg: BreakoutConfig,
                  level_widen_bps: float = 0.0,
                  swing_basis: str = "hl") -> pl.DataFrame:
    """bars: one symbol, sorted, columns from bars.resample_15m. Returns B1
    episode rows with b2/b3 flags and features.

    Sensitivity variants (spec §5, pre-registered): level_widen_bps raises
    resistance / lowers support by that many bps (S1 +10, S2 +25; trigger,
    displacement and pullback geometry all use the widened level, raw_level
    records the unwidened swing price); swing_basis="close" defines swings
    on 15m closes instead of highs/lows (S3).
    """
    bars = bars.sort(["session_idx", "bar_idx"])
    o = bars["open"].to_numpy(); h = bars["high"].to_numpy()
    l = bars["low"].to_numpy(); c = bars["close"].to_numpy()
    sess = bars["session_idx"].to_numpy(); bidx = bars["bar_idx"].to_numpy()
    starts = bars["bar_start"].to_list()
    n = len(c)
    if n == 0:
        return pl.DataFrame()
    a = atr(h, l, c, cfg.atr_period)
    e = ema(c, cfg.b2_ema_period)
    if swing_basis == "close":
        sh, sl = swings(c, c, cfg.swing_confirmation_bars)
    else:
        sh, sl = swings(h, l, cfg.swing_confirmation_bars)
    w = level_widen_bps / 1e4
    cur = {"sh": _SwingCursor(sh), "sl": _SwingCursor(sl)}
    lo_t, hi_t = cfg.signal_window
    rows = []
    state = {"long": {}, "short": {}}
    raw_signal_bars = 0
    for s in range(n):
        cur["sh"].advance(s)
        cur["sl"].advance(s)
        if s < cfg.warmup_bars or np.isnan(a[s]) or np.isnan(e[s]):
            continue
        if not (lo_t <= starts[s] < hi_t):
            continue
        if s + 1 >= n or sess[s + 1] != sess[s]:
            continue
        for direction in ("long", "short"):
            lvl = cur["sh"].last() if direction == "long" else cur["sl"].last()
            if lvl is None:
                continue
            lvl_bar, raw_level, _ = lvl
            level = raw_level * (1 + w) if direction == "long" else raw_level * (1 - w)
            if sess[s] - sess[lvl_bar] > cfg.level_max_age_sessions:
                continue
            beyond = c[s] > level if direction == "long" else c[s] < level
            st = state[direction].setdefault(lvl_bar, {"armed": True, "inside": 0})
            if not beyond:
                st["inside"] += 1
                if st["inside"] >= cfg.rearm_bars_inside:
                    st["armed"] = True
                continue
            raw_signal_bars += 1
            if not st["armed"]:
                continue
            st["armed"] = False
            st["inside"] = 0
            opp = cur["sl"] if direction == "long" else cur["sh"]
            last2 = opp.last_two()
            struct_ok = False
            if len(last2) == 2:
                struct_ok = (last2[1][1] > last2[0][1]) if direction == "long" \
                    else (last2[1][1] < last2[0][1])
            slope = e[s] - e[s - cfg.b2_ema_slope_bars]
            trend_ok = (c[s] > e[s] and slope > 0) if direction == "long" \
                else (c[s] < e[s] and slope < 0)
            b2 = bool(trend_ok and struct_ok)
            disp = (c[s] - level) if direction == "long" else (level - c[s])
            disp_atr = disp / a[s] if a[s] > 0 else np.nan
            b3 = False
            pullback_depth = np.nan
            impulse_atr = np.nan
            if b2 and len(last2) == 2:
                # pullback swing: most recent opposite swing formed after the
                # level bar; origin: most recent opposite swing before it.
                pull = origin = None
                for item in opp.sw[:opp.i]:
                    if item[0] > lvl_bar:
                        pull = item
                    elif item[0] < lvl_bar:
                        origin = item
                if pull is not None and origin is not None:
                    leg = abs(level - origin[1])
                    if leg > 0:
                        pullback_depth = abs(level - pull[1]) / leg
                        impulse_atr = leg / a[s]
                        hl_ok = (pull[1] > origin[1]) if direction == "long" \
                            else (pull[1] < origin[1])
                        b3 = bool(hl_ok
                                  and impulse_atr >= cfg.b3_impulse_min_atr
                                  and cfg.b3_pullback_retrace[0] <= pullback_depth
                                  <= cfg.b3_pullback_retrace[1]
                                  and disp_atr >= cfg.b3_displacement_min_atr)
            rows.append({
                "symbol": bars["symbol"][0],
                "session": bars["session"][s],
                "session_idx": int(sess[s]),
                "bar_idx": int(bidx[s]),
                "bar_start": starts[s],
                "bucket": bucket_of(starts[s], cfg),
                "direction": direction,
                "level": float(level), "raw_level": float(raw_level),
                    "level_widen_bps": float(level_widen_bps), "swing_basis": swing_basis,
                "level_age_sessions": int(sess[s] - sess[lvl_bar]),
                "same_session_level": bool(sess[lvl_bar] == sess[s]),
                "signal_close": float(c[s]),
                "entry_open": float(o[s + 1]),
                "atr": float(a[s]),
                "displacement_atr": float(disp_atr),
                "pullback_depth": float(pullback_depth) if pullback_depth == pullback_depth else None,
                "impulse_atr": float(impulse_atr) if impulse_atr == impulse_atr else None,
                "b2": b2, "b3": b3,
                "is_exdate": bool(bars["is_exdate"][s]),
                "_bar_pos": s,
            })
    ev = pl.DataFrame(rows) if rows else pl.DataFrame()
    if not ev.is_empty():
        ev = ev.with_columns(pl.lit(raw_signal_bars).alias("raw_signal_bars_symbol"))
    return ev
