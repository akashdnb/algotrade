"""Research-only implementation of the previous-day liquidity breakout video rules.

This module is intentionally isolated from the production portfolio engine.
It reads public 1-minute GOLDBEES candles from a Hugging Face Parquet dataset.
"""
from __future__ import annotations

import argparse
import json
import io
from dataclasses import asdict, dataclass
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Literal
from zoneinfo import ZoneInfo

import duckdb
import pandas as pd
import requests

REPO = Path(__file__).resolve().parents[2]
IST = ZoneInfo("Asia/Kolkata")
DATASET = "Pavanksudnc/indian-stock-market-minute-data"
SHARD_URL = (
    "https://huggingface.co/datasets/" + DATASET
    + "/resolve/main/minute/train-00002.parquet"
)
SOURCE_README = "https://huggingface.co/datasets/" + DATASET
CALENDAR_URL = "https://huggingface.co/datasets/" + DATASET + "/resolve/main/calendar.csv"
SYMBOL = "GOLDBEES"


@dataclass(frozen=True)
class Config:
    start: date
    end: date
    max_attempts_per_day: int = 3
    max_full_stops_per_day: int = 2
    first_target_fraction: float = 0.80
    runner_fraction: float = 0.20
    cost_bps_per_side: float = 5.0
    pivot_left: int = 2
    pivot_right: int = 2
    square_off: time = time(15, 29)


@dataclass
class Trade:
    session: str
    side: Literal["long", "short"]
    attempt: int
    boundary: str
    boundary_price: float
    confirmation_time: str
    entry_time: str
    entry: float
    stop: float
    first_target: float | None
    target_source: str
    exit_time: str
    exit_price: float
    exit_reason: str
    first_target_hit: bool
    runner_exit_price: float | None
    gross_pnl_per_share: float
    costs_per_share: float
    net_pnl_per_share: float
    initial_risk_per_share: float
    gross_r: float
    net_r: float


def load_public_minutes(start: date, end: date) -> tuple[pd.DataFrame, dict]:
    """Read only GOLDBEES rows from the public, symbol-sorted Parquet shard."""
    con = duckdb.connect()
    try:
        con.execute("INSTALL httpfs; LOAD httpfs;")
        q = f"""
            SELECT
              timestamp AT TIME ZONE 'Asia/Kolkata' AS ts,
              open, high, low, close, volume
            FROM read_parquet('{SHARD_URL}')
            WHERE symbol = '{SYMBOL}'
              AND timestamp >= TIMESTAMPTZ '{(start - timedelta(days=14)).isoformat()} 00:00:00+00'
              AND timestamp < TIMESTAMPTZ '{(end + timedelta(days=2)).isoformat()} 00:00:00+00'
            ORDER BY timestamp
        """
        df = con.execute(q).df()
    finally:
        con.close()
    if df.empty:
        raise RuntimeError("Public dataset returned no GOLDBEES rows for the requested range")
    df["ts"] = pd.to_datetime(df["ts"])
    if df["ts"].dt.tz is None:
        df["ts"] = df["ts"].dt.tz_localize(IST)
    else:
        df["ts"] = df["ts"].dt.tz_convert(IST)
    df["session"] = df["ts"].dt.date
    df = df[
        (df["ts"].dt.time >= time(9, 15))
        & (df["ts"].dt.time <= time(15, 29))
    ].copy()
    meta = {
        "source": SOURCE_README,
        "source_file": "minute/train-00002.parquet",
        "source_symbol": SYMBOL,
        "source_timezone": "UTC (converted to Asia/Kolkata)",
        "source_max_timestamp_ist": df["ts"].max().isoformat(),
        "rows_loaded": int(len(df)),
        "source_note": "Dataset README says minute history refreshed monthly; GOLDBEES symbol metadata ends 2026-11-13.",
    }
    return df.sort_values("ts").reset_index(drop=True), meta


