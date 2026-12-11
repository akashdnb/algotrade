"""Point-in-time demand zones and touch events (spec §4).

Rules implemented exactly as pre-registered:
- Swing low: session low strictly below the 3 prior session lows and
  <= each of the 3 following session lows (ties keep the first). A swing
  exists only from its confirmation session (swing + 3).
- Zones for trading day t are built from daily bars through t-1 only,
  from swings confirmed by then, with swing date within the prior 60
  sessions.
- Clustering: swing lows within 0.3% (single-linkage on sorted lows);
  any cluster wider than 0.5% of price is split at its largest gap,
  recursively.
- Touch: first minute of the day whose low enters
  [zone_low - 0.1% of price, zone_high] after a >=0.8% decline from the
  session high so far. One event per zone per day.
"""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

CONFIRM_SESSIONS = 3
LOOKBACK_SESSIONS = 60
CLUSTER_TOL = 0.003
MAX_WIDTH = 0.005
TOUCH_BAND = 0.001
MIN_DECLINE = 0.008


@dataclass(frozen=True)
class Zone:
    low: float
    high: float
    swing_dates: tuple  # sessions whose lows form the zone
    confirmed_on: str   # first session the zone could be known


def daily_bars(spot_1min: pd.DataFrame) -> pd.DataFrame:
    """Daily OHLC from 1-minute spot closes (open = first close of day)."""
    df = spot_1min.copy()
    df["date"] = df["timestamp"].dt.date.astype(str)
    out = (
        df.sort_values("timestamp")
        .groupby("date")
        .agg(open=("open", "first"), high=("high", "max"),
             low=("low", "min"), close=("close", "last"))
        .reset_index()
    )
    return out


def swing_lows(daily: pd.DataFrame) -> list[dict]:
    """All confirmed swing lows with their confirmation session index."""
    lows = daily["low"].to_numpy(dtype=float)
    dates = daily["date"].tolist()
    out = []
    n = len(daily)
    for i in range(CONFIRM_SESSIONS, n - CONFIRM_SESSIONS):
        left = lows[i - CONFIRM_SESSIONS:i]
        right = lows[i + 1:i + 1 + CONFIRM_SESSIONS]
        if lows[i] < left.min() and lows[i] <= right.min():
            out.append({
                "index": i,
                "date": dates[i],
                "low": float(lows[i]),
                "confirmed_index": i + CONFIRM_SESSIONS,
                "confirmed_on": dates[i + CONFIRM_SESSIONS],
            })
    return out


def _cluster(swings: list[dict], ref_price: float) -> list[list[dict]]:
    ordered = sorted(swings, key=lambda s: s["low"])
    clusters: list[list[dict]] = []
    for s in ordered:
        if clusters and (s["low"] - clusters[-1][-1]["low"]) <= CLUSTER_TOL * ref_price:
            clusters[-1].append(s)
        else:
            clusters.append([s])
    # Split any cluster wider than MAX_WIDTH at its largest gap.
    result = []
    stack = list(clusters)
    while stack:
        c = stack.pop()
        if len(c) == 1 or (c[-1]["low"] - c[0]["low"]) <= MAX_WIDTH * ref_price:
            result.append(c)
            continue
        gaps = [(c[j + 1]["low"] - c[j]["low"], j) for j in range(len(c) - 1)]
        _, cut = max(gaps)
        stack.append(c[:cut + 1])
        stack.append(c[cut + 1:])
    return sorted(result, key=lambda c: c[0]["low"])


def zones_asof(daily: pd.DataFrame, asof_date: str) -> list[Zone]:
    """Zones live on the morning of ``asof_date`` (bars through prior day)."""
    prior = daily[daily["date"] < asof_date].reset_index(drop=True)
    if len(prior) <= CONFIRM_SESSIONS:
        return []
    last_idx = len(prior) - 1
    ref_price = float(prior["close"].iloc[-1])
    live = [
        s for s in swing_lows(prior)
        if s["confirmed_index"] <= last_idx
        and s["index"] >= last_idx - LOOKBACK_SESSIONS + 1
    ]
    zones = []
    for cluster in _cluster(live, ref_price):
        zones.append(Zone(
            low=min(s["low"] for s in cluster),
            high=max(s["low"] for s in cluster),
            swing_dates=tuple(s["date"] for s in cluster),
            confirmed_on=max(s["confirmed_on"] for s in cluster),
        ))
    return zones


BASE_MIN_LOWS = 4
BASE_BAND = 0.005


def base_zones_asof(daily: pd.DataFrame, asof_date: str) -> list[Zone]:
    """Consolidation-base zones (Phase 1 construct variant, spec §4 finding).

    The swing-low construct does not reproduce the motivating event's
    June 2024 base (its lows are higher lows after the 4 Jun crash, not
    fractal swing lows). This variant defines a base mechanically: a
    maximal set of >=4 daily lows within a 0.5% band over the prior 60
    sessions; overlapping maximal sets merge into one zone. A zone is
    known from the session after its 4th qualifying low prints.
    """
    prior = daily[daily["date"] < asof_date].reset_index(drop=True)
    if len(prior) < BASE_MIN_LOWS:
        return []
    window = prior.tail(LOOKBACK_SESSIONS)
    ref_price = float(prior["close"].iloc[-1])
    lows = sorted(
        (float(r.low), r.date) for r in window.itertuples()
    )
    candidates: list[list[tuple[float, str]]] = []
    for i in range(len(lows)):
        j = i
        while j + 1 < len(lows) and lows[j + 1][0] - lows[i][0] <= BASE_BAND * ref_price:
            j += 1
        if j - i + 1 >= BASE_MIN_LOWS:
            candidates.append(lows[i:j + 1])
    # Keep maximal sets only, then merge overlaps.
    maximal = [
        c for c in candidates
        if not any(set(c) < set(other) for other in candidates)
    ]
    merged: list[list[tuple[float, str]]] = []
    for c in sorted(maximal, key=lambda c: c[0][0]):
        if merged and c[0][0] <= merged[-1][-1][0]:
            merged[-1] = sorted(set(merged[-1]) | set(c))
        else:
            merged.append(list(c))
    zones = []
    for c in merged:
        dates = sorted(d for _, d in c)
        zones.append(Zone(
            low=c[0][0],
            high=c[-1][0],
            swing_dates=tuple(dates),
            confirmed_on=dates[BASE_MIN_LOWS - 1],
        ))
    return zones


def touch_events(day_minutes: pd.DataFrame, zones: list[Zone],
                 date: str) -> list[dict]:
    """First touch per zone on one trading day (spec §4.2)."""
    events = []
    touched: set[int] = set()
    session_high = float("-inf")
    for row in day_minutes.sort_values("timestamp").itertuples():
        session_high = max(session_high, float(row.high))
        low = float(row.low)
        if session_high <= 0:
            continue
        decline = (session_high - low) / session_high
        if decline < MIN_DECLINE:
            continue
        for zi, zone in enumerate(zones):
            if zi in touched:
                continue
            band = TOUCH_BAND * low
            if zone.low - band <= low <= zone.high:
                touched.add(zi)
                events.append({
                    "date": date,
                    "timestamp": row.timestamp,
                    "zone_low": zone.low,
                    "zone_high": zone.high,
                    "zone_swings": zone.swing_dates,
                    "touch_low": low,
                    "spot_close": float(row.close),
                    "decline_pct": decline,
                })
    return events
