"""Per-minute residual-divergence features (spec §3, §5).

Pipeline per expiry file:
1. Parity forward per minute: median of K + e^{rT}(C-P) over the three
   strikes nearest spot where both legs traded that minute (volume > 0).
   Minutes failing the ±1%-of-spot sanity bound are ineligible.
2. ATM strike for IV: nearest strike to the forward, re-struck only at
   15-minute boundaries (09:15, 09:30, ...), held between boundaries.
   ATM IV is the straddle mean (CE and PE IVs at the ATM strike): using
   the call leg alone would let the vega control absorb exactly the
   call-specific strength H2 tests for.
3. IV per strike by Black-76 inversion on traded closes (volume > 0),
   vectorised bisection; prices below intrinsic become NaN.
4. Residual (spec §3): resid_t = dPremium - delta_{t-1} dF
   - vega_pt_{t-1} dIV_pts - theta_day_{t-1} dt_days, Greeks from the
   strike's own IV at t-1, dIV from the ATM straddle IV. A minute is
   eligible only if the contract and ATM strike are unchanged from t-1
   (a 15-min re-strike boundary compares two contracts), the premium
   traded, and the gap to t-1 is <= 2 minutes. resid3 sums the last
   three residuals; a window with >1 ineligible minute is dropped
   (spec §5.3). Signal strikes: the boundary ATM call and ATM+1 step.
5. Raw-divergence flags for H1 (premium up while spot down).

Everything is point-in-time: Greeks and IV at t-1 explain the move to t.
No forward returns are computed anywhere in this module.
"""

from __future__ import annotations

import numpy as np
import pandas as pd

from .black76 import R_DEFAULT, delta, price, theta_per_day, vega_per_vol_point

EXPIRY_TIME = "15:30"
FORWARD_SANITY = 0.01
MAX_GAP_MINUTES = 2
STRIKE_BAND = 400.0  # keep strikes within spot range ± this many points


def _pivot(df: pd.DataFrame, value: str) -> pd.DataFrame:
    return df.pivot_table(index="timestamp", columns=["strike", "option_type"],
                          values=value, aggfunc="last")


def _time_to_expiry(index: pd.DatetimeIndex, expiry: str) -> pd.Series:
    expiry_dt = pd.Timestamp(f"{expiry} {EXPIRY_TIME}", tz=index.tz)
    secs = (expiry_dt - index).total_seconds()
    return pd.Series(secs / (365.0 * 86400.0), index=index)


def _iv_matrix(px: np.ndarray, vol: np.ndarray, F: np.ndarray,
               K: np.ndarray, T: np.ndarray, cp: int) -> np.ndarray:
    """Vectorised Black-76 IV inversion over a (minutes x strikes) matrix."""
    disc = np.exp(-R_DEFAULT * T)[:, None]
    intrinsic = disc * np.maximum(cp * (F[:, None] - K[None, :]), 0.0)
    cap = disc * (F[:, None] if cp > 0 else K[None, :])
    valid = (
        np.isfinite(px) & (vol > 0) & np.isfinite(F)[:, None]
        & (px >= intrinsic - 1e-7) & (px <= cap + 1e-7) & (T[:, None] > 0)
    )
    lo = np.full(px.shape, 1e-4)
    hi = np.full(px.shape, 3.0)
    Fm = np.broadcast_to(F[:, None], px.shape)
    Km = np.broadcast_to(K[None, :], px.shape)
    Tm = np.broadcast_to(T[:, None], px.shape)
    for _ in range(60):
        mid = 0.5 * (lo + hi)
        model = price(Fm, Km, Tm, mid, cp, R_DEFAULT)
        below = model < px
        lo = np.where(below, mid, lo)
        hi = np.where(below, hi, mid)
    return np.where(valid, 0.5 * (lo + hi), np.nan)


def _parity_forwards(C, P, vC, vP, strikes, spot, T):
    """Median parity forward over the 3 valid strikes nearest spot."""
    disc_inv = np.exp(R_DEFAULT * T)[:, None]
    Fk = strikes[None, :] + disc_inv * (C - P)
    valid = np.isfinite(C) & np.isfinite(P) & (vC > 0) & (vP > 0)
    dist = np.abs(strikes[None, :] - spot[:, None])
    dist = np.where(valid, dist, np.inf)
    order = np.argpartition(dist, kth=min(3, dist.shape[1]) - 1, axis=1)[:, :3]
    picked = np.take_along_axis(Fk, order, axis=1)
    picked_dist = np.take_along_axis(dist, order, axis=1)
    picked = np.where(np.isfinite(picked_dist), picked, np.nan)
    with np.errstate(all="ignore"):
        F = np.nanmedian(picked, axis=1)
    F = np.where(np.abs(F - spot) <= FORWARD_SANITY * spot, F, np.nan)
    return F


def _atm_series(F: pd.Series, strikes: list[float]) -> pd.Series:
    out = pd.Series(np.nan, index=F.index, dtype=float)
    current = np.nan
    for ts in F.index:
        if ts.minute % 15 == 0 and np.isfinite(F.at[ts]):
            current = min(strikes, key=lambda k: abs(k - F.at[ts]))
        out.at[ts] = current
    return out


