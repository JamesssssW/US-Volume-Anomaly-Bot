# US-Volume-Anomaly-Bot

自動化美股成交量異動掃描與量價形態雷達（GitHub Actions + Cloudflare Worker `us-market-scheduler` + Discord Webhook）。

> 特色：**零 LLM 費用**、**盤前／盤中／收市三模式全覆蓋**、**先看大市（SPY / QQQ / IWM）頭 15m / 30m 同時段量能比較再看個股**、**U 型日內成交量曲線校正**、**去重升級靜默防洗版**。

---

## 核心功能

1. **三模式全時段覆蓋**
   - **盤前異動（`premarket`）**：美東 `08:15 / 08:45 / 09:15`，捕捉盤前異常爆量與跳空啟動股。
   - **開市黃金窗口（`intraday` — 頭 15m / 頭 30m）**：美東 `09:45`（頭 15 分鐘）、`10:00`（頭 30 分鐘），優先呈現 **`SPY / QQQ / IWM` 同時段量能 vs 昨日 & 近 5 日均量**，再列出個股爆量提示。
   - **盤中雷達（`intraday`）**：美東 `10:15–15:45` 每 30 分鐘（`:15 / :45`），採用 **U 型日內成交量曲線時間校正（Projected RVOL）** 避免開市初期漏報或午盤雜訊；**無新異動／升級／形態反轉時靜默不洗版**。
   - **收市定稿（`close`）**：美東 `16:15` 固定推送完整戰報（兼作每日心跳檢查），包含大市總覽、多頭 Top 10、派發／警戒 Top 10、以及「盤前 → 收盤延續追蹤」，並自動更新 30 日 `history.json` 與 `volume_log.csv`。

2. **Top-Down 大市同時段量能比較**
   - 盤中與收市掃描開始前，先抓取 **`SPY / QQQ / IWM`** 的 15m K 線，對比 **昨日同時段** 與 **近 5 日同時段均量**（避免單日假期或財報造成基數失真），自動標註大市定性：
     - `🟢 大市放量進攻` / `🔴 大市放量承壓` / `🟠 大市放量分歧` / `🟡 大市縮量震盪` / `⚪ 大市量能平穩`
   - 若 `yfinance` 逾時，自動 fallback 至 TradingView 快照，不影響主流程。

3. **中小型至大型動能美股池（TradingView Scanner）**
   - 涵蓋 `NASDAQ / NYSE / AMEX` 普通股與海外發行股（自動排除 ETF、SPAC 權證、優先股與仙股）。
   - 免費附帶 `earnings` 日期欄位，自動標註 `財報當日 / 剛公佈財報 / 財報後2日 / 財報倒數N日`。

4. **六大異常量價形態標籤（確定性規則，零 API 費用）**

| 優先序 | 形態標籤 | 判定條件 |
| :---: | :--- | :--- |
| 1 | `⚡ 天量見頂／長上影` | `eff_rvol ≥ 3.5x`、逼近近 1M/3M/52W 高位，且（上影線 ≥ 45% 或 十字星實體 ≤ 25%） |
| 2 | `🧲 天量承接／探底回升` | `eff_rvol ≥ 3.0x`、下影線 ≥ 45%，且收盤回到當日區間上方 ≥ 55% |
| 3 | `🚀 放量突破` | `eff_rvol ≥ 2.5x`、漲幅 ≥ +2%、陽線、上影線 < 35%，突破 1M/3M/52W 高或跳空高開企穩 |
| 4 | `🔥 縮量轉放量啟動` | `eff_rvol ≥ 2.5x`、漲幅 ≥ +2%、陽線，且前 5 日縮量（≤ 0.85× 30日均量）或波幅壓縮 |
| 5 | `💥 爆量陰跌／派發` | `eff_rvol ≥ 2.5x`、跌幅 ≤ -3%，且收於當日區間下方 ≤ 35% 或失守 VWAP / SMA20 |
| 6 | `📊 單邊放量急升 / 下挫 / 高量換手` | 符合量能門檻但未符合上述尖銳 K 線形態 |

   - **輔助徽章**：`🔥 極端爆量`（≥ 5x）、`52W新高 / 52W新低`、`站上VWAP / 失守VWAP`、`連N日`（讀取 `history.json`）、財報徽章。
   - **盤前標籤**：`🌅 盤前爆量跳空高開`、`🌧️ 盤前放量急跌`、`👀 盤前異常搶籌／放量`。

5. **去重與升級狀態機（`state.json`）**
   - **盤前**：新上榜標的，或盤前量 ≥ 上次 2×，或 `|漲跌幅|` 擴大 ≥ +3pp 才重推。
   - **盤中**：新上榜標的，或 RVOL **升 Tier**（`T1: 2.5x / T2: 4x / T3: 6x / T4: 10x`），或**多空形態反轉**（如突破 → 天量見頂），或距上次推送 ≥ 90 分鐘且 `eff_rvol` 再增 ≥ +1.5x。
   - **零依賴 NYSE 交易日曆**：自動跳過美股休市日，並支援 `13:00 ET` 半日市（如 Christmas Eve、Black Friday）曲線縮放。

---

## 預設篩選門檻

