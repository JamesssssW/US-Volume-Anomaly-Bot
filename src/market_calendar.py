"""Zero-dependency NYSE trading calendar, holiday detection, early close (13:00 ET), and session resolution."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Literal
from zoneinfo import ZoneInfo

NY_TZ = ZoneInfo("America/New_York")
HK_TZ = ZoneInfo("Asia/Hong_Kong")

ScanMode = Literal["premarket", "intraday", "close"]


def _observed(d: date) -> date:
    """NYSE observed rule: Saturday -> Friday, Sunday -> Monday."""
    if d.weekday() == 5:
        return d - timedelta(days=1)
    if d.weekday() == 6:
        return d + timedelta(days=1)
    return d


def _nth_weekday(year: int, month: int, weekday: int, n: int) -> date:
    """Return the n-th (1-indexed) occurrence of weekday (0=Mon..6=Sun) in year/month."""
    first = date(year, month, 1)
    offset = (weekday - first.weekday()) % 7
    return first + timedelta(days=offset + (n - 1) * 7)


def _last_weekday(year: int, month: int, weekday: int) -> date:
    """Return the last occurrence of weekday (0=Mon..6=Sun) in year/month."""
    if month == 12:
        last = date(year, 12, 31)
    else:
        last = date(year, month + 1, 1) - timedelta(days=1)
    offset = (last.weekday() - weekday) % 7
    return last - timedelta(days=offset)


def _easter_sunday(year: int) -> date:
    """Anonymous Gregorian algorithm for Easter Sunday."""
    a = year % 19
    b = year // 100
    c = year % 100
    d = b // 4
    e = b % 4
    f = (b + 8) // 25
    g = (b - f + 1) // 3
    h = (19 * a + b - d - g + 15) % 30
    i = c // 4
    k = c % 4
    l = (32 + 2 * e + 2 * i - h - k) % 7
    m = (a + 11 * h + 22 * l) // 451
    month = (h + l - 7 * m + 114) // 31
    day = ((h + l - 7 * m + 114) % 31) + 1
    return date(year, month, day)


def nyse_holidays(year: int) -> set[date]:
    """Return standard NYSE full-day market holidays for a given year."""
    holidays: set[date] = set()

    # New Year's Day (if Jan 1 is Saturday, NYSE observes no Friday closure in prior year? Actually
    # standard NYSE rule: if Jan 1 is Sat, NYSE does NOT close Dec 31; if Sun, closes Jan 2.)
    jan1 = date(year, 1, 1)
    if jan1.weekday() == 6:
        holidays.add(date(year, 1, 2))
    elif jan1.weekday() < 5:
        holidays.add(jan1)

    # Martin Luther King Jr. Day: 3rd Monday of Jan
    holidays.add(_nth_weekday(year, 1, 0, 3))
    # Presidents' Day: 3rd Monday of Feb
    holidays.add(_nth_weekday(year, 2, 0, 3))
    # Good Friday: 2 days before Easter Sunday
    holidays.add(_easter_sunday(year) - timedelta(days=2))
    # Memorial Day: last Monday of May
    holidays.add(_last_weekday(year, 5, 0))
    # Juneteenth: June 19 observed
    if year >= 2022:
        holidays.add(_observed(date(year, 6, 19)))
    # Independence Day: July 4 observed
    holidays.add(_observed(date(year, 7, 4)))
    # Labor Day: 1st Monday of Sep
    holidays.add(_nth_weekday(year, 9, 0, 1))
    # Thanksgiving Day: 4th Thursday of Nov
    holidays.add(_nth_weekday(year, 11, 3, 4))
    # Christmas Day: Dec 25 observed
    holidays.add(_observed(date(year, 12, 25)))

    return holidays


def nyse_early_close_days(year: int) -> set[date]:
    """Return NYSE 13:00 ET early-close days for a given year."""
    early: set[date] = set()
    holidays = nyse_holidays(year)

    # Day before Independence Day (July 3) if weekday and not a holiday
    july3 = date(year, 7, 3)
    if july3.weekday() < 5 and july3 not in holidays:
        early.add(july3)

    # Black Friday (day after Thanksgiving)
    thanksgiving = _nth_weekday(year, 11, 3, 4)
    early.add(thanksgiving + timedelta(days=1))

    # Christmas Eve (Dec 24) if weekday and not a holiday
    dec24 = date(year, 12, 24)
    if dec24.weekday() < 5 and dec24 not in holidays:
        early.add(dec24)

    return early


def is_nyse_trading_day(d: date) -> bool:
    return d.weekday() < 5 and d not in nyse_holidays(d.year)


def is_early_close_day(d: date) -> bool:
    return is_nyse_trading_day(d) and d in nyse_early_close_days(d.year)


def session_total_minutes(d: date) -> int:
    """Regular session length in minutes: 210 for 13:00 ET early close, 390 otherwise."""
    return 210 if is_early_close_day(d) else 390


@dataclass(frozen=True)
class SessionInfo:
    ny_now: datetime
    hk_now: datetime
    ny_date: str
    is_trading_day: bool
    is_early_close: bool
    elapsed_minutes: int
    total_minutes: int
    mode: ScanMode


def resolve_session(mode_arg: str = "auto", now: datetime | None = None) -> SessionInfo:
    """Resolve current NY/HK time, trading-day status, elapsed regular minutes, and effective scan mode."""
    base = now or datetime.now(NY_TZ)
    ny_now = base.astimezone(NY_TZ)
    hk_now = base.astimezone(HK_TZ)
    today = ny_now.date()

    trading = is_nyse_trading_day(today)
    early = is_early_close_day(today)
    total_min = session_total_minutes(today)

    open_min = 9 * 60 + 30
    close_min = open_min + total_min
    cur_min = ny_now.hour * 60 + ny_now.minute

    if cur_min < open_min:
        elapsed = 0
    elif cur_min >= close_min:
        elapsed = total_min
    else:
        elapsed = cur_min - open_min

    norm_mode = (mode_arg or "auto").strip().lower()
    if norm_mode in ("premarket", "intraday", "close"):
        mode: ScanMode = norm_mode  # type: ignore[assignment]
    else:
        if cur_min < open_min:
            mode = "premarket"
        elif cur_min < close_min:
            mode = "intraday"
        else:
            mode = "close"

    return SessionInfo(
        ny_now=ny_now,
        hk_now=hk_now,
        ny_date=today.isoformat(),
        is_trading_day=trading,
        is_early_close=early,
        elapsed_minutes=elapsed,
        total_minutes=total_min,
        mode=mode,
    )
