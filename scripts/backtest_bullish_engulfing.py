#!/usr/bin/env python
"""Event-study backtest for a daily bullish-engulfing signal.

Signal at close(D); place a limit buy at the prior candle open for D+1 through D+3; stop at the prior candle low.
Universe is the point-in-time top-300 liquid NSE EQ universe, refreshed monthly.
Corporate-action discontinuities are excluded using NSE PREV_CLOSE vs prior
session CLOSE; the raw archive has no corporate-action factor feed.

Run: python scripts/backtest_bullish_engulfing.py
"""
from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from datetime import date
from pathlib import Path

import polars as pl

import sys
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from algotrade.core import costs
from algotrade.core import universe as uv
from algotrade.io import archive

ROOT = Path(__file__).resolve().parents[1]
END = date(2026, 10, 16)  # latest NSE session in committed archive
START = date(2025, 10, 16)  # latest complete 12-month data window
HORIZONS = (1, 3, 5, 10, 20)
CAPITAL_PER_TRADE = 20_000.0
ACTION_GAP_TOLERANCE = 0.005  # 0.5%; exclude rather than guess adjustment factors


def load_panel() -> tuple[pl.DataFrame, dict]:
    panel, report = archive.load_panel([ROOT / "data/sessions"], start=date(2024, 9, 1), end=END, series=("EQ",))
    if panel.is_empty():
        raise RuntimeError("No NSE EQ bhavcopy data found")
    session_grid = panel.select("date").unique().sort("date").with_row_index("_sid")
    panel = panel.join(session_grid, on="date", how="left").sort(["symbol", "date"])
    panel = panel.with_columns(
        pl.col("close").shift(1).over("symbol").alias("_prior_close"),
        pl.col("date").shift(1).over("symbol").alias("_prior_date"),
    ).with_columns(
        (
            pl.col("_prior_close").is_not_null()
            & (pl.col("_sid") == pl.col("_sid").shift(1).over("symbol") + 1)
            & (pl.col("prev_close") > 0)
            & (
                ((pl.col("prev_close") / pl.col("_prior_close") - 1).abs() > ACTION_GAP_TOLERANCE)
                | ((pl.col("open") / pl.col("prev_close") - 1).abs() > 0.20)
                | ((pl.col("close") / pl.col("prev_close") - 1).abs() > 0.20)
            )
        ).alias("_action_gap")
    )
    return panel, {
        "sessions_loaded": report.sessions_loaded,
        "rows": report.rows,
        "rejected_sessions": {str(k): v for k, v in report.rejected.items()},
        "first_session": str(panel["date"].min()),
        "last_session": str(panel["date"].max()),
    }


def point_in_time_universe(panel: pl.DataFrame) -> dict[date, set[str]]:
    liq = uv.liquidity(panel)
    members = uv.membership(liq, size=300, exclude=set(uv.DEFAULT_EXCLUSIONS))
    by_day: dict[date, set[str]] = {}
    for d, group in members.group_by("date"):
        by_day[d[0]] = set(group["symbol"].to_list())
    effective: dict[date, set[str]] = {}
    active: set[str] = set()
    for d in sorted(panel["date"].unique().to_list()):
        if d in by_day:
            active = by_day[d]
        effective[d] = active
    return effective



def has_declining_channel(candles: list[dict], signal_index: int, lookback: int = 15) -> bool:
    """Require negative linear-regression slopes for highs and lows over
    the 15 complete sessions immediately before the engulfing signal day.
    The signal candle itself is excluded to avoid look-ahead.
    """
    window = candles[signal_index - lookback : signal_index]
    if len(window) != lookback:
        return False
    if any(window[j]["_sid"] != window[0]["_sid"] + j for j in range(lookback)):
        return False
    if any(
        row["_action_gap"] or row["high"] is None or row["low"] is None
        for row in window
    ):
        return False

    # OLS slope against equally spaced session indices; only its sign matters.
    x_mean = (lookback - 1) / 2
    denominator = sum((j - x_mean) ** 2 for j in range(lookback))
    high_mean = sum(float(row["high"]) for row in window) / lookback
    low_mean = sum(float(row["low"]) for row in window) / lookback
    high_slope = sum(
        (j - x_mean) * (float(row["high"]) - high_mean)
        for j, row in enumerate(window)
    ) / denominator
    low_slope = sum(
        (j - x_mean) * (float(row["low"]) - low_mean)
        for j, row in enumerate(window)
    ) / denominator
    return high_slope < 0 and low_slope < 0

