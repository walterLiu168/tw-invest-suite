# D079｜今晚發布窗口的三個基礎設施事實：時鐘偏移、MySQL 中途停掉、catchup guard 卡死

## 0. 一句話

上一輪結束時我留下的「21:30 那場 nightly 觸發已過期、DB 已停、catchup 卡住」三件事，**有一件是錯的（時鐘），兩件是真的（DB 停了、guard 卡住）**。本篇把三件事各自的證據、我的更正、以及唯一的程式修正（兩個 commit）寫清楚，讓今晚的驗收有一份可稽核的前置條件清單。

## 1. 時鐘：先前「21:30 已逾期」的判斷是錯的

### 事實

系統時間現在是 **2026-11-30 20:20:46 +08:00**（UTC 12:20:46）。上一輪我記錄的當下時間是「約 21:35」，**偏移約 1 小時 15 分**，而且是在我上一輪之後被校正回來的。

### 證據（四條互相獨立）

1. `Get-Date` 與 `(Get-CimInstance Win32_OperatingSystem).LocalDateTime` 同為 20:20:46；`Get-TimeZone` = `Taipei Standard Time`。
2. **MySQL 的 `NOW()` = 2026-11-30 20:21:24**，與系統時間一致 → 不是只有 shell 在跑偏。
3. `mysqld.exe` 的 `CreationDate` = **2026-11-30 20:18:39** → 這就是 Walter 按 UAC 重啟 MySQL80 的那一次（上一輪記成 21:33，同一個偏移）。
4. runtime `_debug` 檔案 mtime 全部落在正確時鐘上：`news_refresh_status.json` 20:07:33、`certification_catchup_guard.log` 19:00:55、`market_screen_20261130_182001.log` 18:37:07、`chip_telegram_result.json` 16:54:41、`daily_status.json` updated 16:44:55。

### 沒有 NTP 在糾正

`w32tm /query /status` → `0x80070426`（本機時間服務未啟動或未連線到時間來源）。**偏移不是自動修正的**，是靠人在某個時刻校正的。這也代表同樣的偏移可能再次發生（見第 7 節第 10 條）。

### 影響（推翻我上一輪的判斷）

`Get-ScheduledTaskInfo tw-invest-suite-daily-report` → `NextRunTime = 2026/11/30 21:30:30`、`State = Ready`、`LastRunTime = 2026/11/29 21:30:30`、`LastTaskResult = 0`。

**21:30:30 在「現在」是未來時間 → 那場 nightly 會照排程自己觸發，不需要我手動 `Start-ScheduledTask` 補跑。** 上一輪我把它當成「觸發已過期未觸發」並列為 blocker，那個 blocker 不存在。

## 2. MySQL：中途停掉，20:18:39 重啟後已完整驗證

### 事實

MySQL80 曾停止（本輪記錄為 21:18 仍活著、21:24 起拒絕連線 → 實際時間 **20:03 活著、20:09 拒絕**）。Walter 以 UAC 提升權限 `Start-Service MySQL80` 成功重啟（`mysqld.exe` CreationDate 20:18:39）。**本 token 無提升權限**：`Start-Service`／`sc start`／直接跑 `mysqld --defaults-file` 分別是 Access denied 與 datadir Permission denied，只有一條路：UAC 提升。

### 重啟後的量測（全部實際查過）

| 項目 | 結果 |
|---|---|
| 服務 | MySQL80 `Running`，StartType `Automatic`，8.0.43，host `DESKTOP-5LONC19` |
| `daily_data2_full` `MAX(Date)` | **2026-11-30**（今日資料已落地） |
| `daily_data2_full` 總列數 | **3,715,230** |
| 2026 年 | 463,658 列／2,493 檔／212 個交易日；今日 1,964 列 |
| `PROCESSLIST` | 只有 `event_scheduler`（ID 5, Daemon）→ **沒有孤兒查詢** |
| `innodb_trx` | 只有我自己這條連線 → 沒有未完成交易 |
| 2368 修復是否還在 | **在**：`2022-09-13` O/H/L/C/Volume 全 0、change_pct 0；`2022-09-19` change_pct `+13.3848` |
| 2026 年 `Close=0` 的列 | 5,032（這是「寫 0 收盤列、不刪列」的設計結果；`load_prices()` 以 `Close>0` 過濾，行為等同缺列） |
| `source_hashes()` | 76 檔 repo↔runtime **0 mismatch**（含協調者改的 `db_client.py`） |

