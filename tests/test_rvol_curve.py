"""Unit tests for U-shaped intraday volume curve and Projected RVOL."""

import pytest

from src.rvol_curve import calc_projected_rvol, expected_cum_fraction, rvol_tier


def test_curve_endpoints_and_monotonic():
    assert expected_cum_fraction(0) == 0.0
    assert expected_cum_fraction(390) == 1.0
    assert expected_cum_fraction(450) == 1.0

    prev = 0.0
    for m in range(5, 395, 5):
        val = expected_cum_fraction(m)
        assert val >= prev
        prev = val


def test_early_open_floor_prevents_explosion():
    # At minute 5 (expected ~0.033), floor at 0.08 keeps projected RVOL realistic
    proj = calc_projected_rvol(cum_volume=240_000, avg_vol_10d=1_000_000, elapsed_minutes=5)
    assert proj == pytest.approx(3.0, abs=0.05)


def test_midday_and_early_close_scaling():
    # On a 210-min early-close day, 105 mins elapsed == 50% of session (195 mins on 390-min curve)
    half_early = expected_cum_fraction(105, total_minutes=210)
    half_normal = expected_cum_fraction(195, total_minutes=390)
    assert half_early == pytest.approx(half_normal, abs=1e-6)


def test_rvol_tiers():
    assert rvol_tier(2.49) == 0
    assert rvol_tier(2.5) == 1
    assert rvol_tier(3.99) == 1
    assert rvol_tier(4.0) == 2
    assert rvol_tier(6.0) == 3
    assert rvol_tier(10.5) == 4
