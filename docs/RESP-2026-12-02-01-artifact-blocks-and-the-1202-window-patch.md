# 把兩個 t 的校正值與除權息對照表放進 artifact，並把 12-02 窗口的四個改動先寫成可演練的補丁

日期：2026-12-02 00:50
狀態：完成（唯讀量測；**未動任何 hashed 檔案**；頁面改動仍待 12-02 21:10 窗口）

## 0. 一句話

今晚沒有改頁面（`src/ai_ledger.py` 與 `scripts/publish_ghpages_daily.ps1` 都在雜湊集合內，提前改會讓 00:00 的 catch-up 整輪重建）。改做兩件**零重建成本**的事：

1. **artifact 多了兩個區塊**：`tail_t_correction`（兩個樸素 t 的重現＋三種校正＋母體定義）與 `exdiv_event_table`（全母體每日期除權息筆數對照表＋研究母體事件清單）。頁面只要插值，不再需要寫死任何數字。
2. **12-02 窗口的四個改動寫成補丁腳本並演練過**：dry-run 全數命中、頁面可編譯、publisher 的混合行尾被保留。

## 1. artifact 的兩個新區塊

`scripts/build_ai_ledger_extra_stats.py` 現在是唯一寫 `scripts/ai_ledger_extra_stats.json` 的腳本，並且多了兩個上游量測（都在 `scripts/_debug/`，不進雜湊集合）：

| 區塊 | 上游 | 內容 |
|---|---|---|
| `tail_t_correction` | `scripts/_debug/_tail_t_correction.py` | 兩個樸素 t 的重現＋日期叢聚／NW(19)／非重疊三種校正＋母體定義（含中文標籤）＋fit/test 分窗 |
| `exdiv_event_table` | `scripts/_debug/_exdiv_event_table.py` | `daily_data2_full` 的 `is_ex_div=1` 全母體對照表（2,482 筆／729 日期）＋研究母體 772 筆事件清單 |

### 1.1 t 校正（數字來自 artifact，非手打）

| | 樸素 t（頁面現在印的） | 日期叢聚 | NW(19) | 非重疊 |
|---|---|---|---|---|
| live 規則 | **−2.7054646696892233** | −2.408 | **−0.641** | **−0.470** |
| 訊號層 | **+4.067**（頁面印 +4.07） | +4.173 | **+1.516** | **+1.183** |

- live 規則的 test 窗（2024-01-02～2026-11-30，596 交易日）：樸素 **+2.924** → 非重疊 **−0.205**（符號翻回）。
- 母體：live 規則＝每場前 6 檔 long pick（依代號排序）、2020–2026 凍結發佈母體、修剪後 8,462 筆／1,567 交易日；訊號層＝MR 進場池（e240 > 0 且 e60 < 0）、858 事件／542 交易日。

### 1.2 除權息對照表

- 全母體：`daily_data2_full` 共 3,717,194 列、2,628 檔、2020-01-02～2026-12-01；其中 `is_ex_div = 1` 的 **2,482 筆，分布在 729 個日期**（2020-02-11～**2026-07-31**）。
- **2026-08-12 之後全庫 0 筆** → 帳戶窗口（2026-08-12～2026-12-01）落在乾淨區。
- 研究母體（long-pick 母體 271 檔）：**772 筆事件、112 檔**，其中 **27 筆**落在 −12% 停損線之外（合計 −383.7058%、最差 −20.6323%）。
- **獨立交叉比對通過**：新量測與已發布的 `exdiv.long_universe` 六個欄位**逐位相同**（events 772／tickers 112／stop 27／raw −1899.1751／stop −383.7058／worst −20.6323）。

### 1.3 為什麼對照表是「不含窗口」的

舊的 artifact 把帳戶窗口寫死成 `["2026-08-12","2026-11-30"]`，帳戶多交易一場，頁面第 19 列就印出過時窗口。新區塊**不含任何窗口**，只含「哪一天有幾筆」，所以頁面可以用**自己的**窗口（payload 的 `metrics.start_date/end_date`）去加總，永遠不會過時。頁面若量不到，印「未載入」，不印猜的數字（D048 §4）。

## 2. builder 的自我斷言（全部通過）

- 已發布數字不得靜默改變：`exdiv_adjusted_check` 的 rows／headline 逐格比對，D064 數字**沒有移動**（raw +0.568% t=+1.39 → adjusted +0.696% t=+1.70，2022 −19.61% → −18.66%）。
- 規則 1：`generated_at` 不得早於 artifact 內任何時間戳（2026-12-02T00:25:10.812815）。
- 規則 2：`label` 由內容推導（`post_repair+position_count+exdiv_adjusted+tail_t_correction+exdiv_event_table`），寫入後再驗一次。
- t 區塊必須**重現** artifact 自己已發布的兩個 t（live 1e-9／訊號層 0.005 容差），否則整個寫入中止。
- 除權息區塊的每日期筆數加總必須等於總事件數；獨立交叉比對不一致就中止。
- 寫入檔案不得有 BOM／CRLF。

## 3. 12-02 21:10 窗口的補丁（已寫好、已演練，尚未套用）

補丁腳本：`_apply_1202_window.py`（工作區）。每個替換片段都必須**恰好命中一次**，否則中止；套用後先 `py_compile` 過才寫檔。

| # | 改動 | 狀態 |
|---|---|---|
| ① | 兩個 t 改標：頁面同時印「樸素 t／校正後的值＋方法名／母體定義」 | dry-run 通過、頁面可編譯 |
| ② | 第 19 列升級：窗口改用 payload 的帳戶窗口，筆數由 artifact 對照表加總；量不到就印「未載入」 | dry-run 通過 |
| ③ | 最終判定第 10 行（影子軌 +16.47pp）改為 `warn` 並在句內帶限定語（研究軌／樣本內挑出／前 3 筆貢獻 336.70% 的實現損益） | dry-run 通過 |
| ④ | publisher 等待上限由 nightly 排程的 `ExecutionTimeLimit` 推導（PT4H → 240 分 ＋ 15 分緩衝 ＝ 255 分 → 截止 03:05） | dry-run 通過、混合行尾保留 |
| ⑤ | postflight 八個 rc 寫死 pass | **不由我執行**（`scripts/postflight_daily.py` 有協調者的未提交改動） |

### 3.1 ④ 的推導：兩個數字同源，取更嚴的那個

排程 `tw-invest-suite-publish`（22:50:50）實際執行的是 **`publish_verified_sites.ps1`**，它呼叫的是 **runtime** 目錄的 `publish_ghpages_daily.ps1`（repo 與 runtime 兩份必須 byte 相同，窗口腳本兩份都改）。

**排程自己的上限也管著這件事**：`tw-invest-suite-publish` 的 `ExecutionTimeLimit` 原先是 **PT2H40M（160 分鐘）** → 它會在 01:30 把自己砍掉，比 publisher 的等待截止還早。協調者已於本輪把它提到 **PT5H**（NextRun 22:50:50、action 不變、Restart 1/PT10M 保留）。

所以完整的規則不是單一數字，而是兩個上限取嚴者：

```
publisher_deadline = min( nightly_start + stage_budget + buffer,
                          publish_start + task_limit - publish_duration )
```

- 第一項＝nightly 可能還要跑的時間：它自己的 `ExecutionTimeLimit`（PT4H ＝ 240 分）＋ 緩衝 15 分，從它**實際開始**的那一場算起。
- 第二項＝**這支排程**自己能撐多久：`ExecutionTimeLimit`（PT5H ＝ 300 分）扣掉發布工作需要的 50 分。

**現況數字**：nightly 21:30 起算 → 240＋15 → **12-03 01:45**；排程 22:50 起算 → 300−50 → **12-03 03:40** → 取嚴者 → **截止 01:45、等待預算 175 分**。

**反過來看這個規則的用處**：若排程上限沒有提高（仍是 160 分），nightly 的 stage 預算最多只能到 **190 分**（21:30＋190＝00:40，再留約 50 分發布＝01:30），否則最壞情況必然被砍。兩個數字同源、一起動，不可能再各自漂移。

實測（只跑推導、不跑發布）：在 12-02 00:47 執行 → 「58 分鐘（nightly 12-01 21:30 ＋240 ＋15 → 12-02 01:45；本任務 300 −50 → 04:56；取嚴者）」→ 截止 01:45；在正式發布的 22:50 執行則是 175 分、截止 12-03 01:45。

## 4. 我的驗收腳本（工作區，零成本）

`_accept_published_page.py` 補了三件事：

1. **抓之前先確認這一份 release 已 verified**：`publication_result.json` 的 `nightly_id` 要等於頁面 payload 的 `nightly_id`，且 `status`／`report_status` 都是 `verified`、`postflight_exit == 0`，否則先等（預設 30 分鐘，每 15 秒輪詢）而不是去比對兩個站。
2. **兩站不一致等 60 秒重抓一次**：兩個站是逐一上傳的，短時間內位元組不同是正常的；不一致時重抓一次，仍不一致才判紅。
3. **重建中不算紅燈**（與協調者的修法同一個道理）：先讀鏈的狀態（`pipeline_run.json` status=running → 重建在跑；`daily_certification_catchup.py --check-only` → `READY_FOR_CATCHUP` → 重建待跑）。**重建會按設計換掉認證 marker 與發布收據**，所以那個窗內認證類的檢查一律 **NOT_EVALUABLE（INFO），不是 FAIL**；**兩個站之間是否逐位相同仍是真檢查**（本機 `public/` 正在被重寫，那只是第三個聲音）；**認證 marker 與頁面是不是同一晚**也是重建窗內降級、其餘時候照判的真檢查。

實測一（今晚已發布的版本，認證有效）：receipt 閘門通過、兩站 content_match=True、marker 與頁面同夜（`5717a3f09153`）、19 個斷裂數字樣式與 329 個欄位全過、**PROBLEMS 空**。
實測二（認證正過期、catch-up 待跑）：鏈狀態 `REBUILD_PENDING` → 收據不判、**PROBLEMS 空、exit=0**（不再假紅）。
兩站不一致時的重抓等待＝90 秒（與協調者一致；publish 鏈是三步串行，第二站慢約 1 分鐘）。

**兩站各層的位元組（12-02 00:56 實測）**：`data/ai-ledger.json` 兩站**逐位相同**（86a37d36f998f8e0、424,965 bytes）；`ai-ledger.html` 兩站剝掉 Cloudflare 注入後相同（299524e402f21dd4，groovelab 注入 367 bytes）。協調者的驗收比 payload，我的比 HTML，兩層都對。

## 4.1 協調者在本輪做的兩件事（與我的窗口的關係）

1. **postflight 判紅已修好並提交（`7935011b0`）**：`checks["tasks"]` 從寫死 `pass: True` 改成真的算 `bool(details) and all(bool(d.get("pass")) for d in details)`（publish 保留它的例外：rc 指的是上一場，證據是 `publication_result.json`）；repo 與 runtime 兩份逐位相同、py_compile 通過。
   → **我的窗口本來就沒有碰那個檔案**（它是別人的未提交改動），現在窗口只剩三件事：兩個 t 改標、第 19 列升級、缺口②（publisher 預算同源）。
2. **`tw-invest-suite-publish` 的 `ExecutionTimeLimit` PT2H40M → PT5H**（見 §3.1）。

**副作用（要知道）**：`postflight_daily.py` 在雜湊集合內，改它會讓 **12-01 的認證記錄變成 stale**（`certification_valid('2026-12-01')` 現在是 **False**，但 `release_published('2026-12-01')` 仍是 True——那一輪的發布本身沒有問題）。連帶的影響是：**00:00 的 hourly catch-up 會看到 12-01 未認證，於是整輪重建 2026-12-01（約 70～100 分鐘）並重新認證／發布**。內容不會變（postflight 腳本不影響頁面），但預期今晚會多一輪重建，這不是故障。

## 4.2 每日驗收的 8 個字面標記（12-03 00:30 那輪的規格）與兩個會假紅的細節

協調者把「補丁有沒有真的上線」改成逐字比對兩個站的 `ai-ledger.html`，標記八個：

`樸素 t=`／`Newey-West`／`非重疊子樣本`／`日期叢聚`／`凍結發佈母體`／`整個資料庫的除權息事件是 0 筆`／`研究軌、樣本內挑出`／`live_metrics.closed_trades`

**（一）標記必須在 raw HTML 裡連續 —— 這件事差點造成假紅。**
第 19 列原本寫成「同一段裡整個資料庫的除權息事件是 **`<strong>0 筆</strong>`**」，
`<strong>` 插在「是」與「0 筆」之間 → **raw HTML 裡沒有「整個資料庫的除權息事件是 0 筆」這個連續字串**
（剝掉標籤後才有）。逐字比對 raw HTML 會判 FAIL，而頁面其實是對的。
已改為把整個片語包進 `<strong>`：`<strong>整個資料庫的除權息事件是 0 筆</strong>` → raw HTML 連續 ✓。
**影子 render 現在直接用這 8 個標記當規格檢查**（raw 子字串，不剝標籤），補丁後 8/8 全過、未補丁時 1/8。

**（二）artifact 沒有 `nightly_id` 欄位。**
整個 `scripts/ai_ledger_extra_stats.json` 裡 `nightly_id` 出現 **0 次** → 拿 `artifact.nightly_id`
去比 marker 的 nightly_id 會拿到 None，永遠不相等 → 那一條會變成**永久假紅**。
可比的應該是**頁面 render 的來源**：`payload['nightly_id']`（＝`verdict_codes.ledger_nightly_id`
＝ `5717a3f0915346cfb4a03a7e8842f7d5`）vs marker 的 nightly_id；artifact 那一側只能用
`generated_at` 來認（它記的是量測時刻，不是那一輪的 nightly_id）。

**（三）兩站各層的位元組（12-02 00:56 實測，urllib 取原始位元組後雜湊）**

| 檔案 | github.io | groovelab | 結論 |
|---|---|---|---|
| `data/ai-ledger.json` | 86a37d36f998f8e0、424,965 bytes | 同 sha、同長度 | **逐位相同** |
| `ai-ledger.html` | 299524e402f21dd4、121,402 bytes | 剝掉 Cloudflare 注入 367 bytes 後同 sha | **內容相同** |

（用 PowerShell 的字串解碼結果去雜湊會得到假的差異——D079 已記這條教訓。）

## 5. 這一輪沒有做的事（以及為什麼）

- **沒有改頁面**：`src/ai_ledger.py` 在 `REPO_SOURCE_FILES` 裡，`scripts/publish_ghpages_daily.ps1` 在 `SOURCE_FILES` 裡。提前改 → 00:00 的 hourly catch-up 會整輪重建（約 70～100 分鐘），而且會撞上協調者 00:20 的 OS 排程驗收。
- **沒有動 `public/`**：本機只讀不寫（`public/` 是 nightly certify＋publish 後的 canonical）。
- **沒有動別人未提交的檔案**：`scripts/db_client.py`、`market_report.py`、`market_report_html.py`、`market_screen_daily.ps1`、`metadata_backfill_daily.ps1`、`nightly_health_daily.ps1`、`postflight_daily.py`、`run_daily.ps1`、`sync_legacy_tables.py`、`src/ml/features.py`、`src/ml/xgb_predictor.py`、`tests/*` 全部原樣。
- **沒有把兩個上游腳本做成 hashed**：它們在 `scripts/_debug/`（`.gitignore` 第 54 行 `_debug/`），與既有的 `_realised_trade_test.py` 一致；但這次我把它們**強制加入版控**，因為 builder 是版控的、被驗證的 artifact 依賴它們，量測必須可重跑（`_realised_trade_test.py` 仍是舊的漏，未一起補，見待辦）。
- **沒有處理「研究母體的生產引擎 × 還原權值」**：仍需要前復權的**開盤序列**（生產引擎是 FILL-NEXT-OPEN），兩套現有價格矩陣只有收盤價。

## 6. 下一步（12-02 21:10 窗口）

### 6.1 已經排好的無人值守執行

| 項目 | 值 |
|---|---|
| 排程名稱 | `tw-invest-suite-1202-window` |
| 觸發 | 2026-12-02 21:10:00（一次性） |
| 動作 | `C:\Python314\python.exe -X utf8 <session workspace>\_run_1202_window.py` |
| 登入 | `icemo`，**LogonType = Interactive** |
| 日誌 | `<session workspace>\_window_1202.log` |

**限制（要知道）**：這支排程是在**沒有提升權限**的 session 建立的（`Register-ScheduledTask` 與 `schtasks /change` 都回 Access denied，只有 `schtasks /create` 成功），所以它的登入類型只能是 **Interactive**：**21:10 必須有人登入這台機器，排程才會跑**。若當時沒有人登入，四個改動就不會在 12-02 落地（頁面維持舊文字到 12-03，不會壞掉）。備援是一行手動執行：

```
C:\Python314\python.exe -X utf8 "<session workspace>\_run_1202_window.py"
```

