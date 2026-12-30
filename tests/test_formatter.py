"""Unit tests for US Discord embed formatting (separate green bull & red bear cards)."""

from datetime import datetime
from zoneinfo import ZoneInfo

from src.config import ScannerConfig
from src.formatter import (
    COLOR_CLOSE_BEAR,
    COLOR_CLOSE_BULL,
    COLOR_INTRADAY_BEAR,
    COLOR_INTRADAY_BULL,
    build_close_embeds,
    build_intraday_embeds,
)
from src.market_calendar import resolve_session

NY_TZ = ZoneInfo("America/New_York")


def _sample_bull() -> dict:
    return {
        "ticker": "NVDA",
        "pattern": "🚀 放量突破",
        "alert_reason": "🆕 新觸發",
        "side": "bull",
        "badges": ["52W新高"],
        "close": 145.2,
        "change_pct": 4.8,
        "eff_rvol": 3.6,
        "cum_rvol_10d": 0.42,
        "turnover_usd": 8_500_000_000,
        "market_cap_usd": 3_500_000_000_000,
        "sector_zh": "半導體",
        "slot_label": "頭15m",
        "vs_yday_slot": 3.2,
        "vs_5d_slot": 2.9,
    }


def _sample_bear() -> dict:
    return {
        "ticker": "TSLA",
        "pattern": "💥 爆量陰跌／派發",
        "alert_reason": "🆕 新觸發",
        "side": "bear",
        "badges": [],
        "close": 240.5,
        "change_pct": -4.1,
        "eff_rvol": 3.1,
        "cum_rvol_10d": 0.38,
        "turnover_usd": 5_200_000_000,
        "market_cap_usd": 760_000_000_000,
        "sector_zh": "電動車",
        "slot_label": "頭15m",
        "vs_yday_slot": 2.8,
        "vs_5d_slot": 2.6,
    }


def _sample_market_context() -> dict:
    return {
        "slot_label": "頭15m",
        "regime": "🟢 大市放量進攻",
        "benchmarks": [
            {"ticker": "SPY", "change_pct": 0.5, "vs_yday_slot": 1.4, "vs_5d_slot": 1.3},
        ],
    }


def test_intraday_splits_bull_green_and_bear_red():
    session = resolve_session("intraday", now=datetime(2026, 12, 23, 9, 45, tzinfo=NY_TZ))
    embeds = build_intraday_embeds(
        [_sample_bull(), _sample_bear()],
        session,
        ScannerConfig(),
        market_context=_sample_market_context(),
    )
    assert len(embeds) == 2

    bull_card, bear_card = embeds
    assert bull_card["color"] == COLOR_INTRADAY_BULL == 0x10B981
    assert "開市頭 15 分鐘" in bull_card["title"]
    assert "多頭異動" in bull_card["title"]
    assert "大市同時段量能比較" in bull_card["description"]
    assert "NVDA" in bull_card["description"]
    assert "TSLA" not in bull_card["description"]

    assert bear_card["color"] == COLOR_INTRADAY_BEAR == 0xEF4444
    assert "派發反轉警戒" in bear_card["title"]
    assert "個股派發與反轉警戒" in bear_card["description"]
    assert "TSLA" in bear_card["description"]
    assert "NVDA" not in bear_card["description"]
    assert "大市同時段量能比較" not in bear_card["description"]


def test_intraday_bull_only_single_green_card():
    session = resolve_session("intraday", now=datetime(2026, 12, 23, 10, 30, tzinfo=NY_TZ))
    embeds = build_intraday_embeds(
        [_sample_bull()],
        session,
        ScannerConfig(),
        market_context=_sample_market_context(),
    )
    assert len(embeds) == 1
    assert embeds[0]["color"] == COLOR_INTRADAY_BULL
    assert "NVDA" in embeds[0]["description"]
    assert "大市同時段量能比較" in embeds[0]["description"]


def test_intraday_bear_only_single_red_card_with_header():
    session = resolve_session("intraday", now=datetime(2026, 12, 23, 10, 30, tzinfo=NY_TZ))
    embeds = build_intraday_embeds(
        [_sample_bear()],
        session,
        ScannerConfig(),
        market_context=_sample_market_context(),
    )
    assert len(embeds) == 1
    assert embeds[0]["color"] == COLOR_INTRADAY_BEAR
    assert "派發反轉警戒" in embeds[0]["title"]
    assert "大市同時段量能比較" in embeds[0]["description"]
    assert "TSLA" in embeds[0]["description"]


def test_close_embeds_remain_green_and_red():
    session = resolve_session("close", now=datetime(2026, 12, 23, 16, 15, tzinfo=NY_TZ))
    embeds = build_close_embeds(
        [_sample_bull(), _sample_bear()],
        session,
        ScannerConfig(),
        market_context=_sample_market_context(),
    )
    assert len(embeds) == 2
    assert embeds[0]["color"] == COLOR_CLOSE_BULL == 0x10B981
    assert embeds[1]["color"] == COLOR_CLOSE_BEAR == 0xEF4444
