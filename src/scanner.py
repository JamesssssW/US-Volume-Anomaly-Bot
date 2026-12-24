"""TradingView America Scanner API client for premarket, intraday, and close volume anomaly scans."""

from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any

import requests

from src.config import ScannerConfig
from src.market_calendar import ScanMode
from src.rvol_curve import calc_projected_rvol, calc_projected_turnover, expected_cum_fraction

logger = logging.getLogger(__name__)

TV_US_SCAN_URL = "https://scanner.tradingview.com/america/scan"
TV_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
    ),
    "Content-Type": "application/json",
    "Origin": "https://www.tradingview.com",
    "Referer": "https://www.tradingview.com/",
}

SECTOR_ZH_MAP: dict[str, str] = {
    "Electronic Technology": "半導體/硬體",
    "Technology Services": "軟件/科網",
    "Finance": "金融",
    "Health Technology": "生技/醫藥",
    "Health Services": "醫療服務",
    "Consumer Services": "消費服務",
    "Consumer Non-Durables": "必需消費",
    "Consumer Durables": "消費製造",
    "Retail Trade": "零售",
    "Energy Minerals": "能源/油氣",
    "Producer Manufacturing": "工業製造",
    "Industrial Services": "工業服務",
    "Transportation": "航運/物流",
    "Utilities": "公用/電力",
    "Communications": "通訊",
    "Non-Energy Minerals": "礦業/金屬",
    "Process Industries": "化工/材料",
    "Commercial Services": "商業服務",
    "Distribution Services": "分銷貿易",
    "Miscellaneous": "綜合",
}

TV_COLUMNS: list[str] = [
    "name",                         # 0
    "description",                  # 1
    "exchange",                     # 2
    "close",                        # 3
    "open",                         # 4
    "high",                         # 5
    "low",                          # 6
    "change",                       # 7
    "volume",                       # 8
    "average_volume_10d_calc",      # 9
    "average_volume_30d_calc",      # 10
    "relative_volume_10d_calc",     # 11
    "relative_volume_intraday|5",   # 12
    "Value.Traded",                 # 13
    "market_cap_basic",             # 14
    "sector",                       # 15
    "industry",                     # 16
    "SMA20",                        # 17
    "SMA50",                        # 18
    "SMA200",                       # 19
    "EMA20",                        # 20
    "High.1M",                      # 21
    "High.3M",                      # 22
    "Low.1M",                       # 23
    "price_52_week_high",           # 24
    "price_52_week_low",            # 25
    "RSI",                          # 26
    "ATR",                          # 27
    "VWAP",                         # 28
    "gap",                          # 29
    "premarket_close",              # 30
    "premarket_change",             # 31
    "premarket_volume",             # 32
    "premarket_gap",                # 33
    "premarket_high",               # 34
    "premarket_low",                # 35
    "earnings_release_next_date",   # 36
    "earnings_release_date",        # 37
]


def _f(val: Any) -> float | None:
    if val is None:
        return None
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _i(val: Any) -> int:
    if val is None:
        return 0
    try:
        return int(float(val))
    except (TypeError, ValueError):
        return 0


def _sector_to_zh(sector: str, industry: str) -> str:
    ind_low = (industry or "").lower()
    if "semiconductor" in ind_low:
        return "半導體"
    if "aerospace" in ind_low or "defense" in ind_low:
        return "航太/軍工"
    if "biotech" in ind_low or "pharma" in ind_low:
        return "生技/醫藥"
    if "software" in ind_low or "internet" in ind_low:
        return "軟件/科網"
    if "bank" in ind_low:
        return "銀行"
    if "oil" in ind_low or "gas" in ind_low or "coal" in ind_low:
        return "能源/油氣"
    if "electric" in ind_low and "util" in ind_low:
        return "電力/公用"
    if "gold" in ind_low or "metal" in ind_low or "mining" in ind_low:
        return "礦業/貴金屬"
    if "auto" in ind_low or "motor" in ind_low:
        return "汽車/電動車"
    return SECTOR_ZH_MAP.get(sector, sector or "美股")


def _parse_earnings_badge(
    next_ts: float | None,
    last_ts: float | None,
    ref_date: date,
) -> tuple[str | None, int | None]:
    """Convert TradingView earnings timestamps into a concise Traditional Chinese badge."""
    candidates: list[int] = []
    for ts in (next_ts, last_ts):
        if ts is None:
            continue
        try:
            d = datetime.fromtimestamp(float(ts), tz=timezone.utc).date()
            diff = (d - ref_date).days
            if -2 <= diff <= 7:
                candidates.append(diff)
        except (OverflowError, OSError, ValueError):
            continue

    if not candidates:
        return None, None

    # Prefer exact today (0), then closest upcoming/recent
    diff = min(candidates, key=lambda x: (abs(x), x < 0))
    if diff == 0:
        return "財報當日", 0
    if diff == -1:
        return "剛公佈財報", -1
    if diff == -2:
        return "財報後2日", -2
    if 1 <= diff <= 5:
        return f"財報倒數{diff}日", diff
    return None, diff


