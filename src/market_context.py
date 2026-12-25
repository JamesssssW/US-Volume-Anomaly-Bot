"""Market-wide (SPY/QQQ/IWM) and individual same-time-of-day (15m/30m/intraday) volume comparison."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import pandas as pd
import requests
import yfinance as yf

from src.market_calendar import NY_TZ, ScanMode
from src.scanner import TV_HEADERS, TV_US_SCAN_URL

logger = logging.getLogger(__name__)

MARKET_BENCHMARKS: tuple[tuple[str, str], ...] = (
    ("SPY", "AMEX:SPY"),
    ("QQQ", "NASDAQ:QQQ"),
    ("IWM", "AMEX:IWM"),
)


def resolve_slot_window(elapsed_minutes: int, total_minutes: int, mode: ScanMode) -> tuple[int, str]:
    """Return (window_minutes, display_label) for same-time-of-day volume comparison."""
    if mode == "close" or elapsed_minutes >= total_minutes:
        return total_minutes, "全日"
    if elapsed_minutes <= 20:
        return 15, "頭15m"
    if elapsed_minutes <= 35:
        return 30, "頭30m"
    # Snap to nearest 15-minute bar boundary (floor, min 15)
    snapped = max(15, (elapsed_minutes // 15) * 15)
    return snapped, f"首{snapped}m"


def compute_same_slot_ratios_from_df(
    df: pd.DataFrame | None,
    window_minutes: int,
) -> dict[str, Any]:
    """Compute today's cumulative volume in [09:30, 09:30 + window_minutes) vs yesterday & 5-day avg.

    Expects a 15m (or finer) OHLCV DataFrame with a tz-aware DatetimeIndex (or UTC/NY convertible).
    """
    empty: dict[str, Any] = {
        "slot_vol": None,
        "yday_slot_vol": None,
        "avg_5d_slot_vol": None,
        "vs_yday_slot": None,
        "vs_5d_slot": None,
        "latest_close": None,
        "change_pct": None,
    }
    if df is None or df.empty or "Volume" not in df.columns:
        return empty

    work = df.copy()
    if work.index.tz is None:
        work.index = work.index.tz_localize(NY_TZ)
    else:
        work.index = work.index.tz_convert(NY_TZ)

    # Filter to regular market session bars [09:30, 09:30 + window_minutes)
    mins_of_day = work.index.hour * 60 + work.index.minute
    start_min = 9 * 60 + 30
    end_min = start_min + max(15, window_minutes)

    regular_all = work[(mins_of_day >= start_min) & (mins_of_day < start_min + 390)]
    if regular_all.empty:
        return empty

    slot_df = work[(mins_of_day >= start_min) & (mins_of_day < end_min)]
    if slot_df.empty:
        return empty

    daily_slot_vol = slot_df.groupby(slot_df.index.date)["Volume"].sum().sort_index()
    daily_slot_vol = daily_slot_vol[daily_slot_vol > 0]
    if daily_slot_vol.empty:
        return empty

    today_date = daily_slot_vol.index[-1]
    today_vol = float(daily_slot_vol.iloc[-1])

    prior = daily_slot_vol.iloc[:-1]
    yday_vol = float(prior.iloc[-1]) if len(prior) >= 1 else None
    avg_5d_vol = float(prior.tail(5).mean()) if len(prior) >= 1 else None

    vs_yday = round(today_vol / yday_vol, 2) if yday_vol and yday_vol > 0 else None
    vs_5d = round(today_vol / avg_5d_vol, 2) if avg_5d_vol and avg_5d_vol > 0 else None

    # Compute price change vs prior day's regular close
    daily_close = regular_all.groupby(regular_all.index.date)["Close"].last().sort_index()
    latest_close = round(float(daily_close.loc[today_date]), 2) if today_date in daily_close.index else None
    prev_closes = daily_close[daily_close.index < today_date]
    change_pct: float | None = None
    if latest_close is not None and len(prev_closes) >= 1:
        prev_c = float(prev_closes.iloc[-1])
        if prev_c > 0:
            change_pct = round(((latest_close - prev_c) / prev_c) * 100.0, 2)

    return {
        "slot_vol": int(today_vol),
        "yday_slot_vol": int(yday_vol) if yday_vol is not None else None,
        "avg_5d_slot_vol": int(avg_5d_vol) if avg_5d_vol is not None else None,
        "vs_yday_slot": vs_yday,
        "vs_5d_slot": vs_5d,
        "latest_close": latest_close,
        "change_pct": change_pct,
    }


def _fetch_tv_benchmarks() -> dict[str, dict[str, Any]]:
    """Fallback benchmark snapshot from TradingView if yfinance intraday bars are unavailable."""
    payload = {
        "symbols": {"tickers": [tv_sym for _, tv_sym in MARKET_BENCHMARKS], "query": {"types": []}},
        "columns": ["name", "close", "change", "volume", "average_volume_10d_calc", "relative_volume_10d_calc"],
    }
    try:
        resp = requests.post(TV_US_SCAN_URL, headers=TV_HEADERS, json=payload, timeout=15)
        resp.raise_for_status()
        out: dict[str, dict[str, Any]] = {}
        for row in resp.json().get("data", []) or []:
            vals = row.get("d", [])
            if len(vals) < 6 or not vals[0]:
                continue
            tk = str(vals[0]).upper()
            out[tk] = {
                "ticker": tk,
                "latest_close": round(float(vals[1]), 2) if vals[1] is not None else None,
                "change_pct": round(float(vals[2]), 2) if vals[2] is not None else None,
                "tv_rvol": round(float(vals[5]), 2) if vals[5] is not None else None,
            }
        return out
    except Exception as exc:
        logger.debug("TradingView benchmark fetch failed: %s", exc)
        return {}


def _fetch_single_benchmark_15m(ticker: str, window_minutes: int) -> tuple[str, dict[str, Any]]:
    try:
        df = yf.Ticker(ticker).history(period="7d", interval="15m", auto_adjust=False)
        metrics = compute_same_slot_ratios_from_df(df, window_minutes)
        metrics["ticker"] = ticker
        return ticker, metrics
    except Exception as exc:
        logger.debug("yfinance 15m benchmark fetch failed for %s: %s", ticker, exc)
        return ticker, {"ticker": ticker}


def classify_market_regime(benchmarks: dict[str, dict[str, Any]]) -> str:
    """Classify overall market volume-price regime from SPY & QQQ."""
    core = [benchmarks.get("SPY"), benchmarks.get("QQQ")]
    core = [b for b in core if b]
    if not core:
        return "⚪ 大市量能參考"

    vol_ratios = [
        b.get("vs_5d_slot") or b.get("vs_yday_slot") or b.get("tv_rvol")
        for b in core
    ]
    vol_ratios = [float(v) for v in vol_ratios if v is not None]
    chgs = [float(b["change_pct"]) for b in core if b.get("change_pct") is not None]

    avg_vol = sum(vol_ratios) / len(vol_ratios) if vol_ratios else 1.0
    avg_chg = sum(chgs) / len(chgs) if chgs else 0.0

    if avg_vol >= 1.20:
        if avg_chg >= 0.30:
            return "🟢 大市放量進攻"
        if avg_chg <= -0.30:
            return "🔴 大市放量承壓"
        return "🟠 大市放量分歧"
    if avg_vol <= 0.85:
        return "🟡 大市縮量震盪"
    return "⚪ 大市量能平穩"


def fetch_market_context(
    elapsed_minutes: int,
    total_minutes: int,
    *,
    mode: ScanMode,
) -> dict[str, Any]:
    """Fetch SPY/QQQ/IWM same-time-of-day volume comparison with TradingView fallback."""
    window_minutes, slot_label = resolve_slot_window(elapsed_minutes, total_minutes, mode)
    tv_snap = _fetch_tv_benchmarks()
    benchmarks: dict[str, dict[str, Any]] = {}

    with ThreadPoolExecutor(max_workers=3) as pool:
        futs = [pool.submit(_fetch_single_benchmark_15m, tk, window_minutes) for tk, _ in MARKET_BENCHMARKS]
        for fut in as_completed(futs):
            tk, yf_data = fut.result()
            merged = dict(tv_snap.get(tk, {"ticker": tk}))
            for k, v in yf_data.items():
                if v is not None:
                    merged[k] = v
            benchmarks[tk] = merged

    ordered = [benchmarks[tk] for tk, _ in MARKET_BENCHMARKS if tk in benchmarks]
    spy = benchmarks.get("SPY", {})
    spy_ratio = spy.get("vs_5d_slot") or spy.get("vs_yday_slot") or spy.get("tv_rvol")

    return {
        "slot_label": slot_label,
        "window_minutes": window_minutes,
        "regime": classify_market_regime(benchmarks),
        "benchmarks": ordered,
        "spy_ratio": float(spy_ratio) if spy_ratio is not None else None,
    }
