# 今晚 23:00 的 catchup 會重跑整條 nightly：為什麼、影響多大、以及我自己推錯的兩次

日期：2026-11-28（週六，非交易日）20:40～21:00
狀態：**查核完成。未改任何 hashed 檔案**（`src/**`、`scripts/**` 一律沒動；本文件在 `docs/**`，不在 `source_hashes()` 集合內）。

---

## 0. 為什麼要寫這份

doc 21 記錄了 catchup 安全網的缺口：`certified_for()` 按**資料日**判斷，所以今晚 nightly 若在改寫 `public/` 之前失敗，catchup 不會重跑。

寫完那份之後還有一個方向沒有查：**catchup 會不會在今晚自己觸發一次重跑？** 這個問題不是假設——`nightly_health_daily.ps1` 剛好被改了，而 health-check 排程每 30 分鐘跑一次，其中一次就在 23:00。

查完的結論是：**會，而且今晚的觸發條件恰好成立。** 但它不影響今晚的交付，理由有實證。

---

## 1. 昨晚 23:00 為什麼**沒有**重跑

`runtime\scripts\nightly_health_daily.ps1` 的改動新增了一段：

```powershell
if ((Get-Date).Hour -ge 6) {
    $catchupLines = @(& C:\Python314\python.exe daily_certification_catchup.py 2>&1)
    ...
}
```

health-check 排程在 **23:00**（觸發器 `2026-09-11T23:00:00+08:00`，且從日誌看是每 30 分鐘一次：23:00、23:30、00:00、00:30…）。`Hour=23 >= 6` → **會觸發 catchup**。

但昨晚 23:00 的實錄是這樣的（`runtime\_debug\nightly_health_20261127_230002.log`）：

```
[23:00:02] [catchup] checking for an uncertified landed trading session
[23:00:02] {"target_date": "2026-11-26", "latest_data_date": "2026-11-27", "status": "WAITING_FOR_LANDED_SESSION"}
[23:00:02] [catchup] daily certification exit 0
```

**沒有重跑。** 因為 catchup 的第一道關是日期：

```python
target = expected_catchup_date()      # = expected_session(today - 1 day)
if not data_date or data_date != target or not is_session(target):
    → WAITING_FOR_LANDED_SESSION
```

昨晚 23:00：`expected_session(11-26)` = **11-26**，而 `latest_data_date()` = **11-27** → 不等 → 直接返回。

---

## 2. 今晚 23:00 為什麼**會**重跑

同一道關，今晚的算式不同：

| | 今天（today） | today − 1 | `expected_session(...)` | latest_data_date | 相等？ |
| --- | --- | --- | --- | --- | --- |
| 昨晚 23:00 | 11-27（週五） | 11-26（週四） | **11-26** | 11-27 | **否** → 什麼都不做 |
| 今晚 23:00 | 11-28（週六） | 11-27（週五） | **11-27** | 11-27 | **是** → 進入下一關 |

**而且這是實測，不是推論。** `daily_certification_catchup.py --check-only` 現在（11-28 21:02）輸出的就是：

```json
{"target_date": "2026-11-27", "latest_data_date": "2026-11-27", "status": "ALREADY_CERTIFIED"}
```

`target_date` 已經是 **2026-11-27**（昨晚 23:00 的同一支指令輸出的是 `2026-11-26`）。第一道關今晚會通過，這一點已經由程式自己確認。

（現在是 `ALREADY_CERTIFIED`，因為 marker 與 publication 都是昨晚那場，nightly_id 相同。22:58 nightly 認證完、publish 還沒發布時，這個判斷會翻成 `READY_FOR_CATCHUP`——因為 publication 仍帶著昨晚的 nightly_id。）

通過第一道關之後還有兩道：

**第二道：`certified_for(data_date)`**

```python
and publication.get("nightly_id") == marker.get("nightly_id")
and publication.get("status") == "verified"
```

23:00 這個時點：

