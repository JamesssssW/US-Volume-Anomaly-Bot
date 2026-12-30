"""Discord Embed formatter for premarket, intraday radar, and close summary volume anomaly reports."""

from __future__ import annotations

from collections import Counter
from typing import Any

from src.config import ScannerConfig
from src.market_calendar import SessionInfo
from src.patterns import (
    PAT_BREAKOUT,
    PAT_CLIMAX_ABSORB,
    PAT_CLIMAX_TOP,
    PAT_DISTRIBUTION,
    PAT_IGNITION,
)

COLOR_PREMARKET = 0x3B82F6  # Blue
COLOR_INTRADAY_BULL = 0x10B981  # Emerald
COLOR_INTRADAY_BEAR = 0xEF4444  # Red
COLOR_CLOSE_BULL = 0x10B981
COLOR_CLOSE_BEAR = 0xEF4444
COLOR_FOLLOWTHROUGH = 0x8B5CF6  # Purple

MAX_DESC_LEN = 3900


def _fmt_usd(val: float | None) -> str:
    if not val:
        return "$0"
    if val >= 1e9:
        return f"${val / 1e9:.1f}B"
    if val >= 1e6:
        return f"${val / 1e6:.0f}M"
    if val >= 1e3:
        return f"${val / 1e3:.0f}K"
    return f"${val:.0f}"


def _fmt_vol(val: int | None) -> str:
    if not val:
        return "0"
    if val >= 1e6:
        return f"{val / 1e6:.2f}M"
    if val >= 1e3:
        return f"{val / 1e3:.0f}K"
    return str(val)


def _fmt_chg(chg: float | None) -> str:
    if chg is None:
        return "0.0%"
    sign = "+" if chg > 0 else ""
    return f"{sign}{chg:.1f}%"


def _fmt_badges(badges: list[str]) -> str:
    if not badges:
        return ""
    return " " + " ".join(f"`{b}`" for b in badges)


def _join_lines_safe(lines: list[str], limit: int = MAX_DESC_LEN) -> str:
    out: list[str] = []
    total = 0
    for line in lines:
        add = len(line) + (1 if out else 0)
        if total + add > limit:
            out.append("…（其餘標的已省略以符合 Discord 字數上限）")
            break
        out.append(line)
        total += add
    return "\n".join(out)


def format_futu_link(ticker: str) -> str:
    """Format ticker as a Futu HK US-stock hyperlink (matching US-Stock-RS-Bot)."""
    futu_symbol = str(ticker).strip().upper().replace("-", ".")
    return f"[**{ticker}**](https://www.futunn.com/hk/stock/{futu_symbol}-US)"


def _format_premarket_row(item: dict[str, Any]) -> str:
    tk = item["ticker"]
    pat = item.get("pattern", "")
    reason = item.get("alert_reason", "")
    badges = _fmt_badges(item.get("badges") or [])
    pm_p = item.get("pm_close") or item.get("close") or 0.0
    pm_chg = _fmt_chg(item.get("pm_change_pct"))
    pm_vol = _fmt_vol(item.get("pm_volume"))
    pm_ratio_pct = (item.get("pm_vol_ratio") or 0.0) * 100.0
    pm_val = _fmt_usd(item.get("pm_turnover_usd"))
    mcap = _fmt_usd(item.get("market_cap_usd"))
    sec = item.get("sector_zh", "美股")
    reason_tag = f" `{reason}`" if reason else ""
    return (
        f"{format_futu_link(tk)} `{pat}`{reason_tag}{badges}\n"
        f"> `${pm_p:.2f}` (**{pm_chg}**) · 盤前量 **{pm_vol}** (佔10日均量 **{pm_ratio_pct:.0f}%**) · "
        f"成交額 `{pm_val}` · 市值 `{mcap}` · {sec}"
    )


