#!/usr/bin/env python3
"""H-OPT-1 Phase 2: development-set event study (spec §7).

Pre-registered design (config/trials.jsonl trials 10-12, registered
2026-12-11 before any outcome was computed):

- Dataset: development era only, 2021-01-01..2023-12-31, nearest-expiry
  (>=1 day) feature minutes. Holdout untouched.
- Primary outcome: spot forward return from episode minute t to t+60min,
  capped at 15:15 IST; episodes after 15:00 excluded from primary.
  Secondary: +15/+30/+120min, 60-min MFE/MAE.
- Episodes: signal minutes merged when <30 min apart; episode time and
  signal value from the first minute.
- H1 signal: raw_div_atm (premium up, spot down). Expected vacuous.
- H2 signal: resid3_atm >= development 90th percentile (frozen here from
  the development distribution and recorded in the output).
- H3: base-zone touch episodes (primary construct per user decision
  2026-12-11); signal = H2 definition at the touch minute.
- Inference: OLS with controls (IV level, 30-min IV change, drawdown
  from session high, time-of-day buckets, year fixed effects),
  cluster-robust (CR1) standard errors by trading date.
- Gates (spec §7.2): primary cluster-robust t >= 2.5 with positive
  effect; per-year point estimates positive in >=2 of 2021/2022/2023;
  removing the 5 largest positive signal outcomes keeps the mean > 0;
  robustness sign-consistency across threshold (80th/95th pct), horizon
  (30/120 min) and the ATM+1 strike variant.
"""

from __future__ import annotations

import argparse
import glob
import json
from pathlib import Path

import numpy as np
import pandas as pd

DEV_END = "2024-01-01"
EPISODE_GAP_MIN = 30
PRIMARY_HORIZON = 60
CUTOFF = "15:00"
CAP_TIME = "15:15"


def load_dev_minutes(data_dir: Path) -> pd.DataFrame:
    files = {Path(p).stem: p for p in glob.glob(str(data_dir / "features/NIFTY/*.parquet"))}
    expiries = sorted(files)
    frames = []
    for exp in expiries:
        f = pd.read_parquet(files[exp])
        f = f[f["timestamp"].dt.date.astype(str) < DEV_END]
        if f.empty:
            continue
        dates = f["timestamp"].dt.date.astype(str)
        keep = []
        for d in dates:
            later = [e for e in expiries if e > d]
            keep.append(bool(later) and later[0] == exp)
        frames.append(f[np.array(keep)])
    dev = pd.concat(frames).drop_duplicates("timestamp").sort_values("timestamp")
    return dev.reset_index(drop=True)


def add_forward_returns(dev: pd.DataFrame, spot: pd.DataFrame) -> pd.DataFrame:
    s = spot.set_index("timestamp")["close"].sort_index()
    out = dev.copy()
    ts = out["timestamp"]
    base = ts.map(s)
    out["spot_close"] = base
    for h in [15, 30, 60, 120]:
        target = ts + pd.Timedelta(minutes=h)
        cap = ts.dt.normalize() + pd.Timedelta(hours=15, minutes=15)
        target = pd.Series(np.minimum(target, cap), index=ts.index)
        fwd = target.map(s)
        out[f"fwd_{h}"] = (fwd / base - 1.0) * 10000.0  # bps
    # 60-min MFE/MAE in bps from spot minute closes
    mfe, mae = [], []
    s_idx = s.index
    pos = s_idx.searchsorted(ts)
    vals = s.to_numpy()
    for i, p in enumerate(pos):
        end = min(p + PRIMARY_HORIZON, len(vals))
        window = vals[p:end]
        if len(window) == 0 or not np.isfinite(base.iloc[i]):
            mfe.append(np.nan); mae.append(np.nan); continue
        mfe.append((window.max() / base.iloc[i] - 1) * 10000)
        mae.append((window.min() / base.iloc[i] - 1) * 10000)
    out["mfe_60"] = mfe
    out["mae_60"] = mae
    # controls
    out["date"] = ts.dt.date.astype(str)
    out["year"] = ts.dt.year
    out["minutes_since_open"] = ts.dt.hour * 60 + ts.dt.minute - (9 * 60 + 15)
    out["tod_bucket"] = pd.cut(
        out["minutes_since_open"], bins=[-1, 75, 195, 285, 375],
        labels=["0930", "1030", "1230", "1400"],
    ).astype(str)
    out["iv_chg_30"] = out.groupby("date")["iv_atm"].diff(30) * 100.0
    # drawdown from session high (spot closes)
    out["sess_high"] = out.groupby("date")["spot_close"].cummax()
    out["drawdown_pct"] = (out["spot_close"] / out["sess_high"] - 1.0) * 100.0
    return out


def episodes(dev: pd.DataFrame, mask: pd.Series) -> pd.DataFrame:
    sig = dev[mask.fillna(False)].copy()
    if sig.empty:
        return sig
    gaps = sig["timestamp"].diff().dt.total_seconds() / 60.0
    sig["episode"] = (gaps.isna() | (gaps >= EPISODE_GAP_MIN)).cumsum()
    return sig.groupby("episode").first().reset_index(drop=True)


