"""Black-76 pricing, Greeks and IV inversion on the parity forward.

Conventions (fixed here so unit tests can pin them):
- ``cp`` is +1 for calls, -1 for puts.
- Vega is returned **per volatility point** (sigma +0.01), theta **per
  calendar day**. The residual in spec §3 mixes delta (per index point),
  vega (per vol point) and theta (per day); unit slips here manufacture
  fake residuals, so the units are in the function names.
- ``T`` is years to expiry (expiry-day 15:30 IST), ``r`` continuously
  compounded. For <=7-day index options the rate choice moves IV by
  <0.1 vol points; r=0.065 is used throughout and recorded, not fitted.
"""

from __future__ import annotations

import math

import numpy as np

R_DEFAULT = 0.065
_SQRT2 = math.sqrt(2.0)
_erf_vec = np.vectorize(math.erf, otypes=[float])


def norm_cdf(x):
    """Standard normal CDF; accepts scalars or numpy arrays."""
    x = np.asarray(x, dtype=float)
    out = 0.5 * (1.0 + _erf_vec(x / _SQRT2))
    return float(out) if out.ndim == 0 else out


def norm_pdf(x):
    x = np.asarray(x, dtype=float)
    out = np.exp(-0.5 * x * x) / math.sqrt(2.0 * math.pi)
    return float(out) if out.ndim == 0 else out


def _d1_d2(F, K, T, sigma):
    vol_sqrt_t = sigma * np.sqrt(T)
    d1 = (np.log(F / K) + 0.5 * sigma * sigma * T) / vol_sqrt_t
    return d1, d1 - vol_sqrt_t


def price(F, K, T, sigma, cp=1, r=R_DEFAULT):
    """Black-76 price. Arrays broadcast; T<=0 returns discounted intrinsic."""
    F = np.asarray(F, dtype=float)
    K = np.asarray(K, dtype=float)
    T = np.asarray(T, dtype=float)
    sigma = np.asarray(sigma, dtype=float)
    disc = np.exp(-r * np.maximum(T, 0.0))
    intrinsic = disc * np.maximum(cp * (F - K), 0.0)
    with np.errstate(divide="ignore", invalid="ignore"):
        d1, d2 = _d1_d2(F, K, T, sigma)
        val = disc * (cp * F * norm_cdf(cp * d1) - cp * K * norm_cdf(cp * d2))
    out = np.where((T > 0) & (sigma > 0), val, intrinsic)
    return float(out) if np.ndim(out) == 0 else out


def delta(F, K, T, sigma, cp=1, r=R_DEFAULT):
    """dPrice/dF. Range: calls [0, e^-rT], puts [-e^-rT, 0]."""
    disc = math.exp(-r * max(T, 0.0))
    if T <= 0 or sigma <= 0:
        return disc * (1.0 if cp * (F - K) > 0 else 0.0) * cp
    d1, _ = _d1_d2(float(F), float(K), float(T), float(sigma))
    return float(cp * disc * norm_cdf(cp * d1))


def vega_per_vol_point(F, K, T, sigma, r=R_DEFAULT):
    """Price change for sigma +0.01 (one vol point). Always >= 0."""
    if T <= 0 or sigma <= 0:
        return 0.0
    d1, _ = _d1_d2(float(F), float(K), float(T), float(sigma))
    disc = math.exp(-r * T)
    return float(disc * F * norm_pdf(d1) * math.sqrt(T) * 0.01)


def theta_per_day(F, K, T, sigma, cp=1, r=R_DEFAULT):
    """Price change for one calendar day passing (T decreases). <= 0 for
    long options in normal conditions."""
    if T <= 0 or sigma <= 0:
        return 0.0
    d1, d2 = _d1_d2(float(F), float(K), float(T), float(sigma))
    disc = math.exp(-r * T)
    decay = -disc * F * norm_pdf(d1) * sigma / (2.0 * math.sqrt(T))
    carry = cp * r * disc * (F * norm_cdf(cp * d1) - K * norm_cdf(cp * d2))
    # theta = -dV/dT: the discount unwind (+rV) offsets part of the decay.
    return float((decay + carry) / 365.0)


def implied_vol(px, F, K, T, cp=1, r=R_DEFAULT, tol=1e-7):
    """Invert Black-76 by bisection. Returns NaN when the price is below
    discounted intrinsic (beyond ``tol``) or above the no-arbitrage cap --
    those prints are stale or corrupt and must not become IVs."""
    if not (np.isfinite(px) and np.isfinite(F)) or T <= 0 or F <= 0 or K <= 0:
        return float("nan")
    disc = math.exp(-r * T)
    intrinsic = disc * max(cp * (F - K), 0.0)
    cap = disc * (F if cp > 0 else K)
    if px < intrinsic - tol or px > cap + tol:
        return float("nan")
    lo, hi = 1e-4, 3.0
    for _ in range(100):
        mid = 0.5 * (lo + hi)
        if price(F, K, T, mid, cp, r) < px:
            lo = mid
        else:
            hi = mid
    return 0.5 * (lo + hi)


def parity_forward(call_px, put_px, K, T, r=R_DEFAULT):
    """Put-call parity: F = K + e^{rT} (C - P)."""
    return K + math.exp(r * T) * (call_px - put_px)
