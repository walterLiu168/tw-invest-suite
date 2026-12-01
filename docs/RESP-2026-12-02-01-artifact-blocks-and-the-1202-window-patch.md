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

### 3.1 ④ 的一個新發現（必須一起處理）

排程 `tw-invest-suite-publish`（22:50:50）實際執行的是 **`publish_verified_sites.ps1`**，它呼叫的是 **runtime** 目錄的 `publish_ghpages_daily.ps1`；而且這個排程自己的 **`ExecutionTimeLimit` 只有 PT2H40M（160 分鐘）** → 它會在 01:30 把自己砍掉，比新的 03:05 截止還早。

所以 ④ 落地時要同時做兩件事：改 repo 與 runtime 兩份 `publish_ghpages_daily.ps1`（兩份必須 byte 相同），**並把 `tw-invest-suite-publish` 的 `ExecutionTimeLimit` 提到 ≥ PT5H**，否則改完預算等於沒改。

## 4. 我的驗收腳本（工作區，零成本）

`_accept_published_page.py` 補了兩件事：

1. **抓之前先確認這一份 release 已 verified**：`publication_result.json` 的 `nightly_id` 要等於頁面 payload 的 `nightly_id`，且 `status`／`report_status` 都是 `verified`、`postflight_exit == 0`，否則先等（預設 30 分鐘，每 15 秒輪詢）而不是去比對兩個站。
2. **兩站不一致等 60 秒重抓一次**：兩個站是逐一上傳的，短時間內位元組不同是正常的；不一致時重抓一次，仍不一致才判紅。

實測（對今晚已發布的版本）：receipt 閘門通過、兩站 content_match=True、19 個斷裂數字樣式與 329 個欄位全過、**PROBLEMS 空**。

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

`tw-invest-suite-publish` 的 `ExecutionTimeLimit` 也只有我能「讀不能改」——它由執行腳本在窗口內用 `Set-ScheduledTask` 改（且只改這一欄，其餘設定原樣寫回）；若那一步失敗，publisher 的新預算會被排程自己在 01:30 砍掉，行為退回今天的水準（catch-up 於 02:14 接手），不會更壞。

### 6.2 窗口內的步驟

1. 用 `_apply_1202_window.py --apply` 套用 ①②③④，並把 repo／runtime 兩份 publisher 腳本比對到 byte 相同。
2. 把 `tw-invest-suite-publish` 的 `ExecutionTimeLimit` 提到 PT5H。
3. 重產 artifact（builder 約 110 秒），確認 D064 數字沒動、label 推導正確。
4. 跑一次**不寫 `public/`** 的本地 render 驗證三處文案，再交 nightly。
5. 發布後跑 `_accept_published_page.py`（現在會先等 verified、再抓、兩站不一致會等 60 秒重抓）。
6. postflight 判紅由協調者套用。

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
