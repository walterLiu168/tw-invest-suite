# 今晚上線前查到的四件事：安全網的缺口、週末路徑、發布時序、驗收盲點

日期：2026-11-28（週六，非交易日）
狀態：**查核完成。未改任何 hashed 檔案**（`src/**`、`scripts/**` 一律沒動；`docs/**` 不在 `source_hashes()` 集合內，所以這份文件對 nightly 的 source hash 沒有影響）。

---

## 0. 為什麼要寫這份

D069～D079 改的是**頁面上的數字怎麼來**。今晚在「發布前」把整條上線鏈從頭到尾讀了一遍原文，發現四件事：

1. 每小時的 catchup 安全網有一個**真缺口**：它按「資料日」判斷要不要重跑，所以今晚的 nightly 若在改寫 `public/` 之前就失敗，**catchup 不會重跑，22:50 的發布也會拒絕** —— 今晚就沒有第二次機會。
2. 週六走的是**另一條路徑**（`bind_inputs`），11-21 那次真正死在這條路徑上；它有一個當時沒驗過的條件。
3. 發布**不是 22:50**，是 23:30 之後；而且等待迴圈在生產者沒跑時會一路等到 01:00 的 deadline。
4. 發布收據的 `status` 取決於 postflight 的 exit code，而 postflight 會看 dashboard —— 所以「dashboard 不可是 CRITICAL」不是顯示問題，而是**收據能否合格的前提**。

另外，**驗收腳本本身有五個會假綠的盲點**，以及**我自己寫的新檢查有一個會降級成軟檢查的 bug**。兩件都記在下面，因為「驗收自己也要被驗收」。

---

## 1. 缺口：catchup 的 `certified_for` 按資料日判斷

### 1.1 事實

`runtime\scripts\daily_certification_catchup.py`：

```python
def certified_for(data_date: str) -> bool:
    marker = read_json(MARKER); publication = read_json(PUBLICATION); ...
    return bool(
        marker.get("marker_version") == "D056-3"
        and marker.get("status") == "ok"
        and marker.get("data_date") == data_date          # ← 資料日，不是執行日
        and publication.get("nightly_id") == marker.get("nightly_id")
        and publication.get("status") == "verified"
        and publication.get("report_status") == "verified"
        and publication.get("postflight_exit") == 0
        and ps.maintenance_claim_holds(marker, maintenance)
        and artifacts_intact(marker))
```

**它不看 `execution_date`。** 今晚（2026-11-28）的 `data_date` 仍是 2026-11-27（週六沒有新資料），而 11-27 那份 marker 仍然有效、09:00 那次發布也仍然對得上。

### 1.2 實證

```
$ python daily_certification_catchup.py --check-only
{"target_date": "2026-11-27", "latest_data_date": "2026-11-27", "status": "ALREADY_CERTIFIED"}
```

**這是發布前的現況**：catchup 認為 2026-11-27 已經認證並發布完了。

### 1.3 為什麼會漏掉今晚

| 今晚 nightly 的失敗點 | `artifacts_intact(marker)` | catchup 的判斷 | 結果 |
| --- | --- | --- | --- |
| 改寫 `public/` **之前**（健康檢查、DB 前置、stage 1…） | **True**（舊 marker 的 artifacts 沒被動到） | `certified_for` = True → **ALREADY_CERTIFIED** | **不重跑** → 22:50 的發布也會因 `verify_marker()` 拒絕 → 今晚沒了 |
| 改寫 `public/` **之後**（stage 2～7，如 11-21 那次死在 stage 7） | False | `certified_for` = False → 重跑 | 會自癒（11-21 每小時重跑迴圈到 11-23 01:01） |

同一句話總結：**11-21 能自癒，是因為它壞掉的方式剛好觸發了自癒，不是設計上的保證。**

而 `verify_marker()`（`pipeline_state.py:591`）確實會拒絕：

```python
if marker.get("execution_date") != execution_day.isoformat():
    raise ValueError("marker is from a previous nightly")
```

（`execution_day = now.date() if now.hour >= 18 else now.date() - 1 day`，所以 22:50 取今天。）

### 1.4 補法

