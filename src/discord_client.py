"""Multi-webhook Discord client with 429 retry, error isolation, and dry-run JSON export."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import requests

logger = logging.getLogger(__name__)


class DiscordClient:
    def __init__(
        self,
        webhooks: Sequence[str],
        *,
        dry_run: bool = False,
        output_dir: Path | str = "output",
        job_name: str = "default",
        username: str = "美股量能異動雷達",
        timeout: int = 25,
    ) -> None:
        self.webhooks = [u.strip() for u in webhooks if u and u.strip()]
        self.dry_run = dry_run
        self.output_dir = Path(output_dir) / job_name
        self.username = username
        self.timeout = timeout
        self._counter = 0

        if not self.dry_run and not self.webhooks:
            raise ValueError(
                "No Discord Webhook configured. Set US_VOL_ANOMALY_DISCORD_WEBHOOK_URL "
                "(or DISCORD_WEBHOOK_URL), or run with --dry-run."
            )

    def send(
        self,
        *,
        content: str | None = None,
        embeds: list[dict[str, Any]] | None = None,
        username: str | None = None,
    ) -> dict[str, Any]:
        self._counter += 1
        payload: dict[str, Any] = {"username": username or self.username}
        if content:
            payload["content"] = content[:2000]
        if embeds:
            payload["embeds"] = embeds

        if self.dry_run:
            self.output_dir.mkdir(parents=True, exist_ok=True)
            out_path = self.output_dir / f"payload_{self._counter:02d}.json"
            out_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
            logger.info("[DRY-RUN] Saved Discord payload to %s", out_path)
            return {
                "dry_run": True,
                "saved_path": str(out_path),
                "webhook_targets": len(self.webhooks),
            }

        sent = 0
        errors: list[str] = []
        for idx, url in enumerate(self.webhooks, start=1):
            ok = False
            for attempt in range(3):
                try:
                    resp = requests.post(url, json=payload, timeout=self.timeout)
                    if resp.status_code == 429:
                        retry_after = float(resp.json().get("retry_after", 2.0))
                        logger.warning("Discord 429 on webhook #%d; retrying in %.1fs", idx, retry_after)
                        time.sleep(min(retry_after + 0.5, 10.0))
                        continue
                    resp.raise_for_status()
                    ok = True
                    sent += 1
                    break
                except Exception as exc:
                    if attempt == 2:
                        errors.append(f"webhook#{idx}: {exc}")
                        logger.error("Discord send failed on webhook #%d: %s", idx, exc)
                    else:
                        time.sleep(1.5 * (attempt + 1))
            if ok and idx < len(self.webhooks):
                time.sleep(0.4)

        if sent == 0 and errors:
            raise RuntimeError(f"All Discord webhooks failed: {'; '.join(errors)}")

        return {"dry_run": False, "sent": sent, "total": len(self.webhooks), "errors": errors}