- `marker` 已是**今晚**的 nightly（22:58 認證完成，nightly_id = 今晚的）
- `publication` 還是**昨晚**的（publish 排程 22:50 啟動，先等 nightly、再等 company-refresh 23:25 與 sync-legacy 23:30，最早 23:30 才發布）
- → 兩個 nightly_id **不相等** → `certified_for` = **False**

**第三道：`owner_running()`**

```python
def owner_running() -> bool:
    state = read_json(STATE)
    return state.get("status") == "running" and ps.owner_running(state)
```

nightly 22:58 已結束 → `state.status` 不是 `running` → **False**

→ **`READY_FOR_CATCHUP`** → 執行：

```python
result["run_daily_exit"] = run_powershell(RUN_DAILY, "-Force")
...
result["publish_exit"] = run_powershell(PUBLISH)
```

注意是 **`-Force`**：不走週六快路徑，而是完整鏈（連下載階段都跑），跑完再自己發布一次。

**所以今晚 23:00 的 catchup 會重跑一整條 nightly，這是確定的，不是假設。**

> ⚠️ **更正（2026-11-28 21:5x 實測）**：本文第 3 節說「下載階段佔約 2 小時、01:00 才會改寫 `public/`、所以不干擾今晚的交付」——**那段對 11-26 的先例成立（週四），對今晚（週六）不成立**。
> `run_daily.ps1:333,336` 的下載階段要求 `$run.trading_session` 為真，而 `pipeline_state.py:263` 的
> `trading_session = is_session(execution_day)`；23:00 的重跑 execution_day = 2026-11-28（週六）→ **False**。
> 所以第二場走的是**和排程同一條快路徑**（`bind_inputs` → render → … → all_reports），**約 40 分鐘**，
> **23:05 就會開始改寫 `public/`**，約 23:40 認證完成。
> **後果**：23:31 的排程發布（marker A）會因為 `verify_staged()` 的 SHA 不符而**失敗**；
> 然後由 catchup 在 ~23:42～23:50 發布 **marker B**（完整鏈：gh-pages → Groove-Lab → Telegram）——**今晚的交付仍然成立，只是晚約 10 分鐘，而且是由安全網送出而不是排程送出**。
> 詳見 `workspace/TONIGHT_RUNBOOK.md` 的 22:58 節。

---

## 3. 先例：這種重跑發生過，而且成功了

`runtime\_debug\stage_logs\` 裡，2026-11-27 有**兩個** nightly_id，各 66 個 stage 檔案：

| nightly_id | stage 1 開始 | stage 7 結束 | 認證 |
| --- | --- | --- | --- |
| `2ba808ea…` | 11-27 21:30（排程那場） | 11-27 22:57:50 | ✅ `complete_2ba808ea….log` 22:58:50 |
| `69980286…` | 11-27 01:05 | 11-27 03:13:43 | ✅ `complete_69980286….log` **11-27 03:14:39** |

第二場是 **11-26 深夜**的 catchup 啟動的，它跑完了全部 11 個 stage、全部 exit=0、並且**認證成功**。

**它的時間分配值得記住**：

```
stage 1  valuation       02:00:07   ← 這是「結束」時間
stage 1  finmind_maint   02:10:41
stage 1  stock_features  02:25:23
stage 1  market_screen   02:28:15
stage 1  finalize_inputs 02:29:08
stage 2  render          03:00:56
stage 3  patterns        03:07:21
stage 4  patterns_html   03:07:22
stage 5  margin_scan     03:08:26
stage 6  watchlist       03:11:21
stage 7  all_reports     03:13:43
```

valuation 的預算是 55 分鐘，而它在 02:00:07 結束 → **它大約 01:05 才開始**。也就是說 catchup 在 11-26 深夜啟動後，**先跑了約 2 小時的下載階段**，才進 stage 1。

**這是今晚的關鍵**：重跑真正開始改寫 `public/` 的時刻，比啟動時刻晚約 2 小時。

---

## 4. 對今晚五個時點的影響

| 時點 | 第二場在做什麼 | 會干擾今晚的交付嗎 |
| --- | --- | --- |
| 23:00 啟動 | 下載階段（**不寫 `public/`**） | 不會 |
| 23:30～23:45 publish | 還在下載階段 | **不會** —— publish 推的是第一場的產物 |
| 23:53 驗收（318 項） | 還在下載階段 | **不會** —— 線上與本機 `public/` 仍是第一場，位元組相同 |
| 00:05 postflight | 還在下載階段 | 不會 |
| 01:00 之後 | 進 stage 1，開始改寫 `public/` | 發布早已完成；且它用的是**同一份 DB 資料**（`data_date` 仍是 11-27），重產出的數字相同 |

**結論：不需要介入。** 不停用 health-check、不停用 catchup、不手動觸發 nightly、不重跑 publish。

**而且有一個更安全的分支**：如果今晚 nightly 22:58 還沒結束，`owner_running()` 就是 True → catchup 直接讓路（`NIGHTLY_ALREADY_RUNNING`）→ **不會重跑**。

### 4.1 就算時間對上了，publish 也推不出壞的頁面

萬一第二場在 publish 執行期間真的動到 `public/`，`publish_ghpages.py` 有一道閘門會擋住：

```python
def verify_staged(root, manifest):
    for artifact in manifest["artifacts"]:
        relative = Path(artifact["gh_path"])
        target = (root / relative).resolve()
        if not target.is_relative_to(root.resolve()):
            raise ValueError("artifact path outside release")
        if ps.sha256(target) != artifact["sha256"]:
            raise ValueError(f"staged SHA mismatch: {relative}")