不改任何 hashed 檔案的前提下，本次用的是 workspace 裡的 `_tonight_retry.py`：它**改用執行日**判斷（`marker.execution_date == 2026-11-28`），只在「今晚沒有 marker 且沒有 nightly 在跑」時才動手，並且**認證成功才發布**。把它做成排程內的常設功能之前，每晚都只能靠人工守。

---

## 2. 週六走的是 `bind_inputs` 路徑

### 2.1 11-21 的真正死因

`src\all_reports.py`（stage 7）：

```python
picks     = [p for p in og.parse_watchlist(ps.PUBLIC / 'watchlist.html') if p['horizon'] != 'margin']
run_picks = run.get('picks')
if not run_picks:
    raise ValueError('Run state has no bound screen picks')      # ← 11-21 死在這
if {p['ticker'] for p in picks} != {p['ticker'] for p in run_picks}:
    raise ValueError('OG selected-pick identity mismatch')        # ← 這條在週六路徑上只驗過一次
```

11-21（週六）market_screen 跳過 → 沒有 `finalize_inputs` → 沒人把 24 檔選股寫進 run state → `run.get('picks')` 是 `None` → KeyError。`bind_screen_inputs()` 就是為此補上的，它的 docstring 寫得很清楚：

> A weekend re-render (and any catch-up run that skips the download stages) republishes the last trading session without running market_screen or finalize_inputs. The 24 picks are still committed in the DB for that data_date, but nothing wrote them into the run state, so all_reports and complete() both hit a missing 'picks'/'run_id' key. Bind them explicitly.

它做的是 `run.update(snapshot)`，而 `db_snapshot()` 回傳 `picks` → `run['picks']` 有值。

### 2.2 今晚的實測

| 檢查 | 結果 |
| --- | --- |
| `bind_inputs` 就緒（`_check_weekend_bind_readiness.py`） | **BIND READY: YES** —— 24 檔、8 組 × 2 horizons 各 3 檔、全 active、`market_screen_runs` 末場 id=133（run_date 2026-11-27） |
| stage 7 的 OG 選股身分（`_check_og_pick_identity.py`） | **MATCH** —— DB 24 檔（12 long／12 short）vs `watchlist.html` 解析出的 24 檔，代號完全一致 |

### 2.3 還有一個容易漏掉的條件

`bind_screen_inputs()` 要求「前一場 marker 的 `status` 是 ok 且 `data_date` 與本次相同」（`pipeline_state.py:361`）。今晚成立（marker status=ok、data_date=2026-11-27）。但**若有人在週六白天把那份 marker 弄壞，週六的 nightly 就連 bind 都做不到**。

---

## 3. 發布不是 22:50，是 23:30 之後

`runtime\scripts\publish_ghpages_daily.ps1`：

```powershell
param([switch]$PrepareOnly, [int]$WaitMinutes = 130)
$deadline = (Get-Date).AddMinutes($WaitMinutes)
while ((Get-ScheduledTask -TaskName 'tw-invest-suite-daily-report').State -eq 'Running') { ... }
# 再等 company-refresh 與 sync-legacy 兩個生產者
& C:\Python314\python.exe pipeline_state.py verify
```

- 排程時間是 22:50，但它**先等 nightly 跑完**，**再等 `tw-invest-suite-company-refresh`（23:25）與 `tw-invest-suite-sync-legacy`（23:30）** → 實際發布在 **23:30 之後**。
- 等待迴圈是 `while ((Get-Date) -lt $deadline)` → **如果兩個生產者沒跑，它會一路等到 01:00 才放行**。今晚兩者都 Ready（23:25:25／23:30:30），所以不會被拖。
- 為什麼要等：postflight 的 `company_null` 檢查需要 23:25 那輪補上的公司名稱；發布太早會讓那個檢查失敗。

（記憶裡的 `WaitMinutes = 130` 是對的；不要為了「23:00 前發完」把它壓到 10。）

---

## 4. 發布收據的 `status` 取決於 postflight 的 exit code

`publish_ghpages.py`：

```python
run(["git", "push", "origin", "HEAD:gh-pages"], root)      # ← 頁面在這裡已經推上線
... remote_verify ...  result.update(status="verified", report_status="pending")
post = subprocess.run([... 'postflight_daily.py', '--after-publish'], timeout=240)
...
result.update(postflight_exit=post.returncode, report_status="verified",
              status="verified" if post.returncode == 0 else "failed")   # ← 收據在這裡才定案
```

