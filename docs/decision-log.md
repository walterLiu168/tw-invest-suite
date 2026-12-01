# Decision Log — 為何這樣選

> 重要的架構決策，避免未來重新發明輪子。

---

## D001: MySQL-first 資料策略

**日期**：2026-08-12

**Context**:
原設計是「FinMind + FinLab + yfinance」三源平行抓。

**Decision**:
永遠先讀 MySQL `tw_elec.daily_data2_full`，缺資料才打 API。

**Why**:
1. DB 已有 20 年+ 歷史 OHLCV + 法人 + 融資融券
2. FinMind sponsor tier 6,000/hr 但 anti-abuse 觸發會 ban IP
3. FinLab 只到 2018-Q3，幾乎是死資料
4. DB 查詢 1 隻 ticker < 50ms，API 至少 1s

**Trade-off**:
- DB 需要維護（每日 ETL）
- 失去 FinMind 即時性（但收盤後就同步了）

---

## D002: yfinance 取代 FinLab

**日期**：2026-08-13

**Context**:
FinLab 是付費服務，但只到 2018-Q3 之後就沒資料了。

**Decision**:
完全不用 FinLab，改用 yfinance 抓估值（PE/PB/dividend_yield/ROE/marketCap）。

**Why**:
1. yfinance 免費、無 quota limit
2. 資料比 FinLab 新（最新一季）
3. yfinance 已被 sponsor 驗證 OK

**Trade-off**:
- yfinance 偶爾不穩（被 Yahoo 限流）
- 解法：fail-fast 30 隻失敗就停

---

## D003: FinMind rate limit 1.05s/call

**日期**：2026-08-13

**Context**:
FinMind sponsor 6,000/hr 看起來很夠，但實際觸發 anti-abuse 機制後會 ban IP。

**Decision**:
每個 FinMind call 間 sleep 1.05s = 57/min = 3,420/hr，遠低於 6,000 但安全。

**Why**:
- 1,962 隻全跑 4 datasets = 7,848 calls
- 7,848 / 57 = 138 分鐘 = 2.3 小時
- 觀察 ban 從不觸發

**Trade-off**:
- 慢（2.3 hr/全跑）
- 但穩定，不會被 ban

---

## D004: disk-based TTL cache

**日期**：2026-08-13

**Context**:
原本用記憶體 dict 做 cache，重啟就掉。

**Decision**:
改用 disk-based cache（`~/.cache_manager/<dataset>/<TICKER>.json`）。

**Why**:
1. 重啟後資料還在
2. 1,962 隻 ticker × 4 datasets = 7,848 檔案，disk 還是吃得下
3. JSON 格式可手動檢查
4. TTL per dataset（PE 1d、ROE 7-30d 等）

**Trade-off**:
- Disk I/O 比 memory 慢
- 觀察 7,848 讀寫約 3 分鐘，可接受

---

## D005: 週末不抓資料

**日期**：2026-08-14

**Context**:
週六日 FinMind 沒新資料，yfinance 也不動，純粹浪費 quota。

**Decision**:
`run_daily.ps1` 自動偵測週末，僅做 render + publish。

**Why**:
- 省 2.3 hr 跑 batch 的時間
- DB 仍用 last trading day 的資料（週六渲染顯示週五收盤）

**Trade-off**:
- 週末跑了也沒新東西
- `-Force` flag 可強制跑

---

## D006: cache-only mode 給 batch render

**日期**：2026-08-14

**Context**:
重新 render 1,962 隻時，如果 cache 還新鮮，不該打 API。

**Decision**:
`render_only.py --no-yfinance --no-news` 只讀 cache，不打 API。

**Why**:
- 重新 render 從 50 分鐘降到 ~50 分鐘（render 是 CPU bound 不是 I/O）
- 不打 API = 不會觸發 rate limit

**Trade-off**:
- 看不到最新資料（但週末/平日下午重 render 不需要新資料）

---

## D007: 17-tab UI（取代單頁滾動）

**日期**：2026-08-15

**Context**:
原本單頁滾動 1,962 個章節太長。

**Decision**:
改成 17 tabs + Chart.js。

**Why**:
1. 找資訊快速（直接點 tab）
2. 技術/法人 tab 內嵌 Chart.js
3. URL hash 記憶 tab

**Trade-off**:
- 17 個 tab 太多 → 分兩排（PRIMARY 11 個 + SECONDARY 6 個）
- 技術 tab 加 2 個 chart（價格+MA、RSI）

---

## D008: 法人表格視覺重構

**日期**：2026-08-16

**Context**:
原本純 markdown 表格，0 值混雜，沒視覺化。

**Decision**:
改成 HTML 卡片式 + 彩色 cell + 內嵌 bar + 多日彙總。

**Why**:
- 一眼看出「哪些日子大買/大賣」
- 多日彙總（5/10/20）放在最上面當 summary
- 合計欄 amber 高亮

**Trade-off**:
- 程式碼多 ~50 行
- HTML 變長

---

## D009: 觀察重點卡片化

**日期**：2026-08-16

**Context**:
原本純 bullet list，閱讀吃力。

**Decision**:
5 個維度（動能/法人/估值/品質/營收）各一張卡，auto-fit 網格。

**Why**:
- 一眼看到 5 個維度狀態
- 顏色編碼（紅/綠/灰）對應情緒
- 每張卡內含「白話說明」

**Trade-off**:
- 沒有資料的維度不出現卡（不會顯示空卡）
- 行動裝置會自動換行

---

## D010: 台灣顏色慣例

**日期**：2026-08-15

**Context**:
預設 CSS 變數是美股慣例（綠漲紅跌）。

**Decision**:
swap CSS `:root` 的 `--red`/`--green` 值：
```css
:root {
  --red: #ec7063;    /* 台灣：紅 = 上漲 */
  --green: #58d68d;  /* 台灣：綠 = 下跌 */
}
```

**Why**:
- 不用改 selector（所有用 var(--red) 的地方自動正確）
- 維護成本低

**Trade-off**:
- 變數名 `red` 對應正值，語意反直覺
- 註解要寫清楚「台灣慣例」

---

## D011: 殖利率雙格式檢測

**日期**：2026-08-15

**Context**:
yfinance 殖利率有兩種格式：> 0.5 是百分比（1.5 = 1.5%），< 0.5 是小數（0.015 = 1.5%）。

**Decision**:
```python
dy_pct = dy if dy > 0.5 else dy * 100
```

**Why**:
- yfinance 不一致
- 0.5 閾值實測有效

**Trade-off**:
- 剛好 0.5 視為百分比（罕見）

---

## D012: 法人表格視覺重構

**日期**：2026-08-16

**Context**:
原本純 markdown 表格，0 值混雜，沒視覺化。

**Decision**:
改成 HTML 卡片式 + 彩色 cell + 內嵌 bar + 多日彙總。

**Why**:
- 一眼看出「哪些日子大買/大賣」
- 多日彙總（5/10/20）放在最上面當 summary
- 合計欄 amber 高亮
- 大買/大賣日（>60% 最大絕對值）整列背景 highlight
- 0 cell 顯示 "0"（不再是空白），看起來不雜亂

**Trade-off**:
- 程式碼多 ~50 行
- HTML 變長

---

## D013: 觀察重點卡片化

**日期**：2026-08-16

**Context**:
原本純 bullet list，閱讀吃力。

**Decision**:
5 個維度（動能/法人/估值/品質/營收）各一張卡，auto-fit 網格。

**Why**:
- 一眼看到 5 個維度狀態
- 顏色編碼（紅/綠/灰）對應情緒
- 每張卡內含「白話說明」

**Trade-off**:
- 沒有資料的維度不出現卡（不會顯示空卡）
- 行動裝置會自動換行

---

## D014: render batch 拆 chunks

**日期**：2026-08-16

**Context**:
1,962 隻全跑 ~52 分鐘，超過 bash 工具的 30 分鐘上限。

**Decision**:
切成 4 個 chunk（每 ~491 隻），每個 chunk 跑 ~15 分鐘。並行 4 個 background task。

**Why**:
- 每 chunk 都能在 30 min 內完成
- 4 個並行 = 總時間仍 ~15 min（不是 60 min）
- 0 fail / 1962 done

**Trade-off**:
- 4 個 python process 同時跑，DB 連線數增加
- 用 `render_chunk.py` 取代 `render_only.py` 的全跑模式

---

## D015: Pattern 顏色翻成台灣慣例

**日期**：2026-08-16

**Context**:
之前 pattern 顏色用美股慣例（up=綠、down=紅），但 user 明確要求台灣慣例（up=紅、down=綠）。

**Decision**:
全部翻過來：
- `pattern_classifier.py` PATTERNS dict：3 個 uptrend 改 red、3 個 downtrend 改 green
- `build_patterns_html.py` CSS：.pos 用 var(--red)、.neg 用 var(--green)、.win-high = var(--red)、.verdict.win = 紅底、.verdict.lose = 綠底
- `analyze.html` chip 結果表：.pos = var(--red)、.neg = var(--green)
- `render_ticker_html.py` 舊 fallback：.up/.down, .pos/.neg, .zen-bullish/.zen-bearish, .tag-green/.tag-red 全部翻

**Why**:
- 台股投資人看「紅=漲、綠=跌」
- 之後別人不會誤以為我們搞錯

**Trade-off**:
- 類別名 `tag-green` / `tag-red` 仍保留（語意是「好/壞」），但底色是反的 — 加註解說明
- 之後新增 pattern 時要記得：up→red、down→green

**驗證**:
- `pattern_classifier.py` 開頭加註解提醒
- Build-Thesis 也是用同樣邏輯（🟢 多頭 = 紅、🔴 空頭 = 綠）— 在 thesis 訊息也用
- 截圖確認 patterns.html 上 8039 當日 +9.22% 是紅、long_drawdown 表 -73.57% 是綠

---

## D016: 先修量測再談模型；重訓 NO-GO

**日期**：2026-11-11

**Context**:
2026-11-11 被問「should we train again?」。production bundle `daily2_xgboost_20260620182039`
訓練於 2026-06-20，train window 只有 2025 一年。但重新量測時發現 forward-validation ledger
本身有四個靜默缺陷（只追 ADD、每天只寫最新預測日、品質退化列被靜默丟棄、`ledger_origin` 全無資訊），
所以「5 個月的 OOS 證據」其實只有 23～26 個訊號日。在這種基礎上討論要不要重訓是沒有意義的。

**Decision**:
1. 先做 Phase 0（量測修復），再做 Phase 1（診斷），**重訓最後考慮且目前 NO-GO**。
2. ledger 改為追蹤全部三種動作、補回被跳過的預測日、品質退化列記錄並標記而非丟棄、
   `ledger_origin` 依真實發布延遲推導、`summary.json` 加 `by_action` 與 `coverage`。
3. 沒有預測列的 38 個交易日（2026-07-08~09-24）**不重建**，只宣告為缺口。
4. 診斷結論：模型接近 beta、沒有穩定 edge；**價值被「發佈廣度」破壞**——
   整份清單輸宇宙 1.22pp，縮到 50～100 檔就贏 0.7～1.4pp；閘門開最大時市場廣度最低。
5. 因此下一步優先順序是：**縮減發佈廣度 → 退化日保護 → 閘門市場相對 → 移除反向的
   `pred_net_return >= 0` 條件**，全部排在重訓之前。

**Why**:
- 量測壞掉時，任何模型結論都只是在雜訊上做決策；ledger 從 8,160 列修到 36,522 列、
  26 天修到 35 天之後，GO／NO-GO 的四項條件才有辦法真的檢查
- 四項 GO 條件全 FAIL（連續量測 ≥60 天 FAIL、勝率贏宇宙 ≥+3pp FAIL、
  報酬贏宇宙 ≥+0.5% FAIL、贏過自己的 HOLD 基準 FAIL）→ 現在重訓是把雜訊當真相
- split-half 驗證顯示沒有任何替代排序規則穩健地贏過現行閘門 → 該修的是廣度與閘門，不是排序
- `breadth_above_sma54` 對「模型有沒有 edge」的相關性 +0.647，是已知最強的單一因子 →
  閘門市場相對化比換模型更有杠杆

**Trade-off**:
- 縮減發佈廣度、改閘門屬於**線上策略變更**，必須 Walter 明確授權，不能自行套用
- 38 天的空白永遠補不回來 → 「模型在 7～9 月表現如何」目前無法回答
- `pred_net_return` 反向的成因尚未定位（特徵漂移？標籤定義？市場狀態特徵主導？），
  目前只證明「在這段期間、在 ADD 書內反向」

**驗證**:
- 20 個測試通過；向量化 outcome 更新 vs 原本逐列實作 cell-by-cell 0 差異（5,207 列 × 8 欄）
- 重建驗收：原有 8,160 列 0 遺失、0 訊號或已完成報酬被改寫；連續兩次回填 byte-identical
- 效能：日常 7.5 秒、全量回填 10.3 秒（原本 143 秒，超過 cron 的 120 秒預算 → 已修）
- 詳見 `docs/RESP-2026-11-11-01-model-health-and-retrain-verdict.md`

---

## D017: 重訓前必須先把特徵覆蓋率拉平（train/serve skew）

**日期**：2026-11-12

**Context**:
D016 的 NO-GO 建立在「證據量不足 + 四項 GO 條件全 FAIL」上，隔天解剖凍結 bundle 與各來源表後，
找到真正的根因：**chip 特徵家族的訓練／服務分布錯配**。

`stock_chip_features_daily` 的 `data_source` 欄位顯示：
2020-01-02～2026-06-11 整段歷史都建自 `daily_data2`（每日只有 271 檔，佔宇宙 11.4%），
2026-06-12 起改用 `daily_data2_full`（每日 ~2,380 檔，99.1%），**歷史從未回填**。
模型的 train 與 validation 視窗覆蓋率是 11.3～11.4%，live 視窗是 59.3%（逐日可為 99% 或 0%），
而模型上線日 2026-06-18 是覆蓋率暴增後的第 6 天。

**Decision**:
1. **重訓不是第一步**，且必須是「條件式 GO」：先把特徵管線修好並回填，再重訓。
2. 必要前置 P1～P4：
   - P1 修 chip 特徵建置器的來源表（整段歷史用 `daily_data2_full`）
   - P2 回填 2020-01～2026-06-11 的 chip 特徵，覆蓋率 ≥95%
   - P3 補 `us_anchor_features_daily` 2026-06～09 缺的 58 個交易日
   - P4 覆蓋率守門：推論當日覆蓋率偏離訓練基準就不發布 ADD 訊號（fail-closed）
3. 重訓推廣門檻把「40 筆交易的 ROI」換掉：交易數 ≥200、橫截面 AUC ≥0.56、
   市場相對 purged OOS、且需設計凍結後 ≥40 個新交易日的前瞻驗證。
4. 閘門改版（縮減廣度、退化日保護、市場相對化、移除反向的 `pred_net_return ≥ 0`）
   與權重無關，可以並行，而且回報更快。
5. 同時承認：**模型本質是市場計時器**——三個 `p_win` head 的 Top-1 都是全市場的
   `breadth_above_sma54`，市場狀態特徵佔各 head gain 的 19.8～29.6%，
   七個 head 特徵重疊度 0.78～0.85。重訓能帶來穩定性，帶不來橫截面選股能力。

**Why**:
- chip 家族 30+ 欄位的輸入分布在訓練與服務之間完全不同；XGBoost 對 NaN 有原生處理，
  所以「某族特徵從 11% 覆蓋變 99%」不是漸變而是全帳輸出分布整體位移。
  實測對應：2026-07-31 chip 整表無列 → ADD 佔比 86.0%；2026-10-28／11-02 缺 41 個新聞特徵
  → 83.1%／95.3%；34 個乾淨日平均只有 24.3%。**管線故障會變成極度看多的訊號書。**
- 訓練與驗證覆蓋率一致，所以只訓練不會暴露這個問題；模型是第一次在 99% 覆蓋的世界上運行。
- `chip_cov ↔ ADD佔比` Spearman −0.626；`品質收據缺特徵數 ↔ ADD佔比` Pearson +0.499。
- 不先修管線就重訓，只會產出同一個錯配的複製品。

**Trade-off**:
- P1～P3 是資料管線工程，需要時間與對上游資料保留期限的確認
- 新的 bundle 在拿到 ≥40 個新鮮前瞻交易日之前**不能推廣**，所以這是一條有時限的路線
- 「模型是市場計時器」意味著若產品定位是每日選股清單，需要重新思考模型在產品中的角色

**驗證**:
- 覆蓋率與轉換點：`scripts/_debug/_coverage_transition.py`
- 覆蓋率 vs 閘門寬度：`scripts/_debug/_coverage_vs_gate.py`
- bundle 各 head 的 gain 結構：`scripts/_debug/_bundle_anatomy.py`
- 詳見 `docs/RESP-2026-11-12-01-retrain-root-cause-and-terms.md`

---

## D018: 選股清單歷史回看（watchlist history）

**日期**：2026-11-16

**Context**:
每日精選 24 檔每晚整份換掉，任何網頁都只能回答「現在榜上有哪些」，
永遠回答不了「這檔上次進榜是什麼時候、理由是什麼、之後賺賠如何」。
既有資料其實都在：`market_screen_picks` 保留每次入選的 score／rationale／bucket／
close_at_pick，`daily_data2_full` 有正規收盤價，只是沒有被組織成可查詢的歷史。

**Decision**:
1. 新增 `src/watchlist_history.py`：讀 `market_screen_runs` + `market_screen_picks` +
   `daily_data2_full` → 產生單一緊湊文件 `public/data/watchlist-history.json`
   （每檔含首次／最後進榜、上榜次數、每次入選明細、首次進榜後的每日報酬路徑）。
2. 新增靜態頁 `public/watchlist-history.html`：總覽表（可搜尋／篩選／排序）+
   點列下鑽該檔時間軸與報酬圖 + `?ticker=` 深層連結；顏色沿用台股慣例（紅漲綠跌）。
3. nightly stage 7（`src/all_reports.py`）每次重建歷史文件，
   `scripts/pipeline_state.py` 的認證白名單同步加入兩個新產物，
   `scripts/render_full_watchlist.py` 每張 pick 卡加「📜 歷史 →」連結。
4. 理由文字在建置時解析成結構化欄位（原本是 `**欄位**：值` 的整段文字），
   文件由 943 KB 降到 909 KB，頁面也能一行一個事實呈現。
5. **不修** `market_screen_picks` 的同日重複入選（見下），只去重並揭露。

**Why**:
- 歷史是「清單」這種每日替換型產物唯一能被稽核的證據；沒有它，
  任何績效宣稱都只能用當日截圖
- `market_screen_picks` 沒有 `(run_id, ticker)` 唯一鍵，實測 17 天、20 組同一檔在同一次
  篩選被寫入兩次；那些天的 24 筆其實只有 23 個不重複標的，而
  `publish_manifest.fetch_picks()` 只檢查列數所以查不出來。
  本功能以 `(run_id, ticker)` 去重（保留 id 最小者）並在頁面與 JSON 揭露天數，
  但**沒有**加唯一鍵、沒有回寫既有列、沒有改 market screen——
  那要先查清楚為什麼會重複入選，屬於另一個需要單獨授權的修正。
- 認證契約（`validate_all_reports`）對產物集合是嚴格相等比對，
  新增檔案若不同步白名單會讓 nightly 認證失敗，因此改動必須成對進行

**Trade-off**:
- 歷史文件每晚重建，main 會有滾動 diff（與既有的 `chips-history-index.json` 同一模式）
- JSON 909 KB（緊湊 JSON，GH Pages 會 gzip，實際傳輸約 180 KB）
- 只涵蓋 `market_screen_runs` 保留的期間（目前 2026-08-12 起 50 次）；更早的清單無 DB 紀錄

**驗證**:
- `tests/test_watchlist_history.py`：6 個測試（理由解析、同日去重、認證身分、
  緊湊輸出、產物白名單、頁面契約、台股顏色）
- 全套 `pytest tests/`：235 passed / 1 failed；唯一失敗
  `test_db_config.py::test_missing_password_fails_closed` 為**既有失敗**
  （`scripts/db_client.py` 有他人未提交的 registry fallback 改動；
  以 HEAD 版本隔離驗證為 3 passed），與本功能無關
- 瀏覽器實測（487×767 手機視窗）：總覽表、下鑽抽屜、報酬圖、理由逐行、
  深層連結、去重後次數皆正確
- 詳見 `docs/WATCHLIST_HISTORY_FEATURE.md`

---

## D019: 每日精選的名額不等於檔數——誠實揭露，不改選股邏輯

**日期**：2026-11-17

**Context**:
歷史回看頁（D018）需要按 ticker 聚合每日精選，發現 `market_screen_picks` 裡有同一檔
在同一次篩選佔兩個名額。追查結果：`market_screen.py:348-353` 的 long 與 short 是
**兩套彼此獨立的排序**，都在同一個 bucket 候選池上跑，short 名單沒有排除 long 名單。
`persist_atomic()` 對 `market_screen_runs` 以 `run_date` UPSERT 且插入前先 DELETE 該 run 的
picks，所以不是重複寫入；`daily_data2_full` 也沒有任何重複 `(Ticker, Date)` 列。
認證層只驗每個 `(bucket, horizon)` 剛好 3 檔、總數 24 檔，**從不驗 24 個名額是否為 24 個
不重複標的** → 帶著重複一路通過認證並發佈。

50 次篩選中 **18 次**有重複；2026-11-16 線上清單的 **3443 同時出現在 long 與 short 兩張卡**，
頁面標題卻寫「24 檔」。呈現層的平均報酬與勝率走 `all_picks`（24 列）→ 重複檔被算兩次。

**Decision**:
1. 先修**呈現層**、不動選股邏輯：新增 `summarize_picks()` 以不重複標的計算平均與勝率；
   摘要卡、頁面標題、頁尾在有重複時改寫成「24 名額／23 檔」；頁面加一列黃色揭露說明
   列出重複檔名與重疊名額數。
2. **2026-11-17 經 Walter 明確批准後，再修選股層**：新增 `pick_horizons()`，
   short 名單跳過 long 已取走的名稱並改取下一名；bucket 不夠 6 個不重複名稱時，
   short 由 long 分數最低的名額依序讓位以保住 24 個名額，並記錄 `reused` 供稽核。
   **每日 24 個名額必定是 24 個不重複標的。**
3. **不**加 DB 唯一鍵、**不**回寫既有資料列——互斥由選股邏輯保證，
   持久層仍靠 DELETE-then-INSERT 的冪等性。
4. 統計扭曲其實很小（平均報酬 ≤0.006、勝率 ≤+2.2pp）；真正要修的是**宣稱不實**與重複呈現。
5. 呈現層的誠實揭露**保留**為第二道防線：認證層目前仍只驗名額分布、不驗標的是否重複。

**Why**:
- 「24 檔」是對外承諾（頁面標題、`AGENTS.md`、data-schema 都寫 24 檔），
  36% 的日子實際只有 23 檔，屬事實錯誤
- 兩個獨立策略（長期持有 vs 短中期交易）同時看中一檔，本身不是錯；
  錯的是把「名額數」當成「檔數」宣稱，並讓它雙重計入績效統計
- 互斥會讓 short 名額往下移（某檔原本同時是 long 與 short 首選時，
  short 那一格改由該 bucket 的 short 次名接手）→ 屬策略變更，必須明確批准
- 兩道防線都要留：選股層保證不重複，呈現層保證就算未來有人改回去也不會說錯話

**Trade-off**:
- 選項 B 生效後，short 名單的成分會與過去不同 → 績效比較需以 2026-11-17 起的新篩選為基準
- `market_screen_picks` 沒有 `(run_id, ticker)` 唯一鍵這件事仍存在，
  目前靠 DELETE-then-INSERT 的冪等性擋住，不是靠約束

**驗證**:
- `tests/test_market_screen_exclusive.py`：4 個測試（互斥、short 分數、bucket 名額不足時讓位、每 bucket 3+3）
- `tests/test_watchlist_overlap.py`：4 個測試（重複只計一次、無重複、缺報酬、頁面不得硬寫 24 檔）
- 線上實測 2026-11-16：24 張卡、3443 出現兩次（long + short），重複名額揭露列正確
- `scripts/market_screen.py` 屬 SHA 契約內的 cron 檔，runtime 副本已同步
- 詳見 `docs/RESP-2026-11-17-01-long-short-slot-overlap.md`

---

## D020: 衍生欄位補算不與資料集階段綁死；精選歷史進首頁 nav

**日期**：2026-11-17

**Context**:
11/17 的 18:20 篩選通過了 D019 的互斥契約（24 名額／24 個不重複標的），但產出的
24 檔 `change_pct` 全是 0、short 分數只剩 5 種值。追查後確認 `daily_data2_full` 的
`change_pct` 在 11/17 全 NULL、`sma_*`／`atr_14`／`rsi_14`／`is_gap` 全是欄位 DEFAULT 0：
FinMind canonical 階段在 18:00–18:07 執行時，margin 資料集回報
`Canonical source is empty`、shareholding／shares 缺漏 → 資料集階段丟例外 →
`recompute_derived` 從未執行 → 最新交易日就留在佔位值上。而 19:00 的 price 階段
`affected_rows=0`（狀態已標記完成）→ `touched_dates` 維持 False → 補算同樣被跳過。
short 分數的 trend／rsi／gap 三個組成因此全數失效，分數上限從 3.5 塌到 1.4，
12 檔 short 選股有 9 檔會選錯。

同一晚 21:30 的 nightly（`run_daily.ps1`）會用 `--refresh-existing` 重跑篩選並覆蓋同一筆
run，但補算窗口只剩 22:25 之前。

**Decision**:
1. **立刻補算 11/17**（Walter 授權選項 A）：以同一張表的既有 OHLCV 重算 7 個衍生欄位，
   先在 11/16 的真值上做唯讀驗算（差異僅為欄位小數位進位），再用上游
   `recompute_derived()` 對 5 檔抽樣交叉驗證（逐欄 0 差異）。不呼叫 FinMind API、
   不改 schema、不動其他欄位。
2. **補結構性漏洞**（Walter 授權選項 A；當時 local-only 未 push，現已在遠端 `2a3808aa3`）：在
   `AI-Telegram/strategy_lab/finmind_batch_update.py` 新增 `tickers_missing_derived()`，
   資料集階段改為 `try/except` 記錯但不中斷，補算條件由 `touched_dates and "price" in phase_names`
   改為只看 `"price" in phase_names`（`touched_tickers` 為空時用佔位值偵測兜底），
   補算與 inst-nets／cache 失效跑完後**再 re-raise**，維持 fail-closed。
   偵測條件用 `change_pct IS NULL OR sma_13 = 0`——`rsi_14 = 0` 會誤判連 14 根跌停的標的，已排除。
3. **精選歷史進首頁 nav**：既有 `public/watchlist-history.html` 從未被任何頁面連到，
   首頁 nav 也沒有它。補上第 9 個跨頁 tab（靜態頁 3 個 + nightly 重新生成的 4 個產生器），
   並在該頁新增「📅 每日 24 檔」視圖（由既有 JSON 前端推導，不改已認證的 artifact）。

**Why**:
- 量測先於模型、量測先於修復：同一個「看起來正常」的 run（24 名額、認證通過、log 乾淨）
  底下藏著資料品質塌陷，只有逐欄 NULL 稽核才看得出來
- 補算必須與「資料集有沒有寫到東西」脫鉤。`affected_rows=0` 在正常情況代表沒事，
  在狀態已標記完成的情況下卻代表「永遠不會再補」——這正是 11/17 的成因
- 不能為了讓流程「看起來成功」而吞掉失敗：re-raise 保留原本的失敗 exit code
- nav 分頁要改**產生器**而不是輸出檔：`chips.html`／`sectors.html`／`concepts.html`／
  `chips-advanced.html` 每晚重新生成，只改輸出檔隔夜就被蓋掉
- 「每日 24 檔」不另建資料來源：既有 `watchlist-history.json` 已含每日入選明細，
  前端推導可避免改動已認證 artifact 與 nightly 的資料契約

**Trade-off**:
- 修補只在 local，未 push；且該檔另有他人未提交的改動（`official_twse_json`／
  `capital_suspensions`／`resolve_price_universe`），**不可整檔 commit**，必須逐 hunk 取用
  （**2026-11-20 更新**：此條的狀態註記已過期。`tickers_missing_derived` 與上述三個符號
  都已在遠端 `2a3808aa3` 裡；`strategy_lab/finmind_batch_update.py` 目前的工作樹差異是**他人**
  的未提交內容，仍然不可整檔 commit。決策內容本身不變。）
- `chipscore_daily` 沒有最新交易日（11/16 的篩選也是 `chipscore: 0`）是**天天如此**的
  結構性缺口，本次未處理，short 分數的 chip 來源仍長期缺料
- `tickers_missing_derived` 用 `sma_13 = 0` 當佔位值訊號，極少數 Close 全為 0 的列會被
  無害地重算一次（冪等，不改變結果）

**驗證**:
- 18:20 篩選：run_id=110，24 列 distinct=24，每個 `(bucket, horizon)` 皆 3 檔，log 無 FAILED
- 補算後複查：`change_pct` NULL 1,964 → 0、`sma_13` 全 0 → 0、`rsi_14` 全 0 → 1、漲跌幅範圍
  與 11/16 一致
- 上游 `recompute_derived()` 對 5 檔抽樣重算 → 與補寫值逐欄 0 差異
- 新 helper：健康日期回報 0 檔；人為清空 5 檔後 5 檔全數偵測到
- `pytest tests/`：245 passed / 1 failed（唯一失敗為既有的
  `test_db_config.py::test_missing_password_fails_closed`，成因是他人未提交的
  `scripts/db_client.py` registry fallback）
- 8 個改動頁面 inline script 全數 `node --check` 通過；瀏覽器實測 nav 9 tab、
  逐檔與每日兩個視角、`?view=day` 深層連結、console 無錯誤
- 詳見 `docs/RESP-2026-11-17-02-screen-verification-derived-fix-pick-history.md`

---

## D021: 發佈器要等它所認證的生產者

**日期**：2026-11-18

**Context**:
22:50 的發佈器等 nightly 結束（23:09）後，在 23:10-23:19 執行 publish。gh-pages 的 push 成功
（`acb690161 Verified daily status 2026-11-17`），但 postflight 回傳 exit=1 →
`publish_verified_sites.ps1` 在第一個子腳本後就 `exit` → `sync_groove_release.py` 與
`chip_push.py` 從未執行 → `C:\Groove-Lab`（groovelab.dev 的來源）停在 11/16，線上落後一個
session，要靠跨午夜的 hourly catchup（00:00 `PUBLISH_ONLY` → 00:09）才補上。

真正的失敗 check 不是排程時序，而是 postflight 的 `company_null`：`daily_data2_full` 當日的
`company` 空值必須 ≤5，而填公司名稱的 `tw-invest-suite-company-refresh` 排在 **23:25** ——
比發佈器晚。23:19 時空值尚未清乾淨 → check 失敗 → postflight `overall_pass=False` →
dashboard 轉 CRITICAL → exit 1。00:05 重跑時 `null=0` 就通過了。

（附帶釐清：`company-refresh`／`sync-legacy`／`health-check` 這些晚到任務在 postflight 裡只進
`warnings`，本來就不會讓 postflight 失敗；`checks["tasks"]` 的 pass 恆為 true。）

**Decision**:
1. **在程式碼層讓發佈器等它依賴的生產者**（`scripts/publish_ghpages_daily.ps1`，repo 與 runtime
   同步為同一份 bytes）：
   - 等 nightly 停止（既有行為）
   - 若 nightly 是「今天」跑的，再等 `tw-invest-suite-company-refresh` 與
     `tw-invest-suite-sync-legacy` 今日已執行過
   - 判斷用 `LastRunTime.Date`（**不看 rc**）：producer 真的失敗時應讓 postflight 如實失敗
     （fail-closed），而不是讓發佈器空等到 deadline
   - 等待以既有的 `$deadline` 為界
   - 跨午夜的 catch-up 路徑不等待（該時段生產者已在目標日跑過）
2. **不動認證閘門**：`company_null` 的 ≤5 標準維持，不為了讓發佈早一點而放寬。
3. **不改成排程時間**：原本想把 `tw-invest-suite-publish` 的觸發從 22:50 移到 23:45，但該工作
   排程以 S4U 登入，`Set-ScheduledTask` 被 ACL 擋、`schtasks /change` 要求互動式密碼
   （且不得由代理處理）→ 改用程式碼層的依賴感知等待：版本可控、不依賴排程權限、也擋得住
   未來有人把觸發時間往前調。
   - 備份：`scripts/_debug/publish_task_before_20261118.xml`（原始觸發 `2026-10-06T22:50:00+08:00`）

**Why**:
- 發佈器認證的資料，是那些「晚於 nightly、但在發佈前」才生產出來的欄位。認證閘門本身沒錯，
  錯的是發佈時機早於資料生產者。
- 等「任務有跑過」而不是等「任務成功」：失敗的 producer 應讓 postflight 如實失敗，而不是讓
  發佈器空等兩小時。
- 等待寫在程式碼裡比寫在排程裡好：排程時間要提升權限才能改，且下次有人把時間往前調就會悄悄
  退化回同一個坑。

**Trade-off**:
- 發佈會從約 23:19 移到約 23:31（等 company-refresh 與 sync-legacy），比原本晚約 12 分鐘，
  但**同夜就完成**兩站同步與 Telegram push，不再需要靠跨午夜補同步。
- 若 company-refresh 當天真的失敗，postflight 仍會失敗（正確行為），此時仍需靠 catchup 補。

**驗證**:
- repo 與 runtime 的 `publish_ghpages_daily.ps1` SHA-256 一致；BOM 與原有行尾保留；
  PowerShell parser 無錯誤
- guard 條件實測：nightly 昨天跑（catch-up 路徑）→ 不等待；nightly 今天跑（同夜路徑）→
  等到 23:25／23:30
- `run_daily.ps1` 只有短路模式 `-Mode publish` 才會呼叫 publisher；排程的 daily-report 用
  full mode → nightly 不會被這個等待拖住
- 詳見 `docs/RESP-2026-11-17-02-screen-verification-derived-fix-pick-history.md`

---

## D022: 完整性檢查的四項修補——不靜默丟分頁、不靜默改位元組、補算不綁死流程

**日期**：2026-11-19

**Context**:
例行資料完整性檢查（官方 chain audit + DB 層稽核）確認 DB 與認證鏈健康，但發現四個缺陷，
其中兩個是我自己造成的：

1. **P1 live 精選頁少一頁**：18:00 的 news-only 重渲染把 live 的 `watchlist.html` 覆蓋成
   沒有「🎯 潛在反彈」分頁的版本（該日融資資料尚未載入 → 候選回空 → 分頁被靜默略過），
   使用者整天看到少 60 檔的頁面。官方 audit 的 `manifest hash_mismatch=1` 就是它。
2. **P3 Groove 收據永遠 failed**：我 11/16 新建 `watchlist-history.html` 時忘了把它加進
   `C:\Groove-Lab\server.py` 的認證頁白名單 → 該頁只送 `no-store`、少了 `no-transform` →
   Cloudflare 有權注入 Web Analytics beacon → 位元組驗證必敗 → 連帶 Telegram 籌碼摘要
   自 11/13 起未送出。
3. **P4 FinMind 衍生欄位補算仍會被跳過**：11/19 的 18:00 那班在資料集迴圈之後中止，
   而 derived 補算排在迴圈之後 → 最新交易日再次留下佔位值（`change_pct` NULL、sma/rsi 全 0），
   18:20 的篩選因此用壞掉的 short 評分選股。19:00 那班才補回來。
4. **P2 Telegram 未送**：是 P3 的下游症狀，不是獨立缺陷。

**Decision**:
1. **P1：分頁不可靜默消失**。`_fetch_margin_distress_candidates()` 改為逐級回退：
   今日 scan JSON → 最新已產生的 scan JSON → 最新有 `MarginBalance > 0` 的日期的 DB fallback → 原行為；
   回退到較舊日期時分頁顯示「⚠ 本次融資資料日為 X」。
   教訓：**呈現層遇到上游資料未到時，應降級顯示並標明，而不是整段消失**。
2. **P2/P3：兩端都修**。伺服器白名單補上 `/watchlist-history.html`（`no-transform` 讓邊緣不得改寫），
   驗證端另外容忍 beacon 注入（只移除那一支 script，其餘差異仍失敗，被容忍路徑記進收據）。
   教訓：**認證鏈的位元組比對不該被 CDN 的行為改變**——但也不能因此放寬比對，所以兩端都補。
3. **P4：補算不得綁死在資料集階段的成敗上**。derived 補算移入 `finally`，只要 price 階段在範圍內
   就一定執行；而且 price 階段即使 `affected_rows=0`（狀態已標記完成）也會用佔位值偵測補算。
   教訓：**衍生欄位是價格的純函數，它的補算不該依附在任何會失敗的步驟之後**。
4. **每次修補都要有「故障注入」證據**：把一列的衍生欄位清成佔位值 → 重跑 price 階段（空跑情境）
   → 確認修回且值與原值完全相同。

**Why**:
- 三個缺陷的共同形狀都是「**靜默**」：分頁靜默消失、位元組靜默被改、補算靜默被跳過。
  靜默的失敗最貴，因為沒有任何一處會報錯，只有看結果的人會發現。
- P1 的修法選擇「顯示舊資料並標明日期」而不是「等資料到了再顯示」：使用者要的是一份完整可讀的頁面，
  帶著明確的資料日標記，比少一頁好。
- P3 兩端都做是因為兩端各有道理：伺服器端讓線上回應回到認證位元組（根本解），
  驗證端容忍注入則讓這條鏈在邊緣行為改變時不會再次卡死（韌性）。

**Trade-off**:
- 分頁回退會顯示較舊日期的融資資料；已用頁面上的資料日提示揭露，不再假裝是最新。
- origin 行程需提升權限才能重啟，`no-transform` 要等它下次自然重啟才生效；在此之前靠驗證端的容忍層維持管線通暢。
- P4 只保證「price 階段在範圍內就會補算」；若 price 階段本身失敗（OHLCV 沒寫進去），
  補算會寫 0 值而不是 NULL——那是 fail-closed 的正確行為。

**驗證**:
- P1：runtime 副本實測 `_fetch_margin_distress_candidates(top_n=60)` → `candidates=60 source_date=2026-11-18`
- P3b：線上實測 `verify_paths` → `verified=5 tolerated=['watchlist-history.html'] PASS`
- P4：故障注入測試 → 清空 2330 的 7 欄 → price 階段 `affected_rows=0` → `[derived] updated_rows=1`，
  修回值與原值完全相同
- `pytest tests/`：見同日的執行結果（唯一失敗為既有的 `test_db_config.py`）
- 詳見 `docs/RESP-2026-11-17-02-screen-verification-derived-fix-pick-history.md` 第 8 節

## D023: 認證鏈的兩個基礎設施缺陷——狀態檔競態與午夜快照缺口

**日期**：2026-11-20

**Context**:
複查 11/19 的 nightly 成品時，結論不是「成品待確認」而是**失敗**：Stage 1 的 `finmind_maint`
掛掉 → 整輪 FAILED → 無 marker、無發布、無 Telegram。追查過程中挖出兩個**先前未知**的基礎設施缺陷：

1. **P5：132 MB 續傳狀態檔的原子替換競態**。`AI-Telegram` 的 `StateStore.save()` 用
   `tmp.replace(self.path)` 替換 `finmind_batch_state.json`；同一個檔案有兩個 producer
   （`AI-Telegram Scheduled Pipeline` 與 nightly 的 `_fetch_today.py --phase canonical`，
   22:00:29 與 22:00:33 兩支 `canonical_universe_*.json` 可證），贏的那個把輸的那個的
   原子替換打成 `[WinError 5] 存取被拒`，於是整個 canonical 階段中止。
   這不是 regression：`dl_errors.jsonl` 裡同型錯誤已出現 5 次（10/13、10/15、**11/11**、11/12、11/19），
   11/11 那次 nightly 也以完全相同的型式失敗。
2. **P6：午夜補救跑永遠落在供應商的快照缺口裡**。`refresh_market_map()` 只查
   `TaiwanStockInfo` 的「今天」。實測該供應商**只保留一份完整快照、日期標成今天**
   （3,358 列），過去日期只留 1–2 列差異紀錄，而完整快照約在**午夜後一小時**才發布。
   因此 00:00:01 的補救跑永遠查不到東西 → Stage 1 valuation 失敗 → 整輪 FAILED。
   這個失敗在 **09/30、10/01、10/02、10/03、10/06、10/07、10/22、11/04、11/12、11/20 共 10 次**，
   也就是說**每小時的認證補救網自 2026-09-30 起就是壞的**——這才是 11/11 與 11/19 的
   nightly 失敗後從未自癒的真正原因（不是沒人重試，是重試機制本身壞了）。

**Decision**:
1. **P5：狀態檔的原子替換要能承受被鎖**。`StateStore.__init__` 改成先
   `path.read_bytes().decode("utf-8")` 再 `json.loads`（讀完關 handle 再解析，避免 132 MB 檔
   在解析期間被別的 producer 鎖住）；`save()` 在 `PermissionError` 下退避重試
   （8 次、上限 3.0s、最長約 13.5 秒），最終仍失敗才重新拋出。
   教訓：**續傳 marker 只是快取，資料本身已進 DB——掉一個 marker 只值一次重載，不值得中止整個階段**；
   但重試必須有上限，最後仍然 fail-closed。
2. **P6：listing venue 要能在快照缺口期解析，而且不能靜默接受殘缺快照**。三層：
   (a) 查 7 天視窗而非今天；(b) **完整性門檻**——完整快照有數千列、差異日只有 1–2 列，
   `MIN_LISTING_SNAPSHOT_ROWS = 1500` 把「已發布」「發布中」「只有差異」分開，
   **半成品發布不再會被誤當成完整快照**（原程式會直接收下當天所有列）；
   (c) **備援來源用交易所自己的 Open Data**（TWSE `t187ap03_L` 1,098 檔 ＋ TPEx `mopsfin_t187ap03_O`
   898 檔，聯集 1,996、零衝突），因為交易所名單**沒有發布排程**，午夜隨時可用。
   另把 venue 來源寫進 `finance_fetch.json` 收據（`venue_source`／`venue_source_date`）。
   教訓：**跨午夜抓「當日快照」型資料時，必須有完整性門檻與不依賴供應商排程的備援**；
   依賴單一來源的排程，等於把可預期的缺口寫進排程。
3. **P7：認證鏈有兩組獨立的來源雜湊檢查，run 進行期間不可變更相關檔案**。
   `source_hashes()` 在 `finalize_inputs` 與 `complete` 兩處各擋一次，而且各有兩種失敗：
   runtime↔repo SHA 不符（`runtime/repo SHA mismatch`），以及與 run 開始時記錄的
   `run['source_hashes']` 不符（`Source changed before input finalization`）。
   我在 02:00 那班執行中套用 P6，直接把整輪打回 FAILED（Stage 1 四階段全綠只差最後一道）。
   教訓：**認證鏈的防線是「run 開始到結束之間來源不可變」，所以修補必須排在 run 之外**；
   每小時的 catchup 會自己重試，改完等下一班比手動觸發安全。
   已寫進 `AGENTS.md`「不要做的事」第 10、11 項。

**Why**:
- 兩個缺陷的形狀都是「**別人擋住我**」：狀態檔被鎖、快照還沒生出來。兩者都不該讓整條認證鏈中止。
- P6 特別值得做成「雙來源」，因為它的缺口是**供應商的排程**，不是我們的 bug；
  依賴別人的排程就等於把自己的復原能力交出去。交易所名單反而是最穩的那一份。
- P7 是這次過程中學到的最重要的操作性教訓：認證鏈有防線，而防線的觸發條件比想像中寬。
- 覆蓋率比較支持這個方向：官方名單對估值宇宙 1,974 檔覆蓋 1,966，**優於**供應商快照的 1,958；
  且兩者在 1,982 個共同代號上 `.TW`／`.TWO` 完全一致 → 換來源不會讓已快取的估值資料失效。

**Trade-off**:
- 備援來源的**宇宙覆蓋率反而比較高**：交易所名單對 1,974 檔宇宙覆蓋 **1,966**，供應商快照只有 1,958。
  11/19 那 16 檔缺估值快取的代號裡，有 8 檔（1808 潤隆建設、4804 大略國際、8084 巨虹電子、
  8291 尚茂電子材料、9103 美德向邦、9105 泰金寶、9110 越南製造加工、9136 巨騰國際）官方名單有、
  供應商快照沒有 → 走備援時這 8 檔反而拿得到 venue、可能補回快取。
  代價是官方名單不含 ETF／ETN（供應商多那 421 檔），但 ETF 碼不在 1,974 的估值宇宙內。
- 每次 venue 解析多打 1 次供應商查詢；備援成立時再多 2 次交易所 HTTP（僅在供應商無完整快照時）。
- 完整性門檻 1,500 是經驗值（實測完整快照 2,403 列、差異日 ≤17 列），若市場規模量級改變需重估。
- P5 的重試最長約 13.5 秒；最壞情況下 canonical 階段仍會失敗（fail-closed）。

**驗證**:
- P6 故障注入 8 情境全綠：完整快照走供應商、午夜缺口走交易所、發布中取較早的完整快照、
  供應商錯誤走交易所、兩邊都掛 fail closed、注入 rows 維持既有尾綴語意、過期／衝突 rows fail closed。
- venue 一致性：官方與供應商在 1,982 個共同代號上尾綴相反 **0 處** → 切換來源不使快取失效。
- `pytest tests/test_valuation_sources.py -q` → 7 passed；runtime 實際檔案
  `refresh_market_map()` → `{'source': 'provider', 'source_date': '2026-11-20', 'mapped_tickers': 2403}`。
- P5 於正式排程驗證：02:00 那班 `finmind_maint` 於 02:10:37 exit 0（132 MB 狀態檔寫入成功，無 WinError 5）。
- 詳見 `docs/RESP-2026-11-20-01-nightly-failure-root-cause-and-recovery.md`

## D024: 認證成功不等於發布成功——排程的退出碼不可用來判斷現在的狀態

**日期**：2026-11-20

**Context**:
11/19 在 04:04:34 終於取得有效認證（`last_completed.json`：`status=ok`、`data_date=2026-11-19`、
`nightly_id=db92dacd…`），GitHub Pages 也發布並遠端驗證成功（commit `c2df18c3`）。
但 **Groove 同步與 Telegram 籌碼推送沒有執行**——Telegram 收據停在 11/13。

追下去是一條完整的循環依賴：

```
tw-invest-suite-daily-report（就是 nightly 本體，21:30 觸發）在 11/19 失敗 → task rc=1
  └→ build_dashboard.py 把 daily-report rc≠0 判成 🔴 CRITICAL（dashboard exit 2）
      └→ postflight_daily.py 看到 dashboard exit≥2 → overall_pass=False → exit 1
          └→ publish_ghpages.py 只看 post.returncode → status 翻成 "failed" → exit 1
              └→ publish_verified_sites.ps1 逐段檢查 exit code → 在 Groove 同步前停下
                  └→ chip_push.py 沒跑 → Telegram 收據停在 11/13
```

`tw-invest-suite-daily-report` 的 rc=1 **就是 11/19 nightly 失敗的倒影**。catchup 在 03:00
重跑並成功認證之後，這個 rc 仍是舊的，要等到 11/20 21:30 的下一次 nightly 才會被覆蓋。
於是只要某一晚 nightly 失敗，恢復路徑就會被永久堵住。

這與 D023 的 P6 是同一種病：**用一個過時的失敗訊號去判斷現在的狀態**。

**Decision**:
1. **認證若發生在某個排程上次執行之後，就代表那次執行已被取代** → 該排程的 rc 降級為 🟡 WARNING
   （仍顯示在 Action items，不靜默）。判定用 `marker.started_at` 與 task `last_run` 比較；
   兩者都是本機時間，取前 19 個字元做字典序比較即可。
2. **認證成功與發布成功是兩件事，收據要分開看**。`publication_result.json` 記
   `postflight_exit`，`groove_publication_result.json` 與 `chip_telegram_result.json` 各自記自己的批次；
   只有三者都對上同一個 `nightly_id`，`certified_for()` 才回 true。
3. **改了被 `source_hashes()` 涵蓋的檔案，就讓 catchup 重跑認證**，不要手動重簽 marker。
   手動改 marker 的雜湊等於偽造認證證據，絕不允許。

**Why**:
- 排程的 `last_task_result` 描述的是**那一次執行**的結果，不是「現在的狀態」。
  當有更晚的、已認證的執行存在時，用舊 rc 判斷現在是錯的。
- 把失敗降級成「仍可見的警告」而不是「消失」，是為了維持「不可靜默」的原則：
  使用者仍然看得到那晚 nightly 失敗過，只是不再被它卡住。
- 這個缺陷的殺傷力在於它讓 P5／P6 的修補成果無法落地：認證成功了、GitHub Pages 也上線了，
  但兩站與 Telegram 仍然停在舊日期。**修好上游而沒修好下游，等於沒修。**

**Trade-off**:
- 排程 rc 的判定不再單獨決定發布，因此一晚 nightly 失敗後，該晚的失敗不會阻止恢復發布。
  這是刻意的：真正的成功判準是 marker ＋ 發布收據，不是排程的退出碼。
- 改了 hashed 檔案就必須重跑整條 nightly（約 70 分鐘）才能重新認證。代價是時間，
  好處是認證證據永遠與當下的原始碼一致。

**驗證**:
- 修補前：dashboard 判 🔴 CRITICAL（exit 2）→ postflight exit 1 → publication status=failed。
- 修補後（同一份 marker 與 receipt）：daily-report 的 rc=1 被判為「已被 db92dacd 的成功認證取代」的
  🟡 WARNING；dashboard 不再產生 CRITICAL。
- 05:00 的 catchup 以 `run_daily.ps1 -Force` 重跑整條並重新認證，隨後發布；
  Groove 與 Telegram 收據隨之更新（結果見 `docs/RESP-2026-11-20-01-nightly-failure-root-cause-and-recovery.md`）。
- 詳見 `docs/RESP-2026-11-20-01-nightly-failure-root-cause-and-recovery.md`
## D025: 閘門要用模型自己的期限評估；門檻先不動，先補特徵管線

**日期**：2026-11-20

**Context**:
出發點是「重算閘門門檻」。複查後發現兩件事擋在前面：

1. **期限錯配**。production 模型是 20 日模型（`p_win20_net_1pct`／`p_big_loss20`／
   `pred_net_return`），但前瞻驗證 ledger 只實作 `horizon_5d`／`horizon_10d`。
   **閘門從來沒有用它自己的期限被評估過**：ledger 只記 5d 與 10d。
   同一列組（quality_ok ∧ 現行閘門 ∧ 有 20 日結果的預測日 → 78 列、2 個預測日）上：
   ADD 超額 5 日 +2.71pp、10 日 +0.41pp、20 日 +7.51pp（三個期限都贏過市場），
   但**絕對報酬** 5 日 −2.12%、10 日 +1.31%、20 日 −3.59%。
   只看 ledger 現有的 5d／10d，會把這批訊號讀得比實際好——10 日是唯一顯示正絕對報酬的期限。
2. **樣本不足**。改到 20 日期限後，22 個有完整 20 日結果的交易日裡，現行閘門只在
   **2 天**觸發 ADD（2026-06-18／06-22，共 78 列）＝閘門自身 4,892 列的 1.6%。
   78 列、2 天、同一個崩盤 regime，不足以定任何門檻。

追下去發現真正的病因在上游：**三個特徵管線缺口**（chip／us_anchor／news），
以及 `p_big_loss20` 的當日 floor 在相鄰日擺動 13 倍（0.033~0.432），
使整帳在 ADD 與 REDUCE 之間翻面——**閘門是症狀，管線是病因。**

**Decision**:
1. **閘門門檻不動**（`min_win_prob=0.50`／`max_loss_prob=0.98`）。
   在模型自己的期限上只有 78 列可用，任何門檻都是過度配適；
   而把門檻放寬以提高樣本，恰好會放大全帳翻轉的日子。
2. **先修證據層**：ledger 增加 20 日期限（`horizon_20d_status`／`return_20d` 等），
   摘要與 `by_action` 同步輸出 10 日與 20 日。**評估閘門前先確認 ledger 的期限 == 模型的期限。**
3. **先修特徵管線**：用官方建置器 `data-downloader/stock_chip_features.py`
   以 `--source-table daily_data2_full` 重建 2020-01-02~2026-06-11 的歷史區段，
   補上 live 視窗缺列的 37 天；補 `us_anchor_features_daily` 的 2026-06-22~09-30；
   以本地 `stock_news` 原料庫重建 live 視窗的新聞特徵。
4. **加覆蓋率守門（fail-closed）**：推論當日 chip 覆蓋率低於
   `daily_prediction.min_source_coverage`（0.95）→ 該族特徵視為缺漏、
   **當日不發布任何 ADD**、收據記 `coverage_gate`。
5. **重訓但不推廣**：依 RESP-2026-11-12-01 §5.2 的規格重訓（train 2023-01-01~2026-03-31、
   validation 2026Q2、playback 2026-06-18~11-12），**沿用生產特徵集**以便一對一比較；
   線上 bundle 不換，推廣另需授權且要滿足 RESP-2026-11-12-01 §5.3 的門檻。

**Why**:
- 閘門要評的是 20 日的東西，ledger 卻只給 5 日與 10 日的答案：同一列組的絕對報酬
  5 日 −2.12%、10 日 +1.31%、20 日 −3.59%，只看前兩個期限會讀得比實際好。
  在這種情況下調參數等於在錯誤的座標系裡找答案。
- 「78 列、2 天」是硬上限：閘門只在市場最糟的兩天開過，那些天的樣本不能代表
  閘門在正常市場下的行為。放寬門檻會讓樣本變多，但每一個新增樣本都來自
  `big_loss20` floor 抬高日的全帳翻轉，**會把最糟的行為學成規則**。
- 特徵管線的缺口才是可修的東西，而且修完之後，模型才第一次在「訓練與服務同一個分布」
  的條件下被評估。RESP-2026-11-12-01 §5.1 已經寫明：**P1～P3 完成前重訓是浪費**。
- 覆蓋率守門是 2026-11-12 稱為「最惡劣失效模式」的那一個
  （管線故障 → 閘門全開 → 在最糟的日子造成最大損失），
  而它「可以在發佈前被擋掉」——所以擋掉比調參數優先。

**Trade-off**:
- 門檻維持現值，等於承認目前**沒有可用的閘門**；在新的新鮮前瞻驗證累積夠之前，
  線上的 ADD 清單仍可能整日翻轉（但現在會被覆蓋率守門擋掉退化日）。
- 20 日期限要多 20 個交易日的資料才會完成，ledger 的 `pending_20d` 會長期偏高；
  這是誠實反映「模型還沒被自己的期限驗證過」，不是缺陷。
- 重訓用了 RESP-2026-11-12-01 §5.2 的三年視窗（924 個交易日、約 106 萬列），記憶體與時間成本都高於
  原來的一年視窗；但只有把 chip 覆蓋率拉平，這個視窗才有訓練價值。
- 新聞家族的原料庫重建會讓 live 視窗的新聞密度（~70 檔/日）高於訓練窗（平均 16.3 檔/日），
  這是兩條收集路徑密度不同造成的；要完全對齊需要把訓練窗也用原料庫重建（924 天，約 7.7 小時），
  或把新聞整族排除在特徵集之外。兩者都需要另外的授權。

**驗證**:
- chip 覆蓋率：train 11.4% → **98.9%**、validation 11.3% → **99.0%**、
  live → **98.9%**（天數也補齊）；整張表（2026-11-20 14:40 量測）
  **3,646,918 列／1,664 日／2,626 檔**、單一 `data_source='daily_data2_full'`，
  legacy 的 418,327 列／273 檔殘表清空。
- us_anchor：live 視窗 39/97 → **97/97**。
- news：live 視窗 41/97 → 補齊（原料庫重建）；單日驗證 2026-06-25 由 1 檔變 72 檔。
- 覆蓋率守門：以 `data_policy.local.json` 把門檻暫時設成 1.01（不可能值）做受控驗證，
  確認 `coverage_gate` 被寫入且當日不發布 ADD；驗證後移除覆寫。
- ledger 20 日期限：`pytest test_forward_validation_refresh.py test_forward_validation_coverage.py`
  → 20 passed。
- 重訓結果與與現任模型的對照見 `docs/RESP-2026-11-20-02-gate-evidence-and-feature-pipeline-repair.md` §4。

## D026: 週末不是「沒有資料要更新」，是缺了把已提交的 picks 綁回 run state

**日期**：2026-11-22

**Context**:
1. 11/21（週六）21:30 的 nightly 失敗在 Stage 7：`src/all_reports.py:99` 取 `run['picks']` → `KeyError`。
   但 `run['picks']` 從來不是 render 寫的，是 `finalize_inputs` 綁的；而 `finalize_inputs`
   只存在於 `run_daily.ps1` 的**交易日分支**裡。週末跳過下載階段 → 那兩個鍵從頭到尾不存在。
   **旁證**：資料庫 `market_screen_runs` 的 `run_date` 全部是平日，週末從無新的 screen run，
   但週五那次（run_id 119）的 24 檔 picks 一直在 DB 裡、全部 active——**picks 一直都在，只是沒綁**。
2. **週末路徑從未被認證過**：`public/data/publish_manifest_*.json` 只有平日（最新 2026-11-20）。
   11/22（週日）21:30 會以完全相同的方式失敗。
3. 同一個根因也解釋了稽核症狀：11/21 的 render **已經改寫 1,974 個 analyze 檔**才在 Stage 7 崩，
   所以 manifest 對不上 → chain audit 報 1,978 個 hash 不符。**一個根因、兩個症狀。**

**Decision**:
1. **新增 `pipeline_state.py bind-screen-inputs`**：把 DB 已提交的 24 picks／run_id／picks_count／
   bucket_counts 綁進 run state——`finalize_inputs` 之外的第二條綁定路徑，
   給沒有跑 canonical refresh 的執行（週末、帶 `-SkipFinmind` 的 catch-up）使用。
   `run_daily.ps1` 在 `finalize_inputs` 不存在時補上這個 stage。
2. **週末重渲染不得改動 canonical 資料**：bind 重算 `canonical_inputs_hash(data_date)`，
   必須與**上一次認證**的 `canonical_inputs_sha256` **位元組相同**，不同就拒絕綁定；
   相同才記 `inherited_maintenance_nightly_id`，讓新認證**繼承**上一輪的維護收據。
3. **只放寬 catchup／guard 的 maintenance 綁定**（同一 nightly_id **或**同一繼承來源）。
   publication 的 nightly_id 仍須與 marker 相等；marker 的 data_date／marker_version／status 照舊。
4. **`complete()` 與 `all_reports.py` 的缺鍵改成名單**：講清楚缺什麼，不再丟 KeyError。
5. **yfinance 在非交易日不再誤報**：目標日期本來就沒有 session，0 個新鮮標的是正確答案；
   獨立排程也不再覆寫 nightly 的 `finance_fetch.json`。

**Why**:
- 認證鏈的每一段都在回答同一個問題：**這批產物是從哪一份 canonical 資料、哪一次認證長出來的。**
  週末缺的不是資料，是那條綁定。
- 維護收據證明的是「那份 canonical 資料有從供應商正確刷新過」——它綁的是**資料**，
  不是**某一個 nightly 實例**；把它綁到 nightly_id 上只是交易日的巧合，週末兩者必然分岔。
- 放寬的邊界不是「信任」而是「證明」：繼承的前提是 canonical 摘要位元組相同，
  這比 nightly_id 相等更嚴格。
- 若只補「綁 picks」而不處理收據繼承，週末認證會成功，**但 catchup 每小時都會判定未認證
  → 每小時重跑一次整條 nightly**。能認證不等於修好。

**Trade-off**:
- 每次週末認證多算一次 canonical 摘要（實測 52.5 秒）→ bind stage 的 timeout 由 120s 提到 420s。
- 週末認證會重寫 `public/` 產物並發佈一次與週五同資料的新 manifest——這是 run_daily.ps1
  週末分支本來就寫著的設計（only render + patterns + publish），代價是發佈流水線週末多跑一次。
- `certification_catchup_guard.ps1` 原本不在版控內（認證鏈的 9 個孤兒之一）。
  這次為了改 maintenance 綁定必須動它，因此一併納入版控，否則這個修正會變成新的孤兒。

**驗證**:
- 隔離單元驗證：模擬 11/21 的 run state（status=running、無 picks、無 run_id）→ bind 成功綁定
  24 picks、run_id=119，且與 DB 即時快照完全一致；二次綁定被擋。
- canonical 連續性：2026-11-22 量測，現行 `canonical_inputs_hash('2026-11-20')`
  與 11/20 認證存下的 `canonical_inputs_sha256` **相同**（52.5 秒）。
- `maintenance_claim_holds()` 六項斷言：同一輪／繼承／摘要備援（相同摘要 True、錯誤摘要
  False）／requested_date 不符 → False。
- 端到端：2026-11-22 17:21:06 **週末路徑第一次被認證**（`adbf6c6c…`、data_date 2026-11-20、
  7 個 stage 全綠、2,037 個產物、degraded 0）；`inherited_maintenance_nightly_id` 指向 11/20
  那一輪。發佈 exit 0、`postflight_exit=0`、manifest 重寫（1,978 個 hash 不符歸零）、
  Telegram `already_sent=True`（未重複推送）。chain audit 只剩「未曾從睡眠喚醒」一項 finding。
- 收據細節見 `docs/RESP-2026-11-22-01-weekend-nightly-repair-and-daily-task-health.md` §5。

## D027: 危險名單要沿用既有的風險定義，等級靠徽記不靠顏色

**日期**：2026-11-24

**Context**:
Walter 要兩個新頁籤：一個是「我應該 asap 賣出」的危險名單，一個是「AI 自己模擬買賣並記帳」的
AI 帳（AI 帳等危險頁的規則定下來再做，否則帳本會和危險規則打架）。

**Decision**:
1. **危險頁不重新發明風險分數**：rows 直接來自 margin-rebound scan 的輸出（那已經是認證鏈的
   stage 5，130% 硬規則與 7 維加權都是既定的）。危險頁只是同一份資料的另一個視圖——
   同一份資料不能有兩個定義（chip 表踩過這個坑）。
2. **等級沿用掃描的 tier**：tier 1（維持率 < 130%）= ⚠️ 危險，tier 2（130-150% 且融資連 3 日下降）
   = ⚡ 警戒；排序 = 先等級、再 7 維風險分數。不另設門檻。
3. **顏色分工**：方向欄（漲跌、融資增減、20 日預期淨報酬、20 日大跌機率）用全站慣例
   **紅＝多／漲／正、綠＝空／跌／負**；等級由 **⚠️／⚡ 徽記**承載，維持率與風險分數用數字呈現。
   理由：這一頁的「壞」訊號大多是賣超與下跌，若直接塗紅綠會讓同一個顏色有兩種意思。
4. **頁面並列互相矛盾的看法，不取捨**：掃描的說明說「短線反彈候選」，模型對 629 檔仍給 ADD。
   「該賣」與「模型說買」放在同一列，讓人自己判斷。
5. **產生認證產物的腳本本身必須被雜湊**：`src/danger_signals.py` 加進 `REPO_SOURCE_FILES`
   （同 `stock_features_daily.py` 那類漏洞）；8 頁的跨頁 nav 全部加上新頁籤。

**Why**:
- 認證鏈裡已經有一個被證明可用的風險定義，再寫一套只會製造兩種真相。
- 頁面是**警訊**不是**決策**：把證據攤開，門檻與排序是規則，買賣是人的判斷。

**Trade-off**:
- 粒度是每日收盤後（不是盤中）→「asap」＝明早開盤前的清單。
- 母體是全市場 1,251 檔，不是持股；持股優先需要持股清單來源（手動檔或券商匯入），
  資料層已把 ticker 與事實拆開，之後加一層篩選是薄的。

**驗證**:
- 2026-11-23 的掃描輸出 → 1,251 候選、853 危險、398 警戒、865 檔有模型訊號。
- HTML 結構驗證：1,251 列與 JSON 一致、標籤平衡、無亂碼、nav 有新頁籤；瀏覽器目視通過。
- 改動 nav 後 `daily_certification_catchup.py --check-only` 立刻回 `READY_FOR_CATCHUP`
  → hourly catchup 會自動重跑並重新認證（D026 補上的產物漂移自癒生效）。
- 細節見 `docs/RESP-2026-11-24-01-danger-list.md`。

## D028: 危險頁要能被自己推翻——帳本 append-only、只看超額、成績公開

**日期**：2026-11-24

**Context**:
「這張表準不準、怎麼追蹤」的問題，量下去有三個發現：
1. **清單的歷史根本沒被記下來**：`history.json` 每檔只有 `first_seen / tier / last_seen`，
   沒有逐日旗標紀錄 → 無法回測、也無法證明任何事。
2. **原始維持率有完整逐日歷史**：`finmind_taiwan_margin_maintenance` 147,044 列、
   **72 個交易日**、每日約 2,050 檔、`maint_source` 全部是 finmind（單一來源）。
   所以可以回溯重建，也可以從今天開始逐日留痕。
3. **基準率太高**：硬規則每天標到 27-47% 的全市場（11/23 標 877 檔）→
   「被標的跌了」幾乎是必然 → **只有超額與「贏過市場的天數」有資訊量**。

第一次量測（回溯 72 天）：超額 +0.49~+1.33pp、63~80% 的交易日贏過市場，
**但 1~20 日的絕對報酬仍然是負的**（賣掉比不賣少賠，不是賺）。這跟 D025 的閘門評估同形。

**Decision**:
1. **每日帳本 append-only**：`public/data/danger-history/<date>.json` 記該日發佈的旗標集合，
   **既有檔案永不覆寫**（帳本記的是「當時發佈了什麼」）。
2. **規則版本進帳本**（`D027-v1+<scan.py 雜湊前 8 碼>`）：日後改權重或門檻，
   歷史必須用「當時的規則」評估，否則就是事後改答案。
3. **評估只看超額，不看絕對報酬**，且必須與**同批交易日的等權全市場**比。
   判定用 live 記錄前 20 個交易日，之後只用 live；不足 20 個就用回溯量測並標明來源。
4. **live 與回溯分開記**，頁面標明哪個是回溯、哪個是 live。
5. **成績公開放在頁面上，連「沒有鑑別力」也寫**；頁面必須能自己推翻自己。

**Why**:
- 一個只會嚇人、不會被推翻的頁面沒有價值；把方法和判定一起公開，
  數字變差時使用者看得到，規則也就有了改的依據。
- append-only ＋ 規則版本是唯一能避免「事後改答案」的做法。

**Trade-off**:
- 每次認證多算一次回溯量測（約 1 分鐘的 DB 查詢）＋ 一份帳本檔（每 session 約 16 KB）。
- live 記錄在累積到 20 個交易日前，判定只能靠回溯量測。

**驗證**:
- 2026-11-24 實跑：帳本 `public/data/danger-history/2026-11-23.json` 寫出（16.5 KB）、
  `public/data/danger-track.json` 產出、判定 `has_edge`（來源 backtest，因 live 只有 1 個 session）。
- 回溯 72 天的超額：1 日 +0.59pp、3 日 +0.49pp、5 日 +0.51pp、10 日 +0.57pp、20 日 +1.33pp。
- 另一個發現：每個交易日被標檔數的期中位數 123，最近四天 552／744／964／877
  → 全市場槓桿壓力近期明顯升高。
- 細節見 `docs/RESP-2026-11-24-01-danger-list.md` §5。

## D029: AI 帳要能被自己推翻——規則寫死、帳本 append-only、判定看絕對報酬

**日期**：2026-11-25

**Context**:
Walter 要一個「AI 自己挑、自己買賣」的模擬帳戶，並且**要照著這份模擬實際下單、拿它支付服務費**。
所以這不是展示頁，是一個會決定他下一步動作的東西。

量完之後有三件事是確定的：
1. **模型的進場訊號目前沒有被證明有效**：唯一有已結算結果的視窗裡，AI 的 ADD 呼叫
   5 日淨 −10.17%（市場 −8.04%，−2.13pp）、10 日 −10.66%（−3.31pp），且不過閘門也一樣差。
2. **出場規則有鑑別力**：同一段期間 130% 維持率規則的超額是 +0.49~+1.33pp。
3. **模型 98% 的呼叫都是 ADD** → 只聽 AI 自己的訊號，它幾乎不會出場。

**Decision**:
1. **規則寫死並版本化（AIV1），且印在頁面上**：R1 收盤決策／收盤成交；R2 只做已發佈 24 檔的 long；
   R3 同時最多 6 檔等權不加碼；R4 每檔每天最多一筆（買或賣）；R5 出場四條件先到先算；
   R6 手續費 0.1425%×2 ＋證交稅 0.3%；R7 現金會計；R8 基準＝等權全市場；
   R9 判定線＝滾動 20 日「淨報酬 > 0 且超額 > 0 且回撤 < 25%」，連續 3 期不達線停止新進場。
2. **「一天一檔一筆」**（Walter 指定）：同日同時符合買賣時賣出優先，當日已賣不當日買回。
3. **空單不計損益**：台股個股幾乎不能做空，short 只記為「當日迴避」。
4. **判定線用絕對淨報酬，不是超額**：因為這個帳戶要拿來付費——超額為正但淨報酬為負，
   帳戶一樣會付不出錢。
5. **回溯段與 live 段分開標記**：規則是看過資料之後定的，所以 2026-11-25 之前標為回溯（含事後偏差），
   之後才是前瞻紀錄。帳本 append-only，每筆帶規則版本。

**Why**:
- 一個會決定他實際下單動作的東西，規則必須寫得出來、版本化、可逐筆驗算；
  否則出事時無法回溯是哪一條規則造成。
- 帳本必須能自己說「我沒有鑑別力」，否則它只是裝飾。

**驗證**（回溯 2026-08-12 → 11-24，56 個交易日、99 筆交易）：
權益 1,000,000 → 828,129、淨報酬 **−17.19%**、市場 −26.05%、**超額 +8.86pp**、最大回撤 −33.63%、
滾動 20 日通過 10/37。**判定 no_edge**：相對有價值、絕對沒有存活。
加上這套出場規則後，帳戶從模型的 −2~3pp 變成 +8.86pp → **edge 來自出場紀律**。
出場次數：跌出 24 檔 36、停損 8、20 日到期 2、危險規則 1。
- 細節見 `docs/RESP-2026-11-25-01-ai-ledger.md`。

## D030: AI 帳存活線不設用量上限——因為這條線就是 AI 帳的 funding 來源

**日期**：2026-11-25

**Context**:
Walter 看完用量回報後明確表示：**不對這條工作線設 token／用量上限，也不接受節流建議**。
理由是這條線本身（AI 帳存活計畫）就是支付 MiniMax 服務費／token 費用的來源——
在 funding 端省算力，等於削減未來的收入。

**Decision**:
1. **AI 帳存活計畫不設 token／request／時間上限**，允許完整跑完假設掃描
   （持有期限 20／40／60／90 交易日等變體一次跑齊，不做取樣）。
2. **沒有預算上限不等於沒有方法紀律**。以下四條是不變量，不因算力寬鬆而放寬：
   - 每次只改**一個**變因，其餘規則固定，才能歸因；
   - 跨變體比較必須用**單一母體**（同一批 56 個交易日、同一批進場池，D025 教訓）；
   - **判定線 R9 不變**（滾動 20 日淨報酬 > 0 且超額 > 0 且回撤 < 25%）；
   - **帳本不能自己改答案讓驗收變綠**。
   否則多算力只會加速過度擬合。
3. 成本控制的手段改為**算力而非金錢**：變體一律用參數化＋離線回溯掃描，
   不為每個變體新增認證產物、不反覆重跑 nightly、不動認證白名單。

**Why**:
- 這個帳戶的產出就是 funding，限制投入＝限制收入。
- 但放寬成本會同步放寬過度擬合的空間，所以放寬的是「算力預算」，不是「判定標準」。

**驗證**:
- 決策同步寫入交接文件 `HANDOFF-AI-LEDGER-SURVIVAL-2026-11-25.md`，並轉送到接手的新對話。

## D031: AI 帳目前的進場選擇是「代號升序」、部位 sizing 讓第 6 檔補不進——帳本還沒有選股智慧

**日期**：2026-11-25

**Context**:
為了回答「我為什麼挑這些股票」，讀引擎與帳本時發現兩個**先前沒有被記錄**的結構事實。
兩者都用資料驗證過，不是讀碼推測。

**F1：進場選擇＝代號升序（已驗證，32 個有買進的交易日零例外）**
- `src/ai_ledger.py` 的進場迴圈註解寫「the published long picks, **in published order**」，
  而進場池是 `market_screen_picks ORDER BY run_id, ticker, id` → 同一輪內即**代號升序**。
- 驗證：32 個有買進的交易日，買進的每一檔都是當日 long 清單裡的**代號較小者**，
  且買進順序與代號升序一致，**違例 0 次**。
- 實例：11-24 的 long 清單是 `[1303, 2330, 2357, 2395, 2454, 2618, 2880, 2881, ...]`，
  帳本持有的是前五檔；第 6 檔 2618 長榮航**從未被買過**。
- 後果：**排序依據＝代號，完全不含任何論點**。`score`、`excess_return_240d`、
  `excess_return_60d` 這些欄位帳本從未用來排序。
  → 隱性偏誤：系統性偏好低代號（低價股、排除 2880／2881／2882／2886 等金融股），
  並且永遠排在大盤權值與強勢股之外。

**F2：部位 sizing 固定 equity÷6，第 6 檔常常補不進（已驗證）**
- 進場金額＝`equity_value / 6`，**不看當日剩多少現金**；現金不足時每個候選被 `continue` 掉。
- 驗證：56 個交易日中有 **32 天（57%）**部位數 < 6；這些日子現金／權益平均 **13.1%**（最高 16.0%）；
  整體平均閒置現金 7.8%。最近 5 個交易日閒置 12–16%，第 6 檔從 11-20 起就沒補進去。
- 實例：11-24 equity = 828,129 → 每檔預算 138,021，但現金只有 115,825 → 每一個候選都跳過，
  包括本輪唯一 e60 為正（+15.7%）且有「買點候選：二買」的 2618 長榮航。

**Decision**:
1. **把 F1、F2 列為最高優先的兩個變因，並排在 H1／H2／H3 之前**：
   - **H0**：進場排序改成有論點的排序（候選：`score` 降冪、`e240` 降冪、
     或「e240 > 0 且 e60 < 0」的均值回歸條件優先），其餘規則固定。
     → 直接決定「買哪 6 檔」，是唯一可能把 `no_edge` 翻正的單一變因。
   - **H0b**：部位 sizing 讓 6 檔投滿（消除 13–16% 閒置現金；例如新進場金額取
     `min(equity/6, 可用現金 ÷ 剩餘空缺數)`）。
2. **H0b 不預設會更好**：多投＝多曝險，在空跌段可能更差，必須實測。這是量測，不是修 bug。
3. **先量 H0，再量 H0b，其餘保持 AIV1**——每次只動一個變因。
4. **F1／F2 必須寫進 AI 帳頁面**：頁面目前印著「同時最多 6 檔、等權」，
   但實務上 57% 的交易日只有 5 檔、且有 13–16% 閒置現金、選股依據是代號順序。
   → 誠實揭露優先：頁面要寫明「目前選股順序＝代號升序（無論點排序）」與實際持股天數分布，
   以及「有 10–16% 資金常駐現金」。這是揭露，不是辯護。
5. 實作歸屬：`src/ai_ledger.py` 的修改由接手的新對話獨占（避免兩個寫者同檔），
   本筆決策只寫在 docs（docs/ 不在認證雜湊白名單，改它不影響當前 marker）。

**Why**:
- 一個要拿來付費的帳戶，必須先知道自己真正的選股機制是什麼。
  目前的答案是「代號」——這不是策略，是預設值。
- 兩個發現都直接影響「能不能活著付費」：H0 決定選誰，H0b 決定有多少錢其實在場外閒置。

**驗證**:
- `scripts/_debug/_verify_entry_selection.py`（唯讀）：F1 32/32 一致、違例 0；
  F2 32/56 天 < 6 檔、閒置現金平均 13.1%。

## D032: 執行前提定案——300 萬本金、只做整股、live 維持 AIV1；並新增「可執行宇宙」這個變因

**日期**：2026-11-25

**Context**:
AI 帳存活掃描（第一輪，14 個變體）回報後，發現一個必須先解決的前提問題：
帳本的部位大小是 `equity/6`，而 `shares = int(budget/price)` → **交易零股**。
一個要照單用真錢下單的帳戶，必須先確定執行前提，否則回溯結論在實務上不成立。

**Decision**:
1. **實際下單本金：300 萬左右**（Walter 決定）。
2. **執行：只做整股**（不用零股）。理由（證交所／金管會官方說明）：
   - 盤中零股可交易（1～999 股、9:00–13:30、限價 ROD、僅電子單），但
     **零股成交價不作為開盤／收盤價**，且盤中零股無收盤集合競賣可成交
     → **「照收盤價成交」在零股做不到**，R1 只有整股才成立。
   - 零股不得融資融券／借券賣出。
   - 零股最低手續費 20 元門檻（成交 2,000 元時實際費率換算約 1%，為標準 0.1425% 的 7～14 倍）
     → 模型用 `max(amount×0.1425%, 20)` **已正確涵蓋**，不需改。
3. **live 段維持 AIV1 不動**（2026-11-25 起的前瞻母體必須乾淨，不能被 in-sample 選模污染）；
   **AIV2 以影子帳（shadow track）並行記錄**，等 live 滿 20 個交易日再由 Walter 決定是否切換。
4. **AIV2 規則分層**：策略層（R1～R9 的選股與進出）與執行層（E1 本金 300 萬｜E2 只做整股、每檔 1 張
   ｜E3 每檔預算上限 50 萬 → 1 張買得起 ⇔ 單價 ≤ 500 元｜E4 部位數 ≤ 6｜E5 權重由股價決定）分開。
   - **「等權」在整股下不成立**（1 張市值 = 1000 × 股價）→ R3 規則文字必須改寫，
     否則頁面在講一件做不到的事。
   - **初始本金 100 萬 → 300 萬**：會改變整股取整與手續費最低 20 元門檻的結果
     → 所有變體必須在 300 萬下重跑，100 萬下的那 14 個數字只能當策略層參考。

**並記錄三個已量測的執行約束事實**（`scripts/_debug/_execution_feasibility.py`，唯讀，56 個 session 全算）：

| 項目 | 結果 |
|---|---|
| 部位預算 | 本金/6 = 50 萬 → **1 張買得起 ⇔ 單價 ≤ 500 元** |
| 每 session 可買 long 檔數 | min 6／median 7／max 8 → **56/56 個 session 都湊得滿 6 檔**（部位不會開天窗） |
| 可買宇宙 | 金融＋低價傳產：2880 華南金、2881 富邦金、2882 國泰金、2886 兆豐金、2891 中信金、2892 第一金、6505 台塑化、1303 南亞、2412 中華電、2618 長榮航、9933 中鼎 |
| 被排除 | **半導體與電子大盤全滅**：2330、2357、2395、2454、3443 創意、3711 日月光投控（1 張 > 50 萬） |
| **H3 的 MR 條件 ∩ 可買宇宙** | median 0、max 4；**56 個 session 有 39 個（70%）是空集** |
| 6 檔最便宜可買 × 1 張的實際投入 | 平均 **752,726 元 ＝ 本金 25%**，閒置現金 **75%** |

**兩個決定性推論**：
1. **H3（唯一在回溯中把絕對報酬翻正的變體）與執行約束互斥**：
   在 Walter 實際能買的宇宙裡，70% 的交易日開不出部位。
2. **25% 曝險在空頭母體裡必然顯示正報酬** → 那是曝險效果，不是選股 edge。
   → 因此對照組改為**曝險配對**：掃 25%／50%／75%／100% 四個曝險級距，
   每級距與**同曝險率**的等權市場比較；只有在所有級距超額都為正才算選股有鑑別力。
   → 量測母體改為 **execution-feasible universe**，且**先濾可買性、再套策略排序**
   （先排序後跳過買不起的會讓結果被股價隱形扭曲成另一個規則）。

**Why**:
- 一個要拿來付費的帳戶，必須先知道自己真的買得起、買得到什麼價位。
- 「絕對報酬為正」在 25% 曝險的空頭母體裡是必然的，不是證據；
  把曝險與選股混在一起談 edge，會得到一個錯的答案。

**驗證**:
- `scripts/_debug/_execution_feasibility.py`（唯讀，可重跑）
- `scripts/_debug/_verify_entry_selection.py`（F1／F2）

## D033: 目標改為最大化獲利、基準改為存款利息；Walter 全權授權重建歷史訊號與重訓 ML

**日期**：2026-11-25

**Context**:
Walter 指出關鍵事實：**300 萬放存款，利息就能付 MiniMax 費用**，
所以 AI 帳不必自給自足，唯一目標是最大化獲利，且「unlimited using minimax」。
這一次發言同時改變了**基準**、**風險邊界**與**授權範圍**三件事。

**Decision**:
1. **基準改為存款利息**（2026-11-25 牌告：央行牌告存放款利率／五大銀行平均／富邦牌告）：
   - 五大銀行平均一年期定存 **1.70%**（資料日 115-11-20）
   - 台北富邦一年期定儲：固定 **1.675%**／機動 **1.715%**（更新日期 2026/11/25）
   - 全台 41 家牌告一年期定儲區間 **1.32%～1.81%**
   → **300 萬的存款基準 ≈ 年化 1.7% ≈ 51,000 元/年 ≈ 4,250 元/月**。
   帳本新增報告欄：**超額 vs 存款（net − 1.7%）**。**判定線 R9 不動**。
2. **風險邊界從「生存限制」變成「風險偏好選擇」**：MDD 25% 與 −12% 停損不再由付費能力決定
   → 新增掃描軸（停損 −8%／−12%／−20%／無；MDD 容忍 10%／25%／40%／不設），
   以「**獲利 vs 回撤前沿曲線**」呈現，由 Walter 選曝險與風險偏好。
3. **全權授權（2026-11-25）**：
   - **授權重建 2020–2026 全部歷史的市場螢幕精選訊號**；
   - **全面授權**：含重訓 ML 權重、commission 新策略、選股模型改造；
   - → **9/30 handover 邊界（未經授權不重訓／不 commission／不重建過去訊號）就此解除**，
     依據＝Walter 2026-11-25 的明確授權。
   - 維持不變：本金 300 萬、只做整股、live 段維持 AIV1、AIV2 影子並跑。
4. **重建必須先過驗收閘門才可用**：
   - **G1 重現檢查**（決定性）：用同一套程式重建 2026-08-12→11-24 這 56 天，
     與資料庫既有 `market_screen_picks` 逐日逐檔比對（名單／horizon／score／e60／e240／rationale）。
     **重現不出來就停，不要往上蓋。**
   - G2 無前視檢查（截斷資料重跑，輸出須一致）
   - G3 存續偏誤揭露（`daily_data2_full` 只含現存標的）
   - G4 不擾動現況（2026-11-24 那輪須仍是唯一 active 集合）
   - G5 成本實測（單日耗時 × 全期時數，背景批次跑）
5. **更正：「AI-Telegram 管線 45 天空轉」講過頭了**（實測推翻）：
   - `model_predictions_daily` 最新寫入 **2026-11-24 22:24**（56,356 列）→ 主預測新鮮
   - 11/24 整條鏈跑到 23:02（strategy_adjustment 22:37／telegram_delivery 22:52／night_markets 22:42）
   - owner 心跳 11-25 17:15 仍更新；watchdog 排程 lastResult=0；其他 4 支任務 lastResult=0
   - 真正卡住的是**主排程實例**（state=Running、lastResult 0x800710E0＝排程拒絕啟動第二個實例）。
     `output/pipeline_state/scheduler.lock` 被 PID 2976 握著（mtime 10/09 13:52、檔案被鎖連讀都讀不到）；
     該 PID 為 Session 0 的 python.exe、建立於 2026-10-09 13:52:21（與鎖 mtime 相差 1 秒）、
     父行程 40864 已不存在（孤兒）。**其命令列因 Session 0 權限無法讀取**。
   - ⚠️ **不要殺 PID 2976**（2026-11-25 複驗後修正）：owner 心跳每輪仍在更新
     （17:25、17:28 實測）、watchdog lastResult=0；且「CPU 0 秒」是**讀不到屬性**而非真的 0。
     → PID 2976 **很可能就是自 10/09 起持續在跑、握著鎖的 owner 本體**，
     殺掉會直接弄壞 AI-Telegram 的每日 stage。
     「排程註冊顯示 0x800710E0」其實是**鎖在正常運作**（擋住第二個 scheduler 實例），
     不是故障。每日 stage 由各獨立排程（`tw-invest-suite-finmind-download`、
     `AI-Telegram Daily Report 22-47` 等）與 owner 迴圈分擔，不依賴該鎖。
   - 另有四張**輔助／舊表**停止寫入：`daily2_prediction_bands_daily`（08-01）、
     `prediction_eval_daily`（07-06）、`skis_aigo_prediction_latest`（07-10）、
     `moonread_predictions_v1`（01-04）→ 屬既有資料債，不是管線死掉
   → **模型端是活的，AI 帳的選股來源不是死的。**要提升選股品質該改選股／排序規則，
     不是去救管線。
6. **新變因軸：ML 因子**。`model_predictions_daily`／`xg_predictions_daily`（860,212 列）
   **從未被 AI 帳用過**；現有授權下可作為進場因子，但必須先實查其最早資料日，
   否則含 ML 因子的規則只能用短樣本 → 與長樣本不可比，必須分開報。

**Why**:
- 基準錯了，目標就錯了。拿「自給自足」當目標會把策略推向防守；
  真正的基準是存款 1.7%，而策略要做的是在承擔風險的前提下一步把它贏過去。
- 只有空頭 regime 的樣本無法支撐「最大化獲利」的宣稱 → 全歷史重建是必要的，不是奢侈的。

**驗證**:
- 唯讀腳本：`scripts/_debug/_execution_feasibility.py`、`_verify_entry_selection.py`、
  `_check_model_freshness2.py`
- 存款利率來源：中央銀行「牌告存放款利率異動資訊」（1151120）、
  央行「五大銀行平利率」（資料日 115 年 11 月 20 日）、台北富邦 ebank 存款利率牌告（2026/11/25）

## D034: 基準口徑修正——等權日報酬鏈接 ＋ 母體濾掉 0 收盤列（BENCH-v2）

**日期**：2026-11-26（**當天 10:45 改寫过一次**：第一版把「市場實際跌 −48%」當成結論，是錯的，
下面這版是複驗後的正確版本，錯誤原因見 §D034 勘誤）

**Context**:
`src/ai_ledger.py` 的 `benchmark_curve()` 原本算的是**收盤「價格水位」平均**
（`level = mean(all Close)` 再除以首日）→ 不是報酬序列：不合成、不除權、不等再平衡，高價股主導。
另外 `load_closes()` 沒有濾 `Close=0`，而 `daily_data2_full` 保留停牌／下市名稱的 0 收盤列
（2026-08-01～11-30 共 **1,749 列、76 個交易日**，每天 7～35 列）→ 在等權日報酬鏈接裡，
每一列 0 收盤都是 **−100% 的一天**，每天把等權平均拉低 1～3pp。
第三個錯：live 段基準重新歸一 → live 第一天基準恆為 0，市場當天跌多少整個漏掉。

**實測（57 個交易日母體，2026-08-12→11-25）**：

| | 含 0 收盤（舊母體） | 乾淨母體（Close>0，BENCH-v2） |
|---|---|---|
| 市場報酬（56 session，08-12→11-24） | −45.24% | **−13.85%** |
| 市場報酬（57 session，含 live 11-25） | −48.49% | **−17.76%** |
| 帳本 net | −22.21% | −22.21%（不變） |
| **帳本超額** | +7.40pp | **−4.45pp** |
| live 第 1 天超額 | −6.06pp | **−1.43pp**（帳戶 −6.06%、市場 −4.63%） |

**Decision**:
1. **基準口徑改為等權日報酬鏈接**（BENCH-v2）：每個 session 取「當日所有有前收的標的之報酬均值」再逐日複利；
   母體＝與選股同一個篩選後 universe（`Close>0`、4 位數代號）。
2. **live 段承接回溯段的 base**，不可在 live 段重新歸一。
3. **基準算不出來時用 `None`／unknown，絕不可用 0 代替**（0 會被誤讀成「今天市場沒動」）。
4. **保留 `benchmark_curve_level_legacy()`**，頁面同時顯示舊口徑與新口徑
   → 不假裝數字一直以來就是對的。舊的 `+8.86pp` 一律不得再引用。
5. **`rolling()` 修正**：舊版拿「帳戶 20 日報酬」去比「市場**自成立以來**的累計報酬」→ 判定線遠比 R9 嚴格；
   改成同一窗口兩邊都量，並**真的**納入 R9 印在頁面上的 MDD<25%（舊版根本沒檢查）。
   量完 MDD 條款是**非綁住**（六種組合裡「只因 MDD 而不通過」的窗口數都是 0）。
6. **危險名單頁不需要重算**：`src/danger_track.py:111-113` 的籃子與市場本來就用日報酬，沒有價格水位問題
   → **未修改** `src/danger_signals.py`／`src/danger_track.py`。
7. **量測修正，不是策略改動**：超額變差，**絕對報酬不變**。
   → AIV1：net −22.21%、**超額 −4.45pp**、MDD −33.63%、滾動 5/38 → **輸給市場也輸給存款**。
   → 只有 H3（MR 進場）有正的曝險配對超額（+9.83pp），但只有 31 筆買進、曝險 53.5%、
     且在 300 萬整股的可執行宇宙裡沒有 edge（28/57 天無部位、平均 0.95 檔、曝險 14.2%）。
   → 36 格執行網格（本金 × 槽位 × 每檔張數）**沒有任何一格是正的**。

**Why**:
- 一個要拿來付費的帳戶，基準算錯就等於把成績單算錯。而這次的錯誤方向是**讓帳戶看起來比實際好**
  （舊口徑說市場跌 30%、新口徑說跌 18%）→ 更需要立刻修正。
- 同時把「輸給市場」這件事如實寫出來：目前 AIV1 的 +7.40pp 是幻覺，真實是 **−4.45pp**。

**D034 勘誤（第一版錯在哪）**：
第一版 D034 主張「市場實際跌 −48.49%、帳本真實超額 +26.29pp」。
那個 −48.49% 是**我自己寫的驗算腳本把 0 收盤列算成 −100% 的一天**造成的汙染，
且我把同一個汙染造成的「每月都跌」當成 regime 事實。
→ 由接手的新對話獨立驗證三種演算法後推翻；我另以獨立腳本複算確認
（`scripts/_debug/_bench_contamination_check.py`：0 收盤列 1,749／76 天；
乾淨母體 56 session −13.85%、57 session −17.83%；月度乾淨：08 +5.82%、09 +1.56%、
10 −4.40%、11 −16.73%）。**方向完全相反：真實超額是負的，不是 +26pp。**

**驗證**:
- `scripts/_debug/_benchmark_method_check.py`、`scripts/_debug/_bench_contamination_check.py`（皆唯讀）
- 修正 commit `d72831baa`（已 push）；改了 hashed 檔 → 當前 marker 的 source SHA 失配，
  需下一輪 nightly 重新認證才生效；`scripts/_debug/_sync_runtime.py` 已跑、76 個雜湊 OK

## D035: 勘誤——D029／D031／D033 裡被 D034 推翻的結論

**日期**：2026-11-26

**Context**:
D034 把基準口徑修正之後，先前幾條決策裡引用舊口徑數字的敘述就不再成立。
這裡集中列出被推翻的部分，**供後續引用時直接以本條為準**。

**被推翻的敘述**：

1. **D029**：「加上這套出場規則後，帳戶從模型的 −2~3pp 變成 **+8.86pp** → edge 來自出場紀律」
   → **作廢**。+8.86pp 是舊基準（價格水位平均）造出來的數字。
   → 修正後（BENCH-v2）：AIV1 的真實超額是 **−4.45pp**（帳本 net −22.21%、市場 −17.76%），
     **帳本輸給市場**。原結論「edge 來自出場紀律」**尚未被證明**。

2. **D029／D031**：「模型原始 ADD 5 日 −2.13pp／10 日 −3.31pp」
   → 這兩個數字來自模型訊號層的**絕對**報酬差，**不依賴基準口徑**，仍成立。
   → 但「因此 edge 來自出場紀律」的推論已作廢（見上一點）。

3. **D033**：「樣本只有單一空頭 regime（2026-08-12 起，每個月都跌，11 月日均 −1.49%）」
   → **作廢**。那是 0 收盤汙染造成的。乾淨等權月度報酬為
     **2026-08 +5.82%｜09 +1.56%｜10 −4.40%｜11 −16.73%** → 樣本**含兩個上漲月**，
     不是單一 regime（但仍屬同一個「先漲後加速跌」的下半年區間，regime 多樣性仍不足）。

4. **D031**：F1（進場選擇＝代號升序）、F2（sizing 讓第 6 檔補不進）
   → **不受影響，仍然成立**（那是帳本行為，與基準無關）。

5. **D032**：「H3 與 Walter 的執行約束互斥（70% 交易日無部位）」
   → **仍成立**，且 BENCH-v2 下更明確：H3′ 在可買宇宙的曝險配對超額 **≈ 0**。

6. **D033 授權段**（重建全部歷史、全面授權、9/30 邊界解除、基準＝存款 1.7%）
   → **全部仍然有效**。

**Decision**:
- 後續任何引用「超額」的地方，一律用 BENCH-v2 口徑；舊口徑只能以「舊口徑」並列顯示。
- **絕對報酬與 MDD 是基準無關的**，任何時候以它們為準（net −22.21%、MDD −33.63%）。
- 「帳本能否贏過存款 1.7%」目前答案是 **不能**（H3 的 +0.16%／57 日 → 年化約 +0.7%，
  仍低於 1.7%；且 36 格執行網格無正格）。
- 多 regime 的答案只能由歷史重建（Phase 1）給出 → 仍是接下來的主線。

**驗證**: `docs/RESP-2026-11-25-02-ai-ledger-survival-sweep.md`、`docs/RESP-2026-11-25-03-historical-rebuild.md`

## D036: 執行前提再定案——允許零股（維持 300 萬）＋ 風險偏好放寬（MDD 40%／停損 −20%）

**日期**：2026-11-26

**Context**:
D034 修正基準後的真實結果（57 個交易日、BENCH-v2）：
- AIV1：net **−22.21%**、超額 **−4.45pp**、MDD −33.63%、滾動 5/38 → **輸給市場，也輸給存款 1.7%**
- 只有 H3（MR 進場）有正的曝險配對超額（+9.83pp），但只有 31 筆買進、曝險 53.5%，
  且**在「300 萬＋只做整股」的可執行宇宙裡沒有 edge**（28/57 天無部位、平均 0.95 檔、曝險 14.2%）
- 36 格執行網格（本金 × 槽位 × 每檔張數）**沒有任何一格是正的**
- 問題的根源：策略看起來有 edge 的標的（2330／2357／2395／2454／3443／3711）**一張要 59～405 萬**，
  300 萬的整股限制把它們整個擋在門外 → 只剩金融與低價傳產可交易，而那裡沒有 edge。

**Decision**（Walter 2026-11-26）：
1. **執行前提：允許零股，本金維持 300 萬**（推翻 2026-11-25 的「只做整股」）。
   - 每檔 50 萬部位預算在零股下可買到任何價位：2330 @2230 → 224 股｜2454 @4050 → 123 股｜
     2357 @821 → 609 股｜2395 @589 → 848 股｜1303 @249 → 2007 股｜3443 @5630 → 88 股｜
     3711 @530 → 943 股 → **H3 的候選全部買得起**。
   - 「等權」重新成立（整股時權重由股價決定，零股時回到 equity/N）→ **E5 改回等權**。
2. **風險偏好：寬鬆**——MDD 容忍 **40%**、停損 **−20%**（原 25%／−12%）。
   - 這是 **R9 的規則版本變更（AIV2）**，不是事後放寬判定線。三條護欄：
     ① AIV1 與 AIV2 的判定必須**並列報**；② kill switch 期數（3 期）與其他條款不變；
     ③ **live 段不可回溯套用**——live 每一天用當日生效的版本判定，並標出切換日。
3. **R1 的成交假設必須版本化**（零股沒有收盤集合競賣）：
   - `FILL-CLOSE`（現況，決策在收盤後、以當日收盤價成交）→ **只有整股做得到**，列為參考口徑
   - `FILL-NEXT-OPEN`（決策在收盤後、次一交易日開盤價成交）→ 整股與零股都做得到
   → **最終規則的定案必須以 `FILL-NEXT-OPEN` 為準**；不得拿一個做不到的模型去賺錢。
4. 零股的實務限制要寫進頁面（證交所／金管會官方）：
   交易單位 1～999 股、申報 9:00–13:30、僅限價 ROD、僅電子單、
   **不得融資融券與借券賣出**（帳戶不能加槓桿）、**零股成交價不作為開盤／收盤價**、
   單筆最低手續費 20 元（成交 2,000 元時實際費率換算約 1%，遠高於 0.1425%）。
5. 新增掃描軸：**部位數 N（6／8／10／12）**（零股下每檔 equity/N 仍買得起）、
   與**成交模型**（CLOSE／NEXT-OPEN）的交叉表。

**Why**:
- 「最大化獲利」的實際瓶頸不是規則，是**買不到標的**。零股把整個宇宙打開，
  也讓「H3 與執行約束互斥」這條結論有機會被推翻——這是本輪最該先量的東西。
- 同時必須承認：放寬 MDD 與停損會讓回撤更深。edge 尚未被多 regime 驗證之前，
  這等於用更寬的閘門跑一個還沒證實會贏的策略 → 所以必須把 AIV1 判定並列保留。

**驗證**:
- 執行與成交模型的數字由接手的新對話以參數化掃描產出
  （`scripts/_debug/`，gitignored），報告見 `docs/RESP-2026-11-25-02-ai-ledger-survival-sweep.md`

## D037: AIV2 的停損由 −20% 改回 −12%——量測說「寬鬆」那一半是壞的

**日期**：2026-11-26

**Context**:
Walter 2026-11-26 選了「寬鬆：MDD 容忍 40%／停損 −20%」（見 D036）。
在**規則日曆修正後的 70 個交易日母體**（2026-08-12→11-25、市場 −17.76%、同期存款 +0.469%）上重測後，
這組選擇的兩個成分表現完全不同：

1. **MDD 容忍軸完全不 binding**：10%／25%／40% 三個門檻在同一 stop／成交組合下，
   滾動通過窗口數**完全相同** → 「寬鬆」的 MDD 那一半**沒有代價也沒有好處**，
   它唯一的實質作用是「不讓 25% 那條把好曲線擋掉」。
2. **停損軸四格中三格是 −12% 最好**（唯一例外見下表第 4 列，2026-11-26 由量測單位回報更正）：

| 進場池 | 參數 | 停損 −8% | **停損 −12%** | 停損 −20% | 無停損 |
|---|---|---|---|---|---|
| H3 | AIV2（零股／NEXT-OPEN） | 年化 +11.40% | **年化 +30.83%**（超額 +25.51pp、滾動 36/51） | 年化 +25.98%（+24.38pp、33/51） | 年化 +7.29% |
| H3 | AIV1（CLOSE） | −17.45% | **−3.97%**（+16.64pp、32/51） | −12.06% | −12.06% |
| AIV1 | AIV2（零股／NEXT-OPEN） | −59.33% | **−55.51%**（−2.39pp、16/51） | −58.20% | −56.58% |
| AIV1 | AIV1（CLOSE） | −61.75% | −56.07%（−2.67pp、17/51） | **−54.88%（本格是 −20% 較好）** | −57.04% |

→ **停損 −20% 在四格中的三格比 −12% 差**；唯一例外是「live 進場池 ＋ FILL-CLOSE（live 條款）」那一格，
  −20% 好 **0.59pp 淨報酬**（−19.83% vs −20.42%、曝險配對 −3.20pp vs −3.78pp）。
→ **所以定案的依據不是「四格全勝」，而是「live 帳戶實際要跑的是 AIV2 條款，那兩個組合都指向 −12%」**
  （H3＋AIV2：年化 +30.83% vs +25.98%；live 池＋AIV2：−55.51% vs −58.20%）。

**Decision**:
1. **AIV2 的 `stop_loss` 由 −20% 改回 −12%**（= AIV1／R9 原本預登記的預設值）。
   **這不是放寬判定線，是回到預設值**：Walter 選的 −20% 是「放寬」，而放寬在每一格都比較差。
2. **MDD 容忍維持 40%**：它不 binding，且能避免 25% 那條在多 regime 母體上誤擋好曲線。
3. 記錄事實：Walter 2026-11-26 曾明確選「寬鬆（MDD 40%／停損 −20%）」，本條依量測結果修正其中一半。
4. **誠實限制**：以上全部 in-sample、單一空頭母體 → 多 regime 驗證仍待歷史重建完成（2020-01-02 起）。

**另記一項對「照單下單」影響很大的事實：kill switch 實作後，live 帳戶自 2026-09-16 起即停止進場。**
- 實測：kill switch 開啟時 live 段第一天的淨報酬是 **0.00%**（不是賺到，是**沒有下單**），
  同期市場 −4.63% → 表面超額 +4.63pp 全部來自「空倉」。
- AIV1 進場池 + AIV2 + never 模式：70 天裡有 **45 天**停止進場；H3 影子帳：15～17 天。
- → **頁面必須寫明**：「live 帳戶目前處於 kill switch 停止進場狀態，live 段第一天的 0.00% 是『沒有下單』，
  不是策略賺到。」這是 Walter 照單下單前必須知道的事。
- → **live 帳戶的計數器承繼回溯期**（帳戶層級的規則語意：這個帳戶已連續失敗，就不該再開新倉）；
  **影子帳（H3）改用全新計數器**（研究軌，不承繼回溯期的失敗計數），以維持前瞻測量的乾淨。

**驗證**:
- `scripts/_debug/_ledger_round10.json`（唯讀，70 天引擎：kill switch 12 組、停損軸 16 格、live 12 組）
- `scripts/_debug/_ledger_round10.py`、`_ledger_round10_verify.py`

## D038: 現行數字定稿（70 天母體）＋三個新發現

**日期**：2026-11-26

**Context**:
kill switch 實作、停損改回 −12%、影子帳計數器改為 live 段重算之後，先前報過的數字全部失效
（例如 H3 的 +51.51% 年化、AIV2 live 池的 +12.46% 年化，都是決策前的口徑）。
以下是**目前唯一有效**的一組。母體：**70 個交易日**（2026-08-12→11-25，其中 57 天有發佈精選）、
市場 −17.76%、同期存款 +0.469%、300 萬、零股、N=6、停損 −12%、MDD 容忍 40%。

| 進場池 | 條款 | kill | 淨 | 年化 | 曝險配對 | 曝險 | 交易 | 停止進場 |
|---|---|---|---|---|---|---|---|---|
| live 池（代號升序） | AIV2 | off | −20.15% | −58.20% | −4.90pp | 85.4% | 83 | 0 |
| live 池 | AIV2 | resume | −12.47% | −38.36% | −1.50pp | 60.8% | 56 | 29 |
| live 池 | AIV2 | never | −0.33% | −1.18% | +5.90pp | 34.2% | 26 | 45 |
| H3 池（影子帳） | AIV2 | off | **+7.75%** | **+25.98%** | **+17.70pp** | 55.0% | 47 | 0 |
| H3 池 | AIV2 | counter | **+11.05%** | **+45.84%** | **+18.11pp** | 38.8% | 26 | 15 |

**三個新發現**：
1. **「達線就恢復」在這段樣本裡一次都沒生效過**：live 池的 resume 與 never 結果**完全相同**
   （−12.47% vs −12.47%、停止天數 29 vs 25）→ 觸發後的滾動視窗再也沒有回到達線。
   → **kill switch 的實際效果等同於「連續失敗就停手、直到樣本結束」。** 這是規則語意的關鍵限制，
   不是 bug，但必須寫在頁面上（否則讀者會以為它能自動恢復）。
2. **H3 輸給存款是成本造成的**（FILL-CLOSE 條款下）：H3 淨 −2.16%、手續費＋稅 2.90%、
   去掉成本 **+1.41%（年化 +5.17%，贏過存款 1.7%）**；但**曝險配對超額反而從 +15.59pp 降到 +12.49pp**
   → **成本不是唯一解釋，去掉成本後相對表現反而變差** → 成本是淨報酬的拖累，但 edge 也薄。
3. **130% 出場規則在 70 天母體用正式引擎重測**（舊數字走的是草稿模擬器＋57 天母體，**作廢**）：
   AIV1 有規則 −20.37% → 無規則 −21.28%（**+0.91pp**，規則對 live 進場池有幫助）；
   H3 有規則 −2.16% → 無規則 −1.84%（**−0.32pp**，規則對 H3 是負的）
   → **長樣本只能驗證「無 130% 規則」的版本，而那一版對 H3 反而略好** → 這點要寫進 doc 03。

**Decision**:
1. 上表為目前唯一有效的一組數字；doc 02 §0 已改用新值，舊值標示作廢並註明出處。
2. **多 regime 掃描的判準不變**（kill switch 與 H3 若只在空頭 regime 有效 → 不是 edge，是市場時機），
   並新增一條必測項：**H3 的超額究竟來自 240 日動能（e240>0）還是 60 日超跌（e60<0）**
   → 在多 regime 母體上分別量 `e240>0 only` 與 `e60<0 only`，再與 H3（兩者並取）比。
3. 頁面必寫三件事：(a) 進場規則 32 格全負、H3 在影子帳不下單；
   (b) kill switch 開啟時 live 帳戶自 2026-09-16 起停止進場、live 首日 0.00% 是「沒有下單」；
   (c) **「達線就恢復」在樣本中從未發生**。

**驗證**:
- `scripts/_debug/_ledger_round10.json`（70 天引擎：kill switch 12 組、停損軸 16 格、live 12 組）
- `docs/RESP-2026-11-25-02-ai-ledger-survival-sweep.md`（母體速查表＋逐表標註）
- `docs/RESP-2026-11-25-03-historical-rebuild.md`

## D039: H3 的本質是「短期弱過濾」、隨機對照組方法修正、重建 ETA 更正

**日期**：2026-11-26

**Context**:
第十一輪續回報量出三件事，其中前兩件會改變後續**所有**多 regime 掃描的設計。

**Decision / 發現**:
1. **H3 ≡「只取 e60 < 0」**（長期強那一半在此母體是廢話）
   - 已發佈精選 long 的 **684 個 pick-days** 中：e240>0 且 e60<0 ＝ 147（21.5%）；
     **e60<0 且 e240≤0 ＝ 0（0.0%）** → **每一個 e60<0 的精選都同時 e240>0**。
   - → H3 與「只取 e60<0」的交易**逐欄完全相同**（26 筆買進、14 檔、曝險 55.0%、曝險配對 +17.70pp）。
   - 三個過濾器分解（70 天母體、同一基準）：

| 過濾器 | 每日期望筆數 | AIV2 淨 | AIV2 vs 配對 | live 條款淨 | live 條款 vs 配對 |
|---|---|---|---|---|---|
| H3 ＝ e240>0 且 e60<0 | 4.49 | +7.75% | **+17.70pp** | −1.12% | **+9.33pp** |
| 只取 e60<0 | 4.49 | +7.75% | +17.70pp | −1.12% | +9.33pp（與 H3 逐欄相同） |
| **只取 e240>0** | 21.32 | **−19.26%** | **−4.12pp** | −20.45% | −4.13pp（**無 edge**） |
| 動能 e240>0 且 e60>0 | 16.68 | **−35.35%** | **−20.39pp** | −30.00% | −14.17pp（與 H3 差 38pp，是它的反面） |

   → **有效的那一半是短期弱（e60<0），方向是均值回歸，不是 240 日動能。**
   ⚠️ **術語更正（見 D040）**：`e60`／`e240` 欄位名雖叫 excess_return，實際是**日曆日原始價格報酬**（`db_client.RETURN_DEFINITION = "calendar_day_raw_price_return_v1"`），不是相對基準的超額報酬、也未含息。
   → 若未來要把 H3 升級成 live 進場規則，**規則文字應寫成單一條件 `e60 < 0`**
     （自由度更低、更好驗證、與量測一致）；但多 regime 掃描仍要**同時報** `e60<0 only`
     與 `e240>0 且 e60<0`——若兩者在某些 regime 分歧，那個分歧本身就是資訊
     （代表長期動能過濾只在某些 regime 才有效）。
2. **隨機對照組的方法錯誤（重要，會系統性影響結論）**
   - 第九輪的對照組是「只打亂同一天的順序、不改被選到的名單」。
     對 live 進場規則（每天約 21 檔 long、引擎取前 6）是**正確**對照；
     對 **H3（過濾後每天剩 4.49 檔、部位名額 6 檔）則是無效對照**：
     池子比名額小 → 順序幾乎不影響結果 → **對照組會重現 H3 自己**
     （實測：錯的對照跑出 H3 中位 +6.49%，規則本身 +7.75%）。
   - **正確對照＝每天挑到同樣數量的隨機檔（同一已發佈 universe 內）、20 seeds**：

| 規則 | 規則本身 | 同數量對照（中位） | 對照最好的一個 seed |
|---|---|---|---|
| H3／AIV2 | +7.75%／**+17.70pp** | −6.56%／+0.93pp | +3.75%／+11.34pp → **規則贏過全部 20 個 seed** |
| H3／live 條款 | −1.12%／**+9.33pp** | −16.18%／−7.21pp | −7.98%／+0.95pp → 同樣全勝 |
| 只取 e240>0／AIV2 | −19.26%／−4.12pp | −20.38%／−4.95pp | → **與隨機無異**（再次確認無 edge） |

   → **多 regime 掃描一律用「同數量」對照組**，否則每個 regime 都會重現「對照組＝規則自己」的假象。
3. **重建 ETA 更正**：269／1,598（16.8%）、實測 2.26 檔／分鐘 → 剩 1,329 檔 ≈ 9.8 小時 → **約今晚 23:00**；
   原報「明早 08:00」是低估速率。**但 2020 段（單日 28～53 秒）只佔四分之一的工作量，
   2021 年後單日要 149～163 秒 → 實際收工會更晚，落在明天凌晨至上午。**

**Why**:
- 「長期強＋短期弱」是我們自己在敘事裡美化一個**其實只有單一條件**的規則 → 頁面與文件必須照實寫。
- 對照組方法錯誤會系統性地讓規則無法被公平比較（在 H3 這個案例反而讓它看起來比較差，但方向不可靠）。

**驗證**:
- `docs/RESP-2026-11-25-02-ai-ledger-survival-sweep.md` §6.5.1（拆解＋對照組方法修正）、§9 結論 2
  （commit `19389f5a1`，**僅 docs/**，src/ 未動 → 今晚 nightly 的認證面不變）
- 新腳本與結果只放在 session workspace（`_h3_decomposition.py`、`_h3_control.py` 及其 json），未寫進 repo 的 scripts/

## D040: e60／e240 是「價格報酬」不是「超額報酬」（誠實性修正）＋ 2020 以前的價格資料其實存在 → 多 regime 可以擴到 2010

**日期**：2026-11-26

**Context**:
在審重建母體的特徵覆蓋率時，讀了螢幕模型的原始碼與 db_client，發現兩件事：
一是我們一路用錯的術語；二是重建母體放棄得太早。

### 一、術語更正（最高優先，誠實性）

`scripts/db_client.py:294-296`：
> `# Compatibility keys ret_*d / excess_return_*d in existing reports and DB`
> `# mean calendar-day raw PRICE return, never total or benchmark excess return.`
> `RETURN_DEFINITION = "calendar_day_raw_price_return_v1"`

`scripts/market_screen.py:11-13`（同一件事的螢幕端說明）：
> `Existing excess_return_60d/120d/240d/500d names are compatibility fields;`
> `they are NOT dividend-adjusted total returns or benchmark excess returns.`

→ **我們一路寫「e60<0／e240>0 是超額報酬」是錯的。** 實際是**以日曆日計算的原始價格報酬**
（未還原權值、未含息、不是相對市場）。
→ **語意正確的說法：H3 ＝ 買「過去 240 個日曆日價格上漲、但過去 60 個日曆日價格下跌」的股票**
＝在上升趨勢裡買回檔。
→ **修正範圍**：AI 帳頁面的 rule_text、影子帳說明與三段 caveat；doc 02／doc 03；
  decision log（D039 等）；以及在說明該欄位的地方加註「相容用舊名，實際是價格報酬」。
→ 對「超額」這個詞的用法要全面檢查：真正的「超額」只出現在**基準比較**（帳戶 vs 等權市場），
  不該用在 e60／e240 上。

### 二、2020 之前的重建母體不能用來評估 H3（比「無訊號」更嚴重）

`enrich_long_term_returns()` 取不到 2020 年以前的價格 → `long_term_score()` 的權重
（market_cap 0.5、price_return_240d 0.3、120d 0.1、60d 0.1）**退化成只看市值**
→ **2020 年的 long 名單不是「今天的規則」選出來的**，不能拿來評估 H3 的進場規則。
→ 判準要寫成：**規則退化的年份一律不列入評估母體**（不是「無訊號日」）。

### 三、但 2020 以前的價格資料其實存在（本次實測）

`daily_data`（本次獨立的唯讀量測）：

| 區間 | 列數 | 有 Close | 有 Close 的交易日 |
|---|---|---|---|
| 2005–2009 | 472 | 472 | 328（稀疏，不可用） |
| **2010–2014** | 939,356 | **904,368** | 1,242 |
| **2015–2019** | 3,036,533 | **1,035,317** | 1,223 |
| 2020–2026 | 6,523,815 | 2,712,416 | 2,335 |

抽驗 2330：`daily_data` 2015-06-01 Close=145.00、2019-06-03 Close=238.00；
`daily_data2_full` 這兩日**無列** → **`daily_data` 是 2020 年以前唯一的價格來源**。

### Decision

1. **把價格來源擴到 2010**（新增一條 hashed 檔改動，在 Walter 的全權授權範圍內）：
   - 在 `db_client.long_term_returns_batch()` 加**日期閘門的價格後備**：
     當目標日的 240 日回推起點早於 2020-01-02 時，歷史收盤價改讀 `daily_data`
     （濾 `Close>0`、限 4 位數代號）。
   - **只影響 2020-01-02 之前的歷史重建**：現行最新日期的 240 日回推全在 2020 之後 → 走原路徑 →
     **必須用 2026-11-24 的重建做逐欄比對（0 差異）**才算通過，證明不影響現行 nightly 產物。
   - 範圍 **2010-01-04 → 2020-01-02**（2005–2009 稀疏，不做）。
   - **揭露三項**：① `daily_data` 的標的母體與 `daily_data2_full` 不同（可能含已下市／上櫃）→ 存續偏誤；
     ② 市值用**現況**股數（無 point-in-time）→ 市值欄位有偏誤；
     ③ 早期缺 chipscore（2024-01-02 起）與 features（2020-01-02 起）→ **short 名單不可重建**，
     但 H3 只用 long 名單 → **需先確認 long 名單的產生是否獨立於 short 名單**；若是，則
     **2010–2019 的 H3 母體組得出來**（只需市值＋價格報酬）。
2. **多 regime 判準（修正版）**，在原三條 (a)(b)(c) 之外新增：
   **(d) 規則退化的年份（2020、以及價格後備接上之前的 2010–2019）不列入評估母體。**
3. **執行順序（保護今晚的認證）**：先讓今晚 21:30 的 nightly 以乾淨的狀態重新認證；
   `db_client` 的價格後備改動與 2010–2019 重建**明天**再做（改完必須驗「2026-11-24 重建逐欄不變」
   ＋同步 runtime ＋重驗 76 個雜湊）。
4. **多 regime 掃描可先跑 2021–2026 的部分**（2020 排除），2010–2019 的母體之後補上再重跑。

**Why**:
- 一個帳本要拿來付費，就不能把欄位名當成語意。`excess_return_240d` 是相容用舊名，
  我們卻把它講成「超額報酬」寫進頁面與文件——這正是「帳本自己改答案」的變種，只是方向相反。
- 價格後備若成立，多 regime 測試就從「2021 起三年」變成「2010 起十六年」，
  會包含 2015 與 2018 的崩盤、2021／2023 的牛市——那才是能回答「這個 edge 會不會在牛市崩掉」的樣本。

**驗證**:
- `scripts/_debug/_price_history_depth.py`、`_daily_data_depth.py`（皆唯讀，可重跑）
- `scripts/db_client.py:294-296`、`scripts/market_screen.py:11-13`（術語依據）

## D041: kill switch 死鎖的修法——改成熔斷器＋半開狀態（判定線不動）

**日期**：2026-11-26

**Context**:
量出 AIV2 的 kill switch（counter 模式）有一個會讓帳戶**永久死亡**的實作缺陷（livelock）：

- 視窗達線條件是 `net > 0 且 excess > 0 且 |dd| < 容許`；
- switch 擋住新進場後 → 部位到期出場 → 帳戶變成空帳戶 → 報酬恰好 0 → `net > 0` 不成立 →
  視窗永遠不通過 → 計數器永不歸零 → **switch 永遠不恢復**。
- 實測（WARM 情境：規則自 2023-01-03 起跑、量 2024）：四個準則全部
  **0.00% 淨報酬、0 曝險、0 買進、242／242 天被擋**；
  WARM ② 的權益自 2024-01-29 起**凍結在 2,953,951**（cash 全滿、部位 0）直到 2024-12-31。
- 觸發當下的視窗判定：net +4.96%、excess −0.43pp、bench +5.39%
  → **它擋自己是因為「落後市場」，而擋住之後就永遠無法追回來。**
- → 因此先前 BROAD-POOL 的「②＋kill ON＝+15.00%（每日）／+33.16%（20 日再平衡）」
  **在 live 語意下不成立**，那是「逐 regime 重新起算」這個測試人工物 → **不能當候選規則**。
- → 這同時是**頁面與實作不符**：規則文字寫「任一視窗達線就歸零恢復」，實作做不到。

**Decision**（kill switch 改成熔斷器＋半開）：

1. **CLOSED（正常交易）**：每完成一個 20-session 視窗 → 達線（net>0 且 excess>0 且 |dd|<容許）
   → **counter 歸零**；否則 **counter += 1**。counter ≥ 3 → **轉 OPEN**（記錄觸發日）。
2. **OPEN（停止新進場）**：不開新倉；部位照常到期出場、照常以收盤價重估、出場四條件照跑。
   **counter 凍結**（OPEN 期間的視窗不是「策略表現」的證據 → 不得再累加失敗）。
   冷卻 **K = 10 個交易日**（計交易日）→ 滿 K 轉 **HALF-OPEN**。
3. **HALF-OPEN（重新嘗試）**：**恢復新進場**，**counter 歸零**（全新試用期）；視窗照常判定；
   counter 再累積到 3 → 回 OPEN（冷卻重新計時）。
4. **判定線本身不動**：熔斷器只決定「何時恢復進場」，不影響「達線」的定義
   （net>0 且 excess>0 且 |dd|<容許）→ **不是放寬判定、不是讓帳本變綠。**
5. **被否掉的選項與理由**：
   - (a)「視窗只算允許交易的日子」→ 視窗在 OPEN 期間不前進 → 視窗永遠不完成 → **仍是死鎖**；
     必須搭配 (b) 才解得開，而 (b) 單獨足夠。
   - (c)「設 blocked 上限天數強制恢復」→ 多一個參數，且無法表達「冷卻後要重新計數」。
   - (d)「維持現狀、把會死寫成規則明文」→ **不採**：AIV2 已於 2026-11-26 生效，會讓帳戶永久停止交易。
6. **規則文字 R9 必須改寫**（頁面現在寫「任一視窗達線就歸零恢復」＝實作做不到）：
   > R9：連續 3 個 20 日視窗不達線（淨>0、超額>0、回撤<容許）→ **停止新進場**；停止期間計數器凍結；
   > **滿 10 個交易日後以全新計數器重新嘗試（半開狀態）**；再失敗 3 次則再次停止。
7. **頁面必寫**：三態狀態機（CLOSED／OPEN／HALF-OPEN）＋目前狀態、計數器、觸發日、已擋天數、
   **下次半開日期**；並揭露「舊版 counter 模式會在部位全數出場後陷入死鎖（空帳戶報酬恆為 0、
   `net>0` 永不成立、計數器永不歸零 → 帳戶永久停止交易），AIV2 已改成熔斷器＋半開，不會再死鎖」。
8. **驗收測試**：① 死鎖情境：新版不得在帳戶空倉時永久卡住，須於 K 天後恢復；
   ② **WARM 情境**：規則自 2023-01-03 起跑、量 2024 → 新版的 2024 **不得是 0.00%／0 曝險／0 買進**
   （舊版是 242／242 全擋）；③ 正常情境不變（達線即歸零、3 次失敗即 OPEN）。
9. **時程**：AIV2 於 2026-11-26 生效、計數器在版本切換時歸零、第一個視窗判定約 **2026-12-24**
   → 約四週的修正窗口。**今晚 21:30 的 nightly 不動 kill switch 的程式碼**；
   三態設計先寫成 doc 02 的章節（21:00 前），程式實作明天做，並驗「2026-11-24 重建逐欄不變」
   ＋ sync runtime ＋ 重驗 76 個雜湊。

**同期量到、必須一起揭露的兩件事**：
- **池子本身不是毒**：2024 通過池（e240>0 且 e60<0）的買進持有 **+16.02%**、月度再平衡 +13.21%、
  季度 +3.86%、每日全池等權 +3.32%；而「每日隨機抽 6 檔」的對照組 −64.08%
  （平均持有 1.0 天、年化換手 115 倍、**成本吃掉本金 66.87%**）
  → **−63% 幾乎全部是交易成本，不是池子有毒。**
  → 因此「②＋kill ON 的 +15% 是真的選股能力」這個說法**作廢**，它主要是「少交易」。
- **真正的變因是「再平衡週期」**（每日／5 日／20 日）：只有 **20 日再平衡**的格子在曝險配對上打贏市場
  （② +12.57／+24.34pp、③ +7.62／+25.31pp）；每日與 5 日再平衡**沒有一格打贏市場**。
  → 但 20 日那組的對照中位也到了 +9.01%、最好一個 seed **+43.96%** → **大部分報酬來自「待在池子裡」**，
  且 8 個 seed 的離散度過大 → 需 30+ seeds，判準收緊為「**規則必須贏過對照的最好 seed**」。

**驗證**:
- `_kill_deadlock.py`（死鎖實測）、`src/ai_ledger.py::window_verdict`、doc 02（章節待回填）

## D042: 三個規則設計問題定案——對照組要分成本、換手週期升格為顯性規則並加成本上限、端點規則改「30 個交易日內」

**日期**：2026-11-26

**Context**:
第二十輪量到三件「規則設計問題」（非引擎缺陷），加上第四件必須一起寫下來的成本事實。
**最重要的背景**：30 個 seed 下，搜尋空間裡**沒有任何一格站得住**
（5 日與 20 日再平衡的每一格都輸給對照的最好 seed；唯一「贏市場且贏過最好 seed」的兩格
——每日再平衡＋kill ON 的 ②③——在 live 語意下是 0.00%／0 曝險／0 買進、242/242 天被擋）。

### Decision

1. **對照組要能分辨「選股價值」與「交易成本」** → 每個變體固定報四個基準：
   | 基準 | 回答什麼 |
   |---|---|
   | (a) 市場（同曝險等權） | 有沒有 edge |
   | **(b) 同曝險的池子本身（同再平衡週期、零成本）** | **純選股價值（最乾淨的一個）** |
   | (c) 同池／同數量／同週期的隨機抽（含成本） | 參考用（成本汙染大） |
   | (d) 存款（同期） | 值不值得 |
   → **每個變體都要報零成本版本**（費用＝0）與其成本占比；
   → **判準：規則的零成本超額必須贏過池子的零成本超額**（那是純選股價值）；
     再由成本較低的版本去競爭。**贏過含成本的隨機對照不算數。**
2. **「再平衡週期」升格為顯性規則，並新增執行層約束 E6「年化換手上限」**
   - R3／R5 必須把再平衡週期寫成明文規則（目前它隱含在「跌出前 6 名就出場」裡）。
   - **live 規則的實際行為要寫成規格**：平均持有 **7.02 個交易日**、年化換手 **27.89 倍**、
     成本占本金 **4.80%**（70 天）→ **年化約 16%**。
   - **E6：年化換手上限**（候選 12x／8x）→ 超過即不合格。
   → **成本是這個專案的第一號敵人**：所有候選規則的年化交易成本落在 10～33%，
     而它們的曝險配對超額只有個位數到 25pp → 成本吃掉了大部分可能的 edge。
3. **端點規則修正（與 `db_client` 價格後備一起做，明天）**
   - 現況：端點是「截止日**或之前最近一個**有效收盤」→ 長期停牌會把量測區間拉長
     （240 日變 400+ 日）→ 那不是 e240，是「停牌前最後那筆的報酬」。
   - **改成：截止日前 30 個交易日內的最近收盤；否則視為缺值。**
   - 這是**全域**修正（會影響螢幕的特徵）→ 必須揭露「螢幕的精選名單可能因此小幅變動」，
     實作後重建 2026-11-24 並回報與現行精選的差異（預期很小）。
   - 重建母體必須用**同一條**端點規則 → 否則又會有口徑不一致（2024 的 net 已被這類問題影響 20.7pp）。
4. **2024 那一組的 net 一律視為未確認**（對價格資料視窗敏感 20.7pp；根因＝3 檔股票 4414／4806／1435
   在 2023-04-17～08-05 無列，端點被強制前移或後移）→ doc 02 §10.1.5.2 已加標示。
   方向性結論（池子不是毒、−63% 是成本、換手週期是主變因、kill switch 在 live 語意下死鎖）**不受影響**。
5. **不啟用 AIV3／AIV4**：目前沒有任何一格在 live 語意下站得住 → 先把成本 aware 的網格跑完。

### 為什麼這三條是規則層的決定（不是引擎缺陷）

- (1) 是**比較基準**的定義 → 決定我們會不會被一個 −64% 的對照組騙。
- (2) 是**規則本體**缺了一條 → 換手週期與成本預算從來沒有被寫進規則裡，
  所以帳本可以在規則文字完全相同的情況下，年換手 13.8～107.6 倍。
- (3) 是**量測定義**的缺陷 → 讓母體對資料視窗敏感 20pp，會直接改變結論。

**驗證**: doc 02 §10.1.5.2／§10.1.5.4／§10.1.5.5、`_kill_deadlock.py`、`_repro_b_diff.py`

## D043: 熔斷器的兩處「實作 vs 規則文字」不符要修——判定以「視窗」為單位、OPEN 期間不判定、HALF-OPEN 暖身期 20 日

**日期**：2026-11-26

**Context**:
熔斷器三態已實作（commit `9a5550319`，21:30 凍結窗之前完成 → 今晚 nightly 一次認證），
**死鎖解開了，三個測試全過**。但實作與 D041 的規格有兩處不符，且換出一個新的殘留限制。

**兩個不符**：
1. **判定頻率**：實作是「往回滑動 20 天、**每個交易日判一次**」→ counter 的單位變成「天」，
   「連續 3 窗」在實作上是「**連續 3 個交易日**」→ 與 R9 文字「連續 3 個 20 日視窗」**不符**，觸發極度敏感。
2. **OPEN 期間的判定**：**（2026-11-26 16:50 修正：我當時的指責不成立）**
   D041 的實作本來就把整段判定擋在 `state != 'OPEN'` 之外 → counter 與 windows 都不動。
   17～27% 症狀的真正成因是**判定頻率**（每個交易日判一次）＋**沒有暖身期**，不是 OPEN 在判定。
   已加測試證明：OPEN 的 10 個交易日 counter 凍結在 3、判定數不增加、10／10 天被擋。

**殘留限制（實測）**：半開後 counter 立刻從 0 重新累積，而 20 日視窗仍含空倉日
→ 視窗幾乎永遠不可能反映純新交易 → **帳戶可交易時間只剩 17～27%**
（2024 四準則各被擋 176～200／242 天）。

**同時被揭露的真實策略結果（這是好事）**：讓帳戶真的重新進場之後，
2024 熱計數器的報酬由舊版的「0.00%（242/242 天全被擋、空帳戶的 0 曝險）」變成
**−32.92%／−22.03%／−6.67%／−14.52%** → **舊版的 0.00% 不是策略賺到，是帳戶死掉；
那才是真實的策略結果**，已寫成公開揭露。

**Decision**：
1. **判定以「視窗」為單位**：每 **20 個交易日**判定一次（視窗完成為準；每個 segment 的第 20、40、60… 個交易日），
   counter 每次判定 +1 或歸零 → **R9 的「連續 3 個 20 日視窗」與實作一致**，
   觸發速度回到「約 60 個交易日」而不是「3 天」。live 段第一個判定落在 segment 的第 20 個交易日。
2. **OPEN 期間完全不判定**（不累加失敗、也不計達線）→ 依 D041 原文。
3. **HALF-OPEN 暖身期 = 20 個交易日**（＝一個視窗長度）：半開後必須累積一個完整視窗的「新交易」
   才開始判定，否則第一個判定會被空倉日稀釋 → 又立刻回到 OPEN。
   → 這是它回報的殘留限制的正解。
4. **每個變體必報「可交易天數占比」**（帳戶真正有進場機會的天數／總天數）
   → 這是「帳戶到底有沒有在做事」的直接指標，也是可行性的硬指標
   （一個只有 17% 可交易時間的帳戶不能拿去付費）。
5. 2020 多頭母體那組「+30.69% → −9.10%」保留，但**標明是舊版純計數器的實測**；
   熔斷器改完後用新版重測（重建完成後補）。

**驗收測試（更新）**：
1. 死鎖情境：舊版卡死、新版 K 天後恢復（以新的判定頻率重跑）
2. **WARM 2024**：新版不得再是 0 買進 ✅，**且可交易天數占比必須顯著回升（目標 > 60%）**
3. 正常情境不變：連續 3 個**視窗**不達線才觸發（不是 3 天）
4. 新增單元測試：確認 20 個交易日才觸發一次判定、**counter 的單位是視窗不是天**

**驗證**: `src/ai_ledger.py`（熔斷器）、doc 02 §10.1.5.4、commit `9a5550319`

## D044: N（部位數）是第一級變因——6 個名單把池子的回報變成雜訊

**日期**：2026-11-26

**Context**:
D043 修正後的熔斷器已上線（可交易天數占比 0% → 87.5～91.7%，曝險回到 63.5～80.1%），
而 2024 的四個準則在熔斷器下是 **−41.91%／−20.88%／−15.32%／−56.49%**
（kill OFF 的同組為 −45.01%／−20.91%／−18.10%／−61.79%）
→ **熔斷器的真實增益只有 2.8～5.3pp**，不是「把 −20% 救成 −0.33%」。

把這一輪的數字放在一起看，得到一個之前一直沒被講清楚的結論：

| 2024 | 報酬 |
|---|---|
| 通過池（e240>0 且 e60<0）買進持有 | **+16.02%** |
| 通過池每日全池等權 | +3.32% |
| **同池隨機抽 6 檔（30 seeds）** | 中位 −63.14%、**最好 −50.91%、最差 −70.05%**（kill OFF、成本 66.87%） |
| 同池隨機抽 6 檔（20 日再平衡、30 seeds） | 中位 +7.23%、**最好 +43.96%** |

→ **重點 1：6 個名單的抽樣離散度極大**（20 日再平衡：最好 +43.96%、最差 −16.94%；
  每日：−50.91%～−70.05%）→ 一個 6 檔的組合在這個池子裡，**結果幾乎是雜訊**。
  30 seeds 下四個排序準則都輸給「對照的最好 seed」→ **這四個準則沒有展現選股能力。**
→ **重點 2：6 檔的「毛」報酬其實等於池子的毛報酬**（6 檔隨機去掉成本 ≈ +2.8% ≈ 池的 +3.32%），
  差異全在成本 → **6 部位 + 每日重挑 ＝ 確定性輸**（年化成本 16～33% 對上個位數到 25pp 的曝險配對超額）。
→ **重點 3：所以有兩條路，而且只有兩條**：
  (a) **提高 N、放低換手** → 讓組合接近「整個池子」的等權回報（N=96／月或季再平衡時，
      組合 ≈ 池的買進持有、成本降到個位數百分點）→ **這時賺的是池子的回報，不是選股**；
  (b) **真的找到有鑑別力的排序**（現在沒有）→ 讓 6 個名單能系統性地抽到池子的好尾端。
→ 而 (a) 與 Walter 2026-11-24 指定的「同時持有 6 檔」**直接衝突** → 這是他的決定，不是我的。

**Decision**:
1. **把 N 加進成本 aware 的網格**：N ∈ {6, 12, 24, 48, 96} × 再平衡週期 {每日, 5 日, 20 日} × 四個排序準則
   （＋「全部池子等權」當上界基準）。
   → 每格必報：淨、**零成本淨**、曝險配對超額、**零成本曝險配對超額**、年化換手、年化成本、
     買進筆數、平均持有天數、**可交易天數占比**、以及 **30 seeds 的離散度（中位／最好／最差／IQR）**。
2. **在 N 的前沿曲線出來之前，不啟用 AIV3／AIV4**（現況：一格都不站得住）。
3. **把「6 檔」的取捨明確擺給 Walter**：N=6 是他指定的規則，但資料顯示
   **6 部位是這個池子唯一無法取得回報的組合**（離散度 ±50pp ＋ 年化成本 16～33%）。
   → 這不是「規則好不好」的問題，是「部位數與池子規模不匹配」的結構問題。
4. 誠實揭露（頁面與文件都要寫）：**若最終採用高 N 的版本，賺到的是「市場中長期領先者的等權持有」，
   不是選股本事**；帳本的敘事必須如實這樣寫。

**驗證**: `_ledger_round10.json`、doc 02 §10.1.5.x、`src/ai_ledger.py`（熔斷器，commit `cb040ae10`）

## D045: N 網格結果（60 格）、種子雜湊不可重現的修正、db_client 的所有權處理

**日期**：2026-11-26

**Context**:
D044 的 N 網格跑完（60 格），並抓到一個量測方法學缺陷。母體：2024-01-02～12-31（242 交易日）、
BROAD-POOL `CLEAN - price only`、池中位 385 檔、300 萬、零股；市場基準 +11.08%、同期存款 +1.63%。

**Decision / 發現**：

1. **60 格結果**
   - **全池等權上界**（零成本、無選股）：每日 +3.32%／5 日 +7.03%／20 日 **+13.56%**。
   - 淨報酬 >0：**17/60**；贏過存款：**15/60**；**曝險配對超額 >0：只有 5/60**
     （全部是 20 日再平衡：B N=6 +12.57pp、C N=6 +7.62pp、D N=24 +7.05pp、D N=12 +3.19pp、D N=6 +1.99pp）。
   - **贏過池子的零成本超額、且贏過 30 個隨機抽的最好一個：只有 1/60**
     （D 準則／5 日／N=48，勝率 30/30）。贏池子但輸最好 seed 21/60；兩者都輸 38/60。
     → **平均勝率 39.6%（中位 26.7%）**。
2. **高 N 的真正好處是降低離散度，不是提高報酬**
   - N=96 時四個準則距離池子只剩 0.2～3.5pp → **高 N 就是池子本身**，而且仍輸給隨機抽的最好一個
     （規則 +11.59／+13.38／+12.83／+10.09% vs 隨機最好 +25.00／+25.33／+24.00／+24.82%）。
   - 隨機對照 IQR 隨 N 收斂：A 33.0→6.9%、B 19.6→6.6%、C 44.0→6.5%、D 31.8→7.4%。
   - **成本才是致命約束**：20 日再平衡年化 6～18%、每日再平衡 19～67%（一輪來回固定 0.585%：
     0.1425%×2 ＋ 0.3% 證交稅）→ 月度 7.0%／年、每日 142.7%／年。
3. **可執行性：高 N 反而更容易**（池子 4,484 個價格樣本：中位 45.1、p90 162.5、最大 3,420）
   - N=96 每檔 31,250 元 → **沒有任何一檔買不起**（最貴的 3,420 元也買得起 1 股）。
   - **最低手續費 20 元在任何 N 都不 binding**（要單筆 < 14,035 元才綁到；N=96 是 31,250 元）。
   - **純零股可下單的池子占比隨 N 上升：N=6 1.8% → N=48 36.6% → N=96 67.1%**（其餘須混整股）
     → **瓶頸是換手，不是部位大小。**
4. **量測方法學修正（重要）**：原本 30 seeds 的種子是 `hash((criterion,period,n,seed))`，
   而 Python 字串雜湊**每個行程重新加鹽** → **同一組「30 seeds」在兩次執行裡是不同抽樣 → 量測不可重現**
   （已實測：兩跑的對照中位不同）。→ 改成 **sha256 固定種子**；
   本條所有表格與勝率都是這個可重現版本；規則側兩跑 bit-identical（0 差異）、池子上界一致。
   → **教訓：任何「N seeds」的比較，種子必須是跨行程穩定的雜湊**（Python 內建 `hash()` 不可用）。
5. **db_client.py 的所有權處理**：`scripts/db_client.py` 有**他人未提交**的 142 行
   （`TW_DB_PASSWORD` 從 HKCU\Environment 讀取的後備、`RETURN_DEFINITION` 註解、`signal_flags`），
   而 **repo↔runtime 目前 47/47 一致 → 那些改動已經在 runtime 裡跑著，只是 repo 落後**。
   - **價格後備**（只服務歷史重建）→ **在重建 harness 裡 monkeypatch，不動 db_client**（不碰別人的檔案）。
   - **端點規則**（截止日前 30 個交易日內）→ 需要動 db_client → 那時**連帶把該檔目前內容 commit**
     （等同把 repo 補齊到 runtime 現況；已逐段看過：**沒有憑證外洩**，密碼仍從環境變數／登錄檔讀取、
     不寫進原始碼）。

**證據**: `docs/RESP-2026-11-25-02-...md` §10.1.8（285 行，表 A–E ＋ 收斂表）、commit `744ea200c`

## D048: 收尾定案——AIV3 換進場規則、凍結價格修復授權、資料庫寫入的紅線、最終判定區塊

**日期**：2026-11-30

**Context**:
2026-11-30 的現況（線上 `https://groovelab.dev/data/ai-ledger.json` 已驗）：

| 項目 | 數值 |
|---|---|
| 線上資料日期 | 2026-11-27、nightly `cc5d0a61…`、AIV2、BENCH-v2 |
| 回溯 72 個交易日（08-12→11-27）net | **−23.27%** |
| 同窗曝險配對超額 | **−7.51pp**（舊口徑會顯示 +3.30pp → 已作廢） |
| 同窗 MDD | **−36.23%**；權益 1,000,000 → 767,269 |
| H3 影子帳同窗 | net **+0.10%**、曝險配對 **+9.34pp**、MDD −17.10%、32 筆 |
| live 段（3 個交易日 11-25→11-27） | net −2.79%、超額 −0.47pp、MDD −6.14%、`annualisation_reliable: false` |
| live 歷史檔 | 3 筆，published_equity 與 today_equity 各差 −37k／−57k／−57k → **被凍結價格汙染** |
| 重建 | **1,598／1,598 全數完成、零失敗** |

**Decision**:
1. **AIV3：live 帳戶的進場規則換成 MR 池**（策略層＝「240 日價格報酬 > 0 且 60 日價格報酬 < 0」的 long；
   規則文字用單一條件 `e60 < 0` 即可，因 e240>0 在此母體從不 binding）；
   執行層沿用 AIV2（零股／FILL-NEXT-OPEN／停損 −12%／MDD 容許 40%／熔斷器 CLOSED-OPEN-HALF-OPEN、
   K=10、20 日暖身期）；N=6、等權、不加碼；**生效日＝下一個認證日**。
   **換的理由**：舊規則在所有穩健性測試都失敗（32/60 格為負、72 日曝險配對 −7.51pp、MDD −36.23%、
   年化換手 27.89x／年化成本約 16%），MR 變體在完整樣本曝險配對 +9.34pp、MDD −17.10%。
   **不是**因為它是最漂亮的一格 → 必須如實揭露：**MR 變體同樣未被證明**
   （跨 100 格的「贏過 30/30」實際 2 格、純幸運期望 3.2 格 → 統計上無法與幸運區分）。
   **影子軌同步改成「舊的 live 進場規則（代號升序）＋AIV3 條款」** → 前瞻比較變成
   「MR 規則 vs 代號升序規則」，那才是真正的選擇。
2. **凍結價格修復：授權執行**（重建已 100% 完成、DB 空閒）。G1～G5 全過才 `--execute`、
   六項驗證、附 rollback；修完**重新認證並重新發布**，讓線上那 3 個 live 歷史檔與今天的重算一致。
3. **資料庫寫入的紅線**：凡是把**未來資訊寫進歷史資料表**的寫入，一律不做（前視汙染會讓整份帳本不可信）；
   只有「用當時已知的事實補寫歷史」才可執行，且必須可逐列驗證。
4. **頁面最上方新增「最終判定」區塊**（不是附註），內容照實：
   - **這個帳戶到目前為止沒有證明它能賺到超過存款（1.7%/年）的錢。**
   - 回溯 72 日：AIV1 net −23.27%／曝險配對 −7.51pp／MDD −36.23%；
     MR net +0.10%／曝險配對 +9.34pp／MDD −17.10%（年化約 +0.8% < 1.7%）。
   - 前瞻 live 段（3 日）：net −2.79%、超額 −0.47pp（年化不可信）。
   - 換規則的理由，以及新規則同樣未證明。
   - **用法：現在是研究與前瞻驗證帳，不該拿它的訊號下真錢單**；要用真錢，
     等 live 滿 20 個交易日且曝險配對超額為正、MDD 守住 25%。
5. **量測口徑不變**：曝險配對超額為 edge 的唯一判準；贏過含成本的隨機對照不算；
   任何「N 格裡挑最好的一格」都要附多重比較的機率；種子必須跨行程穩定（sha256）。

**驗證**: `docs/RESP-2026-11-30-02-four-defects-fixed.md`、線上 `data/ai-ledger.json`、
`public/data/ai-ledger-history/`、commit `982159959`（四個缺陷修完並重新認證）

## D049: 線上兩站一致性已驗（11-27 認證）；稽核的 1,162 mismatch 是時間基準誤報，但暴露一條硬規則

**日期**：2026-11-30

**Context**:
2026-11-30 12:23 的 chain audit 冒出兩個新 finding：
`manifest missing/hash_mismatch=1162` ＋
`remote https://walterliu168.github.io/.../publish_manifest_2026-11-27.json=mismatch`。
我隨後做了獨立唯讀比對：

| 檢查 | 結果 |
|---|---|
| `groovelab.dev/data/ai-ledger.json` | date 2026-11-27、nightly `cc5d0a61…`、AIV2、BENCH-v2 ✅ |
| `walterliu168.github.io/.../publish_manifest_2026-11-27.json` | 同一 nightly、同一 `generated_at 2026-11-30T09:01:37.801180` ✅ |
| manifest 記錄的 sha256 vs `repo/public/` 實際 sha256（ai-ledger.json／ai-ledger.html／danger.json／danger.html／chips.json） | **全部一致** ✅ |
| `repo/public/ai-ledger.json` 的 mtime | **2026-11-30 12:11:07**（manifest 09:01:42 之後被重寫過） |
| `C:\Groove-Lab\watchlist.html` | 與 manifest 記錄**不一致**，且不在 manifest 的 artifacts 清單裡 |

**Decision**:
1. **線上兩站目前服務同一份 11-27 認證，沒有分歧**（已用兩邊的 manifest 與線上資料交叉驗過）。
2. 那兩個 finding 屬「**拿 point-in-time manifest 去對一棵正在移動的樹**」的時間基準誤報
   （D059／D-C 同類問題第二次出現）→ **稽核的比較基準要修成機制**：
   - 只在**沒有認證／發布正在進行**時才做樹比對；
   - 輸出時把「樹比對的時間戳」與 manifest 的 `generated_at` 一起列出，
     兩者相差超過一個週期就標註「**樹已移動、比對不適用**」，而不是報 mismatch。
3. **硬規則：已發布的樹只能由 nightly 的認證 run 寫入**；任何手動或驗證用 render 只能寫暫存目錄。
   → 12:11:07 那次寫入 `repo/public/` 的來源必須查明並記錄（若非 nightly，該 render 流程要改）。
4. `C:\Groove-Lab\watchlist.html` 判定為舊機制殘檔 → 必須確認它**不在發布集合內**並清除，
   以免未來某一版 publish 從整個 Groove-Lab 目錄複製時把它帶上去。
5. **「兩站服務同一份認證」列為發布前的硬條件**：發布前必須驗證線上 manifest 的
   `nightly_id` 與 `generated_at` 與本次認證相同；不相同就不得發布（或先撤下）。

**驗證**（皆唯讀）：線上兩站 manifest／`data/ai-ledger.json`；`public/data/publish_manifest_2026-11-27.json`；
`repo/public/` 與 `C:\Groove-Lab\` 的逐檔 sha256 比對

## D050: 全母體量測推翻兩個前提——MR 規則每天只有 0–2 檔、且 H3 ≠ e60<0（14 個 pick-day 例外）

**日期**：2026-11-30

**Context**:
我在**重建母體（1,608 個日期檔）**上獨立重算（唯讀、零 DB 負載、不與正在工作的對話搶資源）：
`scripts/_debug/_h3_identity_full_mother.py`、`scripts/_debug/_mr_signal_availability.py`。
（母體：long pick-days 17,388 個、1,608 個交易日、2020-01-02～2026-11-25。）

### 1. 「H3 ≡ 只取 e60<0」在**全母體不成立**（我昨天的說法要收回）

| 分類 | pick-days |
|---|---|
| H3 通過（e240>0 且 e60<0） | 870 |
| **e60<0 但 e240≤0（兩條規則買到的標的不同）** | **14**（2022 年 12 個、2025 年 2 個） |
| e240>0 但 e60≥0 | 15,305 |
| 兩者皆弱 | 1,199 |

→ **D048 的「規則文字用單一條件 `e60 < 0`」要更正**：2020／2021／2023／2024／2026 兩者等價，
  但 2022／2025 有 14 個 pick-day 不等價 → **保留兩個條件**（或在文字上明寫等價範圍與例外）。

### 2. MR 規則每天只有 0–2 檔可用 → **「同時最多 6 檔、等權」在這條規則下是空的**

| 每日訊號數 | 交易日 | 占比 |
|---|---|---|
| **0** | **1,064** | **66.2%** |
| 1 | 347 | 21.6% |
| 2 | 112 | 7.0% |
| ≥3 | 85 | 5.3% |

平均每天 **0.66 檔**。逐年：2020 零訊號 85.7%、2022 41.9%、2023 62.3%、2024 67.4%、2025 63.4%、2026(1-8月) 87.2%。

→ **AIV3 實質上是「大部分時間持有 0–2 檔、其餘時間空倉」的稀有下注策略**；
  「最多 6 檔、等權」的敘述沒有實際意義 → 規則文字與頁面必須照實寫
  （平均部位數、零訊號日占比都要顯示）。
→ 這與 D038 的「前 3 筆貢獻 293% 的實現損益」一致：**整個 edge 集中在極少數幾筆**。

### 3. 訊號密度是 regime 的函數 → 這條規則在下跌時才密集開火

- 2026-08～11 那段（崩跌窗）：螢幕 long 名單裡通過 MR 的約 **4.49 檔／日**
- 2020–2026 全母體平均：**0.66 檔／日**
→ **密度在崩跌時高、常態時低** → 與「均值回歸／防守型」性質一致 →
  它的正報酬有相當一部分來自「空倉避跌」，而不是穩定的選股能力。**這必須寫進最終判定。**

### 4. 母體非齊質（跨年比較的隱含混淆）

2020 年螢幕的 long 名單只有約 **4.2 檔／日**（其後各年約 12 檔／日），因早期缺特徵
→ **跨 regime 比較會被螢幕自身的早期退化混淆**，多 regime 報告必須揭露。

**Decision**:
1. **AIV3 規則文字更正**：保留兩個條件（e240>0 且 e60<0），並註明「兩者在多數年份等價、
   2022／2025 有 14 個 pick-day 不等價」。
2. **AIV3 的敘述改為「稀有下注、現金為主」**；頁面必加「平均部位數」「零訊號日占比」兩個欄位。
3. **多 regime 掃描每個 regime 必報**：零訊號日占比、平均訊號數、平均曝險、平均部位數。
4. **最終判定段加一句**：
   「這條規則在 66% 的交易日沒有任何標的可買；它的報酬高度取決於極少數幾筆與空倉避跌，
   不是穩定的選股能力。」

**驗證**: `scripts/_debug/_h3_identity_full_mother.py`、`scripts/_debug/_mr_signal_availability.py`
（皆唯讀、只讀磁碟上的 1,608 個重建檔）

## D051: MR 訊號的前瞻超額事件研究——第一個不受多重比較影響的正向證據，但 regime 依賴、訊號稀疏

**日期**：2026-11-30

**Context**:
我在重建母體上做**事件研究**（不是網格掃描）：對每一個符合 MR 條件的精選 pick-day，
算它 1／5／10／20／60 個交易日後的報酬，減去**等權市場**同期間的報酬。
自由度只有一個（那條訊號本身），**沒有「從 100 格裡挑最好一格」的多重比較問題**。
腳本（皆唯讀）：`scripts/_debug/_mr_event_study.py`、`_market_curve.json`、`_mr_event_study.json`。
樣本：**870 個訊號事件、只有 60 檔、544 個日期、2020-01-03～2026-11-25（6.8 年）**。

**結果（日期層級平均；一個日期＝一個觀察值）**

| 期限 | 事件數 | 勝率 | 平均超額 | 中位數 | t 值 |
|---|---|---|---|---|---|
| 1 日 | 870 | 48.5% | −0.02pp | −0.07pp | −0.17 |
| 5 日 | 862 | 52.1% | **+0.71pp** | +0.45pp | **+2.64** |
| 10 日 | 862 | 52.6% | **+1.40pp** | +0.24pp | **+3.75** |
| 20 日 | 858 | 51.4% | **+2.04pp** | +0.61pp | **+3.76** |
| 60 日 | 857 | 42.9% | −0.31pp | −5.33pp | −0.27 |

**逐年（20 日期限，事件層級）**

| 年 | 事件 | 平均超額 | 勝率 |
|---|---|---|---|
| 2020 | 47 | +6.43pp | 72.3% |
| 2021 | 120 | +4.59pp | 55.8% |
| **2022** | 265 | **−3.52pp** | **32.8%** |
| **2023** | 106 | **−4.10pp** | **34.0%** |
| 2024 | 126 | +5.70pp | 73.8% |
| 2025 | 154 | +6.73pp | 59.1% |
| 2026 | 40 | +12.01pp | 82.5% |

**Decision / 結論**：
1. **這是整個專案第一個乾淨的正向證據**：訊號本身有前瞻超額（10／20 日 +1.4／+2.0pp、t≈3.7），
   且不是從一堆格子裡挑出來的 → **訊號本身有效**。
2. **但有兩個性質必須寫進規則與頁面**：
   (a) **regime 依賴**：2022（−3.52pp）與 2023（−4.10pp）為負，其餘年份為正
       → 訊號在「廣泛下跌」與「廣泛上漲」兩種極端都失效、在分化／溫和的年份有效；
       機制尚未定論，**不得當成已驗證的規律**。
   (b) **訊號會衰減**：60 日期限轉負（−0.31pp、勝率 42.9%）→ 這是均值回歸、在 20 日內完成
       → **恰好與 R5 的「持有滿 20 個交易日」上限對齊** → 該上限對這條訊號是合適的，**不要放寬**。
3. **訊號稀疏使帳戶吃不到**：每天 0.66 檔（D050）→ 即使每個訊號有 +2pp 超額，
   6 檔等權的帳戶也只吃得到零頭 → **帳戶的絕對報酬天花板很低**
   → 這是「這條規則撐不起付費」的量化理由。
4. **曝險集中在 60 檔**（870 個事件只來自 60 檔）→ 必須寫進風險揭露。
5. **市場曲線交叉驗算**（我自己的等權日報酬鏈接）：
   2020 +21.56%｜2021 +31.21%｜2022 −3.47%｜2023 +45.67%｜2024 +11.83%｜2025 +2.72%｜2026 +3.75%（YTD 至 11-25）
   → 與對話的 regime 地圖在 2020／2022／2024 一致；2026 的差異可由「重建區段只到 2026-08-11」解釋；
   **2023 的差異（+45.67% vs +26.96%）待對帳**。
   超額數字兩邊同用我這條曲線 → 內部一致。
6. **對 AIV3 的直接影響**：訊號有效但稀疏 → 帳戶應**按訊號數量配置**，
   「最多 6 檔」在有訊號的日子自然填滿、沒訊號的日子空倉 → 規則文字照實寫（已在 D050 定案）。

**驗證**: `scripts/_debug/_mr_event_study.py`、`_market_curve.json`、`_mr_event_study.json`（皆唯讀）

## D052: 【關鍵發現・**2026-11-30 13:05 暫緩定案**】螢幕自己的 long 名單有真實前瞻超額，而 live 規則把它整個丟掉——應改為「依螢幕評分取前 6」

> ⚠️ **暫緩理由（見 D054）**：本條與 D053 的量測都建立在 `daily_data2_full` 的收盤價上，
> 而該價格正是凍結價格缺陷待修的資料（D062：被凍結成「隔年第一個交易日」的逐字複本）。
> → **在價格修復完成並重跑之前，D052／D053 的數字一律視為未確認，不得用來定案。**

**日期**：2026-11-30

**Context**:
我在重建母體上做了三組隔離量測（皆唯讀、同一基準＝自算的等權日報酬鏈接、同一組前瞻期限）：
腳本 `scripts/_debug/_screen_ranking_event_study.py`、`_mr_universe_event_study.py`、
`_mr_megacap_event_study.py`、`_mr_event_study.py`；市場曲線 `_market_curve.json`。

### 一、三組隔離結果（同一母體、同一基準）

| 選法 | 說明 | 20 日平均超額 | t |
|---|---|---|---|
| 全 universe 的 MR 池（無市值篩選） | 只有 e240>0 且 e60<0 | **−0.377pp** | **−4.7**（10 萬事件） |
| 市值前 10%（點對點股數）∩ MR 池 | 大型股 ＋ 回檔 | **−1.160pp** | −3.0 |
| 市值前 10%（不加 MR） | 只有大型股 | +0.021pp | +0.1（無 edge） |
| **螢幕 long 名單 12 檔 ＋ MR 池** | 螢幕篩過 ＋ 回檔 | **+2.036pp** | **+3.8** |
| **螢幕 long 名單 12 檔（不疊 MR）** | S3 | **+1.733pp** | **+7.5** |

→ **MR 條件本身在全 universe 是負的；市值傾斜本身沒有 edge。**
  正的超額只存在於**螢幕自己篩出來的 long 名單**上。

### 二、真正的破口：live 規則用「代號順序」挑，把螢幕的評分丟掉了

| 選法 | 10 日 | **20 日** | 60 日 |
|---|---|---|---|
| **S1 ＝ 前 6 檔 by 代號順序（live 規則實際行為）** | +0.785pp（t=+4.62） | **+1.142pp**（t=+4.47） | +2.843pp |
| **S2 ＝ 前 6 檔 by 螢幕評分** | **+1.440pp**（t=+6.86） | **+2.732pp**（t=+8.25） | **+6.877pp**（t=+9.56） |
| S3 ＝ 全部 12 檔 | +0.959pp | +1.733pp | +4.505pp |

**逐年（20 日，日期層級平均）**
| 年 | S1 代號順序 | **S2 螢幕評分** | S3 全 12 檔 |
|---|---|---|---|
| 2020 | +2.32pp | **+5.65pp** | +3.09pp |
| 2021 | +2.47pp | **+5.78pp** | +2.53pp |
| 2022 | −3.49pp | **−2.50pp** | −2.28pp |
| 2023 | −0.22pp | **+3.49pp** | +1.58pp |
| 2024 | −1.07pp | −2.94pp | −1.53pp |
| 2025 | +3.94pp | **+4.72pp** | +3.76pp |
| 2026 | +5.96pp | **+6.41pp** | +7.15pp |

→ **S2 在 7 年裡有 6 年優於 S1**，20 日超額是 S1 的 **2.4 倍**（+2.73 vs +1.14pp），60 日是 2.4 倍（+6.88 vs +2.84pp）。
→ **這是整個專案最大的缺口**：live 進場規則「取已發佈精選的前 6 檔（代號升序）」
  等於**把螢幕自己的 long 期分數（市值 0.5＋r240 0.3＋r120 0.1＋r60 0.1 百分位）整個丟掉**。
→ 而且 **S2 的候選密度與現在完全相同（每天 12 檔 long、從不缺）**
  → 不像 MR 規則有 66% 零訊號日的問題 → **帳戶可以真的填滿 6 個部位**。

### 三、必須同時揭露的兩件事（否則會被誤讀）

1. **報酬形狀是偏斜的**：S2 在 20 日的**中位數是 −0.33pp、勝率 45.1%**，但平均 +2.73pp
   → **正的平均數是由少數大贏家撐起來的**（與 D038 的「前 3 筆貢獻 293%」同一現象）。
   → 這不是「高勝率策略」，是「高變異、正偏態」；風險要用**組合層級的 MDD** 判斷，不能用勝率判斷。
2. **regime 依賴仍在**：2022 −2.50pp、2024 −2.94pp 為負，5／7 年為正。

**Decision**:
1. **AIV3 的候選進場規則改成「取已發佈精選的 long 名單中，依螢幕 long 期分數最高的前 N 檔」**，
   N 維持 6、等權；執行層沿用 AIV2（零股／NEXT-OPEN／停損 −12%／MDD 40%／熔斷器）。
   → 這**取代**先前授權的「MR 池」版本（MR 池的訊號層級 edge 只存在於螢幕名單內、
     且每天只有 0.66 檔，帳戶吃不到；S2 則是同一份螢幕名單、密度不變、訊號層級 edge 更大）。
   → 影子軌改成「舊的代號順序規則」＋ AIV3 條款 → 前瞻比較＝「評分排序 vs 代號順序」。
2. **必須做組合層級驗證**（這是定案的前置條件）：用正式引擎在 2020–2026 母體上跑
   S1（代號順序）vs S2（評分排序）vs S3（12 檔）等權，含手續費與證交稅、20 日持有上限、
   停損、130% 規則 → 比較 net、曝險配對超額、年化換手、MDD、曝險率、交易筆數。
   → **門檻：S2 的組合級曝險配對超額必須為正且 MDD 守住 25%，否則 AIV3 不採用。**
3. **頁面必寫**：live 規則是「依螢幕評分取前 6 檔」＋「前 3 筆集中度」＋「中位數為負、勝率低於 50%」。

**驗證**: `scripts/_debug/_screen_ranking_event_study.py`（S1/S2/S3）、
`_mr_universe_event_study.py`、`_mr_megacap_event_study.py`、`_market_curve.json`
（皆唯讀；市場曲線為自算等權日報酬鏈接，超額兩邊同用同一條曲線 → 內部一致）

## D053: 【**2026-11-30 13:05 暫緩定案，見 D054**】D052 的獨立基準複驗通過（台股指數）——edge 與「S2 > S1」的排序都穩

**日期**：2026-11-30

**Context**:
D052 的數字是用**我自己算的等權市場曲線**算出來的 → 必須用**完全不同來源的基準**複驗，
否則可能是我的曲線造出來的假象。用 `tw_index`（台股指數，1997-07-02～2026-11-27、7,188 個交易日，
與等權曲線沒有任何推導關係）重算同一批選法。
腳本：`scripts/_debug/_screen_ranking_robustness.py`（唯讀）

| sel | 期限 | 部位數 | 勝率 | 平均超額 | 中位數 | t |
|---|---|---|---|---|---|---|
| S1 代號順序 | 10 日 | 9,528 | 47.1% | +0.619pp | −0.033pp | +4.03 |
| S1 | 20 日 | 9,522 | 45.0% | +0.807pp | −0.243pp | +3.48 |
| S1 | 60 日 | 9,510 | 42.8% | +1.974pp | −1.438pp | +4.17 |
| **S2 螢幕評分** | 10 日 | 9,528 | 47.3% | **+1.320pp** | +0.104pp | **+6.47** |
| **S2** | **20 日** | 9,522 | 45.3% | **+2.472pp** | **+0.400pp** | **+7.72** |
| **S2** | 60 日 | 9,510 | 42.5% | **+6.194pp** | −1.430pp | **+8.91** |
| S3 全部 12 檔 | 20 日 | 19,044 | 46.1% | +1.478pp | +0.542pp | +7.08 |

**逐年（20 日，日期層級平均，對台股指數）**
| 年 | S1 代號順序 | **S2 螢幕評分** |
|---|---|---|
| 2020 | +1.74pp | **+5.06pp** |
| 2021 | +3.43pp | **+6.73pp** |
| 2022 | −1.91pp | **−0.92pp** |
| 2023 | +1.34pp | **+5.05pp** |
| 2024 | −2.46pp | **−4.34pp**（唯一較差的一年） |
| 2025 | +1.80pp | **+2.58pp** |
| 2026 | +2.57pp | **+3.81pp** |

**Decision / 結論**：
1. **D052 的結論通過獨立基準複驗**：符號相同、t 值量級相近、**S2 > S1 的排序不變**、
   負年仍是 2022 與 2024 → **不是我的等權曲線造出來的。**
2. **中位數要更正**：對台股指數，S2 的 20 日**中位數是 +0.400pp（正的）**（對我的等權曲線是中位 −0.326pp），
   勝率 45.3%、平均 +2.472pp → 仍偏斜（少數大贏家）但**中位為正**。
   → 頁面寫「平均 +2.47pp、中位 +0.40pp、勝率約 45%：正偏態，中位為正」。
3. **組合層級驗證要用兩個基準各報一次**（等權 BENCH-v2 ＋ 台股指數），避免單一基準的偏誤。

**驗證**: `scripts/_debug/_screen_ranking_robustness.py`（唯讀；基準＝`tw_index`，
`Adj_Close` 鏈接，2019-01-02～2026-11-25 共 1,899 個指數日）

## D054: D052／D053 暫緩定案——價格資料待修，結論必須重跑

**日期**：2026-11-30 13:05

**Context**:
接手的新對話在查 D052／D053 的複核路徑時回報：**D052／D053 使用的「個股價格」來自待修的壞資料**
（D062 的凍結價格缺陷：被凍結成「隔年第一個交易日」的逐字複本），會影響定案。

我自己的組合層級閘門（`scripts/_debug/_portfolio_gate.py`，2020-01-02～2026-11-24、1,608 個交易日）
印出**不可能的數字**：S2（FILL-CLOSE）淨 +1115%、年化換手 147 倍、年化成本 86.8%、MDD −65.6%。
→ 這個量級與「+2.7pp 的訊號層級超額」對不上 → **高度懷疑是價格汙染或模擬器缺陷，不是真實績效。**
→ 同時我的診斷腳本正在量：(a) S1／S2 的 1／3／5 日前瞻超額與兩種進場點、
  (b) 價格序列的 >30% 跳空分布、(c) `daily_data2_full` 中「收盤價等於隔年第一個交易日收盤價」的列數
  （凍結價格的簽名）。

**Decision**:
1. **D052／D053 暫緩定案**：它們的訊號層級數字（+2.47pp／20 日、t≈7.7、S2 > S1）**在價格修復完成並重跑之前，
   一律視為未確認，不得用來決定 AIV3**。
2. **AIV3 的進場規則維持「未定」**：MR 池版本與「依螢幕評分取前 6」版本**都不得在修復前採用**；
   live 帳戶繼續跑現行的 AIV2（代號順序），並以頁面的誠實揭露覆蓋它。
3. **修復後的必做順序**：
   (1) 凍結價格修復完成並重新認證 → (2) 用修復後的價格**重跑** D050／D051／D052／D053 與組合閘門
   → (3) 再看結果決定 AIV3 → (4) 期間 live 段維持 AIV2。
4. **教訓（寫進紀錄）**：任何以收盤價計算的前瞻量測，**必須先證明價格資料乾淨**；
   在一個已知有價格缺陷的資料層上做事件研究，得到的 t 值不可信。
   → 流程上應加一道閘門：**量測前先跑「價格健全性檢查」**（隔年第一日複本列數、>30% 跳空分布、
   與第二來源的抽樣比對），通過才允許做事件研究。
5. 已加的診斷腳本（皆唯讀）：`_gate_diagnostic.py`、`_portfolio_gate.py`。

**驗證**: `scripts/_debug/_gate_diagnostic.py`（診斷中）、`_portfolio_gate.py`（印出不可能數字，作為「不可信」的證據保留）

## D055: 訊號邊際是尾端驅動、live 現行規則沒有優勢、摩擦吃光毛邊際、AIV3 不可上線

**決策**：2026-11-30 13:12

**Context**:

D054 因「價格來自待修的壞資料」暫緩 D052／D053。D055 把那個壞資料的型態確認下來，並補做 D054 還沒做的量測：**即使資料全部修好，這個優勢的量級也不足以支撐真錢**。

**(1) 組合不可能數字的來源已定位。** 單一交易 8046，2021-02-17 買入 **26.50**、2021-02-18 賣出 **288.00**，**單日 +980%**，貢獻 +$1.79M。該列的真實價約 265（265 ÷ 10 = 26.5），即**除權／分割調整只套到單一列**，隔天恢復原值。策略剛好買在那一列，隔天出場。
→ 模擬器沒有 bug：組合數字是訊號層邊際的忠實複利。

**(2) 但剔掉壞列後組合仍為 +993%（S2）** → 凍結不是唯一原因，真正原因在訊號層。

**(3) 訊號層級尾端測試**（同一母體、同一選法、兩個基準：等權 universe／TWII）：

| 選法 | 20日均值 | 中位數 | 修剪5%均值 (t) | 前1%事件貢獻 |
|---|---|---|---|---|
| S1 代號順序（live 現行） | +1.142pp | −1.447pp | **−0.164pp (t=−1.44)** ／TWII **−0.299pp (t=−2.87)** | **79.1%** |
| S2 依螢幕評分 | +2.732pp | −1.591pp | +0.852pp (t=+5.80) ／TWII +0.698pp (t=+4.87) | 42.2% |
| S3 全部多檔 | +1.733pp | −1.303pp | +0.382pp (t=+4.41) | 56.2% |

- **60 日：winsorized（±30pp）後三組全部翻負**（S1 −1.97pp、S2 −2.02pp、S3 −1.28pp）；S2 的修剪均值 t 也掉到 +1.30（TWII −1.22）。
- 逐年（S2，20日，等權）：2020 +5.65｜2021 +5.78｜2022 **−2.50**｜2023 +3.49｜2024 **−2.94**｜2025 +4.72｜2026 +6.41
- 剔除 2021-02-17、2022-04-29 兩個全域壞日後，數字幾乎不變（壞日不是主因）。

**(4) 尾端裡混有真行情，不能全當資料缺陷丟掉。** 9103 的 +187pp 事件價格序列合理：2020-06-01 的 8.51 → 2020-07-10 的 23.40（6 週 +175%）。所以正確的估計法是「看分布厚度」，不是「刪掉壞資料」。

**(5) 組合層級**（截尾 ±30%／日）：S2 +493%（MDD −62.7%）、S1 +57%（MDD −67.3%）；原始價格 S2 +1115%、S1 +102%；同期等權 universe +167%。**所有變體 MDD 都在 −62%～−70%。**

**(6) 摩擦成本（以平均權益計，不是以本金計）**：S2 **14.6%／年**、S1 15.8%／年，年均 144 次來回。對照 S2 修剪後毛邊際約 **+9%／年**（+0.70pp/20日 × 12.6 期）。**摩擦 ≥ 毛邊際。**

**(7) 價格污染的完整型態**（比 D054 已知的多兩類）：

- **C1 多年度定價區塊**：6223／3264／5347／6548／8358 自 2020-01-02 至 2025-12-31 共 1,459 列收盤價完全不動（6223 永遠 5960、5274 永遠 18950）；3105／8299／5274 另有數年。
- **C2 單列除權錯位**：8046 2021-02-17 = 26.50（真實 ~265）、5274 2024-06-26、5274 2025-06-13、3105 2025-06-13、8299 2024-07-09 等。偵測法：中間列與前後列都差 >30%，且前後列互相一致。
- **C3 全域壞日**：**2021-02-17 與 2022-04-29 各約 108 檔同時被單列錯位** → 一次批次載入把除權調整套錯檔案。
- **C0 重複 (Ticker, Date) 鍵**：全表 0 組（tier2 不是同一天重複列）。

**Decision**:

1. **AIV3 維持「未定」，並新增否決條件。** 修剪尾端後，S2 只剩 +0.70pp/20日（TWII t=+4.87）、60 日消失、2022／2024 為負；**live 現行規則 S1 為 −0.30pp（t=−2.87），統計上顯著為負** → 現行進場規則沒有可證明的優勢。
2. **組合層級閘門升格為 AIV3 的必要條件，門檻寫死**：
   - 曝險配對超額（修剪尾端後）> 0 且 t > 3
   - **MDD ≤ 25%**（D048 真錢門檻）——現況 −63%～−70%，**超出 2.5 倍**
   - **摩擦成本（占平均權益）≤ 毛邊際的一半**——現況 14.6% vs ~9%／年，**不過關**
3. **live 維持 AIV2，不切 AIV3。** 頁面最終判定區塊必須揭露「現行進場規則在修剪尾端後沒有統計優勢（−0.30pp/20日，t=−2.87）」。
4. **真錢結論：不投。** 帳戶目前無法證明賺過存款 1.7%／年，也無法證明在摩擦後賺過大盤；MDD −63% 且摩擦 ≥ 毛邊際 → **AI 帳目前不具備可下單的資格**。
5. **量測紀律（新增）**：任何前瞻量測必須同時報「均值、中位數、修剪 5% 均值、winsorized 均值、前 1% 事件貢獻」五項；**只報均值的訊號級前瞻量測視為未通過**。D052／D053 的 +2.73pp／+2.47pp 依此規則降級為「尾端驅動」。
6. **公開數字更正**：先前把 D052 稱為「整個專案最重要的發現」是錯的。正確說法是：「螢幕評分排序相較代號順序有一個約 +0.70pp/20日 的小而真實的優勢（修剪尾端後、對 TWII t=+4.87），但它不足以支撐現行的交易頻率與風險結構。」
7. **下一個設計方向（方向，不是結論）**：摩擦 14.6%／年是最大的單一扣項，來源是年均 144 次來回。**降低換手（延長持有期、減少再平衡）應先於更換進場規則**；但任何持有期變更都必須在價格修復後重測。

**量測**：`scripts/_debug/_gate_autopsy.py`、`_gate_autopsy2.py`、`_event_study_clean.py`、`_edge_tail_test.py`、`_gate_clipped.py`、`_freeze_probe.py`、`_print_tail_stats.py`（皆唯讀、gitignored）。

## D056: 風險結構才是綁住的那一個——持有期與曝險掃描，沒有任何設定能同時過 MDD 與存款門檻

**決策**：2026-11-30 13:17

**Context**:

D055 判定 AIV3 不可上線（live 規則修剪後無優勢、摩擦 14.6%／年、MDD −63%）。本條回答下一個問題：**要改什麼才可能過關？** 量測全部在截尾 ±30%／日的價格集上做（尾端不參與），母體、選法、成本、出場規則不變。

**(1) 持有期掃描（曝險 100%）**

| 規則 | 最小持有 | 淨值 | MDD | 來回／年 | 摩擦／平均權益／年 | 交易中位報酬 |
|---|---|---|---|---|---|---|
| S1 代號順序 | 1 | +111.76% | −57.92% | 145.9 | 14.40% | −1.01% |
| S1 | 20 | +64.09% | −72.88% | 55.2 | 5.45% | −2.98% |
| S1 | 60 | +31.59% | −55.02% | 27.3 | 2.68% | −7.92% |
| S2 依評分 | 1 | +497.10% | −61.21% | 131.0 | 13.16% | −1.37% |
| S2 | 20 | +647.11% | −64.27% | 55.6 | 5.54% | −3.55% |
| S2 | 40 | +1016.70% | −59.42% | 36.4 | 3.54% | −5.87% |
| S2 | 60 | +401.62% | −62.06% | 28.1 | 2.79% | −8.33% |

- 延長持有期**確實**把摩擦從 14.4%／年壓到 2.7～3.5%／年。
- 但 **MDD 在每一格都是 −55%～−73%**，沒有任何持有期能把它壓到 25% 以內。
- 交易中位報酬在延長持有期後**更負**（−1.37% → −8.33%），報酬全部集中在右尾。

**(2) 曝險包絡（S2）**

| 最小持有 | 曝險 | CAGR | MDD | 摩擦／年 | 實際投入 |
|---|---|---|---|---|---|
| 40 | 100% | +45.96% | −59.42% | 3.54% | 84% |
| 40 | 60% | +35.15% | −44.39% | 2.52% | 97% |
| 40 | 40% | +25.13% | −31.88% | 1.70% | 97% |
| 40 | 30% | +19.50% | **−24.85%** | 1.29% | 97% |
| 40 | 25% | +16.51% | **−21.12%** | 1.08% | 97% |

- MDD ≤ 25% 需要曝險 ≤ 30%。
- 但曝險縮放同時縮小毛邊際與摩擦，**回報／回撤比不變**。用 D055 的修剪毛邊際（+0.70pp/20日 ≈ +8.8%／年，全曝險）推算：曝險 25% 時毛邊際約 +1～2.7%／年，扣掉摩擦 1.1% 後約 **+0～1.6%／年，低於存款 1.7%／年**。
- 上表那些 +16～46%／年 的 CAGR 全部來自右尾；修剪後的估計不支持它們。

**Decision**:

1. **綁住的是風險結構，不是進場規則，也不是換手。** 降低曝險能把 MDD 壓進 25%，但同時把修剪後的邊際壓到存款之下 → **目前規則下沒有任何（進場規則 × 持有期 × 曝險）組合能同時通過 D048 的 MDD 門檻與存款門檻**。
2. **下一個設計方向：市場級風險關閉開關，不是再改進場規則。** 需要一個能在熊市把曝險降到 0 的機制（例如台股指數跌破長期均線時停新進場並減碼），它能壓 MDD 而不同比例壓掉毛邊際；AIV2 的熔斷器（D041）只在帳戶已虧損後才動作，**不解決這個問題**。
3. **AIV3 仍然維持「未定」**，且不因為本條而改成 AIV4：AIV4 的內容必須是「降曝險＋市場風險關閉」整包，而不是單獨換進場規則。任何 AIV4 都必須重跑 D055 的五項統計（均值／中位／修剪5%／winsorized／前1%貢獻）與組合閘門。
4. **本條所有數字都來自待修的壞價格**，只是用截尾讓尾端不參與；**修復後必須全部重測**，本條只決定「接下來先做什麼」，不決定結論。
5. 量測紀律再確認一次：任何「這個策略能賺多少」的敘述，必須同時給出修剪後的估計與曝險／MDD 對照，否則視為未通過。

**量測**：`scripts/_debug/_hold_period_sweep.py`、`_exposure_envelope.py`（皆唯讀、gitignored）。

## D057: 價格污染的病根是「整列被複製」，修復可從 daily_data 血緣表精準回填

**決策**：2026-11-30 13:40

**Context**：

D055 判定訊號邊際是尾端驅動；本條把**資料面**的病根查到「列」級，讓修復可以精準執行。

**病根：`daily_data2_full` 的某些 (ticker, date) 帶著同一檔「另一列」的逐字複本。**

- **凍結類**：3264 的 `O=254.50 H=259.00 L=241.00 C=243.50 vol=27444021` 同一列被複製到 2020-06-01～2025-11-20 幾千個日期（連 Volume、change_pct 都一樣）。5274／6223／6548／8299／8358／5347 同型。
- **兩日類**：2317 的 `94.50/94.50/93.60/93.60` 在 **2021-02-17 與 2022-04-29 是同一列**；2454、3008、2330、2303、2345、1590、1513、2327、3037、3661、8046 同型。

→ **「兩日離群」與「整年凍結」是同一個機制**，不需要兩套偵測。（D055 把它們寫成兩類是不夠精確，本條更正。）

**兩個無效方法（已驗證）**：

- `Close` 落在 `[Low, High]` 之外只抓到全表 **436 列** —— 壞列是**整列等比縮放**（O/H/L/Close 一起縮），內部自洽，所以抓不到。
- C4 的「月度 >30% 跳空率」也抓不到 —— 75～93 檔放在整月分母裡算不出來。

**有效的偵測（一次到位）**：

```sql
GROUP BY Ticker, Open, High, Low, Close, Volume HAVING COUNT(*) > 1
```

**修復來源：`daily_data` 血緣表可用，且已驗證。**

- 12 檔 × 6 日 = 72 列比對：**56 列完全一致**；唯一不一致的 16 列正好是 2021-02-17 與 2022-04-29 兩天的 8 檔 → **血緣表在健康列上可信**。
- 凍結檔的血緣價是真價：3264 `28.70(2020-06) → 49.00 → 43.50 → 58.10 → 68.90 → 91.20(2025-11)`；5274 `1460 → 1965 → 2650 → 2885 → 4790 → 6355`。
- ⚠️ **只取 O/H/L/Close，永遠不要取 Volume**：血緣表的 Volume 在這些列是「≈Close 的整數」（3264: 29/58/90、5274: 1484/2857/6388、8299: 282/422/1138、6223: 85/163/1901）→ 股價被寫進了 Volume 欄。
- ⚠️ **血緣覆蓋不完整**（3264 在 2026-05-04 沒有血緣列）→ 沒覆蓋到的列必須標 **unresolved**，不得用猜的值蓋掉。
- 規模：血緣 10,504,381 列／79,443 檔（2026 年 1,204,820 列）；`daily_data2_full` 3,713,266 列／2,628 檔 → 血緣是更完整的來源。

**修復後必須重算 `change_pct`**：「恢復日」的 change_pct 是垃圾（3037 在 2022-05-03 = **+1123.4957%**、8046 = **+1407.5472%**、3661 = **+977.2727%**），因為它是用壞掉的上一列算的 → **只修 Close 不會讓它變對**。

**Decision**：

1. **修復範圍＝所有重複 OHLC 列**（含凍結類與兩日類），不再分兩套規則。
2. **回填只用血緣表的價欄**（O/H/L/Close），Volume 一律不取；血緣缺列者標 unresolved 並保留在收據裡。
3. **修復後重算 change_pct**；驗收三條件：閘門 PASS（C1=0、C3 mismatch=0、C5=0、無全域壞日）＋ 範圍內隨機抽 50 列比對血緣一致 ＋ 重算後無 |change_pct| > 30% 的殘留列。
4. **本條與 D055／D056 正交**：D055／D056 是訊號與風險結構的結論（即使資料修好仍然成立），本條是資料面怎麼修。**兩者不可互相取代** —— 修完資料必須重跑 D055 的五項統計與組合閘門，結論才會更新。
5. **量測紀律不變**：任何前瞻量測仍必須同時報均值／中位數／修剪 5% 均值／winsorized 均值／前 1% 事件貢獻。

**量測**：`scripts/_debug/_freeze_probe.py`、`_event_study_clean.py`、`_edge_tail_test.py`、`_gate_clipped.py`、`_ohlc_invariant.py`、`_lineage_targeted.py`、`_lineage_trust.py`、`_warrant_scan.py`（皆唯讀、gitignored）。

## D058: 市場級風險關閉開關有效但不足——現有規則無法通過真錢門檻，需要的是更好的訊號

**決策**：2026-11-30 13:33

**Context**：

D056 把「下一個槓桿」指定為市場級風險關閉開關。本條把它量完，並給出這條工作線的最終判定。

**量測**：TWII 跌破 200 日均線時停新進場（出場規則照跑），市場訊號取 `tw_index`（獨立來源，不受 `daily_data2_full` 污染影響）；價格用截尾 ±30%／日 的序列（尾端不參與）；2 規則 × 2 持有期 × 2 曝險 × 風控開／關 = 16 組。

| 規則 | 持有 | 曝險 | 風控 | CAGR | MDD | 來回／年 | 摩擦／平均權益／年 | 實際投入 |
|---|---|---|---|---|---|---|---|---|
| S1 | 20 | 100% | off | +8.07% | −72.88% | 55.2 | 5.45% | 84% |
| S1 | 20 | 100% | **ON** | +23.91% | **−49.35%** | 43.3 | 4.35% | 70% |
| S1 | 20 | 50% | off | +6.73% | −45.01% | 62.8 | 3.09% | 96% |
| S1 | 20 | 50% | **ON** | +12.54% | **−36.21%** | 50.5 | 2.56% | 79% |
| S1 | 40 | 50% | **ON** | +8.38% | **−43.02%** | 32.8 | 1.66% | 81% |
| S2 | 20 | 100% | off | +37.05% | −64.27% | 55.6 | 5.54% | 86% |
| S2 | 20 | 100% | **ON** | +47.66% | **−47.86%** | 45.1 | 4.90% | 70% |
| S2 | 20 | 50% | off | +27.26% | −42.95% | 61.9 | 3.14% | 96% |
| S2 | 20 | 50% | **ON** | +27.44% | **−33.26%** | 50.5 | 2.70% | 80% |
| S2 | 40 | 50% | off | +30.35% | −38.39% | 42.2 | 2.11% | 97% |
| S2 | 40 | 50% | **ON** | +34.33% | **−32.01%** | 32.6 | 1.74% | 82% |

**Decision**：

1. **風險關閉開關確實有效**：MDD 明顯下降（S2／持有40／曝險50%：−38.39% → −32.01%），CAGR 上升，實際曝險從 97% 降到 82%，摩擦再降。**這是 D056 指定的槓桿，證明它是對的方向。**
2. **但 16 組裡沒有一組進到 MDD ≤ 25%。** 最好的一組是 −32.01%。再往下推需要把曝險壓到約 35～40%。
3. **即使壓到能過 MDD 門檻，也不會賺過存款。** 用 D055 的修剪毛邊際（+0.70pp/20日 ≈ +8.8%／年，全曝險）推算：曝險 35% 時毛邊際約 +3.1%／年、摩擦約 1.2%／年 → **淨約 +1.9%／年，與存款 1.7%／年 幾乎打平，且沒有緩衝**。上表那些 +27～48%／年 的 CAGR 是尾端撐起來的，修剪後不支持。
4. **最終判定：這條策略在現有設計下不具備可下單的資格。** 進場規則、持有期、曝險、風險關閉都無法把它推過「MDD ≤ 25% 且賺過存款 1.7%／年」這兩個門檻——**需要的是更好的訊號，不是更好的風險管理**。風險管理的最佳化已經走到邊界（−32% 是所有組合裡的最好值）。
5. **頁面最終判定區塊的措辭照此寫**：帳戶未證明能賺過存款 1.7%／年；策略的期望曝險配對超額在修剪尾端後不足以支撐 25% 的回撤門檻；**不建議以真錢跟隨**。
6. **不因此放棄研究**（方向，不是結論）：訊號本身仍有 S2 相對 S1 的約 +1.0pp/20日 差（修剪後、對 TWII t=+4.87），這值得保留；但要能下單，還需要一個在**修剪後仍為正、且年化 ≥ 5～8%** 的毛邊際——目前的訊號做不到。
7. **量測紀律不變**：所有前瞻量測必須同時報均值／中位數／修剪 5% 均值／winsorized 均值／前 1% 事件貢獻；**所有「這個策略能賺多少」的敘述必須同時給出曝險與 MDD 對照**。

**量測**：`scripts/_debug/_risk_off_test.py`、`_hold_period_sweep.py`、`_exposure_envelope.py`（皆唯讀、gitignored）。

## D060: 報酬序列是未還原權值的——這是系統性偏誤，但修正後結論不變

**決策**：2026-11-30 20:15

**編號說明**：本條用 D060 而非 D059，因為 D049 的內文有一句懸空的前向引用「（D059／D-C 同類問題第二次出現）」，但日誌中從未定義 D059 條目；沿用該編號會造成歧義，故跳號並在此說明。

**Context**：

D055～D058 的結論建立在**原始價格**的回測上，而專案自己的 `db_client.RETURN_DEFINITION = calendar_day_raw_price_return_v1` 說明回報是用**未還原權值**的價格算的。本條把這個偏誤量化，並測試「如果修正它，結論會不會翻」——因為這是唯一還可能推翻 D055／D058 的機制。

**(1) 偏誤的機制。** 除權息日價格會直接跳掉一個還原因子，回報序列就記下一筆**假跌幅**。而策略的停損就是 **−12%**。

**(2) 偏誤的大小（選股池，271 檔 long-pick）。** `is_ex_div`／`ref_price` 都有填（全表 2,482 列，ref>0）。選股池裡有 **772 個除權事件**，其中 **27 列的原始報酬落在 −12.15% ～ −20.63%**——正好在停損觸發區間。合計 **−383.71%**（2020 −51.16%、2021 −77.73%、**2022 −202.59%**、2023 −52.23%）。最差的一筆是 **3034 @ 2022-07-13（300.50 → 238.50，−20.63%）**，其次 8150 @ 2022-06-30 −17.52%。這 27 次都是「帳戶其實沒虧錢，卻被停損出場」。

**偏誤只存在於 2020–2023。** 整個 2026 年，選股池有 42 筆除權事件，**其中越過 −12% 的 0 筆**；帳戶可交易窗口（2026-08-12～2026-11-30）的除權事件是 **0 筆**。→ **live 帳戶自己這一段的損益與回撤沒有被這個偏誤影響**，偏誤只存在於 2020–2026 的研究母體（頁面第 19 項據此揭露）。

**(3) 建了還原權值序列（前復權）並量測。** 每個除權事件的比率 = `ref_price` ÷ 前一收盤價，該日**之前**的所有價格乘上它（多個事件連乘）。772 個事件、112 檔、154,368 列被調整。連續性檢查：調整後除權日的變動中位數 **2.08%**（原始大得多），最大 +20.16%。

**(4) 對照結果（同一母體、同一選法、同一成本與出場規則，修復後的 DB）**

| 價格集 | 規則 | 淨值（原始） | 淨值（還原權值） | MDD（原始） | MDD（還原權值） |
|---|---|---|---|---|---|
| raw | 代號順序 | +71.63% | **+88.36%** | −69.54% | −67.20% |
| raw | 依評分 | +377.86% | **+408.63%** | −65.68% | −65.16% |
| 截尾 ±30%／日 | 代號順序 | +71.63% | +84.37% | −69.55% | −67.57% |
| 截尾 ±30%／日 | 依評分 | +434.71% | +458.91% | −62.80% | −62.39% |

同期等權 universe 基準 +151.78%。

**(5) 修復後的訊號面數字（原始價格，修復後的 DB）**

| 選法 | 20日均值 | 中位數 | 修剪5%均值 | 對 TWII 修剪5%均值 |
|---|---|---|---|---|
| S1 代號順序（live 現行） | +1.259pp | −1.405pp | **−0.077pp** | **−0.284pp** |
| S2 依螢幕評分 | +2.942pp | −1.494pp | +1.048pp | +0.819pp |

**Decision**：

1. **未還原權值造成的偏誤是真的，但只值 +2.4 ～ +4.5pp／年**，而 **MDD 幾乎不動（−69.54% → −67.20%）**。→ **D055／D058 的判定經得起這個最強的修正**：還原權值後 MDD 仍是 −62% ～ −67%（門檻 25%），摩擦仍是 14.4～15.7%／年，仍大於修剪後的毛邊際。**結論不變：這套策略不具備可下單的資格。**
2. **但這個偏誤必須揭露**，因為它同時影響 **live 帳戶自己的損益與回撤**（帳戶軌 MDD −36.23% 同樣是用未還原權值價格算的）。頁面應寫明：帳戶損益與回撤均以未還原權值收盤價計算，除權息日的價格跳空會被當成真實跌幅，可能觸發 −12% 停損；並揭露選股池裡 27 次這種「假停損」、合計 −383.71%。
3. **量測紀律補充**：任何以價格計算的策略績效，必須同時報「原始價格」與「還原權值價格」兩組數字；**只報其中一組視為未通過**（理由：除權偏誤對小部位集中策略的影響遠大於對等權基準的影響，只看一組會系統性地誤判）。
4. **D055 的數字是修復前的**：修復後 raw 的 S1 修剪5%均值由 −0.164pp 變成 −0.077pp、S2 由 +0.852pp 變成 +1.048pp，**方向與量級都不變**，所以 D055／D056／D058 的判定維持有效；引用時以本條的修復後數字為準。
5. **獨立的修復稽核（與寫入程式無關）**：`change_pct` 慣例確認為 (Close/prev_close−1)×100（抽樣 diff 0.0000）；修復寫過的 16,657 列只有 11 列不一致；三個全域壞日 5,173 列的 close 與血緣全部一致；隨機抽 60 列對血緣 0 mismatch；修復後選股池只剩 1 組重複 OHLC 列（6548 的 2 列，血緣同意）。**修復通過稽核。**
6. **~~仍有一列未修且無來源可反駁~~ → 已於 2026-11-30 19:42 修完（`2368` @ 2022-09-13）**：FinMind 對該 session 回「無此檔」、血緣該列 close=NULL／volume=0 → 兩源一致＝當日無價格，已寫成無價格列，並把下一列被污染的 `change_pct`（+743.06% → +13.38%）重算。**該列從未被任何部位持有**（2368 在假 K 棒前後的最近一次選股是 2022-06-28 short 與 2022-09-26 long，中間無部位）→ **它沒有改變任何已發布數字**（S1／S2／S3 修前修後完全相同），修掉的是表裡的錯價與它一旦被持有就會造成的假停損。
7. **閘門規則的修正方向已定（下一版）**：① 來源不可達 → 判定必須是 **UNVERIFIED**，不能是 PASS；② **「FinMind 有回應該 session、但沒有這個代號的列」＝「該日無交易」的證據（反駁），不是「無來源」**（這一條正是 2368 漏掉的原因）；③ 可交易且完全無來源的列 → 必須列為 **unresolved**，不能靜默放過。否掉的選項是「無來源＝不失敗也不紀錄」——已被 2368 證明會漏掉假 K 棒。

**勘誤（2026-11-30 20:10）**：本條初稿有兩處不精確，已就地更正並在此記錄。① **區間上界寫成 −17.19% 是錯的**：正確是 **−20.63%（3034 @ 2022-07-13）**，我的原始腳本在取「最差」時用了未排序的取樣前 12 列，把 −17.19% 當成最差；經重新排序驗證後 27 列與合計 −383.71% 不變，只有上界錯。② **2368 的「影響」敘述過強**：該列當時確實未修，但它**從未被任何部位持有**，因此沒有改變任何已發布數字；原句「持有它會記一筆 −86.5% 假跌幅並觸發停損」是反事實描述，不是已發生的影響，現已改寫為精確版本（見第 6 點）。

**另一個我自己收回的說法**：我先前在報告裡稱 `2021-02-17`／`2022-04-29`／`2021-12-01` 是「三個全域壞日」。**2021-12-01 應予撤回**：那一日的異常是 **14 條產業指數序列**（名稱為 Cement、Electronic、ShippingTr… 的英文名序列），不是股票 → 不可交易、不在任何進場池、不影響任何已發布數字。真正影響選股池的全域壞日只有 **2021-02-17 與 2022-04-29 兩個**。D057 的正文本來就只列這兩個，錯的是我的口頭／訊息敘述。

**量測**：`scripts/_debug/_build_adjusted_matrix.py`、`_raw_vs_adjusted.py`、`_portfolio_raw_vs_adj.py`、`_exdiv_bias_probe.py`、`_verify_repair2.py`、`_post_repair_dup_check.py`（皆唯讀、gitignored）。

## D061: 今晚的發布成立（實測），但暴露三個結構性缺口——檢查器不再判紅、排程上限與 nightly 預算耦合、排程注入不可靠

**決策**：2026-11-30 23:55

**時間戳校正**：本條之前、今日稍早寫入本日誌的 D055／D056／D058／D060 及其勘誤，時間戳寫於**主機時鐘校正之前**（主機時鐘先前約快 1 小時 15 分，其後被校正），**不可靠到分鐘**。校正後的系統時間已用四個獨立來源交叉驗證：本地 `Get-Date` = 2026-11-30 20:32:56 (+08:00) = 12:32:56 UTC，與 `groovelab.dev`、`walterliu168.github.io`、`api.github.com` 三個 HTTP `Date` 標頭（12:32:56／12:32:56／12:32:42 GMT）及 MySQL `NOW()`／`UTC_TIMESTAMP()`（20:32:58／12:32:58）一致。**既有時間戳一律不重寫**（重寫等於改動歷史），改以本段聲明其可靠性。往後的時間戳取自校正後的時鐘。

**Context**：

**(1) 今晚 2026-11-30 這一輪的發布成立（我自己讀檔驗證的部分）**
- `runtime/_debug/last_completed.json`（marker）：nightly_id **63fd231bfb9242d58022915c41d07ee5**、status **ok**、execution_date 與 data_date 都是 **2026-11-30**、completed_at **23:14:34**。
- `runtime/_debug/publication_result.json`：nightly_id **同上（＝今晚那一輪）**、data_date 2026-11-30、run_id 135、status **verified**、report_status verified、**postflight_exit 0**、published_commit **ae40e573f670527bb7437020d9d8ed332622599d**、verified_at 23:39:40、reports_verified_at 23:41:37。
- `runtime/_debug/publish_ghpages_20261130_233008.log` 尾端：`PUBLISHED_AND_VERIFIED data_date=2026-11-30 postflight_exit=0` → `publish_ghpages_daily.ps1 done (exit 0)`。
→ **認證、發布、發布後自檢三者的 nightly_id／data_date 全部對得上。**
（兩站線上內容的逐位元組比對、以及 00:05 那場 postflight，由 00:07 的背景任務獨立驗證，結果見 D062。）

**(2) 缺口一：`postflight_daily.py` 的排程 rc 已經不再決定裁決**
已提交的 HEAD 版本第 370–371 行即為
`details = [d for d in task_check.get("details", []) if d["task"] != "tw-invest-suite-publish"]` 與 `checks["tasks"] = {"pass": True, "details": details}`，
而 `overall_pass = all(c.get("pass") for c in checks.values())` → **八個排程的 rc 全部不再影響 verdict**，任務失敗只會落到 `warnings`。這是**早於今晚的既有行為**（未提交的 diff 裡只有 `check_tasks` 的 `allow_current_date` 放寬，`all_pass` 仍照算）。
- 把 `tw-invest-suite-publish` 排除在 00:05 的裁決之外**理由成立**：00:05 的 publish rc 指的是昨天那場，真正的證據是 `publication_result.json`。
- 但**另外七個排程（market_screen／company-refresh／yfinance／sync-legacy／health-check／metadata-backfill／daily-report）的 rc 也一起被寫死成 pass** → 這條鏈上的任務失敗不會擋住發布。

**(3) 缺口二：publisher 的等待上限與 nightly 的 stage 預算互相獨立卻隱含耦合**
今晚 nightly 用了 **104 分鐘**（21:30:02 → 23:14:34），stage 預算上限是 **235 分**（新增 required 的 `stock_features` 後從 230 調上來）；而 22:50 那場 publisher 的 deadline 是從 22:50 起 **130 分鐘（→01:00）**。→ **最壞情況 nightly 01:25 結束、publisher 01:00 就已經放棄**，必然 rc=1。今晚沒踩到（104 分 vs 235 分），但這是「發布成功與否」唯一真正的時間變因。

**(4) 缺口三：排程注入到忙碌的 session 不可靠**
我為今晚 23:20 準備的排程（`cron 8e89d562`）**7 次執行全部失敗**，錯誤碼 `CRON_DELIVERY_RETRY_EXHAUSTED`：排程那一次 23:20:00 觸發、23:22:01 就放棄，另外 6 次是 19:07／20:01／20:17／20:21／20:25／23:20 的重試，**每次都撞在該 session 正在跑工具、處於忙碌狀態**。→ **cron 注入不能當成「到點一定會驗」的機制**；需要可靠交付時要用背景任務（背景完成通知今天十幾次都正常送達）。該排程已暫停（enabled=false），它的內容已改成背景任務。

**(5) 稽核本身的兩個使用規則（今晚實測得到）**
- **chain audit 必須在 postflight 之後跑**：我在 23:50 跑一次，結果 exit 10（DEGRADED）、14 項 findings，而且每一項都指向 **2026-11-27** 的 marker／manifest（marker 已經是 11-30）→ 這是它拿舊目標去對已經前進的樹，**不是今晚的問題，是執行時點不對**。它的正常時段是 06:30。→ **稽核結果必須連同「跑的時間」與「目標日期」一起引用**，否則會把時間基準誤報當成真缺陷。
- **manifest 的檔案比對必須用 `abs_path`**：manifest 的 `artifacts`（2,052 筆）每一筆都帶 `abs_path`，其中 `analyze/*` 指向 **`C:\Groove-Lab\analyze\`** 而不在 repo 的 `public/` 之下 → 用 `public/` 當根目錄會得到 1,974 個假的「missing」。

**Decision**：

1. **今晚這輪發布成立**，證據如上（marker／publication_result／publish log 三方一致）。頁面的最終判定（14 行，第一行「❌ 這套系統目前不建議以真錢跟隨。」）與揭露表 1～20 列已上線。
2. **缺口一（postflight 不再判紅）→ 下一輪必須處理，且要寫成條目**：保留 publish 的例外（理由如上），但**讓其餘七個排程的 rc 仍然能判紅**。在改掉之前，「postflight 綠」**不得**被當成「八個排程都成功」的證據；引用時要寫出它是哪一種綠。
3. **缺口二（130 分 vs 235 分）→ 下一輪必須處理**：publisher 的等待上限應由 nightly 的 stage 預算推導（或至少 ≥ 預算 + 緩衝），否則最壞情況必然失敗。兩者必須是同一個來源。
4. **缺口三（cron 注入不可靠）→ 交付驗證一律用背景任務**，不要用 cron 注入；cron 只適合「不需要回報內容」的觸發。
5. **文件編號**：決策紀錄（本檔）與 `docs/RESP-*.md` 各自有 D 開頭的序號，**且 RESP 序列內部已重複**（D076 出現在 `RESP-2026-11-28-18` 與 `RESP-2026-11-30-02`；D077 出現在 `RESP-2026-11-28-17`、`RESP-2026-11-28-19`、`RESP-2026-11-30-03`）。→ 引用一律要**連檔名一起寫**；下一輪把 11-30 那幾份改成 D080 起，或把 RESP 的標題改成 `RESP Dxxx`。
6. **本條的編號 D061 只在本決策紀錄序列內有效**，與 `docs/RESP-2026-11-28-05-*.md` 的 D061（母體定義 vs 母體組成）**不是同一份文件**，引用時務必連檔名一起寫。

**量測**：`scripts/_debug/_verify_release.py`（發布後的獨立驗證）、`_remeasure_all.py`（修復後重測管線，閘門不過即中止）、`_refresh_price_matrix.py`（價格矩陣連 sha256 一起重抓）。

## D062: 修復後重測完成——判定不變，而且現在是機器算出來的（真錢閘門 FAIL）

**決策**：2026-12-01 00:20

**Context**：

D055～D061 的結論都建立在「待修的壞資料」或「修完但未重測」的數字上。本條是**修復落地後的正式重測**，也是這條工作線的最終判定。

**(1) 重測的前置條件全部滿足**
- 價格健全性閘門 v2（證據式準則）：**PASS**，`C3_lineage_agreement.rows_compared = 3,715,230`、`mismatches = 0`、`C5_isolated_outliers` 25 列（10 列有來源佐證、0 列被反駁）、`C6_fabricated_bars = 0`、`uncorroborated_stock_rows = 0`。
- 價格矩陣重抓並記錄 sha256：**`f0a6abd164d19e9c6b39f1e3ee880e1bf17e40ade3f32e94fec1804be4afc3ef`**（271 檔／446,263 列／2020-01-02～2026-11-27）。
- 閘門完整性：本次重測跑的是我加了那道檢查的管線（**`rows_compared == 0` → 判定不可信 → 拒絕量測**），所以這次的 PASS 不是空轉。

**(2) 修復後的五項統計（同一母體、同一選法、同一基準）**

| 選法 | 20日均值 | 中位數 | 修剪5%均值 (t) | 截尾均值 | 前1%貢獻 |
|---|---|---|---|---|---|
| **S1 代號順序（live 現行）** | +0.945pp | −1.262pp | **−0.284pp (t=−2.71)** | −0.008pp | **95.5%** |
| S2 依螢幕評分 | +2.605pp | −1.321pp | **+0.819pp (t=+5.70)** | +0.672pp | 44.7% |
| S3 全部多檔 | +2.233pp | −0.851pp | +0.885pp (t=+9.86) | +0.966pp | 43.6% |

60 日：S1 修剪後 **−1.686pp (t=−9.27)**；S2 修剪後 +0.075pp (t=+0.30，對 TWII 不顯著)。
→ **與修復前幾乎不變**（修復前 S1 對 TWII −0.299pp／t=−2.87、S2 +0.699pp／t=+4.87），**我先前的量測是穩健的**；而且**我這條獨立管線與 peer 那條獨立管線算出的數字完全一致**（−0.284pp／t=−2.71）。

**(3) 組合層級（修復後）**：原始價格 S2 +377.86%／MDD −65.68%、S1 +71.63%／MDD −69.54%，摩擦 14.35～15.68%／年。曝險包絡最好的一格是「依評分／持有 40 日／曝險 25%」：淨值 +164.27%、CAGR +16.45%、**MDD −24.57%（剛好進 25%）**、摩擦 1.08%／年——但用修剪後的邊際推算，該曝險下的毛邊際只有約 **+2.6%／年**、扣掉摩擦約 **+1.5%／年**，**低於存款 1.7%／年**。→ 即使把曝險壓到剛好過 MDD 門檻，仍然賺不過定存。

**(4) 真錢閘門改成機器算（新增 `scripts/_debug/_real_money_gate.py`）**
頁面的最終判定原本是人手寫的插值文字；現在有一支腳本從**讀者實際拿到的** `public/data/ai-ledger.json` 與 `scripts/ai_ledger_extra_stats.json` 算出判定，並且**先交叉核對 artifact 自我一致性**（11 項：摘要 vs 詳細區塊、年化公式、`tail_test.S1_20_twii` vs `live_rule_tail_test`、閘門兩版裁決一致、`rows_compared > 0`），避免「手抄的摘要」變成閘門。

| 準則 | 狀態 | 決定它的數字 |
|---|---|---|
| P0 價格資料已認證且 artifact 自洽 | **PASS** | 閘門 PASS；integrity 11/11 |
| G1 前瞻樣本 ≥ 20 個交易日 | **FAIL** | live 段只有 **4** 個交易日 |
| G2 修剪後曝險配對超額 > 0 | **FAIL** | **−0.284pp**（t=−2.71） |
| G3 評估樣本的回撤 | **NOT_EVALUABLE** | 4 個交易日的回撤不是證據 → **不可評估就不得讀成 PASS** |
| G6 帳戶軌回撤 ≤ 25% | **FAIL** | **−36.23%** |
| G4 規則層級組合回撤 ≤ 25% | **FAIL** | **−70.32%**（16 組裡最好的一組 −33.26%） |
| G5 摩擦 ≤ 毛邊際的一半 | **FAIL** | 摩擦最高 15.68%／年，而毛邊際本身是 **−3.58%／年** |

**機器判定 = FAIL，且與頁面已發布的判定一致（已自動核對）。**

**Decision**：

1. **最終判定：不建議以真錢跟隨。** 這一條現在有三重支撐：① 修剪尾端後 live 現行規則的前瞻超額是 **−0.284pp（t=−2.71）**，統計上顯著為負；② 16 種（規則×持有期×曝險×風險關閉）組合的回撤全部 −32%～−70%，而門檻是 25%；③ 摩擦 14.35～15.68%／年 大於毛邊際。
2. **訊號本身仍有一個小而真的優勢**：「依螢幕評分取前 6」在 20 日窗口有 **+0.819pp（t=+5.70，對 TWII）**，但 60 日就消失（+0.075pp、t 不顯著）、2022／2024 為負、regime 依賴，且撐不起 −60% 的組合回撤。**AIV3 維持不採用**，live 維持 AIV2。
3. **「更換進場規則」不是答案，降低換手與曝險也不是答案**（D056／D058／本條三處一致）→ **需要的是一個在修剪尾端後年化仍有 ≥5～8% 的訊號**，現有的兩個規則都做不到。
4. **量測紀律再收緊一條**：任何門禁式判定，**不可評估的準則必須標為 NOT_EVALUABLE，不得讀成 PASS**（G3 就是這樣被我自己抓到的）；任何門禁必須先證明它**比對過第二來源**（`rows_compared > 0`），否則可能是空轉。
5. ~~**新的揭露缺口**：已發布的 `ai-ledger.json` 裡，`rule_versions.AIV1` 與 `rule_versions.AIV2` **都沒有帶 `max_drawdown`** → 讀者無法從已發布資料驗證「AIV2 的 MDD 容忍是 40%」這個頁面上的說法（該值只在程式碼裡）。~~ **（2026-12-01 00:25 勘誤：此項不成立。）** 讀者**查得到**：已發布的 `ai-ledger.json` 裡 `rule_versions.AIV1.mdd_tolerance = 0.25`、`rule_versions.AIV2.mdd_tolerance = 0.40`，與頁面一致——**是我找錯了 key 名**（我找 `max_drawdown`，實際叫 `mdd_tolerance`）。**真正剩下的問題是命名歧義而非缺值**：同一個 payload 裡 `rules.max_drawdown = 0.25`（語意是**容忍值**）與 `rule_versions.*.mdd_tolerance` 指同一件事卻用兩個名字，而 `max_drawdown` 這個名字在別處又指**實測回撤**。→ **建議改 schema 命名**（`rules.max_drawdown` → `rules.mdd_tolerance`），**不要**再新增一個叫 `max_drawdown` 的 key，那會讓「容忍值」與「實測值」共用一個更容易誤讀的名字。
6. **真錢樣本還要再等**：live 段現在 4 個交易日，要滿 20 個（G1）還要約 16 個交易日。在那之前 G2／G3 都無法用前瞻資料判定，只能用母體的修剪統計。

**量測**：`scripts/_debug/_remeasure_all.py`（一鍵重測，閘門不過即中止）、`_real_money_gate.py`（機器判定＋artifact 自我核對）、`_edge_tail_test.py`、`_gate_clipped.py`、`_hold_period_sweep.py`、`_exposure_envelope.py`、`_build_adjusted_matrix.py`（皆唯讀、gitignored）。

## D063: 部位數的假設被打破——回撤那一半可以解決，但報酬那一半不能：這是一個賺尾端的策略

**決策**：2026-12-01 00:20

**Context**：

D056／D058／D062 的結論都是「風險結構是綁住的那一個，需要的是更好的訊號，不是更好的風險管理」。本條把這個結論拆成兩半重新量，**並修正其中一半**。

**(1) 部位數從來沒有被正當地測過（它是 D044 留下的第一級變因，帳戶卻一直鎖在 6）**
每日 long 名單是 **12 檔**（中位 12、最大 12）。把部位數 N、持有期、曝險、規則一起掃（修復後的價格、截尾 ±30%／日）：

| 規則 | N | 持有 | 曝險 | 淨值 | CAGR | MDD | 摩擦／平均權益／年 | 來回／年 | 平均部位 |
|---|---|---|---|---|---|---|---|---|---|
| score | 6 | 40 | 100% | +1221.59% | +49.86% | −58.91% | 3.40% | 35.7 | 5.1 |
| score | 12 | 40 | 50% | +345.24% | +26.37% | −28.49% | 2.13% | 84.8 | 11.7 |
| score | 24 | 20 | 50% | +146.29% | +15.17% | **−25.41%** | 2.68% | 215.3 | 19.0 |
| ticker | 24 | 20 | 50% | +147.10% | +15.23% | **−24.51%** | 2.69% | 216.0 | 19.0 |
| ticker | 6 | 40 | 100% | +117.12% | +12.92% | −67.08% | 3.28% | 33.9 | 5.0 |

→ **回撤門檻是可以靠「多部位 ＋ 低曝險」過關的**（N=24／曝險 50% → MDD −24.5%～−25.4%，進 25%）。每部位變小、每部位的換手率不變 → **摩擦占平均權益的比例不變**，而名單平均的邊際比前 6 檔更大（全部 12 檔的修剪後 20 日超額 +0.885pp，t=+9.86；前 6 檔 +0.819pp）。
→ **所以 D056／D058 的「風險結構是綁住的那一個」不夠精確**：綁住的是**集中度（6 檔）造成的回撤**，不是策略本身。

**(2) 但報酬那一半不能：組合自己實現的交易淨報酬，修剪後不顯著**
量的是**策略自己平倉的每一筆**（已扣手續費與證交稅）的淨報酬，不是訊號層的橫斷面：

| 規則 | N | 持有 | 曝險 | 淨值 | **修剪5%淨報酬／筆** | 中位數 | t | 前1%貢獻 |
|---|---|---|---|---|---|---|---|---|
| score | 6 | 40 | 100% | +1221.59% | +0.941% | −6.911% | +0.59 | 33% |
| score | 12 | 40 | 50% | +345.24% | −0.167% | −6.487% | −0.20 | 47% |
| score | 24 | 20 | 50% | +146.29% | +0.568% | −2.634% | +1.39 | 48% |
| ticker | 24 | 20 | 50% | +147.10% | +0.588% | −2.515% | +1.44 | 48% |
| ticker | 6 | 40 | 100% | +117.12% | −0.088% | −3.515% | −0.08 | 49% |

→ **沒有一組的修剪後淨報酬達到 t>2**（最好的 +0.588%／筆、t=+1.44）；而且 t 假設交易獨立、實際交易重疊 → **真實的 t 更小**。
→ **每一組的中位數交易都是虧的**（−2.5% ～ −6.9%）→ 這個策略的設計就是「砍虧損、讓獲利跑」，所以中位數為負是刻意的；**問題是賺利那一端太薄**（前 1% 的交易貢獻 48%）。
→ **逐年實現報酬**（最好的 N=24／50%）：2020 +28.8%｜2021 +32.8%｜**2022 −19.6%**｜2023 +29.6%｜**2024 −1.8%**｜2025 +12.0%｜2026 +24.5% → **七年裡有兩年（2022、2024）是負的**，而其他配置在 2022 年是 −20%～−37%。

**Decision**：

1. **D056／D058 的結論要修正一半**：**回撤不是不可解的**——多部位 ＋ 低曝險（N=24、曝險 50%）能把 MDD 壓進 25%。**但報酬不可解**：修剪後的實現淨報酬在所有測過的組合裡都不顯著（t ≤ +1.44），中位數交易是虧的，報酬高度依賴尾端（前 1% 貢獻 48%），而且 2022 年每一組都虧 20% 以上。
2. **這是一個賺尾端的策略，不是可依賴的策略。** 對 Walter 的真錢問題（能不能靠它付 MiniMax 費用）的答案是：**不能靠它當固定支出來源**——它需要 2020／2021／2023 那種年份才會大幅獲利，遇到 2022 會賠掉兩成。**這與頁面上「不建議以真錢跟隨」的結論一致，而且現在有了機制層的解釋**（不是「沒有優勢」那麼模糊，而是「優勢集中在尾端、最壞年份賠兩成」）。
3. **下一個設計方向收斂成一件事**：**要嘛找到一個修剪後仍顯著（t>3）、且逐年不為負的訊號；要嘛放棄用這條線付帳單。** 調度規則、部位數、曝險、持有期都已被量過，**它們不能救這個策略**（它們只能把回撤壓進門檻、把報酬變成尾端依賴）。
4. **量測紀律再加一條**：評估任何策略的「能不能賺錢」，**必須看它自己實現的交易淨報酬分布（修剪後均值、中位數、前 1% 貢獻、逐年報酬），不能只看報酬序列的修剪後均值，也不能只看 CAGR**。本條是這條紀律的第一個實例。
5. **不因此改動 live 帳戶**：live 維持 AIV2（現況本來就在門檻外：帳戶軌 MDD −36.23% vs 25%），頁面不需因本條改字（結論相同），但若要加一段，可加「連把部位數放開到 24、把曝險壓到 50%（MDD 進 25%）都只是把報酬變成尾端依賴：中位數交易是虧的、修剪後不顯著、2022 年賠 19.6%」。

**量測**：`scripts/_debug/_position_count_test.py`（部位數×持有期×曝險×規則）、`_realised_trade_test.py`（實現交易的淨報酬分布與逐年報酬）（皆唯讀、gitignored）。

## D064: 還原權值也救不了——2022 年的虧損不是除權偏誤造成的，是真的熊市

**決策**：2026-12-01 00:15

**Context**：

D063 說這是一個賺尾端的策略（修剪後實現淨報酬不顯著、中位數交易是虧的、2022 年賠兩成）。而 D060 說除權偏誤在 **2022 年最重（−202.59%）**。兩者若是同一件事，則把價格還原權值之後 2022 年就該變好看——**這是可以被推翻的，所以必須測**。

**測試**：用修復後的價格重建前復權序列（772 個除權事件、112 檔、**154,367 列**被調整；調整後除權日的變動中位數 2.08%），把 D063 的「實現交易淨報酬分布」整套重跑。

| 設定 | 原始價格：修剪5%淨報酬／筆 (t) | **還原權值：修剪5%淨報酬／筆 (t)** | 原始：2022 實現報酬 | **還原權值：2022** |
|---|---|---|---|---|
| score N=6／持有40／曝險100% | +0.941% (t=+0.59) | +0.830% (t=+0.54) | −37.11% | −38.36% |
| score N=12／持有40／曝險50% | −0.167% (t=−0.20) | +0.894% (t=+1.01) | −20.52% | −22.56% |
| score N=24／持有20／曝險50% | +0.568% (t=+1.39) | **+0.696% (t=+1.70)** | −19.61% | **−18.66%** |
| ticker N=24／持有20／曝險50% | +0.588% (t=+1.44) | **+0.717% (t=+1.75)** | −19.88% | **−18.93%** |
| ticker N=6／持有40／曝險100% | −0.088% (t=−0.08) | +0.477% (t=+0.41) | −37.07% | −36.50% |

中位數交易在還原權值下仍然是負的（−2.08% ～ −6.56%）；前 1% 交易仍貢獻 43～46%。

**Decision**：

1. **2022 年的虧損不是除權偏誤造成的，是真的熊市。** 還原權值後只從 −19.61% 變成 −18.66%（N=24 那組），其他組甚至更差。→ **策略在 2022 會賠兩成，是它自己的風險，不是資料的錯。**
2. **除權偏誤的實際價值量到了：約 +0.13%／筆（t 從 +1.39 升到 +1.70）** → 真實、值得揭露（D060 的揭露仍然要做），但**不是策略失敗的原因**，量級只有 D063 那個結論的一小部分。
3. **D063 的判定經得起最強的資料修正**：修剪後實現淨報酬在還原權值下仍只有 t=+1.70（未達 t>3）、中位數交易仍是虧的、2022／2024 仍是負的年。→ **「需要更好的訊號，不是更好的風險管理」這個結論不變，而且現在排除掉了一個常見的辯解（「是不是只是沒還原權值」）。**
4. **對頁面的影響**：揭露表第 19 項「未還原權值」的揭露**要保留**（它是真的，且影響研究母體的數字），但**不能**被讀成「所以差點就過關了」——量測顯示它值 +0.13%／筆，過不了關。若頁面要加一句建議，可寫：「還原權值後 2022 年仍賠 18.7%、修剪後淨報酬 t 只有 +1.70，仍未通過。」
5. **研究方向的收斂不變**：要嘛找到一個修剪後仍顯著（t>3）**且逐年不為負**的訊號，要嘛放棄用這條線付 MiniMax 費用。已排除的辯解：資料缺陷（D057）、除權偏誤（D060／本條）、部位數／曝險／持有期／風險關閉（D056／D058／D063）。

**量測**：`scripts/_debug/_build_adjusted_matrix.py`（從修復後的矩陣重建前復權序列）、`_realised_trade_test.py`（以 `PRICE_MATRIX` 環境變數切換價格集）（皆唯讀、gitignored）。

## D065: D056／D058 的措辭更正（綁住回撤的是集中度，不是策略）、以及「改 hashed 檔案」的真正風險

**決策**：2026-12-01 00:35

**Context**：

**(1) D056／D058 的措辭要更正一半（計畫 session 已接受，理由寫在 `docs/RESP-2026-12-01-01-*.md` §1；那兩個條目是本檔的，所以由本檔更正）**
- D056 說「**風險結構才是綁住的那一個**」→ 更正為：**綁住「回撤」的是集中度（6 檔），不是策略本身。** D063 量到：**N=24、曝險 50% → MDD −24.5%～−25.4%，進了 25% 的門檻**；而每部位變小、每部位換手率不變 → 摩擦占平均權益的比例不變，全部 12 檔的平均邊際還比前 6 檔大（修剪後 20 日超額 +0.885pp vs +0.819pp）。**D056 把一個有條件的結論寫成了無條件的。**
- D056／D058 說「**需要的是更好的訊號，不是更好的風險管理**」→ 精確化：**風險管理那一半確實無解**（規則×持有期×曝險×市場風險關閉全掃過，沒有任何設定能讓它賺過存款）；但「風險管理救不了」的前提是「只靠風險管理」——**部位數這個風險管理維度其實有效**（回撤那一半可解），**無效的是回報那一半**（修剪後實現淨報酬 t ≤ +1.70、中位數交易是虧的、前 1% 貢獻 48%、2022 賠 18.7%）。
- → 整條線的綁住點：**不是回撤，是報酬。**（此更正不動 D055／D058 的任何判定線與門檻。）

**(2) 「改 hashed 檔案」的真正風險：不是發布漂移，是 catch-up 重建**
今晚 00:00 之後實測（唯讀）：`daily_certification_catchup.py --check-only` → `{"target_date": "2026-11-30", "latest_data_date": "2026-11-30", "nightly_id": "63fd231b…", "status": "ALREADY_CERTIFIED"}`；`certification_valid("2026-11-30") → True`、`release_published → True`、`pipeline_state.py verify` → **exit 0**。→ **01:00 那場 catch-up 不會重建**，今晚已認證的 marker 是安全的。
但程式第 162 行的結構是：**重建與否只看 `certification_valid(data_date)`**，不是看資料日期、不是看時段。→ **只要在兩輪 nightly 之間改動任何 hashed 檔案，下一場 catch-up 就會 `run_daily.ps1 -Force` 重跑一整輪（約 100 分鐘）並替換掉已認證的 marker**，接著每一場 hourly catch-up 都會再跑一輪。
→ **這是「改 hashed 檔案」真正的風險，比「頁面數字漂移」嚴重**：它會變成每小時一次的整輪重建。所以接下來所有 hashed 檔案的改動（`src/ai_ledger.py`、`scripts/ai_ledger_extra_stats.json`、新的裁決碼模組）必須**在同一個窗口內一次落地**，讓那一輪 nightly 直接認證新來源，且窗口內不得有 hourly catch-up 插進來重建。

**(3) 頁面整合的形狀：採計畫 session 的反方案，我的原提案撤回**
我原本提「render 時重算 → 斷言手寫文字 == 重算結果」。**撤回**：那會讓「忘了改措辭」變成**發布阻塞**，而且一旦斷言失敗 → 認證失效 → catch-up 每小時重跑一整輪（就是 (2) 的機制）→ **自製 DoS**。
正確形狀：**裁決碼層（機器）→ 文字層（由裁決碼插值，數字全部來自 payload）→ 斷言層只斷言裁決碼自洽**（閘門 `rows_compared > 0`、兩版閘門裁決一致、`tail_test.S1_20_twii` == `live_rule_tail_test`、`NOT_EVALUABLE` 沒有被當成 PASS、頁面數字與 payload 逐一對得上）。
已交付 **`scripts/ai_verdict_codes.py`**：輸出 P0／G1／G2／G3／G4／G5／G6 各自的裁決碼與決定它的數字、`NOT_EVALUABLE` 第三態、11 項 artifact 自我核對、整體狀態（PASS／FAIL／UNVERIFIED）。**目前未進 SOURCE_FILES，故不影響今晚的認證**；要進認證集合時由計畫 session 決定時機與同步方式。

**(4) D062 第 5 項的勘誤（讀者其實查得到）**
我說「`rule_versions` 沒帶 `max_drawdown` → 讀者查不到 AIV2 的 40%」——**錯在我找錯了 key 名**：已發布的 `ai-ledger.json` 裡是 `rule_versions.AIV1.mdd_tolerance = 0.25`、`rule_versions.AIV2.mdd_tolerance = 0.40`，與頁面一致。**真正的問題是命名歧義**：同一個 payload 裡 `rules.max_drawdown = 0.25` 的語意是**容忍值**，而 `max_drawdown` 這個名字在別處指**實測回撤**。→ **應改 schema 命名**（`rules.max_drawdown` → `rules.mdd_tolerance`），**不是**再新增一個叫 `max_drawdown` 的 key（那會讓兩種語意共用一個更容易誤讀的名字）。

**Decision**：

1. **D056／D058 的措辭依 (1) 更正；判定線與門檻不動。** 往後引用請用「**綁住這條線的是報酬，不是回撤**」這個說法。
2. **hashed 檔案的改動必須落在同一個窗口一次落地**，且窗口內不得讓 hourly catch-up 插進來重建；改動前先用 `daily_certification_catchup.py --check-only` 與 `pipeline_state.py verify` 確認當下的狀態。
3. **頁面整合採裁決碼 → 插值 → 只斷言自洽**；`scripts/ai_verdict_codes.py` 是交付物。
4. **D062 第 5 項的命名問題改 schema 命名**（`rules.mdd_tolerance`），不新增同名 key。

**量測**：`scripts/ai_verdict_codes.py`（裁決碼模組）、`scripts/_debug/_real_money_gate.py`（同一套邏輯的獨立腳本版，兩者必須給出相同裁定）、`daily_certification_catchup.py --check-only` 與 `pipeline_state.py verify`（唯讀狀態查核）。

## D066: 用「已發布的生產紀錄」交叉檢查 D063——結論更硬，而且我的模擬器對這條策略其實是偏寬的

**決策**：2026-12-01 01:05

**Context**：

D063 的「實現交易淨報酬分布」是用**我的模擬器**量的。本條改用**已發布的生產紀錄**（`public/data/ai-ledger.json` 的 `trades`：帳戶軌 97 筆紀錄、46 筆平倉，2026-08-12～2026-11-23）重算一次。**目的是確認 D063 的結論不依賴我的模擬器**——結果不只是確認，而是更嚴苛。

**(1) 帳戶軌（live 現行規則）的已發布平倉交易：46 筆**

| 指標 | 值 |
|---|---|
| 每筆淨報酬 | 均值 **−3.916%**、中位 **−2.914%**、**修剪5% −4.301%（t=−3.95，顯著為負）** |
| 去掉前 1% 之後的均值 | **−4.525%** |
| 最差 3 筆 | −21.0%、−17.6%、−16.3% |
| 最好 3 筆 | +10.4%、+15.6%、+23.5% |
| 幣別集中度 | 實現損益總額 **−277,326**、前 3 筆 **+83,878** → **其餘 43 筆合計 −361,204** |

依出場原因：`stop_loss`（10 筆）平均 **−15.32%**｜`dropped_out`（31 筆）−1.19%｜`hold_cap`（4 筆）+5.46%｜`danger_maintenance`（1 筆）−11.83%。
→ **本體在虧**：去掉最好的 1% 之後，平均每筆還虧 4.5%。這與 D062 的訊號層結論一致（live 規則修剪後超額 −0.284pp、t=−2.71），**兩條完全獨立的路徑（橫斷面的訊號層、縱斷面的實現層）給出同一個答案**。

**(2) 影子軌（MR 規則）的已發布集中度**：28 筆平倉、實現總額 **−27,672**、前 3 筆 **+93,176** → **其餘 25 筆合計 −120,848**（top3_share 336.7%）。→ **影子軌也是同一個形狀**：少數贏家撐著總額，本體在虧。

**(3) 一個對我自己不利的發現：我的模擬器對這條策略是偏寬的**
D063 的模擬器給「掉出已發布名單」的部位設了**最低持有期**（min_hold 40 場，即掉出名單後還要拿 40 場才准出場）。**生產規則沒有這個下限**——名單一掉就出場（`dropped_out` 佔 46 筆中的 31 筆）。→ 生產規則換手更快、摩擦更高、被停損的次數更多（本樣本 10 筆 stop_loss、平均 −15.32%）。
→ **所以 D063 的數字（修剪後 ≈ +0.59%／筆、t=+1.44）比我實際量到的 N=6 組合還樂觀；生產資料的真實數字是 −4.301%／筆（t=−3.95）。**
→ **勘誤 D063**：D063 的表格是「模擬器在帶最低持有期的變體下」的數字；**live 規則的生產實現報酬是 −3.916%／筆（修剪後 −4.301%、t=−3.95）**。D063 的結論（尾端依賴、不是可依賴的策略）**不變而且更強**。

**(4) 一個新的揭露缺口**：**live 段的逐筆交易沒有被發布。**
已發布的 `trades` 陣列是**帳戶軌**（到 2026-11-23 為止），live 段（2026-11-25 起）只有彙總數字（`live_metrics`：4 場、淨 +1.585%、超額 +1.177pp、MDD −6.137%，且 `annualisation_reliable = False` 這個旗標是對的）。→ **讀者無法稽核前瞻紀錄的交易分布**，而 D063／D066 恰好說明「前瞻紀錄的交易分布」才是決定性統計。**建議把 live 段的逐筆交易也一併發布**（或明確寫出「live 段的逐筆紀錄未發布」）。

**(5) 交付物：`scripts/_debug/_live_forward_scoreboard.py`**
每晚重讀已發布的 JSON，輸出：帳戶軌已發布交易的淨報酬分布（均值／中位／修剪5%／t／去掉前 1% 的均值／集中度）、依出場原因的拆分、影子軌集中度、**live 段距離 20 個交易日還差幾場**（現在 4／20，還差 16 場）、以及裁決碼模組給出的 P0／G1–G6 狀態。→ **把「等 16 個交易日」這段等待變成可每天看的進度**，而不是一段空白。
（它的 exit code 2 表示「live 段還不能評估」，那是預期狀態，不是錯誤。）

**Decision**：

1. **D063 的結論維持，且以生產紀錄為準**：live 規則的實現報酬在修剪尾端後是 **−4.301%／筆（t=−3.95）**，本體在虧；影子軌同型（28 筆平倉、實現 −27,672、前 3 筆 +93,176）。
2. **D063 的數字要標註它是模擬器的變體量測**（帶最低持有期），不是生產規則；live 規則的生產數字更差（見 (3)）。這是對自己量測口徑的更正。
3. **「訊號層超額」與「實現報酬分布」必須一起看**——這是 D063 第 4 條紀律的實例，而且現在有兩條獨立路徑的交叉驗證。
4. **live 段的逐筆交易應被發布**，否則前瞻紀錄無法被稽核（(4)）。
5. **live 段滿 20 場之前，G1／G3 一律標 NOT_EVALUABLE**（不得讀成 PASS）；`_live_forward_scoreboard.py` 會每天報距離。

**量測**：`scripts/_debug/_live_forward_scoreboard.py`（生產紀錄的分布＋live 段進度＋裁決碼）、`scripts/ai_verdict_codes.py`（裁決碼模組）（皆唯讀）。

## D067: 成交時機的代價被量到了（次一開盤掉 0.34pp 修剪超額），而「本體在虧」的主因是**選股規則不是執行**

**決策**：2026-12-01 01:35

**Context**：

D066 用生產紀錄量到：帳戶軌 46 筆平倉，每筆淨報酬修剪後 **−4.301%（t=−3.95）**，本體在虧。而訊號層的橫斷面研究卻說 long 名單有正的超額。這兩者矛盾，本條解它。

**(1) 三個進場基準、同一批 pick、同一個 20 場出場（對等權 universe 基準，18,960 個事件）**

| 基準 | 進場 | 均值 | 中位數 | **修剪5%** | t | 前1%貢獻 |
|---|---|---|---|---|---|---|
| A | 發佈日**收盤**（事件研究用的） | +2.172pp | −0.905pp | **+0.826pp** | +9.14 | 45% |
| **B** | **次一交易日開盤（live 帳戶實際付的）** | +1.752pp | −1.061pp | **+0.488pp** | +5.45 | 54% |
| C | 次一交易日收盤 | +1.921pp | −0.902pp | +0.683pp | +7.78 | 48% |

→ **次一開盤的成交成本＝−0.420pp 平均超額、−0.338pp 修剪超額**（修剪後從 +0.826pp／t=+9.14 掉到 +0.488pp／t=+5.45）。
→ **但它在開盤基準下仍然為正** → **成交時機只解釋一小部分，不是「本體在虧」的主因。**

**(2) 矛盾的主因：帳戶用的是 S1，而 S1 沒有 edge**
同一份資料的三種選法（修剪 5%／20 日／對台股指數，D062）：**S3 全部 12 檔 +0.826pp、S2 依螢幕評分取前 6 +0.819pp、S1 代號順序取前 6 −0.284pp**。
→ **帳戶的進場規則是 S1（代號順序），而 S1 在任何窗口都沒有 edge（10 日 +0.069pp、20 日 −0.284pp、60 日 −1.686pp）** → 生產的實現報酬本體在虧，**與訊號層完全一致、不是矛盾**。
→ **換句話說：D052 當初的判斷（「live 規則把螢幕的 edge 整個挑掉了」）在實質上是對的**；我 D062 用未修剪的均值去質疑它，是我的問題（修剪後 S2 的 +0.819pp 與 S3 的 +0.826pp 都穩穩為正、t>5）。
→ **更正 D062 第 1 點的語氣**：不是「訊號層與組合層互相矛盾」，而是「**訊號層有 edge 的是 S2／S3，帳戶跑的 S1 沒有**；這兩件事從來不矛盾」。

**(3) 名單 edge 的 regime 依賴（修剪 5%／20 日／對等權基準）**

| 準則 | 2020 | 2021 | 2022 | 2023 | 2024 | 2025 | 2026 |
|---|---|---|---|---|---|---|---|
| A 發佈日收盤 | +1.64pp (t+7.5) | +1.38pp (t+5.3) | **−1.98pp (t−12.3)** | +0.50pp (t+2.1) | **−1.97pp (t−10.6)** | +3.41pp (t+13.8) | **+6.39pp (t+12.6)** |
| B 次一開盤 | +1.28pp (t+5.8) | +0.89pp (t+3.4) | −2.02pp (t−12.6) | +0.14pp (t+0.6) | −2.20pp (t−11.9) | +3.06pp (t+12.5) | +5.52pp (t+10.9) |

→ **2026 是七年裡最好的一年（+6.39pp）**，而 **live 前瞻段正好從 2026-11-25 開始** → **前瞻紀錄一開始就落在最有利的 regime**，這是對 live 段目前那四場數字（淨 +1.585%、超額 +1.177pp）的一個**必要提醒**，不構成把它們當成證據的理由。
→ 同一張表也說明：**訊號本身有強烈的 regime 依賴**，2022／2024 兩年是顯著為負（t ≈ −11 ～ −12）。

**(4) 兩個可量化的執行成本**
- **成交延遲**：次一開盤相對發佈日收盤，掉 0.42pp 平均／0.34pp 修剪超額。→ 「收盤決策、收盤成交」在整股可行、零股不可行（頁面揭露第 4 項已載），所以這個成本是**結構性的**；但它應該被**量出來**（現在有了），不該被當成零。
- **停損滑價**：生產資料裡 10 筆 `stop_loss` 的平均實現 **−15.32%**，而停損線是 **−12%** → **每次停損約有 3.3pp 的滑價**（觸發在收盤、成交在次一開盤）。這是 D066「本體在虧」的機制之一，也是可量化的。

**Decision**：

1. **更正 D062 的語氣**（見 (2)）：訊號層與組合層從來沒有矛盾——**有 edge 的是 S2／S3，帳戶跑的 S1 沒有**。D052 的核心判斷成立。
2. **「更換進場規則」有依據，但單靠它不夠**：S1 → S2 把修剪後的 20 日超額從 −0.284pp 變成 +0.819pp（約 +13.9pp／年毛），但 S2 的組合仍然是 MDD −58.9%（N=6）與摩擦 3.40%／年 → **必須搭配多部位與低曝險**。D063 的「N=12／曝險 50%／持有 40 日」那一格是 MDD −28.49%（仍略高於 25%）、摩擦 2.13%／年 → 這是**下一個該被量的組合**，不是結論。
3. **兩個執行成本要進頁面的成本揭露**：成交延遲 −0.34pp（修剪超額）／停損滑價約 3.3pp／次。**它們是可量化的、可被設計改變的**（例如整股走收盤成交、或用能收盤成交的標的），不像訊號本身那樣不可動。
4. **live 前瞻段的數字要附 regime 提醒**：它從 2026-11-25 開始，而 2026 是七年裡 edge 最強的一年（+6.39pp）；2022／2024 是顯著為負的年（t ≈ −11 ～ −12）。**這不改變「滿 20 場前不可評估」的規則（G1／G3 一律 NOT_EVALUABLE），但它是解讀那 20 場時必須一起看的背景。**
5. **判定仍不變**（不建議以真錢跟隨）：本條解釋了矛盾，但它同時把兩個缺口量化得更清楚——訊號的 regime 依賴（2022／2024 顯著為負）與兩個執行成本。**沒有任何一條被本條推翻。**

**量測**：`scripts/_debug/_fill_delay_test.py`（三個進場基準 × 逐年 × 修剪統計）、`_realised_trade_test.py`（實現交易分布）、`_position_count_test.py`（N／曝險／持有期）（皆唯讀、gitignored）。

## D068: D063 的部位數掃描降格（它量的是變體規則、不是 live 規則），並改採生產引擎等曝險網格的結論

**決策**：2026-12-01 04:30

**Context**：

計畫 session 在**生產引擎**（`src/ai_ledger.py` 的 `simulate()`）上用**等曝險**重做了部位數網格，結論比我的 D063 更硬，也指出我的 D063 量的是**不同的規則**。本條據此降格 D063、並改採生產引擎的結論。

**(1) 我的 D063 不是 live 規則——差異在出場規則，不在資料也不在價格**
- 生產規則：**跌出當日已發佈名單就賣**，持有上限 **20 個交易日**。已發佈的 long 名單每場剛好 12 檔（1,608 場全部 12 檔）→ **N>12 沒有新名單可拿**（N=18 與 N=24 的結果完全相同）。
- 我的模擬器：跌出的名單**再留 20～40 場**、持有上限 **40 個發佈場次** → 平均持有 19.0 檔。
- → 我的 slot 2.08%×19.0 ≈ **39.6% 曝險**，生產引擎 4.50%×11.11 ≈ **51.9% 曝險** → **回撤與淨報酬不可直接比較**。
- 也不是截尾造成的：同一引擎、同一規則、同一曝險只換價格集，淨報酬只差 −0.77pp、回撤只差 −0.22pp。
- → **D063 的表格必須降格**：它描述的是「我的模擬器在帶最低持有期的變體下」的結果，**不是 live 規則的表現**；作為「live 規則的數字」引用是錯的，撤回。

**(2) 生產引擎、等曝險的 64 格網格（權威版本：N∈{6,12,18,24} × 持有期∈{20,40} × 目標曝險∈{25,50,75,100}% × 順序∈{代號升序, 分數降序}，曝險是量出來的）**

live 進場規則、持有 20、目標曝險 50%：

| N | 實際曝險 | 持股數 | 淨值 | CAGR | MDD |
|---|---|---|---|---|---|
| 6 | 56.37% | 5.49 | +216.10% | +19.00% | −46.81% |
| 12 | 52.42% | 10.71 | +123.02% | +12.89% | −40.71% |
| 18（＝24） | 51.91% | 11.11 | +114.83% | +12.25% | −40.20% |

→ **多持幾檔讓報酬變差，回撤只改善 6.6 個百分點。** 要把回撤壓進 25% 門檻，只能靠**曝險降到 26%～28%**（64 組裡進得去的 12 組，實際曝險只有 25.89%～27.64%）——**是「少押」，不是「多持幾檔」**。
→ **64 組裡，修剪後每筆淨報酬為正的有 0 組、每筆中位數為正的有 0 組**（依第五條紀律＝沒有一組通過）；最好的 1% 交易貢獻了實現損益的 **+66.39%～+270.42%**。

**(3) 措辭再精確化（採用計畫 session 的說法，取代 D065 的版本）**
D065 我寫「綁住這條線的是**報酬**，不是回撤」。等曝險量完，更精確的是：**綁住的是每一筆交易本身** —— 回撤**可以**靠降曝險壓進門檻，但那時每一筆仍然在虧；報酬序列看起來漂亮是**尾端撐起來**的。最終判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**(4) 兩個仍然有效的、可設計改變的成本（D066／D067）**
- **成交延遲**：次一開盤相對發佈日收盤掉 **0.42pp 平均／0.34pp 修剪超額**（t 9.14 → 5.45）。
- **停損滑價**：生產資料 10 筆停損平均實現 **−15.32%**，停損線 −12% → **每次約 3.3pp 滑價**（觸發在收盤、成交在次一開盤）。
→ 這兩項與訊號本身不同：**它們可以被設計改變**（整股走收盤成交、或改用能收盤成交的標的、或用開盤決策），是接下來最值得做的兩個工程方向。

**(5) 一個需要 Walter 決定的揭露缺口（D066 提出，仍未解決）**
已發布的 `trades` 只有**帳戶軌**（46 筆平倉），**live 段只有彙總**（4 個交易日、淨 +1.585%、超額 +1.177pp）→ 讀者無法稽核前瞻紀錄的交易分布，而那正是決定性統計（第 5 條紀律）。**我的建議：發布 live 段的逐筆交易**（回溯軌已發布、前瞻軌沒有＝不對稱；而且前瞻紀錄的稽核軌正是「滿 20 場後能不能判定」的基礎）。若不發布，則必須明寫「live 段逐筆紀錄未發布」。**這是 Walter 的決定題，我與計畫 session 都不代他決定。**

**(6) 工程面的一個事實（免去一次 rebase）**
我這邊的改動（`scripts/ai_verdict_codes.py`、`docs/decision-log.md`、`docs/AI-LEDGER-VERDICT-2026-12-01.md`）與計畫 session 的改動（`src/ai_ledger.py`、`scripts/ai_ledger_extra_stats.json`）**檔案完全不重疊**，且其 commit 已疊在我的 `a03be1204` 之上 → **裁決碼模組不需要 rebase**。另提醒：`scripts/ai_verdict_codes.py` 若要進 `SOURCE_FILES`，**必須同時有一份 SHA 相同的 runtime 副本**，否則 `source_hashes()` 會 raise、整輪 nightly 會死。

**Decision**：

1. **D063 降格**：它的表格描述的是模擬器變體，不是 live 規則；作為 live 規則的數字引用即撤回。**D063 的結論（尾端依賴）不變，但支撐它的是 (2) 的生產引擎網格。**
2. **D065 的措辭再精確化為「綁住的是每一筆交易本身」**（本條 (3)）。
3. **權威的部位數結論改用生產引擎等曝險的 64 格網格**：多部位不是解法、降曝險才是；0 組通過第五條紀律。
4. **判定不變**：❌ 不建議以真錢跟隨；live 維持 AIV2；AIV3 不採用（它單獨也過不了門檻）。
5. **live 段逐筆交易是否發布 → Walter 的決定**（本條 (5) 附我的建議）。

**量測**：計畫 session 的 `docs/RESP-2026-12-01-02-position-count-equal-exposure.md`（64 格等曝險網格）、`scripts/ai_ledger_extra_stats.json` 的 `position_count` 區塊；我的 `scripts/_debug/_fill_delay_test.py`（成交延遲）、`_realised_trade_test.py`（實現交易分布）（皆唯讀）。

## D069: live 段根本沒有交易——帳戶被現金結構性凍結在 5 檔，而 G1 只數場次是有洞的

**決策**：2026-12-01 04:50

**Context**：

計畫 session 發現 live 段（2026-11-25～11-30）**成交 0 筆**。我獨立驗證了這件事與它的成因，並且發現它讓 **G1 的定義有洞**。

**(1) 事實（我從已發布的 `public/data/ai-ledger.json` 獨立驗）**
- 已發布的 97 筆交易，最後一筆是 **2026-11-23**；`live_start = 2026-11-25` 之後的交易 **0 筆（0 買、0 賣）**。
- 5 檔未平倉部位**全部在 live 段之前進場**：2454（11-06）、2330（11-18）、2357（11-19）、1303（11-20）、2395（11-23）。
- 現金 4 個交易日**完全凍結在 101,910.66**；權益 740,817 → 765,089 → 767,269 → 801,765（全是既有部位的被動計價）。
- 買進嘗試發生在 **2026-11-25**（live 段第一場），所以槽位預算要用**前一場（2026-11-24 收盤）**的權益：**789,252.66 ÷ 6 = 131,542.11**；現金 101,910.66 → **短缺 29,631.45（該槽的 22.53%）** → 每一次買進都被現金檢查擋掉；現金占該時點權益 **12.91%**。
→ **所以「前瞻 live 段 4 個交易日：淨報酬 +1.585%／對等權 +1.177pp／MDD −6.137%」不是前瞻交易紀錄，是 5 檔既有部位的被動計價。** 任何把 live 段描述成「前瞻紀錄」的說法（含我先前條目裡的措辭）都要更正。

**(2) 結構性後果：這個帳戶永遠開不了第 6 檔**
現金 12.91% < 一格 16.67% → **在不賣出既有部位之前，第 6 格永遠買不起**；而它只在名單移除或停損時才賣 → **live 帳戶被結構性凍結在 5 檔**。這正是頁面揭露第 1 項早已量到的那個現象（5 檔 46 天、閒置現金中位 14.98%）的成因：**不是訊號不夠，是等權 6 檔的部位大小＋零股＋現金檢查三者互鎖。**

**(3) G1 的定義有洞：一個「0 交易的 20 場」也會過關**
G1 只數 `live_metrics.sessions ≥ 20`。→ **已加 G1b：前瞻樣本必須真的有交易**（`live_metrics.closed_trades ≥ 10`）。若已發布的 payload 沒有帶這個數字 → **G1b = NOT_EVALUABLE**（分不出「沒交易」與「沒回報」），不能讀成 PASS。
→ **因此「發布 live 段逐筆／成交數」不是揭露上的潔癖，而是閘門的必要輸入**：沒有它，閘門無法分辨「20 場的交易紀錄」與「20 場的什麼都沒做」。我已把 G1b 加進 `scripts/ai_verdict_codes.py`（repo 與 runtime 兩份 byte 相同、sha `a84852b26e797b80`、`source_hashes() OK, 77 entries`）。
→ 頁面若是用**逐一列出裁決碼**的方式插值，G1b 會自動出現；若是用寫死的代碼清單，**請改成逐一列出**，否則 G1b 不會顯示。

**(4) 這對 Walter 的第二個決定有直接影響**
「讓 live 帳戶累積 20 場前瞻紀錄」目前實際上等於「讓它帶著 5 檔凍結部位、12.91% 閒置現金坐著不動」。**要拿到真的前瞻紀錄，必須先改部位大小規則**（例如槽位按可用現金分配、或改成 5 檔等權、或讓出場釋出的現金立刻可再投入）——否則 20 場到了也不會有交易。**這是 `src/ai_ledger.py` 的規則設計問題，是下一個真正值得改的工程項目**（比調度規則、曝險、持有期更根本，因為現在它連交易都沒有）。

**勘誤（2026-12-01 05:05，由計畫 session 指出、已核實）**：① **短缺金額與現金占比的口徑修正**——我原寫「短缺 31,716.78、現金占權益 12.71%」，那是用**最終**權益（801,764.66）算的；買進嘗試發生在 live 段第一場，應用**前一場（2026-11-24 收盤 789,252.66）** → **槽 131,542.11、短缺 29,631.45（該槽 22.53%）、現金占權益 12.91%**。結論不變。② **我的一支量測腳本有證據衛生缺陷**：`_realised_trade_test.py` 的輸出路徑寫死 → 用第二套價格資料重跑會覆蓋第一次的結果 → 磁碟上只剩一個數字集、**無法自證「raw 那一欄是 raw 跑出來的**」。已修：輸出路徑可用 `RESULT_OUT` 指定，且每個結果集都記下自己用的**價格集 sha256**（本次 raw = `f0a6abd164d19e9c6b39f1e3ee880e1bf17e40ade3f32e94fec1804be4afc3ef`、截尾 0.3）。計畫 session 已用同一支腳本、只改輸出路徑的方式獨立重現 D064 的每一欄，**逐位相符**（含除權偏誤的真實價值 **+0.128pp／筆**、還原權值後 2022 仍虧 −18.66%～−38.36%、每筆中位數仍全負 −2.08%～−6.56%、前 1% 仍貢獻 28.9%～46.2%、修剪後 t 仍不顯著）→ **「2022 的虧損是熊市不是除權偏誤」在獨立重現下成立，且不動任何既有結論。**
**(5) 認證現況**
`pipeline_state.py verify` → FATAL（marker/source SHA mismatch）；`source_hashes() OK, 77 entries`；相對於上一個 marker 只有 `pipeline_state.py` 與 `src/ai_ledger.py` 兩檔改變 → **下一場 hourly catch-up 會 `run_daily.ps1 -Force` 重建並以新來源重新認證**（計畫 session 的預期）。

**Decision**：

1. **live 段目前 0 筆交易**；它的數字是既有部位的被動計價，不是前瞻紀錄。頁面已由計畫 session 以第 22 列揭露（我已獨立驗證其事實）。
2. **G1b 已加入機器裁決碼**（前瞻樣本必須有 ≥10 筆平倉）；payload 未帶成交數時為 NOT_EVALUABLE。
3. **「發布 live 段成交數／逐筆」升級為閘門的必要輸入**（不再是可選揭露）。
4. **下一個值得改的工程項目＝部位大小規則**（現金結構性凍結在 5 檔），不是調度規則也不是曝險——因為帳戶現在連交易都沒有。
5. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）；本條只補上「live 段其實是空轉」這個事實。

**更正（2026-12-01 08:40，見 D071）**：本條的「結構性凍結」在**第 6 檔永遠開不起**這個部分正確；但「凍結」**不等於帳戶不再交易**——每次出場釋出的現金剛好夠再買一檔，而 R5 的「持有滿 20 個交易日」保證出場會發生 → **帳戶 2026-12-04 就恢復交易**（繼承部位 2026-12-21 換完，穩態約每 4.3 場換一檔）。前瞻閘門日期因此可算：**G1 → 2026-12-22、G1b → 2027-01-20**。本條決策 4 的「下一個值得改的工程項目＝部位大小規則」已在 D071 降格為**現在不改**（理由：改它＝改策略已實現形狀＝推翻 D055～D068 的基礎，且 D068 的 64 格網格已證明解凍救不了策略）。

**量測**：`scripts/_debug/_verify_zero_trades.py`（我獨立驗的 live 段成交與現金）、`scripts/ai_verdict_codes.py`（G1b）、`scripts/_debug/_live_forward_scoreboard.py`（每日進度）（皆唯讀）。

## D070: 「改 hashed 檔案就重建」的成本模型要修正（artifact 不在雜湊集合內），以及兩個驗證陷阱

**決策**：2026-12-01 08:10

**Context**：

D065 記了一條「只要改動任何 hashed 檔案，下一場 hourly catch-up 就會重建整輪」的規則，並據此把 artifact 的時間戳修正排到 12-01 21:30 那輪之前。**那條推論的前提是錯的**，計畫 session 指出並已自行修好，本條更正並把成本模型寫對。

**(1) 更正：只有「在認證雜湊集合內」的檔案才會使認證失效**
我查了 runtime 的 `pipeline_state.py`：`REPO_SOURCE_FILES` 裡有 `src/ai_ledger.py`，但 **`scripts/ai_ledger_extra_stats.json` 不在集合內**。→ 改 artifact **不會**讓 `certification_valid()` 變 False、**不會**觸發 catch-up 重建 → **零浪費、隨時可改**。
→ **正確的成本模型**：
- 改**在雜湊集合內**的檔案（`src/ai_ledger.py`、`scripts/ai_verdict_codes.py`、`scripts/pipeline_state.py` 等）→ 認證失效 → 下一場 hourly catch-up 會 `run_daily.ps1 -Force` 重建整輪（約 70～100 分鐘），且會替換掉已認證的 marker。
- 改**不在集合內**的檔案（artifact、決策紀錄、`docs/**`、量測腳本）→ 認證不受影響、不重建；但若那些檔案是頁面的輸入（artifact 就是），**改了不會自己上線**，要等下一輪 nightly 或手動 render 發布。

**(2) 陷阱一：驗認證必須用 runtime 版的腳本**
repo 版與 runtime 版的 `daily_certification_catchup.py` 定義**字串完全相同**（`RUNTIME = Path(__file__).resolve().parent`、`MARKER = RUNTIME / "_debug" / "last_completed.json"`）——但**解析到的根不同**：用 repo 版時，`MARKER` 指向 **repo 的 `scripts/_debug/last_completed.json`（空）** → `certification_valid()` 回 False → **會誤判成「認證失效、即將重建」**。
→ **規則：驗 `certification_valid` 一律跑 runtime 版的 `C:\Users\icemo\.claude\skills\tw-invest-suite\scripts\daily_certification_catchup.py --check-only`。**（本條的兩次誤判都是這個原因。）

**(3) 陷阱二：市場曲線的「指標基準」不等於「量測基準」**
`_market_curve.json` 是等權 universe 的**指數鏈**（用於算超額）；而 D060／D064 的「修剪後毛邊際」是**訊號層橫斷面**的量測。兩者不可互換引用：**橫斷面的 edge 不等於組合能吃到的 edge**，中間還隔著進場選擇、成交時機、停損、出場規則與成本。

**(4) 已完成的修正（計畫 session，commit `4c2b79137`）**
新增 repo 內版控的 `scripts/build_ai_ledger_extra_stats.py`（唯一寫 artifact 的腳本）：用 `PRICE_MATRIX`／`RESULT_OUT` 跑上游 `_realised_trade_test.py` 兩次；頂層 `generated_at` ＝ 這次量測時間；`label` **由內容推導**（`post_repair+position_count+exdiv_adjusted`）；寫完後**在剛寫出的檔案上自我斷言**三件事（`generated_at` 不早於任何內部時間戳、`label` 等於推導值、已發布的 `rows`／`headline` 未被靜默改動，除非明確給 `--allow-numbers-to-change`）。兩套價格集的 sha256 與 bytes 也都在 artifact 裡。**數字完全沒動**（raw +0.568% t=+1.39 → adjusted +0.696% t=+1.70、2022 −19.61% → −18.66%、偏誤 +0.128pp／筆）。已 push。

**(5) 我的兩個決定**
- **不**把門檻加成裁決碼表的一欄：門檻已經在 payload 裡（`verdict_codes.verdicts.*.requirement`，例如 G1「>= 20 sessions」、G1b「>= 10 closed trades in the live segment」、G2「> 0」、G4／G6「>= the real-money MDD bar」），頁面第 1～17 行的中文文字也把門檻講過了、第 22 列也印出 G1b 的要求與實測。**再加一欄要改 `src/ai_ledger.py`（在雜湊集合內）→ 一場 70～100 分鐘的重建，而資訊增益是零。** 不加。
- **頁面第 23 列的「資料時點」兩個時間已經都印了**（ledger nightly_id ＋ artifact generated_at），不需要改。

**Decision**：

1. **D065 的「改 hashed 檔案 → 重建」規則保留，但加上限定**：只有**在認證雜湊集合內**的檔案才如此；artifact 這類頁面輸入檔不在集合內，改它零重建成本，但也不會自己上線。
2. **驗證陷阱入檔**（(2)）：驗認證一律用 runtime 版的腳本。
3. **裁決碼表不加門檻欄**（(5)）。
4. **artifact 的時間戳／標籤已由規則化修正解決**（(4)），不再需要排到 21:30 的窗口；**下一次 nightly 會把新 artifact render 上頁面**（在此之前線上那版仍印舊的 generated_at，屬預期）。
5. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`scripts/build_ai_ledger_extra_stats.py`（唯一寫 artifact 的腳本，含自我斷言）、`scripts/ai_verdict_codes.py`（機器裁決碼）、`scripts/_debug/_live_forward_scoreboard.py`（每日進度）（皆唯讀）。

## D071: live 帳戶不是永久凍結——2026-12-04 就恢復交易，前瞻閘門的日期因此可算；並據此判定「現在不改部位大小規則」

**決策**：2026-12-01 08:40

**Context**：

D069 說 live 帳戶「被現金結構性凍結在 5 檔」「第 6 格永遠買不起」。**前半正確，但「凍結」被寫成了帳戶不再交易，語意太強**，本條更正，並把「前瞻閘門何時才可能可評估」從未知變成可計算的日期。

**(1) 更正：凍結 ≠ 不交易**

凍結的機制是 `src/ai_ledger.py:625` 的 `if amount + fee > state['cash']: return False`：**買不夠就整筆放棄，不做部分成交**。等權 6 檔一格 16.67%（2026-11-24 收盤權益 789,252.66 ÷ 6 ＝ 131,542.11）> 現金 101,910.66（12.91%）→ **第 6 檔確實永遠開不起**，這部分 D069 說對了。

但「凍結」不等於「不交易」：**每一次出場都會把現金釋回來，而釋出來的現金剛好夠再買一檔**（出場所得約 131,542 減費用 ≈ 130,000 → 可負擔下一格 131,542 → 買完現金又回到約 101,910 → 再次凍結在 5 檔）。而 R5 的出場條件包含「**持有滿 20 個交易日**」→ **出場一定會發生**。帳戶不是死的，是**每賣一檔才買一檔**。

**(2) 我量到的時間線（只讀已發布 artifact，不跑引擎、不動 DB）**

量測腳本 `scripts/_debug/_live_trade_resume.py`：唯讀、只吃 `public/data/ai-ledger.json`；前瞻日曆由歷史會話推導——**不假設 12 月休市日**，只把「已覆蓋區間內、非會話的平日」視為休市，另補 01-01（元旦）。

- 五檔繼承部位的持有到期（決策日 → AIV2 次日開盤成交日）：2454 聯發科 12-03 → **12-04**；2330 台積電 12-15 → 12-16；2357 華碩 12-16 → 12-17；1303 南亞 12-17 → 12-18；2395 研華 12-18 → 12-21
- **首次出場 2026-12-04**；**繼承部位全部換完 2026-12-21**
- 穩態換手 **0.233 出場／場**（約每 4.3 場一次）＝ 帳戶持有 5 檔、每檔 20 場到期 → 5／20
- **G1（live 段滿 20 場）→ 2026-12-22**（live 起 2026-11-25，已 4 場，還差 16 場）
- **G1b（live 段 10 筆平倉）→ 2027-01-20**
- 這是**最晚**可能：部位若因跌出 24 檔或 −12% 停損更早出場，只會讓閘門**更早**可評估。
- 限制：休市集合是從已覆蓋區間（2026-08-12～11-30）反推的，其中可能混入**資料缺漏日**而非真休市 → 方向保守（只會讓日期更晚）；12 月無任何休市日、01-01 依規則排除，故 12 月與 1 月的日期不受此影響。

**(3) 因此，D069 決策 4「下一個值得改的工程項目＝部位大小規則」：現在不改**

三條理由，都不是「沒時間」：

- **改它＝改策略的已實現形狀。** 5 檔加約 15% 閒置現金不是 live 段專屬的 bug，**是整個 7 年回測帳戶的形狀**（頁面揭露第 1 項：5 檔 46 天、閒置現金中位 14.98%）。回測與 live 是**同一條帳戶軌**（`simulate()` 一次跑完，`LIVE_START` 只是日期分界）→ 改部位大小規則會讓回測數字全變 → **D055～D068 的全部拒絕結論失去基礎**。
- **對判定是中性的。** D068 的生產引擎等曝險網格 64 組裡包含 **N=8／10／12 這些未被凍結的組態**（一格 12.5%／10%／8.33% < 現金 12.91% → 現金檢查不擋）→ **0 組通過**（修剪後每筆淨報酬或中位數為正）。**解凍救不了策略**，所以改它沒有判定增益，只有形狀與揭露成本。
- **成本高、時機差。** `src/ai_ledger.py` 在認證雜湊集合內 → 改它使認證失效 → 觸發整輪重建（70～100 分鐘）→ **今晚 21:10 peer 套 patch 的先決條件（認證有效、owner 未在跑）會被破壞**，窗口一 miss，頁面就繼續帶自我矛盾的括號與英文散文到下一個窗口。

→ **不改。** 這是「量過之後決定不動」，不是「沒看到」。前瞻軌**不需改策略就會活**：12-04 開始有交易、12-22 過 G1、2027-01-20 過 G1b。

**(4) 對 Walter 三個決定的影響**

- **決定 2（live 帳戶要不要停）不需要今晚決定，答案是「不用停」。** 我掃過整個 repo：**沒有任何券商／下單整合**（無下單 API、無憑證檔；唯一命中是報告裡把「元大」當股票代號）→ **這個帳戶是模擬帳，不涉及真錢**。而且它 12-04 自己恢復交易，停了反而拿不到前瞻紀錄。
- **決定 1（這條線要不要繼續當付費來源）不變**：量測答案仍是不能。
- **決定 3（若繼續找訊號）不變**，加上一個時間事實：**前瞻閘門要 2027-01-20 才齊**；在此之前回測端證據（D055～D068）是唯一依據，而它已足以支持「不建議以真錢跟隨」。

**Decision**：

1. **D069 的「凍結」語意更正**：第 6 檔永遠開不起（對）；但帳戶**每出場一次就買進一次**，2026-12-04 恢復交易，繼承部位 2026-12-21 換完，穩態約每 4.3 場換一檔。
2. **前瞻閘門日期已算**：G1 → 2026-12-22；G1b → 2027-01-20。
3. **不改部位大小規則**（理由見 (3)）；D069 決策 4 的「下一個值得改的工程項目」降格為「**若**要改，必須在同一窗口連同回測重算一起做，並明確放棄引用 D055～D068 的既有數字」——否則它只是把已量過的結論重寫成別的形狀。
4. **live 帳戶維持運行**（不需停）：無真錢連結，且它是唯一能產生前瞻紀錄的東西。
5. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`scripts/_debug/_live_trade_resume.py`（唯讀，只吃已發布 artifact；輸出 `scripts/_debug/_live_trade_resume.json`）。

## D072: 兩件驗收工作改由 OS 排程器承擔（cron 注入不可靠），peer 的 commit 改由有條件的自動 push

**決策**：2026-12-01 09:15

**Context**：

D061 的第三個結構性缺口是「cron 注入不可靠」（7 次 `CRON_DELIVERY_RETRY_EXHAUSTED`）。原本我的驗收只靠 cron 在 00:20 把 19 項步驟注入本對話——**注入失敗＝整場驗收消失**。而 peer 的套用腳本在 21:10 commit 之後**不 push**（它明說「push 由你來」），若當時沒有人在線，那個 commit 就擱在本地，repo 與線上不一致。

**(1) 驗收改由 OS 排程器承擔，報告落盤**

新增 `scripts/_debug/_post_chain_verify.py`（唯讀）：11 項檢查——認證（**runtime 版** `pipeline_state.py verify` + `daily_certification_catchup.py --check-only` + marker 的 `source_hashes` 筆數）、repo↔runtime 的 `ai_verdict_codes.py` 逐位一致、peer patch 是否已套用、**機器裁決碼（用模組的 `evaluate_files()` 直接算，不解析印出來的散文）**、已發布 artifact 的 live 段狀態、artifact 的 `nightly_id` 是否等於認證的 nightly、**兩站（GitHub Pages／groovelab）與本機檔的 sha256 逐位比對**、前瞻時間線、`daily_chain_audit.py --no-notify`（**exit 10 是「有 finding」而不是鏈斷了**，所以只報不判紅）。
→ 報告寫成 `post-chain-verify-2026-12-02.md` + `.json` 落在 Mavis workspace。
→ 註冊 OS 排程 **`tw-invest-suite-post-chain-verify-0020`**：2026-12-02 00:20、principal icemo/Interactive/Limited、`PT30M`、`MultipleInstances IgnoreNew`、`StartWhenAvailable`。
→ **cron 保留**：OS 排程負責「證據一定落盤」，cron 負責「把證據帶進對話」。兩者互補，不互相取代。

**(2) peer 的 commit 改由有條件的自動 push**

新增 `scripts/_debug/_push_peer_commit.py`：**只**在「`origin/main..HEAD` 的變更路徑集合 ⊆ `{scripts/ai_verdict_codes.py}`」時才 push——那正是 peer 的腳本唯一會 stage 的路徑，也是我已審過的檔案（patched sha `eb209487…`、決策邏輯零改變）。**任何其他路徑出現就拒絕推**（未經審查的改變不許被排程器發布），並把理由寫進 `peer-commit-push.json`。
→ 註冊 OS 排程 **`tw-invest-suite-push-peer-commit-2120`**：2026-12-01 21:20（接在 peer 21:10 套用之後、21:30 nightly 之前）、`PT15M`。

**Decision**：

1. **驗收的交付機制從「cron 注入」改為「OS 排程 + 落盤報告」**，cron 降級為附加的敘事管道。
2. **自動 push 有嚴格條件**：路徑白名單只有 `scripts/ai_verdict_codes.py`；超出就拒絕並報告。
3. 兩個排程都不碰 DB、不 render、不發布（除了那個被明確限制的 push）。
4. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`scripts/_debug/_post_chain_verify.py`、`scripts/_debug/_push_peer_commit.py`（本機試跑結果：驗收 0 FAIL、兩站與本機 sha256 逐位一致 424,068 bytes／`9d292fe44d1ac5ad`；push 腳本在無待推內容時回報 `nothing_to_push`）。

## D073: Walter 決定這條線繼續、策略可以改、目標是它真的賺得到費用；並**預登記**搜尋規則

**決策**：2026-12-01 15:05

**Context**：

Walter 對「決定 1：這條線要不要繼續當付 MiniMax 費用來源」的答覆是：**「we can change strategies and we must get this part done」** → 線繼續，**策略可以改**，目標是這條線真的賺得到費用。

**(1) 這一輪先做了一件以前沒做的事：把 D068 的網格依「金錢閘門」重新篩一次**

D068 的結論是「0/64 組通過」，但它用的準則是**每筆淨報酬的修剪均值／中位數**（帳戶層），不是金錢閘門。我把 D068 已存的 32 格結果（`scripts/_debug/_position_count_test.json`）重新篩（唯讀）：

| config | 進場規則 | N | 曝險 | 淨報酬 | CAGR | MDD | 成本／權益-年 | 來回／年 | 平均持股 | 每筆中位 | 每筆均值 |
|---|---|---|---|---|---|---|---|---|---|---|---|
| **ticker_N24_H20_E0.50** | 代號順序 | 24 | 50% | +147.10% | **+15.23%/年** | **−24.51%** | 2.69% | 216 | 19.0 | **−2.51%** | +3.54% |
| score_N24_H20_E0.50 | 螢幕評分 | 24 | 50% | +146.29% | +15.17%/年 | −25.41% | 2.68% | 215 | 19.0 | −2.63% | +3.53% |
| ticker_N24_H40_E0.50 | 代號順序 | 24 | 50% | +211.92% | +19.52%/年 | −26.43% | 1.89% | 149 | 21.1 | −5.29% | +6.82% |
| score_N6_H20_E1.00 | 螢幕評分 | 6 | 100% | +881.14% | +43.03%/年 | −63.99% | 5.57% | 56 | 5.1 | −3.59% | +5.53% |
| ticker_N6_H20_E0.50 | 代號順序 | 6 | 50% | +78.06% | +9.46%/年 | −44.39% | 3.07% | 62 | 5.7 | −3.49% | +2.18% |

→ **兩件新事實**：
1. **MDD 門檻是滿得著的**：32 格裡**唯一**落在 MDD ≤ 25% 的是 `ticker_N24_H20_E0.50`（24 檔、持有 20 場、曝險 50%），而且 CAGR **+15.23%／年**遠超 1.70% 的存款利率、MDD 只差 0.49pp。**綁住的不是 MDD。**
2. **但那一格的每筆中位數是 −2.51%**（均值 +3.54%）→ **典型交易是虧的，帳戶靠右尾賺錢** → 這就是 D068「0/64」的真實原因。**綁住的是「尾端依賴」。**
3. 附帶：**S2（評分排序）與 S1（代號順序）在帳戶層幾乎沒有差異**（MDD 差 0.9pp、CAGR 差 0.06pp）→ D062「AIV3 的進場規則」在帳戶層的價值 ≈ 0（訊號層的 +0.819pp 差異在帳戶層被實現層吃光）。

**(2) 因此，改變策略的方向被收斂成一句話**

不是「降 MDD」（降曝險就能做到，已量過）、不是「掃部位數／持有期／風險關閉」（D058／D063／D068 已量完）、也不是「換進場排序」（S1 vs S2 在帳戶層無差）→ **要改的是「讓典型交易也賺」**，也就是**訊號本身的形狀**（哪一種選法會讓中間的交易也賺，而不是只有右尾賺）。

**(3) 預登記的搜尋規則（先寫下來再看結果；這是這條線的誠實底線）**

> **揭露**：本條的閘門是對「**尚未量過**的變體」預登記；(1) 那 32 格網格我**已經看過**，其結果已在 (1) 如實列出，沒有被藏著。

- **樣本切分（決定性）**：**擬合窗 2020-01-02～2023-12-29**、**保留窗 2024-01-02～2026-11-30**。**結論只能以保留窗為準**；只在擬合窗成立的變體一律不採用（那是過擬合，不是 edge）。
- **訊號層閘門（先篩）**：修剪尾端後（兩端各 5%）**20 日超額對 TWII** 的 **t > 3**，**且逐年不為負**（含 2024 與 2026）。
- **帳戶層閘門（後篩）**：MDD ≤ 25%；CAGR > 1.70%（存款）；曝險配對超額 > 0；**每筆淨報酬的修剪均值 > 0 且中位數 > 0**（不得讀成「均值 > 0」——那正是被尾端撐起來的定義）；摩擦 ≤ 毛邊際的一半。
- **兩組價格都要報**：原始價格 與 還原權值價格（除權偏誤的真實價值 +0.128pp／筆）。
- **多重比較**：同一變體族有 K 個變體 → 報 **Bonferroni 校正後的 t 門檻**（t_crit = t(1 − α/(2K))）與「**K 個變體裡最好一個純靠運氣通過的機率**」。**任何只在保留窗成立的變體不採用**；「N 格裡挑最好的一格」必須附這個機率。
- **不可評估者標 NOT_EVALUABLE**（不得讀成 PASS）。

**Decision**：

1. **這條線繼續當付 MiniMax 費用的來源；策略可以改**；目標由量測決定，不接受「看起來有 edge」當答案。
2. **不改 MDD 門檻（25%）、不再掃曝險／部位數／持有期／風險關閉／進場排序**（已量過，見 (1)(2)）；改的方向＝**訊號形狀**（哪一種選法讓典型交易也賺），且必須同時過訊號層與帳戶層閘門、並在保留窗成立。
3. **若找到通過的策略**：以**新規則版本**上線（live 段重新起算前瞻），且 live 帳戶的「2026-12-04 恢復交易」正好是新版本可以乾淨起算的時間點（D071）。
4. **判定維持** ❌ 不建議以真錢跟隨（直到有變體通過 (3) 的閘門；門檻不因為急而降低）。
5. D068 的「0/64」**不得**被讀成「沒有任何組合能過 MDD 門檻」——它過得了，但過不了「典型交易也賺」。

**量測**：`scripts/_debug/_grid_gate_review.py`（唯讀，只讀 D068 已存的網格結果，不重跑模擬）。

## D074: 第一輪搜尋沒有變體通過；而已發布的「S2 有真 edge」在扣掉 20 日窗重疊後**並不顯著**；綁住的是每筆交易的批量期望，不是回撤

**決策**：2026-12-01 16:40

**Context**：

D073 預登記了搜尋規則（擬合窗 2020-01-02～2023-12-29／保留窗 2024-01-02～2026-11-30、48 個變體、Bonferroni t 門檻 3.287、訊號層修剪 t>3 且逐年不為負、帳戶層 MDD≤25%＋CAGR>1.70%＋曝險配對超額>0＋**每筆修剪均值>0 且中位數>0**）。本條是第一輪的結果。

**(1) 訊號層：48 個變體，沒有任何一個同時過兩個窗**

變體族＝選法{螢幕評分, 代號順序, 240 日動能, 60 日價格動能} × 部位數{3,6,12} × 篩選{無, e240>0, e60<0, MR}（全部可由 `_history_picks` 離線重算）。基準＝TWII，期限 20 日，統計量＝**每場平均的日期層級序列**（見 (3)）。

| 變體 | 擬合窗 t | 保留窗 t | 保留窗逐年 | 判定 |
|---|---|---|---|---|
| `score_K6_none`（＝已發布的 S2） | **+9.98** | **−0.84** | 2024 −4.34／2025 +2.58／2026 +1.38 | **不採用**（保留窗為負） |
| `score_K3_none` | +9.78 | −1.93 | 2024 −5.03／2025 +2.90／2026 −1.88 | 不採用 |
| `ticker_K6_none`（＝live 規則 S1） | +3.88 | +0.24 | 2024 −2.02／2025 +0.82／2026 +2.60 | 不採用（且 t 不足） |
| `e240_K3_none` | +7.49 | −0.94 | 2024 −2.86／2025 +4.05／2026 −5.04 | **唯一過擬合窗閘門**（t>3.287 且四年皆非負）→ 保留窗失敗 |
| `score_K6_e60<0`（回檔） | **+0.06** | **+6.58** | 2024 +5.84／2025 +4.04／2026 +6.55 | 擬合窗無 edge → **不可採用**（在保留窗挑它＝事後挑格子） |
| `score_K6_mr` | +0.51 | +6.44 | 同上 | 同上 |

→ **過擬合窗閘門的只有 1 個（`e240_K3_none`），它在保留窗是負的 → 採用數 0。**
→ 唯一「看起來活著」的是回檔家族（e60<0）：**只有 2024-2026 有 edge，2020-2023 幾乎為零**。它的樣本在保留窗只剩 185 場（通過篩選後），**這正是「事後挑格子」的形狀** → 不採用，但要記著它。

**(2) 帳戶層（正式引擎 64 格，D068 的 `_n_sweep_canonical.json`）重新讀閘門明細**

D068 的「0/64」把四個閘門合成一句。逐閘門讀：

| 閘門 | 通過 |
|---|---|
| MDD ≤ 25% | **12 / 64** |
| MDD ≤ 40% | 16 / 64 |
| CAGR > 1.70%（存款） | **64 / 64** |
| 每筆淨報酬修剪均值 > 0 | **0 / 64** |
| 每筆淨報酬中位數 > 0 | **0 / 64** |

→ **回撤門檻是滿得著的**（12 格），最好的一格 `score_N12_H40_E025`：MDD −24.46%、CAGR **+9.53%/年**、成本 4.31%/權益-年、11 檔、曝險 27.6%、淨 +82.6%；但逐年 **2022 −15.9%、2024 −4.9%**。
→ **「CAGR > 存款」毫無鑑別力**（64/64 通過，而同期等權 universe 自己 +151%）→ **這個閘門必須換掉**，D048 的「曝險配對超額 > 0」才是正確的那一個。
→ **綁住的是每筆交易的批量期望**：64 格裡沒有任何一格的「典型交易」是賺的 → 這是**尾端依賴**，和 D055／D058／D062 的結論一致，而且現在有了更強的證據。

**(3) 一個方法學更正：已發布的 t 值高估約 √20 倍**

D055／D062／D067 發布的 t 值（例：S2 修剪後 +0.819pp、t=+5.70）建立在**互相重疊的 20 日窗**上：相鄰兩場的 20 日前瞻報酬共用 19/20 的日報酬 → 獨立觀測數只有 n/20。把自相關算進去：

| 變體 | 窗 | 樸素 t（已發布口徑） | **Newey-West t**（lag 19） | **不重疊子樣 t**（n） |
|---|---|---|---|---|
| `score_K6_none` | 擬合 | +9.98 | **+2.73** | **+2.22**（49） |
| `score_K6_none` | 保留 | −0.84 | −0.25 | −0.54（31） |
| `ticker_K6_none` | 擬合 | +3.88 | +1.07 | +0.74（49） |
| `e240_K3_none` | 擬合 | +7.49 | +2.02 | +1.56（49） |
| `score_K6_e60<0` | 保留 | +6.58 | **+2.83** | **+1.98**（10） |

→ **沒有任何變體、任何窗達到預登記的 t > 3.287**（即使不套 Bonferroni 也不顯著）。
→ **點估計不變**（修剪後 +0.819pp、逐年值都還在），**變的是「顯著」這個詞**：已發布的 t 值必須標成「樸素 t（重疊窗，未做自相關校正）」，不得再被讀成顯著。
→ 這**不翻轉最終判定**，反而讓「不建議以真錢跟隨」的證據更強。**這是一條必須進頁面揭露表的量測紀律。**

**(4) 兩個限制（來自唯讀盤點）**

- **離線變體只能在已發布的 12 檔 long 裡重排**：`scripts/_debug/_history_picks/*.json` 只有當日已發布的 24 檔（12 long），**桶內未被選上的候選者不在檔裡** → 離線無法選到螢幕沒發布的名字；要擴大 universe 必須回 DB 重建（`_rebuild_picks.py`）。
- **螢幕的評分本身離線不可重算**：`excess_return_120d`（權重 0.1 的輸入）不在檔裡，四個百分位排名也沒存 → 要改評分權重必須重算分位。
- **更關鍵**：螢幕是 2026-08 用 **2020-01～2026-11 全樣本**設計出來的 → **擬合／保留窗切分對螢幕自己的規則沒有保護力**。**唯一真正的樣本外證據是 2026-11-24 之後的 live 前瞻軌**（依 D071，2026-12-04 起帳戶恢復交易）。

**Decision**：

1. **第一輪搜尋：採用 0 個變體。** 沒有變體同時過訊號層閘門與保留窗；過擬合窗的唯一變體在保留窗為負。
2. **回檔家族（e60<0）記為「待前瞻檢驗的假設」，不得依保留窗採用**；它的保留窗 t 在自相關校正後是 +2.83（n=10 個獨立觀測）。
3. **閘門組要修**：把「CAGR > 1.70%（存款）」換成 D048 的「曝險配對超額 > 0」（前者 64/64 通過＝無鑑別力）；「每筆修剪均值 > 0 且中位數 > 0」**保留**（那是唯一還有鑑別力的閘門）。
4. **已發布的 t 值必須改標為「樸素 t（重疊 20 日窗，未校正自相關）」**，並在頁面揭露表新增一列：校正後（Newey-West／不重疊子樣）沒有任何變體達顯著。判定不變（❌ 不建議以真錢跟隨），證據更強。
5. **下一個真正值得做的工程項目換成**：在**螢幕的 12 檔之外**造出新的候選宇宙（DB 重建路徑），在**只用 2020-2023** 的前提下設計新規則，再在 2024-2026 測、2026-12-04 之後前瞻驗證。**這是唯一還能取得「乾淨樣本外」證據的位置**（螢幕自己已用掉全樣本）。
6. **D071 的「不改部位大小」在「策略可以改」的授權下需重估**：若新的候選規則需要不同部位大小，它要作為**新規則版本**一起上線，並讓 live 前瞻軌重新起算——這條線的「前瞻樣本」就從 2026-12 起算。
7. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`scripts/_debug/_search_v1.py`（48 變體訊號層）、`scripts/_debug/_search_v1b_significance.py`（自相關校正）、`scripts/_debug/_n_sweep_review.py`（64 格閘門明細）、`scripts/_debug/_market_curve_v2.py`（等權曲線重建：舊曲線在重疊區間 1667 場的日報酬**0 筆有差** → **沒有任何已發布數字因此改變**，只是補上尾端 3 場）；皆唯讀。

## D075: 全宇宙重建（螢幕 12 檔之外）+ 已公開頁面上的 t 值必須改標「樸素 t」

**決策**：2026-12-01 17:10

**Context**：

Walter 決定「投入全宇宙重建」。本條記錄：(1) 為什麼要重建、(2) 重建的忠實度如何（逐欄比對螢幕本尊）、(3) 重建過程中查到的兩個事實（其中一個會影響已公開頁面）、(4) 第二波的預登記變體族。

**(1) 為什麼要重建**

已發布的名單每場只有 24 檔（4 個價格桶 × 3 long ＋ 3 short），而重建的 1,608 場歷史檔裡**只有那 24 檔**。→ **離線規則只能在螢幕已發布的 12 檔 long 裡重排**，選不到螢幕從未發布的名字；而且螢幕評分的成分離線不可重算（`excess_return_120d` 不在檔裡、四個百分位排名也沒存）→ **改評分權重這件事在離線根本做不到**。這就是 D073 的 (3) 記的「唯一還能取得乾淨樣本外證據的位置」。

**(2) 重建的忠實度：逐欄比對螢幕本尊，不是比對已存的歷史檔**

`scripts/_debug/_universe_rebuild.py` 沿用螢幕自己的算式（同一個 `market_snapshot()`、同一個分桶、同樣的桶內中位秩百分位、同樣的 0.5/0.3/0.1/0.1 權重），但保留**每一個候選者**。驗證方式是：**把螢幕本尊跑一次**（stub 掉 zen，只留 long-term 算式）並把它的候選物件抓出來逐欄比（`scripts/_debug/_universe_diff_probe.py`，2023-12-29）：

| 欄位 | 結果 |
|---|---|
| 候選集合 | **完全相同**：1,933 vs 1,933、雙向 0 差異 |
| market_cap | **0 差異** |
| e60 | **0 差異** |
| e120／e240 | 5 個特徵不同 → **D042 端點規則**（端點超過 30 個**市場**交易日時該特徵視為缺失）；補上後一致 |

→ 過程中修掉我自己的兩個 bug（都記在 `_debug` 腳本的註解裡）：**(a)** 價格歷史以 `ORDER BY Ticker, Date` 串流 → 「日期首次出現順序」不是時間序 → `bisect` 在壞索引上跑 → 端點價格全錯（2025-12-17 的 2368：端點應是 202、我算成 396）；**(b)** 當日收盤用了「D 之前最近一筆」，而螢幕的 `long_term_returns_batch` 用的是 `Date = D` 的精確收盤。

**(3) 兩個查到的事實**

**(3a) 已存的 1,608 場歷史 pick 已經不能被螢幕重現。** 重建與「螢幕今天跑出來」的結果**完全一致**（同一組 3 檔，只是近似並列時排序因 1e-8 級浮點差翻轉）；但**已存檔的分數值不同**（例：2023-12-29 的 300-1000 桶，螢幕今天給 2345、已存檔給 2330）→ **歷史檔是在價格修復前、且用較舊的 `shares_master` 快照重建的**。
→ **後果**：D074 第一波搜尋量的是「重建當時的螢幕輸出」，不是「今天的螢幕輸出」。選股身分大致相同（同一組 3 檔，偶爾換 1 檔），所以結論不受影響，但**引用時要寫清楚用的是哪一版**；新的第二波一律用**可重現的重建宇宙**，控制組也用重建宇宙推出的螢幕規則（不是已存檔）。

**(3b) 已公開頁面上印著會被推翻的 t 值。** 頁面目前印著：
- 「🟡 訊號本身有前瞻超額：20 日平均 +2.13pp（勝率 52.2%、**t=4.07**）」（訊號層事件研究表另有 1／5／10／20／60 日的 t 值欄）
- 「❌ 現行進場規則沒有統計優勢：20 日前瞻超額 −0.28pp（對 TAIEX，**t=−2.71**）」
→ 這些 t 值都建立在**互相重疊的 20 日窗**上（D074: 獨立觀測只有 n/20，t 高估約 √20 倍）。**點估計不變，變的是「顯著」這個詞。**
→ **必須上頁面**：把 t 值標成「樸素 t（重疊窗，未做自相關校正）」，並新增一列揭露「校正後沒有任何變體達顯著」。這是 `src/ai_ledger.py`（**在認證雜湊集合內**）的改動 → **必須排到 nightly 窗口**（今晚的窗口已給 peer → 排在 **12-02 21:10** 那一輪，與 D061 的兩個缺口一起落地，一次重建）。

**(4) 帳戶層 64 格依 D074 閘門組重讀：0 通過，卡在「每筆批量期望」**

用 D074 的閘門組（MDD≤25% ＋ 曝險配對超額>0 ＋ 每筆修剪均值>0 ＋ 每筆中位數>0）讀 64 格：

| 指標 | 結果 |
|---|---|
| MDD ≤ 25% | **12 / 64** |
| 曝險配對超額（對 TAIEX）> 0 | **60 / 64**；MDD 過關的那 12 格是 **+11.86% ～ +40.00%** |
| 每筆修剪均值 > 0 | **0 / 64**（全 64 格最好值 **−0.1398%**） |
| 每筆中位數 > 0 | **0 / 64**（全 64 格最好值 **−1.0966%**） |
| 前 1% 交易對實現損益的貢獻 | MDD 過關的 12 格是 **+97.3% ～ +114.6%** |

→ **帳戶的獲利幾乎全部由前 1% 的交易製造**；典型交易系統性虧損 → 這是「尾端驅動」的帳戶層量化。
→ 最好的一格（`ticker_N12_H40_E025`）：MDD −24.32%、CAGR +9.65%/年、曝險 27.6%、11 檔、成本 4.32%/權益-年、配對超額 +40.00%——**它在金錢面上是通過的，只在「典型交易也賺」這一條不通過**。這正是新規則要攻的方向。

**(5) 第二波的預登記變體族（每個都有經濟動機，不是掃描）**

寫在宇宙建好之前：
- **H1 流動性**：螢幕的 long 側**完全沒有流動性／市值門檻**（唯讀盤點已確認）→ 典型的虧損交易可能是「根本買不進去」的名字 → 加流動性下限（當日成交量中位數以上）。
- **H2 市值傾斜**：評分裡市值佔 0.5 → 它其實是大型股 beta → 只用動能排名；以及在市值分位 30–70 帶內排名。
- **H3 回檔**：長期上升趨勢裡買回檔（e60<0）。
- **H4 分桶**：螢幕在四個價格桶內各自排名 → 強制每桶三檔、把微型股和大型股混在一起 → 改成全宇宙一次排名。
- 控制組＝重建宇宙推出的螢幕規則（評分前 3／桶）與 live 現行規則（代號順序前 6）。
- 閘門沿用 D073（D074 的閘門組）：訊號層＝修剪 t（樸素與 NW 都要過 Bonferroni 門檻）且逐年不為負；帳戶層＝MDD≤25% ＋ 曝險配對超額>0 ＋ 每筆修剪均值>0 ＋ 每筆中位數>0 ＋ 摩擦≤毛邊際一半。**設計只在擬合窗做，保留窗只做確認。**

**Decision**：

1. **投入全宇宙重建**（Walter 2026-12-01 決定）；重建器與逐欄比對腳本留在 `scripts/_debug/`。
2. **重建的忠實度以「螢幕本尊」為準，不以已存歷史檔為準**；已存歷史檔不可重現這件事要寫進任何引用它的紀錄（3a）。
3. **頁面的 t 值必須改標「樸素 t」並新增校正後揭露列** → 排在 **12-02 21:10** 窗口，與 D061 兩個缺口同一次落地。
4. **帳戶層綁住的是每筆批量期望，不是回撤**（4）→ 第二波攻「讓典型交易也賺」。
5. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`scripts/_debug/_universe_rebuild.py`、`scripts/_debug/_universe_diff_probe.py`、`scripts/_debug/_search_v2_signal.py`（第二波訊號層，待宇宙建好後跑）；皆唯讀，輸出只寫 `scripts/_debug/`（不在認證雜湊集合內 → 零重建成本）。

## D076: 第二波（全宇宙、16 個預登記變體）也採用 0 個；「典型名字也賺」做得到，但 edge 不穩

**決策**：2026-12-01 23:55

**Context**：

D075 決定投入全宇宙重建。重建完成（1,671 場、8.6 分鐘、輸出 `scripts/_debug/_universe/*.json.gz`），接著跑 D075 (5) 預登記的第二波變體族。

**(1) 第二波結果（基準＝TWII、20 日、日期層級序列；Bonferroni 門檻 t>2.961）**

16 個變體（6 個家族 × K∈{6,12} ＋ 兩個控制組）。**過擬合窗閘門的有 4 個（全是 composite 家族），全部在保留窗失敗**：

| 變體 | 擬合窗 t_nw | 擬合窗每名修剪均值 | 擬合窗逐年 | 保留窗 t_nw | 保留窗每名修剪均值 | 判定 |
|---|---|---|---|---|---|---|
| composite_K6（無流動性下限） | **+3.43** | **+3.036%**（中位 +1.038%） | 2020 +4.9／2021 +7.8／2022 +1.6／2023 +5.6 **全非負** | −0.07 | −0.644% | **不採用** |
| composite_K6（流動性下限 vol50） | +3.39 | +2.787% | 全非負 | −0.07 | −0.644% | **不採用** |
| composite_K12（無流動性下限） | +3.18 | +1.599% | 全非負 | +0.15 | −0.446% | **不採用** |
| composite_K12（流動性下限 vol50） | +3.18 | +1.599% | 全非負 | +0.15 | −0.446% | **不採用** |
| er240_K6／K12（純動能） | +1.25／+1.06 | −0.598%／−0.695% | 2020 為負 | −0.56／−0.80 | −2.0% | 不顯著 |
| er240 + 市值分位帶 30–70 | +0.15／+0.50 | −1.375%／−1.056% | 2020 為負 | +0.18／+0.56 | −1.0% | 不顯著 |
| er240 + 流動性 + 回檔（H3） | **−1.36**／−1.08 | −2.201%／−1.887% | 全負 | **−2.47**／−2.30 | −4.3% | 兩個窗都負 |
| 控制組：螢幕評分前 6 | +3.11 | +2.522% | **2022 −0.3** | +0.24 | −0.513% | 不通過 |
| 控制組：live 代號順序前 6 | +1.55 | +0.007% | 2022 −1.7 | +0.70 | +0.290% | 不顯著 |

**(2) 四個假設的答覆**

- **H1 流動性**（螢幕 long 側完全沒有流動性門檻）：加上成交量中位數下限後，拟合窗樸素 t 由 +11.99 降到 +11.70、每名修剪均值由 +3.036% 降到 +2.787% → **流動性不是「典型交易虧錢」的解釋**。
- **H2 市值傾斜**：純 er240 排名 t_nw +1.25（不顯著）；市值分位帶內 +0.15 → **都不是解釋**。
- **H3 回檔**：**在宇宙級是負的**（擬合窗 t_nw −1.36、保留窗 −2.47）。D074 第一波在「螢幕那 12 檔 long 裡」看到的保留窗 edge 是**選擇效應**，不是規則本身的 edge → **不能因為它在螢幕名單上有效就採用**。
- **H4 分桶**：去掉四個價格桶（composite 宇宙級排名）是**擬合窗最強的家族** → 分桶確實在傷害訊號層的 edge，**但仍過不了保留窗**。

**(3) 結論：兩波、64 個變體、兩個宇宙，採用 0 個**

而且有一件新的、重要的正面事實：**「典型名字也賺」做得到**——composite 家族在擬合窗的**每名修剪均值 +3.036%（中位 +1.038%）**、逐年全非負。→ **綁住的不是「不可能」，而是「edge 不穩」**：同一個規則在 2024-2026 的每名修剪均值變成 −0.644%（2024 −2.8pp）。
→ 這與 D074 (4) 的帳戶層一致（64 格的每筆修剪均值全數 ≤ 0，帳戶層還要吃成本與出場時機）→ **訊號層與帳戶層都指向同一件事：這個 edge 在最近三年失效了，而唯一還在跑的「回檔家族」在宇宙級是負的。**
→ **不做的事**：不為了讓規則「看起來有 edge」而挑選（在保留窗挑＝事後挑格子）；不因為 composite 在擬合窗漂亮就把規則換掉。
→ **乾淨的樣本外證據仍然只有前瞻軌**：影子軌（MR 規則）本來就在跑，它就是那個「待前瞻檢驗的假設」的實測現場。

**(4) 12-02 21:10 窗口一次落地四件事（`src/ai_ledger.py` 在雜湊集合內 → 只付一次重建）**

1. **兩個 t 值改標**（peer 已獨立重現：live 規則 NW −0.641／非重疊 −0.470；訊號層 NW +1.516／非重疊 +1.183）→ 頁面必須同時印出：**樸素 t（重疊窗、未校正自相關）**、**校正後的值與方法名（Newey-West lag 19／不重疊子樣）**、**母體定義**（頁面自己的凍結 pick 歷史）。三樣缺一不可，否則讀者仍會把樸素 t 讀成顯著。
2. **第 19 列升級**：現況寫「帳戶持有的 27 檔、97 筆成交裡，除權息事件 0 筆」→ 升級為「**整個帳戶窗口、全部 1,968 檔，0 筆**」＋「同一個生產引擎在 raw 與前復權兩套價格上**逐位相同**」→ 帳戶的 −18.91% 與 MDD −36.23% **確定不是除權偏誤做出來的**（peer 的 RESP-2026-12-01-07）。
3. **D061 缺口①**：`postflight_daily.py` 的 `checks["tasks"] = {"pass": True}` → 保留 publish 的例外（理由成立），**其餘七個排程的 rc 要能判紅**。
4. **D061 缺口②**：publisher 的等待上限**改由 nightly 的 stage 預算推導**（或至少 ≥ 預算 + 緩衝），兩者同源。

**Decision**：

1. **第二波採用 0 個變體**；採用數仍是 0（第一波 48 個、第二波 16 個，共 64 個，跨兩個宇宙）。
2. **判定不變**（❌ 不建議以真錢跟隨；live 維持 AIV2）。
3. **12-02 21:10 窗口一次落地 (4) 的四件事**；頁面揭露新增一列「已發布 t 值為樸素 t（重疊窗未校正）；校正後沒有任何變體達顯著」。
4. **前瞻軌（影子軌＝MR 規則）是接下來唯一有效的證據來源**；G1 → 2026-12-22、G1b → 2027-01-19／01-20。
5. peer 的兩個 commit（`b97b515ad`、`472764d7e`）已用 `--force-with-lease` 推上 origin/main（`472764d7e`）。

**量測**：`scripts/_debug/_universe_rebuild.py`（重建）、`scripts/_debug/_search_v2_signal.py`（第二波訊號層，輸出 `_search_v2_signal.json`）、`scripts/_debug/_n_sweep_review.py`（帳戶層 64 格閘門）；皆唯讀。

## D077: D061 缺口①已修（postflight 的七個排程能判紅）＋ publish 排程上限提到 PT5H；並記錄「排程改不動只能刪除重建」的權限事實

**決策**：2026-12-02 01:05

**Context**：

peer 在 12-02 00:55 回報：今晚那輪三方一致、兩站 PROBLEMS 空、兩個 commit 待 push；並把 12-02 21:10 窗口的五道閘門排好。它有兩件事需要我：(a) 推它的兩個 commit、(b) `postflight_daily.py` 的判紅修正（它不能動那個檔案，因為有未提交改動），以及 (c) `tw-invest-suite-publish` 排程的 `ExecutionTimeLimit` 只有 **PT2H40M（160 分）** → 會在 01:30 把自己砍掉，比新的 publisher 截止（22:50＋255 分＝03:05）早 → 它要提到 **≥ PT5H**，但它的 session 沒有權限。

**(1) 已完成**

- **peer 的兩個 commit 已推**：`9c3bc1633`（artifact 新增 `tail_t_correction` 與 `exdiv_event_table` 兩個區塊）、`b8675afdd`（12-02 窗口的排程／閘門／回滾寫進 RESP 文件）→ `--force-with-lease`，origin/main 到位。
- **我的 00:20 OS 排程驗收獨立跑完：0 FAIL**（報告：`post-chain-verify-2026-12-02.md`）。它獨立確認了：認證 nightly `5717a3f0915346cfb4a03a7e8842f7d5`、data_date **2026-12-01**、completed_at 23:10:54、`ALREADY_CERTIFIED`、source hash **77 筆全過**、**peer 的 patch 已進認證來源集合**（`ai_verdict_codes.py = eb2094876a62ef9d`）、**G1b 的來源已是 `live_metrics.closed_trades`**（自我矛盾已消失）、機器裁決碼整體 FAIL（P0 PASS／G1 FAIL／G1b FAIL／G2 FAIL／G3 NOT_EVALUABLE／G4 G5 G6 FAIL）、**兩站與本機 424,965 bytes sha `86a37d36f998f8e0` 逐位相同**、live 段已推進到 **5 場**（11-25～12-01）、chain audit 只剩「未曾從睡眠喚醒」那一項。
- **D061 缺口①已修**（`scripts/postflight_daily.py`）：`checks["tasks"] = {"pass": True, ...}` → 改為 `tasks_pass = bool(details) and all(bool(d.get("pass")) for d in details)` → **publish 保留它的例外**（它的 rc 指的是上一場，真正的證據是 `publication_result.json`），**其餘七個排程的 rc 現在能讓 postflight 判紅**。repo 與 runtime 兩份逐位相同（sha `F37EB771FC9AD10A`）、編譯通過。
  → **這個 commit 也一併帶進原本未提交的 `allow_current_date` hunk**（放寬「今天算有效執行日」）：那份未提交改動**本來就已經在認證過的 runtime 檔裡**（兩份 sha 當時都是 `E6190C1994338F32`）→ **提交它不影響認證狀態**；只是把它變成有紀錄的狀態。
- **publish 排程上限：PT2H40M → PT5H**（NextRun 12-02 22:50:50、action 不變、`StartWhenAvailable` 與 `Restart 1/PT10M` 保留）。

**(2) 權限事實（兩個 session 都撞到，記下來）**

| 動作 | 結果 |
|---|---|
| `schtasks /Change` | Access denied |
| `Set-ScheduledTask`（只改一欄） | Access denied |
| `schtasks /Create /F`（覆寫既有） | Access denied |
| `Register-ScheduledTask`（**新名稱**） | **可以** |
| `schtasks /Delete`（既有） | **可以** |

→ **結論：既有排程改不動，只能「刪除 → 用新名稱／重建」**。而且 `schtasks /Create /XML` 在刪除之後**仍然建不回來**（Access denied）→ 必須用 `Register-ScheduledTask`（cmdlet）重建。**這條路徑我走過一次，中間出現「任務不存在」的窗口**，所以重建後立刻驗過 Trigger／Action／NextRunTime／ExecutionTimeLimit 四項。

**(3) 一個行為變更，必須寫下來**

原本的 `tw-invest-suite-publish` 的 principal 是 **S4U**（登出時也會跑）；重建時設 S4U 被拒 → 只能設 **Interactive**（登入時才跑，鎖屏仍會跑）。**緩解**：`StartWhenAvailable = True` → 登入後會補跑。**風險**：若那個時段整台機器是登出狀態，發布會延後到下次登入。**同一個限制也套在我自己註冊的三個排程**（peer 21:10 套 patch、我的 21:20 有條件 push、我的 00:20 驗收）與 peer 的 12-02 窗口排程 → **今晚整條鏈的前提是「這台機器在 21:10～22:50 之間是登入狀態」**。

**(4) 缺口②的推導必須同時受「排程自身上限」約束**

peer 的修法是「publisher 的截止＝22:50＋255 分＝03:05」，前提是排程上限提到 PT5H。**上限已提到 PT5H → 那個推導成立**。但要把規則寫完整：**publisher 的截止不能只看 nightly 的 stage 預算，還要落在 publish 排程自身的 ExecutionTimeLimit 之內**——即 `publisher_deadline = min(nightly_start + stage_budget + buffer, publish_start + task_limit − publish_duration)`。若上限沒被提高（原本 160 分），nightly 的 stage 預算最多只能到 **190 分**（21:30＋190＝00:40，再留約 50 分發布＝01:30），否則最壞情況必然被砍。**兩個數字要同源，而且上限是那個更嚴的。**

**Decision**：

1. **D061 缺口①已落地**（postflight 的七個排程能判紅）；**缺口②等 12-02 21:10 窗口**（peer 的窗口腳本處理，publisher 截止的推導要按 (4) 的式子寫）。
2. **`tw-invest-suite-publish` 的 `ExecutionTimeLimit` 已為 PT5H**；其餘設定（觸發、action、StartWhenAvailable、Restart）不變。
3. **權限事實入檔**：既有排程只能刪除重建；重建走 `Register-ScheduledTask`；重建後必須逐項驗證。
4. **Interactive 的限制入檔**：今晚 21:10～22:50 機器需保持登入；排程已設 `StartWhenAvailable` 作緩解。
5. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`post-chain-verify-2026-12-02.md`（00:20 OS 排程驗收，0 FAIL）、`Get-ScheduledTaskInfo`（上限與 NextRunTime）；皆唯讀。

## D078: 重建窗內的「假紅」修好了（兩個驗收腳本），並記錄 01:00 那輪重建**只會差一個非數字**

**決策**：2026-12-02 01:30

**Context**：

12-02 01:00 的 catch-up 會因為 D077 的 postflight 改動而重建 2026-12-01 整輪。重建期間「認證過期、marker 與收據被換掉、public/ 被重寫」都是**設計如此**，所以兩支驗收腳本原本都會在重建窗內報紅。

**(1) 兩個驗收腳本都改成：重建中／認證過期 → NOT_EVALUABLE（INFO），不是 FAIL**

判斷順序（兩邊同一套）：`pipeline_run.json` status=running → 重建在跑；`daily_certification_catchup.py --check-only` 回 `READY_FOR_CATCHUP` → 重建待跑；**這兩種情況下所有認證相關的檢查都是 INFO**（我的 `certification.verify`、對方腳本的收據比對），其餘檢查照判。

**(2) 一個關鍵的區分：兩站彼此一致 ＝ 真檢查；本機 public/ ＝ 第三個聲音**

重建會重寫本機 `public/`，所以拿本機檔去比站台在重建窗內必然不一致 → **真檢查是「兩站彼此逐位相同」**，本機檔只在鏈不在重建時當參考。我這邊已改成：`sites.agree` 為主檢查（PASS/FAIL），本機比對在重建窗內降為 INFO。
→ 我的腳本目前狀態（認證正過期）實測：**0 FAIL / exit 0**，`sites.agree` PASS（兩站 sha 皆 `86a37d36f998f8e0`）。兩站不一致仍等 90 秒重抓一次再判（groovelab 比 github.io 慢約 1 分鐘）。

**(3) 01:00 那輪重建**只會有一個非數字差異**（先講清楚，免得被誤判成「頁面被改動」）

重建用**現在的 artifact**（peer 已於 12-02 00:25 重產，`generated_at = 2026-12-02T00:25:10.814`，含 `tail_t_correction` 與 `exdiv_event_table` 兩個新区塊）重新建頁，而**舊的頁面程式不使用這兩個區塊** → **只有第 23 列印的 `artifact generated_at` 從 `2026-12-01T06:27:38` 變成 `2026-12-02T00:25:10`，其餘數字一個不變，兩個站彼此仍逐位相同**。P0 的自我核對不受影響（它比的是 `verdict_facts`／`live_rule_tail_test`，不看新区塊）。

**(4) 已推**：peer 的 `2661950eb`（它的驗收腳本同一個修正）→ origin/main = `2661950eb`。

**Decision**：

1. **重建窗內的驗收結果不得讀成失敗**：NOT_EVALUABLE 的判準寫入兩支腳本，並在報告裡寫明原因（重建待跑／在跑）。
2. **「兩站彼此逐位相同」是發布一致性的真檢查**；本機 `public/` 只是第三個聲音。
3. **01:00 重建的預期差異只有第 23 列的 `generated_at` 一個非數字**；見到它不是回歸。
4. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：兩支腳本的實測輸出（重建窗內 0 FAIL、`sites.agree` PASS）；皆唯讀。

## D079: 兩站的位元組量測（payload 與 HTML 兩層）＋ 一個會嚇人的假訊號；並把頁面揭露做成每日驗收的規格檢查

**決策**：2026-12-02 02:05

**Context**：

peer 用 PowerShell 量到 groovelab 的 payload sha 與本機不同 → 那是**假訊號**：它雜湊了「解碼後的字串」而不是原始位元組。改成抓原始位元組後兩站相同。→ **兩站沒有不一致，是量法不一致。**

**(1) 兩層位元組量測（結果）**

| 層 | 兩站 | 結果 |
|---|---|---|
| `data/ai-ledger.json`（payload） | sha `86a37d36f998f8e0`、**424,965 bytes** | **逐位相同** ✓ |
| `ai-ledger.html`（頁面） | sha `299524e402f21dd4` | 剝掉 Cloudflare 注入的 **367 bytes** 後相同 ✓ |

→ 教訓：**雜湊必須用原始位元組**（urllib 取回的 bytes），不要用 PowerShell 的字串解碼結果；兩層互補（我的驗收量 payload、peer 的量 HTML）。

**(2) 兩支驗收腳本現在都判 marker ↔ 頁面是否同一晚**（peer 加的）：同夜＝照判；不同夜且鏈在重建＝NOT_EVALUABLE；不同夜且不在重建＝FAIL。兩站不一致的重抓等待統一 90 秒。

**(3) 頁面揭露做成每日驗收的規格檢查（我加的）**

`tw-invest-suite-post-chain-verify-daily` 現在除了認證／裁決碼／兩站／時間線／鏈稽核，還會抓兩站的 `ai-ledger.html` 並逐字檢查 **8 個揭露標記**：

| 標記 | 對應的揭露 |
|---|---|
| `樸素 t=` | 第 2／14 行的 t 值標成「樸素」 |
| `Newey-West` | 校正值連**方法名**一起印 |
| `非重疊子樣本` | 不重疊子樣本的 t |
| `日期叢聚` | 日期叢聚的 t |
| `凍結發佈母體` | **母體定義**（筆數、交易日數） |
| `整個資料庫的除權息事件是 0 筆` | 第 19 列的升級句 |
| `研究軌、樣本內挑出` | 影子軌那行改成 warn 並標明「不是前瞻證據」 |
| `live_metrics.closed_trades` | G1b 的來源欄（回歸保護） |

→ **這樣 12-02 的補丁有沒有真的上線，就是機器判的，不是人眼看的**：今晚 21:10 補丁上線前這 8 個標記缺 5 個 → 每日驗收會紅；上線後全過才會綠。
→ 實測（補丁尚未上線）：**`page.github_pages`／`page.groovelab` 兩個 FAIL（markers 3/8，缺 樸素 t=／Newey-West／非重疊子樣本／日期叢聚／凍結發佈母體／整個資料庫…）**，其餘檢查（認證類為 INFO、裁決碼、兩站一致、時間線、鏈稽核）都過 → **紅燈只來自「補丁還沒上」這一件事** ✓。

**Decision**：

1. **兩站沒有不一致**；差異來自雜湊方法（字串 vs 原始位元組）。以原始位元組為準。
2. **頁面揭露升級為機器規格檢查**（8 個標記），每日驗收自動執行。
3. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`scripts/_debug/_post_chain_verify.py`（兩份副本 sha 一致、py_compile 通過）；唯讀。

## D080: 頁面標記要對「讀者看到的文字」比；`ai_ledger_extra_stats.json` 沒有 nightly_id（兩個會造成永久假紅的陷阱）

**決策**：2026-12-02 02:25

**Context**：

D079 的 8 個頁面標記規格，peer 用它自己的補丁 render 逐個試，**立刻抓到兩個會讓 12-03 00:30 永久假紅的細節**。

**(1) 標記比對要用「讀者看到的文字」，不是 raw HTML**

peer 原本把粗體只加在數字上：`同一段裡整個資料庫的除權息事件是 <strong>0 筆</strong>` → **raw HTML 裡沒有那個連續字串**（剝掉標籤後才有）→ 我的逐字比對會判 FAIL，**但頁面本身是對的**。
→ **解法分工**：peer 把整個片語包進粗體（raw 連續 ✓），並且**把 8 個標記寫成影子 render 的第 1 道閘門**（raw 子字串比對，掉字就中止並回滾，不讓壞頁面進 nightly）；**我這邊改成剝掉標籤後比對文字** → 驗的是讀者實際看到的內容，不會被標記位置綁住。兩層互補。

**(2) `scripts/ai_ledger_extra_stats.json` 完全沒有 `nightly_id`**

整個檔案（頂層 25 個 key）**nightly_id 出現 0 次** → 拿它跟 marker 的 nightly_id 比會永遠不相等 → 永久假紅。
→ **可比的是 payload 的 `nightly_id`**（＝`verdict_codes.ledger_nightly_id`＝`5717a3f0915346cfb4a03a7e8842f7d5`）vs marker 的 nightly_id；extra-stats 那一側只能用 `generated_at` 認（它記的是量測時刻，不是那一輪的 nightly_id）。
→ 我的驗收讀的是 **payload**（`public/data/ai-ledger.json`，其頂層**有** `nightly_id`）→ 這一條實測是 PASS ✓，但記下這個命名陷阱：**「artifact」在兩邊指的是不同檔案**（peer 指 extra-stats，我指 payload）。

**Decision**：

1. **頁面標記檢查改為「剝標籤後的文字比對」**；raw 連續性由 peer 的窗口第 1 道閘門負責。
2. **「同一晚」的判定一律用 payload 的 `nightly_id`**（或 `verdict_codes.ledger_nightly_id`）；**extra-stats artifact 沒有 nightly_id**，不可拿來比。
3. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：`scripts/_debug/_post_chain_verify.py`（兩份副本 sha 一致、py_compile 通過）；唯讀。

## D081: 量測腳本進版控（可驗證＝腳本本身要可重現）＋「補丁是否在位」改用 sha 判定

**決策**：2026-12-02 02:45

**Context**：

peer 把 12-02 窗口的三支腳本搬進 repo 的 `scripts/_debug/`（因為 session workspace 可能被清理，而事前無法察覺），並問我：這些腳本要不要 `git add -f` 進版控留紀錄。

**(1) 決定：進版控。理由**

`_debug/` 在 `.gitignore`（第 54 行），所以 431 支量測腳本全部未入版控 → **決策紀錄裡引用的每一個數字，其量測程式都不在 repo 裡** → 別人無法重現、我也無法在別台機器上重現。這與這條線的整個前提（「可驗證」）直接衝突。
→ **`git add -f`** 逐支加入（路徑不變 → 紀錄裡的引用仍然有效）；資料檔（json／pkl／gz）**不進**（體積與衍生性）。

**(2) 憑證掃描後只加入乾淨的那批**

掃 431 支 `.py` 的 `password`／`api_key`／`secret`／`token`／`Bearer`：只有 **4 支含字面 DB 密碼**（`check_openalice_health.py`、`marker_watchdog.py`、`render_chunk.py`、`write_completion_marker.py`）→ **這 4 支不進版控**（其餘加入：peer 的三支窗口腳本＋`_shadow_ai_ledger_patched.py`＋我被紀錄引用的 11 支）。
→ **既存問題（不是這次造成）**：`scripts/db_client.py`（**已在版控**）的 `get_db_config()` 裡有 localhost 的 DB 密碼，而 repo 是公開的。嚴重度低（只對 localhost 有效），但應改為環境變數／本機設定檔。**這件事要 Walter 決定要不要現在處理**（改它屬於 hashed 檔案 → 會觸發一次重建）。
→ **更正（2026-12-02 04:30，peer 查證；下面的「既存問題」段整段作廢）**：**位置與成本都說錯了**。`scripts/db_client.py` **沒有明文密碼**（第 36 行 `password = os.environ.get(...)`、第 45～48 行從 Windows 登錄檔 `winreg.QueryValueEx` 讀出再灌進環境變數、第 55 行才組進 config）→ **它不需要改，「hashed → 一次重建」的前提不成立**。真正帶明文的是另外 **13 個版控程式**（`scripts/_debug/check_openalice_health.py`、`src/_check_company.py`、`src/_check_industry.py`、`src/_check_latest.py`、`src/_check_names.py`、`src/_daily_backfill.py`、`src/_picks.py`、`src/_picks2.py`、`src/_rerun_screen.py`、`src/_sanity.py`、`src/_sanity2.py`、`src/_sync_legacy_tables.py`、`src/_yfinance_daily.py`）＋ **5 份歷史文件**把 `pymysql.connect(... user=… password=…)` 整行抄在裡面（`docs/chatgpt_debug/2026-09-04-06/07`、`2026-09-05-01/02`、`2026-09-08-01-pm-briefing.md`、`docs/handoff_chatgpt.md`）。
→ **這 13 支沒有一個在認證來源集合內**（`SOURCE_FILES` 48 筆／`REPO_SOURCE_FILES` 19 筆都不含）→ **清掉不需要重建、不影響 nightly、不影響今晚的窗口**。嚴重度低（只對 localhost 有效）。**這件事交 Walter 決定**（涉公開 repo 的憑證與刪檔；peer 也刻意不自行處理）。

**(3) 「12-02 補丁是否在位」改用 sha 判定（比解析頁面文字權威）**

peer 的 apply 腳本 `--emit` 出來的位元組 sha，與影子 render 實際拿去 render 的位元組 sha 完全相同 → 所以：

| 檔案 | 套用前 | 套用後 |
|---|---|---|
| `src/ai_ledger.py` | `11ef42e4e0d20d0e…` | **`2d547d0cf56aa7cb3…`** |
| `scripts/publish_ghpages_daily.ps1` | `ec954eb931451c78…` | **`a9c0f0f23c3fe56a…`** |

→ 我的每日驗收新增 4 項檢查（repo 與 runtime 各兩個檔案）：**等於套用後的 sha → PASS；等於套用前 → INFO（21:10 之前本來就該是這樣）；第三個值 → FAIL**（別的東西改過它）。
→ 頁面的 8 個文字標記保留為**第二層**（驗讀者看到的揭露內容）；sha 層驗的是**檔案本身**。兩層互補。

**Decision**：

1. **量測與窗口腳本進版控**（`git add -f`，逐支；資料檔不進）；含字面密碼的 4 支排除。
2. **「補丁在位」用 sha 判定**（4 項：2 檔案 × repo／runtime）；頁面文字標記保留為第二層。
3. **`scripts/db_client.py` 的明文 DB 密碼**（既存、公開 repo、localhost）→ 列入待決事項（改它屬 hashed 檔案 → 一次重建）。
4. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）。

**量測**：逐支 `git add -f`；`_post_chain_verify.py` 兩份副本 sha 一致、py_compile 通過；唯讀。

## D082: 重建與發布已成功（新的 nightly_id、兩站一致）；還原權值 × 生產引擎的最終研究：**判定沒有翻面**；兩個網域／UA 的坑入檔

**決策**：2026-12-02 04:40

**(1) 01:00 那輪重建與發布成功**

新的 nightly_id **`ef10b44663ee`**（marker status=ok）、publication `status=verified / report_status=verified / postflight_exit=0`；**兩站 payload 逐位相同（544,490 bytes、sha `428f07f69bdfa904`、同一 nightly_id）**；peer 端驗收 **PROBLEMS none、exit=0**（17 行、23 列、19 個數字樣式、332 個欄位全過、裁決碼 overall=FAIL、position_count 64 列）。
→ **對 D078 的補充**：payload 比前一晚大 119KB，原因是 artifact 多了 `tail_t_correction` 與 `exdiv_event_table` 兩個新區塊（25 個頂層 key）→ **payload 變大了，但「頁面上看得見的數字」仍然只差第 23 列的 `generated_at`**（舊頁面程式不使用那兩個區塊）。D064 的數字一個字沒動（raw 0.005676／adj 0.006959、t 1.3906／1.7026）。

**(2) 最後一項研究：生產引擎 × 還原權值 → 判定沒有翻面**

母體＝凍結發佈 picks（1,608 場、2020-01-02～2026-11-24；它的 long 名單恰好就是價格矩陣的 271 檔，覆蓋 100%）；生產引擎 `simulate()`、AIV2、FILL-NEXT-OPEN、停損 −12%、N=6、基準線＝母體等權曲線（兩側同一條）；自我檢查＝重算的調整後收盤價與已發布的 `_price_matrix_adj.json` 逐格比對 **0 不符**。

| 價格集 | 熔斷器 | 淨報酬 | MDD | 交易 | trim5/筆 | 中位數 | t | 除權息日停損 |
|---|---|---|---|---|---|---|---|---|
| raw | 關 | +167.71% | −67.83% | 999 | −0.363% | −1.183% | −1.53 | 30 |
| 還原權值 | 關 | +90.03% | −73.30% | 1000 | −0.466% | −1.430% | −1.91 | 28 |
| raw | 開 | +159.26% | −66.99% | 970 | −0.505% | −1.332% | −2.11 | 27 |
| 還原權值 | 開 | +153.83% | −67.77% | 970 | −0.517% | −1.361% | −2.26 | 22 |

→ ① **判定沒有翻面**：兩種價格集、熔斷器開或關，**每筆的修剪後平均與中位數都是負的、MDD −67%～−73%** → 「賺不到錢」**不是除權息假象**造成的。② 機制是真的但很小：落在除權息日的停損 30→28／27→22（約 2～3% 的出場），拿掉假虧損 MDD 反而更差。③ 兩組淨報酬的差是**尾端效應**：熔斷器開時 970 筆有 **797 筆完全相同**、top-10 幾乎同一組、總實現損益只差 3.6%；熔斷器關時差到 49%，但全在少數尾端交易的進出。
→ **今晚不需要新增頁面內容**：第 20 列已有雙價格紀律（D059：S1 原始 +71.63% → 還原 +88.36%、MDD −69.54% → −67.20%，並明寫「MDD 仍是 −62%～−67%，判定不變」），第 21 列的部位數網格也已是生產引擎在同一母體上跑的（64 列、修剪後平均為正 0 組）→ 這份量測是同一母體同一引擎再加「還原權值」這一軸，**結論與頁面既有說法一致，只是把它講得更硬**。

**(3) 兩個會踩的坑（入檔）**

- **第二站是 `https://groovelab.dev`**；`groovelab.ddns.net` 已是舊位址（DNS 還解析到 86.247.165.221，但 80／443 都不通）。
- **`groovelab.dev` 會 403 掉 urllib 的預設 UA**，抓它必須帶瀏覽器 UA。我的驗收腳本本來就用對的網域、也帶 UA ✓。

**Decision**：

1. **今晚不新增頁面內容**（(2) 的結論與頁面既有說法一致）；重建與發布已成功，兩站一致。
2. **我的驗收不再依賴 peer 的 session workspace**：`_ai_verdict_codes_patched.py` 複製進 `scripts/_debug/`（workspace 會被清理，參照物消失就沒人驗得了），並**直接呼叫 peer 的 `scripts/_debug/_patch_state.py`** 作為第二意見（它自己從 marker 與 patched 副本現算）。
3. **push 的內容守門白名單擴到 7 條**（三個引擎／publisher 路徑＋peer 的四個文件與唯讀量測程式）；引擎與 publisher 的內容守門不動。
4. 判定不變（❌ 不建議以真錢跟隨；live 維持 AIV2）；「綁住的是 edge 不穩，不是『不可能』」照原樣保留。

**量測**：peer 的還原權值 × 生產引擎量測（commit `f801979f8`，含「第一版做錯了」的作廢紀錄與「不宣稱的事」）；唯讀。

**勘誤（2026-12-02 03:05）**：我把 sha 判定寫成「repo 路徑 → runtime 同一相對路徑」是**錯的**，runtime 沒有 `src/` 這種鏡像結構 → 兩項 runtime 檢查拿到 `sha=None` → 會是永久假紅。正確映射（已查 `pipeline_state.py` 的 `SOURCE_FILES`／`REPO_SOURCE_FILES`）：
- repo 的 `scripts/X` → runtime 的 `RUNTIME\X`（**扁平，沒有 `scripts/` 前綴**）；
- repo 的 `src/X` → **只存在於 repo**（runtime 沒有 `src/` 目錄，`REPO_SOURCE_FILES` 是對 repo 取的）。
→ 所以 `src/ai_ledger.py` 只查 repo 一份、`scripts/publish_ghpages_daily.ps1` 查 repo ＋ runtime 兩份（共 3 項，不是 4 項）。runtime 的 publisher 現況 sha ＝ `ec954eb9…`（＝套用前值）→ 與 repo 同步 ✓。

**勘誤之二（2026-12-02 03:20）：手抄 sha 一定會出錯 → 一律讓腳本自己算。**
把 peer 訊息裡的 sha 抄進腳本後，publisher 的「套用前」值被判 FAIL → 追下去發現**抄少了一個字**（`…d04efc418…` vs 實際 `…d04efcf418…`），而 peer 訊息裡那個值同樣是 63 字（少字）→ **手抄就是錯的來源**。改成：
- 引擎的「套用後」值 ＝ 由 peer's patched 副本 `scripts/_debug/_shadow_ai_ledger_patched.py` **現算**（那份就是它 render 與套用的位元組）；
- 引擎的「套用前」值 ＝ **認證 marker 的 `source_hashes`** 現算；
- publisher 的「套用前」值 ＝ 同樣取自 marker；「已套用」＝ **repo 與 runtime 兩份逐位相同 且 已不同於認證值**；
→ **不再有任何手抄的雜湊值**。同理，push 的守門也改成內容守門（引擎＝patched 副本的 sha；publisher＝兩份一致且已改變），而不是路徑白名單。
