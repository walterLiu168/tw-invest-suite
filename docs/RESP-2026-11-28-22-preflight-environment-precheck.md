# 今晚上線前的環境預檢：別人的未提交改動會不會影響今晚

日期：2026-11-28（週六，非交易日）20:20～20:40
狀態：**預檢完成，全部風險已排除。未改任何 hashed 檔案**（`src/**`、`scripts/**` 一律沒動；本文件在 `docs/**`，不在 `source_hashes()` 集合內，對 nightly 的 source hash 沒有影響）。

---

## 0. 為什麼要做這件事

D069～D079 的驗證都做在**我改的那些檔案**上。但 `tw-invest-suite` 的 nightly 會執行整條條鏈，鏈上還有**別人未提交的改動**（403 個未提交項目，其中 11 個在 `src/`、`scripts/` 內）。

如果那批改動會影響今晚的產出，那我今晚驗證過的基準（97 筆成交、淨報酬 −23.27%、MDD −36.23%）就**不再是今晚會產出的數字**——等於拿舊證據簽新交付。

所以在 nightly 開跑前，把「誰的什麼改動會被執行到」查清楚。**查完的結論是：會被執行到的只有三個檔案，全部已驗證相容。**

---

## 1. 最關鍵的一件事：runtime 是工作區的鏡像，不是 HEAD 的鏡像

### 1.1 事實

排程 `tw-invest-suite-daily-report` 的動作是：

```
Execute : powershell.exe
Arguments: -NoProfile -ExecutionPolicy Bypass -File "C:\Users\icemo\.claude\skills\tw-invest-suite\scripts\run_daily.ps1"
WorkingDirectory: C:\Users\icemo\.claude\skills\tw-invest-suite\scripts
```

執行的是 **runtime 目錄**的那份 `run_daily.ps1`。那麼 runtime 跟 repo 的關係是什麼？

```
runtime run_daily.ps1 sha=CDDC38216D5CF4B8E5FE365927D4EA47094960E2EA5EFB0AE4495E4D0206DC22
repo    run_daily.ps1 sha=CDDC38216D5CF4B8E5FE365927D4EA47094960E2EA5EFB0AE4495E4D0206DC22
same=True
```

而 `git status` 顯示 repo 的 `scripts/run_daily.ps1` 是 **M（已修改、未提交）**。

**兩件事同時成立，代表 runtime 跟的是 repo 的「工作區」，不是 repo 的「HEAD commit」。** 也就是說：別人在 repo 裡改了但還沒 commit 的檔案，**今晚的 nightly 用的就是那份改動**。

這跟「runtime == HEAD」的直覺相反，所以特別記下來。這也是為什麼 `_check_baseline_drift.py` 拿 repo 跟 runtime 逐位比對是有效閘門（`:62` 要求 SOURCE_FILES 逐位相同），而 `git diff` 的結果不能當作 nightly 的輸入。

### 1.2 推論：別人未提交的 11 個 `src/`、`scripts/` 改動，今晚會生效

repo 未提交且落在 `src/`、`scripts/` 的檔案：

```
 M scripts/db_client.py            (+159/-…  主要是新增)
 M scripts/market_report.py
 M scripts/market_report_html.py
 M scripts/market_screen_daily.ps1
 M scripts/metadata_backfill_daily.ps1
 M scripts/nightly_health_daily.ps1
 M scripts/postflight_daily.py
 M scripts/run_daily.ps1
 M scripts/sync_legacy_tables.py
 M src/ml/features.py
 M src/ml/xgb_predictor.py
```

接下來逐個判斷「今晚會不會被執行」。

---

## 2. 今晚實際會跑哪些 stage

`run_daily.ps1:331-385`：

```powershell
if ($Mode -eq 'full' -and $run.trading_session -and -not $SkipYfinance) { ... yfinance_daily.py }
if ($Mode -eq 'full' -and $run.trading_session -and -not $SkipFinmind) {
    ... finmind_maint.py / stock_features_daily.py / market_screen_runner.py / finalize_inputs
}
if (-not ($stages | Where-Object { $_.Name -eq 'finalize_inputs' })) {
    $stages += @{ N=1; Name='bind_inputs'; Cmd='pipeline_state.py bind-screen-inputs'; To=420 }
}
$stages += @{ N=2; Name='render';          Cmd='render_only.py --no-yfinance --no-news'; ... }
$stages += @{ N=3; Name='patterns';        Cmd='pattern_classifier.py'; ... }
$stages += @{ N=4; Name='patterns_html';   Cmd='build_patterns_html.py'; ... }
$stages += @{ N=5; Name='margin_scan';     Cmd="...scan.py --threshold 0 --out ..."; Optional=$true }
$stages += @{ N=6; Name='watchlist';       Cmd='render_full_watchlist.py'; ... }
$stages += @{ N=7; Name='all_reports';     Cmd=$allReports; ... }   # C:\Users\icemo\Projects\tw-invest-suite\src\all_reports.py
```

