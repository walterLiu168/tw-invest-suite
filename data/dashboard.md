# tw-invest-suite Daily Dashboard
**Generated**: 2026-12-04T01:46:44
**OVERALL**: 🟡 WARNING

**Data date**: 2026-12-03
**DB picks**: 24 active; run_id=143
**OHLCV coverage**: 1963 rows ／ 1963 tickers
**Nightly**: b2afa87ce5344f96af8746037b6a458c
**Optional degraded**: 0
**Publication**: verified ／ data_date=2026-12-03
**Verified at**: 2026-12-04T01:46:22.935936
**Published commit**: eff9e6b1f9d718e98972bd599c41810011a06121

## Action items
- 🟡 40 個股資料不完整，頁面已標示；fresh=1934 ／ rendered=1974
- 🟡 tw-invest-suite-postflight: rc=1; 請見當次檢查明細

## Cron results
| Task | State | LastRun | RC |
|---|---|---|---|
| tw-invest-suite-daily-report | Ready | 2026-12-03T23:31:31.0000000+08:00 | 0 |
| tw-invest-suite-market-screen | Ready | 2026-12-03T22:37:37.0000000+08:00 | 0 |
| tw-invest-suite-yfinance | Ready | 2026-12-03T22:30:30.0000000+08:00 | 0 |
| tw-invest-suite-health-check | Ready | 2026-12-04T01:38:38.0000000+08:00 | 0 |
| tw-invest-suite-company-refresh | Ready | 2026-12-03T23:25:25.0000000+08:00 | 0 |
| tw-invest-suite-sync-legacy | Ready | 2026-12-03T23:30:30.0000000+08:00 | 0 |
| tw-invest-suite-marker-watchdog | Ready | 2026-12-03T23:55:55.0000000+08:00 | 0 |
| tw-invest-suite-publish | Running | 2026-12-04T01:39:39.0000000+08:00 | 267009 |
| tw-invest-suite-postflight | Ready | 2026-12-04T00:05:05.0000000+08:00 | 1 |

## Scope
- Nightly: analyze pages、watchlist、patterns；日期與 SHA 均由完成標記驗證。
- chips／chips-advanced／sectors／concepts、30 個交易日籌碼歷史、產業與股票 metadata、OG 圖均為每日必要報告，由同一完成標記驗證。
- 雙站 SHA 與 postflight 通過後，自動向現有 Telegram 聊天室傳送籌碼摘要；每日傳送結果另記錄。
- Weekly Shareholding 等任務的實際結果見上方 Cron results；不沿用歷史 PENDING 狀態。
- 未登錄的 legacy FinMind 資料表不列入 canonical 新鮮度認證。