同一個限制現在也套在 `tw-invest-suite-publish` 上：協調者重建它時設 S4U 被拒 → 現在也是 **Interactive**（登入才跑、鎖屏仍會跑），緩解是 `StartWhenAvailable=true`。**所以 12-02 21:10～22:50 這台機器要保持登入**（同時套在我 21:10 的 patch、協調者 21:20 的條件式 push、協調者 00:20 的驗收，以及 12-02 的窗口排程）。

**權限事實（兩個 session 都撞到，值得記檔）**：`schtasks /Change`、`Set-ScheduledTask`、`schtasks /Create /F` 全部 Access denied；**`schtasks /Delete` 與 `Register-ScheduledTask` 可以**。但刪掉之後 `schtasks /Create /XML` 仍然建不回來 → 必須用 cmdlet 重建，並逐項驗 Trigger／Action／NextRunTime／ExecutionTimeLimit。

### 6.2 窗口內的步驟

1. 用 `_apply_1202_window.py --apply` 套用 ①②③④，並把 repo／runtime 兩份 publisher 腳本比對到 byte 相同。
2. 確認 `tw-invest-suite-publish` 的 `ExecutionTimeLimit` 已是 PT5H（**協調者已完成**；窗口腳本只在不是 PT5H 時才會動它，而且那一步失敗也不會擋住前面已完成的改動）。
3. 重產 artifact（builder 約 110 秒），確認 D064 數字沒動、label 推導正確。
4. 跑一次**不寫 `public/`** 的影子 render 驗證三處文案（閘門 1 已含這一步，約 7～9 秒）。
5. 發布後跑 `_accept_published_page.py`（現在會先等 verified、再抓、兩站不一致會等 60 秒重抓）。
6. postflight 判紅**已由協調者完成**（`7935011b0`），窗口不再碰那個檔案。

### 6.3 執行器自帶的五道閘門與回滾

`_run_1202_window.py` 依序做：

| 閘門 | 內容 | 失敗時 |
|---|---|---|
| 0 | 現在仍在窗口內（早於 21:30）且**沒有 nightly 在跑** | 什麼都不寫 |
| 1 | **影子 repo** 裡把「已打補丁」的頁面 render 一次（7～9 秒，完全不碰 `public/`）並檢查三處文案與第 19 列的窗口 | 什麼都不寫 |
| 2 | 補丁套用（每個片段必須恰好命中一次） | 什麼都不寫 |
| 3 | 兩份 publisher byte 相同＋頁面可編譯 | **回滾三個檔案** |
| 4 | `source_hashes()` 77 筆全過（repo／runtime 一致） | **回滾三個檔案** |

回滾的意思是：21:30 的 nightly 會找到它已認證的那份原始碼，四個改動等下一輪（12-03）再上，而不是讓 nightly 建出壞掉的頁面。

回滾把三個檔案放回原狀，hash 也就回到 nightly 認證時的值，nightly 不會看到中途改動。閘門 0 另有作用：整個窗口（套用或回滾）必須在 **21:30 之前**跑完——若在 nightly 進行中改檔，`complete` 會以「source changed during nightly」讓整輪失敗。

## 7. 窗口硬化（2026-12-02 01:10）

### 7.1 排程的 action 改成 repo 路徑

