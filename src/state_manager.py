"""Daily deduplication/escalation state machine, 30-day streak history, and close CSV logger."""

from __future__ import annotations

import csv
import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from src.patterns import BULLISH_PATTERNS
from src.rvol_curve import rvol_tier

logger = logging.getLogger(__name__)

LOG_COLUMNS = [
    "date",
    "ticker",
    "name",
    "exchange",
    "close",
    "change_pct",
    "volume",
    "avg_vol_10d",
    "rvol",
    "turnover_usd",
    "market_cap_usd",
    "pattern",
    "side",
    "sector_zh",
    "earnings_badge",
]


def _default_state(ny_date: str) -> dict[str, Any]:
    return {
        "date": ny_date,
        "premarket_alerts": {},
        "intraday_alerts": {},
        "close_sent": False,
    }


def load_state(path: Path, ny_date: str) -> dict[str, Any]:
    if not path.exists():
        return _default_state(ny_date)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict) or data.get("date") != ny_date:
            return _default_state(ny_date)
        data.setdefault("premarket_alerts", {})
        data.setdefault("intraday_alerts", {})
        data.setdefault("close_sent", False)
        return data
    except Exception as exc:
        logger.warning("Failed to read state %s (%s); resetting.", path, exc)
        return _default_state(ny_date)