def daily_levels(minutes: pd.DataFrame) -> dict[date, tuple[float, float]]:
    daily = minutes.groupby("session").agg(day_high=("high", "max"), day_low=("low", "min"))
    return {d: (float(r.day_high), float(r.day_low)) for d, r in daily.iterrows()}


def confirmed_pivots(day: pd.DataFrame, upto: int, left: int = 2, right: int = 2):
    """Pivots known by `upto`; right-side confirmation bars must already exist."""
    highs: list[float] = []
    lows: list[float] = []
    for p in range(left, max(left, upto - right)):
        window = day.iloc[p-left:p+right+1]
        if len(window) != left + right + 1:
            continue
        h = float(day.iloc[p].high)
        l = float(day.iloc[p].low)
        if h >= float(window.high.max()) and (window.high == h).sum() == 1:
            highs.append(h)
        if l <= float(window.low.min()) and (window.low == l).sum() == 1:
            lows.append(l)
    return highs, lows


def _fill_trigger(row, trigger: float, side: str) -> float:
    # Stop-entry fills at the open when the next bar gaps through the trigger.
    if side == "long":
        return max(float(row.open), trigger)
    return min(float(row.open), trigger)


def _find_signal(day: pd.DataFrame, start_i: int, prev_high: float, prev_low: float):
    """Find the next first-confirmation/next-bar-break signal without lookahead."""
    upper_cross_i = next((i for i in range(start_i) if float(day.iloc[i].high) >= prev_high), None)
    lower_cross_i = next((i for i in range(start_i) if float(day.iloc[i].low) <= prev_low), None)
    # If both daily boundaries are first crossed by the same minute candle, OHLC
    # cannot tell which came first; suppress both rather than inventing sequence.
    ambiguous = upper_cross_i is not None and upper_cross_i == lower_cross_i
    if ambiguous:
        return None
    for i in range(start_i, len(day) - 1):
        bar = day.iloc[i]
        if upper_cross_i is None and float(bar.high) >= prev_high:
            upper_cross_i = i
        if lower_cross_i is None and float(bar.low) <= prev_low:
            lower_cross_i = i
        if upper_cross_i is not None and upper_cross_i == lower_cross_i:
            return None
        if upper_cross_i is not None and i >= upper_cross_i and float(bar.close) < float(bar.open):
            nxt = day.iloc[i + 1]
            trigger = float(bar.low)
            if float(nxt.low) <= trigger:
                entry = _fill_trigger(nxt, trigger, "short")
                if entry < float(bar.high):
                    return i, i + 1, "short", prev_high, entry, float(bar.high)
        if lower_cross_i is not None and i >= lower_cross_i and float(bar.close) > float(bar.open):
            nxt = day.iloc[i + 1]
            trigger = float(bar.high)
            if float(nxt.high) >= trigger:
                entry = _fill_trigger(nxt, trigger, "long")
                if entry > float(bar.low):
                    return i, i + 1, "long", prev_low, entry, float(bar.low)
    return None


def _target_for(side: str, entry: float, day: pd.DataFrame, entry_i: int, cfg: Config):
    highs, lows = confirmed_pivots(day, entry_i, cfg.pivot_left, cfg.pivot_right)
    if side == "long":
        candidates = [x for x in highs if x > entry]
        return (min(candidates), "prior_confirmed_swing_high") if candidates else (None, "no_confirmed_swing")
    candidates = [x for x in lows if x < entry]
    return (max(candidates), "prior_confirmed_swing_low") if candidates else (None, "no_confirmed_swing")