def _base_filters(cfg: ScannerConfig) -> list[dict[str, Any]]:
    return [
        {"left": "exchange", "operation": "in_range", "right": ["NASDAQ", "NYSE", "AMEX"]},
        {"left": "type", "operation": "equal", "right": "stock"},
        {"left": "subtype", "operation": "in_range", "right": ["common", "foreign-issuer"]},
        {"left": "market_cap_basic", "operation": "egreater", "right": cfg.min_market_cap_usd},
        {"left": "close", "operation": "egreater", "right": cfg.min_price_usd},
    ]


def _post_tv_scan(payload: dict[str, Any], timeout: int = 25) -> list[dict[str, Any]]:
    resp = requests.post(TV_US_SCAN_URL, headers=TV_HEADERS, json=payload, timeout=timeout)
    resp.raise_for_status()
    data = resp.json()
    return data.get("data", []) or []


def _parse_row(
    vals: list[Any],
    *,
    mode: ScanMode,
    elapsed_minutes: int,
    total_minutes: int,
    ref_date: date,
) -> dict[str, Any] | None:
    if len(vals) < len(TV_COLUMNS):
        return None

    ticker = str(vals[0] or "").strip().upper()
    if not ticker:
        return None

    close_p = _f(vals[3])
    open_p = _f(vals[4])
    high_p = _f(vals[5])
    low_p = _f(vals[6])
    change_pct = _f(vals[7])
    volume = _i(vals[8])
    avg_vol_10d = _i(vals[9])
    avg_vol_30d = _i(vals[10])
    cum_rvol_10d = round(volume / avg_vol_10d, 2) if avg_vol_10d > 0 else 0.0
    raw_rvol_10d = _f(vals[11]) or cum_rvol_10d
    tv_intraday_rvol = _f(vals[12])
    turnover = _f(vals[13])
    if turnover is None and close_p is not None:
        turnover = close_p * volume
    turnover = turnover or 0.0
    mcap = _f(vals[14]) or 0.0
    sector = str(vals[15] or "")
    industry = str(vals[16] or "")

    pm_close = _f(vals[30])
    pm_change = _f(vals[31])
    pm_volume = _i(vals[32])
    pm_gap = _f(vals[33])
    pm_high = _f(vals[34])
    pm_low = _f(vals[35])
    pm_turnover = (pm_close or close_p or 0.0) * pm_volume
    pm_vol_ratio = (pm_volume / avg_vol_10d) if avg_vol_10d > 0 else 0.0

    if mode == "intraday":
        proj_rvol = calc_projected_rvol(volume, avg_vol_10d, elapsed_minutes, total_minutes)
        proj_turnover = calc_projected_turnover(turnover, elapsed_minutes, total_minutes)
        eff_rvol = round(max(proj_rvol, raw_rvol_10d), 2)
    else:
        proj_rvol = round(raw_rvol_10d, 2)
        proj_turnover = turnover
        eff_rvol = round(raw_rvol_10d, 2)

    earnings_badge, earnings_days = _parse_earnings_badge(_f(vals[36]), _f(vals[37]), ref_date)

    return {
        "ticker": ticker,
        "name": str(vals[1] or ticker).strip(),
        "exchange": str(vals[2] or ""),
        "close": round(close_p, 2) if close_p is not None else None,
        "open": round(open_p, 2) if open_p is not None else None,
        "high": round(high_p, 2) if high_p is not None else None,
        "low": round(low_p, 2) if low_p is not None else None,
        "change_pct": round(change_pct, 2) if change_pct is not None else 0.0,
        "volume": volume,
        "avg_vol_10d": avg_vol_10d,
        "avg_vol_30d": avg_vol_30d,
        "cum_rvol_10d": cum_rvol_10d,
        "raw_rvol_10d": round(raw_rvol_10d, 2),
        "tv_intraday_rvol": round(tv_intraday_rvol, 2) if tv_intraday_rvol is not None else None,
        "proj_rvol": proj_rvol,
        "eff_rvol": eff_rvol,
        "turnover_usd": turnover,
        "proj_turnover_usd": proj_turnover,
        "market_cap_usd": mcap,
        "sector": sector,
        "industry": industry,
        "sector_zh": _sector_to_zh(sector, industry),
        "sma20": _f(vals[17]),
        "sma50": _f(vals[18]),
        "sma200": _f(vals[19]),
        "ema20": _f(vals[20]),
        "high_1m": _f(vals[21]),
        "high_3m": _f(vals[22]),
        "low_1m": _f(vals[23]),
        "high_52w": _f(vals[24]),
        "low_52w": _f(vals[25]),
        "rsi": round(_f(vals[26]), 1) if _f(vals[26]) is not None else None,
        "atr": _f(vals[27]),
        "vwap": _f(vals[28]),
        "gap_pct": round(_f(vals[29]), 2) if _f(vals[29]) is not None else None,
        "pm_close": round(pm_close, 2) if pm_close is not None else None,
        "pm_change_pct": round(pm_change, 2) if pm_change is not None else None,
        "pm_volume": pm_volume,
        "pm_gap_pct": round(pm_gap, 2) if pm_gap is not None else None,
        "pm_high": round(pm_high, 2) if pm_high is not None else None,
        "pm_low": round(pm_low, 2) if pm_low is not None else None,
        "pm_turnover_usd": pm_turnover,
        "pm_vol_ratio": round(pm_vol_ratio, 3),
        "earnings_badge": earnings_badge,
        "earnings_days": earnings_days,
    }


