#!/usr/bin/env python
"""Event-study backtest for a daily bullish-engulfing signal.

Signal at close(D); enter at open(D+1); exit at close after N full sessions.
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


def build_trades(panel: pl.DataFrame, universe: dict[date, set[str]]) -> tuple[list[dict], dict]:
    rows = panel.sort(["symbol", "date"]).to_dicts()
    by_symbol: dict[str, list[dict]] = defaultdict(list)
    for row in rows:
        by_symbol[row["symbol"]].append(row)

    trades: list[dict] = []
    stats = {"pattern_signals_in_universe": 0, "pattern_signals_excluded_action_gap": 0}
    for symbol, candles in by_symbol.items():
        for i in range(1, len(candles) - 1):
            prev, cur = candles[i - 1], candles[i]
            signal_date = cur["date"]
            if signal_date < START or signal_date > END:
                continue
            if symbol not in universe.get(signal_date, set()):
                continue
            # Prior candle bearish, signal candle bullish; real body engulfs.
            if cur["_sid"] != prev["_sid"] + 1:
                continue
            if not (prev["close"] < prev["open"] and cur["close"] > cur["open"]):
                continue
            if not (cur["open"] <= prev["close"] and cur["close"] >= prev["open"]):
                continue
            stats["pattern_signals_in_universe"] += 1
            # A corporate-action adjustment or bad-data discontinuity on either
            # candle invalidates the raw-price body comparison.
            if prev["_action_gap"] or cur["_action_gap"]:
                stats["pattern_signals_excluded_action_gap"] += 1
                continue
            future = candles[i + 1 : i + 1 + max(HORIZONS)]
            if not future or future[0]["_sid"] != cur["_sid"] + 1 or future[0]["open"] is None or future[0]["open"] <= 0:
                continue
            entry = float(future[0]["open"])
            trade = {
                "symbol": symbol,
                "signal_date": signal_date,
                "entry_date": future[0]["date"],
                "entry_open": entry,
                "signal_open": float(cur["open"]),
                "signal_close": float(cur["close"]),
            }
            for h in HORIZONS:
                if len(future) < h:
                    trade[f"gross_return_{h}d"] = None
                    trade[f"net_return_{h}d"] = None
                    trade[f"exit_date_{h}d"] = None
                    continue
                window = future[:h]
                # Require one row per market session; do not jump suspensions or
                # missing bhavcopies and book a multi-session move as one horizon.
                if any(window[j]["_sid"] != cur["_sid"] + j + 1 for j in range(h)):
                    trade[f"gross_return_{h}d"] = None
                    trade[f"net_return_{h}d"] = None
                    trade[f"exit_date_{h}d"] = None
                    continue
                # Do not compound through an ex-date/split discontinuity.
                if any(x["_action_gap"] for x in window):
                    trade[f"gross_return_{h}d"] = None
                    trade[f"net_return_{h}d"] = None
                    trade[f"exit_date_{h}d"] = None
                    continue
                exit_px = float(window[-1]["close"])
                if exit_px <= 0:
                    continue
                gross = exit_px / entry - 1
                notional = CAPITAL_PER_TRADE
                shares = max(1, math.floor(notional / entry))
                actual_value = shares * entry
                exit_value = shares * exit_px
                card = RATE_CARD
                buy_cost = costs.order_charges(actual_value, "buy", card).total
                sell_cost = costs.order_charges(exit_value, "sell", card).total
                # Mid-tier half-spread is 5 bps each way. The archive has no
                # quote spread history; use this transparent conservative proxy.
                slip_cost = actual_value * 0.0005 + exit_value * 0.0005
                net_pnl = (exit_value - actual_value) - buy_cost - sell_cost - slip_cost
                trade[f"gross_return_{h}d"] = gross
                trade[f"net_return_{h}d"] = net_pnl / actual_value
                trade[f"exit_date_{h}d"] = window[-1]["date"]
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
        "strategy": "daily_bullish_engulfing_body_only",
        "definition": "previous candle bearish; current candle bullish; current real body engulfs previous real body (inclusive boundaries)",
        "entry": "next trading session open",
        "exit": "close after N full trading sessions from entry",
        "universe": "point-in-time top 300 NSE EQ by trailing 20-session median turnover, monthly; existing ETF exclusions",
        "period_requested": {"start": str(START), "end": "2026-12-13"},
        "period_tested": {"start": str(START), "end": str(END)},
        "capital_per_event": CAPITAL_PER_TRADE,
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