def _pick(matrix: np.ndarray, col_idx: np.ndarray) -> np.ndarray:
    """matrix[row, col_idx[row]] with NaN where col_idx is -1."""
    rows = np.arange(matrix.shape[0])
    safe = np.where(col_idx >= 0, col_idx, 0)
    vals = matrix[rows, safe]
    return np.where(col_idx >= 0, vals, np.nan)


def build_features(options: pd.DataFrame, spot: pd.DataFrame,
                   expiry: str) -> pd.DataFrame:
    """Feature frame for one expiry's curated 1-minute options + spot."""
    closes = _pivot(options, "close")
    volumes = _pivot(options, "volume")
    spot_s = spot.set_index("timestamp")["close"].reindex(closes.index)
    index = closes.index
    T = _time_to_expiry(index, expiry)

    all_strikes = sorted({k for k, _ in closes.columns})
    lo_band = float(spot_s.min()) - STRIKE_BAND
    hi_band = float(spot_s.max()) + STRIKE_BAND
    strikes = [k for k in all_strikes if lo_band <= k <= hi_band]
    K = np.array(strikes, dtype=float)

    def mat(frame, typ):
        cols = [(k, typ) for k in strikes]
        return frame.reindex(columns=cols).to_numpy(dtype=float)

    C, P = mat(closes, "CE"), mat(closes, "PE")
    vC, vP = mat(volumes, "CE"), mat(volumes, "PE")
    spot_v = spot_s.to_numpy(dtype=float)
    T_v = T.to_numpy(dtype=float)

    F = _parity_forwards(C, P, vC, vP, K, spot_v, T_v)
    F_s = pd.Series(F, index=index)
    atm = _atm_series(F_s, strikes)
    atm_idx = np.array(
        [strikes.index(a) if np.isfinite(a) else -1 for a in atm], dtype=int
    )

    iv_ce = _iv_matrix(C, vC, F, K, T_v, cp=1)
    iv_pe = _iv_matrix(P, vP, F, K, T_v, cp=-1)
    iv_atm = np.nanmean(
        np.stack([_pick(iv_ce, atm_idx), _pick(iv_pe, atm_idx)]), axis=0
    )

    out = pd.DataFrame(index=index)
    out["spot"] = spot_v
    out["forward"] = F
    out["T_years"] = T_v
    out["atm_strike"] = atm.to_numpy()
    out["iv_atm"] = iv_atm
    out["d_spot"] = np.diff(spot_v, prepend=np.nan)

    for label, offset in [("atm", 0), ("atm_p1", 1)]:
        col_idx = np.where(atm_idx >= 0, atm_idx + offset, -1)
        col_idx = np.where(col_idx < len(strikes), col_idx, -1)
        premium = _pick(C, col_idx)
        volume = _pick(vC, col_idx)
        iv_own = _pick(iv_ce, col_idx)
        resid, eligible = _residual_full(
            premium, volume, iv_own, F, T_v, iv_atm, col_idx, K, index
        )
        resid3 = np.full(len(index), np.nan)
        for j in range(2, len(index)):
            window = eligible[j - 2:j + 1]
            if window.sum() >= 2:  # >1 ineligible minute drops it (§5.3)
                resid3[j] = np.nansum(resid[j - 2:j + 1][window])
        out[f"premium_{label}"] = premium
        out[f"iv_{label}"] = iv_own
        out[f"resid_{label}"] = resid
        out[f"resid3_{label}"] = resid3
        out[f"eligible_{label}"] = eligible
        same_strike = np.zeros(len(index), dtype=bool)
        same_strike[1:] = col_idx[1:] == col_idx[:-1]
        out[f"raw_div_{label}"] = (
            (np.diff(premium, prepend=np.nan) > 0)
            & (out["d_spot"].to_numpy() < 0) & same_strike
        )
    out["expiry"] = expiry
    return out.reset_index()


def _residual_full(premium, volume, iv_own, F, T, iv_atm, col_idx, K, index):
    n = len(index)
    d_prem = np.diff(premium, prepend=np.nan)
    d_F = np.diff(F, prepend=np.nan)
    d_iv_pts = np.diff(iv_atm, prepend=np.nan) * 100.0
    minutes = index.to_series().diff().dt.total_seconds().to_numpy() / 60.0
    dt_days = minutes / (365.0 * 24 * 60)
    resid = np.full(n, np.nan)
    eligible = np.zeros(n, dtype=bool)
    for j in range(1, n):
        if col_idx[j] < 0 or col_idx[j] != col_idx[j - 1]:
            continue
        if not (
            minutes[j] <= MAX_GAP_MINUTES
            and np.isfinite(d_prem[j]) and volume[j] > 0
            and np.isfinite(d_F[j]) and np.isfinite(d_iv_pts[j])
            and np.isfinite(iv_own[j - 1]) and np.isfinite(F[j - 1])
        ):
            continue
        k = float(K[col_idx[j]])
        dlt = delta(float(F[j - 1]), k, float(T[j - 1]), float(iv_own[j - 1]), cp=1)
        vga = vega_per_vol_point(float(F[j - 1]), k, float(T[j - 1]),
                                 float(iv_own[j - 1]))
        tht = theta_per_day(float(F[j - 1]), k, float(T[j - 1]),
                            float(iv_own[j - 1]), cp=1)
        resid[j] = (d_prem[j] - dlt * d_F[j] - vga * d_iv_pts[j]
                    - tht * dt_days[j])
        eligible[j] = True
    return resid, eligible
