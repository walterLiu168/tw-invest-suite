# 2026-11-30 早上：第二晚的複驗，和三個可以重現的系統缺陷

> 11-28 那晚的回報已交付（`TONIGHT_1128_REPORT_FINAL.md`，318 項驗收全過）。這份是**第二個晚上**的複驗紀錄：
> 11-29 21:30 到 11-30 09:xx 之間系統自己做了什麼、哪裡仍然壞、以及我今天早上動了哪一個檔案、為什麼動它安全。

---

## 1. 線上現況（09:xx 實測，不是記憶）

| 事實 | 值 | 來源 |
| --- | --- | --- |
| 線上 `data/ai-ledger.json` 的 `net_return` | **−0.2327313409487498**（−23.27%） | 直接抓線上 JSON |
| 線上 `max_drawdown` | −0.3622960605054051（−36.23%） | 同上 |
| 線上成交筆數 | 97 | 同上 |
| 機械驗收 | **318 項、0 項硬性失敗、0 項軟性失敗、`ACCEPTANCE OK`** | `_verify_night.py` 對**現況 marker**（`cc5d0a61…`）重跑 |
| 發布收據 | `status=verified`／`report_status=verified`／`postflight_exit=0`／`published_commit=6bf0081b…` | `_debug/publication_result.json`（09:10:14） |
| `verify_marker()` | **PASS** | `pipeline_state.py` |
| `certified_for(data_date)` | **True** → 每小時 catchup 不會再重跑 nightly | `daily_certification_catchup.py` |
| `artifacts_intact(marker)` | True | 同上 |
| dashboard | WARNING（非 CRITICAL），生成時間 09:09:09（晚於 nightly 完成） | `_verify_night.py` 第 12 項 |

**結論：修正版在線上，而且是同一份被認證的產物。** 11-28 那晚的「−17.56% → −23.27%」在第二晚沒有被任何東西改掉。

---

## 2. 第二晚的時間軸（全部有日誌）

| 時間 | 事件 | 證據 |
| --- | --- | --- |
| 21:30:05 → 22:10:47 | **場 A**（`tw-invest-suite-daily-report`），7 個 stage 全部 exit=0 | `stage_logs/20261129_f348f657…` |
| 22:30:06 → 23:10:22 | **場 B**（`tw-invest-suite-nightly-health`，22:30 那次），7 個 stage 全部 exit=0 | `stage_logs/20261129_2c28df1c…` |
| 22:50:50 | **排程發布失敗，rc=1，且沒有 publish log** | `Get-ScheduledTaskInfo tw-invest-suite-publish`：`LastTaskResult=1`；`_debug/publish_ghpages_2026112*.log` 在 17:01 之後直接跳到 11-30 01:01 |
| 23:31:11 → 00:11:08 | **場 C**（`nightly-health` 23:30 那次的重複 → catchup → `run_daily.ps1 -Force`），7 個 stage 全部 exit=0 | `stage_logs/20261129_cc5d0a61…` |
| 00:11:11 | 場 C 認證完成 → marker = `cc5d0a61…`，`execution_date=2026-11-29`、`data_date=2026-11-27`、`status=ok` | `_debug/last_completed.json` |
| 01:00:58 → 01:10:22 | **每小時 catchup 的 PUBLISH_ONLY** 把場 C 送上去，exit=0 | `certification_catchup_guard.log` |
| 01:08:35 | postflight `phase=after_publish`、`overall_pass=true` | `_debug/postflight_latest.json` |
| 09:01:00 → 09:10:14 | 又一次 PUBLISH_ONLY，exit=0；收據 `status=verified`／`report_status=verified`／`postflight_exit=0` | 同上 |

三場 nightly 的決定性數字**逐位相同**：`ai_ledger_net = −0.2327313409487498`、`ai_ledger_excess = −0.07507599958810818`、`ai_ledger_verdict = no_edge`、97 筆、頁面 97,220 bytes。

**和 11-28 那晚完全一樣的形狀**：三場、數字相同、22:50 的發布死掉、靠每小時 catchup 補上。

---