def ols_cluster(y: np.ndarray, X: np.ndarray, clusters: np.ndarray):
    """OLS with CR1 cluster-robust covariance. Returns (beta, se, t)."""
    XtX_inv = np.linalg.pinv(X.T @ X)
    beta = XtX_inv @ (X.T @ y)
    resid = y - X @ beta
    meat = np.zeros((X.shape[1], X.shape[1]))
    for c in np.unique(clusters):
        idx = clusters == c
        score = X[idx].T @ resid[idx]
        meat += np.outer(score, score)
    G = len(np.unique(clusters))
    n, k = X.shape
    dof = (G / max(G - 1, 1)) * ((n - 1) / max(n - k, 1))
    cov = dof * XtX_inv @ meat @ XtX_inv
    se = np.sqrt(np.diag(cov))
    return beta, se, beta / se


def design(df: pd.DataFrame, signal_col: str) -> tuple[np.ndarray, list[str]]:
    cols = [np.ones(len(df)), df[signal_col].astype(float).to_numpy()]
    names = ["const", signal_col]
    for c in ["iv_atm", "iv_chg_30", "drawdown_pct"]:
        cols.append(df[c].astype(float).to_numpy())
        names.append(c)
    for b in ["1030", "1230", "1400"]:
        cols.append((df["tod_bucket"] == b).astype(float).to_numpy())
        names.append(f"tod_{b}")
    for yr in [2022, 2023]:
        cols.append((df["year"] == yr).astype(float).to_numpy())
        names.append(f"year_{yr}")
    return np.column_stack(cols), names


def run_test(sample: pd.DataFrame, signal_col: str, outcome: str = "fwd_60") -> dict:
    df = sample.dropna(subset=[outcome, "iv_atm", "iv_chg_30", "drawdown_pct"]).copy()
    df = df[df["timestamp"].dt.strftime("%H:%M") <= CUTOFF]
    X, names = design(df, signal_col)
    y = df[outcome].to_numpy(dtype=float)
    beta, se, t = ols_cluster(y, X, df["date"].to_numpy())
    i = names.index(signal_col)
    sig = df[df[signal_col].astype(bool)]
    result = {
        "n": int(len(df)), "n_signal": int(len(sig)),
        "coef_bps": float(beta[i]), "se": float(se[i]), "t": float(t[i]),
        "signal_mean_bps": float(sig[outcome].mean()) if len(sig) else None,
        "nonsignal_mean_bps": float(df[~df[signal_col].astype(bool)][outcome].mean()) if len(df) else None,
    }
    # per-year signal means
    result["per_year_signal_mean"] = {
        str(int(yr)): float(g[outcome].mean())
        for yr, g in sig.groupby("year")
    }
    # top-5 removal on signal outcomes
    if len(sig) > 5:
        trimmed = sig[outcome].sort_values().iloc[:-5]
        result["top5_removed_mean_bps"] = float(trimmed.mean())
    return result


