"""Unit tests for NYSE trading calendar, holidays, early close, and session resolution."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from src.market_calendar import (
    is_early_close_day,
    is_nyse_trading_day,
    resolve_session,
    session_total_minutes,
)

NY_TZ = ZoneInfo("America/New_York")


def test_nyse_holidays_2026():
    assert not is_nyse_trading_day(date(2026, 1, 1))   # New Year's Day
    assert not is_nyse_trading_day(date(2026, 4, 3))   # Good Friday 2026
    assert not is_nyse_trading_day(date(2026, 7, 3))   # Observed Independence Day (July 4 is Sat)
    assert not is_nyse_trading_day(date(2026, 11, 26)) # Thanksgiving
    assert not is_nyse_trading_day(date(2026, 12, 25)) # Christmas


def test_early_close_days_2026():
    # Black Friday 2026-11-27 & Christmas Eve 2026-12-24
    assert is_early_close_day(date(2026, 11, 27))
    assert session_total_minutes(date(2026, 11, 27)) == 210
    assert is_early_close_day(date(2026, 12, 24))
    assert session_total_minutes(date(2026, 12, 24)) == 210
    # Regular weekday
    assert is_nyse_trading_day(date(2026, 12, 23))
    assert not is_early_close_day(date(2026, 12, 23))
    assert session_total_minutes(date(2026, 12, 23)) == 390


def test_resolve_session_auto_modes():
    pm = resolve_session("auto", now=datetime(2026, 12, 23, 8, 45, tzinfo=NY_TZ))
    assert pm.mode == "premarket"
    assert pm.elapsed_minutes == 0

    intra = resolve_session("auto", now=datetime(2026, 12, 23, 10, 45, tzinfo=NY_TZ))
    assert intra.mode == "intraday"
    assert intra.elapsed_minutes == 75

    close = resolve_session("auto", now=datetime(2026, 12, 23, 16, 15, tzinfo=NY_TZ))
    assert close.mode == "close"
    assert close.elapsed_minutes == 390