**所以可能「頁面已經上線、收據卻寫 failed」。** 而 postflight 會去跑 dashboard（`postflight_daily.py:406-410`）：

```python
result = subprocess.run([sys.executable, str(dashboard)], timeout=120)
if result.returncode >= 2 and not in_progress:
    summary["overall_pass"] = False
```

dashboard 的 rc=2 就是 CRITICAL → postflight 的 `overall_pass=False` → exit 1 → 收據 `status="failed"`。

**因此「dashboard 不可是 CRITICAL」不是顯示問題，是收據能否合格的前提。** 今晚的 CRITICAL 來源都查過：

| dashboard 的 CRITICAL 來源 | 今晚 |
| --- | --- |
| `verify_marker()` 失敗且沒有 owner 在跑 | 發布後會通過（marker 是今晚的） |
| DB 完整性 | 實測正常 |
| `metadata_quarantine` 未處理列（只有 7768 豁免） | **零未處理列**（17 筆全已處理） |
| 某個排程的 rc 缺值 | 全部都有 rc |

---

## 5. 驗收腳本原本的五個盲點

`_verify_night.py` 原本有五處會**假綠**：

| # | 盲點 | 為什麼會假綠 | 補的檢查 |
| --- | --- | --- | --- |
| 1 | 頁面**文字層**的 386／265 沒有斷言（只有 JSON 有） | D077 的缺陷正是「同一頁第 13 列說 432、第 8 列說 386」——只驗 JSON 抓不到「頁面印 A、發布 B」 | 頁面必須出現 `386 個「部位×交易日」（51 個部位）` 與 `265 個「部位×交易日」（33 個部位）` |
| 2 | JSON 只有**巢狀不等式** | 3,220 那個灌水定義**通過了所有巢狀不等式** | 精確值 386／51／265／33 |
| 3 | 線上頁面與本機頁面沒有比對 | 發布者會對每個 artifact 比 SHA，帳本頁卻沒比 | 線上 bytes == 本機 bytes |
| 4 | 沒讀 nightly 自己的收據 | `all_reports_receipt.json` 才是認證帶進去的決定性數字 | 必須是 −0.2327313409487498 |
| 5 | 沒看 dashboard | 一個舊的 dashboard 可以冒充今晚的 | 不得為 CRITICAL，且生成時間須晚於 nightly 完成時間 |

**新增檢查做了雙向測試**：發布前實跑 → 全部「因為還沒發布而失敗」；對著 preflight 產生的正確頁面做正向對照 → 全部通過。**只會失敗的檢查是沒用的。**

### 5.1 我自己寫的新檢查也有一個 bug（記在這裡）

我把訊息字串當成 `check()` 的第三個位置參數傳（那是 `hard`），於是訊息遺失、`hard` 變成空字串 → **那兩項新檢查被降級成軟檢查**，正是會造成假綠的那種錯。

```python
# 錯：msg 跑進 hard
check('live page bytes == local page bytes', same, '' if same else 'live %s local %s')
# 對
check('live page bytes == local page bytes', same, msg='' if same else 'live %s local %s')
```

抓到的方式是**複查自己的程式碼**，不是靠跑一遍（跑一遍只會顯示 OK，看不出來）。已用單元測試確認 `check(msg=...)` 仍走 `hard=True`、只有明確寫 `hard=False` 才進軟清單。

**教訓**：`check(name, res, hard=True, msg='')` 這種簽名，傳錯位置參數不會報錯，只會默默改變嚴重度。驗收腳本裡的每個 `check()` 都要看過第三個位置參數是什麼。

### 5.2 新斷言的雙向測試，以及一個預期之外的發現

補完「影子帳 vs 市場」的三條斷言之後，光有正向對照還不夠——**只會通過的檢查是裝飾**。所以對**同一批斷言**做了反向對照：把**現在還在線上的那份「修正前」payload**（影子帳淨報酬 +0.93%、超額 +16.70pp、沒有 `valuation_sample`）餵進去，看它會不會被拒絕。

