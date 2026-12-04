# tw-invest-suite Daily Dashboard
**Generated**: 2026-12-05T01:00:31
**OVERALL**: 🟡 WARNING

**Data date**: 2026-12-04
**DB picks**: 24 active; run_id=145
**OHLCV coverage**: 1963 rows ／ 1963 tickers
**Nightly**: 8cc12e89597847f88c3a0a677627874d
**Optional degraded**: 0
**Publication**: verified ／ data_date=2026-12-04
**Verified at**: 2026-12-05T01:00:09.647212
**Published commit**: d0bef24122d1683901b6f0549b48f5196169a921

## Action items
- 🟡 51 個股資料不完整，頁面已標示；fresh=1923 ／ rendered=1974
- 🟡 tw-invest-suite-postflight: rc=1; 請見當次檢查明細

## Cron results
| Task | State | LastRun | RC |
|---|---|---|---|
| tw-invest-suite-daily-report | Ready | 2026-12-04T23:46:46.0000000+08:00 | 0 |
| tw-invest-suite-market-screen | Ready | 2026-12-04T23:01:01.0000000+08:00 | 0 |
| tw-invest-suite-yfinance | Ready | 2026-12-04T22:30:30.0000000+08:00 | 0 |
| tw-invest-suite-health-check | Ready | 2026-12-05T00:51:51.0000000+08:00 | 0 |
| tw-invest-suite-company-refresh | Ready | 2026-12-04T23:25:25.0000000+08:00 | 0 |
| tw-invest-suite-sync-legacy | Ready | 2026-12-04T23:30:30.0000000+08:00 | 0 |
| tw-invest-suite-marker-watchdog | Ready | 2026-12-04T23:55:55.0000000+08:00 | 0 |
| tw-invest-suite-publish | Running | 2026-12-05T00:52:52.0000000+08:00 | 267009 |
| tw-invest-suite-postflight | Ready | 2026-12-05T00:05:05.0000000+08:00 | 1 |

## Scope
- Nightly: analyze pages、watchlist、patterns；日期與 SHA 均由完成標記驗證。
- chips／chips-advanced／sectors／concepts、30 個交易日籌碼歷史、產業與股票 metadata、OG 圖均為每日必要報告，由同一完成標記驗證。
- 雙站 SHA 與 postflight 通過後，自動向現有 Telegram 聊天室傳送籌碼摘要；每日傳送結果另記錄。
- Weekly Shareholding 等任務的實際結果見上方 Cron results；不沿用歷史 PENDING 狀態。
- 未登錄的 legacy FinMind 資料表不列入 canonical 新鮮度認證。
