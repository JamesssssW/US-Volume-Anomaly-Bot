"""Selective yfinance enrichment for top candidates (5-day quiet-volume & range compression)."""

from __future__ import annotations

import logging
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any

import yfinance as yf

logger = logging.getLogger(__name__)


def _fetch_quiet_metrics(ticker: str) -> dict[str, float | None]:
    """Fetch 45-day daily bars for a ticker and compute prior 5d/30d volume and 5d/20d range ratios."""
    try:
        hist = yf.Ticker(ticker).history(period="2mo", interval="1d", auto_adjust=False)
        if hist is None or len(hist) < 12:
            return {"quiet_vol_ratio": None, "range_compression": None}

        # Exclude the latest bar (which may be today's surge bar) so we measure the setup BEFORE the surge.
        prior = hist.iloc[:-1]
        if len(prior) < 10:
            return {"quiet_vol_ratio": None, "range_compression": None}

        vol_5d = float(prior["Volume"].tail(5).mean())
        vol_30d = float(prior["Volume"].tail(30).mean())
        quiet_vol_ratio = round(vol_5d / vol_30d, 2) if vol_30d > 0 else None

        pct_range = (prior["High"] - prior["Low"]) / prior["Close"].replace(0, float("nan"))
        pct_range = pct_range.dropna()
        if len(pct_range) >= 10:
            rng_5d = float(pct_range.tail(5).mean())
            rng_20d = float(pct_range.tail(20).mean())
            range_compression = round(rng_5d / rng_20d, 2) if rng_20d > 0 else None
        else:
            range_compression = None

        return {
            "quiet_vol_ratio": quiet_vol_ratio,
            "range_compression": range_compression,
        }
    except Exception as exc:
        logger.debug("yfinance enrichment failed for %s: %s", ticker, exc)
        return {"quiet_vol_ratio": None, "range_compression": None}


def enrich_candidates(
    candidates: list[dict[str, Any]],
    *,
    top_n: int = 20,
    max_workers: int = 6,
) -> list[dict[str, Any]]:
    """Enrich top N candidates with prior 5-day volume contraction & range compression metrics."""
    targets = candidates[:top_n]
    if not targets:
        return candidates

    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        future_map = {pool.submit(_fetch_quiet_metrics, c["ticker"]): c for c in targets}
        for fut in as_completed(future_map):
            item = future_map[fut]
            try:
                metrics = fut.result()
            except Exception:
                metrics = {"quiet_vol_ratio": None, "range_compression": None}
            item.update(metrics)

    for item in candidates[top_n:]:
        item.setdefault("quiet_vol_ratio", None)
        item.setdefault("range_compression", None)

    return candidates
