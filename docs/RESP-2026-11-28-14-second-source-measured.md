# D071 — 第二來源（`daily_data`）改成建頁時量測，不再寫死日期

日期：2026-11-28（週六，非交易日）
狀態：**已實作並驗證**；今晚 21:30 的 nightly 會一併發布。帳本數字完全不動（中立性 0 差異）。

---

## 1. 摘要（先講結論）

1. **頁面第 14 列原本寫死兩個事實**：「`daily_data` 的收盤價最後一天是 **2026-09-01**」與「live 窗 11-25／11-26／11-27 各有 1,963 列，但收盤價欄全部是 NULL」。今天量測，兩句都是真的。
2. **但它們活不過今晚**：`sync_legacy_tables.py` 每晚 **23:30** 會把 `daily_data2_full` 複製回四張舊表（含 `daily_data`），而 `daily_data` 的寫入者只寫「淨值欄」、不寫價格欄 → 收盤價會在發布後被換掉。寫死的日期在發布幾小時內就變成假話。
3. **改成建頁時量測**：新增 `_second_source_state()` 量 `daily_data` 的最後有價日與 live 窗逐日的有價／無價列數，寫進 payload 的 `second_source`，頁面第 14 列由 `_second_source_row()` **從量測結果推導**文字（純函式，可單元測試）。
4. **標題也跟著量測走**：如果量到 live 窗有某幾天在第二來源上有價，頁面就不會再印「沒有離線第二來源可以交叉驗證」——那句話會變成假話。
5. **帳本數字一個都沒動**：97 筆、767,268.66、−23.27%、−7.51pp、−36.23%、影子帳 −0.92%，JSON→JSON 中立性 **0 差異**。
6. **量測成本**：最後有價日用 `ORDER BY Date DESC LIMIT 1`（走 `idx_daily_date`）**1.2 秒**；`MAX(Date) WHERE Close > 0` 要 **51.6 秒**（1,050 萬列全掃）——nightly 不能用後者。live 窗逐日統計各 0.1 秒。

---

## 2. 這一輪為什麼做這件事

D070 把第 12 列（live 歷史檔）改成資料驅動之後，第 14 列變成整頁**唯一還寫死事實**的揭露。而這一列寫的正是「live 記錄能不能被雙來源驗證」——一個如果寫錯就等於說錯話的結論。

兩個寫死的東西：

- 舊句：`另一條匯入線 daily_data 的收盤價最後一天是 2026-09-01（live 窗 11-25／11-26／11-27 各有 1,963 列，但收盤價欄全部是 NULL）。`
- 問題：`daily_data` 是會被 nightly 重寫的舊表。今天量到的「最後有價日 2026-09-01」與「收盤價全 NULL」在 23:30 的 `sync_legacy` 之後就不再成立，而頁面是 22:50 發布、之後一直有人看。

這一輪沒有新的策略問題要解，只是把一個會過期的句子換成量測。

---

## 3. 量測方法

| 項目 | 做法 |
| --- | --- |
| 對象表 | `daily_data`（獨立匯入線；26 欄的舊表） |
| 最後有價日 | `SELECT Date FROM daily_data WHERE Close IS NOT NULL AND Close > 0 ORDER BY Date DESC LIMIT 1`（走 `idx_daily_date`，**1.2 秒**） |
| live 窗逐日 | `COUNT(*)` 與 `SUM(CASE WHEN Close IS NOT NULL AND Close > 0 THEN 1 ELSE 0 END)`，每天一個查詢（**0.1 秒**） |
| live 窗的日期 | 用帳本自己的 live 段（`equity` 中 `date >= LIVE_START` 的交易日），不是寫死的日期 |
| 量測時機 | 建頁當下（`build()` 內），量完把時間戳一起放進 payload |
| 寫入 | 零。這個量測只讀不寫 |

排除的寫法：`MAX(Date) WHERE Close > 0` 要掃 1,050 萬列、量到 **51.6 秒**。nightly 有時間預算（`WaitMinutes = 130`），一個只為了排一行的揭露不該花掉那麼多。

---

## 4. 量測結果（2026-11-28 17:5x 的讀數）

- `daily_data`：1,050 萬列、5,346 個日期；**最後有價日 2026-09-01**（該日 1,957 列，收盤價無 NULL）。
- live 窗（`LIVE_START = 2026-11-25` 之後的 3 個發布日）：11-25／11-26／11-27 各 1,963 列，**有價 0 列、無價 1,963 列**，合計 5,889 列。
- 對照 `daily_data2_full`（帳本真正的價格來源）：同三天各 1,963 列，其中分別有 1,932／1,946／1,928 列有價 → **帳本的成交價有來源，第二來源沒有**。
- `daily_data` 沒有 trigger；11-27 那一列的淨值欄（ForeignNet −8,710,559、InvestmentNet 912,051、DealerNet 592,423）與 `daily_data2_full` **逐位相同**，但價格與量欄是 NULL → 寫入者只給淨值、不給價格。

---

## 5. 頁面改動（第 14 列）