| 斷言 | 對修正後 payload | 對修正前 payload | 判定 |
| --- | --- | --- | --- |
| `shadow excess vs market`＝+0.14848908166814168 | 通過 | **拒絕**（實測 +0.16697922096564177） | **判別器** |
| `shadow live excess vs market`＝−0.012430569104300626 | 通過 | **拒絕**（實測 −0.012445835310390119） | **判別器** |
| `shadow benchmark return`＝−0.15765534136064163 | 通過 | **也通過**（兩份相同） | 見下 |
| `shadow net return`＝−0.009166259692499956 | 通過 | **拒絕**（實測 +0.00932387960500014） | 判別器 |
| 頁面文字 −0.92%／+14.85pp／−1.40pp | 通過 | **三個都拒絕**（舊頁面沒有這三個字串） | 判別器 |

**預期之外的發現**：`shadow benchmark return`（市場 −15.77%）是影子帳那一區**唯一不受 D069 修正影響**的數字。因為那個修正改的是帳本的成交價，不是市場序列——所以「影子帳 vs 市場」的超額從 +16.70pp 動到 +14.85pp，市場那段卻一模一樣。

這不是缺陷，但它是那條斷言**真正**的工作內容：它把頁面上印在影子帳數字旁邊的市場數字釘住，讓「市場數字因為錯誤的理由而變了」會被抓到。它**不可能**是這個成交價修正的判別器——若把它當判別器，反而會寫出一條永遠不會失敗的假斷言。**兩條都寫進去了，各司其職。**

反向對照的副產物：**項數會隨狀態變**，這正是「項數不能手打」的原因。

| 狀態 | 檢查總數 | 差異原因 |
| --- | --- | --- |
| 發布前（線上仍是修正前） | **298** | 舊 payload 沒有 `valuation_sample` → 巢狀估值不變式被跳過 |
| 今晚（線上是修正後） | **318** | 54 條 JSON 斷言 × 2（local／live）＋87 條文字斷言 × 2＋其餘 |

兩個狀態的差是 20 ＝ 2（local／live）× 10（每個 track 5 條巢狀不變式）。**所以任何寫死的「N 項」都會在某一個狀態下變成錯的**——腳本現在自己印，報告從輸出讀回來。

工具：`_count_and_control.py`（正向對照＋項數）、`_negative_control_new_checks.py`（反向對照）。兩者都是唯讀。

---

## 6. 兩個編碼陷阱（這次踩到）

| 陷阱 | 症狀 | 處理 |
| --- | --- | --- |
| PowerShell `>` 轉向寫出 **UTF-16** | 檔案含 null bytes、Python 讀成亂碼、`json.load` 失敗 | 用 Python 讀原始 bytes 再 `decode('utf-16')`；要寫就用 Python `io.open(..., encoding='utf-8', newline='')` |
| 檔案帶 **UTF-8 BOM** | Python 直接跑檔案會容忍（表面正常），但 `compile()`／`exec` 會拋 `invalid non-printable character U+FEFF` | 讀用 `utf-8-sig`、寫用 `utf-8`（不帶 BOM） |

workspace 裡 349 支腳本全掃過：1 支是 UTF-16 快照（`src/market_screen.py` 的 08-16 版參考用）、4 支帶 BOM（其中一支正是漂移比對腳本）。現在 0 語法錯誤。

**同一個陷阱在 repo 端也成立**：`docs/**` 與 `src/**`、`scripts/**` 一律用 bare LF、無 BOM。

---

## 7. 今晚用到的唯讀工具

| 工具 | 用途 | 結果 |
| --- | --- | --- |
| `_preflight_tonight.py` | 從當下 DB 重建頁面、與已驗基準逐位比對 | payload sha 相同、`public/` 零變動 |
| `_check_baseline_drift.py` | hashed 檔案漂移（路徑邏輯已修版） | 76 條目、47 對可比對、repo 0、runtime 0 |
| `_check_weekend_bind_readiness.py` | 週六 `bind_inputs` 是否綽綽有餘 | BIND READY: YES |
| `_check_og_pick_identity.py` | stage 7 的選股身分一致性 | MATCH |
| `_dryrun_independent_recompute.py` | 驗收第 10 步的獨立重算 | PASS（97 筆／72 點／權益與淨報酬逐位相同） |
| `_positive_control_new_checks.py` | 新驗收檢查的正向對照 | PASS |
| `_tonight_retry.py --check` | marker／publication／owner／catchup 判讀的唯讀診斷 | — |
| `_tonight_retry.py --run` | 繞過 `certified_for` 誤判的手動復原（認證成功才發布） | 待命 |
| `_verify_night.py` | 驗收（項數由腳本自己印出） | 已強化＋雙向測試 |
| `_fill_report_from_verify.py` | 從證據檔案機械填寫回報（不給手抄的機會） | dry-run 與寫入路徑都測過 |

