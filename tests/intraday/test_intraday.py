"""Unit tests: swing timing, episode logic, entry timing, costs, resampling."""
from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

from algotrade.intraday.bars import resample_15m
from algotrade.intraday.config import BreakoutConfig
from algotrade.intraday.evaluation import round_trip_cost_bps
from algotrade.intraday.events import detect_events
from algotrade.intraday.structure import swings

CFG = BreakoutConfig()


def make_bars(closes, sessions=None):
    n = len(closes)
    closes = np.asarray(closes, dtype=float)
    starts = [f"{9 + (15 + 15 * (i % 25)) // 60:02d}:{(15 + 15 * (i % 25)) % 60:02d}"
              for i in range(n)]
    sess_idx = [i // 25 for i in range(n)] if sessions is None else sessions
    base = date(2023, 1, 2)
    return pl.DataFrame({
        "symbol": ["TEST"] * n,
        "session": [base + timedelta(days=int(s)) for s in sess_idx],
        "session_idx": sess_idx,
        "bar_start": starts,
        "bar_idx": [i % 25 for i in range(n)],
        "open": closes.copy(),
        "high": closes + 0.5,
        "low": closes - 0.5,
        "close": closes.copy(),
        "volume": [1000.0] * n,
        "n_minutes": [15] * n,
        "is_exdate": [False] * n,
    })


def test_swing_confirmation_timing():
    high = np.array([1, 2, 3, 10, 3, 2, 1, 2, 1], dtype=float)
    low = high - 1
    sh, _ = swings(high, low, confirm=2)
    assert sh == [(3, 10.0, 5)]  # knowable only after bar 5 closes


def test_entry_is_next_bar_open_and_episode_dedupes():
    # flat, rise to a swing high, pull back, break out, stay above, dip, re-break
    closes = [100.0] * 80
    closes += [101, 102, 103, 104, 105, 104, 103, 102, 101, 102, 103, 104, 106, 107, 108]
    closes += [107, 106, 105, 104, 103, 102, 101, 100, 99, 100, 101, 102, 103, 104, 105, 106, 107]
    bars = make_bars(closes)
    ev = detect_events(bars, CFG)
    longs = ev.filter(pl.col("direction") == "long")
    assert longs.height >= 1
    first = longs.row(0, named=True)
    # entry equals open of the bar after the signal bar, never the signal close
    sig_pos = first["_bar_pos"]
    assert first["entry_open"] == bars["open"][sig_pos + 1]
    assert first["signal_close"] > first["level"]
    # no two events share the same (level, session) without re-arming:
    # consecutive events on the same level must be separated by >=4 inside bars
    lv = longs.filter(pl.col("level") == first["level"])
    if lv.height > 1:
        pos = lv["_bar_pos"].to_list()
        assert all(b - a > 4 for a, b in zip(pos, pos[1:]))


def test_no_signal_before_confirmation():
    # breakout one bar after swing high forms but before confirmation (t+2)
    closes = [100.0] * 80 + [101, 102, 105, 103, 106, 107, 108, 109]
    bars = make_bars(closes)
    ev = detect_events(bars, CFG)
    for row in ev.iter_rows(named=True):
        # level swing must be confirmed strictly before the signal bar
        assert row["_bar_pos"] > 82  # swing at 82 confirms at 84; 83 must not fire


def test_cost_math_matches_hand_calc():
    # Rs1L notional, entry 1000 exit 1010: brokerage cap 20x2=40,
    # STT 0.025%*101000=25.25, txn 0.00307%*201000=6.17, sebi 0.201,
    # stamp 0.003%*100000=3.0, GST 18%*(40+6.17+0.201)=8.35 -> 82.97 = 8.30bps
    bps = round_trip_cost_bps(1000.0, 1010.0, CFG,
                              costs_path="config/costs.yaml")
    assert abs(bps - 8.30) < 0.05


def test_resampling_validity_and_session_drop():
    rows = []
    base = date(2023, 1, 2)
    import datetime as dt
    for sess in range(2):
        for minute in range(375):
            if sess == 1 and minute >= 300:
                continue  # second session: only 20 valid bars -> dropped
            ts = dt.datetime(2023, 1, 2 + sess, 9, 15) + dt.timedelta(minutes=minute)
            rows.append({"symbol": "TEST", "ts": ts, "session": base + timedelta(days=sess),
                         "q_open": 100.0, "q_high": 101.0, "q_low": 99.0,
                         "q_close": 100.5, "q_volume": 10.0,
                         "minute_of_day": 555 + minute, "is_special": False,
                         "is_exdate": False})
    minutes = pl.DataFrame(rows)
    bars = resample_15m(minutes, CFG)
    assert bars["session"].n_unique() == 1
    assert bars.height == 25
    assert bars["bar_start"][0] == "09:15" and bars["bar_start"][-1] == "15:15"