舊：

> **live 段的價格沒有離線第二來源可以交叉驗證**：另一條匯入線 `daily_data` 的收盤價**最後一天是 2026-09-01**（live 窗 11-25／11-26／11-27 各有 1,963 列，但收盤價欄全部是 NULL）。→ live 記錄要雙來源驗證必須現抓 API，這是這本帳目前**無法自證**的部分。

新（由量測推導）：

> **live 段的價格沒有離線第二來源可以交叉驗證**：另一條匯入線 `daily_data` 的最後有價日（**2026-11-27** 建頁時量測）是 **2026-09-01**；live 窗的 **3** 個發布日（2026-11-25、2026-11-26、2026-11-27；合計 5,889 列）在這條線上**沒有任何一列有價**。（這張表每晚 23:30 會被 `sync_legacy_tables.py` 用 `daily_data2_full` 重寫，所以這個讀數只代表建頁當下，不是這張表的永久狀態；live 記錄要雙來源驗證必須現抓 API，這是這本帳目前**無法自證**的部分。）

如果量到 live 窗有幾天有價，標題會變成「**live 段有 N 天可以在第二來源上交叉驗證，其餘 M 天不行**」，並列出有價與沒價的日期。

程式面：

| 位置 | 內容 |
| --- | --- |
| `src/ai_ledger.py` `_second_source_state()` | 量測：回傳 `last_priced_date`、`window`、`window_rows_total`、`window_priced_dates`、`cross_checkable` |
| `src/ai_ledger.py` `_second_source_row()` | 純函式：從量測推導第 14 列的文字（含標題與結論） |
| `src/ai_ledger.py` `_check_second_source()` | 守恆式：`priced + unpriced == rows`、摘要與逐日一致、`cross_checkable` 相符、`measured_at` 等於建頁日 |
| `src/ai_ledger.py` `check_page_numbers()` | 必檢欄位＋呼叫上面的守恆式（`RenderAssertionError`） |
| `tests/test_second_source_disclosure.py` | 9 項單元測試（純函式＋假 cursor＋「原始碼裡不得再出現寫死的日期」這條回歸防線） |

---

## 6. 沒有改的事（這一輪只改揭露）

- 帳本數字：97 筆、767,268.6590512502、−23.27%、−7.51pp、−36.23%、影子帳 −0.92%／61 筆 —— **JSON→JSON 差異 0**。
- 成交價口徑：資料庫當天收盤（方案 A），沒有變。
- live 歷史檔：仍然不重寫，仍然由第 12 列揭露。
- 影子帳特徵值口徑：**仍然是 C 版**（沒修資料庫），影子帳 −0.92% 照舊；修的那件事需要 Walter 的一句明確授權。
- 凍結價格修復：沒有寫入任何一列。

---

## 7. 驗證紀錄（2026-11-28）

| 檢查 | 結果 |
| --- | --- |
| 頁面檢查 `_verify_d069_page.py` | **86 項全過**（原 79 ＋ D071 7 項），`public/` changed=0 added=0 |
| 新單元測試 `tests/test_second_source_disclosure.py` | **9 項全過** |
| 既有單元測試（端點規則／回歸／修復執行器） | 23 項全過 |
| 中立性 `_check_neutrality_json.py`（JSON→JSON） | **differences 0** |
| 斷言演練 `_rehearse_night_assertions.py` | 文字 **66** 項、price_source 8 項、second_source 7 項、頭條 6 項 → 全過 |
| 發布前完整驗收 | 失敗原因全部是「線上與本機還是舊版本」；D071 的斷言在等今晚發布 |
| 量測耗時 | 最後有價日 1.2 秒；live 窗逐日 0.1 秒（`MAX(Date)` 版本 51.6 秒，不用） |

23:53 的驗收刻意只斷**恆等式**（`priced + unpriced == rows`、摘要與逐日一致、`measured_at == 建頁日`），不寫死數字：`sync_legacy` 在 23:30 會動 `daily_data`，寫死日期會因為錯誤的原因失敗。

---

## 8. 這一輪沒有解決、還要 Walter 決定的事

1. **影子帳特徵值口徑**（B／A-full／C）—— 執行器已備妥（`scripts/repair_misaligned_picks.py --write`），需要一句明確的話。
2. **live 歷史檔（11-25／11-26／27）要不要重寫** —— 目前不重寫，只揭露。
3. **凍結價格修復的執行視窗** —— 需要授權；建議不要在發布夜做。
4. **`daily_chain_audit` 是否排除 `watchlist.html`** —— D059 的三個修法，需要授權。
5. **main 還沒 push**（36 個 commit ahead）—— 來源對話的職責；發布走獨立的 `gh-pages` worktree，所以不擋今晚上線。

順帶一件對明天有用的事：明天工作包第 ④ 項「live 窗價格雙來源驗證線」現在有了可量測的入口——`second_source.window` 就是「哪幾天的 live 價格有第二來源可比」的名單，`cross_checkable` 會直接告訴你那天能不能交叉驗證。
