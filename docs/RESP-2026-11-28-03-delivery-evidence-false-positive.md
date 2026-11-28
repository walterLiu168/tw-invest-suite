# D059：交付證據一直喊「不完整」是稽核比錯樹，不是內容壞掉

日期：2026-11-28　對象：Walter　狀態：**只診斷，未動任何程式碼**（修法列在下面，由你決定）

## 症狀

`tw-invest-suite-daily-chain-audit` 每天 06:30 回 rc=10。
每小時的 certification-catchup 守衛在 09／11／13／15／17 點記「Delivery evidence incomplete; do not report already delivered」，接著走 PUBLISH_ONLY 重發同一份認證內容（所以每兩小時就多一個 `published_commit`）。
稽核 finding 固定只有一條：`manifest missing/hash_mismatch=1`。
守衛 log 裡這句話累計 120 次，最早一次 2026-10-20 09:00，最近 8 天固定每天 5 次（09／11／13／15／17）。

## 根因（兩行程式碼的事）

`daily_chain_audit.py:416-427` 把 manifest 的每個 `gh_path` 解析成 `cfg.public_root / gh_path`（`public_root = C:\Groove-Lab`），再拿它跟 manifest 記的 sha256 比——而那個 sha256 是 `publish_manifest.py` 從**來源檔**（repo 的 `public/`）算出來的。

`news_refresh_watchlist.py`（在 `SOURCE_FILES` 裡，每 2 小時跑一次）**刻意**重寫 `C:\Groove-Lab\watchlist.html`（新聞截止日＝今天），它自己的 docstring 寫得很清楚：認證用的 `public/watchlist.html` 不動，這樣 marker 與 GitHub Pages 發布保持有效。

所以只要新聞刷新跑過，Groove-Lab 那份 watchlist.html 的雜湊就永遠不等於認證 manifest 的雜湊 → 這一條 finding 是結構性的、常駐的。

## 證據

| 項目 | 值 |
| --- | --- |
| manifest entries | 2,050 |
| 稽核算出的 hashes_bad | 1 |
| 漂移的檔 | `watchlist.html`（其餘 2,049 個全對） |
| 認證版（repo `public/`） | mtime 2026-11-27 22:57:14，sha 5787d049…，頁內「最後更新 22:52:52」 |
| Groove-Lab 直播版 | mtime 2026-11-28 10:03:17，sha ca6ba361…，頁內「最後更新 10:00:03」 |
| 內容差異 | 最後更新時間戳、新聞區塊、維持率說明文字；24 檔選股完全相同 |
| 線上 GitHub Pages | watchlist.html 顯示「最後更新 22:52:52」＝認證版（抓取確認） |
| `ai-ledger.html` | sha 與 manifest 相符，未受影響 |

時間點的巧合也對得上：守衛 10:00:06 那次之所以又變回 ALREADY_DELIVERED，是因為 10:00:01 才起跑的新聞刷新 10:03:17 才寫完，10:00:06 那一刻檔案還是舊的。這就是為什麼只有奇數小時喊「不完整」。

## 影響

對 AI 帳發布：**沒有影響**。線上的 ai-ledger.html 與 watchlist.html 都是認證版，11-27 那班的位元比對 31/31 一致。

實際造成的是三件事：
1. 每兩小時重發一次同一份認證內容 → gh-pages 每天多 5～9 個 commit，`published_commit` 每兩小時變一次（難怪難以用它判斷內容有沒有跑掉）。
2. `tw-invest-suite-daily-chain-audit` 每天回 rc=10（假的紅）。
3. manifest 雜湊檢查對 watchlist.html 這個檔形同失效 → 真的漂移時它也不會分辨。

## 三個修法（都還沒動）

1. `daily_chain_audit.py`：manifest 雜湊比對排除 `watchlist.html`（檔案數與存在性檢查保留），並註明它與 `news_refresh_watchlist.py` 的契約。runtime 與 repo 兩份今天完全一致（39,376 bytes），要改就兩份一起改；它**不在** `SOURCE_FILES`／`REPO_SOURCE_FILES` 裡 → 不影響 `source_hashes()` 閘門，也不用趕在 nightly 起跑前。
2. 或：publish 時多記一條「Groove-Lab 直播版」的雜湊，稽核兩邊都對。
3. 或：稽核改比對認證樹（repo `public/`）而不是直播樹（`C:\Groove-Lab`）。

## 為什麼我沒有直接改

這是交付安全網的一部分。把一個檢查放寬到讓紅燈變綠，正是這套 repo 明文不允許的事（「寧可建置失敗也不要靜默標錯」）；而且它與 AI 帳能不能上線無關，屬於你的決定權。

## 重現指令

```powershell
$ws='C:\Users\icemo\.minimax\sessions\mvs_d5d4478672d348c198f76ab3ba6bd348\workspace'
$env:PYTHONIOENCODING='utf-8'; $env:PYTHONUTF8='1'
Set-Location 'C:\Users\icemo\.claude\skills\tw-invest-suite\scripts'
C:\Python314\python.exe -X utf8 -c "import json;from daily_chain_audit import resolve_config, artifact_snapshot;c=resolve_config();a=artifact_snapshot(c,'2026-11-27');print(json.dumps(a['findings'],ensure_ascii=False));print(json.dumps(a['manifest'],ensure_ascii=False))"
C:\Python314\python.exe -X utf8 "$ws\_manifest_drift2.py"
C:\Python314\python.exe -X utf8 "$ws\_watchlist_drift.py"
C:\Python314\python.exe -X utf8 "$ws\_guard_stats.py"
```

## 相關

- `scripts/news_refresh_watchlist.py`（docstring 寫明契約）
- `scripts/daily_chain_audit.py:416-427`（誤判來源）
- `scripts/certification_catchup_guard.ps1`（第 57 行 `Test-Delivery` → 第 91 行 PUBLISH_ONLY 分支）