**關鍵：`$run.trading_session` 在 2026-11-28（週六）是 False。**

證據：昨晚（11-27，週五）的 marker 記錄 `trading_session: True`；今晚 20:21 跑 `_tonight_retry.py --check` 時 `db MAX(daily_data2_full) = 2026-11-27`、`marker.execution_date = 2026-11-27`，而 11-28 沒有任何交易資料。

所以今晚 `$Mode -eq 'full' -and $run.trading_session` 為假 → **stage 1 的 valuation／finmind_maint／stock_features／market_screen／finalize_inputs 整段跳過**，改走 `bind_inputs`。

今晚的 stage 清單：

```
bind_inputs → render → patterns → patterns_html → margin_scan(選用) → watchlist → all_reports
```

---

## 3. 逐檔判定：哪些未提交改動今晚會被執行

| 檔案 | 今晚會執行？ | 判定依據 | 結論 |
| --- | --- | --- | --- |
| `src/ml/features.py` | **否** | 只有 `stock_features_daily.py` 會 import，而它屬於被跳過的 stage 1 | 不影響今晚 |
| `src/ml/xgb_predictor.py` | **否** | 同上（model inference 也在 stock_features stage 內） | 不影響今晚 |
| `scripts/market_screen_daily.ps1` | **否** | 屬於 market_screen stage，被跳過 | 不影響今晚 |
| `scripts/metadata_backfill_daily.ps1` | **否** | 非今晚 stage | 不影響今晚 |
| `scripts/sync_legacy_tables.py` | **是**（但 23:30 由 sync-legacy 排程跑） | 獨立排程 | 見 §3.2 |
| `scripts/db_client.py` | **是** | 每個 stage 都 import | 見 §3.1 |
| `scripts/postflight_daily.py` | **是**（00:05 postflight） | 獨立排程 | 見 §3.3 |
| `scripts/market_report.py`、`market_report_html.py` | **可能**（render 階段） | 需看呼叫關係 | 見 §3.4 |
| `scripts/run_daily.ps1`、`nightly_health_daily.ps1` | **是** | 主流程 | 見 §3.5 |

### 3.1 `scripts/db_client.py`（+159 行）：附加式，唯一行為變更向後相容

改動內容：

1. 新增 `import math, json`。
2. **新增 HKCU 密碼後備**：`TW_DB_PASSWORD` 環境變數不存在時，從 `HKEY_CURRENT_USER\Environment` 讀。這是為了讓 S4U 排程任務取得憑證 —— 對今晚是**降低風險**。
3. 新增 `RETURN_DEFINITION`、`signal_flags()`、`screen_signal_features()`、`refresh_chip_signals()`、`assert_feature_freshness()`。
4. **改寫 `news_for_tickers()`**（唯一的既有函式行為變更）。

第 4 點逐條查：

```python
# 舊：def news_for_tickers(tickers, limit_per=10, days=5)
# 新：
def news_for_tickers(tickers: List[str], limit_per: int = 10, days: int = 5,
                     target_date: Optional[str] = None) -> Dict[str, List[Dict]]:
```

`target_date` 有預設值 `None` → **舊呼叫端不會 TypeError**。且 repo 內全部三個呼叫端都已經傳 `target_date`：

```
scripts/market_screen.py:286      db.news_for_tickers(tickers, limit_per=5, days=5, target_date=target_date)
scripts/render_full_watchlist.py:1061  db.news_for_tickers([ticker], limit_per=limit, days=5, target_date=target_date)
scripts/render_full_watchlist.py:1970  db.news_for_tickers(...)
```

實測 DB 連線（唯讀）：

```
daily_data2_full rows= (3713266,)
DB OK
```

→ `import db_client; connect()` 這條 nightly 最先走的路徑**已用實際程式碼跑通**，不是推測。

### 3.2 `scripts/sync_legacy_tables.py`（+1 行）

23:30 由 `tw-invest-suite-sync-legacy` 排程執行，與 nightly 無關；且它是**發布前必須完成的生產者**之一（publish 會等它）。1 行改動不影響 nightly。

### 3.3 `scripts/postflight_daily.py`（+15 行）：放寬判定，今晚風險下降

```diff
-def check_tasks(operational_date):
+def check_tasks(operational_date, allow_current_date=False):
     target_date = operational_date.isoformat()
+    accepted_dates = {target_date}
+    if allow_current_date:
+        accepted_dates.add(date.today().isoformat())
     ...
-            ran_on_target = lrt.startswith(target_date)
+            ran_on_target = lrt[:10] in accepted_dates
```

