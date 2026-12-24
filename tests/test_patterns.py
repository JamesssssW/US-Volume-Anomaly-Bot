"""Unit tests for volume-price pattern classification and badge assignment."""

from src.patterns import (
    PAT_BREAKOUT,
    PAT_CLIMAX_ABSORB,
    PAT_CLIMAX_TOP,
    PAT_DISTRIBUTION,
    PAT_IGNITION,
    PAT_PM_GAP_DOWN,
    PAT_PM_GAP_UP,
    classify_pattern,
)


def _base_item(**overrides):
    item = {
        "ticker": "TEST",
        "open": 100.0,
        "high": 105.0,
        "low": 99.0,
        "close": 104.5,
        "change_pct": 5.0,
        "eff_rvol": 3.2,
        "avg_vol_10d": 1_000_000,
        "avg_vol_30d": 1_000_000,
        "high_1m": 103.0,
        "high_3m": 104.0,
        "high_52w": 104.0,
        "low_52w": 60.0,
        "vwap": 102.0,
        "sma20": 98.0,
        "gap_pct": 1.0,
        "quiet_vol_ratio": 1.0,
        "range_compression": 1.0,
        "earnings_badge": None,
    }
    item.update(overrides)
    return item


def test_climax_top_long_upper_wick():
    item = _base_item(open=100.0, high=110.0, low=99.0, close=101.0, change_pct=1.0, eff_rvol=4.2, high_1m=108.0)
    res = classify_pattern(item, mode="intraday")
    assert res["pattern"] == PAT_CLIMAX_TOP
    assert res["side"] == "bear"


def test_climax_absorption_hammer():
    item = _base_item(open=100.0, high=102.0, low=90.0, close=101.0, change_pct=1.5, eff_rvol=3.5, high_1m=120.0, high_3m=125.0, high_52w=130.0)
    res = classify_pattern(item, mode="close")
    assert res["pattern"] == PAT_CLIMAX_ABSORB
    assert res["side"] == "bull"


def test_volume_breakout_with_badges():
    item = _base_item(eff_rvol=5.5, earnings_badge="剛公佈財報")
    res = classify_pattern(item, mode="close", streak_days=3)
    assert res["pattern"] == PAT_BREAKOUT
    assert res["side"] == "bull"
    assert "🔥 極端爆量" in res["badges"]
    assert "52W新高" in res["badges"]
    assert "站上VWAP" in res["badges"]
    assert "剛公佈財報" in res["badges"]
    assert "連3日" in res["badges"]


def test_quiet_to_surge_ignition():
    item = _base_item(
        high_1m=120.0,
        high_3m=130.0,
        high_52w=140.0,
        quiet_vol_ratio=0.72,
        eff_rvol=3.0,
        change_pct=4.5,
    )
    res = classify_pattern(item, mode="intraday")
    assert res["pattern"] == PAT_IGNITION
    assert res["side"] == "bull"


def test_heavy_distribution():
    item = _base_item(
        open=100.0,
        high=101.0,
        low=92.0,
        close=93.0,
        change_pct=-7.0,
        eff_rvol=3.8,
        vwap=97.0,
        high_1m=115.0,
        high_3m=120.0,
        high_52w=130.0,
    )
    res = classify_pattern(item, mode="close")
    assert res["pattern"] == PAT_DISTRIBUTION
    assert res["side"] == "bear"
    assert "失守VWAP" in res["badges"]


def test_premarket_patterns():
    up = classify_pattern(
        {"ticker": "UP", "pm_change_pct": 6.5, "pm_gap_pct": 6.2, "pm_vol_ratio": 0.6, "earnings_badge": "財報當日"},
        mode="premarket",
    )
    assert up["pattern"] == PAT_PM_GAP_UP
    assert "🔥 盤前極端爆量" in up["badges"]
    assert "財報當日" in up["badges"]

    dn = classify_pattern(
        {"ticker": "DN", "pm_change_pct": -5.2, "pm_gap_pct": -5.0, "pm_vol_ratio": 0.25, "earnings_badge": None},
        mode="premarket",
    )
    assert dn["pattern"] == PAT_PM_GAP_DOWN
    assert dn["side"] == "bear"
