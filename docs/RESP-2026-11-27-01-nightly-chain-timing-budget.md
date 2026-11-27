# RESP-2026-11-27-01 — nightly 鏈的時間預算（stock_features 貼著上限）

日期：2026-11-27
範圍：唯讀診斷 ＋ 一個可逆的排程調整。沒有改任何 hashed 檔案，沒有寫資料庫，沒有動別人未提交的檔案。

---

## 0. 一句話

`stock_features` 這一段的 900 秒上限不是「大概綽綽有餘」，而是**結構性貼著上限**：
成功的四次分別是 782／766／796／825 秒，之後兩次直接逾時（906 秒、逾時被殺），
唯一離譜的一次 883 秒——**全部的餘裕都在 20～130 秒之間**。
今晚（11-27）那班已經 disable 一個會壓在這 900 秒裡的冗餘排程，其餘不動。

---

## 1. 量到的事實

### 1.1 stock_features 的歷史耗時（runtime `_debug\daily_run_*.log`）

| 日期 | 開始 | 結束 | 耗時 | 結果 |
|---|---|---|---|---|
| 11-23 22:11:58 | 22:11:58 | 22:25:00 | 782s | OK |
| 11-24 22:12:07 | 22:12:07 | 22:24:53 | 766s | OK |
| 11-25 13:11:36 | 13:11:36 | 13:24:47 | 791s | OK |
| 11-25 10:10:42 | 10:10:42 | 10:24:27 | 825s | OK |
| 11-25 22:03:35 | 22:03:35 | 22:16:51 | 796s | OK |
| 11-26 22:20:33 | 22:20:33 | 22:35:39 | **逾時** | FAILED (exit −1) |
| 11-27 01:12:04 | 01:12:04 | 01:27:10 | **逾時（906s）** | FAILED (exit −1) |
| 11-27 02:10:41 | 02:10:41 | 02:25:24 | 883s | OK |

成功值有往上漂的趨勢（782 → 766 → 796 → 791／825 → 883），而上限是 **900 秒**。

### 1.2 這 900 秒是怎麼組成的

`scripts/stock_features_daily.py` 的 stage 內容：

1. 特徵刷新（`FEATURE_SQL`：對當日每個 ticker 取 12 個歷史收盤價＋20 日均量）→ 實測約 30～60 秒。
2. `daily_prediction_refresh.py --as-of <date>`（在 **另一個專案** `D:\CODEX\AI-Telegram\taiwan_stock_report`），內部上限 `PREDICTION_TIMEOUT_SECONDS = 720`（12 分鐘）。
3. `forward_validation_log.py --refresh-only --date <date>`，上限 120 秒。

→ **720 + 120 + 特徵刷新 ≈ 900 秒**。也就是說：預測刷新一旦用滿它自己的 720 秒，
這一 stage 幾乎必然撞上 900 秒的牆。**這是結構問題，不是運氣問題。**

### 1.3 排程真相：沒有 22:25 那一班

`run_daily.ps1` 的檔頭寫「Scheduled via Windows Task Scheduler: daily 22:25」，
但實際排程裡 **沒有 22:25 的任務**。實際的鏈是：

| 時間 | 任務 | 動作 |
|---|---|---|
| 18:10 | `tw-invest-suite-metadata-backfill` | 唯讀 metadata |
| 18:20 | `tw-invest-suite-market-screen` | `market_screen_daily.ps1`（30 分鐘上限） |
| 19:00 / 23:00 | `tw-invest-suite-finmind-download` | `automation\run_finmind_daily.cmd`（72 小時上限） |
| 21:30 | `tw-invest-suite-daily-report` | `run_daily.ps1`（**`-Mode full`，預設值**）→ 一整條鏈 |
| 21:51 | `tw-invest-suite-nightly-precheck` | 唯讀 runtime 漂移檢查（本次工作區的 `_nightly_precheck.ps1`） |
| 22:30 | `tw-invest-suite-yfinance` | `yfinance_daily.py`（**已於本次停用**，見 §2） |
| 22:50 | `tw-invest-suite-publish` | `publish_verified_sites.ps1` |
| 每整點 | `tw-invest-suite-certification-catchup` | `certification_catchup_guard.ps1` → 有 owner 在跑就跳過，否則跑整條鏈並發布 |

21:30 那條鏈的實際節奏（11-26 的實測）：
`valuation 21:30→22:09`（39 分鐘，yfinance 拉 1,974 檔）→ `finmind_maint 22:09→22:20`（11 分鐘）
→ **`stock_features 22:20→22:35`（900 秒，上限就在這裡）** → 逾時 → FATAL，認證被擋。

之後靠整點 catchup 接續：00:00（finmind_maint exit 1）、01:00（stock_features 逾時）、
02:00（stock_features 883 秒 OK）→ 03:07 發布。**整條鏈到上線用了 5.5 小時。**

### 1.4 覆蓋機制確認（這部分不用擔心）

- `certification_catchup_guard.ps1` 先問 `owner_running()`，有人在跑就記 `NIGHTLY_ALREADY_RUNNING` 並跳過 → **不會有兩條鏈同時跑**。
- `pipeline_state.py` 的 `verify_marker()` 要求 `execution_date == 當下 execution_day`（18:00 為界）、
  `completed − started ≤ 4h` → 逾時重試跨日後會被判成「前一班」，這是設計好的失敗模式，不是 bug。
