"""Black-76 / parity / IV tests for H-OPT-1 Phase 1 (spec §5.2).

Includes the §2.2 reproduction: BANKNIFTY 5 Aug 2024 EOD IVs from NSE
Bhavcopy closes (expiry 7 Aug 2024), the motivating event's plumbing
check. Bhavcopy closes: 50000CE 441.20 / PE 348.40, 50100CE 384.10 /
PE 389.00, 50200CE 330.20 / PE 432.10; official underlying close
50,092.10. Spot-Black-Scholes IVs from the verification were
25.97 / 25.63 / 25.23; Black-76 on the parity forward must land within
0.75 vol points with the same ordering.
"""

import math

import pytest

from algotrade.research.options_divergence.black76 import (
    delta,
    implied_vol,
    parity_forward,
    price,
    theta_per_day,
    vega_per_vol_point,
)

R = 0.065


def test_put_call_parity_identity():
    F, K, T, sig = 24350.0, 24300.0, 3 / 365, 0.14
    c = price(F, K, T, sig, cp=1, r=R)
    p = price(F, K, T, sig, cp=-1, r=R)
    assert c - p == pytest.approx(math.exp(-R * T) * (F - K), abs=1e-8)
    assert parity_forward(c, p, K, T, R) == pytest.approx(F, abs=1e-6)


@pytest.mark.parametrize("F,K,T,sig", [
    (24000, 24000, 2 / 365, 0.12),
    (24000, 24500, 5 / 365, 0.20),
    (50095, 50100, 2 / 365, 0.26),
    (18000, 17500, 30 / 365, 0.35),
    (24000, 24000, 1 / 365, 0.60),
])
def test_iv_round_trip(F, K, T, sig):
    for cp in (1, -1):
        px = price(F, K, T, sig, cp=cp, r=R)
        assert implied_vol(px, F, K, T, cp=cp, r=R) == pytest.approx(sig, abs=1e-4)


def test_iv_rejects_below_intrinsic():
    # Deep ITM call priced below intrinsic: stale/corrupt print.
    assert math.isnan(implied_vol(10.0, 25000, 24000, 3 / 365, cp=1, r=R))


def test_greeks_match_finite_differences():
    F, K, T, sig = 24350.0, 24400.0, 4 / 365, 0.16
    h = 0.5
    fd_delta = (price(F + h, K, T, sig, 1, R) - price(F - h, K, T, sig, 1, R)) / (2 * h)
    assert delta(F, K, T, sig, 1, R) == pytest.approx(fd_delta, abs=1e-5)

    hv = 1e-4
    fd_vega_pt = (price(F, K, T, sig + hv, 1, R) - price(F, K, T, sig - hv, 1, R)) / (2 * hv) * 0.01
    assert vega_per_vol_point(F, K, T, sig, R) == pytest.approx(fd_vega_pt, rel=1e-4)

    ht = 1e-5
    fd_theta_day = -(price(F, K, T + ht, sig, 1, R) - price(F, K, T - ht, sig, 1, R)) / (2 * ht) / 365.0
    assert theta_per_day(F, K, T, sig, 1, R) == pytest.approx(fd_theta_day, rel=1e-3)


def test_delta_bounds_and_signs():
    assert 0.0 < delta(24000, 24000, 3 / 365, 0.15, 1, R) < 1.0
    assert -1.0 < delta(24000, 24000, 3 / 365, 0.15, -1, R) < 0.0
    assert vega_per_vol_point(24000, 24000, 3 / 365, 0.15, R) > 0
    assert theta_per_day(24000, 24000, 3 / 365, 0.15, 1, R) < 0


def test_banknifty_2024_08_05_eod_iv_reproduction():
    T = 2 / 365
    closes = {50000: (441.20, 348.40), 50100: (384.10, 389.00),
              50200: (330.20, 432.10)}
    forwards = [parity_forward(c, p, K, T, R) for K, (c, p) in closes.items()]
    F = sorted(forwards)[1]
    assert F == pytest.approx(50095.1, abs=10.0)
    expected = {50000: 25.97, 50100: 25.63, 50200: 25.23}
    ivs = {}
    for K, (c, _p) in closes.items():
        ivs[K] = implied_vol(c, F, K, T, cp=1, r=R) * 100
        assert ivs[K] == pytest.approx(expected[K], abs=0.75)
    assert ivs[50000] > ivs[50100] > ivs[50200]  # call skew ordering