def build_trades(panel: pl.DataFrame, universe: dict[date, set[str]]) -> tuple[list[dict], dict]:
    rows = panel.sort(["symbol", "date"]).to_dicts()
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_symbol[row["symbol"]].append(row)

    trades: list[dict] = []
    stats = {
        "pattern_signals_in_universe": 0,\n        "signals_rejected_no_declining_channel": 0,
        "pattern_signals_excluded_action_gap": 0,
        "signals_with_entry_within_3_sessions": 0,
        "signals_expired_without_entry": 0,
    }
    for symbol, candles in by_symbol.items():
        for i in range(15, len(candles) - 3):
            prev, cur = candles[i - 1], candles[i]
            signal_date = cur["date"]
            if signal_date < START or signal_date > END:
                continue
            if symbol not in universe.get(signal_date, set()):
                continue
            if cur["_sid"] != prev["_sid"] + 1:
                continue
            # Full-range bullish engulfing: bullish signal candle covers the
            # entire prior candle, including both wicks.
            if not (cur["close"] > cur["open"]):
                continue
            if not (cur["open"] <= prev["low"] and cur["close"] >= prev["high"]):
                continue

            stats["pattern_signals_in_universe"] += 1
            if not has_declining_channel(candles, i, lookback=15):
                stats["signals_rejected_no_declining_channel"] += 1
                continue
            if prev["_action_gap"] or cur["_action_gap"]:
                stats["pattern_signals_excluded_action_gap"] += 1
                continue

            buy_price = float(prev["open"])
            stop_price = float(prev["low"])
            # Limit order remains active for D+1, D+2 and D+3. A session
            # qualifies when its low reaches or passes the limit price.
            entry = None
            for offset in (1, 2, 3):
                candidate = candles[i + offset] if i + offset < len(candles) else None
                if candidate is None or candidate["_sid"] != cur["_sid"] + offset:
                    continue
                if candidate["_action_gap"]:
                    continue
                if candidate["low"] is not None and float(candidate["low"]) <= buy_price:
                    entry = candidate
                    break
            if entry is None:
                stats["signals_expired_without_entry"] += 1
                continue

            stats["signals_with_entry_within_3_sessions"] += 1
            entry_date = entry["date"]
            trade = {
                "symbol": symbol,
                "signal_date": signal_date,
                "entry_date": entry_date,
                "entry_price": buy_price,
                "entry_trigger_session_low": float(entry["low"]),
                "stop_loss": stop_price,
                "signal_open": float(cur["open"]),
                "signal_close": float(cur["close"]),
            }
            future = candles[candles.index(entry) : ]
            for h in HORIZONS:
                if len(future) < h:
                    trade[f"gross_return_{h}d"] = None
                    trade[f"net_return_{h}d"] = None
                    trade[f"exit_date_{h}d"] = None
                    trade[f"exit_price_{h}d"] = None
                    trade[f"exit_reason_{h}d"] = None
                    continue
                window = future[:h]
                if any(window[j]["_sid"] != entry["_sid"] + j for j in range(h)):
                    trade[f"gross_return_{h}d"] = None
                    trade[f"net_return_{h}d"] = None
                    trade[f"exit_date_{h}d"] = None
                    trade[f"exit_price_{h}d"] = None
                    trade[f"exit_reason_{h}d"] = None
                    continue
                if any(x["_action_gap"] for x in window):
                    trade[f"gross_return_{h}d"] = None
                    trade[f"net_return_{h}d"] = None
                    trade[f"exit_date_{h}d"] = None
                    trade[f"exit_price_{h}d"] = None
                    trade[f"exit_reason_{h}d"] = None
                    continue

                exit_px = float(window[-1]["close"])
                exit_day = window[-1]["date"]
                exit_reason = "time_exit"
                # Stop-market approximation: a gap below the stop fills at
                # the open; an intraday touch fills at the stop. If the stop
                # is touched on entry day, assume it occurs after entry
                # (conservative because daily OHLC cannot reveal path order).
                for candle in window:
                    if candle["open"] is not None and float(candle["open"]) <= stop_price:
                        exit_px = float(candle["open"])
                        exit_day = candle["date"]
                        exit_reason = "stop_gap"
                        break
                    if candle["low"] is not None and float(candle["low"]) <= stop_price:
                        exit_px = stop_price
                        exit_day = candle["date"]
                        exit_reason = "stop_loss"
                        break

                if exit_px <= 0:
                    continue
                gross = exit_px / buy_price - 1
                shares = max(1, math.floor(CAPITAL_PER_TRADE / buy_price))
                actual_value = shares * buy_price
                exit_value = shares * exit_px
                buy_cost = costs.order_charges(actual_value, "buy", RATE_CARD).total
                sell_cost = costs.order_charges(exit_value, "sell", RATE_CARD).total
                slip_cost = actual_value * 0.0005 + exit_value * 0.0005
                net_pnl = (exit_value - actual_value) - buy_cost - sell_cost - slip_cost
                trade[f"gross_return_{h}d"] = gross
                trade[f"net_return_{h}d"] = net_pnl / actual_value
                trade[f"exit_date_{h}d"] = exit_day
                trade[f"exit_price_{h}d"] = exit_px
                trade[f"exit_reason_{h}d"] = exit_reason
            trades.append(trade)
    return trades, stats

