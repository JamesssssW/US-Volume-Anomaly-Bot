"""U-shaped intraday cumulative volume curve and time-adjusted Projected RVOL calculation."""

from __future__ import annotations

# Piecewise-linear cumulative volume share for a standard 390-minute US regular session (09:30-16:00 ET).
# Reflects the classic U-shaped intraday volume profile: heavy open, quieter midday, pickup into close.
INTRADAY_VOL_CURVE: tuple[tuple[int, float], ...] = (
    (0, 0.000),
    (15, 0.100),   # 09:45 ET
    (30, 0.165),   # 10:00 ET
    (60, 0.255),   # 10:30 ET
    (90, 0.330),   # 11:00 ET
    (120, 0.395),  # 11:30 ET
    (150, 0.455),  # 12:00 ET
    (180, 0.510),  # 12:30 ET
    (210, 0.565),  # 13:00 ET
    (240, 0.625),  # 13:30 ET
    (270, 0.690),  # 14:00 ET
    (300, 0.765),  # 14:30 ET
    (330, 0.845),  # 15:00 ET
    (360, 0.915),  # 15:30 ET
    (390, 1.000),  # 16:00 ET
)

MIN_EFFECTIVE_FRACTION = 0.08


def expected_cum_fraction(elapsed_minutes: int, total_minutes: int = 390) -> float:
    """Return expected cumulative fraction of full-day volume elapsed at `elapsed_minutes`.

    Supports early-close days (e.g., total_minutes=210 for 13:00 ET close) by scaling elapsed time
    proportionally onto the 390-minute U-shaped curve.
    """
    if elapsed_minutes <= 0:
        return 0.0
    if total_minutes <= 0 or elapsed_minutes >= total_minutes:
        return 1.0

    scaled_min = (elapsed_minutes / total_minutes) * 390.0
    for idx in range(1, len(INTRADAY_VOL_CURVE)):
        t0, f0 = INTRADAY_VOL_CURVE[idx - 1]
        t1, f1 = INTRADAY_VOL_CURVE[idx]
        if scaled_min <= t1:
            ratio = (scaled_min - t0) / (t1 - t0)
            return f0 + ratio * (f1 - f0)
    return 1.0


def calc_projected_rvol(
    cum_volume: float,
    avg_vol_10d: float,
    elapsed_minutes: int,
    total_minutes: int = 390,
) -> float:
    """Compute time-adjusted Projected RVOL for intraday scanning.

    Guards against tiny denominators in the opening minutes by flooring the curve share at 8%.
    """
    if cum_volume <= 0 or avg_vol_10d <= 0:
        return 0.0
    frac = max(expected_cum_fraction(elapsed_minutes, total_minutes), MIN_EFFECTIVE_FRACTION)
    projected_full_day = cum_volume / frac
    return round(projected_full_day / avg_vol_10d, 2)


def calc_projected_turnover(
    cum_turnover: float,
    elapsed_minutes: int,
    total_minutes: int = 390,
) -> float:
    """Estimate full-day dollar turnover from cumulative intraday turnover."""
    if cum_turnover <= 0:
        return 0.0
    frac = max(expected_cum_fraction(elapsed_minutes, total_minutes), MIN_EFFECTIVE_FRACTION)
    return cum_turnover / frac


def rvol_tier(eff_rvol: float) -> int:
    """Map effective RVOL to escalation tier (0=below threshold, 1..4)."""
    if eff_rvol >= 10.0:
        return 4
    if eff_rvol >= 6.0:
        return 3
    if eff_rvol >= 4.0:
        return 2
    if eff_rvol >= 2.5:
        return 1
    return 0
