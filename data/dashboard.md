# tw-invest-suite Daily Dashboard
**Generated**: 2026-12-23T00:05:16
**OVERALL**: 🟡 WARNING

**Data date**: 2026-12-22
**DB picks**: 24 active; run_id=168
**OHLCV coverage**: 1962 rows ／ 1962 tickers
**Nightly**: 8e616c0e6b534968b54779fb57d08b8f
**Optional degraded**: 0
**Publication**: verified ／ data_date=2026-12-22
**Verified at**: 2026-12-22T23:39:28.387105
**Published commit**: 77da5e605a600fa62ab262c936a58a35fc695d3e

## Action items
- 🟡 62 個股資料不完整，頁面已標示；fresh=1912 ／ rendered=1974

## Cron results
| Task | State | LastRun | RC |
|---|---|---|---|
| tw-invest-suite-daily-report | Ready | 2026-12-22T21:30:30.0000000+08:00 | 0 |
| tw-invest-suite-market-screen | Ready | 2026-12-22T18:20:20.0000000+08:00 | 0 |
| tw-invest-suite-yfinance | Ready | 2026-12-22T22:30:30.0000000+08:00 | 0 |
| tw-invest-suite-health-check | Ready | 2026-12-22T23:00:00.0000000+08:00 | 0 |
| tw-invest-suite-company-refresh | Ready | 2026-12-22T23:25:25.0000000+08:00 | 0 |
| tw-invest-suite-sync-legacy | Ready | 2026-12-22T23:30:30.0000000+08:00 | 0 |
| tw-invest-suite-marker-watchdog | Ready | 2026-12-22T23:55:55.0000000+08:00 | 0 |
| tw-invest-suite-publish | Ready | 2026-12-22T22:50:50.0000000+08:00 | 0 |
| tw-invest-suite-postflight | Running | 2026-12-23T00:05:05.0000000+08:00 | 267009 |

## Scope
- Nightly: analyze pages、watchlist、patterns；日期與 SHA 均由完成標記驗證。
- chips／chips-advanced／sectors／concepts、30 個交易日籌碼歷史、產業與股票 metadata、OG 圖均為每日必要報告，由同一完成標記驗證。
- 雙站 SHA 與 postflight 通過後，自動向現有 Telegram 聊天室傳送籌碼摘要；每日傳送結果另記錄。
- Weekly Shareholding 等任務的實際結果見上方 Cron results；不沿用歷史 PENDING 狀態。
- 未登錄的 legacy FinMind 資料表不列入 canonical 新鮮度認證。
