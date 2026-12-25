"""Unit tests for market context (SPY/QQQ/IWM) and same-time-of-day (15m/30m) volume comparisons."""

from datetime import datetime
from zoneinfo import ZoneInfo

import pandas as pd
import pytest

from src.config import ScannerConfig
from src.formatter import build_intraday_embeds
from src.market_calendar import resolve_session
from src.market_context import (
    classify_market_regime,
    compute_same_slot_ratios_from_df,
    resolve_slot_window,
)

NY_TZ = ZoneInfo("America/New_York")


def _build_15m_df(daily_bars: dict[str, list[tuple[str, float, int]]]) -> pd.DataFrame:
    rows = []
    idx = []
    for day_str, bars in daily_bars.items():
        for hhmm, close_p, vol in bars:
            ts = pd.Timestamp(f"{day_str} {hhmm}:00", tz=NY_TZ)
            idx.append(ts)
            rows.append({"Open": close_p, "High": close_p, "Low": close_p, "Close": close_p, "Volume": vol})
    return pd.DataFrame(rows, index=pd.DatetimeIndex(idx))


def test_resolve_slot_window():
    assert resolve_slot_window(15, 390, "intraday") == (15, "頭15m")
    assert resolve_slot_window(30, 390, "intraday") == (30, "頭30m")
    assert resolve_slot_window(75, 390, "intraday") == (75, "首75m")
    assert resolve_slot_window(390, 390, "close") == (390, "全日")


def test_same_slot_15m_and_30m_ratios():
    df = _build_15m_df(
        {
            "2026-12-21": [("09:30", 100.0, 1000), ("09:45", 100.5, 1000), ("10:00", 101.0, 800)],
            "2026-12-22": [("09:30", 101.0, 1000), ("09:45", 101.5, 1000), ("10:00", 102.0, 800)],
            "2026-12-23": [("09:30", 102.0, 1000), ("09:45", 102.5, 1000), ("10:00", 103.0, 800)],
            "2026-12-24": [("09:30", 104.0, 2500), ("09:45", 105.0, 1500)],
        }
    )

    r15 = compute_same_slot_ratios_from_df(df, window_minutes=15)
    assert r15["slot_vol"] == 2500
    assert r15["vs_yday_slot"] == pytest.approx(2.5, abs=0.01)
    assert r15["vs_5d_slot"] == pytest.approx(2.5, abs=0.01)
    assert r15["change_pct"] == pytest.approx(((105.0 - 103.0) / 103.0) * 100.0, abs=0.05)

    r30 = compute_same_slot_ratios_from_df(df, window_minutes=30)
    assert r30["slot_vol"] == 4000
    assert r30["vs_yday_slot"] == pytest.approx(2.0, abs=0.01)
    assert r30["vs_5d_slot"] == pytest.approx(2.0, abs=0.01)


def test_classify_market_regime():
    bull = {
        "SPY": {"vs_5d_slot": 1.35, "change_pct": 0.5},
        "QQQ": {"vs_5d_slot": 1.45, "change_pct": 0.9},
    }
    assert "放量進攻" in classify_market_regime(bull)

    bear = {
        "SPY": {"vs_5d_slot": 1.30, "change_pct": -0.6},
        "QQQ": {"vs_5d_slot": 1.40, "change_pct": -1.1},
    }
    assert "放量承壓" in classify_market_regime(bear)

    quiet = {
        "SPY": {"vs_5d_slot": 0.72, "change_pct": 0.1},
        "QQQ": {"vs_5d_slot": 0.78, "change_pct": -0.1},
    }
    assert "縮量震盪" in classify_market_regime(quiet)


def test_intraday_embed_renders_market_context_before_stocks():
    session = resolve_session("intraday", now=datetime(2026, 12, 23, 9, 45, tzinfo=NY_TZ))
    cfg = ScannerConfig()
    mc = {
        "slot_label": "頭15m",
        "regime": "🟢 大市放量進攻",
        "benchmarks": [
            {"ticker": "SPY", "change_pct": 0.45, "vs_yday_slot": 1.38, "vs_5d_slot": 1.22},
            {"ticker": "QQQ", "change_pct": 0.80, "vs_yday_slot": 1.52, "vs_5d_slot": 1.31},
        ],
    }
    alerts = [
        {
            "ticker": "RKLB",
            "pattern": "🚀 放量突破",
            "alert_reason": "🆕 新觸發",
            "side": "bull",
            "badges": ["52W新高"],
            "close": 28.45,
            "change_pct": 6.2,
            "eff_rvol": 4.2,
            "cum_rvol_10d": 0.42,
            "turnover_usd": 85_000_000,
            "market_cap_usd": 14_100_000_000,
            "sector_zh": "航太/軍工",
            "slot_label": "頭15m",
            "vs_yday_slot": 3.9,
            "vs_5d_slot": 3.4,
        }
    ]
    embeds = build_intraday_embeds(alerts, session, cfg, market_context=mc)
    assert "頭 15 分鐘" in embeds[0]["title"]
    desc = embeds[0]["description"]
    assert desc.index("大市同時段量能比較") < desc.index("RKLB")
    assert "[**SPY**](https://www.futunn.com/hk/stock/SPY-US)" in desc
    assert "[**RKLB**](https://www.futunn.com/hk/stock/RKLB-US)" in desc
    assert "頭15m量 **3.9x** 昨日 / **3.4x** 5日均" in desc