def _format_market_context(market_context: dict[str, Any] | None) -> list[str]:
    if not market_context or not market_context.get("benchmarks"):
        return []
    slot_label = market_context.get("slot_label", "同時段")
    regime = market_context.get("regime", "⚪ 大市量能參考")
    lines = [f"**🌐 大市同時段量能比較（{slot_label}）** — `{regime}`"]
    for b in market_context["benchmarks"]:
        tk = b.get("ticker", "")
        chg = _fmt_chg(b.get("change_pct"))
        vs_yday = b.get("vs_yday_slot")
        vs_5d = b.get("vs_5d_slot")
        tv_rvol = b.get("tv_rvol")
        if vs_yday is not None and vs_5d is not None:
            vol_txt = f"{slot_label}量 **{vs_yday:.2f}x** 昨日 / **{vs_5d:.2f}x** 5日均"
        elif vs_yday is not None:
            vol_txt = f"{slot_label}量 **{vs_yday:.2f}x** 昨日"
        elif tv_rvol is not None:
            vol_txt = f"RVOL **{tv_rvol:.2f}x** (10日均)"
        else:
            vol_txt = "量能暫缺"
        lines.append(f"• {format_futu_link(tk)} `{chg}` · {vol_txt}")
    lines.append("")
    return lines


def _format_regular_row(item: dict[str, Any], *, is_intraday: bool) -> str:
    tk = item["ticker"]
    pat = item.get("pattern", "")
    reason = item.get("alert_reason", "") if is_intraday else ""
    badges = _fmt_badges(item.get("badges") or [])
    price = item.get("close") or 0.0
    chg = _fmt_chg(item.get("change_pct"))
    eff_rvol = item.get("eff_rvol") or 0.0
    cum_rvol = item.get("cum_rvol_10d")
    if cum_rvol is None:
        cum_rvol = item.get("raw_rvol_10d") or 0.0
    turnover = _fmt_usd(item.get("turnover_usd"))
    mcap = _fmt_usd(item.get("market_cap_usd"))
    sec = item.get("sector_zh", "美股")
    reason_tag = f" `{reason}`" if reason else ""

    slot_label = item.get("slot_label") or "同段"
    vs_yday = item.get("vs_yday_slot")
    vs_5d = item.get("vs_5d_slot")
    slot_part = ""
    if vs_yday is not None and vs_5d is not None:
        slot_part = f"{slot_label}量 **{vs_yday:.1f}x** 昨日 / **{vs_5d:.1f}x** 5日均 · "
    elif vs_yday is not None:
        slot_part = f"{slot_label}量 **{vs_yday:.1f}x** 昨日 · "

    if is_intraday:
        rvol_txt = f"{slot_part}校正 **RVOL {eff_rvol:.1f}x** (累計 {cum_rvol:.2f}x)"
    else:
        rvol_txt = f"{slot_part}**RVOL {eff_rvol:.1f}x**"

    extra = ""
    if pat == PAT_CLIMAX_TOP and item.get("upper_wick_pct"):
        extra = f" · 上影線 {item['upper_wick_pct']:.0f}%"
    elif pat == PAT_CLIMAX_ABSORB and item.get("lower_wick_pct"):
        extra = f" · 下影線 {item['lower_wick_pct']:.0f}%"

    return (
        f"{format_futu_link(tk)} `{pat}`{reason_tag}{badges}\n"
        f"> `${price:.2f}` (**{chg}**) · {rvol_txt} · 成交額 `{turnover}` · 市值 `{mcap}` · {sec}{extra}"
    )


def _time_header(session: SessionInfo) -> str:
    ny_str = session.ny_now.strftime("%Y-%m-%d %H:%M ET")
    hk_str = session.hk_now.strftime("%H:%M HKT")
    early_note = " · 半日市 13:00 ET" if session.is_early_close else ""
    return f"{ny_str} ({hk_str}{early_note})"


