# US-Volume-Anomaly-Bot

自動化美股成交量異動掃描與量價形態雷達（GitHub Actions + Cloudflare Worker `us-market-scheduler` + Discord Webhook）。

## 核心功能

- **三模式全時段覆蓋**：
  - **盤前異動（`premarket`）**：美東 `08:15 / 08:45 / 09:15`，捕捉盤前爆量跳空高開／急跌。
  - **盤中雷達（`intraday`）**：美東 `09:45`（開市頭 15 分鐘）、`10:00`（開市頭 30 分鐘）及 `10:15–15:45` 每 30 分鐘（`:15 / :45`）。卡片頂部先呈獻 **大市同時段量能比較（SPY / QQQ / IWM vs 昨日 & 5日均）**，再列出個股 **同段比昨日 / 5日均 ＋ U 型曲線校正 RVOL**；無新觸發／升級／形態反轉時靜默不洗版。
  - **收市定稿（`close`）**：美東 `16:15` 固定推送大市量能總覽、多頭 Top 10、派發／警戒 Top 10 與「盤前 → 收盤延續追蹤」，並更新 30 日 `history.json` 與 `volume_log.csv`。
- **中小型至大型動能美股池**：排除 ETF、權證、優先股與仙股，預設門檻：**市值 ≥ \$500M、成交額 ≥ \$20M、RVOL ≥ 2.5x**（開市首 20 分鐘提高至 `3.0x` 防噪）。
- **六大異常量價形態標籤**（零 LLM 費用、確定性運算）：
  - `⚡ 天量見頂／長上影`
  - `🧲 天量承接／探底回升`
  - `🚀 放量突破`
  - `🔥 縮量轉放量啟動`（結合 `yfinance` 前 5 日縮量／波幅壓縮比）
  - `💥 爆量陰跌／派發`
  - `📊 單邊放量異動`
- **輔助徽章**：`🔥 極端爆量`（≥ 5x）、`52W新高／新低`、`站上／失守VWAP`、`連N日`、以及免費附帶的 `財報當日 / 剛公佈財報 / 財報倒數N日`。
- **零依賴 NYSE 交易日曆**：自動跳過美股假期並支援 `13:00 ET` 半日市（如 Christmas Eve、Black Friday）曲線縮放。

## GitHub Actions Secrets 設定

前往 Repo 的 **Settings → Secrets and variables → Actions** 新增：

- `US_VOL_ANOMALY_DISCORD_WEBHOOK_URL`（必填）：本 Bot 專屬 Discord Webhook URL（程式亦相容 `DISCORD_WEBHOOK_URL`）。
- `US_VOL_ANOMALY_ERROR_WEBHOOK_URL`（選填）：執行失敗時的告警 Webhook URL。

## 本地安裝與測試

```bash
pip install -r requirements.txt

# 執行單元測試
pytest -v

# Dry-run 測試（輸出 Discord JSON 到 output/，不推送 Discord）
python main.py --mode premarket --dry-run --force
python main.py --mode intraday --dry-run --force
python main.py --mode close --dry-run --force
```

## 排程架構（`us-market-scheduler` Cloudflare Worker）

本專案接入統一美股排程器 `us-market-scheduler`（不增加額外 Cron Trigger），自動切換美東冬／夏令時間：

| 模式 | 美東時間（ET） | 澳門／香港時間（冬令） | 澳門／香港時間（夏令） | 行為 |
| :--- | :--- | :--- | :--- | :--- |
| **盤前異動** | `08:15, 08:45, 09:15` | `21:15, 21:45, 22:15` | `20:15, 20:45, 21:15` | 有新異動／量倍增先推送 |
| **開市頭 15m / 30m** | `09:45, 10:00` | `22:45, 23:00` | `21:45, 22:00` | 大市 SPY/QQQ/IWM 同段比較 → 個股爆量提示 |
| **盤中雷達** | `10:15–15:45` 每 30 分鐘 | `23:15–04:45` | `22:15–03:45` | 有新觸發／升 Tier／形態反轉先推送 |
| **收市定稿** | `16:15` | 翌日 `05:15` | 翌日 `04:15` | 固定推送完整戰報＋寫入歷史／日誌 |