**漂移腳本本身也踩過同一個坑**：原本把 `source_hashes()` 的鍵（相對 runtime scripts 目錄）當成相對 repo root 解析 → 每對都「只有一邊存在」→ 印出的「無 mismatch」其實是「沒有任何一對可比對」。修版後改讀基線裡存好的絕對路徑，才變成 47 對真可比對、0 mismatch。

---

## 8. 今晚的驗收清單（由 `_fill_report_from_verify.py` 機械填寫）

1. marker `execution_date` == 2026-11-28
2. `all_reports_receipt.ai_ledger_net` == −0.2327313409487498
3. live 帳戶 97 筆、部位 5
4. 淨報酬 −23.27%／超額 −7.51pp／MDD −36.23%
5. 影子帳 61 筆、−0.92%
6. 樣本 live 51／386；影子 33／265
7. 線上頁面出現「賣出成交那一場不算持有日」
8. 線上頁面出現「同一個引擎、同一個 100 萬口徑」
9. 線上頁面出現「386 個「部位×交易日」（51 個部位）」
10. 線上頁面 bytes == 本機頁面 bytes
11. 發布收據 verified／verified／postflight_exit=0／nightly_id 一致
12. postflight `overall_pass` 與 `completion` 都 pass
13. 歷史檔 3 列／3 個 stale／11-27 出版值 824,400.31／今日值 767,268.66
14. dashboard 不是 CRITICAL
15. 驗收腳本硬性失敗清單為空、印 ACCEPTANCE OK

---

## 9. 還沒做的事（需要明確授權，我一律不動手）

| # | 事項 | 現況 |
| --- | --- | --- |
| 1 | **影子帳特徵值口徑 B**（修資料庫三場、72 列 UPDATE） | 執行器已備妥、乾跑 0 漂移；**等一句授權**才 `--write`（一次問卷逾時自動選出的答案不算授權） |
| 2 | **凍結價格修復**（136,456 列） | 維持零寫入；視窗待指定 |
| 3 | **live 歷史檔（11-25／26／27）要不要重寫** | 現況是不重寫、頁面揭露 |
| 4 | **`daily_chain_audit` 是否排除 `watchlist.html`** | 待選 |
| 5 | **push D046～D079**（44 commits ahead） | push main 是來源對話的職責 |

---

## 更正（2026-11-28 21:05）：「205 項」是數錯的

本文原本寫「`_verify_night.py` 有 205 項檢查」。**那個數字是數錯的**，而且是我自己數錯的。

- 205 的來源：19:46 那次**發布前**乾跑的輸出裡，**訊息欄為空**的印出行數（65 OK ＋ 140 FAIL ＝ 205）。那一列剛好也是檢查的印出格式，所以被當成了「檢查總數」。
- 事實：同一次乾跑印出 **283 個檢查行**（283 ≠ 205）。205 是其中訊息為空的那部分，兩者母體不同、定義不同。
- 為什麼會錯：`check()` 的印出格式是 `名稱 / 結果 / 訊息`，訊息非空時行尾是訊息、不是結果。所以「行尾是 OK 或 FAIL」不等於「一行就是一個檢查」。

**修法不是再數一次，是讓腳本自己報數。** `_verify_night.py` 現在在結尾印出：

```
checks            : 317 hard, 1 soft, 318 total
```

報告與 runbook 引用的是**從腳本輸出讀回來的**這個數字，不再是任何人手打的數字。

今晚（2026-11-28）的項數是**實測**出來的：`_count_and_control.py` 把 marker、發布收據、postflight 收據、線上頁面、線上 JSON 全部換成「今晚預期狀態」（線上頁面與線上 JSON 都用 preflight 產物），跑完整條驗收 → **317 硬性 ＋ 1 軟性 ＝ 318 項，硬性失敗 0 項，ACCEPTANCE OK**。

這件事本身就是今晚這條命題的縮影：**「看起來對的數字」不等於「對的數字」，而能被機械重算的數字才可信。**