```

它在 `git commit` 之後、`git push` 之前執行（`:137`）。每個 artifact 的 SHA 都必須跟認證時記錄的值逐位相符，否則 **publish 直接失敗**。

**所以最壞情況是「發布失敗」，不是「線上變成混合狀態的頁面」。** 這個差別很重要：前者 23:53 的驗收會誠實回報未通過，後者會讓一個壞掉的頁面看起來像成功的發布。

### 4.2 今晚唯一真正生效的 timeout 縮短，也是安全的
`run_daily.ps1` 被別人改過兩處，**只有兩處**在週六會生效：

| 項目 | 舊 | 新 | 昨晚實際耗時 | 餘量 |
| --- | --- | --- | --- | --- |
| stage 2 `render` | 60 分鐘 | **55 分鐘** | **26.3 分鐘** | 28.7 分鐘 |
| stage 5 `margin_scan` | 20 分鐘 | **10 分鐘** | **0.8 分鐘** | 9.2 分鐘 |

（其餘改動——新增 `stock_features` stage、`market_screen --force`、把 `stock_features` 加進 break 清單——全在被跳過的 stage 1 區塊裡，週六不執行。）

昨晚各 stage 的實際耗時（由 stage log 的 `.exit` 檔時間戳算出的**相鄰間隔**）：

```
valuation          21:51:20
finmind_maint      22:02:34  (+11.2 min)
stock_features     22:15:50  (+13.3 min)
market_screen      22:18:02  (+ 2.2 min)
finalize_inputs    22:18:56  (+ 0.9 min)
render             22:45:16  (+26.3 min)
patterns           22:51:57  (+ 6.7 min)
patterns_html      22:51:58  (+ 0.0 min)
margin_scan        22:52:47  (+ 0.8 min)
watchlist          22:57:14  (+ 4.4 min)
all_reports        22:57:50  (+ 0.6 min)
```

render 昨天只用了新預算的 **48%**。縮短 timeout 對整體 235 分鐘上限是保護，不是收緊。

### 4.3 復原路徑本身，以及它的時間估計原本是錯的

`_tonight_retry.py --run` 是今晚 nightly 失敗時的唯一路徑。之前只驗過它的 `--check` 診斷模式，
這次把 `--run` 的實作逐行讀完。它是安全的：

| 行為 | 判定 |
| --- | --- |
| 已認證時 | 什麼都不做、return 0（**冪等**） |
| `owner_alive` 時 | **拒絕啟動第二個 nightly**，return 2 |
| 兩段式 | 先週六快路徑（無 `-Force`），失敗才退回 `-Force` |
| 認證失敗 | **不發布**，return 原始 exit code |
| 認證成功 | 才跑 `publish_verified_sites.ps1`，然後再診斷一次 |

**發布路徑是完整的**（原本擔心它只發布了一半）：

```powershell
# publish_verified_sites.ps1
& powershell.exe ... -File (Join-Path $runtime 'publish_ghpages_daily.ps1')   # 推 gh-pages
& C:\Python314\python.exe -X utf8 (Join-Path $PSScriptRoot 'sync_groove_release.py')
& C:\Python314\python.exe -X utf8 '...\src\chip_push.py'
```

**但時間估計原本是錯的。** runbook 寫「22:20 開跑 → 約 23:00 完成 → 隨後自己發布 → 約 23:10 完成」。
不對：`publish_ghpages_daily.ps1` 會**先等 `company-refresh`(23:25) 與 `sync-legacy`(23:30)
兩個生產者「今天有跑過」**才發布。

所以正確的時間線是：

| 事件 | 時點 |
| --- | --- |
| 復原器的 nightly（週六快路徑） | 22:20 → **約 23:00 認證完成** |
| 復原器的 publish（等兩個生產者） | 23:00 → **23:30～23:45 發布** |
| `WaitMinutes=130` 的 deadline | 22:20 + 130 分 = **00:30**，夠用 |

**連帶修正**：驗收時點從「23:35」改成「**23:45 之後**」。23:35 填報告可能太早——
填寫器雖然會等線上追平（最多 200 秒），但若發布本身還沒完成，填出來的就是「未通過」。

> ⚠️ **再更正（2026-11-28 22:2x，實測）**：上面這段的「23:35 → 23:45 之後」是第二輪修正；
> **第三輪把它推到 23:55 之後**。原因是週六的 catchup 走快路徑（見 §3 的更正段）→
> ~23:05 就改寫 `public/` → 排程發布（marker A）SHA 不符而失敗 → 最後由 catchup 在
> **~23:42～23:50** 發出 marker B。驗收時點必須落在那次發布之後。

**復原情境下 23:00 的 catchup 也會重跑**（marker 已是今晚的、publication 還是昨晚的）。

> ⚠️ **更正**：本段原文說「它啟動的 `-Force` nightly 約 01:00 才會改寫 `public/`……所以**不干擾**」——
> **那對 11-26 的週四先例成立，對週六不成立**（`trading_session=False` → 快路徑 → ~23:05 就改寫 `public/`）。
> 復原情境有兩個分支，**兩個都安全**：

| 分支 | 23:00 的狀況 | 結果 |
| --- | --- | --- |
| **(a)** | 復原器的 nightly 在 23:00 **還沒結束** | `owner_running()` 為 True → catchup 讓路、**不重跑** → 只有復原器的發布（`publish_verified_sites.ps1` 完整鏈）在 23:30～23:45 送出 → **乾淨** |
| **(b)** | 復原器的 nightly 在 23:00 **前就結束** | catchup 啟動第二場（快路徑）→ ~23:05 改寫 `public/` → 復原器的發布在 23:30 **SHA 不符而失敗** → 改由 catchup 在 ~23:42～23:50 發出 marker B（`publish_verified_sites.ps1`）→ **交付仍成立，只是晚約 10 分鐘、由安全網送出** |

兩個分支的發布都用 `publish_verified_sites.ps1`（gh-pages → Groove-Lab → Telegram 完整鏈），
所以**不會出現「只送出半條發布鏈」的情況**。

**唯一要做的是觀察**，確認兩件事：

1. 第二場確實啟動了（`stage_logs\` 出現第二個 nightly_id）；
2. 第二場的 7 個 stage exit 是否全 0（**不是**「它進 stage 1 的時間晚於 publish」——那個判準是週四的舊想法）。

這兩件事已寫進 `TONIGHT_RUNBOOK.md` 的 22:58 與 23:35 兩節。

---

## 5. 為什麼這件事值得單獨寫一份

因為它把 doc 21 的缺口從「理論上可能」變成「**今晚會實際發生，但因為時序而無害**」。

doc 21 說的是：catchup 不會救「nightly 在改寫 `public/` 之前就失敗」的情況。

本文件說的是：catchup 在另一個條件下（認證成功但尚未發布）會**主動重跑**，而這個條件今晚恰好成立——**並且這個重跑本身不是 bug，是它的設計**（它的用途是「昨晚的認證還在，但沒發布出去」）。

兩個條件都是 `certified_for()` 這一個函式表達的，它同時有「太寬」和「太窄」兩面：

| 情況 | `certified_for` | 結果 |
| --- | --- | --- |
| 今晚 nightly 成功、還沒發布 | **False**（publication 還是舊的） | **過度寬鬆** → 會重跑 |
| 今晚 nightly 失敗、昨晚認證還完整 | **True** | **過度窄** → 不重跑 |

**同一個判斷，同一個方向相反的兩個錯誤。** 這是 `certified_for()` 真正該被改掉的地方——它應該看**執行日**與**發布狀態**，而不是只看資料日。

---

## 6. 我自己在這次推演裡犯的兩個錯

誠實記錄，因為這兩個錯如果沒被抓到，結論會完全相反。

### 6.1 腳本只印時間不印日期

我第一版的 stage 耗時腳本用 `%H:%M:%S` 印時間戳，於是我把第二場讀成「11-28 凌晨 01:05～03:13」，並据此推論「昨晚 23:00 的 catchup 啟動了它、跑了 4 小時」。

**這個推論是錯的。** 第二場實際是 **11-27 01:05～03:13**（11-27 凌晨），也就是 **11-26 深夜**啟動的。檔名日期前綴 `20261127` 本來就在提示我，只是我沒印出來。

改用 `%Y-%m-%d %H:%M:%S` 重跑之後，時間線立刻清楚了。**lesson：一個時間戳沒有日期，它就不是證據。**

### 6.2 先下結論再找機制

我在看到第二場的 stage 檔名日期是 `20261127` 之後，仍然先入為主地認為「昨晚 23:00 的 catchup 啟動的」，直到去讀 `nightly_health_20261127_230002.log` 才發現昨晚那次是 `WAITING_FOR_LANDED_SESSION`。

**這是方向性的錯**：我先有了「catchup 會在昨晚 23:00 重跑」的假設，然後去 stage_logs 找符合的證據。真正該做的是先讀那個時間點自己的日誌——它就在 `_debug` 裡，一行就說明了。

**lesson：想知道「X 時刻發生了什麼」，先找那個時刻自己的日誌，不要從別的時間點的殘跡反推。**

兩個錯都被同一件事抓住：**去看原始日誌，而不是從推論繼續推論。**

---

## 7. 這一輪沒有解決的（維持原狀）

- 影子帳口徑 B、凍結價格修復、live 歷史檔重寫、`daily_chain_audit` 排除 `watchlist.html`：全部維持原狀，等明確授權。
- `certified_for()` 的「過寬／過窄」問題：**只記錄，不改**。它在 `daily_certification_catchup.py` 裡，是 hashed 檔案，21:30 之後不得動；而且今晚 21:30 前改它會直接影響今晚的 source hash 閘門。**這是明天的工作。**
- D046～doc 23 未 push；push main 是來源對話的職責。

---

## 8. 今晚實測（22:46）：第二場是 22:30 啟動的，而且今晚有**兩個發布者**

> 這是今晚第 7 次推翻自己的時間軸模型。前 6 次記在 §3 與 §6 裡；這一次的原因是**我漏列了一個排程**。

### 8.1 啟動者不是每小時的 catchup 排程

我先前算的是「23:00 的每小時 catchup 會重跑」。實測：**22:30 就重跑了**。

| 發現 | 證據 |
| --- | --- |
| `tw-invest-suite-nightly-health` 排程在 **22:30:30** 觸發（trigger：每天 02:30／04:00／06:00／22:30） | `Get-ScheduledTaskInfo` → LastRunTime 22:30:30、rc=267014（執行中） |
| 那支排程的腳本在 **hour ≥ 6** 時會**直接呼叫** `daily_certification_catchup.py` | `nightly_health_daily.ps1:35-46` |
| 22:30 的 catchup 看到「marker 已是今晚的、publication 還是昨晚的」→ `certified_for` False → 執行 `run_daily.ps1 -Force` | `nightly_health_20261128_223001.log` → `[catchup] checking for an uncertified landed trading session` |
| 第二場真的起來了 | stage log 出現第二個 nightly_id `0c5e416852c642a2abb99f5e5a78a4a7`：22:30:04 啟動、22:31:00 stage1 exit=0 |

**為什麼我先前沒看到它**：我只列了六個排程（certification-catchup／daily-report／market-screen／postflight／publish／sync-legacy），**漏了 `nightly-health`**。而 `nightly-health` 正是「上游晚到時自動重跑 certified nightly，成功後才 publish」那一支——**它是今晚第三個發布相關的排程**，也是唯一一個會在**別的排程窗口裡**啟動 nightly 的排程。

**同一個 catchup 程式有兩個入口**：每小時的排程（23:00）與 nightly-health 排程內的直接呼叫（22:30／02:30／04:00／06:00）。22:30 那次先跑，所以 23:00 的每小時 catchup 只會看到 `NIGHTLY_ALREADY_RUNNING` 而讓路（22:46 實測：`{"status": "NIGHTLY_ALREADY_RUNNING"}`）→ **今晚不會有第三場**。

### 8.2 修正後的時間軸

| 時點 | 事件 | 結果 |
| --- | --- | --- |
| 22:09:55 | 第一場（nightly A `f9c831ba…`）認證完成 | marker A 寫入 |
| **22:30:04** | **第二場（nightly B `0c5e4168…`）由 nightly-health→catchup 啟動**（週六快路徑） | ~22:31 起改寫 `public/` |
| 22:50:50 | publish 排程啟動 → 等 company-refresh 23:25／sync-legacy 23:30 | 等著（**它不等第二場**） |
| ~23:10 | 第二場認證完成 | marker B 寫入 |
| ~23:10 | catchup 自己的發布啟動 → 同樣等 23:25／23:30 | 等著 |
| 23:00 | 每小時的 catchup 排程 → `owner_running()` True → 讓路 | 不會有第三場 |
| **~23:31** | **兩個發布者同時推 marker B** | 一個成功、一個被 git 拒 |
| 23:55～00:05 | 驗收 | |

### 8.3 「排程發布預期會失敗（SHA 不符）」這個預期也要改

我先前假定排程那一場會拿到 marker A、然後因為第二場改寫了 `public/` 而 SHA 不符。**錯在時序**：marker 是在**等待之後**才讀的（`publish_ghpages_daily.ps1:45` → `publish_ghpages.py:121` `verify_marker()`）。23:31 它讀到的是 **marker B**，而 `public/` 也是第二場寫的 → **SHA 對得上 → 排程那一場會成功**。

### 8.4 兩個發布者同時推，會不會壞掉？

不會。四個理由（都讀過程式碼，不是推論）：

1. **內容相同**：兩邊推的都是 marker B 的 artifacts，不存在「A 推舊的、B 推新的」。
2. **互相隔離**：兩個 `prepare_site` 各自在 `mkdtemp` 出來的暫存目錄（`publish_ghpages.py:122`）。
3. **輸的推不上去**：git 拒絕 non-fast-forward → 遠端內容不受影響；它寫的收據是 `status=failed`（`publish_ghpages.py:179` 的 except 路徑）。
4. **最後寫收據的是勝者**：勝者 push 之後還要跑 remote_verify（最多 10×30 秒，`publish_ghpages.py:141-148`）→ postflight（`:152`）→ dashboard（`:154`）→ 第二次 push（`:163`）→ **最後才寫 `status=verified`**（`:176`）。輸者在 push 被拒的那一刻就寫了 failed，早於勝者 → 收據最後是 verified。

**殘餘風險**：若輸的那個 push 發生得比勝者最後一次寫收據還晚，收據會停在 failed。修法是 `_tonight_retry.py --run`（已認證但未發布 → **只發布、不重跑 nightly**）。

### 8.5 新的頭號風險：23:00 的 canonical 刷新會重寫最近 30 個交易日

`tw-invest-suite-finmind-download`（AI-Telegram 專案）在 23:00 會切到 **canonical** 模式：
`run_finmind_daily.py:124` → `_select_phases("auto")` 在 22:00 之後回 `["canonical"]` → `_fetch_today.py --phase canonical --refresh-existing --refresh-lookback-sessions 30`。

而帳本讀的就是那批資料：

| 表 | 帳本怎麼用 | 位置 |
| --- | --- | --- |
| `daily_data2_full` | 成交價（Open／Close）、流通股本 | `ai_ledger.py:441-449`、`:1419-1423` |
| `finmind_taiwan_margin_maintenance` | 130% 硬規則的危險名單 | `ai_ledger.py:420-421` |

**為什麼這會影響驗收**：`_verify_night.py` 第 10 節會**從資料庫獨立重算**（`_ledger_recompute.py`），價格容差 1e-6、淨報酬容差 1e-9。第二場在 **22:31～22:58** 讀完價格，驗收在 **23:55** 重算——中間 23:00 的刷新若改到任何一格價格或維持率，`local fills are database prices`／`equity curve replays`／`net return replays` 三條就會**硬性失敗**，而那個失敗跟發布本身無關。

**證據**：19:00 那輪（phase=price）對 11-27 的輸出是 `downloaded_tickers=0 affected_rows=0`——寫入器在資料已完整時是冪等的。所以「值不變」是合理預期，**但必須量，不能信**。

量測工具：`_snapshot_ledger_inputs.py`（對五張表取**值欄位**雜湊；`finmind_taiwan_margin_maintenance` 排除 `id`／`fetched_at`，因為刷新必然會動它但值可能沒動）。基準（22:37／22:52／22:55 三次全同）：

| 表 | 值欄位 sha256 |
| --- | --- |
| `daily_data2_full`（Date ≥ 11-25，5,889 列／35 欄） | `300e2179b969…` |
| `finmind_taiwan_margin_maintenance`（6,181 列／8 欄） | `19ab96a97fc9…` |
| `market_screen_picks`（1,416 列） | `b0973ed704a8…` |
| `market_screen_runs`（59 列） | `4fcb0be39ec8…` |
| `daily_data`（2026-10-01 起的群組計數） | `cfc3f82f6ae5…` |

23:30 刷新結束後重拍比對：**值沒動** → 驗收一定對得上；**值動了** → 驗收會如實報未通過（不是假紅），屆時的選項是「照實報」或「重跑一場 nightly 讓產物與新 DB 一致（需授權）」。

### 8.6 這一節帶出的明天工作項

1. **`certified_for()` 的過寬要修成「看執行日與發布狀態」**：它讓 22:30 的 catchup 在「已認證、未發布」時**重跑了整條 nightly**（40 分鐘），而真正缺的只是「推上去」那一步。今晚這是冗餘但無害（兩場產物一致），但它浪費 40 分鐘並製造雙發布者。
2. **`nightly-health` 排程要進「發布相關排程」清單**：任何只列部分排程的檢查都會漏掉它——今晚我就漏了。
3. **發布要有互斥**：兩個發布者同時推同一份內容，靠的是「輸的會被 git 拒、而勝者最後寫收據」這個巧合，而不是設計。應該有 lock。
4. **認證與驗收之間的上游寫入要納入**：帳本的輸入表（`daily_data2_full`／`finmind_taiwan_margin_maintenance`）在 23:00 會被另一個專案改寫，這個跨專案耦合目前沒有任何一道閘門看得到。