def _manage_trade(day: pd.DataFrame, entry_i: int, side: str, entry: float, stop: float,
                  target: float | None, cfg: Config):
    direction = 1.0 if side == "long" else -1.0
    first_hit = False
    first_exit = None
    exit_reason = "eod"
    exit_time = day.iloc[-1].ts
    exit_price = float(day.iloc[-1].close)
    runner_exit = None
    # The video says majority exits at the first swing and the runner's stop is
    # moved to cost-to-cost after a partial profit. We operationalise 80/20.
    entry_bar = day.iloc[entry_i]
    entry_stop_hit = (
        float(entry_bar.low) <= stop if side == "long" else float(entry_bar.high) >= stop
    )
    if entry_stop_hit:
        return entry_bar.ts, stop, "stop_loss_entry_bar_conservative", False, None
    for j in range(entry_i + 1, len(day)):
        bar = day.iloc[j]
        stop_now = entry if first_hit else stop
        stop_hit = float(bar.low) <= stop_now if side == "long" else float(bar.high) >= stop_now
        target_hit = target is not None and (
            float(bar.high) >= target if side == "long" else float(bar.low) <= target
        )
        if stop_hit and target_hit:
            # Conservative OHLC ambiguity rule: assume stop was hit first.
            if not first_hit:
                exit_reason, exit_time, exit_price = "stop_same_bar_as_target_conservative", bar.ts, stop
                return exit_time, exit_price, exit_reason, False, None
            exit_reason, exit_time, exit_price = "runner_breakeven_stop", bar.ts, entry
            runner_exit = entry
            break
        if stop_hit:
            if first_hit:
                runner_exit = stop_now
                exit_reason = "runner_breakeven_stop"
            else:
                exit_reason = "stop_loss"
            exit_time, exit_price = bar.ts, stop_now
            break
        if target_hit and not first_hit:
            first_hit = True
            first_exit = target
            # The 80% is realised here; the remaining 20% runs with stop at entry.
            continue
    return exit_time, exit_price, exit_reason, first_hit, (first_exit if first_hit else runner_exit)


def run_backtest(minutes: pd.DataFrame, cfg: Config) -> tuple[pd.DataFrame, dict]:
    levels = daily_levels(minutes)
    sessions = sorted(d for d in levels if cfg.start <= d <= cfg.end)
    all_days = sorted(levels)
    previous = {d: all_days[i-1] for i, d in enumerate(all_days) if i > 0}
    trades: list[dict] = []
    skipped_no_prev = 0
    for session in sessions:
        if session not in previous:
            skipped_no_prev += 1
            continue
        day = minutes[minutes.session == session].sort_values("ts").reset_index(drop=True)
        if len(day) < 20:
            continue
        prev_high, prev_low = levels[previous[session]]
        cursor = 0
        attempts = 0
        full_stops = 0
        while attempts < cfg.max_attempts_per_day and full_stops < cfg.max_full_stops_per_day:
            signal = _find_signal(day, cursor, prev_high, prev_low)
            if signal is None:
                break
            conf_i, entry_i, side, boundary, entry, stop = signal
            risk = abs(entry - stop)
            if risk <= 0:
                cursor = entry_i + 1
                continue
            target, target_source = _target_for(side, entry, day, entry_i, cfg)
            exit_time, exit_price, exit_reason, target_hit, partial_price = _manage_trade(
                day, entry_i, side, entry, stop, target, cfg
            )
            # 80% at T1, 20% at EOD/runner exit. If no swing exists, full size exits EOD.
            if target_hit and target is not None:
                pnl_first = cfg.first_target_fraction * (target - entry) * (1 if side == "long" else -1)
                runner_px = float(exit_price)
                pnl_runner = cfg.runner_fraction * (runner_px - entry) * (1 if side == "long" else -1)
                gross = pnl_first + pnl_runner
                exit_label = exit_reason + "+partial_target"
            else:
                runner_px = None
                gross = (exit_price - entry) * (1 if side == "long" else -1)
                exit_label = exit_reason
            weighted_exit_notional = (
                cfg.first_target_fraction * float(target) + cfg.runner_fraction * float(runner_px)
                if target_hit and target is not None and runner_px is not None
                else float(exit_price)
            )
            cost = (entry + weighted_exit_notional) * cfg.cost_bps_per_side / 10000.0
            net = gross - cost
            gross_r = gross / risk
            net_r = net / risk
            attempts += 1
            if exit_reason.startswith("stop_loss") or exit_reason.startswith("stop_same_bar"):
                full_stops += 1
            trades.append(asdict(Trade(
                session=str(session), side=side, attempt=attempts,
                boundary="previous_day_high" if side == "short" else "previous_day_low",
                boundary_price=float(boundary), confirmation_time=str(day.iloc[conf_i].ts),
                entry_time=str(day.iloc[entry_i].ts), entry=entry, stop=stop,
                first_target=target, target_source=target_source,
                exit_time=str(exit_time), exit_price=float(exit_price), exit_reason=exit_label,
                first_target_hit=bool(target_hit), runner_exit_price=runner_px,
                gross_pnl_per_share=float(gross), costs_per_share=float(cost),
                net_pnl_per_share=float(net), initial_risk_per_share=float(risk),
                gross_r=float(gross_r), net_r=float(net_r),
            )))
            # Continue after the trade has fully closed; no overlapping positions.
            try:
                cursor = int(day.index[day.ts == exit_time][0]) + 1
            except (IndexError, KeyError):
                break
    df = pd.DataFrame(trades)
    summary = summarize(df, len(sessions), skipped_no_prev)
    summary["cost_bps_per_side"] = float(cfg.cost_bps_per_side)
    return df, summary