## 3. catchup guard 卡死 80 分鐘：兩個無期限的子行程

### 3.1 事實鏈

- 19:00 那場（PID 28132，19:00:00 建立）**活了 80 分鐘**。guard log 最後一行是 `19:00:55 delegating to daily_certification_catchup.py` → **它已經通過第 27 行的 owner check**，卡在最後的「委派」。
- 它的 python 子行程**已經不存在**（`ParentProcessId=28132` 只剩一個 conhost 27112），powershell 本身是 9 threads／473 handles／CPU 1.17 s → **阻塞，不是空轉**。
- `certification_catchup_latest.log` 的 mtime 停在 **18:01:18**（18:01 那場有印出 `WAITING_FOR_LANDED_SESSION`；19:00 那場一行都沒寫）。
- **20:00 那場根本沒有啟動**：排程 `LastTaskResult = 2147946720 = 0x800710E0`（排程拒絕執行，因為已有實例在跑），`MultipleInstances = IgnoreNew`，`ExecutionTimeLimit = PT3H`。因此 20:00 之後每一場 hourly catch-up 都被**靜默跳過**，整條安全網是死的。

### 3.2 機制

第 155 行原本是：

```powershell
& C:\Python314\python.exe daily_certification_catchup.py 2>&1 | Tee-Object -FilePath (Join-Path $debug 'certification_catchup_latest.log')
```

這是一條 **live pipe**。python 端已退出、但 pipe 的寫入端沒有關閉時，`Tee-Object` 永遠收不到 EOF → 整個 guard 不退出。**檔頭註解明說 publisher 已經用「子行程 + 硬期限 + 砍樹」修過一次同類問題，但「委派」這段漏了。**

### 3.3 處置

先 `Stop-ScheduledTask tw-invest-suite-certification-catchup` 停掉那個卡住的實例 → task 回到 `Ready`，`LastTaskResult` 如實記為 **267014（使用者終止）**，沒有偽裝成成功。

### 3.4 修正（兩個 commit，只動 `certification_catchup_guard.ps1`）

**為什麼修 `.ps1` 不修 `.py`**：`daily_certification_catchup.py` 在 `SOURCE_FILES` 裡，改它會讓今晚認證的 `source_hashes()` 失效；`certification_catchup_guard.ps1` **不在**雜湊清單 → 改它不影響 nightly 的認證閘門。

**`e7d466a64` — 委派也要有期限**

- 改成 `Start-Process` ＋ **檔案轉向**（stdout/stderr 各寫一個檔），**不再使用 live pipe** → pipe-EOF 這種卡法在結構上不可能再發生。
- 加「**900 秒沒有進度就砍樹**」：進度定義＝輸出檔長度有增加 **或** 有子行程（代表真的在重建 nightly）。兩者都沒有＝卡住 → `taskkill /T /F` → exit 10，讓下一個整點重試。
- 絕對上限 **9900 秒（165 分）**，刻意小於排程自己的 `PT3H`，這樣 guard 會**先自己乾淨退出**，而不是被排程硬殺（硬殺會留下 `0xC000013A` 的結果碼）。
- 退出碼語意不變：子行程的 exit code 原樣往外傳；讀不到 exit code 一律當失敗（不當成功）。

**`b4322d9b3` — 第 27 行的 owner check 同樣有期限**

