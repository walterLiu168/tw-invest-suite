# tw-invest-suite Daily Dashboard
**Generated**: 2026-12-17T09:18:22
**OVERALL**: 🔴 CRITICAL

**Data date**: 2026-12-16
**DB picks**: 24 active; run_id=160
**OHLCV coverage**: 1962 rows ／ 1962 tickers
**Nightly**: b724ed1bab26449db1e560a68100d7e9
**Optional degraded**: 0
**Publication**: verified ／ data_date=2026-12-16
**Verified at**: 2026-12-17T09:17:54.706363
**Published commit**: 2995c737a1601399d967d1c0c083f8c41ddf94b5

## Action items
- 🟡 37 個股資料不完整，頁面已標示；fresh=1937 ／ rendered=1974
- 🟡 tw-invest-suite-daily-report: rc=1；該次執行已被認證取代（the certification b724ed1bab26449db1e560a68100d7e9 completed at 2026-12-17T02:30:04.666318, after this task started at 2026-12-16T21:30:30.0000000+08:00）
- 🔴 tw-invest-suite-health-check: rc=1；postflight 判定未通過
- 🟡 tw-invest-suite-marker-watchdog: rc=1；該次執行已被 b724ed1b 的成功認證取代（認證開始於 2026-12-17T01:10:05）
- 🟡 tw-invest-suite-publish: rc=1；該次執行已被 b724ed1b 的成功認證取代（認證開始於 2026-12-17T01:10:05）
- 🟡 tw-invest-suite-postflight: rc=1；該次執行已被 b724ed1b 的成功認證取代（認證開始於 2026-12-17T01:10:05）
- 🔴 本次 postflight 未通過

## Cron results
| Task | State | LastRun | RC |
|---|---|---|---|
| tw-invest-suite-daily-report | Ready | 2026-12-16T21:30:30.0000000+08:00 | 1 |
| tw-invest-suite-market-screen | Ready | 2026-12-16T18:20:20.0000000+08:00 | 0 |
| tw-invest-suite-yfinance | Ready | 2026-12-16T22:30:30.0000000+08:00 | 0 |
| tw-invest-suite-health-check | Ready | 2026-12-16T23:00:00.0000000+08:00 | 1 |
| tw-invest-suite-company-refresh | Ready | 2026-12-16T23:25:25.0000000+08:00 | 0 |
| tw-invest-suite-sync-legacy | Ready | 2026-12-16T23:30:30.0000000+08:00 | 0 |
| tw-invest-suite-marker-watchdog | Ready | 2026-12-16T23:55:55.0000000+08:00 | 1 |
| tw-invest-suite-publish | Ready | 2026-12-16T22:50:50.0000000+08:00 | 1 |
| tw-invest-suite-postflight | Ready | 2026-12-17T00:05:05.0000000+08:00 | 1 |

## Scope
- Nightly: analyze pages、watchlist、patterns；日期與 SHA 均由完成標記驗證。
- chips／chips-advanced／sectors／concepts、30 個交易日籌碼歷史、產業與股票 metadata、OG 圖均為每日必要報告，由同一完成標記驗證。
- 雙站 SHA 與 postflight 通過後，自動向現有 Telegram 聊天室傳送籌碼摘要；每日傳送結果另記錄。
- Weekly Shareholding 等任務的實際結果見上方 Cron results；不沿用歷史 PENDING 狀態。
- 未登錄的 legacy FinMind 資料表不列入 canonical 新鮮度認證。