## 3. 缺陷 D-A：`certified_for()` 過寬 → 每晚多跑兩場 nightly（**兩晚一致**）

### 機制

`certified_for()`（`daily_certification_catchup.py`）在「marker 已經是今晚的場次、但 publication 還是昨晚的」時回 False，於是 catchup 認為還沒交付，**重跑整條 nightly**。

### 11-29 的實際順序

- 22:30 `nightly-health` → catchup → marker 是場 A（21:30 的）、publication 還是 11-28 的 → `certified_for()` False → **啟動場 B**（22:30:06）。
- 23:30 `nightly-health`（`PT30M/PT4H` 重複的第三次）→ catchup → marker 是場 B、publication 還是 11-28 的 → **啟動場 C**（23:31:11）。

### 證據

- `certification_catchup_guard.log`：`[2026-11-29 22:00:02] NIGHTLY_ALREADY_RUNNING`、`[23:00:02] NIGHTLY_ALREADY_RUNNING`、`[2026-11-30 00:00:02] NIGHTLY_ALREADY_RUNNING` → 22:30～00:11 這段有 nightly 在跑。
- `stage_logs` 只在 21:30／22:30／23:31 有 exit 檔 → **多出來的兩場就是 22:30 與 23:31**。
- `nightly_health_daily.ps1:35-46`：`if ((Get-Date).Hour -ge 6)` 才呼叫 catchup → 23:30 符合；catchup 走 `run_daily.ps1 -Force`。
- `tw-invest-suite-nightly-health` 的 trigger：`2026-09-16T22:30 +PT30M/PT4H` → 22:30／23:00／23:30／00:00… **每 30 分鐘一次，共 4 小時**。

### 成本

兩場多餘的 nightly 各約 40 分鐘，而且**它們正是把 STATE 換掉、間接害死 22:50 發布的那個事件**（見 D-B）。三場輸出逐位相同 → 這 80 分鐘是純浪費。

### 修法（**待授權**：這個檔案在 hashed 集合裡）

`daily_certification_catchup.py` **在** `source_hashes()` 的 76 條裡 → 改了會讓現行 marker 的 `source_hashes` 失效 → 必須在 nightly 前後排一個視窗改，不能隨手改。

---

## 4. 缺陷 D-B：22:50 排程發布死在狀態閘門（**兩晚一致**）

### 根因不是 SHA 不符，是等待條件看錯對象

`publish_ghpages_daily.ps1:19`：

```powershell
while ((Get-ScheduledTask -TaskName 'tw-invest-suite-daily-report').State -eq 'Running') { ... }
```

它只等 **`tw-invest-suite-daily-report` 這個排程**變成不是 Running。11-29 22:50 的時候：

- `daily-report` 那一場（場 A）22:10:47 就結束了 → **等待迴圈立刻結束**；
- 但 `nightly-health` 啟動的**場 B**（22:30:06 起）正在跑，**而且已經把 STATE（`pipeline_run.json`）換成場 B**；
- 於是 `pipeline_state.py verify`（`:45-46`）看到 MARKER（場 A）與 STATE（場 B）不是同一場 → **rc=1**；
- 而 publish log 是在 verify **之後**才建立的（`:47-48`）→ **沒有任何 publish log**，只留下 `LastTaskResult=1`。

11-28 那晚是同一個死法，只是那時被 23:30 的場 C 觸發。

### 兩道閘門的分工（這裡要看懂，不要記錯）

| 閘門 | 作用 | 今晚怎麼死的 |
| --- | --- | --- |
| `verify_marker()`（`pipeline_state.py:589`） | 要求 **MARKER 與 STATE 是同一場**且都 `status=ok` | 22:50 排程發布死於此（rc=1，無 log） |
| `verify_staged()`（`publish_ghpages.py:38`） | 逐一比對 2,050 個 artifact 的 SHA | **沒死** — SHA 是對的 |

`publish_ghpages.py` 的順序是：`verify_marker()`(:121) → `prepare_site()`(:122，約 5 分鐘複製 2,050 個 artifact) → `PREPARED`(:123) → `verify_staged()`(:137) → **第二次 `verify_marker()`(:138)** → push。

