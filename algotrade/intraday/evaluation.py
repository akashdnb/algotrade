"""Forward outcomes, costs and event-study statistics (spec §5/§7)."""
from __future__ import annotations

import numpy as np
import polars as pl
import yaml

from algotrade.intraday.config import BreakoutConfig


def round_trip_cost_bps(entry_price: float, exit_price: float,
                        cfg: BreakoutConfig, costs_path: str = "config/costs.yaml") -> float:
    """Explicit intraday round-trip cost in bps of entry notional (long basis:
    buy at entry_price, sell at exit_price)."""
    card = yaml.safe_load(open(costs_path).read())["intraday"]
    n = cfg.notional_inr
    qty = n / entry_price
    buy_val, sell_val = n, qty * exit_price
    def brokerage(v): return min(card["brokerage_pct"] * v, card["brokerage_cap"])
    brok = brokerage(buy_val) + brokerage(sell_val)
    stt = card["stt_sell_pct"] * sell_val + card.get("stt_buy_pct", 0) * buy_val
    txn = card["txn_pct"] * (buy_val + sell_val)
    sebi = card["sebi_pct"] * (buy_val + sell_val)
    stamp = card["stamp_buy_pct"] * buy_val
    gst = card["gst_pct"] * (brok + txn + sebi)
    return (brok + stt + txn + sebi + stamp + gst) / n * 1e4


def evaluate_symbol_events(events: pl.DataFrame, bars: pl.DataFrame,
                           minutes: pl.DataFrame, cfg: BreakoutConfig,
                           costs_path: str = "config/costs.yaml") -> pl.DataFrame:
    """Attach outcomes for one symbol's events (numpy path, memory-light).

    minutes: PIT-adjusted minutes for the symbol (q_high/q_low/q_close, ts,
    session). Exit at 15:25 = 1m close of minute starting 15:24.
    """
    if events.is_empty():
        return events
    bars = bars.sort(["session_idx", "bar_idx"])
    closes = bars["close"].to_numpy()
    sess_arr = bars["session_idx"].to_numpy()
    # minute path indexed by (session, minute_of_day)
    m = minutes.with_columns(
        (pl.col("ts").dt.hour().cast(pl.Int32) * 60
         + pl.col("ts").dt.minute().cast(pl.Int32)).alias("mod"))
    by_session = {}
    for (sess,), g in m.group_by(["session"], maintain_order=True):
        by_session[sess] = (g["mod"].to_numpy(), g["q_high"].to_numpy(),
                            g["q_low"].to_numpy(), g["q_close"].to_numpy())
    out = []
    for ev in events.iter_rows(named=True):
        entry_pos = ev["_bar_pos"] + 1
        entry = ev["entry_open"]
        sign = 1.0 if ev["direction"] == "long" else -1.0
        sess = ev["session_idx"]
        row = dict(ev)
        mod, mh, ml, mc = by_session.get(ev["session"], (None,) * 4)
        exit_px = None
        if mod is not None:
            hit = np.where(mod == 15 * 60 + 24)[0]
            if len(hit):
                exit_px = float(mc[hit[0]])
        if exit_px is None:
            same = np.where(sess_arr == sess)[0]
            exit_px = float(closes[same[-1]])
        row["ret_sq"] = sign * (exit_px / entry - 1)
        mfe = mae = None
        if mod is not None:
            entry_mod = int(ev["bar_start"][:2]) * 60 + int(ev["bar_start"][3:]) + 15
            mask = (mod >= entry_mod) & (mod < 15 * 60 + 25)
            if mask.any():
                hi, lo = float(mh[mask].max()), float(ml[mask].min())
                if sign > 0:
                    mfe, mae = hi / entry - 1, lo / entry - 1
                else:
                    mfe, mae = 1 - lo / entry, 1 - hi / entry
        row["mfe_sq"], row["mae_sq"] = mfe, mae
        for h in cfg.horizons_bars:
            j = entry_pos + h - 1
            row[f"ret_{h}"] = (sign * (closes[j] / entry - 1)
                               if j < len(closes) and sess_arr[j] == sess else None)
        if ev["direction"] == "long":
            cost = round_trip_cost_bps(entry, exit_px, cfg, costs_path)
        else:
            cost = round_trip_cost_bps(exit_px, entry, cfg, costs_path) * (exit_px / entry)
        row["cost_bps"] = cost
        for h in list(cfg.horizons_bars) + ["sq"]:
            g_ret = row[f"ret_{h}"]
            row[f"net_{h}_liquid"] = None if g_ret is None else g_ret - (cost + 8.0) / 1e4
            row[f"net_{h}_mid"] = None if g_ret is None else g_ret - (cost + 20.0) / 1e4
        out.append(row)
    return pl.DataFrame(out)


def cluster_bootstrap_mean(values: np.ndarray, clusters: np.ndarray,
                           reps: int = 2000, seed: int = 20261211):
    v = np.asarray(values, dtype=float)
    ok = ~np.isnan(v)
    v, cl = v[ok], np.asarray(clusters)[ok]
    if len(v) == 0:
        return (np.nan, np.nan, np.nan, 0)
    uniq, inv = np.unique(cl, return_inverse=True)
    sums = np.bincount(inv, weights=v)
    cnts = np.bincount(inv)
    rng = np.random.default_rng(seed)
    G = len(uniq)
    boot = np.empty(reps)
    for r in range(reps):
        pick = rng.integers(0, G, G)
        boot[r] = sums[pick].sum() / cnts[pick].sum()
    return (float(v.mean()), float(np.percentile(boot, 2.5)),
            float(np.percentile(boot, 97.5)), int(len(v)))


def cluster_bootstrap_diff(v1: np.ndarray, c1: np.ndarray,
                           v2: np.ndarray, c2: np.ndarray,
                           reps: int = 2000, seed: int = 20261211):
    """Difference of means with joint cluster resampling (nested groups OK)."""
    def prep(v, c):
        v = np.asarray(v, dtype=float); ok = ~np.isnan(v)
        return v[ok], np.asarray(c)[ok]
    v1, c1 = prep(v1, c1); v2, c2 = prep(v2, c2)
    if len(v1) == 0 or len(v2) == 0:
        return (np.nan, np.nan, np.nan, np.nan)
    all_cl = np.unique(np.concatenate([c1, c2]))
    idx = {c: i for i, c in enumerate(all_cl)}
    i1 = np.array([idx[c] for c in c1]); i2 = np.array([idx[c] for c in c2])
    G = len(all_cl)
    s1 = np.bincount(i1, weights=v1, minlength=G); n1 = np.bincount(i1, minlength=G)
    s2 = np.bincount(i2, weights=v2, minlength=G); n2 = np.bincount(i2, minlength=G)
    diff = v1.mean() - v2.mean()
    rng = np.random.default_rng(seed)
    boot = np.empty(reps)
    for r in range(reps):
        pick = rng.integers(0, G, G)
        a, b = n1[pick].sum(), n2[pick].sum()
        boot[r] = (s1[pick].sum() / a - s2[pick].sum() / b) if a and b else np.nan
    boot = boot[~np.isnan(boot)]
    lo, hi = np.percentile(boot, [2.5, 97.5])
    p = 2 * min((boot <= 0).mean(), (boot >= 0).mean())
    return (float(diff), float(lo), float(hi), float(min(p, 1.0)))


def holm(pvals: list[float]) -> list[float]:
    m = len(pvals)
    order = np.argsort(pvals)
    adj = np.empty(m)
    running = 0.0
    for rank, i in enumerate(order):
        running = max(running, (m - rank) * pvals[i])
        adj[i] = min(running, 1.0)
    return adj.tolist()