def build_premarket_embeds(
    alerts: list[dict[str, Any]],
    session: SessionInfo,
    cfg: ScannerConfig,
) -> list[dict[str, Any]]:
    bulls = [x for x in alerts if x.get("side") == "bull"]
    bears = [x for x in alerts if x.get("side") != "bull"]

    lines = [
        f"`門檻：市值 ≥ {_fmt_usd(cfg.min_market_cap_usd)} · 盤前額 ≥ {_fmt_usd(cfg.min_premarket_turnover_usd)} · 盤前量 ≥ {int(cfg.min_premarket_vol_ratio * 100)}% 均量 · |漲跌| ≥ {cfg.min_premarket_abs_change_pct:.1f}%`",
        f"本輪觸發 **{len(alerts)}** 隻（多頭 {len(bulls)} / 空頭 {len(bears)}）",
        "",
    ]

    if bulls:
        lines.append("**🌅 盤前放量急升**")
        lines.extend(_format_premarket_row(x) for x in bulls)
        lines.append("")
    if bears:
        lines.append("**🌧️ 盤前放量急跌**")
        lines.extend(_format_premarket_row(x) for x in bears)

    return [
        {
            "title": f"🌅 美股盤前量能異動｜{_time_header(session)}",
            "description": _join_lines_safe(lines),
            "color": COLOR_PREMARKET,
            "footer": {"text": "US-Volume-Anomaly-Bot · Premarket Radar"},
        }
    ]