def scan_us_volume_anomalies(
    cfg: ScannerConfig,
    *,
    mode: ScanMode,
    elapsed_minutes: int,
    total_minutes: int,
    ref_date: date,
) -> list[dict[str, Any]]:
    """Query TradingView US Scanner and apply mode-specific volume/liquidity filters."""
    filters = _base_filters(cfg)

    if mode == "premarket":
        filters.extend(
            [
                {"left": "premarket_volume", "operation": "egreater", "right": cfg.min_premarket_volume},
                {"left": "average_volume_10d_calc", "operation": "egreater", "right": cfg.min_avg_vol_10d},
            ]
        )
        sort_by = "premarket_volume"
    elif mode == "intraday":
        frac = max(expected_cum_fraction(elapsed_minutes, total_minutes), 0.08)
        server_min_raw_rvol = round(max(0.12, frac * (cfg.min_rvol * 0.85)), 3)
        server_min_turnover = max(2_000_000.0, cfg.min_turnover_usd * frac * 0.7)
        filters.extend(
            [
                {"left": "average_volume_10d_calc", "operation": "egreater", "right": cfg.min_avg_vol_10d},
                {"left": "relative_volume_10d_calc", "operation": "egreater", "right": server_min_raw_rvol},
                {"left": "Value.Traded", "operation": "egreater", "right": server_min_turnover},
            ]
        )
        sort_by = "relative_volume_10d_calc"
    else:  # close
        filters.extend(
            [
                {"left": "average_volume_10d_calc", "operation": "egreater", "right": cfg.min_avg_vol_10d},
                {"left": "relative_volume_10d_calc", "operation": "egreater", "right": cfg.min_rvol},
                {"left": "Value.Traded", "operation": "egreater", "right": cfg.min_turnover_usd},
            ]
        )
        sort_by = "relative_volume_10d_calc"

    payload = {
        "filter": filters,
        "options": {"lang": "en"},
        "markets": ["america"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": TV_COLUMNS,
        "sort": {"sortBy": sort_by, "sortOrder": "desc"},
        "range": [0, cfg.tv_fetch_limit],
    }

    raw_rows = _post_tv_scan(payload)
    logger.info("TradingView [%s] returned %d raw rows", mode, len(raw_rows))

    candidates: list[dict[str, Any]] = []
    min_eff_rvol = (
        cfg.early_open_min_rvol
        if mode == "intraday" and elapsed_minutes <= 20
        else cfg.min_rvol
    )

    for row in raw_rows:
        item = _parse_row(
            row.get("d", []),
            mode=mode,
            elapsed_minutes=elapsed_minutes,
            total_minutes=total_minutes,
            ref_date=ref_date,
        )
        if not item:
            continue

        if mode == "premarket":
            if item["pm_volume"] < cfg.min_premarket_volume:
                continue
            if item["pm_turnover_usd"] < cfg.min_premarket_turnover_usd:
                continue
            if item["pm_vol_ratio"] < cfg.min_premarket_vol_ratio:
                continue
            pm_chg = item["pm_change_pct"]
            if pm_chg is None or abs(pm_chg) < cfg.min_premarket_abs_change_pct:
                continue
            candidates.append(item)
        else:
            if item["eff_rvol"] < min_eff_rvol:
                continue
            if mode == "intraday":
                if (
                    item["turnover_usd"] < cfg.min_turnover_usd
                    and item["proj_turnover_usd"] < cfg.min_turnover_usd
                ):
                    continue
            else:
                if item["turnover_usd"] < cfg.min_turnover_usd:
                    continue

            abs_chg = abs(item["change_pct"])
            if abs_chg < cfg.min_abs_change_pct and item["eff_rvol"] < cfg.extreme_rvol_bypass_change:
                continue
            candidates.append(item)

    if mode == "premarket":
        candidates.sort(key=lambda x: (x["pm_vol_ratio"], abs(x["pm_change_pct"] or 0.0)), reverse=True)
    else:
        candidates.sort(key=lambda x: (x["eff_rvol"], abs(x["change_pct"])), reverse=True)

    logger.info("TradingView [%s] passed local filters: %d candidates", mode, len(candidates))
    return candidates