| 參數 | `premarket`（盤前） | `intraday`（盤中雷達） | `close`（收市定稿） |
| :--- | :--- | :--- | :--- |
| 市值下限 | ≥ \$500M | ≥ \$500M | ≥ \$500M |
| 股價下限 | ≥ \$2.00 | ≥ \$2.00 | ≥ \$2.00 |
| 成交額下限 | 盤前成交額 ≥ \$5M | 累計或預估全日成交額 ≥ \$20M | 全日成交額 ≥ \$20M |
| 成交量下限 | 盤前量 ≥ 200,000 股 | 10 日均量 ≥ 300,000 股 | 10 日均量 ≥ 300,000 股 |
| 爆量門檻 | 盤前量 / 10 日均量 ≥ 10% | 校正 `RVOL ≥ 2.5x`（頭 20m 為 `3.0x`） | `RVOL ≥ 2.5x` |
| 漲跌幅門檻 | `|盤前漲跌| ≥ 3.0%` | `|漲跌| ≥ 1.5%`（≥ 4.0x 不限） | `|漲跌| ≥ 1.5%`（≥ 4.0x 不限） |
| 單次上限 | Top 10 | Top 12 | 多頭 Top 10 ＋ 派發／警戒 Top 10 |

> 可透過環境變數覆寫（完整清單見 [`.env.example`](./.env.example)）：`MIN_MARKET_CAP_USD`、`MIN_TURNOVER_USD`、`MIN_RVOL`、`MIN_PREMARKET_TURNOVER_USD`、`MIN_PREMARKET_VOL_RATIO`、`MIN_PREMARKET_ABS_CHG_PCT` 等。

---

## 排程架構（`us-market-scheduler` Cloudflare Worker）

接入統一美股排程器 `us-market-scheduler`（共用單一 Cron Trigger，不增加額外 Trigger），自動切換美國冬／夏令時間：

| 模式 | 美東時間（ET） | 澳門／香港時間（冬令） | 澳門／香港時間（夏令） | 推送規則 |
| :--- | :--- | :--- | :--- | :--- |
| **盤前異動** | `08:15, 08:45, 09:15` | `21:15, 21:45, 22:15` | `20:15, 20:45, 21:15` | 有新異動／量倍增／波幅擴大才推送 |
| **開市頭 15m / 30m** | `09:45, 10:00` | `22:45, 23:00` | `21:45, 22:00` | 大市 SPY/QQQ/IWM 同段比較 → 個股爆量 |
| **盤中雷達** | `10:15–15:45` 每 30 分鐘 | `23:15–04:45` | `22:15–03:45` | 有新觸發／升 Tier／形態轉向才推送 |
| **收市定稿** | `16:15` | 翌日 `05:15` | 翌日 `04:15` | 固定推送完整戰報＋更新歷史與日誌 |

---

## GitHub Actions Secrets 設定

前往本倉庫 **Settings → Secrets and variables → Actions → New repository secret**：

| Secret 名稱 | 必填 | 說明 |
| :--- | :---: | :--- |
| `US_VOL_ANOMALY_DISCORD_WEBHOOK_URL` | ✅ | 本 Bot 專屬主頻道 Discord Webhook URL（程式亦相容 `DISCORD_WEBHOOK_URL`） |
| `US_VOL_ANOMALY_DISCORD_WEBHOOK_URL_2` | 選填 | 本 Bot 第 2 條同步頻道 Discord Webhook URL（自動去重並依序推送） |
| `US_VOL_ANOMALY_ERROR_WEBHOOK_URL` | 選填 | 執行失敗時的告警 Webhook URL（亦相容 `DISCORD_ERROR_WEBHOOK_URL`） |

> 同步更新：若使用統一 Cloudflare Worker `us-market-scheduler`，請確認 `GITHUB_TOKEN`（Fine-grained PAT）已勾選 `US-Volume-Anomaly-Bot` 的 **Actions: Read and write** 權限。

---

## 手動觸發與本地測試

### GitHub Actions 手動執行
到倉庫 **Actions → US Volume Anomaly Scanner → Run workflow**，可自選：
- `mode`：`auto` / `premarket` / `intraday` / `close`
- `force_send`：強制推送（忽略休市與當日去重紀錄）
- `dry_run`：乾跑模式（只輸出 JSON，不推 Discord、不改狀態檔）

### 本地安裝與測試
```bash
pip install -r requirements.txt

# 執行單元測試（21 項）
pytest -v

# 乾跑測試（輸出 Discord Embed JSON 至 output/）
python main.py --mode premarket --dry-run --force
python main.py --mode intraday --dry-run --force
python main.py --mode close --dry-run --force

# 實盤推送測試（需先設定環境變數）
export US_VOL_ANOMALY_DISCORD_WEBHOOK_URL="https://discord.com/api/webhooks/..."
python main.py --mode intraday --force
```

---

## 專案結構

```text
US-Volume-Anomaly-Bot/
├── .github/workflows/volume_scan.yml   # GitHub Actions 工作流程與自動 commit 狀態檔
├── src/
│   ├── config.py                       # 門檻設定與不撞名 Webhook 解析
│   ├── market_calendar.py              # 零依賴 NYSE 假期與半日市 (13:00 ET) 判定
│   ├── market_context.py               # SPY/QQQ/IWM 同時段 (15m/30m) 量能比較與大市定性
│   ├── rvol_curve.py                   # U 型日內成交量曲線與 Projected RVOL 校正
│   ├── scanner.py                      # TradingView America Scanner API（含財報日期）
│   ├── enricher.py                     # yfinance 補算前 5 日縮量壓縮 & 個股同段 1D/5D 倍數
│   ├── patterns.py                     # 六大異常量價形態分類器與徽章
│   ├── state_manager.py                # state.json 去重升級 + 30 日 history.json + volume_log.csv
│   ├── formatter.py                    # Discord Embed 卡片排版
│   └── discord_client.py               # 多 Webhook 推送、429 重試與 --dry-run
├── tests/                              # 21 項 pytest 單元測試
├── main.py                             # CLI 主入口
├── pyproject.toml                      # pytest 設定
├── requirements.txt                    # Python 依賴套件
├── .env.example                        # 環境變數範本
└── README.md
```
