"""Residual-feature tests on synthetic Black-76-generated minutes.

Ground truth is constructed, so the residual has a known right answer:
- pure forward move at constant IV -> resid ~ 0 (delta explains it)
- pure IV jump -> resid ~ 0 (vega explains it); raw divergence fires
- injected premium mispricing -> resid captures it
"""

import numpy as np
import pandas as pd
import pytest

from algotrade.research.options_divergence.black76 import price
from algotrade.research.options_divergence.features import build_features

EXPIRY = "2024-01-04"
STRIKES = [23900.0, 23950.0, 24000.0, 24050.0, 24100.0]
R = 0.065


def make_market(spot_path, iv_path, misprice_at=None, misprice_amt=0.0):
    ts = pd.date_range("2024-01-03 09:15", periods=len(spot_path),
                       freq="1min", tz="Asia/Kolkata")
    expiry_dt = pd.Timestamp(f"{EXPIRY} 15:30", tz="Asia/Kolkata")
    rows = []
    for t, s, iv in zip(ts, spot_path, iv_path):
        T = (expiry_dt - t).total_seconds() / (365 * 86400)
        F = s * np.exp(R * T)
        for K in STRIKES:
            for cp, typ in [(1, "CE"), (-1, "PE")]:
                px = price(F, K, T, iv, cp, R)
                if misprice_at is not None and t == misprice_at and typ == "CE" and K == 24000.0:
                    px += misprice_amt
                rows.append({
                    "timestamp": t, "strike": K, "option_type": typ,
                    "open": px, "high": px, "low": px, "close": px,
                    "volume": 1000.0, "open_interest": 5000.0,
                })
    options = pd.DataFrame(rows)
    spot = pd.DataFrame({"timestamp": ts, "open": spot_path,
                         "high": spot_path, "low": spot_path,
                         "close": spot_path})
    return options, spot


def test_resid_zero_under_pure_forward_move():
    spot_path = [24000 - 5 * i for i in range(20)]  # steady decline
    iv_path = [0.14] * 20
    options, spot = make_market(spot_path, iv_path)
    f = build_features(options, spot, EXPIRY)
    valid = f["resid_atm"].dropna()
    assert len(valid) > 10
    assert valid.abs().max() < 0.5  # delta+theta explain the move


def test_resid_zero_under_iv_jump_but_raw_divergence_fires():
    spot_path = [24000 - 10 * i for i in range(20)]
    iv_path = [0.14] * 10 + [0.20] * 10  # IV jumps at minute 10
    options, spot = make_market(spot_path, iv_path)
    f = build_features(options, spot, EXPIRY)
    jump = f.iloc[10]
    assert bool(jump["raw_div_atm"])  # premium up, spot down: H1 fires
    assert abs(jump["resid_atm"]) < 1.0  # vega explains it: H2 does not


def test_resid_captures_injected_mispricing():
    spot_path = [24000 - 5 * i for i in range(20)]
    iv_path = [0.14] * 20
    ts = pd.date_range("2024-01-03 09:15", periods=20, freq="1min",
                       tz="Asia/Kolkata")
    options, spot = make_market(spot_path, iv_path,
                                misprice_at=ts[12], misprice_amt=8.0)
    f = build_features(options, spot, EXPIRY)
    # +8 injected into the ATM call only at minute 12, removed at 13.
    # The straddle-IV control absorbs roughly half (the put leg is clean),
    # so the residual keeps ~+4 then ~-4: call-specific strength survives
    # the IV control, common IV shocks (previous test) do not.
    assert f.iloc[12]["resid_atm"] == pytest.approx(4.0, abs=1.5)
    assert f.iloc[13]["resid_atm"] == pytest.approx(-4.0, abs=1.5)


def test_parity_forward_recovers_spot():
    spot_path = [24000 + 3 * i for i in range(20)]
    options, spot = make_market(spot_path, [0.14] * 20)
    f = build_features(options, spot, EXPIRY)
    rel = (f["forward"] - f["spot"] * np.exp(R * f["T_years"])).abs()
    assert rel.max() < 1.0


def test_zero_volume_minutes_ineligible():
    spot_path = [24000 - 5 * i for i in range(20)]
    options, spot = make_market(spot_path, [0.14] * 20)
    ts = pd.date_range("2024-01-03 09:15", periods=20, freq="1min",
                       tz="Asia/Kolkata")
    mask = (options["timestamp"] == ts[8]) & (options["option_type"] == "CE")
    options.loc[mask, "volume"] = 0.0
    f = build_features(options, spot, EXPIRY)
    assert not bool(f.iloc[8]["eligible_atm"])
    assert np.isnan(f.iloc[8]["resid_atm"])
