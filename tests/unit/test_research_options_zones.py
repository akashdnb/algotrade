"""Point-in-time zone builder tests (spec §4).

The load-bearing properties: a swing low does not exist until 3 sessions
after it prints, and zones_asof(t) is unchanged by appending future bars
(no look-ahead).
"""

from datetime import date, timedelta

import pandas as pd

from algotrade.research.options_divergence.zones import (
    base_zones_asof,
    daily_bars,
    swing_lows,
    touch_events,
    zones_asof,
)


def make_daily(lows, start=date(2024, 1, 1)):
    rows = []
    for i, low in enumerate(lows):
        rows.append({
            "date": (start + timedelta(days=i)).isoformat(),
            "open": low + 5, "high": low + 10, "low": float(low),
            "close": low + 6,
        })
    return pd.DataFrame(rows)


def test_swing_requires_confirmation_lag():
    # Low of 90 at index 5, surrounded by higher lows.
    lows = [100, 99, 98, 97, 96, 90, 95, 96, 97, 98, 99, 100]
    daily = make_daily(lows)
    swings = swing_lows(daily)
    assert len(swings) == 1
    assert swings[0]["index"] == 5
    assert swings[0]["confirmed_index"] == 8
    # Morning of index 8 (confirmed that day's close not yet known):
    # zones use bars through index 7 -> swing unconfirmed -> no zone.
    assert zones_asof(daily, daily["date"].iloc[8]) == []
    # Morning of index 9: confirmation bar (index 8) is in the past.
    zones = zones_asof(daily, daily["date"].iloc[9])
    assert len(zones) == 1
    assert zones[0].low == 90.0 and zones[0].high == 90.0


def test_no_lookahead_appending_future_bars():
    lows = [100, 99, 98, 97, 96, 90, 95, 96, 97, 98, 99, 100, 101, 102]
    daily = make_daily(lows)
    asof = daily["date"].iloc[10]
    before = zones_asof(daily, asof)
    extended = make_daily(lows + [80, 85, 90, 95])  # future crash + bounce
    after = zones_asof(extended, asof)
    assert [(z.low, z.high) for z in before] == [(z.low, z.high) for z in after]


def test_clustering_and_width_cap():
    # Three swing lows at 90, 90.2 (within 0.3%) and one at 94.5 (separate).
    lows = [100, 99, 98, 90, 95, 96, 97, 90.2, 95, 96, 97, 94.5, 99, 100, 101, 102, 103]
    daily = make_daily(lows)
    zones = zones_asof(daily, daily["date"].iloc[-1])
    bounds = [(round(z.low, 2), round(z.high, 2)) for z in zones]
    assert (90.0, 90.2) in bounds
    assert (94.5, 94.5) in bounds
    for z in zones:
        assert z.high - z.low <= 0.005 * 100 + 1e-9


def test_touch_event_rules():
    lows = [100, 99, 98, 97, 96, 90, 95, 96, 97, 98, 99, 100]
    daily = make_daily(lows)
    zones = zones_asof(daily, daily["date"].iloc[9])
    day = pd.DataFrame({
        "timestamp": pd.to_datetime([
            "2024-01-10 09:15", "2024-01-10 10:00", "2024-01-10 11:00",
            "2024-01-10 12:00",
        ]).tz_localize("Asia/Kolkata"),
        "open": [100.0, 95.0, 91.0, 90.5],
        "high": [101.0, 96.0, 92.0, 91.0],
        "low": [99.5, 94.0, 89.95, 89.5],
        "close": [100.0, 95.0, 91.0, 90.5],
    })
    events = touch_events(day, zones, "2024-01-10")
    # 11:00 low 89.95 enters the zone band after a >0.8% decline from 101.
    assert len(events) == 1
    assert events[0]["touch_low"] == 89.95
    assert events[0]["decline_pct"] >= 0.008


def test_touch_requires_decline():
    lows = [100, 99, 98, 97, 96, 90, 95, 96, 97, 98, 99, 100]
    daily = make_daily(lows)
    zones = zones_asof(daily, daily["date"].iloc[9])
    day = pd.DataFrame({
        "timestamp": pd.to_datetime(["2024-01-10 09:15", "2024-01-10 09:16"]).tz_localize("Asia/Kolkata"),
        "open": [90.4, 90.3], "high": [90.6, 90.5],
        "low": [90.1, 90.05], "close": [90.3, 90.2],
    })
    # Opens inside the zone without a prior >=0.8% intraday decline.
    assert touch_events(day, zones, "2024-01-10") == []


def test_base_zone_from_consolidation_lows():
    # Crash low, then a 5-session base of higher lows within ~0.5%,
    # then a rally. Mirrors the June 2024 BANKNIFTY structure: the base
    # lows are NOT fractal swing lows, so zones_asof must miss it and
    # base_zones_asof must find it.
    lows = [100, 99, 80, 85, 90.0, 89.7, 90.2, 90.1, 90.3, 95, 97, 99, 100, 101]
    daily = make_daily(lows)
    asof = daily["date"].iloc[-1]
    swing_zones = zones_asof(daily, asof)
    assert not any(z.low <= 90.3 <= z.high for z in swing_zones)
    base_zones = base_zones_asof(daily, asof)
    assert any(z.low <= 89.7 and z.high >= 90.3 for z in base_zones)


def test_base_zone_needs_four_lows():
    lows = [100, 99, 98, 90.0, 90.1, 90.2, 95, 97, 99, 100]
    daily = make_daily(lows)
    assert base_zones_asof(daily, daily["date"].iloc[-1]) == []


def test_daily_bars_aggregation():
    spot = pd.DataFrame({
        "timestamp": pd.to_datetime([
            "2024-01-02 09:15", "2024-01-02 09:16", "2024-01-03 09:15",
        ]).tz_localize("Asia/Kolkata"),
        "open": [100.0, 101.0, 99.0], "high": [102.0, 103.0, 100.0],
        "low": [99.0, 100.0, 98.0], "close": [101.0, 102.0, 99.5],
    })
    daily = daily_bars(spot)
    assert daily["date"].tolist() == ["2024-01-02", "2024-01-03"]
    assert daily.iloc[0]["high"] == 103.0
    assert daily.iloc[0]["close"] == 102.0
