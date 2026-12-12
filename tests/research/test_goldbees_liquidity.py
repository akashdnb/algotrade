from datetime import date, datetime, time

import pandas as pd

from research.goldbees_liquidity.backtest import (
    Config, _find_signal, _manage_trade, confirmed_pivots, summarize,
)


def bars(rows):
    return pd.DataFrame([
        {
            "ts": datetime(2026, 10, 14, 9, 15 + i),
            "open": o, "high": h, "low": l, "close": c, "volume": 1000,
        }
        for i, (o, h, l, c) in enumerate(rows)
    ])


def test_short_requires_high_sweep_bearish_confirmation_and_next_bar_break():
    day = bars([
        (99.5, 100.5, 99.0, 99.2),  # sweep prev high and bearish confirm
        (99.2, 99.4, 98.8, 99.0),   # breaks confirm low -> short
        (99.0, 99.1, 98.9, 99.0),
    ])
    signal = _find_signal(day, 0, 100.0, 90.0)
    assert signal is not None
    assert signal[2] == "short"
    assert signal[4] == 99.0  # next candle open is better than stop trigger at 99.0
    assert signal[5] == 100.5


def test_long_requires_low_sweep_bullish_confirmation_and_next_bar_break():
    day = bars([
        (90.5, 91.0, 89.5, 90.8),  # sweep prev low and bullish confirm
        (90.8, 91.2, 90.7, 91.0),  # breaks confirm high -> long
        (91.0, 91.1, 90.9, 91.0),
    ])
    signal = _find_signal(day, 0, 110.0, 90.0)
    assert signal is not None
    assert signal[2] == "long"
    assert signal[4] == 91.0
    assert signal[5] == 89.5


def test_same_bar_sweeping_both_previous_day_levels_is_skipped():
    day = bars([(100, 111, 89, 101), (101, 102, 100, 101)])
    assert _find_signal(day, 0, 110, 90) is None


def test_pivot_is_only_confirmed_after_right_side_bars_and_before_entry():
    day = bars([
        (1, 2, 0, 1),
        (2, 5, 1, 4),  # local high, confirmed by index 2
        (3, 4, 2, 3),
        (3, 4, 2, 3),
        (3, 4, 2, 3),
        (3, 6, 2, 5),  # this later high cannot be known at entry index 4
    ])
    highs, _ = confirmed_pivots(day, upto=4, left=1, right=1)
    assert 5.0 in highs
    assert 6.0 not in highs


def test_entry_bar_stop_is_handled_conservatively():
    day = bars([
        (100, 102, 98, 101),
        (101, 103, 97, 102),
        (102, 104, 101, 103),
    ])
    result = _manage_trade(day, 1, "long", 102, 98, 103, Config(date(2026, 10, 14), date(2026, 10, 14)))
    assert result[2] == "stop_loss_entry_bar_conservative"
    assert result[3] is False


def test_summary_reports_gross_and_net_separately():
    trades = pd.DataFrame([
        {"side": "long", "net_r": -1.2, "gross_r": -1.0, "costs_per_share": .2, "session": "2026-10-14"},
        {"side": "short", "net_r": 1.8, "gross_r": 2.0, "costs_per_share": .2, "session": "2026-10-14"},
    ])
    result = summarize(trades, sessions=1)
    assert result["gross_total_r"] == 1.0
    assert abs(result["net_total_r"] - .6) < 1e-12
    assert result["by_side"]["long"]["trades"] == 1