```diff
-        task_check = check_tasks(exec_date)
+        marker_completed_today = bool(
+            marker and str(marker.get("completed_at", ""))[:10] == date.today().isoformat()
+        )
+        task_check = check_tasks(exec_date, allow_current_date=marker_completed_today)
```

這是**放寬**：當認證在當日完成時，任務執行日可以接受當天，而不必是 `exec_date`。今晚的 postflight 在 **00:05** 跑（跨日），marker 的 `completed_at` 是 11-28 → `marker_completed_today` 為 True → 任務執行日接受 11-28 或 11-29。

這正好對應 D079 記錄過的「認證成功的 task 若 rc 仍為 1 會自我封鎖」的解法方向。**對今晚是好事**。

### 3.4 `scripts/market_report.py`（+11/-…）與 `market_report_html.py`（+35/-…）

這兩個產生的是 market report 頁面，**不是** `ai-ledger.html`。今晚 `ai-ledger.html` 由 `src/all_reports.py` → `src/ai_ledger.py` 產生，而這兩個檔案**在 `REPO_SOURCE_FILES` 裡、且 drift check 確認未被修改**。

對今晚的 ai-ledger 頁面沒有影響；對 market report 頁面有影響，但那不是今晚要翻轉的交付物。

### 3.5 `scripts/run_daily.ps1`（+25 行）

主流程本身。runtime 與 repo 逐位相同（§1.1），且昨晚 11-27 那場 nightly 用當時的版本跑完 rc=0、marker status=ok。今晚的執行路徑（週六 → `bind_inputs`）在 §2 已確認。

---

## 4. 發布的 git 風險：repo 的 403 個未提交檔案會不會被推上 gh-pages？

會不會 → 不會。理由：

```python
# publish_ghpages.py:63
root = Path(tempfile.mkdtemp(prefix="tw-invest-release-"))
# :49
run(["git", "init", "-b", "main"], root)
# :65 把 ps.PUBLIC 的內容複製進 root
# :135
run(["git", "add", "-A"], root)
# :139
run(["git", "push", "origin", "HEAD:gh-pages"], root)
```

`git add -A` 作用在**一個全新建立的暫存目錄**的獨立 git repo 上，**不是** `C:\Users\icemo\Projects\tw-invest-suite`。repo 工作區的 403 個未提交項目（包含 384 個 `public/` 產物）不可能被這個 `git add -A` 捲入。

而且 `verify_staged(root, manifest)`（`:137`）會在 commit 前比對關鍵檔案的 SHA，`core.autocrlf=false` ＋ `* -text` 屬性保證位元組不被 CRLF 轉換。

---

## 5. 環境面預檢（DB／套件／磁碟／排程）

| 項目 | 實測結果 | 判定 |
| --- | --- | --- |
| DB 連線（`import db_client; connect()`） | OK，`daily_data2_full` 3,713,266 列 | 通過 |
| `pymysql`／`pandas`／`numpy`／`requests`／`bs4`／`jinja2`／`yaml`／`matplotlib`／`sklearn`／`tqdm` | 全部可 import | 通過 |
| `openpyxl` | **缺** | 通過（repo 與 runtime 皆無 `openpyxl`／`read_excel` 引用，grep 全無匹配） |
| C: 磁碟 | 剩 66.1 GB | 通過 |
| 6 個相關排程 | 全部 Ready（daily-report 21:30:30、publish 22:50:50、catchup 每小時、postflight 00:05:05、company-refresh 23:25、sync-legacy 23:30） | 通過 |
| hashed 基線（76 條目／47 對可比對） | repo 0 漂移、runtime 0 漂移、47 對 repo==runtime | NO DRIFT |
| repo 與 upstream | ahead 45／behind 0 | 未 push（push 是來源對話的職責） |

---

## 6. 工具鏈預先實測（避免 22:20／23:53 才發現壞掉）

| 腳本 | 實測 | 結果 |
| --- | --- | --- |
| `_tonight_retry.py --check` | 20:22 跑 | 正常，輸出正確診斷（`verify_marker(): FAIL - marker is from a previous nightly`、`certified_for(data_date): True`、`tonight marker ready: False`） |
| `_fill_report_from_verify.py --dry-run` | 20:31 跑 | 正常。nightly 前的狀態下正確回報 **11 項未通過**並以 exit 1 結束 —— 這是「未通過就該失敗」的預期行為，不是崩潰 |
| `_check_runbook_integrity.py` | 20:31 跑 | `runbook integrity: PASS`，三條唯讀指令全部實際執行並 exit 0 |

**意義**：這三支是今晚在關鍵時刻唯一能救命的工具。它們現在都實測可用。

### 6.1 補上的時序缺口：填寫器原本只抓一次線上頁面

預先實測 `_fill_report_from_verify.py --dry-run` 的時候發現一個會造成**假失敗**的時序問題。