def summarize(trades: list[dict]) -> list[dict]:
    summary = []
    for h in HORIZONS:
        key = f"net_return_{h}d"
        vals = [float(t[key]) for t in trades if t.get(key) is not None]
        gross = [float(t[f"gross_return_{h}d"]) for t in trades if t.get(key) is not None]
        wins = [v for v in vals if v > 0]
        losses = [v for v in vals if v < 0]
        profit_factor = sum(wins) / abs(sum(losses)) if losses else None
        summary.append({
            "holding_sessions": h,
            "trades": len(vals),
            "win_rate": len(wins) / len(vals) if vals else None,
            "avg_gross_return": sum(gross) / len(gross) if gross else None,
            "avg_net_return": sum(vals) / len(vals) if vals else None,
            "median_net_return": sorted(vals)[len(vals)//2] if vals else None,
            "profit_factor": profit_factor,
            "best_net_return": max(vals) if vals else None,
            "worst_net_return": min(vals) if vals else None,
        })
    return summary


def main() -> None:
    global RATE_CARD
    RATE_CARD = costs.load_rate_cards(ROOT / "config/costs.yaml")["delivery"]
    panel, data_info = load_panel()
    universe = point_in_time_universe(panel)
    trades, signal_info = build_trades(panel, universe)
    summary = summarize(trades)

    out = ROOT / "research" / "bullish-engulfing"
    out.mkdir(parents=True, exist_ok=True)
    # Dates to strings for CSV/JSON serialization.
    for t in trades:
        for k, v in list(t.items()):
            if isinstance(v, date):
                t[k] = v.isoformat()
    with (out / "trades.csv").open("w", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=list(trades[0]) if trades else ["symbol"])
        writer.writeheader()
        writer.writerows(trades)
    report = {
        "strategy": "declining_channel_then_daily_bullish_engulfing_full_range_limit_entry",
        "definition": "15-session declining channel (negative OLS slopes for both highs and lows, excluding signal candle), then bullish candle with current open <= previous low and current close >= previous high",
        "entry": "limit buy at previous candle open, active for three trading sessions after signal; entry if session low <= limit",
        "exit": "stop at previous candle low (gap-through fills at open; intraday touch at stop); otherwise close after N sessions",
        "universe": "point-in-time top 300 NSE EQ by trailing 20-session median turnover, monthly; existing ETF exclusions",
        "period_requested": {"start": str(START), "end": "2026-12-13"},
        "period_tested": {"start": str(START), "end": str(END)},
        "declining_channel": "15 complete sessions immediately before signal; OLS slopes of daily highs and lows must both be negative",\n        "entry_window_sessions": 3,\n        "stop_loss_rule": "previous candle low; gap-through fills at session open, intraday touch at stop",\n        "intraday_path_assumption": "If stop is touched on entry session, assume entry happened first and stop second; conservative because daily OHLC does not reveal intraday order.",\n        "capital_per_event": CAPITAL_PER_TRADE,
        "costs": "repository delivery rate card + 5 bps one-way spread proxy; no market-impact estimate",
        "corporate_actions": "No action factor feed in checkout. Signal candles and holding windows crossing >0.5% PREV_CLOSE/prior-close discontinuities or >20% open/close vs PREV_CLOSE jumps excluded; this is a conservative data-quality proxy, not full adjustment.",
        "data": data_info,
        "signal_diagnostics": signal_info,
        "summary": summary,
    }
    (out / "report.json").write_text(json.dumps(report, indent=2, default=str))
    print(json.dumps(report, indent=2, default=str))


if __name__ == "__main__":
    main()