def save_state(path: Path, state: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def load_history(path: Path) -> dict[str, list[str]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        days = data.get("days", {}) if isinstance(data, dict) else {}
        return {str(k): list(v) for k, v in days.items() if isinstance(v, list)}
    except Exception as exc:
        logger.warning("Failed to read history %s (%s); starting fresh.", path, exc)
        return {}


def save_history(path: Path, days: dict[str, list[str]], retention_days: int = 30) -> None:
    sorted_keys = sorted(days.keys())[-retention_days:]
    trimmed = {k: sorted(set(days[k])) for k in sorted_keys}
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps({"days": trimmed}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )


def calc_streak_days(history_days: dict[str, list[str]], ticker: str, current_ny_date: str) -> int:
    """Count consecutive recent trading days (including today) this ticker appeared in history."""
    prior_dates = sorted(d for d in history_days.keys() if d < current_ny_date)
    streak = 1  # Include today
    for d in reversed(prior_dates):
        if ticker in history_days.get(d, []):
            streak += 1
        else:
            break
    return streak


def _minutes_since(iso_ts: str | None, now_utc: datetime) -> float:
    if not iso_ts:
        return 9999.0
    try:
        prev = datetime.fromisoformat(iso_ts.replace("Z", "+00:00"))
        return max(0.0, (now_utc - prev).total_seconds() / 60.0)
    except Exception:
        return 9999.0


def filter_premarket_alerts(
    candidates: list[dict[str, Any]],
    state: dict[str, Any],
    *,
    force_send: bool = False,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Filter premarket candidates through dedup/escalation and update state in-place."""
    ts_now = (now_utc or datetime.now(timezone.utc)).replace(microsecond=0)
    iso_now = ts_now.isoformat().replace("+00:00", "Z")
    seen: dict[str, Any] = state.setdefault("premarket_alerts", {})
    triggered: list[dict[str, Any]] = []

    for item in candidates:
        tk = item["ticker"]
        pm_vol = int(item.get("pm_volume") or 0)
        pm_chg = float(item.get("pm_change_pct") or 0.0)
        prev = seen.get(tk)

        reason: str | None = None
        if force_send or prev is None:
            reason = "🆕 新觸發" if prev is None else "🔁 強制重推"
        else:
            prev_vol = int(prev.get("pm_vol") or 0)
            prev_chg = float(prev.get("pm_chg") or 0.0)
            if prev_vol > 0 and pm_vol >= prev_vol * 2.0:
                reason = "⬆️ 盤前量倍增"
            elif abs(pm_chg) - abs(prev_chg) >= 3.0:
                reason = "⬆️ 盤前波幅擴大"

        if reason:
            item["alert_reason"] = reason
            triggered.append(item)
            seen[tk] = {
                "pm_vol": max(pm_vol, int(prev.get("pm_vol", 0)) if prev else 0),
                "pm_chg": pm_chg,
                "pm_close": item.get("pm_close"),
                "pattern": item.get("pattern"),
                "alert_count": (int(prev.get("alert_count", 0)) if prev else 0) + 1,
                "last_ts": iso_now,
            }

    return triggered


def filter_intraday_alerts(
    candidates: list[dict[str, Any]],
    state: dict[str, Any],
    *,
    force_send: bool = False,
    now_utc: datetime | None = None,
) -> list[dict[str, Any]]:
    """Filter intraday radar candidates with tier-escalation & pattern-flip logic."""
    ts_now = (now_utc or datetime.now(timezone.utc)).replace(microsecond=0)
    iso_now = ts_now.isoformat().replace("+00:00", "Z")
    seen: dict[str, Any] = state.setdefault("intraday_alerts", {})
    triggered: list[dict[str, Any]] = []

    for item in candidates:
        tk = item["ticker"]
        eff_rvol = float(item.get("eff_rvol") or 0.0)
        tier = rvol_tier(eff_rvol)
        pattern = str(item.get("pattern") or "")
        prev = seen.get(tk)

        reason: str | None = None
        if force_send or prev is None:
            reason = "🆕 新觸發" if prev is None else "🔁 強制重推"
        else:
            prev_tier = int(prev.get("tier") or 0)
            prev_pattern = str(prev.get("last_pattern") or "")
            prev_rvol = float(prev.get("max_rvol") or 0.0)
            prev_bull = prev_pattern in BULLISH_PATTERNS
            curr_bull = pattern in BULLISH_PATTERNS
            elapsed_since = _minutes_since(prev.get("last_ts"), ts_now)

            if tier > prev_tier:
                reason = f"⬆️ 放量升級 T{prev_tier}→T{tier}"
            elif prev_bull != curr_bull and prev_pattern != pattern:
                reason = "🔄 形態轉向"
            elif elapsed_since >= 90.0 and eff_rvol >= prev_rvol + 1.5:
                reason = "⬆️ 持續放量"

        if reason:
            item["alert_reason"] = reason
            item["rvol_tier"] = tier
            triggered.append(item)
            seen[tk] = {
                "tier": max(tier, int(prev.get("tier", 0)) if prev else 0),
                "max_rvol": round(max(eff_rvol, float(prev.get("max_rvol", 0.0)) if prev else 0.0), 2),
                "last_pattern": pattern,
                "last_ts": iso_now,
                "alert_count": (int(prev.get("alert_count", 0)) if prev else 0) + 1,
            }

    return triggered


def append_close_log_csv(path: Path, ny_date: str, items: list[dict[str, Any]]) -> int:
    """Append close-summary records to volume_log.csv, deduplicating by (date, ticker)."""
    existing_keys: set[tuple[str, str]] = set()
    rows_to_keep: list[dict[str, str]] = []

    if path.exists():
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            for row in reader:
                key = (row.get("date", ""), row.get("ticker", ""))
                if key[0] == ny_date:
                    # Replace today's rows on re-run so close log stays clean
                    continue
                if key not in existing_keys:
                    existing_keys.add(key)
                    rows_to_keep.append(row)

    new_rows: list[dict[str, Any]] = []
    seen_today: set[str] = set()
    for item in items:
        tk = item["ticker"]
        if tk in seen_today:
            continue
        seen_today.add(tk)
        new_rows.append(
            {
                "date": ny_date,
                "ticker": tk,
                "name": item.get("name", ""),
                "exchange": item.get("exchange", ""),
                "close": item.get("close", ""),
                "change_pct": item.get("change_pct", ""),
                "volume": item.get("volume", ""),
                "avg_vol_10d": item.get("avg_vol_10d", ""),
                "rvol": item.get("eff_rvol", ""),
                "turnover_usd": round(float(item.get("turnover_usd") or 0.0), 2),
                "market_cap_usd": round(float(item.get("market_cap_usd") or 0.0), 2),
                "pattern": item.get("pattern", ""),
                "side": item.get("side", ""),
                "sector_zh": item.get("sector_zh", ""),
                "earnings_badge": item.get("earnings_badge") or "",
            }
        )

    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=LOG_COLUMNS)
        writer.writeheader()
        for r in rows_to_keep:
            writer.writerow({k: r.get(k, "") for k in LOG_COLUMNS})
        for r in new_rows:
            writer.writerow({k: r.get(k, "") for k in LOG_COLUMNS})

    return len(new_rows)