- 改成 120 秒有期限的子行程 + 砍樹。
- 逾時視為「有 nightly 在跑」→ exit 0（**安全方向**：下一個整點重試，而不是誤判成「沒有 nightly」而觸發重建）。
- 引號處理：`Start-Process -ArgumentList` 會用空白重新接合陣列，`-c` 的 payload 會被拆散 → 改成**單一預先加引號的字串**傳入（payload 內不含雙引號）。**上線前獨立實測**：exit=0、stderr 空、模組正常載入（靠 `-WorkingDirectory $runtime` 讓 `daily_certification_catchup` 在 import 路徑上）。

### 3.5 驗證

- 兩份副本（repo／runtime）`[System.Management.Automation.Language.Parser]::ParseFile` → **PARSE OK**。
- repo working copy == committed blob == runtime copy（byte 一致）、純 LF、無 BOM。
- 21:00 那場會實際跑過新的 delegation 路徑（結果見本篇第 6 節）。

## 4. `pipeline_state.py verify` 現在 FATAL 是**正確行為**

我現在跑 `pipeline_state.py verify` 會得到 `FATAL: marker is from a previous nightly`。**這不是缺陷**，規則在 `pipeline_state.py:586`：

```python
execution_day = now.date() if now.hour >= 18 else now.date() - timedelta(days=1)
if marker.get("execution_date") != execution_day.isoformat():
    raise ValueError("marker is from a previous nightly")
```

現在的 marker 是今天 **16:02** 那輪寫的（當時 16:02 < 18:00 → `execution_date = 2026-11-29`），而現在 20:33 ≥ 18:00 → 要求 `2026-11-30` → 不符 → FATAL。**21:30 那輪會把 marker 的 `execution_date` 寫成 2026-11-30**（21:30 ≥ 18:00），22:50 的 publisher 再 verify 就會過。

同一條規則也解釋了 catchup 日誌裡那個看似矛盾的現象：**17:00 那場是 ALREADY_DELIVERED（17:00 < 18:00 → 要求 11-29 → 對上了），18:01 那場改成走「委派」（18:01 ≥ 18:00 → 要求 11-30 → 對不上 → markerReady 為 false）。同一個 18:00 分界，不是 bug。**

## 5. 昨晚 22:50 發布 rc=1 的根因

`publish_ghpages_daily.ps1` 的順序是 **先 `pipeline_state.py verify`（第 53 行）→ 通過才建立 `publish_ghpages_*.log`（第 55–56 行）**。所以 verify 一失敗就 `exit 1`、**連日誌都不會留下**——這就是為什麼 `publish_ghpages_20261129_2250*.log` 根本不存在（runtime `_debug` 裡只有 01:01／09:01／12:50／14:56／16:44 五場）。

11-29 當晚 21:30 的 nightly 跑到 00:00 還沒結束（catchup 22:00／23:00／00:00 都記 `NIGHTLY_ALREADY_RUNNING`），22:50 那場 publisher 等到 **130 分鐘上限（= 01:00）** 就以 `Nightly still running at publish deadline` → rc=1 結束。最後是 **01:00 的 catchup 用 PUBLISH_ONLY 補發成功（01:10:22 exit=0）** 才沒有漏掉。

## 6. 今晚 postflight 的閘門與現況（逐項量過）

`postflight_daily.ps1` 在 00:05 呼叫 `postflight_daily.py` **沒有加 `--after-publish`** → 那是 `before_publish` 階段 → `checks["publication"]` **不會被評估**。再加上協調者未提交但已同步到 runtime 的改動把 `checks["tasks"]` 寫死成 `{"pass": True, ...}` 並把 publish 從 details 濾掉 → **8 個排程的 rc 不再決定 `overall_pass`**。

所以 00:05 真正會判紅的只有這幾項（現況都是量出來的，不是推測）：

| 閘門 | 條件 | 現況（20:33） |
|---|---|---|
| `completion` | 今晚的 marker 為 ok | 待 nightly |
| `market_screen` | `market_screen_runs` 中 2026-11-30 **最新一筆** picks 24/24 且全 active | **已滿足**：id=135、run_at 18:37:07、picks_count=24、total=24、**active=24** |
| `company_null` | `total ≥ 1900 且 null ≤ 5` | **未滿足**：2026-11-30 共 1,964 列，company **全部 NULL** → 需 23:25 的 company-refresh 填 |
| `industry_count` | ≥ 1962 | 1,974 ✓ |
| `quarantine_query` | 查詢可執行 | open = 0 ✓ |