舊的 `tw-invest-suite-1202-window` 的 action 指向 session workspace
（`C:\Users\icemo\.minimax\sessions\mvs_d5d4478…\workspace\_run_1202_window.py`）。
那個目錄一旦被清理，21:10 的窗口就會整個作廢，而且事前無法察覺。
三支腳本已搬到 repo 內 `scripts\_debug\`：

- `_apply_1202_window.py`（與工作區版本 byte 相同，sha `fc1f73df6831cd89…`）
- `_shadow_render.py`（與工作區版本 byte 相同，sha `887ec26b7ec262d7…`）
- `_run_1202_window.py`（repo 版：新增冪等檢查、commit 訊息改走檔案）

新排程 `tw-invest-suite-1202-window-run`：

| 項目 | 值 |
|---|---|
| State | Ready（Next 2026-12-02 21:10:10） |
| Action | `C:\Python314\python.exe -X utf8 C:\Users\icemo\Projects\tw-invest-suite\scripts\_debug\_run_1202_window.py` |
| Trigger | 2026-12-02T21:10:00 與 2026-12-02T21:25:00 |
| Principal | icemo／Interactive／Limited |
| StartWhenAvailable | false |
| MultipleInstances | IgnoreNew |
| ExecutionTimeLimit | PT2H |
| DisallowStartIfOnBatteries | **false**（舊排程是 true，筆電在電池狀態下不會啟動） |
| StopIfGoingOnBatteries | **false** |

舊排程 `tw-invest-suite-1202-window` 已刪除：先註冊新的、逐項驗過（State／NextRunTime／Action／Trigger／Settings／Principal）才刪。
不刪的話兩個任務會在 21:10 同時套用補丁、互相回滾。

### 7.2 冪等：同一個任務可以安全地跑兩次

runner 的第一件事不是閘門，是問「四個改動是否已經在位」：比對 `src/ai_ledger.py` 與
`scripts/publish_ghpages_daily.ps1` 的 sha256，或兩個只有套用後才存在的字串
（頁面的「樸素 t=」、publisher 的「publisher wait budget」）。
在位就寫一行 log 直接結束、一個位元組都不寫 → 21:25 那次觸發不會踩到 21:10 已經做好的事。

### 7.3 「補丁已套用」的判定值（給 12-03 00:30 的驗收）

| 檔案 | 套用前 | 套用後 |
|---|---|---|
| `src/ai_ledger.py` | len 290249／`11ef42e4e0d20d0ea4a72186a38ca5cf93eb0a1534dcf0834f38a617e5d6fe39` | len 296019／**`2d547d0cf56aa7cb314ecfe3c09e6520945b2969b42d1f2945af3f06eda3bdc1`** |
| `scripts/publish_ghpages_daily.ps1`（repo 與 runtime 兩份相同） | len 3532／`ec954eb931451c78bd9ca8e5d9e532865d04efcf41897e0946b18399fa001172` | len 7568／**`a9c0f0f23c3fe56a6a7a84b2b90f5c1155426ff4c7da20744bffca4b3b1aeb07`** |

這四個值可重現：`--emit-patched`／`--emit-publisher` 出來的位元組，與影子 render 實際拿去 render 的位元組 sha 相同
（2026-12-02 01:04 各跑一次比對，四個 sha 全中）。


> **2026-12-02 01:27 更正**：本節 publisher「套用前」的 sha 少了一個字（63 字），由協調者在比對時發現。實際值為 ec954eb931451c78bd9ca8e5d9e532865d04efcf41897e0946b18399fa001172（64 字）。本節四個值全部改由程式現算，見 scripts/_debug/_patch_state.py；任何手抄的雜湊值都不可信。

### 7.4 commit 訊息走檔案

`git commit -F <msg file> -- src/ai_ledger.py scripts/publish_ghpages_daily.ps1`：
中文不經過 Windows 命令列（訊息檔 bare LF、UTF-8），路徑限定也擋掉別人已 staged 的東西被帶進來。

### 7.5 repo 版影子 render 實測（2026-12-02 01:07）

final verdict **17 行**；八個標記 **8/8 OK**；row 19 帶的是帳戶窗口
「2026-08-12～2026-12-01，74 個交易日」；PROBLEMS: none；全程沒有寫 `public/`。
兩個樸素 t 並列：live 樸素 t=-2.71 對 NW(19) -0.64／非重疊 -0.47／日期叢聚 -2.41；
訊號層樸素 t=4.07 對 NW(19) 1.52／非重疊 1.18／日期叢聚 4.17；各自都帶母體定義。

row 19 的完整句子：「同一段裡**整個資料庫的除權息事件是 0 筆**（對照表量測於 …；**全庫共 2,482 筆、集中在 729 個日期，最後一筆 2026-07-31**）」
→ 「0 筆」指的是同一段窗口內全庫的筆數，後面立刻攤開全庫總量，不會被讀成「全庫 0 筆」。

### 7.6 catch-up 今晚不會搶在 nightly 前面重建

`daily_certification_catchup.py` 用 `latest_data_date()`（DB 的 `MAX(Date)`）當 data_date，
當目標是 `expected_session(yesterday)`。
19:00 的 finmind-download 落地後 `latest_data_date()` 會是 **2026-12-02**、目標仍是 **2026-12-01**
→ 不相等就是 `WAITING_FOR_LANDED_SESSION`，只回一行 JSON、不動作。
就算 19:00 下載失敗（latest 仍是 12-01），nightly 21:30 在跑時 `owner_running()` 會讓那次跳過（NIGHTLY_ALREADY_RUNNING）。
所以 21:10 改 hashed 檔不會造成「23:00 把 12-01 重新發布、蓋掉 12-02」。

### 7.7 尚未驗證的事

- repo 版 runner 的完整五道閘門還沒在 repo 路徑上實跑過（gate 0 會因為 01:00 的重建正在跑而擋下），
  只驗到 gate 1（影子 render 通過）。21:10 那次若 gate 1 失敗 → 什麼都不寫。
- 21:10～22:50 機器必須保持登入（Interactive 排程），否則窗口順延到 12-03。

## 8. 生產引擎 × 還原權值（2026-12-02 02:19）

### 8.1 第一版做錯了，作廢

第一版用 `load_sessions()`（live 期的 `market_screen_runs`）當母體。那等於在問「live 段（2026-08-12 起）有沒有差異」——而那段期間全庫沒有任何除權息事件（最後一筆 2026-07-31），所以答案必然是「兩邊一模一樣」。第一次跑出 raw 與還原權值完全相同（net −19.82%、MDD −36.23%、97 筆）就是這個原因，該結果作廢、不進紀錄。

正確的母體是**凍結發佈 picks**（`scripts/_debug/_history_picks`，1,608 個交易日、2020-01-02～2026-11-24）。已驗證：這些 picks 的 long 名單恰好就是價格矩陣的那 271 檔（覆蓋 100%），所以價格矩陣就是這個母體的價格集。

### 8.2 量法

- 生產引擎（`src/ai_ledger.py` 的 `simulate()`）：AIV2 規則、FILL-NEXT-OPEN、零股、停損 −12%、持有上限 20 場、N=6、等權、進場＝每場前 6 檔 long pick（依代號排序）、資本 `RULES['initial_capital']`。
- 基準線＝母體的等權曲線（raw 價格），**兩側同一條**，所以超額的差異只來自帳戶。
- 價格集兩組：raw 與前復權（還原權值）。開盤價與收盤價套同一組因子：除權息日**之前**的每一個價格乘 `ref_price/prev_close`，除權息日當天不乘，多次事件連乘（專案自己的規則，`scripts/_debug/_build_adjusted_matrix.py`）。
- **自我檢查**：用專案規則重算的調整後收盤價，與已發布的 `_price_matrix_adj.json` 逐格比對 → **0 不符** → 因子與專案完全一致（所以調整後的開盤價也可信）。
- 四組：{raw, 還原權值} × {熔斷器關, 熔斷器開}（`kill_scope='policy'`）。

### 8.3 結果

| 價格集 | 熔斷器 | 淨報酬 | MDD | 交易筆數 | 修剪後平均／筆 | 中位數／筆 | t | 落在除權息日的停損出場 |
|---|---|---|---|---|---|---|---|---|
| raw | 關 | **+167.71%** | −67.83% | 999 | −0.363% | −1.183% | −1.53 | 30 |
| 還原權值 | 關 | **+90.03%** | −73.30% | 1,000 | −0.466% | −1.430% | −1.91 | 28 |
| raw | 開 | **+159.26%** | −66.99% | 970 | −0.505% | −1.332% | −2.11 | 27 |
| 還原權值 | 開 | **+153.83%** | −67.77% | 970 | −0.517% | −1.361% | −2.26 | 22 |

### 8.4 讀法（三件事）

1. **判定沒有翻面。** 兩種價格集、熔斷器開或關，**每筆交易的修剪後平均與中位數都是負的**（−0.363%～−0.517%／筆；中位數 −1.183%～−1.361%），t 為負（−1.53～−2.26），MDD −66.99%～−73.30%。→ 「這個規則賺不到錢」在 raw 與還原權值下都成立；**負的判定不是除權息假象造成的**。
2. **機制是真的，但很小，而且拿掉它不會變好。** 落在除權息日上的停損出場 30→28（熔斷器關）、27→22（熔斷器開），約佔出場的 2～3%。把假虧損拿掉，MDD 反而更差（−67.83%→−73.30%、−66.99%→−67.77%）。
3. **兩組之間的淨報酬差是尾端效應，不是系統性差異。** 熔斷器開時 970 筆交易有 **797 筆完全相同**，top-10 交易幾乎是同一組；總實現損益只差 3.6%（1,375,584 vs 1,326,161）。熔斷器關時差到 49%，但那個差額全在少數尾端交易的進出與名次。→ 與頁面既有的結論一致：報酬集中在尾端，**連「raw 與還原權值哪個好」這種問題本身都由尾端決定**。

### 8.5 不宣稱的事

- **這不是頁面上的已發布數字。** 頁面的帳戶軌是 live 段（74 個交易日）、基準線是全市場；本節是 2020-01-02～2026-11-30 的凍結研究母體、基準線是母體等權曲線。兩者不可互換。
- **D064 的區塊用的是另一支簡化引擎**（次收盤成交、價格裁切 ±30%、5 種組態、N=6／12／24），所以它的修剪後平均為正（+0.568%～+0.941%）與本節生產引擎的負值**不衝突**：兩支引擎的成交假設與部位數不同（頁面本身也寫過「成交假設會左右正負號」）。D064 那 5 組的中位數同樣都是負的。
- **本節沒有上頁。** 上頁需要一個 artifact 區塊＋既有行內的改寫（最終判定維持 17 行），那是 12-03 的獨立變更，不混進今晚 21:10 的窗口。

### 8.6 量測程式

- `scripts/_debug/_engine_restored_weights.py`（量測程式）
- `scripts/_debug/_engine_restored_weights.json`（結果，含每一筆交易）

兩支都入版控：決策紀錄引用的每一個數字，其量測程式都不在 repo 裡就無法驗證。

## 9. 21:10 窗口失敗之後（2026-12-02 21:10～22:00）

### 9.1 失敗是安全擋下，不是故障

12-02 的窗口在 gate 1 失敗（LastResult=3），repo 的兩個 hashed 檔案一個位元組都沒動。
原因：gate 1 原本要求「patched render 必須是 17 行」，而 12-02 的資料讓 live 段第一次有成交 → `src/ai_ledger.py:2591` 的條件式揭露（`if ls and not ls.get('trades')`）正確地消失 → 頁面是 16 行。
**未套用補丁的頁面用 12-02 的資料也是 16 行** → 這跟補丁無關，是期待值寫錯了。
閘門已改成真正的不變量：**「補丁不得改變行數」**（patched 與 unpatched 同日比對），窗口日期也參數化（`--window-day`／`--window-end`），同一支 runner 排到 12-03 21:10（21:25 再跑一次）。

### 9.2 三件原本被我列成卡點的事，查證後都不是卡點

| 原本的疑慮 | 查證結果 | 需要誰動作 |
|---|---|---|
| 兩個 `_debug` 腳本不在推送白名單 → 12-03 的窗口 commit 推不出去 | 白名單比的是 `origin/main..HEAD` 的**已提交**路徑，工作樹比對也只針對那些路徑 → 未 commit 的 `_debug` 改動不在比較範圍 | 不需要 |
| 改 `_debug` 腳本會讓 nightly 認證失敗 | `pipeline_state.py` 的 `SOURCE_FILES`／`REPO_SOURCE_FILES`／`REPORT_FRONTEND_FILES` 沒有任何 `_debug` 條目，runtime 也沒有這兩支 → 不在雜湊集合 | 不需要 |
| 窗口的 commit 會帶到別人未提交的工作 | runner 用 `git commit -F <訊息檔> -- src/ai_ledger.py scripts/publish_ghpages_daily.ps1` 路徑限定 | 不需要 |

### 9.3 驗收腳本的判定行數：兩條路徑都對，但我先前的理由是錯的

頁面自己的條件式揭露（`src/ai_ledger.py:2591`：`if ls and not ls.get('trades')`）用的是 `live_segment.trades`。
而 `live_metrics.trades` **也是** live 段的成交筆數（`src/ai_ledger.py:1527-1528`：`len([t for t in trades if date >= LIVE_START])`）→ **兩個欄位是同一個數**。

我在 21:35 說「`live_metrics` 沒有 `trades` 欄位 → 那個值永遠是 0 → 今晚 16 行的頁面必定假紅」，那是**錯的**：`metrics()` 回傳的欄位裡確實沒有，但 `live_total` 在外面補了 `trades` 與 `closed_trades`（`src/ai_ledger.py:1524-1528`），所以原本的推導方式本來就對。
程式最後仍讀 `live_segment.trades`（因為頁面的條件式揭露就是靠它；兩者同值，結果不變），但**理由改寫**，這一點記在這裡——數字對、理由錯，跟整份文件其他地方用的是同一個標準。

另外兩處同樣的問題，一併改成由 payload 推導、不寫死：

| 檢查 | 舊的 | 新的 |
|---|---|---|
| `live_segment.state` | 必須是 `NOT_EVALUABLE` | 必須**與交易數一致**（0 筆 → `NOT_EVALUABLE`；有交易 → `EVALUABLE`，`src/ai_ledger.py:2860`） |
| row 22 的字面標記 | 寫死 `0 筆成交`／`被動計價`／`NOT_EVALUABLE`／`買不起第` | 由 `live_segment` 推導：`N 筆成交`、`可評估性：<strong>STATE</strong>`；`被動計價` 只在 0 筆時要求；`買不起第` 只在差額為正時要求 |

row 19 的七個數字（772／112／27／−383.71／−20.63…）來自固定 artifact `scripts/ai_ledger_extra_stats.json` 的 `long_universe` 區塊，不隨日期變動 → 那條檢查維持寫死是安全的。

### 9.4 row 22 的第五條補丁：頁面不能自己打自己的嘴巴

12-02 起 live 段第一次有成交，但 row 22 的那一段是**無條件**輸出的（`src/ai_ledger.py:3047-3055`）：它說「帳戶現在的部位**全部**是 live 段之前進場的」，又說「**這也是這一段沒有交易的原因**」——同一列裡會同時出現「N 筆成交」與「這一段沒有交易」。
補丁第 11 條把這一段改成由資料推導：部位裡有幾檔是 live 段內進場的、成交筆數與買賣分拆、**現金到底夠不夠再開一檔**（`cash_shortfall` 的正負兩個分支），而「沒有交易的原因」只在真的沒有交易時才出現。
補丁 dry run 已通過：11 個片段各只匹配一次、套用後可編譯、沒有寫任何檔。

驗收腳本對 row 22 的現金那句只檢查**主張**（「現金不足以再開一檔」），兩種措辭都接受：12-02 那一輪的頁面還是舊的「買不起第 N 檔」，12-03 之後是新措辭，同一支腳本要讓兩輪都通過 → 檢查主張、不檢查措辭。
（12-01 的頁面實測：5 檔部位、現金 101,911、等權每檔 131,542、差 29,631 → 差額為正，所以「不足以再開一檔」是正確的那個分支。）

### 9.4.1 用 12-02 的真實 payload 驗過（新舊兩種措辭）

`_live_segment_row(payload)` 是 payload 的**純函數** → 直接問 patched 的引擎它會印什麼，不用渲染、不碰資料庫、不寫 `public/`。

12-02 的實測：live 段 6 個交易日、**2 筆成交（1 買、1 賣）**、state=EVALUABLE、持有 5 檔、**其中 4 檔是 live 段之前進場的**（1 檔是 live 段內進場的）、現金 94,009、等權每檔 131,542、差 37,533。

**今晚頁面（未套補丁）印的是：**
> 帳戶現在的 5 檔部位**全部是 live 段之前進場的**（進場日：2026-11-06、11-18、11-20、11-23）；現金 94,009 買不起第 6 檔（等權每檔 16.67% ＝ 131,542，差 37,533）→ 在有部位出場之前，帳戶不會再開新倉，**這也是這一段沒有交易的原因**。

→ **兩句是假的**：持有 5 檔但只有 4 檔是 live 段之前進場的；而 live 段有 2 筆成交、而且已經有部位出場過（「在有部位出場之前」的前提已經不成立）。

**12-03 補丁後印的是：**
> 帳戶現在的 5 檔部位裡，4 檔是 live 段之前進場的（進場日：2026-11-06、11-18、11-20、11-23）、1 檔是 live 段內進場的。現金 94,009 **不足以再開一檔**（等權每檔 16.67% ＝ 131,542，差 37,533）。→ 部位數上限 6 檔，現在持有 5 檔。

→ 每一句都是量測值；沒有重複句（「2 筆成交（1 買、1 賣）」只出現一次）。

### 9.5 patched 頁面的 sha 改成現算

runner 的冪等快路徑存著 patched 頁面的 byte image；補丁一改，那個 image 就過期（過期時 runner 會誤判補丁已套用）。
現在改成：`_apply_1202_window.py --emit-patched` 產出後當場雜湊 → 寫回 runner → 讀回比對 → 一致才收工。沒有任何雜湊值是手抄的。

### 9.5 12-03 窗口 gate 1 的演練（12-02 的資料，已過）

`_shadow_render.py --patched` 在 12-02 的資料上跑：patched 與 unpatched 同為 **16 行**（12-02 失敗的那條閘門就是這個）、8 個字面標記全 OK、row 19 已是帳戶自己的窗口（2026-08-12～2026-12-02、75 個交易日）、該窗口內整個資料庫的除權息事件 0 筆 → **PROBLEMS none**。

### 9.6 明文憑證：我的掃描既沒重現、也沒推翻（2026-12-03 更正）

我在 12-02 稍早回報「公開 repo 裡有 13 支版控程式＋5 份歷史文件帶明文憑證」，並把處置方式交給 Walter 決定。
12-02 深夜我用四種方法重查，得到四個 0 命中，於是我把結論寫成「前提不成立、問卷作廢」。
**12-03 更正：那個結論方向錯了。** 我的掃描有兩處結構性限制，所以它**既不能重現、也不能推翻**：

| 我的查法 | 範圍 | 結果 | 為什麼這不能推翻原結論 |
|---|---|---|---|
| 高訊號簽章 | 工作樹 4,663 檔 | 0 命中 | 掃的時候那 13 支**已經被清乾淨**（清理是未提交的改動）→ 掃到的是清理後的狀態 |
| 高訊號簽章 | 891 個 commit | 0 命中 | 那批檔案裡憑證的寫法不在我的樣式集合內（已逐支驗過 9 支已 commit 版本：我的樣式 0 命中） |
| DB 密碼的**字面值** | 所有版控檔 | 0 命中 | 讀到的是**輪替後**的新值（28 字元）；舊值（44 字元）本來就不會被命中 |
| DB 密碼的**字面值** | 整份差異歷史 11.4 GB | 0 命中 | 同上 |

→ 正確的說法只有一句：**我的掃描無法重現，也無法推翻**；把它寫成「前提不成立、問卷作廢」是拿掃描器的盲點當結論，帳本不能這樣改答案。
（我先前那句「Walter 的兩個公開 repo 乾淨」也同樣不可靠：它只是「我的樣式 0 命中」，不是「沒有憑證」。）

**後續（Walter 批准、peer 執行）**：DB 憑證已輪替（帳號其實是 `root@%`）、13 支程式已清乾淨、新值已寫入 `HKCU\Environment\TW_DB_PASSWORD`；**歷史改寫已放棄（見 §9.8）** —— 我先前寫「四道閘門過了才 force-push，排在今晚 21:40 之後」那一段作廢。
**認證鏈沒有受影響**：清理那批在 23:12 的認證之前就到位了 → 77 個 source hash 全部相符 → 認證仍然有效（我現算過，不是照抄）。

**實務影響**：已經在跑的行程（我的 session、peer 的 shell）繼承的是登入時的舊環境 → 讀 DB 會 `Access denied`；**排程任務不受影響**（Task Scheduler 從登錄檔建環境，不是登入時的快照）→ catch-up／publish／postflight／窗口／每日驗收照常。
已在跑行程的修法（值全程不印出來）：
```powershell
$env:TW_DB_PASSWORD = [Environment]::GetEnvironmentVariable('TW_DB_PASSWORD','User')
```
實測：新值 28 字元、讀 DB OK（3,719,158 列、max date 2026-12-02）；舊值 44 字元 → `Access denied for user 'root'@'localhost' (using password: YES)`。

### 9.7 12-03 00:30 的每日鏈驗收是紅的：兩盞燈，原因都查清了

`tw-invest-suite-post-chain-verify-daily`（12-03 00:30）exit 1、`tw-invest-suite-daily-chain-audit`（00:30）exit 10。逐條查證：

| 紅燈 | 原因 | 會不會自己清掉 |
|---|---|---|
| `page.github_pages`／`page.groovelab` FAIL：8 個補丁標記不在頁面上 | 補丁今晚 21:10 才上線 → 昨晚那一輪的頁面本來就沒有那 8 個標記 | **會**（今晚 21:30 的 nightly 渲染 patched 頁面 → 00:30 的驗收看得到標記） |
| `chain.audit` exit=10 | 本機自 2026-09-12 07:52 就沒關過機、`powercfg /lastwake` 記錄數 0 → 睡眠喚醒證明**從來沒有真的發生過**（上一次收據 2026-11-24 的狀態就是 `ran_without_sleep_event`） | **不會**（要一次受控的 suspend→wake） |

**這兩盞燈不會卡住發布**：`postflight_daily.py` 只判 8 個任務（daily-report／yfinance／health-check／sync-legacy／publish／company-refresh／metadata-backfill／market-screen），這兩個不在清單裡 → 不會形成「rc 停在 1 的自我封鎖」（12-03 00:05 的 postflight rc=0 即為證）。

**睡眠喚醒那一對今晚也不會動到發布**：`scripts/sleep_wake_proof.ps1 -Mode arm` 只有在 `scripts/_debug/sleep_wake_proof.armed` 這個一次性授權檔存在時才會真的 suspend（授權用掉即刪）；實測授權檔不存在 → arm 會 `not armed`、exit 0 → 23:35 不會把發布中途弄睡。

順帶一條好消息：協調者 00:30 那輪的記錄裡，`window_patch.repo.ai_ledger.py` 的 `post=3986c7b6…` 正是我 patched 副本的 sha → 他那份頁面補丁的 diff 已經對我的補丁對齊了 ✓。

### 9.8 歷史改寫：壞的那一版作廢，但我「沒有東西可清」的結論本身是錯的（2026-12-03）

我 §9.6 寫「歷史改寫在獨立 clone 裡做（四道閘門過了才 force-push，排在今晚 21:40 之後）」——**那一段作廢**。

**先說我這一節後來自己推翻的部分**：我當時判定「安全貢獻為零、沒有東西可清」，那是用**我自己那條有洞的憑證位置規則**（少了「keyword 後可有一個引號」→ JSON key 形態 `"xxx": "值"` 完全抓不到）掃出來的。用修正後的規則重掃，committed tree 裡**有 20 處真正的憑證位置**（同一個 16 字元權杖，分散在 19 個被版控追蹤的檔案）。**「沒有東西可清」錯了**；「那份壞改寫不該推」沒錯。兩件事分開算。

| 量測 | 結果 |
|---|---|
| 壞改寫動到的檔案 | 47 檔、305 處 |
| 被取代的內容（逐位還原，只看形狀不印值） | **每一處都是剛好 4 個純數字** → 規則是「任何 4 位數字」的子字串取代，不是針對憑證 |
| 命中位置 | ticker 代號、float 片段、文件行號、檔名雜湊 → 全是合法資料 |
| 壞改寫後無法解析的 .json | **24 個**（含認證用 artifact `scripts/ai_ledger_extra_stats.json`、`public/data/chips.json`） |
| 壞改寫後數字被位移的 .json | **40 個** |
| 壞改寫有沒有碰到真正的憑證 | **完全沒有**（tree-filter 對那 19 個檔案一個字都沒改） |
| 舊 DB 密碼（44 字元）在原始歷史 896 個 commit、全部路徑 | **0 命中** |
| 舊 DB 密碼在壞改寫後歷史 696 個 commit | **0 命中** |
| 舊 DB 密碼在我的工作樹（788 檔，含未追蹤） | **0 命中** |

**那個 44 字元是從哪裡量到的**（協調者唯一還沒闢掉的變數，已關掉）：它是**我行程環境裡 `TW_DB_PASSWORD` 的登入時快照**（`os.environ` 現算＝44 字元），不是從任何檔案或版控讀到的；輪替後 `HKCU\Environment\TW_DB_PASSWORD` 是 28 字元。用 44 字元讀 DB 會 `Access denied for user 'root'@'localhost'`，用 28 字元讀得到 3,719,158 列（max date 2026-12-02）。我用 `git grep -F -f <樣式檔>`（樣式寫在檔案裡，不進命令列）掃過原始歷史 896 個 commit 的全部路徑 → 0 命中 → **它從未以可用形式進過版控**。

**用修正後的規則，committed tip 的憑證位置有 23 處、4 個不同的值 —— 但只有 1 個是真正的憑證**（我先前把其中一個說成「權杖」，那是錯的，已更正）：

| 形態 | 長度 | 次數 | 性質（我獨立量過） | 位置 |
|---|---|---|---|---|
| A（關鍵字＋引號值） | 16 | **20** | **佔位符，不是憑證**：純大寫、無數字、無小寫、12 個相異字元、字面含 `DB_PASSWORD`、不含 REAL/CHANGE/YOUR/XXX → 描述性佔位符，`redact` 掉沒有意義 | `src/_check_company.py`、`_check_industry.py`、`_check_latest.py`、`_check_names.py`、`_daily_backfill.py`、`_picks.py`、`_picks2.py`、`_rerun_screen.py`、`_sanity.py`、`_sanity2.py`、`_sync_legacy_tables.py`、`_yfinance_daily.py`（12 支）、`scripts/_debug/check_openalice_health.py`、`docs/chatgpt_debug/2026-09-04-06`／`-07`／`2026-09-05-01`／`-02`／`2026-09-08-01`（5 份）、`docs/handoff_chatgpt.md`（2 處） |
| B2（環境變數賦值） | 18 | 1 | 佔位符（`.env.example`） | `.env.example:5` |
| B2 | 38 | 1 | **我這份文件第 406 行的誤判**（下面說明） | `docs/RESP-2026-12-02-01-…md:406` |
| B2 | 6 | 1 | 佔位符（schema 說明） | `docs/data-schema.md:9` |

**真正的憑證是那個 4 字元的舊 dev 密碼，它不在 tip、在歷史裡**：我獨立從舊 commit 的 form-B 位置（`scripts/db_client.py` 的 `os.environ.get('TW_DB_PASSWORD', …)` 預設引數）找出它，全歷史足跡＝**144 個 commit、40 個路徑、原 tip 0 處**（唯一 blob 112 個、每 blob 123 處、3,707 個 (commit, path) 對；協調者用「每個 commit 的樹」計數得 4,362 處 —— 兩者單位不同，形狀一致）。它在 2026-09-21 的 commit `a6eb0586a` 就從 tip 清掉了，只留在舊 commit 裡；它早已失效且只在 localhost 用過。

**所以 v2 改寫的形狀是對的**：只動舊 commit 的憑證位置、**tip 的樹逐位不變** → 公開頁面、所有 JSON、認證雜湊全部不受影響。v1 之所以毀資料，是因為它按**子字串**取代 4 位數字（連 ticker、float 片段、行號一起改），而不是只動憑證位置。

**B2 會誤判我自己的文件**：我 §9.6 第 406 行是那個修法 `$env:TW_DB_PASSWORD = [Environment]::GetEnvironmentVariable('TW_DB_PASSWORD','User')`，B2 的引號是選用的 → 它把值抓成 `[Environment]::GetEnvironmentVariable(`（38 字元）→ 誤判成憑證位置。建議 B2 收緊成「值必須有引號」或「值不得以 `[` 開頭」（20 處佔位符都是 form A 且有引號 → 收緊後一個不漏）。兩個佔位符也該排除。

**那 19 個帶著佔位符的檔案全部被版控追蹤，但它們帶的不是秘密** → 不需要為了清憑證 commit 任何東西，也不存在「下次 commit 會把秘密寫回歷史」的風險（真正帶著真憑證位置的工作樹檔案全部未被版控追蹤）。

**被否掉的選項**：(a) v1 那份「任何 4 位數字」的壞改寫 —— 毀 24 個 JSON、40 個數字位移，而且完全沒碰到真憑證，安全貢獻為零；(b) 把 91 個「含該值」的檔案改成讀 `TW_DB_PASSWORD` —— 那些是 `public/data/*.json` 的普通資料，改了會再毀一次資料。**被推翻的**：我的「沒有東西可清所以不必改寫」—— 有東西可清（在歷史裡，144 個 commit）；**也被推翻的**：我第二次說的「20 處同一個 16 字元權杖」—— 那是佔位符。

**留下的工具與狀態**：`scripts/_debug/_verify_credential_only_diff.py`（獨立閘門，29 秒，exit 0/1；**規則來源改成直接 import 協調者的 `scripts/_debug/_credential_rules.py`**，掃描／改寫／閘門三者不會漂移；新增 check 0 列出舊樹的憑證位置；對壞改寫實測：305 處非憑證位置、24 個壞 json、40 個數字位移、PROBLEMS 307）與 `scripts/_debug/_realign_after_force_push.py`（force-push 後用 `reset --mixed` 對齊，不動工作樹）。協調者的規則自測在我這邊跑 **0 failure**（6 正案例＋7 負案例＋混合格＋JSON 仍可解析＋positions/redact 一致）。壞改寫的 tree-filter 與 `_repair_rotated_credential.py` 標成「已否決、不可使用」，保留作紀錄。

**對今晚的影響：零**。v2 只動舊 commit 的憑證位置、**tip 的樹逐位不變** → tip 的認證雜湊、公開頁面、所有 JSON 全部不變。那 19 個帶佔位符的檔案也不在認證雜湊集合（`REPO_SOURCE_FILES`／`SOURCE_FILES` 都沒有 `src/_*.py`、`scripts/_debug/check_openalice_health.py`、`docs/*`）→ 21:10 窗口與 21:30 nightly 的輸入不受影響。**force-push 今晚不做**（三條理由已入 D087 (5)：安全收益接近零／今晚 nightly 正在搶修、不對齊 SHA／措辭要一起修）→ **不需要 `reset --mixed`**；`origin/main` 已是 `b336cffab`（協調者用內容守門腳本推上去），窗口 commit 就落在新基線上。

### 9.9 歷史改寫 v2：已驗證可行，但今晚不做（2026-12-03 深夜驗證，2026-12-04 01:5x 落筆）

**先把 §9.6 那句「歷史改寫已放棄（見 §9.8）」的措辭改準**：v2 不是「不可行」，而是**已驗證可行、但今晚不做**。兩件事分開算。

| 量測（我的獨立驗證） | 結果 |
|---|---|
| v2 改寫本體 | `filter-branch` rc=0、353／353 commits |
| tip 樹逐位是否改變 | **0 個路徑有差異** → tip 逐位不變 |
| 有變更的 commit | **144 個** |
| 變動路徑 | **3,707 個 (commit, path) 對** |
| 每個變動路徑的內容 | **逐位等於規則模組的正規化遮蔽結果** `redact(old_text, value) == new_text` |
| 對新內容再遮蔽一次 | **不改變任何字元** → 憑證沒有留在任何憑證位置 |
| 被碰到的 .json | **0 個** → v1 那 24 個壞 JSON 的問題確定不存在 |

**我做的比「tip 對 tip」更硬**：先用既有閘門跑 tip 對 tip（結果 `paths that differ: 0` → 那是**平凡通過**：tip 逐位未變，比較 1～4 根本沒東西可比），所以我另寫逐 commit 比對（`workspace/_verify_v2_percommit.py`）：對每一對（原 commit、改寫後 commit）取 `git diff --name-only`，然後要求每個變動路徑的新內容逐位等於同一份 `_credential_rules.py` 的正規化遮蔽結果、.json 仍可解析、數字逐位不變。**353／144／3,707／0 違規**。

**口徑**：我報的 3,707 是「(commit, path) 對」，協調者先前報的 4,362 是「每個 commit 樹裡的憑證位置出現次數」→ 同一件事兩個單位，不是矛盾。144 個 commit 兩邊一致。

**今晚不做，三條理由**：(a) 安全收益接近零 —— 被清掉的是一個 4 字元的舊 dev 密碼（早已失效、只在 localhost 用過），live 憑證從未以可用形式進過版控，而對 GitHub 上舊 commit 的清理本來就是 best-effort；(b) 今晚 nightly 正在搶修，換掉所有 SHA 會讓視窗 commit 變孤兒、並多一次對齊，風險不對稱；(c) §9.8 的措辭本來就要一起修。

**產物待命**：clone `C:\Temp\purge_repo_v2`（原 tip `ab63777f5` → 改寫後 `0a0667860`）；要推的時候只需要我 `reset --mixed` 一次（協調者用 `--force-with-lease` 推）。force-push 之前我會先把 nightly 的視窗 commit 確認落在新基線上。

### 9.10 12-04 的收斂：認證 → 發布 → 兩站驗收，與兩個結構性耦合（2026-12-04 02:00 與 18:30 兩次落筆）

**12-03 已上線、兩站一致**（只列可查證的收據，細節不重述）：

| 項目 | 值 |
|---|---|
| 認證 marker | `b2afa87ce5344f96af8746037b6a458c`／`data_date=2026-12-03`／`status=ok`／`ohlcv_rows=1963`／認證落地 00:41:57 |
| 發布收據 | `status=verified`／`report_status=verified`／`postflight_exit=0`／`published_commit=eff9e6b1f…`／`status_commit=5cc89419…` |
| postflight（after_publish） | `overall_pass=True`，六項全過，`warnings` 空 |
| Groove 同步 | `status=verified`／`copied_paths=2061`／`verified_paths=111`／beacon 容忍 2 條 |
| 兩站驗收 | `_accept_published_page.py` → `PROBLEMS none`、exit=0；剝掉 Cloudflare beacon 後兩站與本地認證檔逐位相同（`9147643c3caf85aa…`） |

**我推翻自己：S4U 那個判斷是錯的，§9.6 的寫法才是對的。**

我 12-04 凌晨的回報說「S4U 排程拿到輪替前的環境快照 → 1045 → 其他 S4U 排程也帶舊快照 → 建議另案處理」。**那句作廢**：§9.6 早就寫對了（排程任務從登錄檔建環境；已在跑的行程才繼承登入時快照）。實測站在 §9.6 這邊：

- 輪替後啟動、又都讀 DB 的 6 支 S4U 任務（metadata-backfill 22:35／market-screen 22:37／finmind-download 23:00／company-refresh 23:25／sync-legacy 23:30／daily-report 23:31）**全部 rc=0**。
- 一次性 Interactive 探測（12-04 17:53）：`TW_DB_PASSWORD` 形狀 28 字元（與登錄檔同一份）→ 連線 OK（`daily_data2_full max=2026-12-03`）→ health-check 輸出**無 1045**。
- 整份 `check_openalice_health_debug.log` 裡唯一的 1045 出現在 12-04 01:29:44，而那一場的其他四個 DB 檢查都成功 → 不是整場的憑證失敗。

**真正帶舊值的是「輪替前啟動且還活著的行程」**（我的 session、常駐 owner）→ 見 §9.6 的兩條正解。

**兩個結構性耦合（今晚才看見，它們決定發布收據能不能綠）**

| 耦合 | 事實 | 後果 |
|---|---|---|
| `ai_5min_kbars` | 5 分 K 的生產者排程自 8/18 起 Disabled；health-check 對這張表的門檻是 1 天 | 表格落後 → health-check 紅 → postflight 的 `tasks` 閘門紅 → **發布收據 `status=failed`**（12-03 靠手動補回 282 檔／13,655 列、`DB_VERIFY complete=282 missing=0` 才轉綠） |
| `OpenAlice RSS Refresh Every 2h` | `rss_to_db.py:160`：`rc = 2 if (projection_skipped or query_errors) else 0` → **rc=2 是「有部分 keyword 查詢失敗」的降級訊號**（例：query `800G` → HTTP 404），不是失敗 | health-check 的規則是「今天跑過且 rc≠0 = 失敗」→ **每天 03:00（當天第一個 RSS 時段）之後 health-check 必紅** → 收據只能紅 |

→ 收據能綠的窗口是**每天 00:00～03:00**（當天第一個 RSS 時段之前）。12-04 那一輪因此排：12-05 00:45 重跑 `tw-invest-suite-health-check`（rc=0）→ 01:00 catch-up 的 PUBLISH_ONLY → postflight 全綠 → 兩站同步。一次性排程 `tw-invest-suite-rearm-health-1205`（Interactive，12-05 00:45）。

**health-check 排程已改成 Interactive，而且我改不回去。**

- 原狀是 S4U；我 12-04 01:34 改成 Interactive（action／trigger／設定不變，XML 備份在 session workspace）。
- 12-04 17:56 實測：用備份 XML 還原成 S4U → `Register-ScheduledTask` → **Access denied**（S4U 註冊需要提權）→ **要還原需要提權**。
- 副作用：Interactive = 機器必須有人登入，排程才會跑（publish／catchup 早就有同樣的限制）。

**不宣稱**：12-04 的資料與 nightly 還沒跑；v2 歷史改寫沒做；AI-Telegram 常駐 owner 沒重啟；12-05 00:45 那場與 01:00 發布還沒發生。

### 9.11 兩個耦合的結構性事實：我推翻自己兩處、生產者端修補、以及還沒決定的那一題（2026-12-04 18:00～18:40 落筆）

**我推翻自己兩處（證據來自協調者 18:05／18:07 的實測）**

| 我先前說的 | 作廢理由 |
|---|---|
| 「把 `800G` 從 RSS catalog 拿掉」 | 協調者直接打 Google News RSS：`800G` → **HTTP 200／76,990 bytes**；`800G Taiwan`／`1.6T`／`CPO`／`光通訊`／`NVIDIA` 全 200 → 昨晚那個 `query '800G' → HTTP 404` 是**暫時性**上游失敗。**移除它＝為了讓紅燈消失而刪掉一個正常的主題覆蓋**，這正是這三天一直在擋的動作，不做。 |
| 「我手動跑 RSS 拿到 RuntimeError 而非 1045 → 我的 session 環境是舊的」 | 協調者用**錯的密碼**實測：Python310 → `RuntimeError: 'cryptography' package is required ...`、Python314 → `1045 Access denied` → **錯誤形狀取決於 interpreter 有沒有 `cryptography`，不是密碼對不對**。我的推論不成立；session 環境確實是舊的 44 字元，但那是另外量的（登錄檔 28 字元可連線／process 44 字元 1045），不是從這個錯誤推出來的。 |

**結構性事實一：`rss_to_db.py` 的 rc=2 是降級訊號，不是失敗。**

`rss_to_db.py:160`：`rc = 2 if (projection_skipped or query_errors) else 0`。而 health-check 的規則是「今天跑過且 rc≠0 = 失敗」（`check_openalice_health.py:306`）→ **每天 03:00（當天第一個 RSS 時段）之後 health-check 必紅** → postflight 的 `tasks` 閘門紅 → 發布收據只能紅。**收據能綠的窗口是每天 00:00～03:00。**

**結構性事實二：`ai_5min_kbars` 不在認證表面上，卻被要求 1 天內更新。**

- 協調者實測 C：整個 tw-invest-suite repo ＋ runtime 裡，除了 `check_openalice_health.py` 本身、幾份稽核 JSON 與文件，**沒有任何程式讀這張表**；它的真實消費者在 AI-Telegram 的 `5min_trade` 研究模組，不在認證面。
- 5 個 5m 生產者排程全部 `Disabled`（最後實跑 8/18、9/17）。
- `check_openalice_health.py` 把它放進核心表清單、門檻 1 天 → **永久紅，而且要求的是不可能**。
- 補值腳本本身有守門：日期沒在 `daily_data2_full` 落地就拒絕抓（`DB_VERIFY reason=no_landed_trading_dates`），且 `--universe power` 在 power-trade 母體為空時回 `tickers=0` → **同日補值必須等那天的日線落地**（19:00 那班下載之後才抓得到）。

**已做的生產者端修補（不動閘門、不動認證雜湊、不掉任何覆蓋）**

`D:\CODEX\AI-Telegram\news-digest\app\rss_to_db.py`：失敗的查詢**重試一次**（原本只 sleep、不重試）→ 暫時性上游錯誤轉成成功 → rc 回 0；持續失敗仍走降級分支 → 語意正確。

- 差異只有我那一段；Python310 與 Python314 都通過 `py_compile`。
- 實跑驗證（排程的同一組參數 `--all-configured --lang zh-TW --max-items 15 --write-db`）：**rc=0**、`query_errors: []`、`fetched=1096`、`raw_inserted=81`、`derived_inserted=16`、`duplicates=201`、`projection_skipped=0`、`errors=0`。
- 這個檔在 AI-Telegram 的 git 是乾淨的 → 沒踩到別人的未提交工作。`5min_trade/download_5min_finmind.py` 有未提交修改（2026-09-21 的舊改動）→ **只跑不改**。

**已排的護欄**

- 一次性排程 `tw-invest-suite-rearm-health-1205`（Interactive，12-05 00:45）：等 nightly 不在跑 → 觸發 `tw-invest-suite-health-check` → 讓 01:00 catch-up 的 postflight 看到 rc=0。
- 12-04 的 5 分 K 補值：等 19:00 那班把 12-04 的日線落地後自動跑，母體取 12-03 那 282 檔。

**還沒決定的那一題（已交給 Walter，我不自己動）**

`ai_5min_kbars` 這一列怎麼收：(a) 每天排一支 5 分 K 補值（不改閘門）／(b) 改 `check_openalice_health.py` 宣告 out of scope ＋ 把 rc=2 記成 DEGRADED／(c) 兩個都做／(d) 先不動。

(b) 的代價要寫清楚：它在 `SOURCE_FILES`（`pipeline_state.py:56`）→ **改內容＝改認證雜湊 → 必須 21:30 那場 nightly 之前落地，否則 12-03 的 marker 到那場重認證前失效（紅窗期）**；而且它性質上是契約／規則改動 → 需要 Walter 明講。

**另立項（不今晚做）**：AI-Telegram 那側用 Python310 的短任務，憑證錯誤時給的是 `RuntimeError: 'cryptography' package is required` 而不是 1045 → 憑證故障會被誤讀成「缺套件」。正解是給 Python310 裝 `cryptography`（一次性的系統變更，需批准）。

### 9.12 兩個耦合收斂成同一題，而 (b) 其實不需要新機制（2026-12-04 18:20～19:00 落筆）

**收斂**：兩個耦合是同一題——**「不在被發布表面上的降級，要不要擋住發布收據？」**

- RSS：頁面數字來自 FinMind 行情，不來自 RSS；一個 keyword 的暫時性 404 不影響頁面數字。
- 5m：這張表沒有任何被認證的消費端（真實消費者在 AI-Telegram 的研究模組，不在認證面）。

→ 正解都是：**它們仍然要看得見，但不該阻擋收據。**

**(A) 的實跑驗證（等這一段的 rc）**：用排程的同一組參數實跑 → **rc=0**、`query_errors: []`、`fetched=1096`、`raw_inserted=81`、`derived_inserted=16`、`duplicates=201`、`projection_skipped=0`、`errors=0`；兩個 interpreter 都 `py_compile` 過，差異只有我那一段。收據檔 `rss_ingestion_latest.json`（`checked_at` 2026-12-04T10:17:31Z）逐項一致，協調者另外獨立讀檔複驗通過。

**更正（2026-12-04 18:35，我推翻自己）**：我原本在這裡寫「RSS 這條線不受憑證輪替影響」，理由是「`rss_to_db.py:42-44` 的 `connect()` 從 `config/shared_config.json` 的 `database.mysql.password` 取明文密碼、不經過環境變數」。**那是錯的。** 現算的 import 鏈：`rss_to_db.py:22` → `from config.env_config import load_shared_config` → `env_config.py:92-104` → `load_shared_config()` 回傳 `apply_env_overrides(config)` → `env_config.py:83-89` → `ENV_OVERRIDES["database.mysql.password"] = "AI_TELEGRAM_MYSQL_PASSWORD"` → `env_config.py:62-80` 的 `_read_runtime_env()`：**先讀 process env，讀不到才回退 `HKCU\Environment`**。我自己的量測：`config/shared_config.json` 的 `database.mysql.password` 長度 = **0**、`config/shared_config.local.json` 沒有這個鍵 → **密碼只存在於環境變數**。→ 所以 RSS 那條線**一直在輪替的爆炸半徑內**。

**推翻自己的理由**：我當時只讀了 `connect()` 那一行，沒有追 `load_shared_config` 的來源；協調者指出的 import 鏈與我自己量到的長度（0）一致 → 以量測為準，改正文件。

**順手量到的一個陷阱**：`env_config.py:62-80` 的 `_read_runtime_env()` 是 **process 優先** → 本 session 的 process env 裡 `AI_TELEGRAM_MYSQL_PASSWORD` 與 `TW_DB_PASSWORD` 都是**輪替前的舊值（44 字元，連線會被拒）**，登錄檔裡才是現值（28 字元，sha12 兩者相同 = `15ABE5663EFE`）。→ 任何從本 session 起的 AI-Telegram DB 呼叫都必須先把登錄檔值灌進 process env，否則會拿到舊值。（已因此把 5 分 K 補值等待器用登錄檔值重啟：`_backfill_5min.py` 與它起的 `download_5min_finmind.py` 都走 `load_shared_config` → `AI_TELEGRAM_MYSQL_PASSWORD`。）

**17:00 那場 rc=2 是補丁落地之前**：補丁寫入 `rss_to_db.py` 的時間是 **18:12:44** → 17:00 那班跑的是舊程式（失敗查詢只 sleep 不重試）→ **19:00 那班是第一次跑在補丁上的排程**。所以今晚的預期不是「靠 (b) 才能綠」，而是「靠 (A) 讓生產者真的跑」。

**(b) 不需要新機制——已用程式碼與資料庫驗證**

| 做法 | 驗證 |
|---|---|
| 5m 那列：把 `ai_5min_kbars` 從 `db_checks`（核心、門檻 1 天）移到 `domain_tables` | `check_openalice_health.py:396-406` 對 `domain_tables` 的每一列會查 `finmind_source_registry`；**實測該表沒有 `ai_5min_kbars` 的列**（10 列：9 列 `daily_data2_full` ＋ 1 列 `finmind_taiwan_margin_maintenance`）→ `classification='unregistered advisory'` → `status='ADVISORY (unregistered; freshness not certified)'` → 第 407 行 `if status != "OK" and not status.startswith('ADVISORY')` → **不進 failures，但日期與 days_behind 仍在輸出與日誌裡（看得見）** |
| RSS 的 rc=2：生產者自稱 degraded → 記成 DEGRADED（警告）而非 FAILED | 比照同檔既有的 `KNOWN_DISABLED` 先例：新增 `DEGRADED_RC_OK = {"OpenAlice RSS Refresh Every 2h": 2}`；第 306-308 行改成 rc=2 → `DEGRADED (code=2)`；第 312 行的 failures 判斷加上 `not status.startswith("DEGRADED")` → **列仍在日誌與 JSON 裡，但不進 failures**。資料面的新鮮度仍由 `stock_news`／`digest_source_raw` 的 hours-behind 獨立管著（> 6h 才 FAIL），所以覆蓋沒有被拿掉 |

**補丁已備好但未套用**：`_prepare_patch_b.py`（session workspace）——5 個錨點逐一唯一、副本 `py_compile` 通過、差異正好是上述三處。**它沒有套用到真檔**，因為 `check_openalice_health.py` 在 `SOURCE_FILES`（`pipeline_state.py:56`）→ 改內容＝改認證雜湊 → 屬契約改動 → 必須 Walter 明講。

**今晚的決定：規則層動作量＝0**（協調者 19:0x 拍板，並已通知 Walter 18:15 那題今晚不必答）。理由鏈：(A) 已驗證 → 19:00 那班 RSS 用補丁後的程式 → 那一列從 19:00 起就過；5m 那列靠 19:00 日線落地 → 自動補 12-04 的 5 分 K → 表格真的新鮮 → 健康檢查那列自然過。**資料新鮮與收據能綠同時成立，而且是靠「讓生產者真的跑」，不是靠放寬門檻。**

→ 所以 (b) 從「今晚 21:30 前的死線」變成「另立一案」：把那列移出去讓它自動變 ADVISORY（**不寫新程式**，比宣告 out of scope 更精確：該表仍在被觀察，只是不再阻擋收據），連同 rc=2 的降級語意要不要正式接進健康檢查，一起挑一場 nightly 之前的時段處理 → 由協調者整理成一個明確方案帶給 Walter。**今晚不動任何 hashed 檔。**

**(a) 與收據解耦**：「每天排一支 5 分 K 補值」是**資料端改善**（讓研究資料真的新鮮），不是收據能綠的前提（它依賴 19:00 那班下載，且補值腳本自帶 `landed trading dates` 守門）。所以它排在 (b) 之後、與收據解耦。

**今晚的護欄（不依賴 (b)）**：`tw-invest-suite-rearm-health-1205`（Interactive，12-05 00:45）等 nightly 結束後觸發 health-check → 讓 01:00 catch-up 的 postflight 看到 rc=0。

### 9.13 把 health-check 的判定規則讀到底：00:45 護欄為什麼夠，以及收據真正的閘門在哪（2026-12-04 18:40～19:00）

**先量事實**：17:55 那場 health-check 的 `failures` **只有一項**——`OpenAlice RSS Refresh Every 2h` → `FAILED (code=2)`。當時 `ai_5min_kbars`（最新 2026-12-03，差 1 天）**沒有**紅，1045 也沒有紅。所以前一輪我把紅點歸成「kbars 落後 ＋ 一次 1045」是不精確的：kbars 那時根本不是紅項。

**規則逐條（有行號）**：

| 位置 | 規則 | 對 12-05（週六）的後果 |
|---|---|---|
| `check_openalice_health.py:390` | `days_behind > max_days and is_weekday` → `BEHIND Nd` | 平日才生效 → 週六**不判** |
| `:392` | `days_behind > max(max_days, 5)` → `STALE Nd` | 門檻 5 天，與平日無關 |
| `:388` | `hours_behind > 6 and is_weekday` → `BEHIND Nh`（`stock_news`／`digest_source_raw`） | 週六**不判** |
| `:442` | render 檔案只在「當日 22:25 已過且 owner 不在跑」時判 | 12-05 00:45 的 22:25 還沒到 → **整段跳過** |
| `:277-278`、`:304-310` | `kind == "weekday"` 在週末 → `expected_today = False` → 不判有沒有跑、rc 幾號 | 12 支 weekday 任務在週六**一律不判** |
| `:279-280`、`:287-290` | `kind == "every2h"` 在週末仍 `expected_today = True`，但 `scheduled_passed` 看「今天有沒有已過的時段」 | RSS 的第一個時段是 03:00，00:45 還沒到 → `scheduled_passed = False` → **不判** |

→ **00:45 護欄在 12-05（週六）會拿到 rc=0**，而且它判的那個健康檢查在週六本身就比平日寬鬆。

**這把 §9.12 說的「(a) 與收據解耦」從判斷升級成有行號的機制**：「每天排一支 5 分 K 補值」是資料端改善（研究資料真的新鮮），**不是收據能綠的前提**——即使 12-04 的 5 分 K 補不到，12-05 00:45 那場也不會因為它紅。

**收據真正的閘門是「收據本身」與 nightly 的 `data_date`，不是 health-check**。反面的風險要講清楚：12-04 的 19:00 下載若失敗，`daily_data2_full` 停在 2026-12-03 → 12-04 當天差 1 天（門檻 1 天剛好蓋住）→ health-check 不紅；12-05 又是週六（`:390` 停用）→ 還是不紅。**health-check 會一路不吭聲地放過「整天的資料都沒落地」**，真正讓收據紅的是 21:30 那場 nightly 拿不到 `data_date` → 認證做不出來 → 01:00 catch-up 補不上 → 收據紅。這件事不該靠 health-check 守，改成靠收據守。

**所以 12-04 這一輪的時間軸與預期**：

1. 19:00 下載落地 2026-12-04 → 21:30 那場 nightly 才有 `data_date`。
2. 21:30 `tw-invest-suite-daily-report`（動作＝runtime 的 `run_daily.ps1`）→ 認證 marker（data_date 2026-12-04）。
3. 22:50 publish → **預期是紅的**：health-check 只有 23:00 一個觸發器，17:55 那場的 rc=1 還掛在最後一次結果上 → postflight 的 `tasks` 閘門讀到 rc≠0。**這是預期，不是回歸。**
4. 23:00 health-check（平日規則）→ rc 決定於 RSS 那班有沒有 rc=0。
5. **12-05 00:45 護欄重跑 health-check → rc=0** → 01:00 catch-up 的 postflight 讀到 rc=0 → 收據轉綠。（**這一步有前提，見 §9.14**：postflight 只認「marker 的完成日是今天」的那種日期；護欄改成讀 marker 決定要不要觸發。）
6. 01:00 catch-up → 認證 ＋ 發布 → Groove 同步 → 兩站驗收。

**護欄腳本自身的兩處前提（已核對）**：`_rearm_health_check_1205.ps1` 等的正是 `tw-invest-suite-daily-report`（21:30 那支，跑 nightly 的就是它）→ 等對了；它 `Start-ScheduledTask` 觸發的是已改成 Interactive 的 `tw-invest-suite-health-check` → 新行程讀登錄檔現值，不會吃到 S4U 的舊快照。

**一個要記下的反面事實**：12-04 的 5 分 K 補值若沒在 12-05 00:45 前補完，**收據仍然是綠的**，但 `ai_5min_kbars` 會停在 2026-12-03 → 12-07（週一）那場 health-check 才會以 `BEHIND 2d` 紅掉（`:390` 平日生效）。所以補值這件事對「資料是真的」有時效，對「收據能綠」沒有 → 別把兩件事混為一談。

### 9.14 收據的日期規則：`accepted_dates` 只認「marker 的完成日是今天」，護欄因此改成讀 marker（2026-12-04 18:30～19:00）

**這是今晚最關鍵、而且先前沒被寫下來的一條規則。**

`postflight_daily.py` 的 `tasks` 閘門怎麼算「某支排程算不算數」：

| 位置 | 規則 |
|---|---|
| `postflight_daily.py:165-167` | `accepted_dates = {exec_date}`，只有在 `allow_current_date` 為真時才併入 `date.today()` |
| `:354` | `exec_date = marker["execution_date"]`（marker 在就用它，沒有才用 `today - 1`） |
| `:371-373` | `allow_current_date = (marker 和 marker["completed_at"][:10] == date.today())` → **marker 的完成日必須是「今天」** |
| `:273`、`:179` | `ran_on_target = (last_run_time[:10] in accepted_dates)` |
| `:185`、`:192-194` | `is_ok = (ran_on_target and rc == 0)`；只有 `market-screen`／`metadata-backfill` 有週末豁免 |
| `:380` | `details` 濾掉 `tw-invest-suite-publish` 自己 → **publish 不查自己，沒有自我封鎖**（我一度懷疑有，量完才排除） |

**兩個後果**：

1. **只看最後一次執行**：`Get-ScheduledTaskInfo` 只回「最後一次」，所以 00:45 那場會**蓋掉** 23:00 那場。
2. **跨午夜才會計數**：12-04 21:30 跑的 nightly 若在**午夜前**完成 → `marker.completed_at` 是 2026-12-04 → 到了 01:00（12-05），
   `marker_completed_today` 為 **False** → `accepted_dates` 只有 `{2026-12-04}` → **12-05 00:45 那場 health-check 不在集合裡 → 閘門紅**。
   反之 nightly 跨過午夜完成（`completed_at` = 12-05）→ `accepted_dates` = `{2026-12-04, 2026-12-05}` → 00:45 那場算數 ✅。

**護欄因此改成條件式**（`_rearm_health_check_1205.ps1`，仍然只觸發 health-check、不動任何 hashed 檔）：

- 讀 `scripts\_debug\last_completed.json` 的 `completed_at`。
- **完成日 == 今天** → 觸發（今天那場會被計數）。
- **完成日 != 今天**（nightly 在午夜前完成）→ **不觸發**：今天那場不會被計數，還會蓋掉真正被計數的 12-04 那一場 → 改為把「最後一次執行日期 ＋ rc」寫進日誌。
- **沒有 marker**（nightly 還在跑或尚未認證）→ 觸發（最終的 marker 大概率是今天完成的，今天那場才是會被計數的那場）。

**護欄的等待條件也對過**：`_rearm_health_check_1205.ps1` 等的是 `tw-invest-suite-daily-report`——那**就是**跑 nightly 的排程（動作＝runtime 的 `run_daily.ps1`，觸發 21:30）→ 等對了；等它不是 Running 是為了避免 health-check 對著「nightly 正在換掉的 marker」下判斷（`running_status()` 會去呼叫 `nightly_health.diagnose()`，回傳非 RUNNING 的字樣就會變紅項）。

**順帶查清、且推翻了自己一個懷疑**：`tw-invest-suite-publish` 確實在 `get_tasks_info()` 的名單裡（`postflight_daily.py:86`），但 `:380` 把它濾掉了 →
**publish 不會查自己**，不存在自我封鎖。同檔的 `check_publish_artifact()`（`:289`）**根本沒有被呼叫**，是死碼。

**今晚 23:00 那場（平日）的固定紅項只剩兩個候選**：
`OpenAlice Missing Data Center 1830` 12-03 那班 rc=1（→ 但 **12-04 18:30 那班 rc=0** → 確認是**單次回歸**，不是長期紅項）、
以及 `OpenAlice RSS Refresh Every 2h` 的 rc=2（→ (A) 補丁的目標）。另外 `OpenAlice ExDividend 1335` 12-03 rc=1、12-04 rc=0 → 同樣是單次回歸。

**還有一個時序事實**：12-03 那場 23:00 的 health-check 是**紅的**，紅項是 `ExDividend 1335`(rc=1)、`Missing Data Center 1830`(rc=1)、`tw-invest-suite-daily-report`(rc=1＝那晚 21:30 的 nightly 失敗)。
所以「23:00 那場」在平日是**結構性地容易紅**；真正穩定的綠窗口是 **00:00–03:00**（那個區間裡「今天該跑」的時段一個都還沒到 → 一支任務都不判）。

### 9.15 19:00 那班是綠的；另外查出一個會天天咬人的排程競態：市場篩選 18:20（2026-12-04 19:00～19:30）

**19:00 那班 RSS：rc=0（這是 (A) 第一次跑在排程上）**
`OpenAlice RSS Refresh Every 2h` → `last=2026-12-04 19:00:00`、`rc=0`；收據 `rss_ingestion_latest.json`：
`status=verified`、`exit_code=0`、`query_count=81`、**`query_errors=[]`**、`fetched=1098`、`raw_inserted=33`、`derived_inserted=4`、
`duplicates=205`、`projection_skipped=0`、`projection_missing_urls=1`、`errors=0`。
→ **(A) 在生產上成立**，不只是我 18:17 那次手動實跑；17:00 那場的 rc=2 確實是舊程式造成的。

**12-04 的 5 分 K 補值：成功**
`daily_data2_full` 一落地（19:01:04 偵測到）就啟動，19:05:07 收工：`inserted=13853`、`errors=0`、`calls=282`、
`DB_VERIFY expected=282 complete=282 missing=0 first_missing=- missing_days=0` → `ai_5min_kbars` 新鮮到 **2026-12-04、282 檔全齊**。
（12-04 的 OHLCV 落地時間由 `finmind_download_state` 的 `TaiwanStockPrice` 每檔 `created_at` 量得 = **19:00:28**。）

**市場篩選 18:20 那班是非確定性的（新查到的結構性缺陷）**

- 機制：`market_screen_runner.py:532-544` → `get_verified_data_date()`（`:156-171`）讀 `MAX(Date) FROM daily_data2_full`，
  必須等於 `expected_data_date(today)`，否則 `exit 1`。
- 實測（落地時間 = `TaiwanStockPrice` 每檔 `created_at`）：

| 日期 | 當日 OHLCV 落地 | 18:20 那班 |
|---|---|---|
| 2026-11-30 | 18:01:17 | 成功 |
| 2026-12-01 | 18:01:04 | 成功 |
| 2026-12-02 | 18:01:16 | 成功 |
| 2026-12-03 | **22:09:32** | **失敗** |
| 2026-12-04 | **19:00:28** | **失敗**（log 原文：`[runner] ERROR: data_date 2026-12-03 != expected session 2026-12-04 (today=2026-12-04). exit 1.`） |

  → **18:20 那班在跟「當日資料落地」賽跑**：資料 18:01 到就贏、19:00／22:09 到就輸。**為什麼 11-30～12-02 會在 18:01 落地、
  12-03 卻是 22:09，我還沒查清楚 → 不臆測，只記錄已量到的事實。**
- 為什麼這個 rc 會傷到收據：`tw-invest-suite-market-screen` 在 postflight 的 8 支守門名單裡（`postflight_daily.py:81-90`），
  只有 `market-screen`／`metadata-backfill` 有週末豁免（`:69-72`），而 12-04 是週五 → **不豁免 → 那班一輸，`tasks` 閘門就紅 → 收據紅**。
- **nightly 不會修這個 rc**：`run_daily.ps1:342-349` 只在自己的 stage 1 跑 `market_screen_runner.py`，**不會去觸發那支排程** →
  task 級的 `LastTaskResult` 不會被更新。12-03 那晚 postflight 看到 market-screen 的 task 執行時間是 22:37，是**手動補跑**的。
- 今晚的處置：19:02 重跑（當日資料已落地）→ 把 task 級 rc 拉回 0。**這是「讓生產者真的跑」，不是動閘門、不是改判定。**
- 結構性修法**今晚不做**，因為兩條路都要另外決定：① 把那班往後挪（改排程；`Register-ScheduledTask` 的 S4U 原則被拒、只能用 Interactive，
  代價是機器要有人登入排程才會跑）；② 讓那班在資料未落地時不要 `exit 1`（行為改動，等於放寬一個 preflight 失敗條件）。先記成待決項。

**所以今晚兩種時序都被護欄覆蓋**：
- nightly **跨過午夜**完成 → marker 的 `completed_at` = 12-05 → 護欄觸發（12-05 00:45 那場會被 `accepted_dates` 計數）→ 收據可綠。
- nightly **午夜前**完成 → marker 的 `completed_at` = 12-04 → 護欄**跳過**（避免用 12-05 那場蓋掉真正被計數的 12-04 那場）→
  收據就靠 12-04 23:00 那場 health-check 自己是綠的。而 23:00 那場現在**有可能真的是綠的**：RSS rc=0（19:00 那班量到）、
  `Missing Data Center 1830` rc=0、`ExDividend 1335` rc=0、12-04 的日線（1,963 列）與 5 分 K（13,853 列／282 檔）都已新鮮。
  剩下的不確定項只有 21:30 那場 nightly 自己的 rc 與 `AI-Telegram Daily Report 22-47` 的 rc。

### 9.16 一個 marker 檔決定了整條鏈：12-04 的 21:30 nightly 為什麼失敗，以及它的修補路徑（2026-12-04 23:00～23:30）

**失敗是真的發生了，先講事實**：`tw-invest-suite-daily-report`（動作＝runtime 的 `run_daily.ps1`，就是跑 nightly 的那支）
21:30:30 起跑，**22:27:08 失敗，rc=1**。`daily_status.json`：`state=failed`、`stage=complete`、`mode=full`、`updated=2026-12-04 22:27:08`。
`daily_run_20261204.log` 的失敗點（原文）：

```
[22:27:06] [Stage 1] market_screen (timeout 240s)...
[22:27:07]   [runner] ERROR: metadata-backfill success marker missing for 2026-12-04.
[22:27:07]   [runner] expected: ...\scripts\_debug\metadata_target_2026-12-04_OK.marker
[22:27:07]   [runner] refusing to run with stale metadata state. exit 1.
[22:27:07] [Stage 1] FAILED (exit 1)
[22:27:08]   reason: FATAL: required stage failed/missing
```

**前面每一個 stage 都成功**（這很重要，代表不是資料品質問題）：
`valuation` exit 0（`Provider results {'yfinance': 1959, 'fallback': 0, 'error': 15}`、`Actual verified cache coverage 1959/1974; missing=15`）、
`finmind_maint` exit 0（`UNIVERSE_VERIFY date=2026-12-04 tickers=1963 suspended=0 missing=0 coverage=100.00% added=0`、
`DB_VERIFY phase=canonical range=2026-12-04..2026-12-04 expected=1963 complete=1963 missing=0 dataset_missing=price:0,inst:0,margin:0,daytrade:0,shareholding:0`）、
`stock_features` exit 0。**唯一的失敗點是那個 marker 檔不存在。**

**為什麼 marker 不存在**（這跟 §9.15 是同一個競態的兩層）：
12-04 的日線 **19:00:28** 才落地，而 `tw-invest-suite-metadata-backfill` 的排程時段是 **06:10／18:10** → 18:10 那班跑在落地之前 →
它處理的是 12-03，**沒有產生 `metadata_target_2026-12-04_OK.marker`**（實測：repo 的 `scripts\_debug\` 裡最新只到
`metadata_target_2026-12-03_OK.marker`，建立於 2026-12-04 06:10:02）。21:30 的 nightly 進到 market_screen 時，
runner 的 F4 前置檢查要的就是 12-04 的 marker → 沒有 → `exit 1` → `run_daily.ps1` 判「required stage failed → stop before rendering」→ 整場失敗。

→ **排程的先後順序與資料的到達順序相反**：`metadata-backfill` 18:10、`market-screen` 18:20，**兩個都排在 19:00 的落地之前**。
每天都是這樣 → 每天的 marker 都不會是當日的 → **每天 21:30 的 nightly 都會在同一個點失敗**。

**12-03 那天為什麼成功**：因為我當晚手動補跑了 metadata-backfill（22:35:35）與 market-screen（22:37:37），nightly 23:31 才成功。
**同一個坑，12-03 是靠人工補跑繞過的** → 這是會天天重演的結構性缺陷，不是偶發。

**今晚的修補鏈（全部是「讓生產者真的跑」：沒有動任何閘門、沒有改任何 hashed 檔、沒有放寬任何判定）**：

1. 23:00 重跑 `tw-invest-suite-metadata-backfill` → **rc=0** → `metadata_target_2026-12-04_OK.marker` 產生。
2. 23:01 重跑 `tw-invest-suite-market-screen` → 把 task 級 rc 拉回 0（它也在 postflight 的 8 支守門名單裡，見 §9.15）。
3. 重跑 `tw-invest-suite-daily-report`（nightly）→ 這次 market_screen 的前置會過 → 認證 `data_date=2026-12-04`。
4. 認證一出現就立刻補跑 `tw-invest-suite-health-check` → rc=0 → 讓等待中的 publisher 讀到綠的 rc。
5. **22:50 那場 publish 本來就卡在等待迴圈**：`publish_ghpages_daily.ps1:95-120` 的 `while ($true)` + `Start-Sleep 15`，
   預算由 nightly 的時段與上限推得（log 原文：`nightly 12-03 23:31 + 240 limit + 15 margin -> 12-04 03:46`；publish 自己的 limit 是 PT5H）
   → **第 3 步的認證一出現，它就會接手發布 12-04**，不必等我另外觸發。00:45 護欄與 01:00 catch-up 當後備。

**結構性修法今晚不做（要另外決定）**：
① 把 `metadata-backfill` 與 `market-screen` 的時段挪到 19:00 落地之後（改排程；`Register-ScheduledTask` 的 S4U 原則被拒、只能用 Interactive，
代價是機器要有人登入排程才會跑）；② 讓 nightly 在 marker 缺失時**自己補跑 metadata-backfill**（屬行為改動，但它是「補上前置」而不是「放寬判定」）。
兩條都要先講清楚代價再動。

## §9.17 12-04 那一輪收成一張綠收據（21:30／23:18／22:50 三個失敗點 → 00:51 認證 → 01:03 兩站驗收綠）

**時間**：2026-12-05 00:00 → 01:05（+08:00，週六）
**nightly_id**：`8cc12e89597847f88c3a0a677627874d`
**結果**：**認證通過（exit 0）、發布收據 verified（postflight_exit=0）、兩站驗收 PROBLEMS none。**
**今晚沒有動任何 hashed 檔、沒有改任何閘門、沒有放寬任何判定、沒有 push main。**

### §9.17.1 今晚實際做的事（全部是「讓生產者真的跑」）

1. **23:00 補跑 `tw-invest-suite-metadata-backfill`** → rc=0 → `metadata_target_2026-12-04_OK.marker` 產生（`finished_at=2026-12-04T23:00:42`）。
2. **23:01 補跑 `tw-invest-suite-market-screen`** → 23:01:22→23:18:02（16.7 分）→ rc=0 → **建立 `run_id=145`（24 picks／24 active）**。
3. **23:46:46 重跑 `tw-invest-suite-daily-report`（nightly）** → 00:51:14 認證。
4. **認證一出就補跑 `tw-invest-suite-health-check`** → 00:51:51 rc=0（**晚於 marker 的 `completed_at=00:51:14` → 世代條件成立**）。
5. **00:52:52 觸發 `tw-invest-suite-publish`** → 01:03:09 收工 rc=0 → 收據 `status=verified`／`report_status=verified`／`postflight_exit=0` → Groove 同步 verified → Telegram chip 推送 sent。

### §9.17.2 三個失敗點與它們的實測根因

| 失敗點 | 症狀 | 實測根因 |
|---|---|---|
| 21:30 那場 nightly | `stage1_market_screen` **0.40 秒 exit 1** → 「required input preparation failed」 | 缺 `metadata_target_2026-12-04_OK.marker`（`market_screen_runner.py` 的 F4 前置檢查）。18:10 的 backfill 跑在資料落地之前，target 是 12-03。 |
| 23:18 那場 nightly | `stage1_stock_features` **dur=900.3s／to=900／exit=−1** → 無認證 | 與 23:30 的 `sync-legacy` 排程重疊，對**自己正在讀寫的輸入表**做 DELETE+INSERT。 |
| 22:50 那場 publisher | 23:30:14 退場 rc=1，**沒有新的 publish log** | `publish_ghpages_daily.ps1:125` 的 `pipeline_state.py verify` 對 12-03 的 marker 失敗 → **死在 push 之前**。`:95-102` 的等待迴圈只認「publisher 啟動的那一刻 nightly 已經在跑」；22:50:50 那時 21:30 那場 nightly 已結束 → 迴圈第一次判斷就 break。 |

### §9.17.3 這場 nightly 的 stage 帳（與 12-03 成功那場逐項對照）

| stage | 12-04（8cc12e89） | to | 12-03（b2afa87c） |
|---|---|---|---|
| stage1_valuation | 3.2 s | 3300 | 2.5 s |
| stage1_finmind_maint | 661.3 s | 1440 | 643.1 s |
| **stage1_stock_features** | **783.8 s（exit 0）** | **900** | 802.8 s |
| stage1_market_screen | **0.4 s（no-op，見 §9.17.6）** | 240 | 151.8 s |
| stage1_finalize_inputs | 57.5 s | 120 | 55.2 s |
| stage2_render | 1567.4 s | 3300 | 1650.7 s |
| stage3_patterns | 485.1 s | 1200 | 516.3 s |
| stage4_patterns_html | 0.2 s | 600 | 0.2 s |
| stage5_margin_scan | 42.4 s | 600 | 52.4 s |
| stage6_watchlist | 186.1 s | 1200 | 215.9 s |
| stage7_all_reports | 32.5 s | 1200 | 31.5 s |
| **合計** | **3819.9 s ＝ 63.7 分** | | 4122.3 s ＝ 68.7 分 |

**認證 marker**：`data_date=2026-12-04`、`execution_date=2026-12-04`、`status=ok`、`marker_version=D056-3`、`ohlcv_rows=1963`／`ohlcv_tickers=1963`、`artifacts=2060`、`source_hashes=77`、`completed_at=2026-12-05T00:51:14.347007`；`complete_8cc12e89….exit=0`。

### §9.17.4 收據（postflight `phase=after_publish`，ts `2026-12-05T01:00:12.772326`）

- **`overall_pass=True`**、`tasks.pass=True`、`checks.completion/market_screen/company_null/industry_count/publication` 全部 `pass=True`。
- 守門 7 支（publish 依規則排除）全部 `ran_on_target=True` 且 `rc=0`：
  `daily-report`(12-04 23:46:46)／`yfinance`(12-04 22:30:30)／`health-check`(**12-05 00:51:51**)／`sync-legacy`(12-04 23:30:30)／`company-refresh`(12-04 23:25:25)／`metadata-backfill`(12-04 23:00:00)／`market-screen`(12-04 23:01:01)。
- `publication_result.json`：`status=verified`、`report_status=verified`、**`postflight_exit=0`**、`nightly_id=8cc12e89…`、`data_date=2026-12-04`、`run_id=145`、
  `published_commit=d0bef24122d1683901b6f0549b48f5196169a921`、`status_commit=3793ce4af51c677f11ff5fe96ae81fa5b2d9361a`、`analytical_verified=true`、
  `verified_at=2026-12-05T01:00:09.647212`、`reports_verified_at=2026-12-05T01:02:38.020183`。
- `groove_publication_result.json`：`status=verified`、`copied_paths=2063`、`nightly_id=8cc12e89…`。
- `chip_telegram_result.json`：`status=sent`、`message_id=4909`、`message_sha256=ab8bb0a8…`。
- 01:00 的 hourly catch-up 實測回 `{"status": "ALREADY_CERTIFIED", "nightly_id": "8cc12e89…"}` → **沒有重跑 nightly、沒有覆蓋這一版認證**。

### §9.17.5 兩站驗收（`_accept_published_page.py`，exit 0、PROBLEMS none）

- 本機發布檔 `public/ai-ledger.html`：**122,055 bytes、sha256 `e1d84677ecd4172c`**；payload `date=2026-12-04`、`nightly_id=8cc12e89…`。
- `https://walterLiu168.github.io/tw-invest-suite/ai-ledger.html` → HTTP 200、122,055 bytes、**sha `e1d84677ecd4172c`**、`content_match=True`。
- `https://groovelab.dev/ai-ledger.html` → HTTP 200、122,422 bytes（Cloudflare 注入 367 bytes）、扣掉 beacon 後 **sha `e1d84677ecd4172c`**、`content_match=True`。
- → **兩站位元組逐位相同，且與本機發布檔相同。**
- 最終判定 16 行、揭露表 23 列、`assert_no_broken_numbers` 19 個樣式、`check_page_numbers` 347 個欄位，**皆無破版**；認證 marker 與頁面是同一夜（`8cc12e895978`）。
- **驗收印的 chain state 是 `UNKNOWN` 的原因**：`chain_state()` 會去跑 `daily_certification_catchup.py --check-only`，而我那次執行沒帶 `TW_DB_PASSWORD` → 該子行程連線失敗、stdout 為空 → 回 `UNKNOWN`。帶上正確 env 重跑得到 **`ALREADY_CERTIFIED`**（= CERTIFIED）。**`UNKNOWN` 只讓「是否在重建中」這個標籤取不到，並沒有讓任何檢查被放寬**（`rebuilding=False` → 收據、頁面、兩站比對全部照常執行並通過）。

### §9.17.6 誠實說明：這一版的 24 檔篩選**不是** nightly 自己算出來的

- `stage1_market_screen` 這個 stage **只跑了 0.4 秒**，日誌原文：
  `[runner] 2026-12-05 is weekend. skip (NOT full TWSE holiday calendar — known limitation)`。
- 原因：`run_daily.ps1:347` 的 `$catchUpTarget = $run.execution_date -ne (Get-Date -Format 'yyyy-MM-dd')` **是在「組 stage 清單時」算的**（23:46:22，那時還是星期五 → 相等 → **沒有加 `--force`**）；
  而 stage 實際在 **00:10:34** 才執行 → runner 的 `date.today()` 已是 **星期六** → `market_screen_runner.py:510` 的週末守衛 → `return 0`。
- → **它回傳 exit 0，所以 `run_daily.ps1:400-403` 的「必要輸入失敗就停」不會觸發 → 整條鏈照樣往下走並認證。**
- **這一版的篩選結果實際來自 23:01:22→23:18:02 那場獨立的 market-screen 排程**（`run_id=145`、`run_at=2026-12-04 23:18:02`）；`finalize_inputs` 輸出裡的 `run_id=145` 是**讀到同一列**，不是它自己產生的。
- **回報裡不可寫成「nightly 重新篩選」。**
- 這個守衛有一個更精確的修法（只加一個 token、零回歸）：`market_screen_runner.py:510` 改成
  `if not args.force and not args.refresh_existing and not is_trading_day(today):`
  → 獨立的 market-screen 排程（不帶 `--refresh-existing`）**行為完全不變**；nightly 的 stage（帶 `--refresh-existing`）**不再 no-op、真的算**，而且 `:553` 的 metadata marker 檢查**完全不必繞過**。

### §9.17.7 這一輪新量出來、但**還沒有修**的五件事

1. **900 秒上限的真實餘裕**：`stock_features` 乾淨實測 **752.58–815.82 s**（今晚 783.8 s 是第三次獨立確認）。900 s 對乾淨值的餘裕只有 **10.3%～19.6%**；而已觀測的**競爭值 985 s** 與 11-26／11-27 兩次被砍（903.65／904.37 s）都在 900 s 以上。
   → **cap 1800 s 的理由不是「寬鬆一點」，是「上限必須大於已觀測最大值 1.6 倍以上」（985/1800＝54.7%）。今晚通過不能當成「900 s 夠用」的證據。**
2. **cap 1800 不是一行改動**：`run_daily.ps1` 的 stage 總預算現值 **14100 s ＝ 235.00 分**，而 `:390` 的護欄是 `if ($stageBudgetSec -gt 235*60) { throw }` → **餘裕 0 秒**。把 `:341` 的 `To=15*60` 改成 `30*60` → 總額 15000 s → **nightly 會在啟動時就 throw**（比現在更硬）；而且 `tw-invest-suite-daily-report` 的 `ExecutionTimeLimit=PT4H`（14400 s）也撐不住 15000 s → **必須同時抬 `:390` 的門檻與排程的 4 小時上限，而後者只能用提權重建 S4U**。
   （四種模式的預算都算過：full 14100／`-SkipFinmind` 11820／週末 8520／`-Mode render` 10620 → **抬門檻不會讓其他模式變 throw**。）
3. **market_screen stage 跨午夜靜默 no-op**（§9.17.6）→ 第一批要加 `:510` 的 token；**且 (ii)（落地後自己補 marker）是跨午夜路徑的先決條件**（沒有 force 就必須有 marker）。
4. **C'（守門改讀產物）必須做，而且要寫對形狀**：`postflight_daily.py:186` 的週末豁免用的是 **`operational_date`（資料日 12-04，週五）** → **週六凌晨跑的 postflight，market-screen／metadata-backfill 並不豁免** → 它們的 rc 仍然決定紅綠。
   → 今晚它們的 rc=0 **是靠 23:00／23:01 那兩次人工觸發撐住的** → **沒有那兩次人工觸發，今晚的收據會是紅的**（即使篩選內容完全正確）。
   → C' 的三條件（**不依賴任何一支排程的最後一次 rc**）：① 該 data_date 的列存在；② picks 24/24/24 active；③ **`run_at` ≥ metadata marker 的 `finished_at`**（`market_screen_runs` 有 `run_at` 欄位；今晚 23:18:02 ≥ 23:00:42 ✓）。③ 是**防禦性冗余**：正常情況由 `:553` 保證「沒有 marker 就寫不出這一列」，價值在守衛／force 被改動後那個不變式不再自動成立時仍守住資料完整性。
5. **publisher 帶「自己那一場」的 health-check**（(iii)）：今晚是「認證 → 護欄觸發 health-check → publisher」三段接力才走通的；缺任何一段，今晚就收不到綠收據。

### §9.17.8 dashboard 剩下兩條 🟡 的來源（都不是 production 壞掉）

- **「51 個股資料不完整，頁面已標示；fresh=1923 ／ rendered=1974」** → 來自 marker 的 `render_data_issues`，屬既有現象（12-03 是 48／1925／1973），頁面已逐檔標示。
- **「tw-invest-suite-postflight: rc=1」** → 那是**排程**那支 `tw-invest-suite-postflight` 在 **00:05:05** 的執行結果，而 nightly 那時還在跑（00:51:14 才認證）→ 它結構上落在 nightly 的窗口內 → 必然紅。
  → **這支排程不是 8 支守門之一**，不影響收據；但它的 rc 會以 🟡 的形式留在 dashboard 上（`build_dashboard.py:91` 的非 daily-report／market-screen 故障降級成 WARNING）→ **列入另立項：把它的時段挪到 nightly 收工之後（例如 01:30），或讓它在 nightly 在跑時跳過。**
- 順帶：**12-03 那份 dashboard 是 🔴 CRITICAL、12-04 這份是 🟡 WARNING** → 這一輪在 dashboard 這個面向是**變好**的。

### §9.17.9 還沒修、且要 Walter 明講的（今晚一律沒動）

**第一批（動 hashed 檔，需要明講 ＋ 一個認證窗口）**
① (i) 等當日資料落地　② (ii) 落地後自己補 marker　③ C'（postflight 改讀產物，含 `run_at ≥ marker.finished_at`）　④ (iii) publisher 帶自己那一場的 health-check　⑤ `market_screen_runner.py:510` 加 `--refresh-existing` token　⑥ stock_features／sync_legacy 收成唯一負責者

**必須與第二批同案交付（否則做不了）**
⑦ cap 900→1800：需要 `run_daily.ps1:341` ＋ `:388-390` ＋ `tw-invest-suite-daily-report` 的 `ExecutionTimeLimit`（PT4H→PT4H15M）→ **第三項只有提權重建 S4U 能做** → 沒有提權就做不了 cap 這項

**第二批（需提權重建 S4U）**
⑧ `market-screen`／`metadata-backfill`／`yfinance` 的觸發時刻（挪到落地之後）　⑨ `market-screen` 的 `PT30M`（獨立排程實測 16.7 分鐘／1002 s）

**另立項（不擋發布）**
⑩ `tw-invest-suite-postflight` 的 00:05 時段　⑪ Python310 裝 `cryptography`　⑫ AI-Telegram 常駐 owner 的環境不隨輪替更新　⑬ 睡眠喚醒證明（需 elevated arm ＋ Walter 一句話）

## §9.18 12-04 的最終收據（含更正）＋ 護欄第二場 publisher 的觸發機制 ＋ AI-Telegram 側停擺（2026-12-05 01:00～01:40 落筆）

### §9.18.1 12-04 的最終收據（**更正我先前回報裡的 `published_commit`**）

**先更正一件事**：我先前回報的 `published_commit` 是 **第一場** 的 `d0bef241…`；**收據檔在 01:09:31 已被第二場覆寫**成 `50092f546e6d10bcaa974de04610d43da344d52a`／`status_commit=1fb23ab37407a27cbdaa7f1b4b8d0146d7c87659`。**但「兩次 push 的內容是同一份」這句是錯的**（2026-12-05 01:30 更正，見 §9.19）：實測 `git diff --stat d0bef241 50092f546`＝**3 檔／2093 insertions／26 deletions** → 第一場的 commit 1 推的是**上一輪的 dashboard**（`data_date=2026-12-03`、`Nightly: UNVERIFIED`）＋**只有 84 行的 `daily_summary_2026-12-04.md`**；第二場的 commit 1 推的是已重新產生過的正確內容（daily_summary **2153 行**、dashboard 對應 `8cc12e89…`／`data_date=2026-12-04`）。**被推翻的只有「內容同一份」這個描述，不是驗收結果**：我的兩站驗收跑在**第二場之後**（＝線上最終狀態）→ 兩站與本機仍**逐位相同**（sha16 `e1d84677ecd4172c`、PROBLEMS none、chain state=CERTIFIED）。

| 項目 | 最終值（實測現讀） |
|---|---|
| marker | `last_completed.json` → nightly_id `8cc12e89597847f88c3a0a677627874d`／data_date 2026-12-04／status=ok／marker_version=D056-3／completed_at **2026-12-05T00:51:14.347007**／artifacts=2060／source_hashes=77／ohlcv_rows=1963／ohlcv_tickers=1963 |
| 認證 | `complete_8cc12e89….exit` ＝ **0** |
| 收據 | `publication_result.json`（mtime 01:09:31）＝ status=**verified**／report_status=**verified**／postflight_exit=**0**／analytical_verified=true／run_id=145／**published_commit=`50092f546…`**／**status_commit=`1fb23ab37…`**／verified_at 01:07:36／reports_verified_at 01:09:31 |
| postflight | `postflight_latest.json`（01:07:49）＝ **overall_pass=True**、6 項 check 全 pass、**7 支守門全 ran_on_target 且 rc=0**、failing gates none |
| Groove 同步 | `groove_publication_result.json`（01:09:49）＝ status=**verified**／copied_paths=**2063** |
| Telegram 籌碼摘要 | `chip_telegram_result.json`（01:09:51）＝ status=**sent**／message_id=**4909**／message_sha256 `ab8bb0a8…` |
| 兩站驗收 | 本機發布檔 **122,055 bytes／sha16 `e1d84677ecd4172c`**；專案頁 HTTP 200／122,055／同 sha；groovelab.dev HTTP 200／122,422（Cloudflare 注入 367 bytes，扣掉後 122,055）／同 sha → **兩站與本機三者位元組逐位相同**、驗收 exit=0、**PROBLEMS none** |
| chain state | **CERTIFIED**（帶登錄檔 env 實測） |

**注意**：以上 `publication_result.json` 與 `postflight_latest.json` 都是「最後一次寫入」的**暫態檔**（D101 (6)）→ 任何引用都必須連同 `nightly_id` 與時間戳一起讀。

### §9.18.2 護欄為什麼會在 publisher 執行中再起第二場（我補上的觸發機制）

- `certification_catchup_guard.ps1:89-90` 的 `$markerReady` **只認 marker**，不認收據 → 認證一完成恆為 true。
- 同一支護欄 `:81-95` 的 `$matchingRelease`／`$publishedRelease` **都要求收據 `status=verified`**；而 `publish_ghpages.py:127-128` 在**發布一開始**就把收據寫成 `status="publishing"`（無 `report_status`）→ **publisher 執行中＝收據寫「還沒發布」**。
- → 01:00:03 第一場 publisher（00:52:57 啟動）還在跑 → 護欄讀到中間態 → `$markerReady=True` ＋ `$publishedRelease=False` → **它以為要發布 → 自己開了第二場**。
- → 護欄**沒有**「publisher 正在跑」的判斷、**沒有**互斥鎖。修法：**(a) publisher 加互斥鎖；(b) 護欄在 PUBLISH_ONLY 前先查是否已有 publisher 在跑，並把收據中間態判成「進行中」**（兩者都要 Walter 明講＋認證窗口，因為是 hashed 檔）。

### §9.18.3 新發現：AI-Telegram 側的生產者自 12-03 起就停了，而它會讓護欄**每小時再發布一次**

- 護欄的 `Test-Delivery`＝`daily_chain_audit.ai_snapshot` 的 findings 必須為空 → **現況兩個 findings**：`dated Telegram reports=0 (<4)`、`chips summary 缺少或空白`。
- **與密碼無關**：我用護欄原樣的一行式在 ambient（44 字元舊值）／登錄檔（28 字元有效）／完全無 env 三種環境各跑一次 → **findings 完全相同**；`ai_snapshot` 根本不碰資料庫。→ **推翻我先前「catchup 子行程沒帶 env」那個猜法在本處的適用性。**
- `D:\CODEX\AI-Telegram\docs` 裡日期化報告與 chips_summary 的**最新一筆都是 2026-12-02**；12-03、12-04 都沒有。
- 停擺的三段原因（全部實測）：
  1. `scheduler.lock` 仍被 Session 0 僵屍行程 **PID 2976**（2026-10-09 13:52:21 起的 python.exe）握著 → **我連讀都 PermissionError**；`run_pipeline_scheduled.py:1899` 的 `--once` 也要這把鎖 → **手動補跑跑不了**。
  2. `AI-Telegram Scheduled Pipeline` state=**Running**／rc=**0x800710E0**（service marked for deletion）→ 它從沒跑起來。
  3. `automation/daily_report_scheduled.cmd` 看到 owner 是 Running → 印 `DAILY_REPORT_DELEGATED` → **exit 0 但什麼都不產**（日誌實測：11-27、11-30、12-01、12-02、12-03、12-04 每一晚都是 DELEGATED）。
- **今晚的直接後果（預測，用護欄自己的分支條件唯讀重算）**：`expected_catchup_date()`=2026-12-04、marker 通過、maintenance 通過、收據 verified → `matchingRelease/publishedRelease/markerReady` 全 True → **必然走 PUBLISH_ONLY** → **從 02:00 起每小時再發布一次（每次兩次 gh-pages push，並 `exit 10`）**。
  → **更正（同日 01:30，見 §9.19）**：「內容相同 → 是雜訊不是毀損」這句講得太粗。要分兩種：**(i) 同一輪的每小時重發布** → commit 1 推的是磁碟上已被上一輪 `build_dashboard` 重新產生過的內容 → **內容中性**（只有 manifest 的 `generated_at` 變）→ 是雜訊；**(ii) 認證後的第一場**（今晚 00:52:52 那場）→ 磁碟上的 dashboard 還是上一輪的、daily_summary 才剛寫到 84 行 → **它的 commit 1 推出去的是過渡態**（線上站著 12-03 的 dashboard，約 2 分鐘）→ **這是可見的過渡態，不是雜訊**。

### §9.18.4 提權一次可以解掉三件事（這是今晚最划算的一個請求）

| 要解的事 | 需要什麼 |
|---|---|
| ① AI-Telegram 的生產者復原（殺 PID 2976 釋放鎖 → 清卡住的 owner → 補跑 12-04 的日期化報告並真的送到 Telegram → 護欄的交付證據變真 → **每小時重發布自然停止**） | **一次提權**（殺行程 ＋ 重建 S4U task） |
| ② cap 900→1800（`run_daily.ps1:341` ＋ `:388-390` ＋ daily-report 的 `ExecutionTimeLimit` PT4H→PT4H15M） | **同一次提權重建 S4U** |
| ③ 睡眠喚醒證明（elevated arm ＋ wake 排程） | **同一次提權** |

→ 順帶修正一個我先前講得太重的判斷：**`telegram_sender.py` 只用 `urllib`（無 telethon／無 cryptography）** → 補跑 12-04 的 AI 報告**不需要**先裝 `cryptography`（那份阻礙屬另一條路，維持另立項即可）。

### §9.18.5 未驗／不宣稱

- 02:00 那場是**預測**（落筆時 01:35）→ 02:13 由唯讀觀察哨兵實測補證。
- 我**沒有**殺 PID 2976、**沒有**停／重建 owner task、**沒有**改任何 hashed 檔、**沒有**手動生成任何 AI-Telegram 產物（**不偽造交付證據**）。
- 我也**沒有**動 `AI-Telegram Scheduled Pipeline`（先前量測結論是「建議不重啟 owner、另立項」，今晚維持）。

## §9.19 我推翻自己一處 ＋ 量化「每小時重發布」自 2026-10-12 起 ＋ 修法優先序定案（2026-12-05 01:20～01:35 落筆）

### §9.19.1 **更正**：我說「兩次 push 的內容是同一份」是錯的（我推翻自己）

- **實測**：`git diff --stat d0bef241 50092f546` → **3 檔／2093 insertions／26 deletions**（`daily_summary_2026-12-04.md` ＋2091、`dashboard.md` 26 行、manifest 2 行）。
- **第一場 commit 1 `d0bef241`（00:58:29）** 推的是**磁碟當下內容** → dashboard 還是**上一輪**的（`data_date=2026-12-03`、`Nightly: UNVERIFIED`、`Published commit: 369327159…`），`daily_summary_2026-12-04.md` **只寫到 84 行**。
- **第二場 commit 1 `50092f546`（01:05:53）** 推的是**已重新產生過**的內容（daily_summary **2153 行**、dashboard `Generated: 01:00:31`／`Nightly: 8cc12e89…`／`data_date=2026-12-04`）。
- **我錯在**：把「兩場的最終狀態都是同一份認證內容」講成「兩次 push 推的內容相同」。
- **沒有被推翻的**：**12-04 的線上內容與本機發布檔逐位相同、兩站驗收綠**（驗收跑在第二場之後＝最終狀態；sha16 `e1d84677ecd4172c`、PROBLEMS none、CERTIFIED）。
- §9.17 記的 `published_commit=d0bef241…` 是 **01:02:38 當下**收據的值（第一場）→ 收據檔的**最終值**是第二場的 `50092f546…`／`1fb23ab37…`（§9.18.1）。

### §9.19.2 **量化：這不是今晚才有的現象**（我獨立重算，與協調者 D120 一致）

| 項目 | 實測 |
|---|---|
| 護欄日誌 `PUBLISH_ONLY` | **224 筆**，最早 **2026-10-12 23:00:02** |
| 護欄日誌 `Delivery evidence incomplete` | **142 筆**，最早 2026-10-20 09:00:05 |
| 12-04 當天的重發布 | **17 次**（10:00～17:00 每小時一組完整循環，**全部是 `data_date=2026-12-03`**／nightly_id `b2afa87c…`） |
| `origin/gh-pages` 總 commit | **590** |
| 近 3 天（`--since=2026-12-02`） | **44 個 commit** |

→ **所以「每小時重發布」自 10-12 起就一直在跑**；今晚只是同一個行為換成 `data_date=2026-12-04`。**根因是交付證據長期缺失，不是今晚的新現象。**

### §9.19.3 **回答「為什麼 12-04 22:09～00:51 沒重發布」**（協調者列為未驗）

- 護欄第一段是 owner 檢查 → owner 還活著就 `NIGHTLY_ALREADY_RUNNING` → exit 0。
- **22:00:01** → `NIGHTLY_ALREADY_RUNNING`（21:30 那場 nightly 在跑）。
- **23:00:02** → `delegating to daily_certification_catchup.py` → **那時 12-04 的 marker 還不存在**（認證 00:51:14 才產生）→ `$markerReady=False` → 走 delegation 分支。
- **00:00:02** → `NIGHTLY_ALREADY_RUNNING`（23:46 那場補跑 nightly 在跑）。
- **01:00:03** → marker 出來了 → PUBLISH_ONLY。
- → **前提是「markerReady（認證已出）且 Test-Delivery=false」** → **認證之前不會重發布**。

### §9.19.4 publisher 是**兩段式 commit** → 那 2 分鐘的過渡態窗口（協調者從程式碼釘死，我複驗）

```
publish_ghpages.py:136  commit_if_changed(root, f"Daily release {data_date} run {nightly_id}")   # commit 1：推「當下磁碟內容」
publish_ghpages.py:153-154  build_dashboard.main()                                              # 重新產生 dashboard
publish_ghpages.py:162  commit_if_changed(root, f"Verified daily status {data_date}")          # commit 2：推「重新產生後的內容」
```

→ **單場 publisher 的線上最終狀態本來就是正確的** → **第二場不是補救，是重複** → **(b) 單獨做就夠，線上正確性不受影響**。
→ **固有性質要寫進 spec**：每輪 commit 1 到 commit 2 之間**約 2 分鐘，線上站著的是上一輪的 dashboard**（今晚那 2 分鐘站的是 12-03 的）→ 要收緊的話該做的是「讓 commit 1 就帶上重新產生過的內容」，不是加更多場次。

### §9.19.5 修法優先序（定案）

- **(c) 是唯一能真正停掉「每小時重發布」的那一條**：交付證據一旦真的產出 → `Test-Delivery` 回 true → 護欄自然不再重發布。
- **(a)＋(b) 必須一起做**，但它們是「防止更壞的情形」（兩場 publisher 並行），不是「停掉重發布」。
- **(b) 單獨做就夠** → **不需要新增 (b-2)**。

### §9.19.6 **一次提權、四件事**（提議 Walter 的版本）

**甲（一次提權）**：① 殺 PID 2976 釋放 `scheduler.lock` → ② 停掉卡住的 `AI-Telegram Scheduled Pipeline` owner（S4U 要重建 → 也要提權）→ ③ `tw-invest-suite-daily-report` 的 `ExecutionTimeLimit` PT4H→PT4H15M（cap 1800 的三處耦合之一）→ ④ 其餘 S4U 排程（market-screen／metadata-backfill／yfinance 的觸發時刻、market-screen 的 PT30M）。
**乙（認證窗口、動 hashed 檔）**：`:510` 的 token、(i)→(ii)、C'、publisher 閉環、收掉 stock_features／sync_legacy 重複、`run_daily.ps1:341` ＋ `:388-390`。
**丙（不需提權，只需明講＋窗口）**：1900 門檻（可選，延遲非逾時）、postflight 的 00:05 時段。
**丁**：v2 歷史改寫 force-push（等 Walter 對特定 SHA 放行）。
**戊**：3 個 Telegram bot token 輪替（等 Walter 在 AI 帳端拿到新 token；改 `shared_config.json` 前 RSS／新聞排程會失敗 → 必須排在能接受中斷的時段）。

### §9.19.7 未驗／不宣稱

- 「44 個 commit ＝ 22 輪重發布」的**輪數對應**我沒有逐一核對（只核到 44 這個數）。
- `build_dashboard.main()` 在 publisher 之外的呼叫者（誰在 00:05:12 產生過 dashboard）→ 未追。
- 02:00 那場是**預測**（落筆時 01:35）→ 02:13 由唯讀觀察哨兵實測補證。

### §9.19.8 **02:00 那場：預測被實測證實**（2026-12-05 02:13 唯讀哨兵）

- 護欄日誌：`02:00:05 Delivery evidence incomplete` → `02:00:06 PUBLISH_ONLY data_date=2026-12-04` → `02:10:02 publish finished exit=0` → `02:10:05 … evidence remains incomplete` → **exit 10**。
- **兩種觸發路徑都被實測到**：① 收據是中間態（01:00 那次）→ `:96 if ($matchingRelease)` 被跳過 → 直接 PUBLISH_ONLY；② 收據已 verified 但 `Test-Delivery` 為 false（02:00 這次）→ 先印一行再 PUBLISH_ONLY。
- 收據（02:09:35）：status=verified／report_status=verified／postflight_exit=0／**published_commit=`730a53ba…`**／**status_commit=`7fdd1b27d…`**；postflight 02:07:52 overall_pass=True；Groove verified；**Telegram `already_sent=True`／message_id=4909 → 沒有重複送**。
- `origin/gh-pages`：HEAD → `7fdd1b27d`（02:08）／`730a53ba1`（02:05），**總 commit 590 → 592**；排程 `certification-catchup` rc=**10**、next=**03:00:00**。
- **線上重驗仍綠**：本機 122,055／sha16 `e1d84677ecd4172c`；專案頁 122,055／同 sha；groovelab.dev 122,422 → 扣掉 367 bytes 注入 → 122,055／同 sha → **兩站與本機逐位相同**；兩站 manifest 同一份（2060 artifacts／generated_at 02:00:41.116379）。
- → **一輪的實際增量＝10 分鐘 ＋ 2 個 commit ＋ exit 10**；**沒有壞掉東西**，是雜訊與工時，但會持續累積到 (c) 讓交付證據變真、或 Walter 明講改閘門為止。
- 未驗：03:00 那輪沒掛哨兵；「每輪 2 個 commit 是否完全中性」我只驗了 `ai-ledger.html` 與 manifest，沒有逐一 diff 全樹。

### §9.19.9 **每小時那一輪到底改了什麼**（逐行 diff，關掉上一節的未驗項）

- `git diff 1fb23ab37 7fdd1b27d`（02:00 那一輪 vs 01:07 狀態，**整棵樹**）→ **3 files changed, 7 insertions(+), 7 deletions(-)**：
  - `data/publish_manifest_2026-12-04.json`：**1 行**（`generated_at` 01:00:42 → 02:00:41）。
  - `data/dashboard.md`：**3 行**（`**Generated**`／`**Verified at**`／`**Published commit**`）。
  - `data/daily_summary_2026-12-04.md`：**2 行**（`**Generated at**` 與 `_Generated by daily_summary.py (D054) on …_` 的時間戳）。
- → **沒有任何數字、表格、判斷被改**；`ai-ledger.html` 與 2060 artifacts 位元組未變 → **每小時重發布在資料面是中性的**。
- → **但 spec 要寫死**：那些自指行（`Published commit`／`Verified at**／`generated_at`）**每輪必然不同** → **不能拿「檔案 hash 是否相同」當「有沒有重發布」的判據**。
- **兩條觸發路徑都被實測到**：① 收據是中間態（01:00）→ `:96 if ($matchingRelease)` 被跳過 → 直接 PUBLISH_ONLY；② 收據已 verified 但 `Test-Delivery` 為 false（02:00）→ 先印一行再 PUBLISH_ONLY。→ **(b) 的判斷必須放在 PUBLISH_ONLY 之前，而且要看「有沒有 publisher 在跑」，不能看收據說什麼。**
- **Telegram 沒有被洗版**：chip 帳本冪等有效（`already_sent=True`／message_id=4909 與 01:02 同一則），並誠實記錄是沿用前一次 → **這條缺陷的代價是 git／CPU／工時，不是騷擾 Telegram。**
- 未驗：03:00 起的後續輪次沒再掛哨兵；`AI-Telegram Scheduled Pipeline` 明天 17:45 那場會不會自己活過來 → 未量。

### §9.19.10 **我第二次推翻自己（兩處）** ＋ 那 5 個檔的產生者 ＋ 認證雜湊集合的實測

**一、「(c) 補跑不會洗版」是錯的。**
- 兩個生產者、兩種不同的 Telegram 訊息：**tw-invest-suite 的 `src/chip_push.py`**（讀 `public/data/chips.json` → 12-04 那則 message_id=**4909** 已在 01:02 送出 → 補跑**不會**重送，`already_sent=True` 已實測）；**AI-Telegram pipeline 自己的交付**（`daily_report_<date>_0{1..4}_*.md` ＋ `chips_summary_<date>.md` → 再由 `telegram_sender.py` 各送一則）。
- AI 側交付帳（`output/pipeline_state/telegram_delivery_state.json`，293 個 key）：`chips-summary:2026-12-01`→**4773**（台北 22:30:26）／`chips-summary:2026-12-02`→**4848**（22:31:58）／`daily-report:2026-12-01:0{1..4}`→**4784–4787**（22:52:04–08）／`daily-report:2026-12-02:0{1..4}`→**4859–4862**（22:52:11–14）→ **2026-12-03 與 2026-12-04 這兩組 key 完全不存在** → 那兩天的 AI 報告與籌碼摘要**從來沒被送過**。
- 對照組：`pattern_scan:pattern_scan_20261204` **存在** → 12-04 那晚只有獨立的 `AI-Telegram Pattern Scan 18-30`（rc=0）跑到了。
- → **(c) 的補跑會送出 5 則新的 Telegram 訊息**（新的 message_id）。**時機是你的選擇**：現在做＝凌晨收到 5 則；早上做＝早上收到 5 則。

**二、「(b) 是 hashed 檔 → 要認證窗口」是錯的。**
- 實測 `pipeline_state.source_hashes()` ＝ **77** 個 key（＝ marker 的 `source_hashes=77`）→ **`scripts/certification_catchup_guard.ps1` 與 `scripts/daily_chain_audit.py` 都不在集合內**；`publish_ghpages_daily.ps1`／`publish_ghpages.py`／`publish_verified_sites.ps1`／`postflight_daily.py`／`market_screen_runner.py`／`run_daily.ps1`／`build_dashboard.py`／`daily_certification_catchup.py`／**`src/chip_push.py`** 都在。
- → **(b) 不會改動 `source_hashes` → 不需要認證窗口 → 明講之後即可交付**（但仍是契約改動，仍需你的明講）。**(a) 在 hashed 檔 → 要明講 ＋ 窗口 ＋ runtime≡repo 同步。**
- **★ 操作事實**：排程執行的是 **repo 那一份** guard；但護欄 `Set-Location $runtime` → `import daily_chain_audit` 與 `pipeline_state.py` 走 **runtime 那一份** → **改 (b) 要改 repo；改閘門證據邏輯要改 runtime 並同步 repo。這兩個檔沒有雜湊檢查 → 兩邊不同步沒有人會發現**（現在恰好相同：sha16 `6f8d30beec4eeac8`／14,424 bytes）。

**三、那 5 個檔的產生者（關掉一個未驗項）**
- `run_pipeline_scheduled.py` 的 **`telegram_evening_brief`** stage：四份報告由 `report_part_paths()`（`:1095-1102`）＋ parts writer（`:1341-1364`）產生；籌碼摘要由 `build_chips_summary()`（`:1471-1565`，**直接查 `daily_data2_full`**）產生；交付走 `telegram_sender.py`，冪等鍵 `daily-report:<day>:<file>` 與 `chips-summary:<day>`（交付帳的 key 名本身就是這條鏈的證據）。
- 呼叫路徑：`automation/daily_report_scheduled.cmd` → `run_pipeline_scheduled.py --once telegram_evening_brief --date <date> --with-requires --no-notify`。

**四、護欄 `:131` 的結構（已確認）**：PUBLISH_ONLY 在 `:131 if ($markerReady)` 內側、`:136` 之前；`:96` 只管「印不印 `Delivery evidence incomplete`」→ **(b) 的判斷必須放 `:131` 內側，且看「有沒有 publisher 在跑」**。

**未驗**：我**沒有**跑任何 AI-Telegram 補跑 → 不知道 12-04 補跑會不會成功；**「會送出 5 則」是從冪等鍵與交付帳推導，不是實測**。`AI-Telegram Scheduled Pipeline` 明天 17:45 那場會不會自己活過來 → 未量。

### §9.19.11 **我第三次推翻自己：根因是「缺套件」不是「那把鎖」**（2026-12-05 02:40）

- **AI 側每日 stage 狀態**（`pipeline_status_summary_<date>.json`）：11-23～12-02 都是 `ok 17 / failed 1 / blocked 1`、`finmind_download` **ok**；**12-03 與 12-04 變成 `ok 2 / failed 1 / blocked 16`、`finmind_download` failed @18:00** → 錯誤訊息是 **「'cryptography' package is required for sha256_password or caching_sha2_password auth methods」**。
- → `margin_download`→`ranking_refresh`→`daily_review`→… **16 個 stage 被連鎖擋住** → `telegram_chips_summary`（22:20）／`tomorrow_report`（22:47）／`telegram_evening_brief`（22:52）全沒跑 → **那 5 個檔從沒產生** → 護欄 `Test-Delivery` 恆為 false → 每小時重發布。
- **密碼與資料都沒問題（實測）**：清掉進程 env 的失效值、改由登錄檔取（28 字元）→ **Python314（自帶 `cryptography`）登入成功**（MySQL 8.0.43，`root@localhost/tw_elec`），`daily_data2_full` 2026-12-04 有 **1963 列**（＝認證過的 1963）。→ **唯一障礙＝Python310 缺 `cryptography`。**
- **那把鎖的真實角色**：鎖檔寫的是 `str(time.time())`（18 bytes）→ 最後一次成功取得鎖是 **2026-10-09 13:52:22**；owner 的 `.cmd` 心跳 **02:19:42 是新的** → 迴圈活著但每輪 python 拿不到鎖就死 → **「心跳活著」不等於管線有做事**；而每日 stage 狀態仍被寫出來 → **PID 2976 很可能是活著的 owner 實例，不是僵屍**（推論）。
- **(c) 因此變便宜（我先前的版本作廢）**：**不需要**重建 S4U task、**不必**補跑 12-04 的 5 個檔（管線恢復後下一個交易日的 nightly 會自然產出 → 護欄 target 換日 → 證據自然變真 → 每小時重發布停止）；**仍需提權殺 2976 釋放鎖** ＋ **需要你批准裝 `cryptography`**（免提權；替代方案是 AI 側改用 Python314，未實跑）。
- 未驗：2976 的身分是推論；換解譯器未實跑；`context()` 的 `python` 欄位指向未確認。

### §9.19.12 **兩個未驗項關掉 ＋ (c) 的最終執行順序**

- **Python 3.14 上 self-check 通過**：`C:\Python314\python.exe run_pipeline_scheduled.py --self-check` → **「run_pipeline_scheduled self-check OK」exit=0**（但 self-check 不跑 stage、不碰 DB → 3.14 的完整相容性未證）。
- **dry-run 探針**：`--once telegram_evening_brief --date 2026-12-04 --dry-run` → **`RuntimeError: telegram_evening_brief blocked; missing prerequisites: ['tomorrow_report']`** → 同時證明 ① 12-04 鏈卡在 `tomorrow_report` ② **dry-run 在任何寫入前就 raise → 不會製造那 5 個檔 → 不會造假綠** ③ `--once` 路徑在 3.14 可跑。
- **`C:\1` 是什麼**：`resolve_python()`（`:38-54`）候選序 ①`AI_TELEGRAM_PY`（三個 scope 全未設定）→ ②yaml `python:`＝`C:/1/.venv/Scripts/python.exe`（**`C:\1` 不存在**；`subst` 無掛載，A:/G:/H:/I: 是 0/0 空掛載點）→ ③**Python310（缺 cryptography）**→ ④系統 `C:\Python314\python.exe`（**有 cryptography ✅**）；每個候選 `path.exists()` 才採用 → **靜默 fallback**。
- **★ `config/` 整個被 `.gitignore:2` 忽略** → 該 yaml **不在 git 內** → ① 變更時點無法從 git 追（只能問當事人）② **改它不需要 review／commit／PR** → **選項 甲／丙都只是改一行本地設定**。
- **(c) 順序定案**：**先**讓 `resolve_python` 選到有 cryptography 的解譯器（甲：改 yaml 那一行或設 User scope `AI_TELEGRAM_PY=C:\Python314\python.exe`；乙：pip 裝 cryptography 進 310）→ **再**提權殺 2976 釋放鎖 → `.cmd` ≤60 s 接手 → 下一個交易日的 nightly 自然產出 5 個檔 → 護欄 target 換日 → 每小時重發布停止。（補送 12-04／12-03 的 AI 報告到 Telegram 是可選的另一件事，那才會送訊息。）
- 未驗：3.14 的實際 stage 執行；`C:\1` 原本是什麼；殺掉 2976 後新實例能否完成一輪；甲 vs 乙哪個較穩。

### §9.19.13 **★ 真正的觸發點：2026-12-03 10:19:20 的憑證輪替把 `root`@`%` 切成 `caching_sha2_password`**

- **MySQL 端（唯讀實測）**：伺服器 **8.0.43**、`default_authentication_plugin=caching_sha2_password`、**所有帳號都是 caching_sha2_password**；**`root`@`%` 的 `password_last_changed` = 2026-12-03 10:19:20**（＝那次輪替）→ **從那一刻起，缺 `cryptography` 的 Python310 客戶端再也連不上** → 當天 18:00 `finmind_download` 失敗 → 16 stage 連鎖 blocked → 5 個檔沒產生 → 護欄 `Test-Delivery` 恆假 → 每小時重發布。
- **★ 這推翻我 D125／D126 的因果鏈**：yaml 的 **mtime = 2026-10-09 13:51** → 那行失效的 `python:` 從 10-09 就在，而 `finmind_download` 從 11-23 到 12-02 每天都 ok → **設定端不是觸發點，資料庫端才是**。密碼本身已正確輪替（登錄檔 28 字元能登入）→ **缺的不是密碼，是客戶端能力。**
- **主鏈沒有地雷**：`run_daily.ps1` 全部 stage 用 `C:\Python314\python.exe`（有 cryptography）；`:311-316` 的 `$OA_PY`（Python310）**只用於 `:318-323` 的路徑存在性檢查、沒有執行**。→ 整台機器上**唯一還用 3.10 連這個 MySQL 的就是 AI-Telegram 那條 pipeline**。
- **(c) 最終版（順序不能反）**：**先**讓客戶端能講 caching_sha2_password（**甲**：AI pipeline 改用 `C:\Python314\python.exe`，改 yaml 那一行或設 User scope `AI_TELEGRAM_PY` → **免提權／免 pip／免 commit／免 review**；AI 樹已在 3.14 下跑過：pycache 統計 cpython-314 **64** 個、313 175 個、310 72 個，3.14 最近一次 **12-04 18:12**。**乙**：`pip install cryptography` 裝進 3.10（3.10 是 EOL 線）。**丙**：兩者都做）→ **再**提權殺 PID 2976 釋放鎖 → `.cmd` ≤60 s 接手 → 下一個交易日的 nightly 自然產出 5 個檔 → 每小時重發布停止。（補送 12-03／12-04 到 Telegram 是可選的另一件事。）
- **前瞻**：這台 MySQL 每個帳號都是 caching_sha2_password → **AI 鏈必須長期離開 3.10**；**憑證輪替清單必須包含「受影響客戶端的認證能力」**（這次就是輪替改了插件而客戶端沒跟上）。
- 未驗：誰在 12-03 10:19 改了 `root` 密碼（未查 general log／binlog）——**是否與你的 bot token 輪替同一批，只有你知道**。