def summarize(trades: pd.DataFrame, sessions: int, skipped_no_prev: int = 0) -> dict:
    if trades.empty:
        return {"sessions": sessions, "trades": 0, "skipped_no_previous_session": skipped_no_prev}
    wins = trades[trades.net_r > 0]
    losses = trades[trades.net_r < 0]
    gross_profit = float(trades.loc[trades.net_r > 0, "net_r"].sum())
    gross_loss = float(-trades.loc[trades.net_r < 0, "net_r"].sum())
    daily = trades.groupby("session").net_r.sum()
    equity = daily.cumsum()
    peak = equity.cummax()
    drawdown = equity - peak
    return {
        "sessions": int(sessions), "trades": int(len(trades)),
        "long_trades": int((trades.side == "long").sum()),
        "short_trades": int((trades.side == "short").sum()),
        "wins": int(len(wins)), "losses": int(len(losses)),
        "win_rate": float(len(wins) / len(trades)),
        "gross_win_rate": float((trades.gross_r > 0).mean()),
        "gross_total_r": float(trades.gross_r.sum()),
        "avg_gross_r": float(trades.gross_r.mean()),
        "total_costs_per_share_sum": float(trades.costs_per_share.sum()),
        "total_cost_drag_r": float((trades.gross_r - trades.net_r).sum()),
        "net_total_r": float(trades.net_r.sum()),
        "avg_net_r": float(trades.net_r.mean()),
        "by_side": {
            side: {
                "trades": int((trades.side == side).sum()),
                "gross_total_r": float(trades.loc[trades.side == side, "gross_r"].sum()),
                "gross_win_rate": float((trades.loc[trades.side == side, "gross_r"] > 0).mean()),
                "net_total_r": float(trades.loc[trades.side == side, "net_r"].sum()),
                "avg_net_r": float(trades.loc[trades.side == side, "net_r"].mean()),
            }
            for side in ("long", "short") if (trades.side == side).any()
        },
        "median_net_r": float(trades.net_r.median()),
        "profit_factor": float(gross_profit / gross_loss) if gross_loss else None,
        "max_daily_drawdown_r": float(drawdown.min()),
        "avg_trades_per_session": float(len(trades) / sessions) if sessions else 0.0,
        "cost_bps_per_side": float(trades.attrs.get("cost_bps_per_side", 5.0)),
        "skipped_no_previous_session": int(skipped_no_prev),
        "net_positive_sessions": int((daily > 0).sum()),
        "net_negative_sessions": int((daily < 0).sum()),
    }