**publish 整段 8.4 分鐘** → 在這 8.4 分鐘裡任何換掉 STATE 的事件都足以讓它死。

### 修法（**待授權**：`publish_ghpages_daily.ps1` 在 hashed 集合裡）

1. 等待條件要涵蓋「**任何** nightly 在跑」，不只是 `daily-report` 那一支排程（`owner_running()` 已經有這個能力）。
2. 發布期間對 STATE 加互斥／版本鎖，避免 `prepare_site` 的 5 分鐘被換掉。

---

## 5. 缺陷 D-C：稽核比錯檔案 → 假陽性 → 每 2 小時重發布（**今天早上已修**）

### 症狀

- `daily_chain_audit`（06:30 排程）**每天 exit=10**。
- 每小時 catchup 的 `Test-Delivery` 失敗 → `certification_catchup_guard.log` 每隔一兩小時就出現
  `Delivery evidence incomplete; do not report already delivered` → 走 **PUBLISH_ONLY** → **重新發布一次同一份內容（每次 8.4 分鐘的 push）**。

### 根因（今天早上才查出來）

`daily_chain_audit.artifact_snapshot()` 的比對路徑是：

```python
p = cfg.public_root / str(rel)      # public_root = C:\Groove-Lab
```

而 publish manifest 裡每一筆其實**自己記錄了來源路徑**：

```json
{"gh_path": "watchlist.html",
 "abs_path": "C:\Users\icemo\Projects\tw-invest-suite\public\watchlist.html",
 "sha256": "6cab06f5d76ef08cfbee602247e07aa824040a81d34ea161b6102d927688d6cd",
 "size": 2202362}
```

稽核卻拿 `C:\Groove-Lab\watchlist.html` 去比——而那個檔案的 docstring 寫得很清楚：

> `C:\Groove-Lab\watchlist.html` is the live groovelab page and **is overwritten**.

`news_refresh_watchlist.py`（`tw-invest-suite-news-refresh`，**每 2 小時**：08:00／10:00／12:00…）會重寫它，所以它的雜湊**必然**跟 nightly 認證的那份不同。

### 實測

```
mismatches : 1
   watchlist.html
       sha256 differs (expected 6cab06f5d76e..., actual c2c814aaad29...)
       size on disk: 2195777  mtime: 11-30 08:05:24
```

**2,050 筆裡只有這 1 筆不符**，而且它不是壞掉，是**被合法地重新產生**。`C:\Groove-Lab\watchlist.html`（08:05:24）與 `repo\public\watchlist.html`（00:10:35，nightly 產物）本來就是兩份不同時點的檔案。

### 為什麼會「有時 PASS、有時 FAIL」

news-refresh 08:00 啟動、08:05 才寫完；catchup 是每小時的整點：

- **08:01** catchup 檢查 → news-refresh 還沒寫完 → 雜湊還對得上 → `ALREADY_DELIVERED`；
- **09:01** catchup 檢查 → 已經漂移 → `Delivery evidence incomplete` → 重發布 → 發布把 certified 版本寫回去 → 下一 tick 又對得上 → **每 2 小時循環一次，每次 8.4 分鐘**。

日誌完全對得上：08:01:06 `ALREADY_DELIVERED` → 09:01:00 `Delivery evidence incomplete` + `PUBLISH_ONLY`。

### 我今天早上做的修改

`daily_chain_audit.py` 改成**用 manifest 自己記錄的路徑**去比：

```python
abs_path = item.get("abs_path") if isinstance(item, dict) else None
p = Path(abs_path) if abs_path else cfg.public_root / str(rel)
```