- `tw-invest-suite-nightly-precheck` 今晚會第一次跑（觸發 2026-11-27 21:51，Result 267011＝0x41303＝尚未執行過）。
  它只做唯讀的 runtime 漂移檢查，**不會**改 hashed 檔案。

---

## 2. 本次唯一動到的東西：停用冗餘的 22:30 yfinance 任務

`tw-invest-suite-yfinance` 執行的 `yfinance_daily.py`，**正是 21:30 那條鏈的 `valuation` stage 執行的同一支腳本**。
21:30 那班已經把 1,974 檔的估值快取拉完（39 分鐘），22:30 再跑一次只得到：

```
[2026-11-26 22:41:18,117] Actual verified cache coverage 1958/1974; missing=16
```

也就是說它**沒有補到那 16 檔**，只是確認覆蓋率然後花 11 分鐘——
而這 11 分鐘正好壓在 `stock_features` 的 900 秒窗口上（22:30→22:41 對 22:20→22:35）。
11-26 那次逾時就發生在這個重疊裡。

處置：

```powershell
Disable-ScheduledTask -TaskName 'tw-invest-suite-yfinance'   # 已執行（觸發條件保留）
Enable-ScheduledTask  -TaskName 'tw-invest-suite-yfinance'   # 恢復（發布完成後再說）
```

停用後 21:30 那條鏈的時間軸不變（valuation 仍是冷快取 39 分鐘 → stock_features 22:20 起），
但 **22:20–22:35 這個脆弱窗口不再有別的工作在跑**。

---

## 3. 為什麼不動別的（誠實說明）

| 真正的解法 | 在哪 | 為什麼沒做 |
|---|---|---|
| 把 `stock_features` 的 stage 上限從 900 改成 1200 秒 | `scripts/run_daily.ps1`（`To=15*60`） | 這個檔案**有別人未提交的修改**，而且它是 hashed 檔（改了就讓認證 marker 失效），21:30–23:00 更是禁止改 hashed 檔 |
| 把 `PREDICTION_TIMEOUT_SECONDS` 從 720 調高 | `scripts/stock_features_daily.py` | hashed 檔；而且真正的慢點在另一個專案的預測腳本裡，改上游等於動別人的專案 |
| 改那支預測腳本本身 | `D:\CODEX\AI-Telegram\taiwan_stock_report\daily_prediction_refresh.py` | 那是**另一個專案**的檔案，不在這條鏈的職責範圍 |
| 把 21:30 改成別的時間 | 排程任務 | 21:30 那班是唯一會做完整認證的班（22:50 的 publisher 才有東西可發），改它等於動整條鏈的語意 |

**所以今晚的處置只限於「移走一個冗餘排程」，其餘原封不動。**
真正的結構性修法（把 900 秒拉開、或把預測刷新的 720 秒上限與 stage 上限對齊）要另開一輪，
而且必須在不動別人未提交檔案的前提下做。

---

## 4. 資料回填與 nightly 的相容性（順手查了）

因為下一輪預計要回填 2010–2019 的價格，所以先確認：**回填會不會讓 nightly 變慢。**

- `daily_data2_full` 的主鍵是 `(Ticker, Date)`，另有 `(Ticker, Date)`、`(Date)` 索引。
- `FEATURE_SQL` 裡的相關子查詢（`MAX(h.Date) WHERE h.Ticker=c.Ticker AND h.Date < c.Date`）
  走的是 `(Ticker, Date)` 索引 → **每次都是 index seek，與歷史長度無關**。
- 特徵查詢本身只碰 `WHERE c.Date=%s`（單一日期），成本由「當日 universe 大小」決定，不是由歷史長度決定。

→ **回填 2010–2019 不會讓 nightly 的特徵階段變慢**（B-tree 只會多一兩層）。

---

## 5. 今晚的預期與復原路徑

- 21:30 的鏈：valuation 39 分鐘 → finmind_maint 11 分鐘 → stock_features 22:20 起（**現在機器是乾淨的**）
  → 過關的話約 23:40 認證完成 → 整點 catchup（23:00／00:00）發布。
- 若 stock_features 還是逾時：整點 catchup 會接手，每小時重試一次（11-26→11-27 的實例是 00:00 失敗、
  01:00 失敗、02:00 成功、03:07 發布）。

**這條鏈有設計好的安全網（整點 catchup），所以「上線」不會真的掉；但它可能晚 3～5 小時。**
要根治得改 §3 表裡那兩個檔案之一，那是下一輪的事。

---

## 6. 用了哪些指令（可重現）

```powershell
Get-ScheduledTask | Where-Object { $_.TaskName -match 'tw-invest-suite' } |
  ForEach-Object { $i = Get-ScheduledTaskInfo -TaskName $_.TaskName
                   [PSCustomObject]@{ Task=$_.TaskName; State=$_.State
                                      Last=$i.LastRunTime; Result=$i.LastTaskResult
                                      Limit=$_.Settings.ExecutionTimeLimit } }
Select-String -Path "$runtime\_debug\daily_run_*.log" -Pattern 'stock_features'
```

`Result` 是 UInt32，`2147946720` 會溢位 Int32 → 函式參數與變數要明確標 `[uint32]`。