def source_window_coverage(start: date, end: date, observed_sessions: set[date]) -> dict:
    response = requests.get(CALENDAR_URL, timeout=30)
    response.raise_for_status()
    calendar = pd.read_csv(io.BytesIO(response.content), parse_dates=["date"])
    exchange_sessions = {ts.date() for ts in calendar["date"]}
    expected = sorted(d for d in exchange_sessions if start <= d <= end)
    missing = sorted(set(expected) - observed_sessions)
    # A weekend end date is covered by the last weekday, not by Saturday/Sunday.
    expected_end = end
    while expected_end.weekday() >= 5:
        expected_end -= timedelta(days=1)
    calendar_through = max(exchange_sessions) if exchange_sessions else None
    return {
        "calendar_source": CALENDAR_URL,
        "calendar_coverage_through": str(calendar_through) if calendar_through else None,
        "expected_sessions_in_known_calendar": len(expected),
        "observed_sessions": len(observed_sessions),
        "missing_sessions_in_known_calendar": [str(d) for d in missing],
        "expected_last_weekday": str(expected_end),
        "calendar_covers_requested_end": bool(calendar_through and calendar_through >= expected_end),
    }


def main() -> int:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--start", type=date.fromisoformat, default=date(2026, 10, 14))
    p.add_argument("--end", type=date.fromisoformat, default=date(2026, 11, 13))
    p.add_argument("--cost-bps-per-side", type=float, default=5.0)
    p.add_argument("--out", type=Path, default=REPO / "reports/research/goldbees_liquidity")
    args = p.parse_args()
    cfg = Config(start=args.start, end=args.end, cost_bps_per_side=args.cost_bps_per_side)
    minutes, source = load_public_minutes(cfg.start, cfg.end)
    available_end = pd.Timestamp(minutes.ts.max()).date()
    observed_sessions = {d for d in minutes.session.unique() if cfg.start <= d <= cfg.end}
    coverage = source_window_coverage(cfg.start, cfg.end, observed_sessions)
    complete = (
        available_end >= date.fromisoformat(coverage["expected_last_weekday"])
        and coverage["calendar_covers_requested_end"]
        and not coverage["missing_sessions_in_known_calendar"]
    )
    trades, summary = run_backtest(minutes, cfg)
    summary.update({
        "instrument": SYMBOL, "exchange": "NSE", "timeframe": "1-minute",
        "requested_start": str(cfg.start), "requested_end": str(cfg.end),
        "data_available_through": str(available_end),
        "requested_window_complete": bool(complete),
        "coverage_check": coverage,
        "data_source": source,
        "rules": {
            "previous_day_high_low": "previous completed session from minute OHLC",
            "short": "after previous-day high is swept, first bearish candle; enter on next candle low break",
            "long": "after previous-day low is swept, first bullish candle; enter on next candle high break",
            "stop": "opposite extreme of confirmation candle",
            "first_target": "nearest confirmed 2-left/2-right intraday pivot known at entry",
            "partial_exit": "80% at first target; remaining 20% held to EOD or breakeven stop",
            "daily_limits": "maximum 3 attempts and stop after 2 full stop-losses",
            "execution": "intraday only; no position carried overnight; short side simulated",
            "cost_assumption": f"{cfg.cost_bps_per_side:g} bps per side, applied to entry and weighted exit notional; approximate all-in sensitivity input, not broker quote",
            "same_bar_ambiguity": "conservative stop-first if stop and target occur in same 1-minute bar",
        },
    })
    args.out.mkdir(parents=True, exist_ok=True)
    trades.to_csv(args.out / "trades.csv", index=False)
    (args.out / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
    print(json.dumps(summary, indent=2, default=str))
    return 0 if complete else 2


if __name__ == "__main__":
    raise SystemExit(main())