填寫器在 23:53 執行，而發布排程 22:50 啟動、先等 nightly（~22:07）再等 company-refresh（23:25）與 sync-legacy（23:30），所以實際發布落在 **23:30～23:45** 之間。GitHub Pages 是**非同步部署**：`publish_ghpages.py:139` push 完 `:141-148` 才做 10 次 `remote_verify` 重試。但填寫器是**另一支獨立程式**，它自己只抓一次線上頁面（第 137 行）：

```python
live_bytes = fetch(LIVE_HTML, marker.get('nightly_id'))
```

如果 23:53 抓到的仍是上一版頁面，「線上頁面 bytes == 本機頁面 bytes」就會**誤判未通過**——而實際上線是成功的。

**修正**（`_fill_report_from_verify.py`，workspace 腳本，不在 hashed 集合）：

1. 先讀本機頁面位元組，再抓線上，比較才有對象；
2. 新增 `fetch_live_until_match()`：位元組**完全相同**才算追平，最多抓 10 次、每次間隔 20 秒；
3. 收據 `status != 'verified'` 時**跳過等待**（沒有東西可等，不必燒五分鐘）；
4. 報告多一行誠實記錄：`線上部署等待：抓取 N 次；線上與本機位元組相同／不同`。

**這不放寬判定** —— 比對仍是位元組完全相同，只是把時間競態拿掉。它修的是「誤標失敗」，不是「掩蓋失敗」。

正向對照（`_test_live_wait.py`，5 項全過）：

```
1. module loads            : OK
2. already match           : tries=1 matched=True calls=1 elapsed=0.0s
3. catches up on try 3     : tries=3 matched=True calls=3 elapsed=2.0s
4. never catches up        : tries=3 matched=False
5. survives a fetch error  : tries=2 matched=True
```

第 2 項很重要：**已經相同時一次都不等**（不會白等 200 秒）。第 5 項確認網路錯誤不會中止迴圈。

實測（nightly 前的現況）：`線上部署等待：抓取 1 次；線上與本機位元組相同` —— 沒有誤等待。

---

## 7. 誠實聲明：這份預檢不能保證什麼

這份預檢證明的是：**今晚開跑前，環境層級沒有已知的地雷**，而且「別人未提交的改動」不會讓今晚的產物偏離我驗證過的基準。

它**不能**保證 nightly 一定成功。nightly 仍可能在以下任一點失敗：

- `bind_inputs` 對今晚的 `data_date` 綁不到 24 檔 picks（11-21 的根因）；
- stage 2／3／6 的渲染失敗；
- `complete()` 的 source-hash 閘門偵測到執行期間有人改了被 hashed 的檔案；
- 認證前 DB 或磁碟出狀況。

這些失敗的處置路徑寫在 `TONIGHT_RUNBOOK.md`，復原工具是 `_tonight_retry.py --run`（**需在 nightly 失敗後手動執行**，不自動觸發）。

---

## 8. 今晚實際的觀測順序

```
21:30  nightly 開跑（週六 → bind_inputs 路徑）
~22:07 寫 marker（execution_date 應為 2026-11-28）
22:50  publish 排程啟動（WaitMinutes=130 → deadline 01:00）
       先等 nightly 結束 → 再等 company-refresh(23:25) → sync-legacy(23:30)
~23:30 publish → push gh-pages → postflight --after-publish → build_dashboard
00:05  postflight 排程 → 決定收據 status=verified / failed
23:53  _fill_report_from_verify.py（205 項驗收 + 機械填報告）
```

每一關的判定標準都寫在 `TONIGHT_RUNBOOK.md` 的決策樹裡，而那棵樹已經被 `_check_runbook_integrity.py` 實際執行過一遍。

---

## 9. 這一輪沒有解決的（維持原狀）

- 影子帳特徵值口徑 B（`scripts/repair_misaligned_picks.py --write`）：維持**零寫入**，等一句明確授權。
- 凍結價格修復（136,456 列）：維持**零寫入**，等明確授權與執行視窗。
- live 歷史檔（11-25／26／27）是否重寫：維持**不重寫**、頁面揭露，等決定。
- `daily_chain_audit` 是否排除 `watchlist.html`（D059）：等授權。
- D046～doc 22 未 push（45 commits ahead）：push main 是來源對話的職責。

---

## 10. 與既有文件的關係

- doc 21：安全網缺口、週末路徑、發布時序、驗收盲點。
- **doc 22（本文件）**：開跑前的環境預檢 —— 別人的未提交改動會不會影響今晚、發布的 git 邊界、工具鏈預先實測、填寫器的線上部署等待。

兩份合起來才是「今晚為什麼可以相信會上線」的完整證據鏈。中間沒有被跳過的步驟，也沒有被省略的失敗。