def build_intraday_embeds(
    alerts: list[dict[str, Any]],
    session: SessionInfo,
    cfg: ScannerConfig,
    market_context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    bulls = [x for x in alerts if x.get("side") == "bull"]
    bears = [x for x in alerts if x.get("side") != "bull"]

    new_cnt = sum(1 for x in alerts if "新觸發" in str(x.get("alert_reason", "")))
    up_cnt = sum(1 for x in alerts if "升級" in str(x.get("alert_reason", "")) or "持續" in str(x.get("alert_reason", "")))
    flip_cnt = sum(1 for x in alerts if "轉向" in str(x.get("alert_reason", "")))

    if session.elapsed_minutes <= 20:
        title_base = "美股開市頭 15 分鐘量能雷達"
    elif session.elapsed_minutes <= 35:
        title_base = "美股開市頭 30 分鐘量能雷達"
    else:
        title_base = "美股盤中量能異動雷達"

    header_lines: list[str] = []
    header_lines.extend(_format_market_context(market_context))
    header_lines.extend(
        [
            f"`門檻：市值 ≥ {_fmt_usd(cfg.min_market_cap_usd)} · 成交額 ≥ {_fmt_usd(cfg.min_turnover_usd)} · 校正 RVOL ≥ {cfg.min_rvol:.1f}x`",
            f"本輪新觸發 **{new_cnt}** · 升級 **{up_cnt}** · 形態轉向 **{flip_cnt}**（開市第 {session.elapsed_minutes} 分鐘）",
            "",
        ]
    )

    footer_text = "US-Volume-Anomaly-Bot · Market Context + Same-Slot & U-Curve RVOL"
    embeds: list[dict[str, Any]] = []

    if bulls:
        bull_lines = [*header_lines, "**🚀 個股多頭與突破異動**"]
        bull_lines.extend(_format_regular_row(x, is_intraday=True) for x in bulls)
        embeds.append(
            {
                "title": f"📡 {title_base}（多頭異動）｜{_time_header(session)}",
                "description": _join_lines_safe(bull_lines),
                "color": COLOR_INTRADAY_BULL,
                "footer": {"text": footer_text},
            }
        )

    if bears:
        bear_lines = ([] if bulls else list(header_lines)) + ["**💥 個股派發與反轉警戒**"]
        bear_lines.extend(_format_regular_row(x, is_intraday=True) for x in bears)
        embeds.append(
            {
                "title": f"⚠️ {title_base}（派發反轉警戒）｜{_time_header(session)}",
                "description": _join_lines_safe(bear_lines),
                "color": COLOR_INTRADAY_BEAR,
                "footer": {"text": footer_text},
            }
        )

    return embeds


def build_close_embeds(
    all_candidates: list[dict[str, Any]],
    session: SessionInfo,
    cfg: ScannerConfig,
    premarket_state: dict[str, Any] | None = None,
    market_context: dict[str, Any] | None = None,
) -> list[dict[str, Any]]:
    bulls = [x for x in all_candidates if x.get("side") == "bull"][: cfg.close_max_per_side]
    bears = [x for x in all_candidates if x.get("side") != "bull"][: cfg.close_max_per_side]

    pat_counts = Counter(x.get("pattern") for x in all_candidates)
    stat_parts = [
        f"🚀突破 {pat_counts.get(PAT_BREAKOUT, 0)}",
        f"🔥啟動 {pat_counts.get(PAT_IGNITION, 0)}",
        f"🧲承接 {pat_counts.get(PAT_CLIMAX_ABSORB, 0)}",
        f"⚡見頂 {pat_counts.get(PAT_CLIMAX_TOP, 0)}",
        f"💥派發 {pat_counts.get(PAT_DISTRIBUTION, 0)}",
    ]

    embeds: list[dict[str, Any]] = []

    # Card 1: Market Context + Overview + Bullish Top N
    bull_lines: list[str] = []
    bull_lines.extend(_format_market_context(market_context))
    bull_lines.extend(
        [
            f"`門檻：市值 ≥ {_fmt_usd(cfg.min_market_cap_usd)} · 成交額 ≥ {_fmt_usd(cfg.min_turnover_usd)} · RVOL ≥ {cfg.min_rvol:.1f}x`",
            f"全日符合異動共 **{len(all_candidates)}** 隻｜" + " · ".join(stat_parts),
            "",
        ]
    )
    if bulls:
        bull_lines.append(f"**🚀 多頭放量 Top {len(bulls)}**")
        bull_lines.extend(_format_regular_row(x, is_intraday=False) for x in bulls)
    else:
        bull_lines.append("今日收市無符合門檻之多頭異常放量股。")

    embeds.append(
        {
            "title": f"📊 美股收市量能異動定稿（多頭）｜{_time_header(session)}",
            "description": _join_lines_safe(bull_lines),
            "color": COLOR_CLOSE_BULL,
            "footer": {"text": "US-Volume-Anomaly-Bot · Close Summary (1/2)"},
        }
    )

    # Card 2: Bearish / Distribution / Climax Top N
    bear_lines: list[str] = []
    if bears:
        bear_lines.append(f"**💥 派發與反轉警戒 Top {len(bears)}**")
        bear_lines.extend(_format_regular_row(x, is_intraday=False) for x in bears)
    else:
        bear_lines.append("今日收市無符合門檻之空頭派發或天量見頂警戒股。")

    embeds.append(
        {
            "title": f"⚠️ 美股收市量能異動定稿（派發／警戒）｜{_time_header(session)}",
            "description": _join_lines_safe(bear_lines),
            "color": COLOR_CLOSE_BEAR,
            "footer": {"text": "US-Volume-Anomaly-Bot · Close Summary (2/2)"},
        }
    )

    # Card 3 (Optional): Premarket -> Regular Close Follow-through
    if premarket_state:
        by_ticker = {x["ticker"]: x for x in all_candidates}
        ft_lines: list[str] = []
        for tk, pm_info in list(premarket_state.items())[:10]:
            pm_chg = float(pm_info.get("pm_chg") or 0.0)
            match = by_ticker.get(tk)
            if match:
                reg_chg = float(match.get("change_pct") or 0.0)
                if pm_chg > 0 and reg_chg >= pm_chg:
                    verdict = "✅ 真突破延續"
                elif pm_chg > 0 and reg_chg < 0:
                    verdict = "⚠️ 高開倒跌"
                elif pm_chg < 0 and reg_chg > 0:
                    verdict = "🧲 低開反包"
                else:
                    verdict = "📌 盤前異動延續"
                ft_lines.append(
                    f"{format_futu_link(tk)} {verdict} · 盤前 `{_fmt_chg(pm_chg)}` → 收盤 `{_fmt_chg(reg_chg)}` · RVOL **{match['eff_rvol']:.1f}x** `{match.get('pattern', '')}`"
                )
            else:
                ft_lines.append(
                    f"{format_futu_link(tk)} 💤 正股量能回落（未達收盤 {cfg.min_rvol:.1f}x）· 盤前 `{_fmt_chg(pm_chg)}`"
                )

        if ft_lines:
            embeds.append(
                {
                    "title": f"🔎 盤前異動 → 收盤延續追蹤｜{session.ny_date}",
                    "description": _join_lines_safe(ft_lines),
                    "color": COLOR_FOLLOWTHROUGH,
                    "footer": {"text": "US-Volume-Anomaly-Bot · Premarket Follow-through"},
                }
            )

    return embeds