- 改 **repo 與 runtime 兩份**，兩份改完 sha256 相同（`884b72f6…`）、都能編譯；
- **為什麼安全**：`daily_chain_audit.py` **不在** `source_hashes()` 的 76 條裡，也不在現行 marker 的 `source_hashes` 裡 → 改它**不會**讓已認證的 marker 失效。實測 `verify_marker()` 仍 **PASS**、`_check_baseline_drift.py` 仍 **NO DRIFT**（76 條目／47 對可比對／0 漂移）。
- **修正後實測**：`artifact_snapshot` findings `[]`、`ai_snapshot` findings `[]` → `Test-Delivery` **PASS** → catchup 從此會說 `ALREADY_DELIVERED`，**不再每 2 小時重發布**。
- 稽核的 exit code 仍然會是 10，但原因換成另一個真實缺口：**睡眠喚醒證明**（「本機自上次開機後未曾從睡眠喚醒…需要一次受控睡眠才能驗證」）——那是排程任務自己的事實，不是假陽性。

### 我原先問錯了問題

我在 01:04 的問卷裡問的是「`daily_chain_audit` 要不要**排除** `watchlist.html`」。**那個問法是錯的**——`watchlist.html` 不是天生不穩定，而是**稽核讀錯了檔案**。排除它會把 2,050 筆裡其餘 2,049 筆的同一個讀取錯誤一起留著。正確的修法是讀 `abs_path`，而且它對其他 artifact 的行為完全不變。

---

## 6. 我自己工具的缺陷：`_tonight_retry.py` 把日期寫死

`EXPECTED_EXECUTION_DATE = '2026-11-28'` 是寫死的常數，但腳本裡的權威規則來自 `pipeline_state.py:586`：

```python
execution_day = now.date() if now.hour >= 18 else now.date() - timedelta(days=1)
```

**跨過 00:00 之後就對不上了**（今天 09:12 實測）：

- 腳本自己印 `expected execution_date : 2026-11-29`，但 `tonight marker ready` 拿常數比 → **False**；
- VERDICT 印成「no marker for tonight…→ a manual retry is required to deliver tonight」——**這是錯的**：marker 就在磁碟上、而且已經發布；
- `--run` 會因此走錯分支（可能重跑 nightly）。

**已修**：常數換成 `expected_execution_date(now)`（照 `pipeline_state.py:586` 的規則算），VERDICT 也分出「已認證且已發布／已認證未發布」兩種。修完實測：

```
verify_marker()            : PASS
certified_for(data_date)    : True
tonight marker ready       : True
publication matches marker : True
VERDICT: the current execution day (2026-11-29) is certified AND published.
  Nothing to do.
```

**教訓**：把「今晚」寫成常數的工具，跨日就會靜默失效——而失效的方向剛好是「叫你去重跑一個不需要重跑的東西」。

---

## 7. 沒有動手的事（授權邊界）

| 事項 | 狀態 |
| --- | --- |
| **影子帳口徑 B**（`repair_misaligned_picks.py --write`，72 列 UPDATE） | **零寫入**。01:04 的問卷未獲回覆；逾時自動選出的答案不算授權 |
| **凍結價格修復**（136,456 列） | **零寫入**。原視窗 11-29 00:30 已過且未執行；等你指定新視窗 |
| **live 歷史檔（11-25／26／27）重寫** | 不重寫、頁面揭露（維持原狀） |
| **`certified_for()` 過寬**（D-A） | 未改：檔案在 hashed 集合 → 要排視窗 |
| **22:50 發布的等待條件**（D-B） | 未改：`publish_ghpages_daily.ps1` 在 hashed 集合 → 要排視窗 |
| **publish ps1 卡死**（D-D，見 §9） | **不介入**：線上已驗證、排程自己的 PT3H 會在 12:00 收掉那個實例，今晚 21:30 之前安全網會回來 |
| **push main** | push main 是來源對話的職責，我不 push（未推上去的 commit 數字會隨本文件自身的 commit 變動，以 `git rev-list --count origin/main..HEAD` 為準） |

---

## 8. 明天的修法（照證據強度排序）

