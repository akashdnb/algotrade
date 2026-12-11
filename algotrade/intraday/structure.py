"""Swing structure, ATR and EMA on 15m bars (spec §5).

A swing high at bar t (2-left/2-right fractal, strict) is confirmed at t+2:
it is knowable only after bar t+2 closes. All functions are causal.
"""
from __future__ import annotations

import numpy as np


def atr(high: np.ndarray, low: np.ndarray, close: np.ndarray,
        period: int = 14) -> np.ndarray:
    """Simple-mean ATR over true range (gap-aware across sessions)."""
    n = len(close)
    tr = np.empty(n)
    tr[0] = high[0] - low[0]
    prev = close[:-1]
    tr[1:] = np.maximum(high[1:] - low[1:],
                        np.maximum(np.abs(high[1:] - prev),
                                   np.abs(low[1:] - prev)))
    out = np.full(n, np.nan)
    if n >= period:
        csum = np.cumsum(np.concatenate([[0.0], tr]))
        out[period - 1:] = (csum[period:] - csum[:-period]) / period
    return out


def ema(close: np.ndarray, period: int = 20) -> np.ndarray:
    """Causal EMA seeded with the SMA of the first `period` closes."""
    n = len(close)
    out = np.full(n, np.nan)
    if n < period:
        return out
    k = 2.0 / (period + 1)
    out[period - 1] = close[:period].mean()
    for i in range(period, n):
        out[i] = close[i] * k + out[i - 1] * (1 - k)
    return out


def swings(high: np.ndarray, low: np.ndarray, confirm: int = 2):
    """Return (swing_highs, swing_lows) as lists of (bar_idx, price, confirm_idx).

    Fractal: strictly greater/less than `confirm` bars on each side.
    confirm_idx = bar_idx + confirm (knowable after that bar closes).
    """
    n = len(high)
    sh, sl = [], []
    for t in range(confirm, n - confirm):
        if all(high[t] > high[t - j] for j in range(1, confirm + 1)) and \
           all(high[t] > high[t + j] for j in range(1, confirm + 1)):
            sh.append((t, float(high[t]), t + confirm))
        if all(low[t] < low[t - j] for j in range(1, confirm + 1)) and \
           all(low[t] < low[t + j] for j in range(1, confirm + 1)):
            sl.append((t, float(low[t]), t + confirm))
    return sh, sl
