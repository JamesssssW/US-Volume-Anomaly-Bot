"""Selective yfinance enrichment for top candidates:
1. Prior 5-day quiet-volume & range compression (for Quiet-to-Surge Ignition detection).
2. Same-time-of-day volume comparison vs yesterday (1D) and 5-day average (5D) + relative to SPY.
"""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import yfinance as yf

from src.market_context import compute_same_slot_ratios_from_df

logger = logging.getLogger(__name__)


def _fetch_ticker_metrics(
    ticker: str,
    *,
    window_minutes: int | None = None,
    slot_label: str | None = None,
    spy_ratio: float | None = None,
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "quiet_vol_ratio": None,
        "range_compression": None,
        "slot_label": slot_label,
        "vs_yday_slot": None,
        "vs_5d_slot": None,
        "rel_to_spy_slot": None,
    }
    tk_obj = yf.Ticker(ticker)

    # 1. Daily bars for prior 5-day quiet-volume / range compression
    try:
        hist = tk_obj.history(period="2mo", interval="1d", auto_adjust=False)
        if hist is not None and len(hist) >= 12:
            prior = hist.iloc[:-1]
            if len(prior) >= 10:
                vol_5d = float(prior["Volume"].tail(5).mean())
                vol_30d = float(prior["Volume"].tail(30).mean())
                if vol_30d > 0:
                    out["quiet_vol_ratio"] = round(vol_5d / vol_30d, 2)

                pct_range = (prior["High"] - prior["Low"]) / prior["Close"].replace(0, float("nan"))
                pct_range = pct_range.dropna()
                if len(pct_range) >= 10:
                    rng_5d = float(pct_range.tail(5).mean())
                    rng_20d = float(pct_range.tail(20).mean())
                    if rng_20d > 0:
                        out["range_compression"] = round(rng_5d / rng_20d, 2)
    except Exception as exc:
        logger.debug("yfinance daily enrichment failed for %s: %s", ticker, exc)

    # 2. 15m intraday bars for same-time-of-day vs yesterday & 5-day avg
    if window_minutes is not None:
        try:
            df_15m = tk_obj.history(period="7d", interval="15m", auto_adjust=False)
            slot = compute_same_slot_ratios_from_df(df_15m, window_minutes)
            out["vs_yday_slot"] = slot.get("vs_yday_slot")
            out["vs_5d_slot"] = slot.get("vs_5d_slot")
            base_ratio = out["vs_5d_slot"] or out["vs_yday_slot"]
            if base_ratio is not None and spy_ratio and spy_ratio > 0:
                out["rel_to_spy_slot"] = round(base_ratio / spy_ratio, 2)
        except Exception as exc:
            logger.debug("yfinance 15m slot enrichment failed for %s: %s", ticker, exc)

    return out


def enrich_candidates(
    candidates: list[dict[str, Any]],
    *,
    top_n: int = 20,
    max_workers: int = 6,
    window_minutes: int | None = None,
    slot_label: str | None = None,
    spy_ratio: float | None = None,
) -> list[dict[str, Any]]:
    """Enrich top N candidates with quiet-volume setup and same-time-of-day volume ratios."""
    targets = candidates[:top_n]
    if not targets:
        return candidates

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {
            pool.submit(
                _fetch_ticker_metrics,
                c["ticker"],
                window_minutes=window_minutes,
                slot_label=slot_label,
                spy_ratio=spy_ratio,
            ): c
            for c in targets
        }
        for fut in as_completed(future_map):
            item = future_map[fut]
            try:
                metrics = fut.result()
            except Exception:
                metrics = {
                    "quiet_vol_ratio": None,
                    "range_compression": None,
                    "slot_label": slot_label,
                    "vs_yday_slot": None,
                    "vs_5d_slot": None,
                    "rel_to_spy_slot": None,
                }
            item.update(metrics)

    for item in candidates[top_n:]:
        item.setdefault("quiet_vol_ratio", None)
        item.setdefault("range_compression", None)
        item.setdefault("slot_label", slot_label)
        item.setdefault("vs_yday_slot", None)
        item.setdefault("vs_5d_slot", None)
        item.setdefault("rel_to_spy_slot", None)

    return candidates
