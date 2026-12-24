"""Unit tests for state manager dedup, escalation, streak calculation, and CSV logging."""

from datetime import datetime, timedelta, timezone
from pathlib import Path

from src.patterns import PAT_BREAKOUT, PAT_CLIMAX_TOP
from src.state_manager import (
    append_close_log_csv,
    calc_streak_days,
    filter_intraday_alerts,
    filter_premarket_alerts,
    load_state,
    save_state,
)


def test_state_resets_on_new_date(tmp_path: Path):
    p = tmp_path / "state.json"
    st = load_state(p, "2026-12-23")
    st["intraday_alerts"]["NVDA"] = {"tier": 1}
    save_state(p, st)

    same_day = load_state(p, "2026-12-23")
    assert "NVDA" in same_day["intraday_alerts"]

    next_day = load_state(p, "2026-12-24")
    assert next_day["date"] == "2026-12-24"
    assert next_day["intraday_alerts"] == {}


def test_intraday_dedup_tier_up_and_pattern_flip():
    t0 = datetime(2026, 12, 24, 15, 0, tzinfo=timezone.utc)
    state = {"date": "2026-12-24", "premarket_alerts": {}, "intraday_alerts": {}}

    # 1. First alert -> triggers
    res1 = filter_intraday_alerts(
        [{"ticker": "SMCI", "eff_rvol": 3.0, "pattern": PAT_BREAKOUT}],
        state,
        now_utc=t0,
    )
    assert len(res1) == 1
    assert "新觸發" in res1[0]["alert_reason"]

    # 2. Same tier, same pattern 30 min later -> silent
    res2 = filter_intraday_alerts(
        [{"ticker": "SMCI", "eff_rvol": 3.4, "pattern": PAT_BREAKOUT}],
        state,
        now_utc=t0 + timedelta(minutes=30),
    )
    assert res2 == []

    # 3. Tier upgrade (T1 -> T2 at 4.5x) -> triggers
    res3 = filter_intraday_alerts(
        [{"ticker": "SMCI", "eff_rvol": 4.5, "pattern": PAT_BREAKOUT}],
        state,
        now_utc=t0 + timedelta(minutes=60),
    )
    assert len(res3) == 1
    assert "T1→T2" in res3[0]["alert_reason"]

    # 4. Pattern flip (bull -> bear climax top) -> triggers
    res4 = filter_intraday_alerts(
        [{"ticker": "SMCI", "eff_rvol": 4.6, "pattern": PAT_CLIMAX_TOP}],
        state,
        now_utc=t0 + timedelta(minutes=90),
    )
    assert len(res4) == 1
    assert "形態轉向" in res4[0]["alert_reason"]


def test_premarket_dedup_and_doubling():
    t0 = datetime(2026, 12, 24, 13, 15, tzinfo=timezone.utc)
    state = {"date": "2026-12-24", "premarket_alerts": {}, "intraday_alerts": {}}

    r1 = filter_premarket_alerts(
        [{"ticker": "NVDA", "pm_volume": 500_000, "pm_change_pct": 4.0, "pattern": "up"}],
        state,
        now_utc=t0,
    )
    assert len(r1) == 1

    r2 = filter_premarket_alerts(
        [{"ticker": "NVDA", "pm_volume": 700_000, "pm_change_pct": 4.5, "pattern": "up"}],
        state,
        now_utc=t0 + timedelta(minutes=30),
    )
    assert r2 == []

    r3 = filter_premarket_alerts(
        [{"ticker": "NVDA", "pm_volume": 1_100_000, "pm_change_pct": 5.0, "pattern": "up"}],
        state,
        now_utc=t0 + timedelta(minutes=60),
    )
    assert len(r3) == 1
    assert "量倍增" in r3[0]["alert_reason"]


def test_streak_and_csv_dedup(tmp_path: Path):
    history = {
        "2026-12-21": ["AAPL", "NVDA"],
        "2026-12-22": ["NVDA"],
        "2026-12-23": ["NVDA", "TSLA"],
    }
    assert calc_streak_days(history, "NVDA", "2026-12-24") == 4
    assert calc_streak_days(history, "TSLA", "2026-12-24") == 2
    assert calc_streak_days(history, "AAPL", "2026-12-24") == 1

    csv_path = tmp_path / "volume_log.csv"
    items = [
        {"ticker": "NVDA", "name": "NVIDIA", "close": 140.0, "change_pct": 5.0, "volume": 100, "avg_vol_10d": 30, "eff_rvol": 3.3},
    ]
    assert append_close_log_csv(csv_path, "2026-12-24", items) == 1
    # Re-running same day replaces rather than duplicates
    assert append_close_log_csv(csv_path, "2026-12-24", items) == 1
    lines = csv_path.read_text(encoding="utf-8").strip().splitlines()
    assert len(lines) == 2