def gate_verdict(res: dict) -> dict:
    years_pos = sum(1 for v in res["per_year_signal_mean"].values() if v > 0)
    return {
        "t_ge_2p5": bool(res["t"] >= 2.5),
        "coef_positive": bool(res["coef_bps"] > 0),
        "years_positive_ge2": bool(years_pos >= 2),
        "top5_removed_positive": bool(res.get("top5_removed_mean_bps", -1) > 0),
        "n_signal_ge100": bool(res["n_signal"] >= 100),
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data-dir", default="data/research/options_divergence")
    ap.add_argument("--out", default="reports/options_divergence/phase2_results.json")
    args = ap.parse_args()
    data_dir = Path(args.data_dir)

    dev = load_dev_minutes(data_dir)
    spot = pd.read_parquet(data_dir / "curated/spot/NIFTY.parquet")
    dev = add_forward_returns(dev, spot)
    print(f"dev minutes: {len(dev)}")

    thr90 = float(np.nanpercentile(dev["resid3_atm"], 90))
    thr80 = float(np.nanpercentile(dev["resid3_atm"], 80))
    thr95 = float(np.nanpercentile(dev["resid3_atm"], 95))
    thr90_p1 = float(np.nanpercentile(dev["resid3_atm_p1"], 90))
    print(f"frozen thresholds: resid3_atm 80/90/95 = {thr80:.4f}/{thr90:.4f}/{thr95:.4f}; atm_p1 90 = {thr90_p1:.4f}")

    results: dict = {"thresholds": {"resid3_atm_80": thr80, "resid3_atm_90": thr90,
                                    "resid3_atm_95": thr95, "resid3_atm_p1_90": thr90_p1}}

    # ---- H1: raw divergence episodes vs all non-signal episodes ----
    h1_eps = episodes(dev, dev["raw_div_atm"])
    h1_eps["signal"] = True
    # control pool: episodes of decline>=0.8% minutes without raw divergence
    dip_eps = episodes(dev, (dev["drawdown_pct"] <= -0.8) & (~dev["raw_div_atm"].fillna(False)))
    dip_eps["signal"] = False
    h1_sample = pd.concat([h1_eps, dip_eps]).sort_values("timestamp")
    results["H1_raw_divergence"] = run_test(h1_sample, "signal")
    results["H1_raw_divergence"]["gates"] = gate_verdict(results["H1_raw_divergence"])
    print("H1:", json.dumps(results["H1_raw_divergence"], indent=1))

    # ---- H2: resid3 top-decile episodes vs dip controls ----
    h2_eps = episodes(dev, dev["resid3_atm"] >= thr90)
    h2_eps["signal"] = True
    dip2 = episodes(dev, (dev["drawdown_pct"] <= -0.8) & (dev["resid3_atm"] < thr90))
    dip2["signal"] = False
    h2_sample = pd.concat([h2_eps, dip2]).sort_values("timestamp")
    results["H2_residual"] = run_test(h2_sample, "signal")
    results["H2_residual"]["gates"] = gate_verdict(results["H2_residual"])
    print("H2:", json.dumps(results["H2_residual"], indent=1))

    # ---- H3: base-zone touches, signal vs no signal ----
    touches = pd.read_parquet(data_dir / "features/zone_events_base.parquet")
    touches = touches[touches["date"] < DEV_END].copy()
    dev_idx = dev.set_index("timestamp")
    rows = []
    for r in touches.itertuples():
        if r.timestamp not in dev_idx.index:
            continue
        m = dev_idx.loc[r.timestamp]
        if isinstance(m, pd.DataFrame):
            m = m.iloc[0]
        rows.append({
            "timestamp": r.timestamp, "date": r.date, "year": int(r.date[:4]),
            "signal": bool(np.isfinite(m["resid3_atm"]) and m["resid3_atm"] >= thr90),
            "resid3_atm": float(m["resid3_atm"]), "resid3_atm_p1": float(m["resid3_atm_p1"]),
            "fwd_15": float(m["fwd_15"]), "fwd_30": float(m["fwd_30"]),
            "fwd_60": float(m["fwd_60"]), "fwd_120": float(m["fwd_120"]),
            "mfe_60": float(m["mfe_60"]), "mae_60": float(m["mae_60"]),
            "iv_atm": float(m["iv_atm"]), "iv_chg_30": float(m["iv_chg_30"]),
            "drawdown_pct": float(m["drawdown_pct"]),
            "tod_bucket": str(m["tod_bucket"]),
            "zone_low": float(r.zone_low), "zone_high": float(r.zone_high),
            "spot_close": float(m["spot_close"]),
        })
    h3 = pd.DataFrame(rows)
    results["H3_zone_interaction"] = run_test(h3, "signal")
    results["H3_zone_interaction"]["gates"] = gate_verdict(results["H3_zone_interaction"])
    print("H3:", json.dumps(results["H3_zone_interaction"], indent=1))

    # ---- Robustness suite ----
    rob = {}
    for label, thr in [("thr80", thr80), ("thr95", thr95)]:
        e = episodes(dev, dev["resid3_atm"] >= thr); e["signal"] = True
        d = episodes(dev, (dev["drawdown_pct"] <= -0.8) & (dev["resid3_atm"] < thr)); d["signal"] = False
        rob[f"H2_{label}"] = run_test(pd.concat([e, d]), "signal")
    for h in [30, 120]:
        rob[f"H2_horizon{h}"] = run_test(h2_sample, "signal", outcome=f"fwd_{h}")
        rob[f"H3_horizon{h}"] = run_test(h3, "signal", outcome=f"fwd_{h}")
    e = episodes(dev, dev["resid3_atm_p1"] >= thr90_p1); e["signal"] = True
    d = episodes(dev, (dev["drawdown_pct"] <= -0.8) & (dev["resid3_atm_p1"] < thr90_p1)); d["signal"] = False
    rob["H2_atm_p1"] = run_test(pd.concat([e, d]), "signal")
    h3p1 = h3.copy()
    h3p1["signal"] = h3p1["resid3_atm_p1"] >= thr90_p1
    rob["H3_atm_p1"] = run_test(h3p1, "signal")
    # placebo: bottom-decile resid3 should not predict positive returns
    thr10 = float(np.nanpercentile(dev["resid3_atm"], 10))
    e = episodes(dev, dev["resid3_atm"] <= thr10); e["signal"] = True
    d = episodes(dev, (dev["drawdown_pct"] <= -0.8) & (dev["resid3_atm"] > thr10)); d["signal"] = False
    rob["placebo_bottom_decile"] = run_test(pd.concat([e, d]), "signal")
    results["robustness"] = {k: {"coef_bps": v["coef_bps"], "t": v["t"], "n_signal": v["n_signal"]}
                             for k, v in rob.items()}
    print("robustness:", json.dumps(results["robustness"], indent=1))

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(results, indent=2))
    print(f"wrote {out}")


if __name__ == "__main__":
    main()
