"""CLI entrypoint for US-Volume-Anomaly-Bot (premarket / intraday / close / auto)."""

from __future__ import annotations

import argparse
import logging
import sys
from pathlib import Path

from src.config import ScannerConfig
from src.discord_client import DiscordClient
from src.enricher import enrich_candidates
from src.formatter import build_close_embeds, build_intraday_embeds, build_premarket_embeds
from src.market_calendar import resolve_session
from src.market_context import fetch_market_context
from src.patterns import classify_pattern
from src.scanner import scan_us_volume_anomalies
from src.state_manager import (
    append_close_log_csv,
    calc_streak_days,
    filter_intraday_alerts,
    filter_premarket_alerts,
    load_history,
    load_state,
    save_history,
    save_state,
)

logger = logging.getLogger("us_volume_anomaly")


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="US Stock Volume Anomaly Scanner -> Discord")
    parser.add_argument(
        "--mode",
        choices=["auto", "premarket", "intraday", "close"],
        default="auto",
        help="Scan mode (default: auto based on America/New_York time)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Save Discord Embed payloads to output/ without sending to Discord or mutating state",
    )
    parser.add_argument(
        "--force",
        action="store_true",
        help="Bypass NYSE holiday skip and daily deduplication",
    )
    parser.add_argument(
        "--skip-enrich",
        action="store_true",
        help="Skip yfinance 5-day contraction & 15m slot enrichment (faster offline/quick test)",
    )
    parser.add_argument("--verbose", action="store_true", help="Enable debug logging")
    return parser.parse_args(argv)


def run_scan(args: argparse.Namespace, cfg: ScannerConfig) -> int:
    session = resolve_session(args.mode)
    logger.info(
        "Session resolved: mode=%s ny_date=%s ny=%s hk=%s trading=%s early_close=%s elapsed=%d/%d",
        session.mode,
        session.ny_date,
        session.ny_now.strftime("%H:%M"),
        session.hk_now.strftime("%H:%M"),
        session.is_trading_day,
        session.is_early_close,
        session.elapsed_minutes,
        session.total_minutes,
    )

    if not session.is_trading_day and not args.force:
        logger.info("NYSE is closed on %s; skipping silently.", session.ny_date)
        return 0

    market_context = None
    if session.mode != "premarket":
        market_context = fetch_market_context(
            session.elapsed_minutes,
            session.total_minutes,
            mode=session.mode,
        )
        logger.info(
            "Market context [%s]: %s",
            market_context.get("slot_label"),
            market_context.get("regime"),
        )

    candidates = scan_us_volume_anomalies(
        cfg,
        mode=session.mode,
        elapsed_minutes=session.elapsed_minutes,
        total_minutes=session.total_minutes,
        ref_date=session.ny_now.date(),
    )

    if session.mode != "premarket" and not args.skip_enrich and candidates:
        enrich_candidates(
            candidates,
            top_n=cfg.enrich_top_n,
            window_minutes=market_context.get("window_minutes") if market_context else None,
            slot_label=market_context.get("slot_label") if market_context else None,
            spy_ratio=market_context.get("spy_ratio") if market_context else None,
        )

    history_days = load_history(cfg.history_path)
    state = load_state(cfg.state_path, session.ny_date)

    for item in candidates:
        streak = calc_streak_days(history_days, item["ticker"], session.ny_date)
        classify_pattern(item, mode=session.mode, streak_days=streak)

    # Sort by anomaly score for crisp ranking
    candidates.sort(key=lambda x: x.get("anomaly_score", 0.0), reverse=True)

    client = DiscordClient(
        cfg.webhooks,
        dry_run=args.dry_run,
        output_dir=cfg.output_dir,
        job_name=session.mode,
    )

    if session.mode == "premarket":
        alerts = filter_premarket_alerts(candidates, state, force_send=args.force)[: cfg.premarket_max_alerts]
        if not alerts:
            logger.info("No new/escalated premarket volume anomalies; staying silent.")
            return 0
        embeds = build_premarket_embeds(alerts, session, cfg)
        client.send(embeds=embeds)
        if not args.dry_run:
            save_state(cfg.state_path, state)
        logger.info("Sent %d premarket alerts.", len(alerts))
        return 0

    if session.mode == "intraday":
        alerts = filter_intraday_alerts(candidates, state, force_send=args.force)[: cfg.intraday_max_alerts]
        if not alerts:
            logger.info("No new/escalated intraday volume anomalies; staying silent.")
            return 0
        embeds = build_intraday_embeds(alerts, session, cfg, market_context=market_context)
        total_chars = sum(
            len(e.get("title", "")) + len(e.get("description", "")) + len(e.get("footer", {}).get("text", ""))
            for e in embeds
        )
        if len(embeds) > 1 and total_chars > 5500:
            for embed in embeds:
                client.send(embeds=[embed])
        else:
            client.send(embeds=embeds)
        if not args.dry_run:
            save_state(cfg.state_path, state)
        logger.info("Sent %d intraday radar alerts.", len(alerts))
        return 0

    # Close summary: always send (serves as daily heartbeat) and update history/log
    embeds = build_close_embeds(
        candidates,
        session,
        cfg,
        premarket_state=state.get("premarket_alerts") or None,
        market_context=market_context,
    )
    # Send embeds individually if >2 to stay well under Discord 6000-char total embed cap
    for embed in embeds:
        client.send(embeds=[embed])

    if not args.dry_run:
        state["close_sent"] = True
        save_state(cfg.state_path, state)
        history_days[session.ny_date] = [c["ticker"] for c in candidates]
        save_history(cfg.history_path, history_days, retention_days=cfg.history_retention_days)
        logged = append_close_log_csv(cfg.log_csv_path, session.ny_date, candidates)
        logger.info("Close summary sent; persisted %d tickers to history & volume_log.csv.", logged)
    else:
        logger.info("[DRY-RUN] Close summary generated (%d embeds, %d candidates).", len(embeds), len(candidates))

    return 0


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )
    cfg = ScannerConfig.from_env(Path(__file__).resolve().parent)
    try:
        return run_scan(args, cfg)
    except Exception as exc:
        logger.exception("US-Volume-Anomaly-Bot failed: %s", exc)
        if not args.dry_run and cfg.error_webhooks:
            try:
                err_client = DiscordClient(cfg.error_webhooks, dry_run=False, username="Volume Bot 告警")
                err_client.send(content=f"⚠️ **US-Volume-Anomaly-Bot 執行失敗** (`mode={args.mode}`): `{exc}`")
            except Exception:
                logger.exception("Failed to send error alert to Discord.")
        return 1


if __name__ == "__main__":
    sys.exit(main())