1. **D-A `certified_for()` 過寬** —— 兩晚都多跑兩場 nightly，其中一場還害死排程發布。改成看「執行日 + 發布狀態」，不要只看資料日。
2. **D-B 發布的等待條件** —— 等「任何 nightly 在跑」而不是只等 `daily-report` 那一支排程；發布期間對 STATE 加鎖。
3. **D-C 稽核讀 manifest 的 `abs_path`** —— ✅ 今天早上已修並驗證。
4. **`nightly-health` 排程本身** —— `PT30M/PT4H` 的重複、`ExecutionTimeLimit=PT5M`（只殺 shell、留下孤兒）、`Hour -ge 6`（深夜不跑 catchup），三個缺陷互相咬合。
5. **睡眠喚醒證明** —— 稽核唯一剩下的真 finding，需要一次受控睡眠才能驗證；不是程式問題，是排程事實。
6. **publish 的 ps1 逾時**（D-D） —— 一個成功的發布可以留下三個壞狀態：log 截斷、Groove-Lab／Telegram 不做、每小時安全網被卡住。ps1 要有逾時、log 改由 python 自己寫。
---

## 9. 缺陷 D-D：publish 的 ps1 可以在「發布成功之後」卡住（今天早上實測）

### 事實

| 觀察 | 值 |
| --- | --- |
| 09:01 的發布 | **成功了**：收據 09:10:14 寫成 `status=verified`／`report_status=verified`／`postflight_exit=0`／`published_commit=6bf0081b…` |
| 它的 log | **只有 416 bytes**：有 `PREPARED` 與 `dashboard: WARNING`，**沒有** `PUBLISHED_AND_VERIFIED`，也**沒有** `publish_ghpages_daily.ps1 done (exit 0)`——而那一行是 `publish_ghpages_daily.ps1:52` 在發布返回**之後**才 append 的 |
| 行程樹 | `certification_catchup_guard.ps1`(09:00:00) → `publish_verified_sites.ps1`(09:01:30) → **`publish_ghpages_daily.ps1`(09:01:31) 還活著**：10 個執行緒全部在 Wait、CPU 1.16 s、**沒有任何子行程** |
| 後果一 | Groove-Lab 同步與 Telegram 推送**沒有跑**（`groove_publication_result.json` 與 `chip_telegram_result.json` 都還是 01:10 的） |
| 後果二 | `tw-invest-suite-certification-catchup` **卡在 Running 已 47 分鐘** → **10:00 那個整點不會觸發**（Task Scheduler 在上一個實例還活著時不會再開新的） |
| 後果三 | 我的機械報告原本把這次算成「失敗」，其實是「**結果未記錄**」——已把填寫器改成獨立的第三類 |

### 為什麼值得記

發布本身是好的（線上頁面與認證產物位元組相同、318 項驗收全過）。但**一個已經成功的發布可以留下三個壞狀態**：log 被截斷、後續的 Groove-Lab／Telegram 不做、每小時的安全網被卡住。

**這一次功能上沒有損失**——01:01 那次發布已經把同一個 nightly 的 Groove-Lab 與 Telegram 都做完（兩份收據都是 01:10 的、nightly_id 相同）。但機制本身是真的：**沒有任何一個人或程式在等它**，它就停在那裡，而且沒有任何一道閘門會注意到。

### 我的處置：**不介入**

- 沒有殺那三個 powershell（PID 35444／44428／6532）。
- 理由：(1) 線上版本已經驗證正確，殺掉不會讓任何東西變好；(2) 排程自己的 `ExecutionTimeLimit=PT3H` 會在 **12:00** 把這個實例收掉，那時離今晚 21:30 的 nightly 還很久，每小時的安全網會自己回來；(3) 介入系統自己的鏈，正是我這兩晚一直在避免的事。
- 我只把事實記下來，並且把填寫器改成誠實記「**結果未記錄**」，不讓報告把它說成失敗。

### 修法（待授權：`publish_ghpages_daily.ps1` 在 hashed 集合裡）

1. 發布的 ps1 要有**自己的逾時**——現在它可以無限期卡住，而且卡住時沒有任何回報。
2. log 的最後一行不該靠 PowerShell 管線在 ps1 結束時才寫；改由 python 自己寫 log（python 已經知道每一階段的結果）。
3. 「catchup 已經在跑」不能只看排程的 Running 狀態——要能分辨**活著的實例**與**卡死的實例**（排程的 MultipleInstances 設定也要一起看）。
