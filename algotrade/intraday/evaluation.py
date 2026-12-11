"""Forward outcomes, costs and event-study statistics (spec §5/§7)."""
from __future__ import annotations

import numpy as np
import polars as pl
import yaml

from algotrade.intraday.config import BreakoutConfig


from functools import lru_cache


@lru_cache(maxsize=4)
def _cost_card(costs_path: str) -> dict:
    return yaml.safe_load(open(costs_path).read())["intraday"]


def round_trip_cost_bps(entry_price: float, exit_price: float,
                        cfg: BreakoutConfig, costs_path: str = "config/costs.yaml") -> float:
    """Explicit intraday round-trip cost in bps of entry notional (long basis:
    buy at entry_price, sell at exit_price)."""
    card = _cost_card(costs_path)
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
    # last bar close per session_idx (square-off fallback)
    last_close = {}
    for si, c in zip(sess_arr.tolist(), closes.tolist()):
        last_close[si] = c
    # minute path per session: square-off exit + suffix extrema for MFE/MAE
    m = minutes.with_columns(
        (pl.col("ts").dt.hour().cast(pl.Int32) * 60
         + pl.col("ts").dt.minute().cast(pl.Int32)).alias("mod"))
    by_session = {}
    for (sess,), g in m.group_by(["session"], maintain_order=True):
        g = g.sort("mod")
        mod = g["mod"].to_numpy()
        mh = g["q_high"].to_numpy()
        ml = g["q_low"].to_numpy()
        mc = g["q_close"].to_numpy()
        exit_px = None
        hit = np.where(mod == 15 * 60 + 24)[0]
        if len(hit):
            exit_px = float(mc[hit[0]])
        keep = mod < 15 * 60 + 25
        mod_k, mh_k, ml_k = mod[keep], mh[keep], ml[keep]
        if len(mod_k):
            suf_hi = np.maximum.accumulate(mh_k[::-1])[::-1]
            suf_lo = np.minimum.accumulate(ml_k[::-1])[::-1]
        else:
            suf_hi = suf_lo = mh_k
        by_session[sess] = (mod_k, suf_hi, suf_lo, exit_px)
    ev_cols = {c: events[c].to_list() for c in events.columns}
    n_ev = events.height
    entry_pos = np.array(ev_cols["_bar_pos"], dtype=np.int64) + 1
    entry = np.array(ev_cols["entry_open"], dtype=float)
    sign = np.where(np.array(ev_cols["direction"]) == "long", 1.0, -1.0)
    sess_ev = np.array(ev_cols["session_idx"], dtype=np.int64)
    ret_sq = np.empty(n_ev)
    mfe_sq = np.full(n_ev, np.nan)
    mae_sq = np.full(n_ev, np.nan)
    cost = np.empty(n_ev)
    rets = {}
    for h in cfg.horizons_bars:
        j = entry_pos + h - 1
        ok = (j < len(closes)) & (sess_arr[np.minimum(j, len(closes) - 1)] == sess_ev)
        r = np.full(n_ev, np.nan)
        r[ok] = sign[ok] * (closes[j[ok]] / entry[ok] - 1)
        rets[h] = r
    for i in range(n_ev):
        sess = ev_cols["session"][i]
        mod_k, suf_hi, suf_lo, exit_px = by_session.get(sess, (None, None, None, None))
        if exit_px is None:
            exit_px = last_close[sess_ev[i]]
        ret_sq[i] = sign[i] * (exit_px / entry[i] - 1)
        if mod_k is not None and len(mod_k):
            bs = ev_cols["bar_start"][i]
            entry_mod = int(bs[:2]) * 60 + int(bs[3:]) + 15
            i0 = int(np.searchsorted(mod_k, entry_mod))
            if i0 < len(mod_k):
                hi, lo = float(suf_hi[i0]), float(suf_lo[i0])
                if sign[i] > 0:
                    mfe_sq[i], mae_sq[i] = hi / entry[i] - 1, lo / entry[i] - 1
                else:
                    mfe_sq[i], mae_sq[i] = 1 - lo / entry[i], 1 - hi / entry[i]
        if sign[i] > 0:
            cost[i] = round_trip_cost_bps(entry[i], exit_px, cfg, costs_path)
        else:
            cost[i] = round_trip_cost_bps(exit_px, entry[i], cfg, costs_path) * (exit_px / entry[i])
    out = events.with_columns(
        pl.Series("ret_sq", ret_sq),
        pl.Series("mfe_sq", [None if np.isnan(x) else x for x in mfe_sq]),
        pl.Series("mae_sq", [None if np.isnan(x) else x for x in mae_sq]),
        pl.Series("cost_bps", cost),
    )
    for h in list(cfg.horizons_bars):
        r = rets[h]
        out = out.with_columns(
            pl.Series(f"ret_{h}", [None if np.isnan(x) else x for x in r]),
            pl.Series(f"net_{h}_liquid",
                      [None if np.isnan(x) else x - (c + 8.0) / 1e4 for x, c in zip(r, cost)]),
            pl.Series(f"net_{h}_mid",
                      [None if np.isnan(x) else x - (c + 20.0) / 1e4 for x, c in zip(r, cost)]),
        )
    out = out.with_columns(
        pl.Series("net_sq_liquid", ret_sq - (cost + 8.0) / 1e4),
        pl.Series("net_sq_mid", ret_sq - (cost + 20.0) / 1e4),
    )
    return out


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