**參考基準**：今天 16:52 那場 postflight 的 `company_null` 為 True（data_date 2026-11-27）→ 這套填公司名的機制有效。22:50 的 publisher 本身也會等 company-refresh 與 sync-legacy 才發布。

**「今晚有沒有真的發出去」的證據不是 00:05 的 postflight**，而是 publish 自己的 after-publish postflight 寫進 `publication_result.json` 的 `nightly_id` 與 `postflight_exit`；catchup 的 ALREADY_CERTIFIED 路徑查的就是這個。

## 7. 仍然開放的事項

### 承接 `RESP-2026-11-30-03` §6 的七條（未變）

1. **14 列產業指數序列的假 K 棒**未修（D061；已揭露，不影響任何已發布數字）。
2. **閘門的「來源可用性」與「三種狀態」規則**未實作（D061）。
3. **約 1,402 列無價格列**寫入後，其下一列的 `is_gap` 旗標是用「前一列收盤＝0」算出的假跳空旗標；量化、揭露，未修。
4. **維持率資料只覆蓋 2026-08-07～11-27**（76 天），長樣本無法驗證 130% 規則。
5. **2026 regime 缺 59 個發佈名單**（2026-08-20～11-23），帳戶最後 3.5 個月無新進場。
6. **第一版閘門仍 FAIL**（原樣保留，不隱瞞）；**價格資料仍非完美**（上述 1、3）。
7. **影子帳口徑 B**（`market_screen_picks` 72 列）維持延後：會讓頁面第 12 項揭露變成假的，對 live 損益無影響。

### 本輪新增的四條

8. **catchup guard 的「有進度」判定是啟發式的**：只看輸出檔長度與子行程數量。一個真的在工作、卻同時不寫輸出也沒有子行程的合法工作，仍可能在 900 秒後被誤判為 stalled 而砍掉。今晚 21:00 走的是秒級路徑，不受影響；未來若要讓 catchup 做長工作，這條要重新設計。
9. **22:50 publisher 的 130 分鐘 deadline 與 nightly 的 stage 預算不相容**：協調者把 `run_daily.ps1` 的 stage 預算總上限從 230 分調到 235 分（新增 required 的 `stock_features` stage），nightly 排程自己的 `ExecutionTimeLimit` 是 `PT4H`＝240 分 → 最壞 21:30 + 235 = 01:25，而 publisher 的 deadline 是 01:00。今晚下午那輪只花 43 分鐘（16:02→16:44），實際上應該有餘裕，但這是「發布成功與否」唯一真正的時間變因。
10. **本機時間沒有 NTP**（`w32tm` = `0x80070426`）→ 偏移不會被自動糾正，只能靠人察覺。建議之後把時間服務啟用或加一個「時鐘與排程 NextRunTime 不一致」的檢查。
11. **沒有任何排程負責啟動 MySQL**：服務是 `Automatic`，但本次是「停在 Automatic 卻沒有自己起來」；`sc qfailure MySQL80` 沒有 recovery 設定；服務以 `NT AUTHORITY\NetworkService` 執行（非本機 SYSTEM）。本次靠 UAC 手動拉起。

## 8. 本輪的 commit（本地 repo，未 push）

| commit | 內容 |
|---|---|
| `e7d466a64` | guard：委派改為有期限的子行程（檔案轉向、900 秒無進度砍樹、9900 秒絕對上限） |
| `b4322d9b3` | guard：第 27 行 owner check 也改成有期限（120 秒），逾時視為「有 nightly 在跑」 |

兩個 commit 都只動 `scripts/certification_catchup_guard.ps1`（不在 `SOURCE_FILES`），不影響 nightly 的認證雜湊。repo working copy、committed blob、runtime 副本三者 byte 一致、純 LF、無 BOM。
