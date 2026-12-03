"""The AI's own paper account: what it picks, when it buys and sells, and
whether that has been worth doing.

This is the account Walter mirrors with real money (it funds the service bill),
so the rules are written down, versioned and printed on the page itself.  The
ledger is append-only: a session's record is never rewritten, and every entry
carries the rule version it was traded under.

Rules (v1 - the same text is rendered on the page):

  R1  Decisions are made on a session's close and every fill is that close.
  R2  Entry pool: the published 24 picks of the session, long side only.
      Short picks are recorded as avoided names and never take part in P&L.
  R3  At most 6 positions at a time, equal weight, no adding to a position.
  R4  One trade per stock per session: buy or sell, never both.
  R5  Exit on the first of: dropped out of the published 24, maintenance rate
      below 130%, 20 sessions held, or a 12% stop from the entry price.
  R6  Costs: 0.1425% commission each way (20 TWD minimum), 0.3% securities tax
      on the sell.
  R7  Cash accounting; positions marked to the close every session.
  R8  Benchmark: the equal-weight universe over the same sessions.
  R9  Survive line: over a rolling 20 sessions, net return above zero AND
      excess above zero AND drawdown under 25%.  Three consecutive failures and
      new positions stop until the rules are fixed and pass again.

The first part of the account is a backtest: the rules were written after
looking at that window, so it is labelled 回溯 on purpose.  Everything from the
first live session onwards is the forward record.
"""
from __future__ import annotations

import copy
import html
import json
import statistics
import sys
import bisect
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import pipeline_state as ps
# The machine verdict codes: the page interpolates them, so this module is
# part of the certified source set.  A failing criterion is a FAIL and an
# unevaluable one is NOT_EVALUABLE - neither of them raises here.
import ai_verdict_codes as vc

RULES = {
    'version': 'AIV1',
    'max_positions': 6,
    'weight': 1 / 6,
    'hold_sessions': 20,
    'stop_loss': -0.12,
    'commission': 0.001425,
    'commission_min': 20.0,
    'tax_sell': 0.003,
    'maintenance_hard_rule': 130.0,
    'initial_capital': 1_000_000.0,
    'survive_window': 20,
    'max_drawdown': 0.25,
    'kill_switch_periods': 3,
    # The circuit breaker (D041, 2026-11-26).  The old counter-only switch
    # deadlocked: once every position was closed the account's return was 0,
    # "net > 0" could never be true again, the counter never reset and the
    # account stopped trading forever.  OPEN does not judge windows and does
    # not move the counter; after this many trading days the breaker goes
    # HALF-OPEN and gives the account a fresh trial with a zero counter.
    'circuit_cooldown_days': 10,
    'lot_size': 1000,
    'rolling_max_drawdown': 0.25,
    'lot_mode': 'odd',
    'fill_model': 'FILL-CLOSE',
}

# ---------------------------------------------------------------------------
# Rule versions.
#
# AIV1 is the frozen record of the backtest and of the live sessions up to
# 2026-11-25.  AIV2 is Walter's 2026-11-26 decision:
#
#   * MDD tolerance on the survive line   25% -> 40%
#   * kill switch                         not implemented -> circuit breaker
#   * fill model                          FILL-CLOSE -> FILL-NEXT-OPEN (see below)
#   * stop loss                           -12%, unchanged - the 2026-11-26 eleventh
#                                         round moved -20% back to -12% after the
#                                         70-day engine showed -12% was the
#                                         better half of that axis
#   * everything else (window, exits, costs) unchanged
#
# AIV2 also overturns R1: odd lots (1-999 shares) are traded 9:00-13:30 with
# limit ROD orders only, and an odd-lot trade price is NOT an opening or
# closing auction price.  So "decide at the close, fill at the close" cannot be
# executed in odd lots.  From AIV2 the executable basis is: decide after the
# close, fill at the NEXT session's open.  FILL-CLOSE stays available as a
# reference (whole lots only) and is reported side by side.
#
# The live segment is NOT back-applied: every session is judged by the version
# that was in effect on that session, and the switch date is shown on the page.
# ---------------------------------------------------------------------------

AIV2_START = '2026-11-26'

POLICIES = {
    'AIV1': {
        'version': 'AIV1',
        'stop_loss': -0.12,
        'mdd_tolerance': 0.25,
        'fill_model': 'FILL-CLOSE',
        'lot_mode': 'odd',
        'kill_switch': None,
        'effective_from': None,
        'note': '原始規則（2026-11-25 live 起用）；kill switch 未實作',
    },
    'AIV2': {
        'version': 'AIV2',
        'stop_loss': -0.12,
        'mdd_tolerance': 0.40,
        'fill_model': 'FILL-NEXT-OPEN',
        'lot_mode': 'odd',
        'kill_switch': 'counter',
        'effective_from': AIV2_START,
        'note': 'Walter 2026-11-26：MDD 容忍 25%→40%、成交改為次日開盤；'
                '停損 −20%→−12%（2026-11-26 第十一輪：70 天引擎的停損軸顯示 −12% 在'
                '四個組合裡全部最好，−20% 是比較差的那一半，回到 R9 預登記的預設值）；'
                'kill switch 實作為熔斷器（2026-11-26 第十九輪 D041：'
                'CLOSED 計數器達 3 → OPEN 停止新進場、計數器凍結、不判定視窗；'
                f'冷卻 {RULES["circuit_cooldown_days"]} 個交易日 → HALF-OPEN 計數器歸零、'
                '重新嘗試進場；再失敗 3 次回到 OPEN。判定線不動）',
    },
}
DEFAULT_POLICY = POLICIES['AIV1']


def policy_for(date: str) -> dict:
    """The rule version in effect on `date`."""
    return POLICIES['AIV2'] if date >= AIV2_START else POLICIES['AIV1']

# The benchmark is the equal-weight universe, chained by DAILY RETURN.
# The old one averaged price LEVELS, which is not a return series at all: it
# does not compound, and it let the most expensive stocks dominate the average.
# It is kept only as `benchmark_curve_level_legacy` so the page can show what
# it used to report instead of pretending the numbers never moved.
BENCHMARK_VERSION = 'BENCH-v2'
LEGACY_BENCHMARK_VERSION = 'BENCH-v1'
# Five-bank average one-year time deposit (2026-11-25): 1.70% a year.  This is
# the line the account has to clear to beat doing nothing with the money.
SAVINGS_RATE = 0.017
TRADING_DAYS_PER_YEAR = 252
# Walter's real money: 300萬, odd lots, 6 equal-weight positions.
WALTER_CAPITAL = 3_000_000.0
# The shadow track: the same rules as the live account, but the entry pool is
# narrowed to names that are long-term strong and short-term weak.  It is a
# FORWARD record only - it never trades, and it is not the live account.
SHADOW_VERSION = 'AIV2-H3-shadow'

RULE_TEXT = [
    ('R1', '每個交易日在收盤後做決策，成交於次一交易日開盤（可執行口徑，FILL-NEXT-OPEN）；'
           '整股另可選收盤集合競賣（FILL-CLOSE，僅整股做得到）'),
    ('R2', '進場池＝當日已發佈的 24 檔精選，只做 long；short 僅記為「當日迴避」'),
    ('R3', f'同時最多持有 N 檔（N ＝ max_positions ＝ {RULES["max_positions"]}；'
           f'N 是參數、由資料決定，頁面有它的實測離散度）、'
           f'等權（每檔 equity/N）、不對既有部位加碼'),
    ('R4', '每檔每交易日最多一筆交易（買或賣），當日已賣不當日買回'),
    ('R5', f'出場（先到先算）：跌出 24 檔／維持率破 {RULES["maintenance_hard_rule"]:.0f}%／'
           f'持有滿 {RULES["hold_sessions"]} 個交易日／自成本價停損'
           f'（AIV1 {POLICIES["AIV1"]["stop_loss"]*100:.0f}%、AIV2 {POLICIES["AIV2"]["stop_loss"]*100:.0f}%）；'
           f'**每個交易日都評估**（沒有發佈精選的日子也照跑停損、持有天數與 130% 條款）'),
    ('R6', f'成本：買賣各手續費 {RULES["commission"]*100:.4f}%（最低 {RULES["commission_min"]:.0f} 元）、賣出證交稅 {RULES["tax_sell"]*100:.1f}%'),
    ('R7', '現金會計：部位成本含攤提費用，每日以收盤價重估，權益＝現金＋部位市值'),
    ('R8', f'基準＝同一批交易日的等權全市場（{BENCHMARK_VERSION}：等權日報酬鏈接，母體＝與選股同一個篩選後 universe）'),
    ('R9', f'判定線：滾動 {RULES["survive_window"]} 個交易日，淨報酬 > 0 且超額 > 0 且'
           f'**該窗口內**最大回撤 < {POLICIES["AIV1"]["mdd_tolerance"]*100:.0f}%（AIV1）／'
           f'< {POLICIES["AIV2"]["mdd_tolerance"]*100:.0f}%（AIV2）；'
           f'**每 {RULES["survive_window"]} 個交易日完成一個視窗、判定一次**（counter 的單位是「視窗」不是「天」）；'
           f'連續 {RULES["kill_switch_periods"]} 個視窗不達線 → **停止新進場**；'
           f'停止期間計數器凍結、**不判定視窗**；'
           f'滿 {RULES["circuit_cooldown_days"]} 個交易日 → 半開：'
           f'**先累積 {RULES["survive_window"]} 個新交易日的暖身期**、再以全新計數器重新嘗試；'
           f'再失敗 {RULES["kill_switch_periods"]} 個視窗則再次停止'
           f'（**AIV2 已實作為熔斷器 CLOSED／OPEN／HALF-OPEN**；'
           f'**AIV1 尚未實作**——那是凍結紀錄，從來沒有這個保護）'),
    ('R10', '零股（1～999 股）：盤中 9:00–13:30、限價 ROD、僅電子單、'
            '不得融資融券與借券賣出、**零股成交價不作為開盤／收盤價**；'
            '單筆最低手續費 20 元 → 小部位實際費率遠高於 0.1425%'),
]

# The number of positions is a first-order variable, not a detail: it was
# measured once (2026-11-26, D044/D045) as a 60-cell grid - N in
# {6,12,24,48,96} x rebalance {daily,5,20} x four ranking criteria, each
# cell with a 30-seed same-pool random control (same size, same schedule),
# a zero-cost version, and the whole pool as the upper bound.  The result
# is on the page so the reader can see WHY N is a parameter instead of a
# magic number: a small N is mostly noise, a large N is the pool itself.
#
# This is a DATED MEASUREMENT, not something recomputed on every page
# build - the same pattern the other measured disclosures on the page use.
POSITION_COUNT_EVIDENCE = {
    'measured_at': '2026-11-26',
    'regime': '2024-01-02..2024-12-31',
    'mother_population_class': 'CLEAN - price only',
    'seeds': 30,
    'seed_style': 'sha256（跨行程穩定、可重現）',
    'pool_size_median': 385.0,
    'market': 0.11084079127113533,
    'pool_equal_weight_daily': 0.033230874279841505,
    'pool_equal_weight_5d': 0.07025846845555606,
    'pool_equal_weight_20d': 0.13560414656799646,
    'pool_buy_and_hold': 0.1601579090837425,
    'current_n_case': {
        'criterion': 'D ratio desc',
        'criterion_id': 'd_ratio_desc',
        'rebalance': '20 sessions',
        'rule_zero_cost': 0.19436327333333314,
        'rule_net': 0.1185656041565839,
        'rule_xsp': 0.019888744080890364,
        'control_median': 0.11896163000000026,
        'control_best': 0.7518830066666664,
        'control_worst': -0.042684836666666115,
        'control_iqr': [0.02643479333333315, 0.3444103475000007],
        'beats': '18/30',
        'annual_turnover': 13.877650328870523,
        'annual_cost': 0.08225353850878926,
    },
    'dispersion_by_n': [
        {
            'n': 6,
            'iqr_width_median': 0.33013860666666656,
            'iqr_width_min': 0.1958932074999994,
            'iqr_width_max': 0.4402649933333327,
            'ctrl_best_min': 0.6099234599999996,
            'ctrl_best_max': 0.7518830066666664,
        },
        {
            'n': 12,
            'iqr_width_median': 0.1935902233333333,
            'iqr_width_min': 0.13963276000000024,
            'iqr_width_max': 0.19450193333333388,
            'ctrl_best_min': 0.5040621366666664,
            'ctrl_best_max': 0.7157706500000007,
        },
        {
            'n': 24,
            'iqr_width_median': 0.1442445849999992,
            'iqr_width_min': 0.09348203499999924,
            'iqr_width_max': 0.17435211583333365,
            'ctrl_best_min': 0.36396728333333384,
            'ctrl_best_max': 0.48347977333333314,
        },
        {
            'n': 48,
            'iqr_width_median': 0.0947691541666672,
            'iqr_width_min': 0.07974938916666702,
            'iqr_width_max': 0.09598236750000039,
            'ctrl_best_min': 0.26734640333333304,
            'ctrl_best_max': 0.3388537366666666,
        },
        {
            'n': 96,
            'iqr_width_median': 0.06899313916666694,
            'iqr_width_min': 0.06548821333333332,
            'iqr_width_max': 0.07364976833333453,
            'ctrl_best_min': 0.23996138999999994,
            'ctrl_best_max': 0.2532606633333321,
        },
    ],
    'note': ('N 越大，組合越接近「整個池子」：N=96 時四個排序準則距離池子的等權回報只剩 0.2～3.5pp，而且全部輸給同池隨機抽的最好一個 → 高 N 賺的是池子的回報，不是選股本事。''N 越小，結果由少數名單的運氣決定 → 離散度極寬。''整張 60 格網格裡只有一格同時贏過池子的零成本超額、而且贏過 30 個隨機抽（勝率 30/30），但那一格的淨報酬仍是負的。''（2026-11-27 的 60／120 日網格另有一格 30/30 且淨報酬為正，但它年化換手 12.8x 超過 E6 上限、一年只有 3 次決策 → 見下一節「再平衡週期與 E6 換手上限」。）'),
    'caveat': ('單一 regime（2024 台股多頭）、單一池子、零成本對照以外的跨 regime 檢驗沒有做。''這一頁的數字是 2026-11-26 的一次獨立量測，不是每次建頁重算。'),
}

# D025 (2026-11-27): the rebalance period and the E6 turnover cap.
# Walter kept E6 and asked for 60/120-session rebalancing instead of
# daily/5/20.  The answer is measured, not assumed: 4/40 cells pass the
# 12x cap and all four lose money; 0/40 pass 8x.  The turnover is driven
# by the exit rules, not by the rebalance - the names are replaced 2.4x
# to 4.4x more often than the rebalance schedule asks for, because R5's
# 20-session holding cap expires first.
#
# A dated measurement, like the other measured disclosures on the page:
# it is NOT recomputed on every page build.

REBALANCE_EVIDENCE = {
    "measured_at": "2026-11-27",
    "regime": "2024-01-02..2024-12-31",
    "mother_population_class": "CLEAN - price only",
    "seeds": 30,
    "seed_style": "sha256（跨行程穩定、可重現）",
    "decision": "2026-11-27 的決定：E6（年化換手上限）保留，再平衡週期由 {每日, 5, 20} 改測 {60, 120} 個交易日",
    "cells": 40,
    "e6_cap": 12.0,
    "e6_strict": 8.0,
    "e6_pass_12x": 4,
    "e6_pass_8x": 0,
    "e6_pass_and_net_positive": 0,
    "passes_all": 0,
    "turnover_min": 11.46,
    "turnover_median": 13.24,
    "turnover_max": 14.25,
    "turnover_grid_20d_min": 12.81,
    "turnover_grid_20d_median": 24.86,
    "turnover_grid_20d_max": 114.33,
    "exit_driven_ratio_min": 2.35,
    "exit_driven_ratio_median": 3.27,
    "exit_driven_ratio_max": 4.43,
    "avg_holding_min": 14.4,
    "avg_holding_median": 16.5,
    "avg_holding_max": 18.2,
    "hold_cap_sessions": 20,
    "pool_upper_60": 0.133447,
    "pool_upper_120": 0.129344,
    "market": 0.110841,
    "null_p_one_cell_beats_30": 0.0323,
    "null_p_40_cells": 0.7306,
    "null_p_60_cells": 0.8602,
    "null_p_100_cells": 0.9623,
    "observed_hits_40": 1,
    "observed_hits_60": 1,
    "observed_hits_total": 2,
    "null_expected_total": 3.2,
    "e6_survivors": [
        {
            "criterion": "C mcap desc",
            "period_label": "120 sessions",
            "n": 12,
            "net": -0.043645,
            "zero_cost_net": 0.029903,
            "annual_turnover": 11.98,
            "annual_cost": 0.070024,
            "net_positive": False
        },
        {
            "criterion": "D ratio desc",
            "period_label": "120 sessions",
            "n": 6,
            "net": -0.124725,
            "zero_cost_net": -0.110503,
            "annual_turnover": 11.46,
            "annual_cost": 0.067136,
            "net_positive": False
        },
        {
            "criterion": "D ratio desc",
            "period_label": "60 sessions",
            "n": 6,
            "net": -0.125337,
            "zero_cost_net": -0.074472,
            "annual_turnover": 11.73,
            "annual_cost": 0.069765,
            "net_positive": False
        },
        {
            "criterion": "A e240 desc",
            "period_label": "60 sessions",
            "n": 6,
            "net": -0.185425,
            "zero_cost_net": -0.000675,
            "annual_turnover": 11.66,
            "annual_cost": 0.069336,
            "net_positive": False
        }
    ],
    "best_looking_cell": {
        "criterion": "B e60 asc",
        "period_label": "120 sessions",
        "n": 6,
        "decisions_in_regime": 3,
        "net": 0.28103,
        "zero_cost_net": 0.842034,
        "exposure_paired_excess": 0.187267,
        "annual_turnover": 12.8,
        "annual_cost": 0.07593,
        "e6_pass": False,
        "beats_pool_zero_excess": True,
        "beats_best_seed": True,
        "beats_seed_count": 30,
        "beats_seed_of": 30,
        "control_zero_cost_best": 0.591647
    },
    "note": "保留 E6、改測 60／120 日再平衡之後，40 格裡只有 4 格通過年化換手 ≤ 12x，而那 4 格的淨報酬全部是負的；年化換手 ≤ 8x 是 0／40。原因不是再平衡週期不夠長，而是換手不是被再平衡驅動的：實測買進次數是「決策次數 × N」的 2.35～4.43 倍（中位 3.27 倍），平均持有只有 14.4～18.2 個交易日，遠小於 60／120 天的再平衡週期——規則裡「持有滿 20 個交易日」的上限才是真正在換手的人。",
    "caveat": "這一頁的數字是 2026-11-27 的一次獨立量測（單一 regime、單一池子），不是每次建頁重算。另外「贏過全部 30 個隨機抽」在挑過 40 格之後並不稀奇：虛無假設下 40 格裡至少一格達 30/30 的機率是 73.1%，兩個網格合計 100 格時是 96.2%，而實際只出現 2 格（純幸運期望 3.2 格）→ 統計上無法區分於幸運。"
}

HISTORY_DIR = 'ai-ledger-history'
SUMMARY_FILE = 'ai-ledger.json'


# ---------------------------------------------------------------- data access

def load_sessions(cur) -> list[dict]:
    """Published runs and their picks, oldest first."""
    cur.execute("SELECT id, run_date, picks_count FROM market_screen_runs ORDER BY run_date")
    runs = [{'id': str(r['id']), 'date': str(r['run_date']), 'picks_count': r['picks_count']}
            for r in cur.fetchall()]
    cur.execute("""SELECT run_id, ticker, name, industry, horizon, bucket, close_at_pick,
                   change_pct, excess_return_60d, excess_return_240d, score, rationale, status
                   FROM market_screen_picks ORDER BY run_id, ticker, id""")
    picks: dict[str, list[dict]] = {}
    for row in cur.fetchall():
        picks.setdefault(str(row['run_id']), []).append({
            'ticker': str(row['ticker']),
            'name': row['name'] or '',
            'industry': row['industry'] or '',
            'horizon': row['horizon'] or '',
            'bucket': row['bucket'] or '',
            'close': float(row['close_at_pick']) if row['close_at_pick'] is not None else None,
            'change_pct': row['change_pct'],
            'e60': row['excess_return_60d'],
            'e240': row['excess_return_240d'],
            'score': row['score'],
            'rationale': row['rationale'] or '',
            'status': row['status'] or '',
        })
    out = []
    for run in runs:
        run['picks'] = picks.get(run['id'], [])
        out.append(run)
    return out


def maintenance_flags(cur, dates: list[str]) -> dict[str, set[str]]:
    """Tier-1 distress (maintenance rate below 130%) reconstructed per session."""
    if not dates:
        return {}
    cur.execute("""SELECT trade_date, ticker FROM finmind_taiwan_margin_maintenance
                   WHERE margin_maintenance < %s""", (RULES['maintenance_hard_rule'],))
    flags: dict[str, set[str]] = {}
    for row in cur.fetchall():
        flags.setdefault(str(row['trade_date']), set()).add(str(row['ticker']))
    return flags


def load_prices(cur, first_date: str) -> tuple[list[str], dict, dict]:
    """Sessions, closes and opens from the screener's universe.

    `Close > 0` is not cosmetic.  daily_data2_full keeps rows with a 0 close
    for names that stopped trading (1,749 rows over 76 dates in the 2026-08
    window, about 20 a day).  An unfiltered equal-weight benchmark turns every
    one of them into a -100% day, which is how the old benchmark ended up
    reporting a market that fell 48% when the same market fell 14%.  Filtering
    also stops a zero close from wiping out a position's value.

    The open is needed by FILL-NEXT-OPEN: odd lots have no closing call
    auction, so the executable fill is the next session's open.
    """
    cur.execute("SELECT DISTINCT Date FROM daily_data2_full WHERE Date >= %s ORDER BY Date", (first_date,))
    sessions = [str(r['Date']) for r in cur.fetchall()]
    cur.execute("""SELECT Ticker, Date, Open, Close FROM daily_data2_full
                   WHERE Date >= %s AND Close > 0""", (first_date,))
    closes, opens = {}, {}
    for row in cur.fetchall():
        ticker, date = str(row['Ticker']), str(row['Date'])
        closes[(ticker, date)] = float(row['Close'])
        if row['Open'] is not None and float(row['Open']) > 0:
            opens[(ticker, date)] = float(row['Open'])
    return sessions, closes, opens


def load_closes(cur, first_date: str) -> tuple[list[str], dict]:
    """Kept for callers that only need the closes."""
    sessions, closes, _ = load_prices(cur, first_date)
    return sessions, closes


# ------------------------------------------------------------------ the engine

def _commission(amount: float) -> float:
    return max(amount * RULES['commission'], RULES['commission_min'])


def simulate(sessions, runs_by_date, flags, closes, opens=None, *,
             policy_for_date=None, entry_filter=None, capital=None,
             max_positions=None, weight=None, benchmark=None,
             kill_scope='account',
             published_days_only=False) -> dict:
    """Run the rules over the sessions and return the trades and the equity curve.

    The rule calendar is EVERY TRADING DAY, not every published day.  A session
    without a published picks list still marks positions to market and still
    evaluates the exits that do not need a list: the 130% maintenance rule, the
    stop loss and the 20-session hold cap.  "Dropped out of the published 24"
    does need a list, so it stays a published-day exit.

    The old engine skipped unpublished sessions entirely, which did three
    things wrong at once: the stop loss did not fire on 13 of the 70 trading
    days of the sample, positions were not revalued on those days, and the
    equity curve was missing them - so the drawdown was measured on 57 points
    instead of 70.  The faithful reading of R5 is the trading-day calendar,
    because in live operation the account is checked every day.
    (`published_days_only=True` restores the old behaviour; it is kept so the
    page can show what the account used to report.)

    `entry_filter` narrows the ENTRY pool only (the shadow track uses it).
    A pick that fails it stays published, so the "dropped out of the 24" exit
    test still sees it - filtering must not quietly change the exit rules.

    `kill_scope` decides whose counter the kill switch is:
      'account'      - the counter and the rolling window belong to the
                       account.  Nothing resets them inside this run: the live
                       segment inherits the backtest's failures, because
                       resetting at live_start would hide them and make the
                       forward record look better than the account is.
      'live-segment' - the counter is fresh from live_start.  The shadow track
                       uses this: it is a research track, not Walter's account,
                       and its job is a clean forward comparison.
      'policy'       - the counter belongs to the RULE VERSION: it carries
                       over inside one version and resets when the version
                       changes.  This is the account's rule from 2026-11-26:
                       a new rule version has not failed anything yet, so it
                       must not inherit the old version's failing windows -
                       otherwise the forward record would start life already
                       blocked and could never measure anything.

    The fill model comes from the policy in effect on that session:
    FILL-CLOSE fills at the session's close, FILL-NEXT-OPEN fills at the next
    session's open.  A position sized for a next-open fill uses the equity
    that was known at the previous close, never a price that only exists later.
    """
    capital = capital if capital is not None else RULES['initial_capital']
    policy_for_date = policy_for_date or policy_for
    opens = opens or {}
    cash = capital
    positions: dict[str, dict] = {}
    trades: list[dict] = []
    equity: list[dict] = []
    pending_sells: list[dict] = []
    pending_buys: list[dict] = []
    # Where every fill price came from.  D069 made the database the price
    # source; this counts it instead of asserting it, so the page can state a
    # measurement.  D070 removed the last path that could fill from the
    # published snapshot column (a display column - which is exactly what was
    # misaligned), so 'snapshot' is now structurally 0 and the page says so;
    # 'missing' counts fills that did not happen because the database had no
    # price for that session.
    price_source = {'db': 0, 'snapshot': 0, 'missing': 0}
    known_equity = capital
    weight = weight if weight is not None else RULES['weight']
    max_positions = max_positions if max_positions is not None else RULES['max_positions']
    state = {'cash': cash}
    # ---- the kill switch (AIV2 and later; AIV1 is a frozen record and does
    # not have it).  Counter style: three consecutive failing rolling windows
    # stop new entries, and any window that passes resets the counter and
    # trading resumes.  The counter is judged on the LAST COMPLETED window -
    # the one that closed before today - so it never uses a session that has
    # not finished yet.  The counter restarts with every rule version, so the
    # live record does not inherit the backtest's failures.
    #
    # Since D041 the switch is a CIRCUIT BREAKER (CLOSED / OPEN / HALF-OPEN),
    # not a bare counter.  The old counter-only switch deadlocked: with every
    # position closed the account's return was 0, "net > 0" could never be
    # true, the counter never reset and the account stopped trading for good.
    # OPEN freezes the counter and judges no window at all; after the cooldown
    # the breaker goes HALF-OPEN with a zeroed counter and the account gets a
    # fresh trial.  The verdict line itself does not move.
    kill = {'mode': None, 'counter': 0, 'segment': None, 'equity': [],
            'blocked_days': [], 'last_trigger': None, 'first_trigger': None,
            'triggered': False, 'base_equity': None,
            'windows': 0, 'passed_windows': 0,
            # --- the circuit breaker (D041) ---
            'state': 'CLOSED', 'open_days': 0, 'open_since': None,
            'next_half_open': None, 'half_opens': 0, 'resumes': 0,
            'transitions': [], 'timeline': [],
            # D043: the counter counts WINDOWS, not days.  A window is judged
            # when it completes - every `survive_window` sessions of the
            # segment - so "three failing windows" means three completed
            # 20-session windows, not three consecutive trading days.
            'judge_at': RULES['survive_window'],
            # the share of sessions in which the account could actually
            # enter: the direct measure of "is the account doing anything"
            'tradable_days': 0, 'segment_tradable_days': 0, 'breaker_sessions': 0,
            'cooldown_days': RULES['circuit_cooldown_days']}
    bench_by_date = {b['date']: b.get('level') for b in benchmark} if benchmark else {}
    # the position of every session in the account's calendar - used to work
    # out the date on which the cooldown ends (the next HALF-OPEN day)
    session_pos = {d: i for i, d in enumerate(sessions)}

    def kth_session(from_date, k):
        """The date of the k-th session counting `from_date` as the first."""
        i = session_pos.get(from_date)
        if i is None:
            return None
        j = i + k
        return sessions[j] if 0 <= j < len(sessions) else None

    def sell(ticker, date, price, reason, policy):
        position = positions.pop(ticker)
        amount = position['shares'] * price
        fee = _commission(amount)
        tax = amount * RULES['tax_sell']
        state['cash'] += amount - fee - tax
        net = amount - fee - tax - position['cost']
        trades.append({
            'date': date, 'ticker': ticker, 'name': position['name'], 'action': 'sell',
            'price': price, 'shares': position['shares'], 'fee': fee, 'tax': tax,
            'reason': reason, 'reason_text': EXIT_TEXT.get(reason, reason),
            'pnl': net, 'pnl_pct': net / position['cost'] if position['cost'] else 0.0,
            'held_sessions': position['sessions_held'], 'entry_date': position['entry_date'],
            'entry_price': position['entry_price'], 'rule_version': policy['version'],
            'effective_rate': (fee + tax) / amount if amount else 0.0,
            'rationale': position['rationale'],
        })

    def buy(pick, date, price, policy):
        """Buy one pick.  Returns True when the trade actually happened.

        A buy that fails (no affordable lot, not enough cash) is not a trade:
        R4 counts trades, not attempts, so the ticker stays available.
        """
        if policy['fill_model'] == 'FILL-CLOSE':
            # the decision is made after this close, so today's equity is known
            base = state['cash'] + sum(p['shares'] * (closes.get((t, date)) or p['entry_price'])
                                       for t, p in positions.items())
        else:
            # a next-open fill must be sized on what was known at the previous
            # close - never on a price that only exists later
            base = known_equity
        budget = base * weight
        lot = RULES['lot_size'] if policy.get('lot_mode') == 'whole' else 0
        if lot:
            budget = (int(budget / (price * lot)) * price * lot)
        shares = int(budget / price)
        if shares < 1:
            return False
        amount = shares * price
        fee = _commission(amount)
        if amount + fee > state['cash']:
            return False
        state['cash'] -= amount + fee
        positions[pick['ticker']] = {
            'entry_date': date, 'entry_price': price, 'shares': shares,
            'cost': amount + fee, 'name': pick['name'], 'industry': pick['industry'],
            'bucket': pick['bucket'], 'sessions_held': 0, 'rationale': pick['rationale'],
            'e60': pick['e60'], 'e240': pick['e240'], 'score': pick['score'],
        }
        trades.append({
            'date': date, 'ticker': pick['ticker'], 'name': pick['name'], 'action': 'buy',
            'price': price, 'shares': shares, 'fee': fee, 'tax': 0.0, 'reason': 'published_pick',
            'reason_text': '當日已發佈的 24 檔精選（long）', 'pnl': 0.0, 'pnl_pct': 0.0,
            'held_sessions': 0, 'entry_date': date, 'entry_price': price,
            'rule_version': policy['version'],
            'effective_rate': fee / amount if amount else 0.0,
            'rationale': pick['rationale'],
        })
        return True

    for date in sessions:
        run = runs_by_date.get(date)
        if published_days_only and not run:
            continue
        policy = policy_for_date(date)
        picks = run['picks'] if run else []
        published = {p['ticker'] for p in picks}
        danger = flags.get(date, set())
        traded_today: set[str] = set()
        next_open = policy['fill_model'] == 'FILL-NEXT-OPEN'

        # ---- 0. the kill switch, judged on the last COMPLETED window
        #
        # The counter is judged on the window that closed BEFORE today (the
        # last completed rolling window), so it never reads a session that has
        # not finished yet.
        #
        # Three scopes:
        #   'account'      - the counter belongs to the account and never
        #                    resets inside this run.  The live segment
        #                    inherits the backtest's failures (resetting there
        #                    would hide them), and the rolling window is the
        #                    account's trailing 20 sessions, whichever rule
        #                    version is in force.
        #   'live-segment' - the counter is fresh from live_start (the shadow
        #                    track: a research track, not the live account).
        #   'policy'       - the counter belongs to the rule version: it
        #                    carries over inside one version and resets when
        #                    the version changes.  A new version has not
        #                    failed anything yet, so it must not inherit the
        #                    old version's failing windows.
        mode = policy.get('kill_switch')
        blocked = False
        if mode is None:
            # the switch is off for this version (AIV1 is the frozen record).
            # The account's equity history keeps growing anyway - the window is
            # the account's trailing sessions, not the switch's.
            kill['mode'] = None
            kill['state'] = 'CLOSED'
            kill['open_days'] = 0
        else:
            if kill_scope == 'live-segment':
                segment_key = (policy['version'],
                               'live' if date >= LIVE_START else 'backtest')
            elif kill_scope == 'policy':
                segment_key = policy['version']
            else:
                segment_key = 'account'
            if kill['segment'] != segment_key:
                kill['segment'] = segment_key
                kill['counter'] = 0
                kill['equity'] = []
                kill['base_equity'] = known_equity
                # a new segment starts with the breaker CLOSED: the new segment
                # has not failed anything yet, so it must not inherit a state
                # it never earned
                kill['state'] = 'CLOSED'
                kill['open_days'] = 0
                kill['open_since'] = None
                kill['next_half_open'] = None
                # a new segment starts its own window cadence: the first
                # verdict comes when the first window completes
                kill['judge_at'] = RULES['survive_window']
                kill['segment_tradable_days'] = 0
                kill['breaker_sessions'] = 0
            kill['mode'] = mode
            segment = kill['equity']

            # ---- 0a. the circuit breaker moves BEFORE the verdict
            #
            # OPEN: new entries are stopped, the counter is frozen and NO
            # window is judged - a window that closed while the account was
            # flat says nothing about the strategy (that is exactly what made
            # the old switch deadlock).  After the cooldown the breaker goes
            # HALF-OPEN: the counter is zeroed and the account gets a fresh
            # trial.  'never' is the control group: it stays OPEN for good.
            if kill['state'] == 'OPEN' and mode != 'never':
                kill['open_days'] += 1
                if kill['open_days'] >= RULES['circuit_cooldown_days']:
                    kill['state'] = 'HALF-OPEN'
                    kill['counter'] = 0
                    kill['half_opens'] += 1
                    # the warm-up (D043): the trial has to accumulate one
                    # full window of NEW trading before anything is judged -
                    # otherwise the first verdict is diluted by the flat days
                    # of the cooldown and the breaker trips again at once
                    kill['judge_at'] = len(segment) + RULES['survive_window']
                    kill['transitions'].append({'date': date, 'from': 'OPEN',
                                                'to': 'HALF-OPEN'})
            state_before = kill['state']

            # ---- 0b. the window verdict, judged when a window COMPLETES
            #
            # D043: the counter counts windows, not days.  A verdict happens
            # only when a 20-session window of the segment has finished, i.e.
            # at the segment's 20th, 40th, 60th... session.  The window that
            # is judged is the one that closed BEFORE today, so the switch
            # never reads a session that has not finished yet.
            if (kill['state'] != 'OPEN'
                    and len(segment) >= RULES['survive_window']
                    and len(segment) >= kill['judge_at']):
                # the window's base is the equity one point before the window
                # starts; for the FIRST window of a segment that is the
                # segment's own starting equity (the live segment inherits the
                # account's equity, it does not restart at the initial capital)
                base = (segment[-RULES['survive_window'] - 1]['equity']
                        if len(segment) > RULES['survive_window']
                        else kill['base_equity'])
                verdict = window_verdict(
                    segment, benchmark or [], bench_by_date, len(segment) - 1,
                    RULES['survive_window'], capital, policy['mdd_tolerance'],
                    base=base)
                if verdict is not None:
                    kill['windows'] += 1
                    # the next verdict comes when the NEXT window completes
                    kill['judge_at'] = len(segment) + RULES['survive_window']
                    if verdict['passed']:
                        kill['passed_windows'] += 1
                        # any window that reaches the line resets the counter
                        # and trading resumes
                        if kill['state'] == 'HALF-OPEN':
                            kill['state'] = 'CLOSED'
                            kill['resumes'] += 1
                            kill['transitions'].append({'date': date, 'from': 'HALF-OPEN',
                                                        'to': 'CLOSED'})
                        kill['counter'] = 0
                    else:
                        kill['counter'] += 1
                        if (kill['counter'] >= RULES['kill_switch_periods']
                                and kill['state'] != 'OPEN'):
                            kill['triggered'] = True
                            if kill['first_trigger'] is None:
                                kill['first_trigger'] = date
                            kill['state'] = 'OPEN'
                            kill['open_since'] = date
                            kill['open_days'] = 0
                            # the cooldown runs from the trigger date: the
                            # breaker goes HALF-OPEN on the day that is
                            # `circuit_cooldown_days` sessions after it
                            kill['next_half_open'] = (kth_session(date, RULES['circuit_cooldown_days'])
                                                      if mode != 'never' else None)
                            kill['transitions'].append({'date': date, 'from': state_before,
                                                        'to': 'OPEN'})
            blocked = kill['state'] == 'OPEN'
            if blocked:
                kill['blocked_days'].append(date)
                kill['last_trigger'] = date

        # ---- the tradable-day share: how many sessions the account could
        # actually enter.  This is the direct measure of "is the account
        # doing anything" - a rule that only lets the account trade 17% of
        # the time is not a rule anybody should pay for.
        kill['breaker_sessions'] += 1
        if not blocked:
            kill['tradable_days'] += 1
            kill['segment_tradable_days'] += 1
        kill['timeline'].append({'date': date, 'counter': kill['counter'],
                                 'state': kill['state'], 'blocked': blocked,
                                 'windows': kill['windows']})

        # ---- 1. execute what the previous session decided (at this open)
        for order in pending_sells:
            ticker = order['ticker']
            if ticker not in positions:
                continue
            price = opens.get((ticker, date))
            if price is None:
                price_source['missing'] += 1
                continue
            sell(ticker, date, price, order['reason'], policy)
            price_source['db'] += 1
            traded_today.add(ticker)
        for order in pending_buys:
            if blocked:
                # the kill switch stops NEW entries: an order decided at the
                # previous close but not yet filled is cancelled while the
                # switch is on.  Pending SELLS still execute - exits always run.
                continue
            ticker = order['ticker']
            if ticker in positions or ticker in traded_today or len(positions) >= max_positions:
                continue
            price = opens.get((ticker, date))
            if not price:
                price_source['missing'] += 1
                continue
            if buy(order['pick'], date, price, policy):
                price_source['db'] += 1
                traded_today.add(ticker)
        pending_sells, pending_buys = [], []

        # ---- 2. exits first: a stock that is sold today cannot be bought today
        for ticker in list(positions):
            position = positions[ticker]
            reason = None
            price = closes.get((ticker, date))
            if price is None:
                price_source['missing'] += 1
                continue
            if ticker in danger:
                reason = 'danger_maintenance'
            elif (policy['stop_loss'] is not None and position['cost'] > 0
                  and price / position['entry_price'] - 1 <= policy['stop_loss']):
                reason = 'stop_loss'
            elif position['sessions_held'] >= RULES['hold_sessions']:
                reason = 'hold_cap'
            elif run and ticker not in published:
                reason = 'dropped_out'
            if not reason:
                continue
            if next_open:
                pending_sells.append({'ticker': ticker, 'reason': reason})
            else:
                sell(ticker, date, price, reason, policy)
                price_source['db'] += 1
                traded_today.add(ticker)

        # ---- 3. entries: the published long picks, in published order
        for pick in picks:
            if len(positions) >= max_positions:
                break
            if blocked:
                # the kill switch stops NEW entries only: positions are still
                # marked to market and all four exit conditions still apply
                break
            ticker = pick['ticker']
            if pick['horizon'] != 'long' or ticker in positions or ticker in traded_today:
                continue
            if entry_filter is not None and not entry_filter(pick):
                continue
            # D069: the fill price is the market's close on the session date.
            # The published close_at_pick is a snapshot column, and three
            # published sessions carry a snapshot that was not aligned to
            # their own date (2026-09-01 and 2026-09-02 carry 2026-09-04's
            # closes).  Filling at the published snapshot made one fill - 2308
            # on 2026-09-01 - execute at 1825.0 instead of the 1865.0 close
            # the market actually had that day, which flattered the account.
            # D070 removed the fallback entirely: the published column can
            # never be a fill price again.  If the database has no price for
            # this session there is no fill - counted, not silent, exactly
            # like the other fill paths.
            db_price = closes.get((ticker, date))
            if not db_price:
                price_source['missing'] += 1
                continue
            if next_open:
                pending_buys.append({'ticker': ticker, 'pick': pick})
            else:
                # count the source of the fill price that actually happens
                if buy(pick, date, db_price, policy):
                    price_source['db'] += 1
                    traded_today.add(ticker)

        # ---- 4. mark to market
        for position in positions.values():
            position['sessions_held'] += 1
        value = state['cash'] + sum(p['shares'] * (closes.get((t, date)) or p['entry_price'])
                                    for t, p in positions.items())
        equity.append({'date': date, 'equity': value, 'cash': state['cash'],
                       'positions': len(positions),
                       'trades': len([t for t in trades if t['date'] == date]),
                       'rule_version': policy['version'],
                       'entries_blocked': blocked})
        known_equity = value
        # the account's equity history: the rolling window is the account's
        # trailing sessions, so it is kept even on days the switch is off
        kill['equity'].append(equity[-1])

    return {'trades': trades, 'equity': equity, 'cash': state['cash'],
            'positions': positions, 'kill_switch': kill,
            'price_source': price_source}


EXIT_TEXT = {
    'danger_maintenance': '融資維持率破 130%（危險名單 tier 1）',
    'stop_loss': '自成本價停損',
    'hold_cap': '持有滿 20 個交易日',
    'dropped_out': '跌出當日已發佈的 24 檔',
    'published_pick': '當日已發佈的 24 檔精選（long）',
}


def equity_value(cash: float, positions: dict, closes: dict, date: str) -> float:
    value = cash
    for ticker, position in positions.items():
        price = closes.get((ticker, date)) or position['entry_price']
        value += position['shares'] * price
    return value


def benchmark_curve(sessions, closes) -> list[dict]:
    """Equal-weight universe, chained by daily return (BENCH-v2).

    Each session the benchmark is the equal-weight average of the daily return
    of every ticker that has both a previous close and this close; the series
    is that average compounded day by day.  A session with no usable data is
    reported as unknown (level None) - never as 0, because 0 would silently
    claim the market did not move.
    """
    by_date: dict[str, dict[str, float]] = {}
    for (ticker, date), close in closes.items():
        by_date.setdefault(date, {})[ticker] = close
    curve = []
    previous: dict[str, float] = {}
    level = 1.0
    for date in sessions:
        prices = by_date.get(date) or {}
        if not prices:
            curve.append({'date': date, 'level': None, 'daily_return': None, 'constituents': 0})
            continue
        returns = [prices[t] / previous[t] - 1.0 for t in prices
                   if t in previous and previous[t] > 0]
        if not returns:
            # No previous close to compare with: the market's move that day is
            # unknown, so the level is unknown too.  The chain resumes from the
            # last known level on the next session.
            curve.append({'date': date, 'level': None, 'daily_return': None,
                          'constituents': len(prices)})
            previous = prices
            continue
        daily = sum(returns) / len(returns)
        level *= (1 + daily)
        curve.append({'date': date, 'level': level, 'daily_return': daily,
                      'constituents': len(returns)})
        previous = prices
    return curve


def benchmark_curve_level_legacy(sessions, closes) -> list[dict]:
    """The old benchmark: average price LEVEL, normalised.  Kept for the
    old/new comparison on the page; it is not a return series."""
    by_date: dict[str, list[float]] = {}
    for (ticker, date), close in closes.items():
        by_date.setdefault(date, []).append(close)
    curve = []
    base = None
    for date in sessions:
        values = by_date.get(date)
        if not values:
            continue
        level = sum(values) / len(values)
        if base is None:
            base = level
        curve.append({'date': date, 'level': level / base})
    return curve


def benchmark_level_before(benchmark, date) -> float | None:
    """The benchmark level of the last session before `date` (1.0 if none)."""
    level = None
    for point in benchmark:
        if point['date'] < date:
            level = point['level']
        else:
            break
    return level


def savings_period_return(sessions: int) -> float:
    """What the deposit would have paid over the SAME span as the account.

    1.7% a year is a yearly rate; comparing it with a 57-session return
    without annualising would make the account look worse than it is.  Both
    sides are put on the same clock: sessions / 252 trading days a year.
    """
    if sessions <= 0:
        return 0.0
    return (1 + SAVINGS_RATE) ** (sessions / TRADING_DAYS_PER_YEAR) - 1


def annualise(net_return: float, sessions: int) -> float | None:
    """The same return expressed as a yearly rate (None if it cannot be)."""
    if sessions <= 0 or net_return <= -1:
        return None
    return (1 + net_return) ** (TRADING_DAYS_PER_YEAR / sessions) - 1


def metrics(equity: list[dict], benchmark: list[dict], capital: float | None = None) -> dict:
    if not equity:
        return {}
    start = capital if capital is not None else RULES['initial_capital']
    end = equity[-1]['equity']
    net = end / start - 1
    bench_level = None
    for point in benchmark:
        if point.get('level') is not None:
            bench_level = point['level']
    bench = (bench_level - 1) if bench_level is not None else None
    peak = start
    drawdown = 0.0
    for point in equity:
        peak = max(peak, point['equity'])
        drawdown = min(drawdown, point['equity'] / peak - 1)
    excess = (net - bench) if bench is not None else None
    sessions = len(equity)
    savings = savings_period_return(sessions)
    yearly = annualise(net, sessions)
    return {
        'sessions': sessions,
        'start_date': equity[0]['date'],
        'end_date': equity[-1]['date'],
        'net_return': net,
        'benchmark_return': bench,
        'excess': excess,
        'savings_period_return': savings,
        'excess_vs_savings': net - savings,
        'annualised_net_return': yearly,
        'annualised_excess_vs_savings': (yearly - SAVINGS_RATE) if yearly is not None else None,
        'max_drawdown': drawdown,
        'final_equity': end,
        'cash': equity[-1]['cash'],
        'positions': equity[-1]['positions'],
    }


def window_verdict(equity, benchmark, bench_by_date, i, window, capital, mdd_tol,
                   base=None):
    """The R9 verdict of the window that ENDS at equity[i].

    Returns None when the window cannot be judged (not enough points, or the
    market's level for that span is unknown - an unknown benchmark is never
    read as 0).  `base` overrides the equity the window's return is measured
    from, which is how a segment (the live record) inherits its own start.
    """
    chunk = equity[i - window + 1: i + 1]
    if len(chunk) < window:
        return None
    if base is None:
        base = equity[i - window]['equity'] if i - window >= 0 else capital
    net = chunk[-1]['equity'] / base - 1
    end_level = bench_by_date.get(chunk[-1]['date'])
    if i - window >= 0:
        base_level = bench_by_date.get(equity[i - window]['date'])
    else:
        base_level = benchmark_level_before(benchmark, chunk[0]['date'])
    if end_level is None or not base_level:
        bench = None
    else:
        bench = end_level / base_level - 1
    peak, dd = base, 0.0
    for point in chunk:
        peak = max(peak, point['equity'])
        dd = min(dd, point['equity'] / peak - 1)
    excess = (net - bench) if bench is not None else None
    passed = (excess is not None and net > 0 and excess > 0 and abs(dd) < mdd_tol)
    return {'end': chunk[-1]['date'], 'net': net, 'excess': excess, 'bench': bench,
            'max_drawdown': dd, 'passed': passed, 'mdd_tolerance': mdd_tol}


def rolling(equity: list[dict], benchmark: list[dict], window: int,
            capital: float | None = None,
            policy_for_date=None) -> dict:
    """The survive line over a rolling window of sessions.

    Both sides of the comparison are measured over the SAME window: the
    account's return from the session before the window to its last session,
    and the market's return over the same span.  (The old code compared a
    20-session window against the market's return since inception, which made
    the gate far stricter than R9 describes.)  The drawdown clause R9 prints
    is enforced here too.  An unknown benchmark is never read as 0.

    The MDD tolerance is the one in force on the window's LAST session, so a
    window that spans the AIV1/AIV2 switch is judged by the version that was
    already in effect when the window closed.
    """
    if len(equity) < window:
        return {}
    base_capital = capital if capital is not None else RULES['initial_capital']
    bench_by_date = {b['date']: b.get('level') for b in benchmark}
    results = []
    for i in range(window - 1, len(equity)):
        policy = (policy_for_date(equity[i]['date']) if policy_for_date else POLICIES['AIV1'])
        row = window_verdict(equity, benchmark, bench_by_date, i, window,
                             base_capital, policy['mdd_tolerance'])
        if row is None:
            continue
        results.append(row)
    if not results:
        return {}
    passed = sum(1 for r in results if r['passed'])
    latest = results[-1]
    return {
        'window': window,
        'periods': len(results),
        'passed': passed,
        'pass_rate': passed / len(results),
        'latest_net': latest['net'],
        'latest_excess': latest['excess'],
        'latest_bench': latest['bench'],
        'latest_max_drawdown': latest['max_drawdown'],
        'latest_mdd_tolerance': latest['mdd_tolerance'],
        'ok': latest['passed'],
    }


def verdict_line(metrics_row: dict, rolling_row: dict) -> tuple[str, str]:
    if not metrics_row:
        return 'unknown', '尚無足夠的交易紀錄'
    if rolling_row and not rolling_row.get('ok'):
        return 'no_edge', (f'最近 {rolling_row["window"]} 個交易日：淨報酬 {rolling_row["latest_net"]*100:+.2f}%、'
                           f'超額 {rolling_row["latest_excess"]*100:+.2f}pp → 未通過')
    if metrics_row.get('excess') is None:
        return 'unknown', '基準未知，這一期的超額無法計算'
    if metrics_row['excess'] <= 0:
        return 'no_edge', (f'累計超額 {metrics_row["excess"]*100:+.2f}pp → 沒有超額')
    return 'has_edge', (f'累計超額 {metrics_row["excess"]*100:+.2f}pp、'
                        f'最大回撤 {metrics_row["max_drawdown"]*100:.1f}%')


LIVE_START = '2026-11-25'   # the first session traded under the frozen rules


def mean_reversion(pick) -> bool:
    """The shadow rule: 240-day price up (e240 > 0), 60-day price down (e60 < 0).

    The two published feature columns are named excess_return_240d /
    excess_return_60d for compatibility with older reports and the DB, but
    they are NOT benchmark excess returns and NOT dividend-adjusted total
    returns: they are calendar-day raw PRICE returns
    (db_client.RETURN_DEFINITION = 'calendar_day_raw_price_return_v1').
    Read as a sentence, the rule is "buy the stock that is up over 240
    calendar days but down over the last 60" - buying a pullback inside an
    uptrend.  "超額" may only be used for the account against the benchmark.

    On the 70-session sample the two halves are NOT independent: every
    published pick with e60 < 0 also has e240 > 0 (0 of 684 pick-days have
    e60 < 0 with e240 <= 0), so this rule trades exactly the same names as
    "e60 < 0" alone.  The filter is kept as it was - it is the frozen shadow
    track - but the page must not sell it as a two-condition rule.
    """
    e60, e240 = pick.get('e60'), pick.get('e240')
    return e60 is not None and e240 is not None and e240 > 0 and e60 < 0


def segment_metrics(equity: list[dict], benchmark: list[dict], live: list[dict]) -> dict:
    """metrics() for a slice of the equity curve (the live or shadow segment).

    The market is measured from the last session before the segment started,
    so the segment inherits the backtest's base instead of re-normalising.
    """
    if not live:
        return {}
    live_bench = [b for b in benchmark if b['date'] >= live[0]['date']]
    if not live_bench:
        return {}
    index = equity.index(live[0])
    start_equity = equity[index - 1]['equity'] if index else RULES['initial_capital']
    bench_base = benchmark_level_before(benchmark, live[0]['date'])
    live_net = live[-1]['equity'] / start_equity - 1
    live_level = live_bench[-1].get('level')
    if live_level is None or not bench_base:
        live_bench_return = None
    else:
        live_bench_return = live_level / bench_base - 1
    live_excess = (live_net - live_bench_return) if live_bench_return is not None else None
    sessions = len(live)
    savings = savings_period_return(sessions)
    yearly = annualise(live_net, sessions)
    peak = start_equity
    drawdown = 0.0
    for i, point in enumerate(live):
        peak = max(peak, point['equity'])
        drawdown = min(drawdown, point['equity'] / peak - 1)
    return {
        'sessions': sessions,
        'start_date': live[0]['date'],
        'end_date': live[-1]['date'],
        'net_return': live_net,
        'benchmark_return': live_bench_return,
        'excess': live_excess,
        'savings_period_return': savings,
        'excess_vs_savings': live_net - savings,
        'annualised_net_return': yearly,
        'annualised_excess_vs_savings': (yearly - SAVINGS_RATE) if yearly is not None else None,
        'max_drawdown': drawdown,
        'final_equity': live[-1]['equity'],
        'cash': live[-1]['cash'],
        'positions': live[-1]['positions'],
        'annualisation_reliable': sessions >= TRADING_DAYS_PER_YEAR,
    }


def kill_summary(kill: dict) -> dict:
    """The kill switch's state, as the page shows it.

    `counter` is the number of consecutive failing windows right now (it is
    reset to 0 by any window that reaches the line).  `blocked_days` counts
    the sessions on which new entries were stopped.  `implemented` is False
    for AIV1: that record is frozen and never had the switch.
    """
    mode = kill.get('mode')
    return {
        'implemented': mode is not None,
        'mode': mode,
        'counter': kill.get('counter') or 0,
        'counter_max': RULES['kill_switch_periods'],
        'blocked_days': len(kill.get('blocked_days') or []),
        'blocked_dates': list(kill.get('blocked_days') or []),
        'last_trigger': kill.get('last_trigger'),
        'first_trigger': kill.get('first_trigger'),
        'triggered': bool(kill.get('triggered')),
        'windows_judged': kill.get('windows') or 0,
        'windows_passed': kill.get('passed_windows') or 0,
        'segment': kill.get('segment'),
        'window': RULES['survive_window'],
        # --- the circuit breaker (D041) ---
        'state': kill.get('state') or 'CLOSED',
        'open_days': kill.get('open_days') or 0,
        'open_since': kill.get('open_since'),
        'next_half_open': kill.get('next_half_open'),
        'half_opens': kill.get('half_opens') or 0,
        'resumes': kill.get('resumes') or 0,
        'transitions': list(kill.get('transitions') or []),
        'cooldown_days': RULES['circuit_cooldown_days'],
        'days_in_state': days_in_state(kill.get('timeline')),
        # D043: the share of sessions in which the account could enter
        'tradable_days': kill.get('tradable_days') or 0,
        'segment_tradable_days': kill.get('segment_tradable_days') or 0,
        'breaker_sessions': kill.get('breaker_sessions') or 0,
        'tradable_ratio': (kill.get('segment_tradable_days') / kill['breaker_sessions']
                           if kill.get('breaker_sessions') else None),
        'judge_every_sessions': RULES['survive_window'],
    }


def days_in_state(timeline) -> dict:
    """How many sessions the breaker spent in each state."""
    counts = {'CLOSED': 0, 'OPEN': 0, 'HALF-OPEN': 0}
    for point in timeline or []:
        state = point.get('state')
        if state in counts:
            counts[state] += 1
    return counts


def market_at_exposure(benchmark: list[dict], x: float, dates=None) -> float:
    """The equal-weight market held at a constant exposure x.

    A rule that keeps cash half the time looks good against a falling market
    without any picking skill.  Comparing it with the market at the SAME
    exposure is the only honest way to read "it made money".
    """
    level = 1.0
    for point in benchmark:
        if point.get('daily_return') is None:
            continue
        if dates is not None and point['date'] not in dates:
            continue
        level *= (1 + x * point['daily_return'])
    return level - 1


def market_cap_profile(sessions, trades, closes, caps_by_date) -> dict:
    """The market-cap profile of what the account actually holds.

    The entry order is the published list's ticker order, so the page used to
    say "the entry basis is just the ticker number".  That is only half true:
    the published long list is itself a market-cap weighted ranking, so the
    account inherits a large-cap tilt.  This measures it.

    `caps_by_date` is {date: {ticker: market cap}} for the whole daily
    universe (close x that day's shares outstanding).
    """
    positions: dict[str, float] = {}
    by_day: dict[str, list] = {}
    for t in trades:
        by_day.setdefault(t['date'], []).append(t)
    med_ratio: list[float] = []
    top10_pct: list[bool] = []
    top50_pct: list[bool] = []
    in_top10: list[bool] = []
    in_top50: list[bool] = []
    days = 0
    for date in sessions:
        for t in by_day.get(date, []):
            if t['action'] == 'buy':
                positions[t['ticker']] = t['shares']
            else:
                positions.pop(t['ticker'], None)
        if not positions:
            continue
        uni = caps_by_date.get(date) or {}
        if not uni:
            continue
        days += 1
        uni_median = statistics.median(uni.values())
        order = {tk: i + 1 for i, (tk, _) in
                 enumerate(sorted(uni.items(), key=lambda kv: kv[1], reverse=True))}
        n_uni = len(order)
        caps = []
        for tk in positions:
            cap = uni.get(tk)
            if cap is None or cap <= 0:
                continue
            caps.append(cap)
            rank = order.get(tk)
            if rank is None:
                continue
            top10_pct.append(rank / n_uni <= 0.10)
            top50_pct.append(rank / n_uni <= 0.50)
            in_top10.append(rank <= 10)
            in_top50.append(rank <= 50)
        if caps and uni_median > 0:
            med_ratio.append(statistics.median(caps) / uni_median)
    return {
        'days_with_positions': days,
        'positions_measured': len(top10_pct),
        'universe_median_size': (round(statistics.median(
            [len(v) for v in caps_by_date.values()]), 0) if caps_by_date else None),
        'median_cap_ratio': (round(statistics.median(med_ratio), 1) if med_ratio else None),
        'held_in_top10pct': (round(sum(top10_pct) / len(top10_pct), 4) if top10_pct else None),
        'held_in_top50pct': (round(sum(top50_pct) / len(top50_pct), 4) if top50_pct else None),
        'held_in_top10_names': (round(sum(in_top10) / len(in_top10), 4) if in_top10 else None),
        'held_in_top50_names': (round(sum(in_top50) / len(in_top50), 4) if in_top50 else None),
    }


def random_cap_profile(caps_by_date, sessions, n_positions, draws=20, seed=20261126) -> dict:
    """The same measurement for a random draw of n names - the null."""
    import random as _random
    rng = _random.Random(seed)
    ratios: list[float] = []
    top10: list[bool] = []
    top50: list[bool] = []
    t10: list[bool] = []
    t50: list[bool] = []
    for _ in range(draws):
        local_ratios: list[float] = []
        for date in sessions:
            uni = caps_by_date.get(date) or {}
            if len(uni) < n_positions:
                continue
            names = sorted(uni)
            chosen = rng.sample(names, n_positions)
            uni_median = statistics.median(uni.values())
            order = {tk: i + 1 for i, (tk, _) in
                     enumerate(sorted(uni.items(), key=lambda kv: kv[1], reverse=True))}
            n_uni = len(order)
            caps = [uni[tk] for tk in chosen]
            if caps and uni_median > 0:
                local_ratios.append(statistics.median(caps) / uni_median)
            for tk in chosen:
                rank = order.get(tk)
                if rank is None:
                    continue
                top10.append(rank / n_uni <= 0.10)
                top50.append(rank / n_uni <= 0.50)
                t10.append(rank <= 10)
                t50.append(rank <= 50)
        if local_ratios:
            ratios.append(statistics.median(local_ratios))
    return {
        'median_cap_ratio': (round(statistics.median(ratios), 2) if ratios else None),
        'held_in_top10pct': (round(sum(top10) / len(top10), 4) if top10 else None),
        'held_in_top50pct': (round(sum(top50) / len(top50), 4) if top50 else None),
        'held_in_top10_names': (round(sum(t10) / len(t10), 4) if t10 else None),
        'held_in_top50_names': (round(sum(t50) / len(t50), 4) if t50 else None),
        'draws': draws,
    }


def build(date: str) -> dict:
    import db_client as db
    with db.get_cursor() as cur:
        runs = load_sessions(cur)
        published_dates = [r['date'] for r in runs]
        flags = maintenance_flags(cur, published_dates)
        # How much of the account's own population the 130% maintenance rule
        # could actually fire on.  The rule needs the margin table; the table
        # does not go back to the start of the rebuild, so a drawdown quoted
        # on this page has to say which part of the sample that rule was in
        # force for (D048: disclose what the number does not cover).
        cur.execute("""SELECT MIN(trade_date) AS d0, MAX(trade_date) AS d1,
                              COUNT(DISTINCT trade_date) AS n
                       FROM finmind_taiwan_margin_maintenance""")
        mrow = cur.fetchone() or {}
        maintenance_coverage = {
            'hard_rule_pct': RULES['maintenance_hard_rule'],
            'table_first_date': str(mrow.get('d0') or '') or None,
            'table_last_date': str(mrow.get('d1') or '') or None,
            'table_days': int(mrow.get('n') or 0),
            'account_sessions': len(published_dates),
        }
        if maintenance_coverage['table_first_date']:
            lo = maintenance_coverage['table_first_date']
            hi = maintenance_coverage['table_last_date']
            covered = [d for d in published_dates if lo <= d <= hi]
            maintenance_coverage['covered_sessions'] = len(covered)
            maintenance_coverage['uncovered_sessions'] = (
                len(published_dates) - len(covered))
            maintenance_coverage['covered_share'] = (
                len(covered) / len(published_dates)) if published_dates else None
        first = published_dates[0] if published_dates else date
        sessions, closes, opens = load_prices(cur, first)
    runs_by_date = {r['date']: r for r in runs}
    benchmark = benchmark_curve(sessions, closes)
    legacy_benchmark = benchmark_curve_level_legacy(sessions, closes)

    # The market cap of every name in every session's universe (close x that
    # day's shares outstanding).  Used to show what the account actually
    # holds - the entry order is the ticker order, but the published long
    # list is market-cap weighted, so the account inherits a large-cap tilt.
    caps_by_date: dict[str, dict[str, float]] = {}
    with db.get_cursor() as cur:
        cur.execute("""SELECT Date, Ticker, SharesOutstanding_shares
                       FROM daily_data2_full
                       WHERE Date BETWEEN %s AND %s
                         AND Ticker REGEXP '^[0-9]{4}$|^[0-9]{4}[A-Z]$'""",
                    (sessions[0], sessions[-1]))
        for r in cur.fetchall():
            sh = r['SharesOutstanding_shares']
            if sh is None:
                continue
            date = str(r['Date'])
            ticker = str(r['Ticker'])
            close = closes.get((ticker, date))
            if not close:
                continue
            cap = close * float(sh)
            if cap > 0:
                caps_by_date.setdefault(date, {})[ticker] = cap

    def fixed(policy):
        return lambda _date, p=policy: p

    def run_sim(policy, capital=None, entry_filter=None, published_days_only=False,
                kill_scope='account'):
        return simulate(sessions, runs_by_date, flags, closes, opens,
                        policy_for_date=fixed(policy), capital=capital,
                        entry_filter=entry_filter,
                        benchmark=benchmark,
                        kill_scope=kill_scope,
                        published_days_only=published_days_only)

    def summarise(sim_result, capital=None):
        base = capital if capital is not None else RULES['initial_capital']
        eq = sim_result['equity']
        exposure = [1.0 - p['cash'] / p['equity'] for p in eq if p['equity']]
        avg_exposure = (sum(exposure) / len(exposure)) if exposure else 0.0
        fees = sum(t.get('fee', 0) + t.get('tax', 0) for t in sim_result['trades'])
        buys = [t for t in sim_result['trades'] if t['action'] == 'buy']
        rates = [t['effective_rate'] for t in sim_result['trades'] if t.get('effective_rate')]
        paired = market_at_exposure(benchmark, avg_exposure)
        m = metrics(eq, benchmark, capital)
        kill = sim_result.get('kill_switch') or {}
        return {
            'metrics': m,
            'rolling': rolling(eq, benchmark, RULES['survive_window'], capital),
            'trades': len(sim_result['trades']),
            'buys': len(buys),
            'avg_exposure': avg_exposure,
            'idle_cash_pct': 100 * (1 - avg_exposure),
            'fees': fees,
            'fees_pct_of_capital': fees / base,
            'avg_effective_rate': (sum(rates) / len(rates)) if rates else None,
            'max_effective_rate': max(rates) if rates else None,
            'distinct_names': len({t['ticker'] for t in buys}),
            'market_at_same_exposure': paired,
            'excess_vs_exposure_paired': (m.get('net_return') - paired) if m.get('net_return') is not None else None,
            'exits': dict(Counter(t['reason'] for t in sim_result['trades'] if t['action'] == 'sell')),
            'kill_switch': kill_summary(kill),
        }

    # ---- canonical: every session judged by the version in force that day
    # The kill counter belongs to the rule version ('policy'): it carries over
    # inside a version and resets when the version changes, so a new version
    # never starts life already blocked by the old version's failures.
    result = simulate(sessions, runs_by_date, flags, closes, opens, benchmark=benchmark,
                      kill_scope='policy')
    equity = result['equity']
    total = metrics(equity, benchmark)
    legacy_total = metrics(equity, legacy_benchmark)
    rolling_row = rolling(equity, benchmark, RULES['survive_window'])

    live = [p for p in equity if p['date'] >= LIVE_START]
    live_total = segment_metrics(equity, benchmark, live)
    # The number of trades the forward segment actually made.  Without it a
    # gate cannot tell "the account never traded" from "the count was not
    # published" (D069 / G1b), and a long run of sessions in which nothing
    # happened would look like evidence.
    live_total['closed_trades'] = len(
        [t for t in (result.get('trades') or [])
         if (t.get('date') or '') >= LIVE_START and t.get('action') == 'sell'])
    live_total['trades'] = len(
        [t for t in (result.get('trades') or []) if (t.get('date') or '') >= LIVE_START])
    live_versions = []
    for point in equity:
        if point['date'] < LIVE_START:
            continue
        version = point.get('rule_version', POLICIES['AIV1']['version'])
        if not live_versions or live_versions[-1]['version'] != version:
            live_versions.append({'from': point['date'], 'version': version})
    live_version_note = ('live 段跨越 ' + '／'.join(v['version'] for v in live_versions)
                          if len({v['version'] for v in live_versions}) > 1 else '')

    # the independent import line, measured against the live window: the page
    # prints what the second lineage actually holds instead of naming a date
    # that the nightly rewrites every night (see _second_source_state)
    with db.get_cursor() as cur:
        second_source = _second_source_state(cur, [p['date'] for p in live])
    second_source['measured_at'] = date

    # how many positions the account actually held, and how much sat in cash:
    # measured from the equity curve, because the prose version drifted with
    # the sample and with every price correction (see _position_profile)
    position_profile = _position_profile(equity)

    # ---- the old rule calendar (exits evaluated only on published days)
    old_result = simulate(sessions, runs_by_date, flags, closes,
                          published_days_only=True, benchmark=benchmark)
    old_total = metrics(old_result['equity'], benchmark)
    old_rolling = rolling(old_result['equity'], benchmark, RULES['survive_window'])
    old_live = [p for p in old_result['equity'] if p['date'] >= LIVE_START]
    old_live_total = segment_metrics(old_result['equity'], benchmark, old_live)

    # ---- rule version x fill model, same sample, same benchmark
    aiv1_close = summarise(run_sim(POLICIES['AIV1']))
    aiv1_open = summarise(run_sim({**POLICIES['AIV1'], 'fill_model': 'FILL-NEXT-OPEN'}))
    aiv2_close = summarise(run_sim({**POLICIES['AIV2'], 'fill_model': 'FILL-CLOSE'}))
    aiv2_open = summarise(run_sim(POLICIES['AIV2']))

    # ---- Walter's real account: 300萬, odd lots, next-open fills, 6 positions
    walter_result = run_sim(POLICIES['AIV2'], capital=WALTER_CAPITAL,
                            kill_scope='policy')
    walter = summarise(walter_result, WALTER_CAPITAL)
    # the same rule with whole lots only (the constraint Walter lifted)
    walter_whole = summarise(
        run_sim({**POLICIES['AIV2'], 'lot_mode': 'whole'}, capital=WALTER_CAPITAL),
        WALTER_CAPITAL)

    # ---- the shadow track: same rules, narrower entry pool, never traded.
    # Its kill switch counter is fresh from live_start: it is a research
    # track, not Walter's account, and its job is a clean forward comparison.
    shadow_result = simulate(sessions, runs_by_date, flags, closes, opens,
                             entry_filter=mean_reversion, benchmark=benchmark,
                             kill_scope='live-segment')
    shadow_equity = shadow_result['equity']
    # how concentrated the shadow track's realised P&L is: measured, because
    # both the closed-trade count and the concentration move with the sample
    shadow_conc = _shadow_concentration(shadow_result)
    # how many chances the valuation fallback (cost price) had on both
    # tracks, and how many it lost: measured from the same two replays, so
    # the page cannot quote a sample it did not count (see _valuation_sample)
    valuation_sample = {
        'account': _valuation_sample(result.get('trades') or [], sessions, closes),
        'shadow': _valuation_sample(shadow_result.get('trades') or [], sessions, closes),
    }
    shadow_total = metrics(shadow_equity, benchmark)
    shadow_live = [p for p in shadow_equity if p['date'] >= LIVE_START]
    shadow_live_total = segment_metrics(shadow_equity, benchmark, shadow_live)
    shadow_rolling = rolling(shadow_equity, benchmark, RULES['survive_window'])
    shadow_summary = summarise(shadow_result)
    shadow_whole = summarise(
        simulate(sessions, runs_by_date, flags, closes, opens,
                 policy_for_date=fixed({**POLICIES['AIV2'], 'lot_mode': 'whole'}),
                 entry_filter=mean_reversion,
                 benchmark=benchmark,
                 kill_scope='live-segment',
                 capital=WALTER_CAPITAL),
        WALTER_CAPITAL)

    # ---- the full-history research numbers and the signal density (D054)
    extra_stats = _load_extra_stats()
    signal_stats = _signal_stats(runs_by_date, published_dates, equity,
                                 shadow_equity, extra_stats)
    live_segment = _live_segment_facts(result)
    final_verdict = _verdict_lines(total, live_total, shadow_total,
                                   signal_stats, extra_stats, live_segment,
                                   shadow_conc)

    kind, note = verdict_line(total, rolling_row)
    live_kind, live_note = verdict_line(live_total, {})

    # ---- what the account actually holds: the market-cap profile.
    # The entry order is the ticker order, but the published long list is a
    # market-cap weighted ranking, so the account is really a large-cap
    # exposure.  The random draw is the null.
    # The canonical result is used on purpose: it is what the account really
    # held (the version in force on each session).  AIV2 with the kill switch
    # forced on would stop entering long before the sample ends and would
    # show an EMPTY account - that is the hypothetical, not the record.
    walter_cap_profile = market_cap_profile(sessions, result['trades'],
                                            closes, caps_by_date)
    shadow_cap_profile = market_cap_profile(sessions, shadow_result['trades'],
                                             closes, caps_by_date)
    random_cap = random_cap_profile(caps_by_date, sessions, RULES['max_positions'])

    # ---- the kill switch: the state of the version in force today, and what
    # the switch would have done over the same sample if it had been running.
    today_policy = policy_for(date)

    def kill_status(policy, kill, equity_curve):
        row = kill_summary(kill or {})
        sessions_in_version = len([p for p in equity_curve
                                   if p['date'] >= LIVE_START
                                   and p.get('rule_version') == policy['version']])
        row.update({
            'rule_version': policy['version'],
            'implemented': policy.get('kill_switch') is not None,
            'mode': policy.get('kill_switch'),
            'segment_sessions': sessions_in_version,
            'needs_window': RULES['survive_window'],
            'periods': RULES['kill_switch_periods'],
            'effective_from': policy.get('effective_from'),
        })
        return row

    def kill_rows_for(equity_curve, kill_state):
        return [kill_status(POLICIES[version], kill_state, equity_curve)
                for version in ('AIV1', 'AIV2')]

    kill_rows = []
    for base_label, base_policy in (('live 條款（AIV1）', POLICIES['AIV1']),
                                    ('AIV2（2026-11-26 起）', POLICIES['AIV2'])):
        for pool_label, entry_filter, scope in (
                ('live 進場規則（代號升序）', None, 'policy'),
                ('H3 影子帳（240 日價格漲、60 日價格跌）', mean_reversion, 'live-segment')):
            for mode, mode_label in ((None, '關閉（未實作）'),
                                     ('counter', f'熔斷器：計數器達 {RULES["kill_switch_periods"]} → 停止新進場（OPEN）；'
                                                f'冷卻 {RULES["circuit_cooldown_days"]} 個交易日 → 半開重試（HALF-OPEN）'),
                                     ('never', '一旦觸發就永不恢復（對照組）')):
                policy = {**base_policy, 'kill_switch': mode}
                res = simulate(sessions, runs_by_date, flags, closes, opens,
                               policy_for_date=fixed(policy),
                               entry_filter=entry_filter, benchmark=benchmark,
                               kill_scope=scope,
                               capital=WALTER_CAPITAL,
                               max_positions=RULES['max_positions'], weight=RULES['weight'])
                s = summarise(res, WALTER_CAPITAL)
                live_points = [p for p in res['equity'] if p['date'] >= LIVE_START]
                live_row = segment_metrics(res['equity'], benchmark, live_points)
                kill_rows.append({
                    'base': base_label, 'pool': pool_label, 'mode': mode_label,
                    'scope': scope,
                    'net': s['metrics'].get('net_return'),
                    'exposure': s['avg_exposure'],
                    'vs_paired': s['excess_vs_exposure_paired'],
                    'mdd': s['metrics'].get('max_drawdown'),
                    'buys': s['buys'],
                    'kill': s['kill_switch'],
                    'state': (s['kill_switch'] or {}).get('state'),
                    'live_net': live_row.get('net_return'),
                    'live_excess': live_row.get('excess'),
                    'live_sessions': live_row.get('sessions'),
                })

    # ---- the 32 execution combinations (2 pools x 2 lot modes x 2 fill
    # models x 4 position counts).  The kill switch is off here on purpose:
    # this table measures the execution layer, not the protection.
    grid_rows = []
    for pool_label, entry_filter in (('live 進場規則（代號升序）', None),
                                     ('H3 影子帳（240 日價格漲、60 日價格跌）', mean_reversion)):
        for lot_mode in ('odd', 'whole'):
            for fill_model in ('FILL-CLOSE', 'FILL-NEXT-OPEN'):
                for n in (6, 8, 10, 12):
                    policy = {**POLICIES['AIV2'], 'kill_switch': None,
                              'lot_mode': lot_mode, 'fill_model': fill_model}
                    res = simulate(sessions, runs_by_date, flags, closes, opens,
                                   policy_for_date=fixed(policy),
                                   entry_filter=entry_filter, benchmark=benchmark,
                                   capital=WALTER_CAPITAL, max_positions=n,
                                   weight=1.0 / n)
                    s = summarise(res, WALTER_CAPITAL)
                    grid_rows.append({
                        'pool': pool_label, 'lot': lot_mode, 'fill': fill_model, 'n': n,
                        'net': s['metrics'].get('net_return'),
                        'exposure': s['avg_exposure'],
                        'vs_paired': s['excess_vs_exposure_paired'],
                        'mdd': s['metrics'].get('max_drawdown'),
                        'buys': s['buys'],
                    })
    live_cells = [r for r in grid_rows if r['pool'].startswith('live')]
    h3_cells = [r for r in grid_rows if r['pool'].startswith('H3')]
    h3_pos = sum(1 for r in h3_cells if r['net'] > 0)
    grid_note = (
        f'同一段母體（{len(sessions)} 個交易日）、同一個基準（BENCH-v2）、同一個 300 萬口徑、'
        f'kill switch 關閉。live 進場規則的 {len(live_cells)} 格裡，'
        f'沒有一格的淨報酬是正的（最好的一格是 '
        f'{max(r["net"] for r in live_cells)*100:+.2f}%）；'
        f'有正訊號的格子全部在 H3 影子帳（{len(h3_cells)} 格裡有 {h3_pos} 格為正），而 H3 不會下單。'
        f'H3 那一組格子有一部分建在壞掉的特徵值上（2026-08-31、09-01、09-02 三場）：'
        f'2026-11-28 的獨立量測把那三場的特徵值換成重算值之後，'
        f'正訊號的格子由 {h3_pos} 格變 8 格、最好的一格由 '
        f'{max(r["net"] for r in h3_cells)*100:+.2f}% 變 +7.49%——'
        f'而影子帳自己預設口徑的那一格是負的（見影子帳的揭露）。')

    payload = {
        'date': date,
        'nightly_id': (ps.read_json(ps.STATE).get('nightly_id') if ps.STATE.is_file() else ''),
        'rule_version': policy_for(date)['version'],
        'rule_versions': POLICIES,
        'policy_switch_date': AIV2_START,
        'live_rule_versions': live_versions,
        'live_version_note': live_version_note,
        'benchmark_version': BENCHMARK_VERSION,
        'savings_rate': SAVINGS_RATE,
        'live_start': LIVE_START,
        'rules': RULES,
        'price_source': {
            # The price every fill came from, counted rather than asserted:
            # 'db' = the database's close on the session date (or the next
            # session's open, when the fill happens at the next open);
            # 'snapshot' = fills priced from the published close_at_pick
            # column - D070 removed that path, so it is structurally 0;
            # 'missing' = fills that did not happen because the database had
            # no price for that session.
            'account': dict(result.get('price_source') or {}),
            'shadow': dict(shadow_result.get('price_source') or {}),
            'account_trades': len(result.get('trades') or []),
            'shadow_trades': len(shadow_result.get('trades') or []),
        },
        'rule_text': [{'id': rid, 'text': text} for rid, text in RULE_TEXT],
        'position_count_evidence': copy.deepcopy(POSITION_COUNT_EVIDENCE),
        'rebalance_evidence': copy.deepcopy(REBALANCE_EVIDENCE),
        'metrics': total,
        'metrics_legacy': legacy_total,
        'metrics_published_days_only': old_total,
        'rolling_published_days_only': old_rolling,
        'live_metrics_published_days_only': old_live_total,
        'live_metrics': live_total,
        'rolling': rolling_row,
        # the append-only live history files vs today's recomputation: the
        # page prints this instead of naming dates in prose, which would go
        # stale the moment the next session writes a file
        'history_files': _history_files_vs_today(equity),
        # the second lineage (daily_data) measured against the live window:
        # the page prints the measurement, because a named date goes stale
        # within hours of the publication
        'second_source': second_source,
        # the positions the account actually held and the idle cash: measured
        # from the equity curve, so the page cannot quote a stale count
        'position_profile': position_profile,
        # how much of the account's own sample the 130% maintenance rule
        # could fire on: measured, so the drawdown can disclose it
        'maintenance_coverage': maintenance_coverage,
        # the valuation fallback's sample: one interval per position, counted
        # from the same two replays, so the page cannot quote a stale count
        'valuation_sample': valuation_sample,
        'verdict': kind,
        'verdict_note': note,
        'live_verdict': live_kind,
        'live_verdict_note': live_note,
        'kill_switch': {
            'version_in_force': today_policy['version'],
            'live_account': kill_rows_for(equity, result.get('kill_switch')),
            'shadow_account': kill_rows_for(shadow_equity, shadow_result.get('kill_switch')),
            'comparison': kill_rows,
            'note': (f'熔斷器（CLOSED／OPEN／HALF-OPEN）：'
                     f'**每 {RULES["survive_window"]} 個交易日完成一個視窗、判定一次**'
                     f'（counter 的單位是「視窗」不是「天」）；'
                     f'連續 {RULES["kill_switch_periods"]} 個視窗不達線 → '
                     f'<strong>OPEN</strong>：停止新進場、計數器凍結、<strong>不判定視窗</strong>；'
                     f'滿 {RULES["circuit_cooldown_days"]} 個交易日 → <strong>HALF-OPEN</strong>：'
                     f'計數器歸零、<strong>先累積 {RULES["survive_window"]} 個新交易日的暖身期</strong>'
                     f'（讓視窗不含空倉日），之後才重新嘗試進場；'
                     f'再失敗 {RULES["kill_switch_periods"]} 個視窗回到 OPEN。'
                     '判定線本身不動（淨 > 0、超額 > 0、回撤 < 容許）。'
                     '判定只用「已完成的視窗」，不看當日未收盤的資料。'
                     '觸發期間部位照常重估、四個出場條件照常執行，只是不再新進場'
                     '（已排定但尚未成交的買單也會取消；賣單照常執行）。'
                     '<strong>live 帳戶的計數器承繼回溯期</strong>：帳戶層級的規則語意，'
                     'live 段不重置（重置等於用「過去的失敗不算」美化前瞻紀錄）；'
                     '<strong>影子帳的計數器從 live_start 重新起算</strong>'
                     '（它是研究軌，不是 Walter 的帳戶，要的是乾淨的前瞻比較）。'
                     '下表是「若這個保護從記錄第一天就在運作」的對照，不是實際發生過的事。'),
            'circuit': {
                'cooldown_days': RULES['circuit_cooldown_days'],
                'periods': RULES['kill_switch_periods'],
                'window': RULES['survive_window'],
                'states': [
                    {'id': 'CLOSED', 'label': 'CLOSED（正常）',
                     'entries': '允許新進場',
                     'counter': f'每次視窗完成：達線 → 歸零；未達線 → ＋1',
                     'verdict': '照常判定',
                     'exit': f'counter ≥ {RULES["kill_switch_periods"]} → 轉 OPEN（記觸發日）'},
                    {'id': 'OPEN', 'label': 'OPEN（停止新進場）',
                     'entries': '禁止新進場',
                     'counter': '凍結（不累加、不歸零）',
                     'verdict': '不判定（OPEN 期間的視窗不是「策略表現」的證據）',
                     'exit': f'冷卻 {RULES["circuit_cooldown_days"]} 個交易日滿 → 轉 HALF-OPEN'},
                    {'id': 'HALF-OPEN', 'label': 'HALF-OPEN（重新嘗試）',
                     'entries': '恢復新進場',
                     'counter': '歸零（給一次全新的試用期）',
                     'verdict': f'先累積 {RULES["survive_window"]} 個新交易日的暖身期（讓視窗不含空倉日），之後才開始判定',
                     'exit': f'counter 再累積到 {RULES["kill_switch_periods"]} → 回 OPEN（冷卻重新計時）'},
                ],
                'verdict_line': (f'滾動 {RULES["survive_window"]} 個交易日：淨報酬 > 0 且超額 > 0 '
                                 f'且回撤 < 容許（AIV1 25%／AIV2 40%）；'
                                 f'每 {RULES["survive_window"]} 個交易日完成一個視窗、判定一次'),
                'old_defect': ('舊版實作（純計數器）在帳戶部位全部出場後會陷入死鎖——空帳戶的報酬恆為 0、'
                               '`net > 0` 永不成立、視窗永不通過、計數器永不歸零 → 帳戶會永久停止交易。'
                               '實測：2024 熱計數器情境 242／242 天全被擋、報酬 0.00%、0 筆買進。'
                               'AIV2 已改成熔斷器＋半開，不會再死鎖。'),
                'old_defect_hard': ('<strong>kill switch 的「保護」在舊版其實是「帳戶死亡」</strong>：'
                                    '空帳戶的報酬恆為 0，而達線需要 net&gt;0 → 永不達線 → 永不恢復 → '
                                    '帳戶永久停止交易。'
                                    '熔斷器修正後帳戶會真的重新進場，而<strong>真實的策略結果是負的</strong>'
                                    '（2024 −15.32%～−56.49%）。'
                                    '<strong>規則文字與實作不一致的期間（2026-11-26 之前）產生的所有 '
                                    'kill switch 數字都不可信</strong>——包括那些「kill switch 把 −20% '
                                    '救成 −0.33%」的說法：那個 −0.33% 是帳戶假死造成的幻覺，'
                                    '不是策略賺到。'),
                'disclosure': ('熔斷器只決定「何時恢復進場」，不放寬判定線，也不讓帳本變綠；'
                               '判定線仍是 R9 原文。'),
                'measured_2024': ('2026-11-26 獨立量測（熱計數器：規則自 2023-01-02 起跑、量 2024 這一段；'
                                  '母體 CLEAN - price only）：'
                                  '<strong>舊版 242／242 天全被擋、報酬 0.00%、0 曝險、0 筆買進</strong>'
                                  '（死鎖；可交易天數占比 0%）。'
                                  '<strong>新版買進 209／300／241／800 筆、曝險 63.5%～80.1%、'
                                  '報酬 −41.91%／−20.88%／−15.32%／−56.49%</strong>'
                                  '（可交易天數占比 87.5%～91.7%、半開 4～6 次、判定視窗 21～22 個）。'
                                  '→ 死鎖解開了，數字變難看，但那才是真實的策略結果。'
                                  '<strong>2026-11-26（D043）修正前</strong>，同一個母體上新版只讓帳戶在 '
                                  '17～27% 的日子可交易（半開後視窗仍含空倉日、立刻又被擋回去）；'
                                  '<strong>加入「半開後 20 個新交易日的暖身期」＋「counter 的單位改成視窗」'
                                  '之後，可交易天數占比回到 87.5%～91.7%</strong>。'
                                  '<strong>2026-11-28 用乾淨價格重測同一套母體定義</strong>'
                                  '（同一個進場池規則、同一段 2024 regime、同一個引擎與口徑；'
                                  '但母體的組成也會跟著變——同一個量測窗'
                                  '（2023-01-02～2024-12-31）的進場池中位規模，'
                                  '資料庫母體 382、乾淨母體 406，'
                                  '→ 差異不只來自價格，也來自錯價改變了哪些股票進得去）：'
                                  '新版熔斷器 A −35.37%／B −14.33%／D −63.39%'
                                  '（kill OFF 分別 −34.29%／−16.32%／−66.45%），'
                                  '舊版純計數器仍然是 242／242 天全被擋、報酬 0.00%、0 筆買進'
                                  '→ <strong>死鎖是舊版實作的性質，熔斷器本身不死鎖</strong>。'),
            },
        },
        'breaker_regime_evidence': {
            'measured_at': '2026-11-28',
            'engine': '現行引擎（src/ai_ledger.py，kill_switch=counter 熔斷器）',
            'mother_population_class': 'CLEAN - price only（本機 FinMind 乾淨價格快取）',
            'rule': ('BROAD-POOL（e240>0 且 e60<0）＋ 每個準則取前 6 檔、每日重挑、等權、'
                     '300 萬口徑、同一個引擎、同一個基準、同一個曝險配對市場'),
            'anchor': ('量測機器忠實性：同一支腳本改用資料庫價格跑 2024 熱計數器母體，'
                       '重現頁面已公布的 −41.91%／−20.88%／−15.32%／−56.49%，'
                       '以及「舊版 242／242 天全被擋、報酬 0.00%、0 筆買進」'),
            'regimes': [
                {
                    'regime': '2020-01-02..2020-06-30（多頭）',
                    'sessions': 116, 'market': 0.033488, 'pool_size_median': 275,
                    'rows': [
                        {'criterion': 'A：240 日報酬 高→低', 'mode': 'kill OFF', 'net': -0.092851, 'xsp': -0.123299, 'exposure': 0.8417, 'buys': 116, 'blocked': 0, 'tradable': 1.0, 'windows': None},
                        {'criterion': 'A：240 日報酬 高→低', 'mode': '熔斷器（現行）', 'net': -0.101279, 'xsp': -0.130403, 'exposure': 0.7842, 'buys': 111, 'blocked': 10, 'tradable': 0.914, 'windows': 5},
                        {'criterion': 'A：240 日報酬 高→低', 'mode': '舊版純計數器', 'net': -0.191087, 'xsp': -0.206268, 'exposure': 0.3422, 'buys': 53, 'blocked': 77, 'tradable': 0.336, 'windows': 96},
                        {'criterion': 'B：60 日報酬 低→高', 'mode': 'kill OFF', 'net': 0.129003, 'xsp': 0.099511, 'exposure': 0.7997, 'buys': 173, 'blocked': 0, 'tradable': 1.0, 'windows': None},
                        {'criterion': 'B：60 日報酬 低→高', 'mode': '熔斷器（現行）', 'net': 0.178472, 'xsp': 0.150276, 'exposure': 0.7466, 'buys': 163, 'blocked': 10, 'tradable': 0.914, 'windows': 5},
                        {'criterion': 'B：60 日報酬 低→高', 'mode': '舊版純計數器', 'net': -0.167462, 'xsp': -0.180457, 'exposure': 0.2873, 'buys': 65, 'blocked': 75, 'tradable': 0.353, 'windows': 96},
                        {'criterion': 'D：240÷|60| 高→低', 'mode': 'kill OFF', 'net': -0.371305, 'xsp': -0.399856, 'exposure': 0.7607, 'buys': 375, 'blocked': 0, 'tradable': 1.0, 'windows': None},
                        {'criterion': 'D：240÷|60| 高→低', 'mode': '熔斷器（現行）', 'net': -0.393098, 'xsp': -0.419872, 'exposure': 0.6924, 'buys': 335, 'blocked': 10, 'tradable': 0.914, 'windows': 5},
                        {'criterion': 'D：240÷|60| 高→低', 'mode': '舊版純計數器', 'net': -0.148760, 'xsp': -0.157673, 'exposure': 0.1906, 'buys': 111, 'blocked': 87, 'tradable': 0.25, 'windows': 96},
                    ],
                },
                {
                    'regime': '2024-01-02..2024-12-31（空頭，控制組）',
                    'sessions': 242, 'market': 0.110858, 'pool_size_median': 406,
                    'rows': [
                        {'criterion': 'A：240 日報酬 高→低', 'mode': 'kill OFF', 'net': -0.342949, 'xsp': -0.437476, 'exposure': 0.8444, 'buys': 246, 'blocked': 0, 'tradable': 1.0, 'windows': None},
                        {'criterion': 'A：240 日報酬 高→低', 'mode': '熔斷器（現行）', 'net': -0.353653, 'xsp': -0.441889, 'exposure': 0.7854, 'buys': 226, 'blocked': 30, 'tradable': 0.876, 'windows': 22},
                        {'criterion': 'A：240 日報酬 高→低', 'mode': '舊版純計數器', 'net': 0.0, 'xsp': 0.0, 'exposure': 0.0, 'buys': 0, 'blocked': 242, 'tradable': 0.0, 'windows': 461},
                        {'criterion': 'B：60 日報酬 低→高', 'mode': 'kill OFF', 'net': -0.163186, 'xsp': -0.255220, 'exposure': 0.8209, 'buys': 328, 'blocked': 0, 'tradable': 1.0, 'windows': None},
                        {'criterion': 'B：60 日報酬 低→高', 'mode': '熔斷器（現行）', 'net': -0.143346, 'xsp': -0.230213, 'exposure': 0.7726, 'buys': 303, 'blocked': 20, 'tradable': 0.917, 'windows': 21},
                        {'criterion': 'B：60 日報酬 低→高', 'mode': '舊版純計數器', 'net': 0.0, 'xsp': 0.0, 'exposure': 0.0, 'buys': 0, 'blocked': 242, 'tradable': 0.0, 'windows': 461},
                        {'criterion': 'D：240÷|60| 高→低', 'mode': 'kill OFF', 'net': -0.664506, 'xsp': -0.745773, 'exposure': 0.7206, 'buys': 919, 'blocked': 0, 'tradable': 1.0, 'windows': None},
                        {'criterion': 'D：240÷|60| 高→低', 'mode': '熔斷器（現行）', 'net': -0.633915, 'xsp': -0.704685, 'exposure': 0.6242, 'buys': 794, 'blocked': 31, 'tradable': 0.872, 'windows': 21},
                        {'criterion': 'D：240÷|60| 高→低', 'mode': '舊版純計數器', 'net': 0.0, 'xsp': 0.0, 'exposure': 0.0, 'buys': 0, 'blocked': 242, 'tradable': 0.0, 'windows': 461},
                    ],
                },
            ],
            'db_2020h1': ('同一段 2020 上半年若改用資料庫價格：BROAD-POOL 的中位規模是 0'
                          '（240 日報酬在該母體 100% 缺值 → 池全空、規則退化成 0 筆交易）'
                          '→ 那個 regime 在資料庫母體上根本量不出來，'
                          '「H3 池 116 天全無訊號」是資料缺陷的後果，不是 2020 年的事實'),
            'note': ('熔斷器相對 kill OFF 的影響在兩個 regime 裡都在 ±5pp 以內，'
                     '而且方向隨 regime 與準則改變：2024 空頭 A −1.07pp／B +1.98pp／D +3.06pp；'
                     '2020 多頭 A −0.84pp／B +4.95pp／D −2.18pp'),
            'caveat': ('這是 2026-11-28 的一次獨立量測（2 個 regime × 3 個價格準則 × 3 種 switch 設定），'
                       '不是每次建頁重算。市值準則在乾淨快取上量不到（沒有 point-in-time 股數），'
                       '所以不列；頁面上其他與市值相關的歷史數字同樣只能當線索。'),
        },
        'execution_grid': {
            'rows': grid_rows,
            'note': grid_note,
            'capital': WALTER_CAPITAL,
        },
        'rule_comparison': {
            'AIV1_FILL-CLOSE': aiv1_close,
            'AIV1_FILL-NEXT-OPEN': aiv1_open,
            'AIV2_FILL-CLOSE': aiv2_close,
            'AIV2_FILL-NEXT-OPEN': aiv2_open,
            'note': ('同一段母體、同一個基準（BENCH-v2）。AIV1→AIV2 改的是 MDD 容許 '
                     f'{POLICIES["AIV1"]["mdd_tolerance"] * 100:.0f}%→{POLICIES["AIV2"]["mdd_tolerance"] * 100:.0f}%'
                     ' 與 kill switch（無→熔斷器，2026-11-26 起實作）；'
                     f'兩版停損都是 −{abs(POLICIES["AIV2"]["stop_loss"]) * 100:.0f}%'
                     '（2026-11-26 第十一輪已由 −20% 改回 −12%，那一輪之前的規則文字與實作不一致）。'
                     'FILL-CLOSE→FILL-NEXT-OPEN 是另一個軸，只改成交價（可執行口徑）。'
                     'FILL-CLOSE 只有整股做得到（收盤集合競賣），零股做得到的是 FILL-NEXT-OPEN。'),
        },
        'walter_account': {
            'capital': WALTER_CAPITAL,
            'positions': RULES['max_positions'],
            'lot_mode': 'odd',
            'fill_model': POLICIES['AIV2']['fill_model'],
            'rule_version': POLICIES['AIV2']['version'],
            'odd_lots': walter,
            'whole_lots': walter_whole,
            'note': ('Walter 的實際帳戶口徑：300 萬、只做零股、每檔 equity/6、次日開盤成交。'
                     '「整股」那一列是同一條規則在「只能整股」限制下的樣子，對照用。'),
            'market_cap_profile': walter_cap_profile,
        },
        'shadow_track': {
            'version': SHADOW_VERSION,
            'market_cap_profile': shadow_cap_profile,
            'random_cap_profile': random_cap,
            'rule': ('進場池＝已發佈精選中「60 日價格報酬為負（e60 < 0）」的 long；'
                     '引擎實作仍是 e240>0 且 e60<0，'
                     '但在這段母體裡兩者完全等價（684 個 pick-days 中 e60<0 且 e240≤0 ＝ 0）'),
            'status': '影子帳：不交易、不進 live，只記錄',
            'metrics': shadow_total,
            'live_metrics': shadow_live_total,
            'rolling': shadow_rolling,
            'summary': shadow_summary,
            'whole_lot_300w': shadow_whole,
            'trades': len(shadow_result['trades']),
            'concentration': shadow_conc,
            'positions': shadow_result['positions'],
            'cash': shadow_result['cash'],
            'equity': shadow_equity,
            'disclosures': [
                f'未驗證：這條規則是 14 個變體裡在同一段資料上挑出來的最大值（in-sample）。',
                f'只有 {shadow_summary["buys"]} 筆買進、{shadow_summary["distinct_names"]} 檔標的、'
                f'平均曝險 {shadow_summary["avg_exposure"]*100:.1f}%。',
                '條件拆解：在這段母體裡 e240>0 從不 binding（每個 e60<0 的精選都同時 e240>0），'
                '所以這條規則實際上只等於「買 60 日價格報酬為負的那一檔」；'
                '單獨用 e240>0 則與隨機無異（曝險配對 −4.12pp）。',
                '**用語**：e60／e240 這兩個欄位名是相容用舊名（excess_return_60d／240d），'
                '實際是「以日曆日計算的原始價格報酬」——未還原權值、未含息、不是相對基準的報酬。'
                '這條規則讀成一句話是「在上升趨勢裡買回檔」：過去 240 個日曆日價格上漲、'
                '但過去 60 個日曆日價格下跌。「超額」只能用在本帳戶對基準市場的比較上。',
                '對照組的方法：這條規則的進場池比部位名額小，'
                '「打亂順序」會重現規則自己——必須用「每天挑同樣數量的隨機檔」當對照組。',
                f'零股解除了「買不起」的限制（同一條規則在「只能整股」的 300 萬口徑下平均曝險只有 '
                f'{shadow_whole["avg_exposure"]*100:.1f}%），所以「H3 與執行約束互斥」這條結論已經不成立。',
                f'但樣本只有 2026-08～11 一段 {len(shadow_equity)} 個交易日'
                '（其中 8、9 月其實是上漲的），跨 regime 未驗證；'
                '而且成交假設會左右正負號（FILL-CLOSE 與 FILL-NEXT-OPEN 的結果不同）——'
                f'{shadow_conc["closed_trades"]} 筆已平倉交易、前 3 筆貢獻 '
                f'{shadow_conc["top3_share_pct"]}% 的實現損益，這是噪音不是 edge。',
                '**這個影子帳的進場池有一段建在壞掉的特徵值上**：'
                '2026-08-31 那一場發佈的 24 檔精選，整欄都是佔位值'
                '（e60 與 e240 全部 0.000000、market_cap 是 0、score 恆為 99.0000）；'
                '2026-09-01 與 09-02 兩場帶的則是 <strong>2026-09-04 那一場的價格與特徵值</strong>'
                '（逐檔比對：24 檔中 23 檔的 close_at_pick 等於資料庫 09-04 的收盤價，'
                '所以兩場的 e240 逐位相同）。'
                '2026-11-28 的獨立量測（窗口固定在 2026-08-12～2026-11-27）：'
                '把早期場次的特徵值換成今天的定義（日曆日 240／60 日、端點價格取獨立血緣的真實收盤）重算，'
                '影子帳淨報酬是 **−4.34%**（<strong>同一個窗口、同一個成交價口徑</strong>未重算前是 −0.92%，'
                '差 **−3.42pp**）、相對存款是 **−4.82pp**（同一個窗口未重算前 −1.40pp）——'
                '**兩者的判定都是「沒有 edge」，所以結論不變，但這個數字本身站不住**。'
                '（第一次量測是在成交價口徑修正之前做的，那組數字是 −4.66%／差 −5.59pp／對存款 −5.14pp；'
                '成交價口徑修正後重測才得到上面這一組——兩個口徑的結論相同：影子帳沒有 edge。）'
                '2026-11-28 的第二次獨立量測（不同方法：用今天的 DB 價格序列重算那三場的特徵值）'
                '<strong>逐位重現同一組數字</strong>，而且補上兩個當時還沒有的答案：'
                '（1）D042 的端點規則（截止日前 30 個交易日內的最近收盤，否則視為缺值）'
                '已在 2026-11-28 實作，而它對已發布的 <strong>1,416 個精選特徵值一個都沒有影響</strong>'
                '（0 個被轉成缺值）→ <strong>這個漂移與 D042 無關，完全來自那三場的壞欄位</strong>；'
                '（2）只把那三場換成重算值、其他一切不動重跑，'
                '<strong>live 帳戶的 97 筆交易、所有指標與判定結果逐項相同</strong>'
                '（live 進場池不看 e60／e240；同一個對照在成交價修正前後各跑一次，'
                '那時是 105 筆、修正後是 97 筆，結論相同）'
                '→ <strong>這條缺陷不影響 Walter 帳戶的數字，只影響影子帳這條研究軌</strong>。'
                '修正方式（帳本用自己的價格序列重算特徵值、或用今天的 DB 重寫那三場的已發布列）尚未執行，等規則決定。',
            ],
        },
        'signal_stats': signal_stats,
        'extra_stats': extra_stats,
        'final_verdict': final_verdict,
        'entry_rule_status': _entry_rule_status(extra_stats),
        'equity': equity,
        'benchmark': benchmark,
        'trades': result['trades'],
        'positions': result['positions'],
        'cash': result['cash'],
        'sessions_available': len(published_dates),
    }
    payload['live_segment'] = live_segment
    payload['verdict_codes'] = _verdict_codes(payload, extra_stats)
    return payload


def _history_files_vs_today(equity: list) -> dict:
    """Compare the append-only live history files with today's recomputation.

    The live history is written once per session and never rewritten, so a file
    written before a rule change keeps the equity that was published that day.
    The page has to say which files are behind and by how much.  Naming the
    dates in prose would go stale as soon as the next session writes a file,
    so the comparison is measured here and printed from the measurement.

    The canonical history directory is the published one (`public/data/
    ai-ledger-history/`); that is where the page is published and where the
    files live.
    """
    curve = {p.get('date'): p.get('equity') for p in (equity or [])}
    hist_dir = ps.PUBLIC / 'data' / HISTORY_DIR
    rows = []
    try:
        paths = sorted(hist_dir.glob('*.json'))
    except OSError:
        paths = []
    for path in paths:
        try:
            data = ps.read_json(path)
        except (OSError, ValueError):
            continue
        day = str(data.get('date') or path.stem)
        points = data.get('equity') or []
        published = points[-1].get('equity') if points else None
        today = curve.get(day)
        if published is None or today is None:
            continue
        rows.append({'date': day,
                     'published_equity': float(published),
                     'today_equity': float(today),
                     'delta': float(today) - float(published),
                     'rule_version': str(data.get('rule_version') or '')})
    return {'rows': rows,
            'stale': [r for r in rows if abs(r['delta']) > 0.005],
            'directory': 'public/data/' + HISTORY_DIR}


def _second_source_state(cur, window_dates: list) -> dict:
    """Measure the independent import line against the live window.

    `daily_data` is the second lineage: the legacy table that the nightly
    rewrites at 23:30 from `daily_data2_full` (sync_legacy_tables.py).  It is
    the only thing that could cross-check the live record's fills without
    paying for an API, so the page has to say what it actually holds - and it
    used to say it by naming a date ("the last priced day is 2026-09-01") and
    a row count.  Both were true when they were written, and both are
    rewritten every night, so a named date is false within hours of the
    publication.

    The measurement is a point-in-time reading of a table that keeps moving,
    so the page states when it was taken.  `MAX(Date) WHERE Close > 0` scans
    10.5M rows (~50s); the index on Date makes the descending lookup 1.2s,
    which is what the nightly can afford.
    """
    rows = []
    for day in window_dates:
        cur.execute("""SELECT COUNT(*) AS n,
                              SUM(CASE WHEN Close IS NOT NULL AND Close > 0 THEN 1 ELSE 0 END) AS priced
                       FROM daily_data WHERE Date = %s""", (day,))
        r = cur.fetchone()
        n = int(r['n'] or 0)
        priced = int(r['priced'] or 0)
        rows.append({'date': day, 'rows': n, 'priced': priced, 'unpriced': n - priced})
    cur.execute("""SELECT Date FROM daily_data
                   WHERE Close IS NOT NULL AND Close > 0
                   ORDER BY Date DESC LIMIT 1""")
    last = cur.fetchone()
    priced_dates = [r['date'] for r in rows if r['priced'] > 0]
    return {
        'table': 'daily_data',
        'last_priced_date': str(last['Date'])[:10] if last else '',
        'window_dates': len(rows),
        'window_rows_total': sum(r['rows'] for r in rows),
        'window_priced_dates': len(priced_dates),
        'window_priced_date_list': priced_dates,
        'window': rows,
        'cross_checkable': bool(priced_dates),
    }


def _second_source_row(ss: dict) -> str:
    """Row 14, derived from the measurement - no date is named in the source.

    The headline follows the measurement: if the live window has days with a
    price on the second lineage, the claim "there is no second source" is
    false, so it cannot be printed.
    """
    if not ss:
        return '<strong>（本次建頁沒有量到第二來源：live 窗是空的。）</strong>'
    last = ss.get('last_priced_date') or '（沒有任何一天有價）'
    priced_dates = ss.get('window_priced_date_list') or []
    all_days = [r.get('date') for r in (ss.get('window') or [])]
    window_days = ss.get('window_dates') or 0
    window_priced = ss.get('window_priced_dates') or 0
    measured_at = ss.get('measured_at') or ''
    if priced_dates:
        headline = (f'<strong>live 段有 {window_priced} 天可以在第二來源上交叉驗證，'
                    f'其餘 {window_days - window_priced} 天不行</strong>')
        unpriced_dates = [r['date'] for r in (ss.get('window') or [])
                          if not (r.get('priced') or 0)]
        detail = (f'live 窗有價的日期：<strong>{"、".join(priced_dates)}</strong>；'
                  f'沒有價的日期：<strong>{"、".join(unpriced_dates) or "無"}</strong>'
                  f'（live 窗 {window_days} 天、合計 {ss.get("window_rows_total"):,} 列）')
        closing = ('沒有第二來源的那些天，live 記錄仍然<strong>無法自證</strong>。')
    else:
        headline = '<strong>live 段的價格沒有離線第二來源可以交叉驗證</strong>'
        detail = (f'live 窗的 <strong>{window_days}</strong> 個發布日'
                  f'（<strong>{"、".join(all_days) or "無"}</strong>；'
                  f'合計 {ss.get("window_rows_total"):,} 列）在這條線上'
                  '<strong>沒有任何一列有價</strong>')
        closing = ('live 記錄要雙來源驗證必須現抓 API，'
                   '這是這本帳目前<strong>無法自證</strong>的部分。')
    return (f'{headline}：'
            f'另一條匯入線 <code>daily_data</code> 的最後有價日'
            f'（<strong>{measured_at}</strong> 建頁時量測）是 <strong>{last}</strong>；'
            f'{detail}。'
            '（這張表每晚 23:30 會被 <code>sync_legacy_tables.py</code> 用 '
            '<code>daily_data2_full</code> 重寫，所以這個讀數只代表建頁當下，'
            f'不是這張表的永久狀態；{closing}）')


def _check_second_source(ss: dict, build_date) -> None:
    """The second-source invariants, as its own function so they can be tested.

    Every count the page prints has to add up, and the summary has to agree
    with the days it summarises - otherwise the page would print a day it
    never measured.  A wrong disclosure here is a wrong disclosure, not a
    cosmetic one: it is the sentence that says whether the live record can be
    cross-checked at all.
    """
    window = ss.get('window') or []
    for row in window:
        if (row.get('priced') or 0) + (row.get('unpriced') or 0) != row.get('rows'):
            raise RenderAssertionError(
                f'second_source.window.{row.get("date")}: priced({row.get("priced")}) + '
                f'unpriced({row.get("unpriced")}) != rows({row.get("rows")})')
    priced_days = [r for r in window if (r.get('priced') or 0) > 0]
    if ss.get('window_priced_dates') != len(priced_days):
        raise RenderAssertionError(
            f'second_source.window_priced_dates({ss.get("window_priced_dates")}) is not '
            f'the {len(priced_days)} measured day(s) with a price')
    if ss.get('window_dates') != len(window):
        raise RenderAssertionError(
            f'second_source.window_dates({ss.get("window_dates")}) is not the '
            f'{len(window)} measured day(s)')
    if (ss.get('window_rows_total') or 0) != sum((r.get('rows') or 0) for r in window):
        raise RenderAssertionError(
            'second_source.window_rows_total does not match the measured rows')
    if bool(ss.get('cross_checkable')) != bool(priced_days):
        raise RenderAssertionError(
            'second_source.cross_checkable does not match the measured window')
    if ss.get('measured_at') and ss.get('measured_at') != build_date:
        raise RenderAssertionError(
            f'second_source.measured_at({ss.get("measured_at")}) is not the build '
            f'date({build_date})')


def _shadow_concentration(shadow_result: dict) -> dict:
    """How concentrated the shadow track's realised P&L is.

    The claim is "the realised P&L is a few trades, so it is noise, not an
    edge".  It was written as two numbers in prose, and both of them move:
    the shadow sample grows with every published session, so the closed-trade
    count changes, and a price correction changes the fills.  Measured here,
    from the shadow replay the build already ran.
    """
    trades = shadow_result.get('trades') or []
    pnl = [float(t.get('pnl') or 0.0) for t in trades
           if str(t.get('action') or '').lower() in ('sell', 'close')
           and t.get('pnl') is not None]
    total = sum(pnl)
    top3 = sum(sorted(pnl, reverse=True)[:3])
    return {
        'trades': len(trades),
        'closed_trades': len(pnl),
        'realised_total': round(total, 2),
        'top3': round(top3, 2),
        'top3_share_pct': (round(100.0 * abs(top3) / abs(total), 1)
                           if total else None),
    }


def _session_before(sessions: list, date: str):
    """The last session strictly before `date`; None when there is none."""
    i = bisect.bisect_left(sessions, date)
    return sessions[i - 1] if i > 0 else None


def _check_valuation_sample_bounds(payload: dict):
    """Row 13's sample can never exceed the engine's own held-position count.

    The nested checks on the sample's own fields are satisfied by a padded
    definition as well - the draft that treated every trade as a position
    (3,220 days) passed all of them - so the sample is also tied to the
    replay the page prints in row 8: the engine marks a position to market
    after it trades, so it never held a position on the session a sell filled
    on, and the sample must not count that session either.
    """
    for track in ('account', 'shadow'):
        vs = (payload.get('valuation_sample') or {}).get(track) or {}
        days = vs.get('position_days')
        if days is None:
            continue
        curve = (payload.get('equity') if track == 'account'
                 else (payload.get('shadow_track') or {}).get('equity')) or []
        engine_days = sum(int(p.get('positions') or 0) for p in curve)
        if engine_days and days > engine_days:
            raise RenderAssertionError(
                f'valuation_sample.{track}: position_days({days}) is above the '
                f"engine's own mark-to-market count({engine_days}) - the sample "
                f'counts sessions the engine never held the position for')


def _valuation_sample(trades: list, sessions: list, closes: dict) -> dict:
    """How many chances the valuation fallback had, and how many it lost.

    The fallback marks a position to market with its entry price when the
    database has no close for that ticker on that session.  Every session a
    position was held is one chance, so the sample is one interval per
    position: from its entry to its exit.

    An earlier draft of this page quoted 3,220 "position x trading day"
    pairs.  That count took every trade - buys and sells alike - as a
    position that was held until the end of the sample, so the days after
    a position was sold were counted again and again: 2,788 of the 3,220
    pairs were never held days at all.  The label said one thing and the
    count said another, and the count drifted with the sample.  It is
    measured here instead, and so is the answer it supports: if a
    position-day has no close, the fallback fired.

    The live split is by session, not by entry: a position opened before
    live_start and still held inside the live window is a live
    position-day.

    The last held session of a closed interval is the session BEFORE the
    one the sell filled on.  The engine sells first and marks to market
    after, so on the session a position is closed it is already gone and
    the valuation fallback never gets a chance there.  Counting that
    session inflated the sample by one day per closed position - 46 days
    on the live account - and the page then contradicted itself: row 8
    counts the positions the engine actually held (386) while row 13
    claimed 432.  It is the same quantity, so the two have to agree.
    """
    session_list = [str(s) for s in (sessions or [])]
    queues = {}
    intervals = []
    for t in trades or []:
        action = str(t.get('action') or '').lower()
        ticker, trade_date = t.get('ticker'), t.get('date')
        if not ticker or not trade_date:
            continue
        if action == 'buy':
            queues.setdefault(ticker, []).append(trade_date)
        elif action == 'sell':
            queue = queues.get(ticker) or []
            if queue:
                intervals.append((ticker, queue.pop(0),
                                  _session_before(session_list, trade_date)))
    last = session_list[-1] if session_list else None
    for ticker, queue in queues.items():
        for entry in queue:
            intervals.append((ticker, entry, last))

    total = missing = 0
    live_total = live_missing = 0
    live_positions = 0
    examples = []
    for ticker, entry, exit_date in intervals:
        if exit_date is None:
            continue
        held_live = False
        for d in session_list:
            if d < entry:
                continue
            if d > exit_date:
                break
            total += 1
            live = d >= LIVE_START
            if live:
                live_total += 1
                held_live = True
            if not closes.get((ticker, d)):
                missing += 1
                if live:
                    live_missing += 1
                if len(examples) < 5:
                    examples.append({'ticker': ticker, 'date': d})
        if held_live:
            live_positions += 1
    return {
        'positions': len(intervals),
        'position_days': total,
        'without_close': missing,
        'live_positions': live_positions,
        'live_position_days': live_total,
        'live_without_close': live_missing,
        'examples': examples,
    }


def _valuation_row(sample: dict) -> str:
    """Row 13, derived from the measurement - headline included."""
    sample = sample or {}
    account = sample.get('account') or {}
    shadow = sample.get('shadow') or {}
    if not account:
        return '<strong>（本次建頁沒有量到估值後備的樣本。）</strong>'
    total = account.get('position_days') or 0
    positions = account.get('positions') or 0
    missing = account.get('without_close') or 0
    live_total = account.get('live_position_days') or 0
    live_missing = account.get('live_without_close') or 0
    s_total = shadow.get('position_days') or 0
    s_positions = shadow.get('positions') or 0
    s_missing = shadow.get('without_close') or 0
    missing_all = missing + s_missing
    if missing_all:
        headline = f'<strong>價格後備只有一種，而且被用到 {missing_all} 次</strong>'
        verdict = f'live 帳戶 {missing} 次、影子帳 {s_missing} 次'
    else:
        headline = '<strong>價格後備只有一種，而且從沒被用到</strong>'
        verdict = '<strong>0 次觸發</strong>'
    if live_total:
        live_note = f'（live 窗的 {live_total} 個「部位×交易日」也是 {live_missing} 次）'
    else:
        live_note = '（live 窗還沒有部位，沒有可觸發的機會）'
    if s_positions:
        shadow_note = (f'影子帳 <strong>{s_total} 個「部位×交易日」'
                       f'（{s_positions} 個部位）</strong>→ <strong>{s_missing} 次</strong>。')
    else:
        shadow_note = '影子帳沒有部位，沒有可觸發的機會。'
    return (f'{headline}：'
            '部位在某一天沒有收盤價時，帳本<strong>以成本價估值</strong>'
            '（不是用顯示欄位、也不是用上一個有效收盤）。'
            f'live 帳戶全樣本 <strong>{total} 個「部位×交易日」（{positions} 個部位）</strong>'
            f'→ {verdict}{live_note}。'
            f'{shadow_note}'
            '<strong>樣本怎麼算的</strong>：一個部位一個區間'
            '（買進→賣出；還沒賣出的算到樣本最後一天），'
            '每一個持有日算一個「部位×交易日」；'
            '<strong>賣出成交那一場不算持有日</strong>'
            '（引擎那場收盤前就把部位移出帳本，估值後備在那場沒有機會）。'
            '成交價則連這條後備都沒有：沒有資料庫價格就不成交（見第 12 列）。')



# ---------------------------------------------------------------------------
# The full-history research numbers (D054, 2026-11-30).
#
# The ledger's own mother population is the published sessions in the database:
# 2026 so far.  The event study, the regime map and the concentration of the
# signal need the rebuilt 2020-2026 history, which does not live in the
# database, so they are read from a committed artifact.  When the artifact is
# missing the page prints "未載入" instead of a number nobody can verify.
#
# The artifact carries the price snapshot it was measured on.  A price repair
# moves those numbers, so the page prints when the measurement was made and
# which price-sanity verdict was in force at the time.
# ---------------------------------------------------------------------------
EXTRA_STATS_PATH = ROOT / 'scripts' / 'ai_ledger_extra_stats.json'
EXTRA_STATS_FALLBACK_PATH = (ROOT / 'scripts' / '_debug'
                               / '_ai_ledger_extra_stats.json')

# The candidate entry rule is NOT in force.  It was measured on the portfolio
# (D052/D053) and it failed the real-money gate (D055), so the live account
# keeps running AIV2.  The sentence that says so is built from the measured
# numbers in the artifact, not typed in here.
AIV3_CANDIDATE = '候選進場規則「依螢幕 long 期分數取前 6」'


def _entry_rule_status(extra) -> str:
    """Why the live account is still on AIV2 - measured, not asserted."""
    gate = extra.get('portfolio_gate') or {}
    verdict = str(gate.get('verdict') or '').upper()
    if verdict == 'REJECTED':
        return ('%s不採用：組合層級最大回撤 %s，真錢門檻是 %s；live 帳戶繼續跑 AIV2。'
                % (AIV3_CANDIDATE, _pct(gate.get('mdd')),
                   _pct(gate.get('mdd_limit'))))
    if verdict == 'PENDING':
        return ('%s正在價格資料修復後重新驗證；沒有通過組合層級門檻前不採用，'
                'live 帳戶繼續跑 AIV2。' % AIV3_CANDIDATE)
    return ('%s尚未通過組合層級門檻，不採用；live 帳戶繼續跑 AIV2。' % AIV3_CANDIDATE)


def _load_extra_stats() -> dict:
    """The research numbers the ledger cannot recompute from the database."""
    for path in (EXTRA_STATS_PATH, EXTRA_STATS_FALLBACK_PATH):
        try:
            with open(path, encoding='utf-8-sig') as fh:
                data = json.load(fh)
        except Exception:
            continue
        return data if isinstance(data, dict) else {}
    return {}


def _avg_positions(equity) -> float | None:
    """The average number of positions actually held, measured from the curve."""
    days = 0
    total = 0
    for point in equity or []:
        count = point.get('positions')
        if isinstance(count, int):
            days += 1
            total += count
    return (total / days) if days else None


def _signal_stats(runs_by_date, published_dates, account_equity,
                  shadow_equity, extra) -> dict:
    """How many names could be bought at all, and how concentrated the signal is.

    Measured, not asserted.  The prose used to carry "66% of the days have no
    signal", which was true of the rebuilt 2020-2026 history and not of the
    ledger's own 2026 population, so the page now prints both numbers with the
    population each one belongs to.
    """
    sessions = len(published_dates)
    with_longs = 0
    mr_empty = 0
    for date in published_dates:
        run = runs_by_date.get(date) or {}
        longs = [p for p in (run.get('picks') or []) if p.get('horizon') == 'long']
        if not longs:
            continue
        with_longs += 1
        if not any(mean_reversion(p) for p in longs):
            mr_empty += 1
    return {
        'published_sessions': sessions,
        'sessions_with_longs': with_longs,
        'mr_empty_sessions': mr_empty,
        'mr_empty_share': (mr_empty / with_longs) if with_longs else None,
        'account_avg_positions': _avg_positions(account_equity),
        'shadow_avg_positions': _avg_positions(shadow_equity),
        'concentration': extra.get('concentration') or {},
        'extra_generated_at': extra.get('generated_at'),
        'extra_price_snapshot': extra.get('price_snapshot'),
        'extra_sanity_verdict': extra.get('price_sanity_verdict'),
    }


def _verdict_lines(account, live, shadow, signal_stats, extra,
                   live_segment=None, shadow_conc=None) -> list[dict]:
    """What the page says first: one fact per line (D055 / D058).

    The wording is fixed by the decision log.  Every number in it is measured
    and interpolated from the committed artifact; a fact the artifact does not
    carry is left out rather than guessed at.
    """
    lines = []
    facts = extra.get('verdict_facts') or {}

    def add(cls, text):
        lines.append({'cls': cls, 'text': text})

    add('bad', '❌ 這套系統目前不建議以真錢跟隨。')

    if facts.get('tail_trimmed_mean') is not None:
        median = facts.get('tail_median')
        median_text = ('；中位數 %s 本身就是負的' % _pp(median)
                       if median is not None and median < 0 else '')
        live_corr = ((extra.get('tail_t_correction') or {}).get('live_rule') or {})
        add('bad',
            '❌ 現行進場規則沒有統計優勢：把前瞻報酬分布修剪尾端（去掉前 1%% 事件）後，'
            '%s 日前瞻超額 %s（對%s，樸素 t=%s）%s，正均值有 %s%% 由尾端貢獻。%s'
            % (facts.get('tail_horizon'),
               _pp(facts['tail_trimmed_mean']),
               facts.get('tail_benchmark') or '台股指數',
               ('%.2f' % float(facts['tail_t'])) if facts.get('tail_t') is not None
               else '—',
               median_text,
               round((facts.get('tail_top1_share') or 0) * 100),
               _tail_correction_text(live_corr)))
    if facts.get('risk_combinations'):
        add('bad',
            '❌ 風險結構過不了門檻：進場規則 × 持有期 × 曝險 × 市場風險關閉共 %s 種組合，'
            '回撤全部落在 %s ～ %s，沒有一種進入 %s 的門檻（最好的一組 %s）。'
            % (_num(facts['risk_combinations']),
               _pct(facts['risk_mdd_best']), _pct(facts['risk_mdd_worst']),
               _pct(facts.get('risk_limit')), _pct(facts['risk_mdd_best'])))
    pcf = _position_count_facts(extra)
    if pcf.get('rows'):
        e50 = pcf.get('equal50') or {}
        n6 = e50.get('N6') or {}
        n24 = e50.get('N24') or {}
        if n6.get('net') is not None and n24.get('net') is not None:
            add('bad',
                '❌ 部位數不是綁住的那一個：把部位數當成變因的另一組量測'
                '（部位數 × 持有期 × 曝險，市場風險關閉、生產引擎，%s 組）裡'
                '有 %s 組的回撤進了 %s 的門檻，但那 %s 組的曝險只有 %s～%s；'
                '同一個曝險下部位數 6 → 24，回撤 %s → %s、淨報酬 %s → %s。'
                % (_num(pcf['rows']), _num(pcf['inside_25']),
                   _pct(POLICIES['AIV1']['mdd_tolerance']),
                   _num(pcf['inside_25']),
                   _pct(pcf['inside_25_expo_min']), _pct(pcf['inside_25_expo_max']),
                   _pct(n6['mdd']), _pct(n24['mdd']),
                   _pct(n6['net']), _pct(n24['net'])))
        add('bad',
            '❌ 沒有任何一組配置通過：%s 組裡修剪後每筆淨報酬為正的有 %s 組、'
            '每筆中位數為正的有 %s 組；報酬集中在尾端，'
            '最好的 1%% 交易貢獻 %s～%s 的實現損益。'
            % (_num(pcf['rows']), _num(pcf['trimmed_positive']),
               _num(pcf['median_positive']),
               _pctval(pcf['top1_min']), _pctval(pcf['top1_max'])))
    if facts.get('cost_min_annual') is not None:
        gross = facts.get('gross_edge_annual')
        combos = facts.get('risk_combinations')
        if gross is not None and gross < 0:
            add('bad',
                '❌ 摩擦吃光毛邊際：在 %s 種量測組合裡，交易成本約占平均權益 %s～%s／年'
                '（最高的年均 %s 次來回），'
                '而現行規則修剪後的毛邊際本身就是負的（%s／年）——'
                '成本還要再往上扣。'
                % (_num(combos) if combos else '量測',
                   _pct(facts['cost_min_annual']), _pct(facts['cost_max_annual']),
                   round(facts.get('round_trips_per_year') or 0),
                   _pct(gross)))
        else:
            add('bad',
                '❌ 摩擦吃光毛邊際：在 %s 種量測組合裡，交易成本約占平均權益 %s～%s／年'
                '（最高的年均 %s 次來回），修剪後的毛邊際只有約 %s／年。'
                % (_num(combos) if combos else '量測',
                   _pct(facts['cost_min_annual']), _pct(facts['cost_max_annual']),
                   round(facts.get('round_trips_per_year') or 0),
                   _pct(gross)))

    savings = SAVINGS_RATE * 100
    add('info', '🏦 這一頁要對照的線是 5 家銀行 1 年期定存 %.2f%%／年。' % savings)
    if account:
        add('bad' if (account.get('net_return') or 0) < 0 else 'ok',
            '📉 回溯 %s 個交易日（%s～%s）：帳戶軌淨報酬 %s／對等權市場 %s／最大回撤 %s。'
            % (_num(account.get('sessions')), account.get('start_date'),
               account.get('end_date'), _pct(account.get('net_return')),
               _pp(account.get('excess')), _pct(account.get('max_drawdown'))))
        mdd = abs(account.get('max_drawdown') or 0)
        tol1 = POLICIES['AIV1']['mdd_tolerance']
        tol2 = POLICIES['AIV2']['mdd_tolerance']
        if mdd:
            add('bad' if mdd > tol1 else 'warn',
                '❌ 回撤對門檻：帳戶軌的最大回撤 %s，'
                '原始規則（AIV1）的 MDD 容忍是 %s、'
                '現行規則（AIV2）是 %s——對 AIV1 是超標的，對 AIV2 是在門檻內的'
                '（是門檻被放寬的結果，不是風險變小）。'
                % (_pct(account.get('max_drawdown')), _pct(tol1), _pct(tol2)))
    if shadow:
        conc = shadow_conc or {}
        caveat = ''
        if conc.get('top3_share_pct') is not None:
            caveat = ('（研究軌、樣本內挑出，不是前瞻證據：%s 筆平倉裡前 3 筆貢獻 %s 的'
                      '實現損益）'
                      % (_num(conc.get('closed_trades')),
                         _pctval(conc.get('top3_share_pct'))))
        add('warn',
            '📈 回溯同一段母體：影子軌（MR 規則）淨報酬 %s／對等權市場 %s%s。'
            % (_pct(shadow.get('net_return')), _pp(shadow.get('excess')), caveat))
    if live:
        add('bad' if (live.get('net_return') or 0) < 0 else 'ok',
            '🔻 前瞻 live 段 %s 個交易日（%s 起）：淨報酬 %s／對等權市場 %s／最大回撤 %s。'
            % (_num(live.get('sessions')), live.get('start_date'),
               _pct(live.get('net_return')), _pp(live.get('excess')),
               _pct(live.get('max_drawdown'))))
        ls = live_segment or {}
        if ls and not ls.get('trades'):
            add('warn',
                '⚠️ 那 %s 個交易日裡帳戶 0 買 0 賣：這段的前瞻數字是 %s 檔既有部位的被動計價，'
                '不是前瞻交易紀錄 → 可評估性標 %s（不是 PASS），還差 %s 個交易日才滿 %s 場。'
                % (_num(ls.get('sessions')), _num(ls.get('positions_held')),
                   html.escape(str(ls.get('state') or '')),
                   _num(ls.get('sessions_remaining')),
                   _num(ls.get('sessions_required'))))
    share = signal_stats.get('mr_empty_share')
    if share is not None:
        add('warn',
            '⚪ 影子軌零訊號日：%s／%s 個發佈交易日（%.1f%%）沒有任何標的符合進場條件'
            '（帳本自己的母體）。'
            % (_num(signal_stats.get('mr_empty_sessions')),
               _num(signal_stats.get('sessions_with_longs')), share * 100))
    study = extra.get('event_study') or {}
    horizons = study.get('horizons') or []
    peak = next((h for h in horizons if h.get('days') == 20), None)
    if peak:
        years = study.get('by_year') or []
        negative = [y for y in years if (y.get('mean') or 0) < 0]
        signal_corr = ((extra.get('tail_t_correction') or {}).get('event_study') or {})
        add('info',
            '🟡 訊號本身有前瞻超額：%s 日平均 %s（勝率 %s、樸素 t=%s）。%s'
            % (peak.get('days'), _pp(peak.get('mean')),
               _pct(peak.get('hit'), 1), _num(peak.get('t')),
               _tail_correction_text(signal_corr)))
        add('warn',
            '⚠️ 那條訊號 regime 依賴：逐年有 %s 個負年，而且超額會隨持有期衰減。'
            % _num(len(negative)))

    price_verdict = extra.get('price_sanity_verdict')
    if price_verdict == 'PASS':
        add('warn',
            '⚠️ 頁面上的帳戶數字是真的，但它們是量測當時的價格快照（%s）；'
            '而且大部分報酬來自少數尾端事件。'
            % html.escape(str((extra.get('price_snapshot') or {})
                              .get('sanity_generated_at') or '快照時間未載入')))
    else:
        add('warn', '⚠️ 頁面上的帳戶數字是真的，但那些數字是在已知有缺陷的歷史價格資料上算出來的，'
                    '而且大部分報酬來自少數尾端事件。')
    add('warn', '⚠️ 用法：這是研究與前瞻驗證帳，不是投資建議；不要拿它的訊號下真錢單。')
    return lines

def _price_data_row(extra) -> str:
    """Where the price data stands, and which snapshot the numbers came from.

    The research numbers on this page were measured on a price snapshot, and
    a price repair moves them.  The row says which snapshot, it names the
    script whose verdict decides whether a price-based measurement may be
    quoted at all (D055: no forward measurement without a passing price
    sanity check), and it keeps the first edition of that gate on the record
    next to the second one.  The first edition's verdict is not hidden: the
    reason its criteria were changed is itself part of the disclosure.
    """
    verdict = extra.get('price_sanity_verdict') or '未載入'
    snapshot = extra.get('price_snapshot') or {}
    generated = extra.get('generated_at') or '未載入'
    second = extra.get('price_sanity_second_edition') or {}
    first = extra.get('price_sanity_first_edition') or {}
    lines = []
    lines.append('2026-11-30 之前，<code>daily_data2_full</code> 的 2020–2025 含有三類缺陷：'
                 '整列重複凍結（同一檔的整年收盤價都是同一個值）、'
                 'FinMind 當日沒有價格時被複製填進來的假 K 棒、'
                 '以及除權縮放列（整列等比縮放，Close 仍落在 [Low, High] 內，'
                 '所以「Close 超出 Low/High」抓不到）。')
    lines.append('這三類已在 2026-11-30 修復；每一列都先備份、可回滾，'
                 '收據在 <code>_repair_*_receipt_*.json</code>。')
    lines.append('這一頁的研究數字量測於 <code>%s</code>，'
                 '價格健全性判定（第二版，證據式準則）：<strong>%s</strong>'
                 % (html.escape(str(generated)), html.escape(str(verdict))))
    failures = extra.get('price_sanity_failures') or second.get('failures')
    if failures:
        lines.append('未通過的項：%s'
                     % html.escape('；'.join(str(f) for f in failures)))
    if snapshot.get('sanity_generated_at'):
        lines.append('該判定量測於 %s'
                     % html.escape(str(snapshot.get('sanity_generated_at'))))
    lines.append('第一版閘門（<code>scripts/_debug/_price_sanity_check.py</code>）的裁決是 '
                 '<strong>%s</strong>，原樣保留不隱瞞；它的三條準則在真實市場資料上無法滿足'
                 '（把「整年沒有價格」也算成凍結價、把兩個來源的覆蓋缺口算成缺陷、'
                 '把權證的合法跳空與合法除權算成缺陷），'
                 '所以第二版只改失敗條件、偵測器不動，兩版數字並列。'
                 % html.escape(str(first.get('verdict') or '未載入')))
    lines.append('價格健全性檢查沒有通過之前，任何前瞻量測都不成立。')
    unresolved = extra.get('unresolved_outliers') or {}
    repaired = unresolved.get('repaired_rows') or []
    if repaired:
        row = repaired[0]
        written = unresolved.get('repaired_written') or []
        derived = next((w for w in written if w.get('kind') == 'derived'), None)
        derived_text = ''
        if derived:
            derived_text = ('；下一列 %s 被污染的 change_pct（%s）重算回 %s'
                            % (html.escape(str(derived.get('date'))),
                               _pctval(derived.get('was_change_pct')),
                               _pctval(derived.get('change_pct'))))
        holding = unresolved.get('holding_evidence') or {}
        holding_text = ''
        if holding:
            holding_text = ('這一列當時沒有任何部位持有'
                            '（該檔在假 K 棒前後的最近一次選股是 %s 與 %s，中間沒有部位）'
                            % (html.escape(str(holding.get('nearest_pick_before')
                                               or '未載入')),
                               html.escape(str(holding.get('nearest_pick_after')
                                               or '未載入'))))
        lines.append('獨立稽核另外抓到一列單列假 K 棒：<strong>%s %s</strong>'
                     '（血緣 <code>daily_data</code> 該列 close=NULL、volume=0；'
                     'FinMind 對該 session 沒有這個代號的列）→ 已寫成「當日無價格」%s。'
                     '%s所以它<strong>沒有改變任何已發布數字</strong>——修掉的是表裡的錯價，'
                     '以及它一旦被持有就會造成的假停損。'
                     % (html.escape(str(row.get('ticker'))),
                        html.escape(str(row.get('date'))), derived_text, holding_text))
    remaining = unresolved.get('remaining_rows')
    if remaining:
        statuses = unresolved.get('remaining_status') or {}
        days = unresolved.get('market_rows_per_day') or {}
        parts = '；'.join('%s %s 筆' % (html.escape(str(k)), _num(v))
                          for k, v in sorted(statuses.items()))
        day_text = '；'.join('%s 回應 %s 列' % (html.escape(str(k)), _num(v))
                             for k, v in sorted(days.items()))
        lines.append('同一型態還有 <strong>%s 列</strong>沒有被修（%s）：'
                     'FinMind 對那個 session 有回應整個市場的資料（%s），'
                     '但沒有這些「代號」的列 → 它們是產業指數名稱或 ETF，'
                     '不是可交易代號、不在任何進場池、不影響任何已發布數字；'
                     '它們留在表內未修，因為把它們還原成無價格列會動到板塊頁對這批序列的依賴。'
                     % (_num(remaining), parts, day_text))
    return '<br>'.join(lines)


def _spct(value, dash='—') -> str:
    """A signed percentage for the page."""
    if value is None:
        return dash
    return f'{float(value) * 100:+.2f}%'


def _pctval(value, dash='—') -> str:
    """A number that is already a percentage (not a fraction)."""
    if value is None:
        return dash
    return f'{float(value):+.2f}%'


def _tail_correction_text(corr: dict) -> str:
    """The corrected t that belongs to one of the page's two naive t values.

    The page printed a NAIVE t: the 20-session forward windows overlap by 19
    of 20 days, so treating them as independent observations understates the
    standard error.  The corrected value is printed next to the naive one,
    with the method's name and the population it was measured on - a reader
    must never be able to take the naive number for the strength of the claim.

    Every number comes from the artifact's `tail_t_correction` block; a block
    that is not there prints 「未載入」 instead of a guess.
    """
    if not corr:
        return '⚠️ 這個 t 的校正值未載入（母體與方法都沒有量到）。'
    if corr.get('newey_west_t') is None:
        return '⚠️ 這個 t 的校正值未載入。'
    label = corr.get('population_label') or '母體未載入'
    events = corr.get('events_trimmed')
    if events is None:
        events = corr.get('events')
    dates = corr.get('dates')
    if dates is None:
        dates = corr.get('sessions')
    return ('⚠️ 這個 t 是樸素值：%s 場的前瞻窗口彼此重疊 19/20 天，被當成獨立觀察；'
            '同一母體校正後 Newey-West(lag 19) t=%s、非重疊子樣本 t=%s、日期叢聚 t=%s'
            '（母體：%s，%s 筆、%s 個交易日）。'
            % (_num(corr.get('horizon_sessions') or 20),
               ('%.2f' % float(corr['newey_west_t'])),
               ('%.2f' % float(corr['nonoverlap_t']))
               if corr.get('nonoverlap_t') is not None else '—',
               ('%.2f' % float(corr['cluster_robust_t']))
               if corr.get('cluster_robust_t') is not None else '—',
               html.escape(str(label)), _num(events), _num(dates)))


def _exdiv_account_events(tickers, start, end):
    """The account's own ex-dividend events inside its window (read-only).

    It is only needed when the whole database carries events inside the window;
    at the moment it carries none, so this query normally does not run.  A
    failure returns None, and the page then says 未載入 instead of guessing.
    """
    if not tickers or not start or not end:
        return None
    try:
        import db_client as db
        marks = ','.join(['%s'] * len(tickers))
        with db.get_cursor() as cur:
            cur.execute("SELECT Ticker, Date FROM daily_data2_full "
                        "WHERE is_ex_div = 1 AND Ticker IN (%s) "
                        "AND Date BETWEEN %%s AND %%s" % marks,
                        tuple(tickers) + (start, end))
            rows = cur.fetchall()
        return [{'ticker': str(r['Ticker']), 'date': str(r['Date'])} for r in rows]
    except Exception as e:
        print('the account ex-dividend query failed: %s' % e)
        return None


def _exdiv_face_row(extra, payload) -> str:
    """What the unadjusted price series does to the numbers.

    The account's returns are computed on RAW closes
    (db_client.RETURN_DEFINITION = calendar_day_raw_price_return_v1).  On an
    ex-rights session the price steps down by the dividend or the split factor,
    so the series books a loss that never happened - and the rule set stops a
    position at -12%.  The exposure is measured here, not asserted.

    The window is the ACCOUNT's own window, read from the payload, and the
    count inside it is summed from the artifact's per-date table.  The old
    artifact carried a hardcoded 2026-08-12..2026-11-30, so the row went
    stale as soon as the account traded one more session.
    """
    ex = extra.get('exdiv') or {}
    if not ex:
        return ('<strong>除權息偏誤的量測未載入</strong>：帳戶的損益與回撤是用未還原權值的'
                '收盤價計算的，這一點不能省略。')
    universe = ex.get('long_universe') or {}
    table = extra.get('exdiv_event_table') or {}
    counts = table.get('date_counts') or {}
    metrics = payload.get('metrics') or {}
    start = metrics.get('start_date')
    end = metrics.get('end_date')
    lines = []
    lines.append('<strong>帳戶的損益與回撤同樣是用未還原權值的收盤價計算</strong>'
                 '（<code>db_client.RETURN_DEFINITION = '
                 'calendar_day_raw_price_return_v1</code>）：'
                 '除權息日的價格會跳一個還原因子，這個跳空被當成真實跌幅，'
                 '可能觸發 −12% 停損。')
    if start and end and counts:
        inside = sum(int(n) for d, n in counts.items() if start <= str(d) <= end)
        held = {str(t.get('ticker')) for t in (payload.get('trades') or [])
                if t.get('ticker')}
        trades = len(payload.get('trades') or [])
        own_events = None
        if inside == 0:
            own = ('帳戶持有的 %s 檔、%s 筆成交裡，除權息事件是 '
                   '<strong>0 筆</strong>' % (_num(len(held)), _num(trades)))
        else:
            own_events = _exdiv_account_events(sorted(held), start, end)
            if own_events is None:
                own = ('這一段整個資料庫有 <strong>%s 筆</strong>除權息事件，'
                       '帳戶自己的部分<strong>未載入</strong>' % _num(inside))
            else:
                own = ('這一段整個資料庫有 <strong>%s 筆</strong>除權息事件，'
                       '帳戶持有的 %s 檔裡有 <strong>%s 筆</strong>'
                       % (_num(inside), _num(len(held)), _num(len(own_events))))
        lines.append('帳戶可交易窗口（%s～%s，%s 個交易日）：%s；同一段裡'
                     '<strong>整個資料庫的除權息事件是 %s 筆</strong>'
                     '（對照表量測於 %s；'
                     '全庫共 %s 筆、集中在 %s 個日期，最後一筆 %s）。'
                     % (html.escape(str(start)), html.escape(str(end)),
                        _num(metrics.get('sessions')), own, _num(inside),
                        html.escape(str(table.get('measured_at') or '未載入')),
                        _num(table.get('events_total')),
                        _num(table.get('dates_total')),
                        html.escape(str(table.get('date_max') or '未載入'))))
        clean = inside == 0 or (own_events is not None and not own_events)
        if clean:
            lines.append('<strong>→ 帳戶這一段的數字沒有被這個偏誤影響。</strong>')
        else:
            lines.append('→ 這個偏誤在這一段有可能影響帳戶數字，數字如上。')
    else:
        lines.append('<strong>除權息對照表未載入</strong>：這一列無法說明帳戶窗口內'
                     '有沒有除權息事件（數字未載入）。')
    if universe:
        lines.append('研究母體（2020–2026 long-pick）：%s 個除權息事件、%s 檔；'
                     '其中 <strong>%s 筆</strong>的原始報酬落在 %s%% 停損線之外'
                     '（合計 %s，最差 %s）→ 每次都是「帳戶其實沒虧錢卻被停損」。'
                     % (_num(universe.get('events')), _num(universe.get('tickers')),
                        _num(universe.get('stop_events')),
                        _num(ex.get('stop_threshold_pct')),
                        _pctval(universe.get('stop_return_sum_pct')),
                        _pctval(universe.get('worst_raw_pct'))))
    return '<br>'.join(lines)


def _exdiv_discipline_row(extra) -> str:
    """The measurement discipline, and the second price series it asks for.

    D060: a price-based performance number has to be reported on both price
    bases.  The account window has no ex-dividend session at all, so its two
    series are the same series; the research population has 772 of them, and
    the second series is D059's independent measurement - quoted here with its
    source, not recomputed by this page.
    """
    ex = extra.get('exdiv') or {}
    adjusted = ex.get('adjusted_comparison') or {}
    account = ex.get('account_positions') or {}
    lines = []
    lines.append('<strong>量測紀律（D060）</strong>：任何以價格計算的策略績效，'
                 '必須同時報「原始價格」與「還原權值價格」兩組；只報一組視為未通過。')
    if account:
        lines.append('帳戶窗口的兩組相同：除權息事件 %s 筆，沒有要還原的東西。'
                     % _num(account.get('events')))
    rows = adjusted.get('rows') or []
    if rows:
        lines.append('研究母體的第二組（<strong>%s</strong>，%s）：'
                     '同一母體、同一規則、同一交易日，只把價格換成前復權；'
                     '本頁引用該獨立量測，不重算。'
                     % (html.escape(str(adjusted.get('source') or '未載入')),
                        html.escape(str(adjusted.get('measured_at') or '未載入'))))
        for row in rows:
            lines.append('%s：淨值 原始 %s → 還原權值 %s；'
                         'MDD 原始 %s → 還原權值 %s。'
                         % (html.escape(str(row.get('rule') or '')),
                            _spct(row.get('net_raw')), _spct(row.get('net_adjusted')),
                            _pct(row.get('mdd_raw')), _pct(row.get('mdd_adjusted'))))
        benchmark = adjusted.get('benchmark') or {}
        if benchmark.get('return') is not None:
            lines.append('%s：%s。'
                         % (html.escape(str(benchmark.get('label') or '基準')),
                            _spct(benchmark.get('return'))))
        if adjusted.get('reading'):
            lines.append(html.escape(str(adjusted.get('reading'))))
    return '<br>'.join(lines)


def _live_segment_facts(result: dict) -> dict:
    """What the forward (live) segment is actually made of.

    A forward record is evidence only if it contains trades.  This measures
    how many trades the live segment has, where the positions it holds were
    opened, and whether the cash could have funded another position - so the
    page can say whether the live numbers are a trade record or a mark to
    market, instead of leaving the reader to assume the better one.
    """
    equity = result.get('equity') or []
    trades = [t for t in (result.get('trades') or [])
              if (t.get('date') or '') >= LIVE_START]
    entries = [t for t in trades if t.get('action') == 'buy']
    exits = [t for t in trades if t.get('action') == 'sell']
    held = result.get('positions') or {}
    opened_before = {k: v for k, v in held.items()
                     if (v.get('entry_date') or '') < LIVE_START}
    points = [p for p in equity if (p.get('date') or '') >= LIVE_START]
    prev = None
    for p in equity:
        if (p.get('date') or '') < LIVE_START:
            prev = p.get('equity')
    cash = points[-1].get('cash') if points else None
    budget = (prev * RULES['weight']) if prev is not None else None
    required = getattr(vc, 'LIVE_SESSIONS_REQUIRED', 20)
    return {
        'sessions': len(points),
        'start_date': LIVE_START,
        'trades': len(trades),
        'entries': len(entries),
        'exits': len(exits),
        'positions_held': len(held),
        'positions_opened_before_live': len(opened_before),
        'position_entry_dates': sorted({str(v.get('entry_date'))
                                        for v in opened_before.values()}),
        'max_positions': RULES['max_positions'],
        'weight': RULES['weight'],
        'cash': cash,
        'equity_before_live': prev,
        'slot_budget': budget,
        'cash_shortfall': ((budget - cash)
                            if (budget is not None and cash is not None) else None),
        'sessions_required': required,
        'sessions_remaining': max(0, required - len(points)),
        'state': ('NOT_EVALUABLE' if not trades else 'EVALUABLE'),
        'reason': ('the live segment has no trades yet - its numbers are a mark to '
                   'market of positions opened before the segment started'
                   if not trades else ''),
    }


def _verdict_codes(payload: dict, extra_stats: dict) -> dict:
    """The machine verdict, computed from the payload and the artifact.

    The codes are the judgement; the page interpolates them.  Nothing here
    raises on a failing criterion - a criterion that cannot be evaluated is
    NOT_EVALUABLE and a failing one is FAIL.  Only a broken module is fatal,
    and that is deliberate: the module is in the certified source set, so a
    missing one means the release was not built from what was certified.
    """
    out = vc.evaluate(payload, extra_stats)
    out['available'] = True
    out['source'] = 'scripts/ai_verdict_codes.py'
    out['artifact_generated_at'] = extra_stats.get('generated_at')
    out['ledger_nightly_id'] = payload.get('nightly_id')
    out['ledger_date'] = payload.get('date')
    # A criterion whose input is missing is a FAIL, not a crash: the state says
    # so, and the value prints as 'not measured' instead of breaking the page.
    for verdict in (out.get('verdicts') or {}).values():
        if verdict.get('value') is None:
            verdict['value'] = '—'
    return out


def _position_count_facts(extra) -> dict:
    """What the position-count measurement says, derived from the artifact.

    D056/D058/D065 argued about whether the number of positions is what binds
    the rule.  The artifact carries every configuration of the grid; this
    function reads the numbers out of it, so the page interpolates them
    instead of carrying them.  A grid row that is not there is a missing
    measurement, not a zero.
    """
    pc = (extra or {}).get('position_count') or {}
    rows = pc.get('grid_rows') or []
    if not rows:
        return {}
    gates = pc.get('gate_counts') or {}
    inside = [r for r in rows if (r.get('gates') or {}).get('mdd_inside_25')]
    inside_expo = [r.get('achieved_exposure') for r in inside
                   if r.get('achieved_exposure') is not None]
    equal = (pc.get('equal_exposure') or {}).get('E050') or {}
    exits = pc.get('production_exit_mix') or {}
    closed = sum(exits.values())
    dropped = exits.get('dropped_out') or 0
    extremes = pc.get('extremes') or {}
    return {
        'rows': len(rows),
        'population': pc.get('population') or {},
        'sessions': pc.get('long_list_sessions'),
        'long_per_session': pc.get('long_list_per_session'),
        'inside_25': len(inside),
        'inside_25_expo_min': min(inside_expo) if inside_expo else None,
        'inside_25_expo_max': max(inside_expo) if inside_expo else None,
        'trimmed_positive': gates.get('trimmed_trade_mean_positive'),
        'median_positive': gates.get('median_trade_positive'),
        'cagr_beats': gates.get('cagr_beats_savings'),
        'top1_min': extremes.get('top1_contribution_min'),
        'top1_max': extremes.get('top1_contribution_max'),
        'equal50': equal,
        'exits': exits,
        'closed': closed,
        'dropped_out': dropped,
        'dropped_out_share': (dropped / closed) if closed else None,
        'measured_at': pc.get('measured_at'),
        'clip_delta_mdd': ((pc.get('clip_control') or {})
                            .get('delta_raw_minus_clipped') or {}).get('mdd_pp'),
        'clip_delta_net': ((pc.get('clip_control') or {})
                            .get('delta_raw_minus_clipped') or {}).get('net_pp'),
    }


def _position_count_row(payload) -> str:
    """How many positions to hold, measured at equal exposure.

    The measurement is on the production engine, over the research population,
    with the realised per-trade distribution attached to every configuration:
    the fifth measurement rule says a strategy is judged on the returns its
    own trades realised, not on the equity curve they add up to.
    """
    payload = payload or {}
    extra = payload.get('extra_stats') or {}
    facts = _position_count_facts(extra)
    if not facts:
        return ('<strong>部位數的量測未載入</strong>：頁面不引用沒有量過的數字。')
    pc = extra.get('position_count') or {}
    pop = facts.get('population') or {}
    equal = facts.get('equal50') or {}
    n6 = equal.get('N6') or {}
    n12 = equal.get('N12') or {}
    n24 = equal.get('N24') or {}
    sig = payload.get('signal_stats') or {}
    metrics = payload.get('metrics') or {}
    bar = POLICIES['AIV1']['mdd_tolerance']
    lines = []

    lines.append('<strong>部位數不是綁住的那一個</strong>'
                 '（量測於 %s）：生產引擎 <code>src/ai_ledger.py</code> 的 '
                 '<code>simulate()</code>、研究母體 %s 場（%s～%s）、'
                 '修復後未截尾的 <code>daily_data2_full</code>、kill switch 關閉；'
                 '每一組的曝險都是量出來的，不是假設的。'
                 % (html.escape(str(facts.get('measured_at') or '未載入')),
                    _num(pop.get('sessions')), html.escape(str(pop.get('first') or '')),
                    html.escape(str(pop.get('last') or ''))))
    lines.append('這一列跟上面「部位數 N（規則參數）與它的實測離散度」是兩個不同的量測：'
                 '那一個問「N 的效果有沒有超過同池隨機對照」，這一個問「同一個曝險下，'
                 '多持幾檔到底會怎樣」；跟那 16 組的量測也不是同一個網格'
                 '（那一組把部位數固定在 6），數字不能互相引用。')
    lines.append('這一列的母體是研究母體（凍結的已發佈精選，%s 場）；'
                 '頁面上那條帳戶軌的母體是資料庫還留著的 %s 場已發佈場次（%s 起）'
                 '——兩個母體不同，數字不能互換。'
                 % (_num(pop.get('sessions')), _num(sig.get('published_sessions')),
                    html.escape(str(metrics.get('start_date') or ''))))
    lines.append('已發佈的 long 名單每場只有 <strong>%s 檔</strong>'
                 '（%s 場全部都是 %s 檔）→ 部位數往上加，沒有新名單可拿。'
                 % (_num(facts.get('long_per_session')), _num(facts.get('sessions')),
                    _num(facts.get('long_per_session'))))
    lines.append('生產規則是「跌出當日已發佈的名單就賣」：這一組的 %s 筆平倉裡，'
                 '<strong>%s 筆（%s）</strong>是這個原因，'
                 '所以平均只持有 <strong>%s 檔</strong>。'
                 % (_num(facts.get('closed')), _num(facts.get('dropped_out')),
                    _pct(facts.get('dropped_out_share'), 1),
                    ('%.2f' % n24['avg_positions']) if n24.get('avg_positions') is not None
                    else '—'))
    if n6.get('net') is not None and n24.get('net') is not None:
        expo = [v for v in (n6.get('exposure'), n24.get('exposure')) if v is not None]
        lines.append('同一個曝險下（%s～%s）比較寬度：部位數 6 → 淨報酬 %s／回撤 %s；'
                     '部位數 12 → %s／%s；部位數 18（與 24 相同）→ %s／%s。'
                     % (_pct(min(expo)), _pct(max(expo)),
                        _pct(n6.get('net')), _pct(n6.get('mdd')),
                        _pct(n12.get('net')), _pct(n12.get('mdd')),
                        _pct(n24.get('net')), _pct(n24.get('mdd'))))
    lines.append('要把回撤壓進 %s 的門檻，只能把曝險降下來：%s 組進得去的配置，'
                 '曝險只有 %s～%s——那是「少押」，不是「多持幾檔」。'
                 % (_pct(bar), _num(facts.get('inside_25')),
                    _pct(facts.get('inside_25_expo_min')),
                    _pct(facts.get('inside_25_expo_max'))))
    lines.append('但沒有一組通過第五條紀律：%s 組配置裡，'
                 '修剪後每筆淨報酬為正的有 <strong>%s 組</strong>、'
                 '每筆中位數為正的有 <strong>%s 組</strong>。'
                 % (_num(facts.get('rows')), _num(facts.get('trimmed_positive')),
                    _num(facts.get('median_positive'))))
    lines.append('報酬集中在尾端：最好的 1%% 交易貢獻 <strong>%s～%s</strong> 的實現損益'
                 '（超過 100%% 表示其餘的交易合計是虧的）。'
                 % (_pctval(facts.get('top1_min')), _pctval(facts.get('top1_max'))))
    if facts.get('clip_delta_mdd') is not None:
        lines.append('口徑差異不是價格的問題：同一個引擎、同一條規則、同一個曝險，'
                     '只把價格換成 ±30%%／日截尾版，回撤只差 %s、淨報酬只差 %s。'
                     '（另一套掃描用的是自製模擬器，跌出的名單會再留一段才賣，'
                     '持股檔數與曝險都不同，回撤不可直接比較。）'
                     % ('%+.2f 個百分點' % facts['clip_delta_mdd'],
                        '%+.2f 個百分點' % facts['clip_delta_net']))
    return '<br>'.join(lines)


def _live_segment_row(payload) -> str:
    """What the forward segment is made of: trades, or a mark to market.

    The live numbers on this page look like a forward record.  This row says
    whether it is one: how many trades the live segment has, where the
    positions it holds were opened, and whether the cash could have funded
    another position.  A live segment with no trades cannot be evaluated, and
    this row says NOT_EVALUABLE rather than leaving the reader to read a
    mark-to-market number as evidence.
    """
    ls = payload.get('live_segment') or {}
    if not ls:
        return ('<strong>前瞻 live 段的組成未載入</strong>：'
                '頁面不引用沒有量過的數字。')
    lines = []
    lines.append('前瞻 live 段（%s 起，%s 個交易日）到現在：'
                 '<strong>%s 筆成交（%s 買、%s 賣）</strong>。'
                 % (html.escape(str(ls.get('start_date') or '')),
                    _num(ls.get('sessions')), _num(ls.get('trades')),
                    _num(ls.get('entries')), _num(ls.get('exits'))))
    if not ls.get('trades'):
        lines.append('所以頁面上那組前瞻數字是 <strong>%s 檔既有部位的被動計價</strong>，'
                     '不是前瞻交易紀錄 → 依第四條量測紀律，這一段的可評估性是 '
                     '<strong>%s</strong>（不是 PASS）。'
                     % (_num(ls.get('positions_held')),
                        html.escape(str(ls.get('state') or ''))))
    dates = ls.get('position_entry_dates') or []
    held = ls.get('positions_held')
    before_live = ls.get('positions_opened_before_live')
    opened_in_live = None
    if held is not None and before_live is not None:
        opened_in_live = held - before_live
    trades = ls.get('trades') or 0
    parts = []
    if trades:
        # The account traded inside the segment: the positions it holds now
        # are NOT all from before the segment, and the segment did not fail
        # to trade - a paragraph that said it did would contradict the line
        # above it in the same row.
        parts.append('帳戶現在的 %s 檔部位裡，%s 檔是 live 段之前進場的'
                     '（進場日：%s）、%s 檔是 live 段內進場的。'
                     % (_num(held), _num(before_live),
                        html.escape('、'.join(dates)) if dates else '未載入',
                        _num(opened_in_live)))
    else:
        parts.append('帳戶現在的 %s 檔部位全部是 live 段之前進場的（進場日：%s）；'
                     % (_num(held),
                        html.escape('、'.join(dates)) if dates else '未載入'))
    shortfall = ls.get('cash_shortfall')
    if shortfall is None:
        parts.append('現金 %s；等權每檔 %s ＝ %s（不足以再開一檔的金額未載入）。'
                     % (_money(ls.get('cash')), _pct(ls.get('weight')),
                        _money(ls.get('slot_budget'))))
    elif shortfall > 0:
        parts.append('現金 %s 不足以再開一檔（等權每檔 %s ＝ %s，差 %s）。'
                     % (_money(ls.get('cash')), _pct(ls.get('weight')),
                        _money(ls.get('slot_budget')), _money(shortfall)))
    else:
        parts.append('現金 %s，等權每檔 %s ＝ %s（差 %s）：現金足以再開一檔。'
                     % (_money(ls.get('cash')), _pct(ls.get('weight')),
                        _money(ls.get('slot_budget')), _money(shortfall)))
    if not trades:
        parts.append('→ 在有部位出場之前，帳戶不會再開新倉，'
                     '這也是這一段沒有交易的原因。')
    else:
        parts.append('→ 部位數上限 %s 檔，現在持有 %s 檔。'
                     % (_num(ls.get('max_positions')), _num(held)))
    lines.append(''.join(parts))
    lines.append('可評估性：<strong>%s</strong>；還差 %s 個交易日才滿 %s 場'
                 '（滿 %s 場之前，這一段不能被當成前瞻證據）。'
                 % (html.escape(str(ls.get('state') or '')),
                    _num(ls.get('sessions_remaining')),
                    _num(ls.get('sessions_required')),
                    _num(ls.get('sessions_required'))))
    g1b = ((payload.get('verdict_codes') or {}).get('verdicts') or {}).get('G1b')
    if g1b:
        lines.append('機器裁決對「前瞻樣本必須真的有交易」這一條的判定是 '
                     '<strong>%s</strong>（要求 %s，實測 %s 筆平倉）：'
                     'NOT_EVALUABLE 是「還不能評估」，FAIL 是「這一條沒過」，'
                     '兩者都不算通過。'
                     % (html.escape(str(g1b.get('state') or '')),
                        html.escape(str(g1b.get('requirement') or '')),
                        _num(g1b.get('value'))))
    return '<br>'.join(lines)


def _verdict_codes_row(payload) -> str:
    """The machine verdict: PASS / FAIL / NOT_EVALUABLE, generated by the codes.

    Nothing in this row is a hand-written judgement about the codes: every
    cell is interpolated from `scripts/ai_verdict_codes.py`, so the page
    cannot describe a criterion as passed while the code says otherwise.  The
    row also states which data it is about, because a verdict without its
    date is not a verdict anyone can check.
    """
    codes = payload.get('verdict_codes') or {}
    if not codes.get('available'):
        return ('<strong>機器裁決未載入</strong>：%s'
                % html.escape(str(codes.get('reason') or '裁決碼模組不可用')))
    lines = []
    lines.append('<strong>真錢門檻的機器裁決</strong>（由 '
                 '<code>scripts/ai_verdict_codes.py</code> 直接生成）：'
                 '整體 <strong>%s</strong>。'
                 % html.escape(str(codes.get('overall') or '')))
    lines.append('資料時點：ledger nightly_id <code>%s</code>（%s）／'
                 'artifact generated_at <code>%s</code>。'
                 % (html.escape(str(codes.get('ledger_nightly_id') or '未載入')),
                    html.escape(str(codes.get('ledger_date') or '未載入')),
                    html.escape(str(codes.get('artifact_generated_at') or '未載入'))))
    rows = ''
    for code in sorted(codes.get('verdicts') or {}):
        v = codes['verdicts'][code]
        state = str(v.get('state') or '')
        cls = {'PASS': 'ok', 'FAIL': 'bad', 'NOT_EVALUABLE': 'warn'}.get(state, '')
        value = v.get('value')
        value_text = '—' if value is None else html.escape(str(value))
        rows += ('<tr><th class="rowhead">%s</th><td>%s</td>'
                 '<td class="%s"><strong>%s</strong></td>'
                 '<td class="num">%s</td><td class="muted">%s</td></tr>'
                 % (html.escape(str(v.get('code') or '')),
                    html.escape(str(v.get('name') or '')),
                    cls, html.escape(state), value_text,
                    html.escape(str(v.get('decided_by') or ''))))
    lines.append('<table><thead><tr><th class="rowhead">碼</th><th>準則</th>'
                 '<th>狀態</th><th>決定它的數字</th><th>來源</th></tr></thead>'
                 '<tbody>%s</tbody></table>' % rows)
    integrity = codes.get('integrity') or []
    ok = sum(1 for c in integrity if c.get('ok'))
    lines.append('artifact 自我核對 <strong>%s／%s</strong> 通過。'
                 % (_num(ok), _num(len(integrity))))
    lines.append('PASS／FAIL／NOT_EVALUABLE 三態照原樣顯示：'
                 '<strong>NOT_EVALUABLE 是「還不能評估」，不是 PASS</strong>；'
                 '這一列不取代上面的最終判定文字，兩者是同一件事的兩個讀法。')
    return '<br>'.join(lines)


def _live_rule_versions_in_force(payload) -> list[dict]:
    """Which rule versions the live segment ran under, and their MDD limits."""
    versions = payload.get('live_rule_versions') or []
    catalog = payload.get('rule_versions') or {}
    out = []
    for item in versions:
        name = str(item.get('version') or '')
        tol = (catalog.get(name) or {}).get('mdd_tolerance')
        out.append({'version': name, 'from': item.get('from'),
                    'mdd_tolerance': tol})
    return out


def _signal_face_row(payload) -> str:
    """The signal side: how much the rule can offer, and where it concentrates.

    Three measured numbers, each labelled with the population it belongs to:
    the average number of positions the account actually held, the share of
    published days with no signal at all, and how many names the signal
    events fall on.  A rule that fires on a handful of names on a handful of
    days is a different thing from a rule that is broadly available, and the
    page has to say which one this is.
    """
    sig = payload.get('signal_stats') or {}
    conc = sig.get('concentration') or {}
    max_positions = (payload.get('rules') or {}).get('max_positions')
    lines = ['<strong>訊號面：這條規則平均能放幾檔、幾天真的買得到、訊號集中在多少標的上</strong>：']
    if sig.get('account_avg_positions') is not None:
        lines.append('帳戶軌平均部位數 %s（規則上限 %s 檔）'
                     % (_num(sig.get('account_avg_positions')), max_positions))
    if sig.get('shadow_avg_positions') is not None:
        lines.append('影子軌平均部位數 %s（規則上限 %s 檔）'
                     % (_num(sig.get('shadow_avg_positions')), max_positions))
    if sig.get('mr_empty_share') is not None:
        lines.append('影子軌零訊號日 %s／%s 個發佈交易日（%.1f%%，帳本自己的母體）'
                     % (_num(sig.get('mr_empty_sessions')),
                        _num(sig.get('sessions_with_longs')),
                        sig['mr_empty_share'] * 100))
    if conc.get('zero_signal_share') is not None:
        lines.append('全歷史母體零訊號日占比 %.1f%%（母體＝%s，與上一列不是同一個母體，不可混用）'
                     % (conc['zero_signal_share'] * 100,
                        html.escape(str(conc.get('population') or '重建的 2020-2026'))))
    if conc.get('events') is not None:
        lines.append('全歷史訊號事件 %s 個，涉及 %s 檔標的，前 10 檔占 %.1f%%'
                     % (_num(conc.get('events')), _num(conc.get('tickers')),
                        (conc.get('top10_share') or 0) * 100))
    if len(lines) == 1:
        return '訊號面：未載入。'
    return '<br>'.join(lines)


def _risk_face_row(payload) -> str:
    """The risk side: the drawdown, the threshold it is measured against, and
    the part of the sample where the 130% maintenance rule could not fire.

    The live account's drawdown is the number Walter would have felt.  The
    threshold it is compared against changed with the rule version, and one
    of the exit rules had no data for most of the rebuild, so all three have
    to be on the same line.
    """
    live = payload.get('live_metrics') or {}
    facts = (payload.get('extra_stats') or {}).get('verdict_facts') or {}
    versions = _live_rule_versions_in_force(payload)
    cov = payload.get('maintenance_coverage') or {}
    lines = ['<strong>風險面：live 帳戶的回撤，和它被拿來比的門檻</strong>：']
    if live.get('max_drawdown') is not None:
        lines.append('live 段（%s 起，%s 個交易日）最大回撤 %s'
                     % (live.get('start_date'), _num(live.get('sessions')),
                        _pct(live.get('max_drawdown'))))
    if versions:
        lines.append('live 段跨越的規則版本與 MDD 容忍：%s'
                     % '、'.join('%s（%s 起，容忍 %s）'
                                 % (v['version'], v.get('from'),
                                    _pct(v['mdd_tolerance']))
                                 for v in versions))
        worst = min((v['mdd_tolerance'] for v in versions
                     if v.get('mdd_tolerance') is not None), default=None)
        if worst is not None and live.get('max_drawdown') is not None:
            over = abs(live['max_drawdown']) > worst
            lines.append('→ 對 %s 的門檻%s，對 %s 的門檻%s'
                         % (_pct(worst),
                            '是超標的' if over else '是在內的',
                            _pct(max((v['mdd_tolerance'] for v in versions
                                      if v.get('mdd_tolerance') is not None),
                                     default=worst)),
                            '是在內的' if not over else '是超標的'))
    if facts.get('risk_combinations'):
        lines.append('組合層級：進場規則 × 持有期 × 曝險 × 市場風險關閉共 %s 種組合，'
                     '回撤全部落在 %s ～ %s，沒有一種進入 %s 的門檻（最好的一組 %s）'
                     % (_num(facts['risk_combinations']),
                        _pct(facts.get('risk_mdd_best')),
                        _pct(facts.get('risk_mdd_worst')),
                        _pct(facts.get('risk_limit')),
                        _pct(facts.get('risk_mdd_best'))))
    if cov.get('table_first_date'):
        lines.append('維持率規則（破 %s%%）的資料只覆蓋 %s ～ %s（%s 個交易日），'
                     '帳戶母體 %s 個發佈交易日裡有 %s 個在覆蓋範圍內'
                     % (_num(cov.get('hard_rule_pct')),
                        cov.get('table_first_date'), cov.get('table_last_date'),
                        _num(cov.get('table_days')),
                        _num(cov.get('account_sessions')),
                        _num(cov.get('covered_sessions'))))
        lines.append('→ 覆蓋範圍之前的期間，這一條出場規則從未被實測；'
                     '那些期間的回撤數字是在沒有這一條規則的情況下算出來的')
    if len(lines) == 1:
        return '風險面：未載入。'
    return '<br>'.join(lines)


def _cost_face_row(payload) -> str:
    """The cost side: what friction takes, against the gross edge that is left.

    Both numbers come from the same measurement, so they can be put next to
    each other: a gross edge smaller than the cost is a net loss by
    construction, and the page says so instead of leaving the reader to do
    the subtraction.
    """
    facts = (payload.get('extra_stats') or {}).get('verdict_facts') or {}
    lines = ['<strong>成本面：交易成本吃掉多少，修剪後還剩多少毛邊際</strong>：']
    if facts.get('cost_min_annual') is not None:
        lines.append('交易成本約占平均權益 %s ～ %s／年（跨全部量測組合的範圍）'
                     % (_pct(facts.get('cost_min_annual')),
                        _pct(facts.get('cost_max_annual'))))
    if facts.get('round_trips_per_year') is not None:
        lines.append('年均來回 %s 次（最少 %s 次）'
                     % (_num(facts.get('round_trips_per_year')),
                        _num(facts.get('round_trips_per_year_min'))))
    if facts.get('gross_edge_annual') is not None:
        gross = facts['gross_edge_annual']
        lines.append('修剪尾端後的毛邊際約 %s／年%s'
                     % (_pct(gross),
                        '（負的：規則在扣掉尾端事件之後本身就沒有正邊際）'
                        if gross < 0 else ''))
    if (facts.get('cost_min_annual') is not None
            and facts.get('gross_edge_annual') is not None):
        if facts['gross_edge_annual'] < facts['cost_min_annual']:
            lines.append('→ 毛邊際小於成本，淨額必然為負；'
                         '這一條不是估計，是同一組量測裡的兩個數相減')
        else:
            lines.append('→ 毛邊際大於成本下限，差額是這一條規則的全部空間')
    if len(lines) == 1:
        return '成本面：未載入。'
    return '<br>'.join(lines)


def _position_profile(equity: list) -> dict:
    """How many positions the account actually held, and how much sat in cash.

    The ledger says "at most 6, equal weight"; the page has to say what
    actually happened instead.  Both numbers used to be written in prose, so
    they drifted: the sample grows with every published session (the old text
    said 70 trading days when the sample was 72), and the account's fills and
    equity change whenever a price is corrected.  Both are measured here,
    from the equity curve the build already has.
    """
    by_count = {}
    cash_by_count = {}
    for point in equity or []:
        count = point.get('positions')
        if not isinstance(count, int):
            continue
        by_count[count] = by_count.get(count, 0) + 1
        eq, cash = point.get('equity'), point.get('cash')
        if eq and cash is not None and float(eq) > 0:
            pct = 100.0 * float(cash) / float(eq)
            cash_by_count.setdefault(count, []).append(pct)
    if not by_count:
        return {}
    # ties go to the smaller count: the days that hold fewer positions are the
    # days the idle cash shows up on, and that is what this disclosure is about
    common = max(sorted(by_count.items()), key=lambda kv: kv[1])

    def band(count):
        values = sorted(cash_by_count.get(count) or [])
        if not values:
            return None
        return {'min': round(values[0], 2),
                'median': round(values[len(values) // 2], 2),
                'max': round(values[-1], 2)}

    return {
        'days': sum(by_count.values()),
        'by_count': {str(k): v for k, v in sorted(by_count.items())},
        'most_common_count': common[0],
        'most_common_days': common[1],
        'idle_cash_by_count': {str(k): band(k) for k in sorted(cash_by_count)},
    }


def _position_row(profile: dict) -> str:
    """Row 1, derived from the measurement."""
    if not profile:
        return '<strong>（本次建頁沒有量到部位分布。）</strong>'
    total = profile.get('days') or 0
    common = profile.get('most_common_count')
    days = profile.get('most_common_days') or 0
    band = (profile.get('idle_cash_by_count') or {}).get(str(common)) or {}
    dist = '、'.join('%s 檔 %s 天' % (count, n)
                     for count, n in (profile.get('by_count') or {}).items())
    if band:
        cash = (f'，<strong>那 {days} 天的閒置現金 {band.get("min")}%～{band.get("max")}%'
                f'（中位 {band.get("median")}%）</strong>')
    else:
        cash = ''
    return ('帳本寫「同時最多 6 檔、等權」，但實務上'
            f'<strong>{total} 個交易日的部位分布是 {dist}</strong>'
            f'（最多的 {common} 檔佔 {days} 天）'
            f'{cash}——買不起下一檔或被規則擋住。')


def _sample_days(payload: dict) -> int:
    """The trading days in the sample (the equity curve's points)."""
    return len(payload.get('equity') or [])


def _unevaluated_days(payload: dict) -> int:
    """The trading days with no published picks: no exits were evaluated."""
    published = payload.get('sessions_available') or 0
    return max(_sample_days(payload) - published, 0)


def _check_position_profile(profile: dict) -> None:
    """The position profile has to agree with the equity curve it came from."""
    if not profile:
        raise RenderAssertionError('position_profile is empty - the page prints it')
    by_count = profile.get('by_count') or {}
    if not by_count:
        raise RenderAssertionError('position_profile.by_count is empty')
    total = sum(int(v) for v in by_count.values())
    if profile.get('days') != total:
        raise RenderAssertionError(
            f'position_profile.days({profile.get("days")}) is not the sum of '
            f'by_count({total})')
    common = str(profile.get('most_common_count'))
    if profile.get('most_common_days') != int(by_count.get(common) or 0):
        raise RenderAssertionError(
            'position_profile.most_common_days does not match by_count')
    if int(by_count.get(common) or 0) != max(int(v) for v in by_count.values()):
        raise RenderAssertionError(
            'position_profile.most_common_count is not the most common one')
    for count, band in (profile.get('idle_cash_by_count') or {}).items():
        if not band:
            raise RenderAssertionError(
                f'position_profile.idle_cash_by_count.{count} is empty')
        if not (band.get('min') <= band.get('median') <= band.get('max')):
            raise RenderAssertionError(
                f'position_profile.idle_cash_by_count.{count} is not ordered')


def write(date: str, public: Path) -> dict:
    payload = build(date)
    data_dir = public / 'data'
    data_dir.mkdir(parents=True, exist_ok=True)
    history_dir = data_dir / HISTORY_DIR
    history_dir.mkdir(parents=True, exist_ok=True)
    # The live part is append-only: a session's record is written once, and only
    # for sessions traded under the frozen rules.
    path = history_dir / f'{date}.json'
    if not path.is_file() and date >= LIVE_START:
        ps.atomic_json(path, {
            'date': date,
            # the version in force on THAT session - the live segment is not
            # back-applied, so this changes on 2026-11-26
            'rule_version': policy_for(date)['version'],
            'nightly_id': (ps.read_json(ps.STATE).get('nightly_id') if ps.STATE.is_file() else ''),
            'trades': [t for t in payload['trades'] if t['date'] == date],
            'equity': [p for p in payload['equity'] if p['date'] == date],
        })
    ps.atomic_json(data_dir / SUMMARY_FILE, payload)
    (public / 'ai-ledger.html').write_text(render_html(payload), encoding='utf-8')
    return payload


def _money(value) -> str:
    return f'{value:,.0f}' if value is not None else '—'


def _pct(value, digits=2, dash='—') -> str:
    if value is None:
        return dash
    return f'{value * 100:.{digits}f}%'


def _num(value, dash='—') -> str:
    """A number for the page.  Never prints 'None' - a missing measurement is
    a missing measurement, and 'None 倍' would read as a broken page."""
    if value is None:
        return dash
    if isinstance(value, float) and value.is_integer():
        value = int(value)
    return f'{value:,}'


class RenderAssertionError(RuntimeError):
    """A number the public page cannot show.

    The page has to fail rather than print a broken value.  A public page
    that shows "None 倍" does not only look wrong - it makes every other
    number on it unbelievable, and the disclosure table is the one part of
    the page whose whole job is to be trusted.
    """


BROKEN_NUMBER_PATTERNS = (
    '>None<', '>none<', '>NaN<', '>nan<', '>Infinity<', '>inf<', '>-inf<',
    'None%', 'None 倍', 'None 元', 'None pp', 'None 天', 'None 檔',
    'None 個', 'None 筆', 'None 個部位', 'NaN%', 'nan%', 'Infinity%',
)

# A number can be present and still be impossible: an exposure above 100%,
# a return below -100%, a market cap ratio below zero.  Those are not "missing
# measurements" - they are wrong ones, and they must not reach a public page.
SANITY_RANGES = {
    'metrics.net_return': (-1.0, 10.0),
    'metrics.max_drawdown': (-1.0, 0.0),
    'metrics.final_equity': (0.0, None),
    'metrics.excess_vs_savings': (-11.0, 10.0),
    'live_metrics.net_return': (-1.0, 10.0),
    'live_metrics.max_drawdown': (-1.0, 0.0),
    'walter_account.market_cap_profile.median_cap_ratio': (0.0, None),
    'walter_account.market_cap_profile.held_in_top10pct': (0.0, 1.0),
    'walter_account.market_cap_profile.held_in_top50pct': (0.0, 1.0),
    'walter_account.market_cap_profile.held_in_top10_names': (0.0, 1.0),
    'walter_account.market_cap_profile.held_in_top50_names': (0.0, 1.0),
    'shadow_track.market_cap_profile.median_cap_ratio': (0.0, None),
    'shadow_track.market_cap_profile.held_in_top10_names': (0.0, 1.0),
    'shadow_track.random_cap_profile.median_cap_ratio': (0.0, None),
    'shadow_track.random_cap_profile.held_in_top10_names': (0.0, 1.0),
    'kill_switch.circuit.cooldown_days': (1.0, 60.0),
}


def _is_broken_number(value) -> bool:
    """True when a value must not reach the page."""
    if value is None:
        return True
    if isinstance(value, float) and value != value:      # NaN
        return True
    if isinstance(value, str) and not value.strip():
        return True
    return False


def check_page_numbers(payload: dict) -> list[str]:
    """Every number the page is about to print, checked BEFORE it is built.

    Two tiers:
      * REQUIRED - the value must exist.  A missing one means the measurement
        was never made, and printing it as 'None 倍' would be a broken public
        page (this is exactly the bug that put 'None 倍' in the disclosure
        table once).
      * ALLOWED-NONE - the value may legitimately be unknown (an unknown
        benchmark, an annualised return below -100%), but it must never be
        NaN or an empty string.  The page prints '—' for those.

    Returns the names of the checked fields (the RESP file quotes the count).
    Raises RenderAssertionError on the first broken one.
    """
    required: dict[str, object] = {}
    optional: dict[str, object] = {}
    total = payload.get('metrics') or {}
    live = payload.get('live_metrics') or {}
    rolling = payload.get('rolling') or {}
    cap = (payload.get('walter_account') or {}).get('market_cap_profile') or {}
    shadow = (payload.get('shadow_track') or {}).get('market_cap_profile') or {}
    rand = (payload.get('shadow_track') or {}).get('random_cap_profile') or {}
    pce = payload.get('position_count_evidence') or {}
    pce_case = pce.get('current_n_case') or {}
    # the price every fill came from (D069): the page states this as a
    # measurement, so it has to be a real measurement
    price_src = payload.get('price_source') or {}
    ps_account = price_src.get('account') or {}
    ps_shadow = price_src.get('shadow') or {}

    # the headline numbers the page always shows
    for key in ('net_return', 'excess_vs_savings', 'savings_period_return',
                'max_drawdown', 'final_equity', 'sessions', 'positions'):
        required[f'metrics.{key}'] = total.get(key)
    for key in ('benchmark_return', 'excess', 'annualised_net_return'):
        optional[f'metrics.{key}'] = total.get(key)
    # the forward (live) segment
    if live:
        for key in ('net_return', 'max_drawdown', 'sessions'):
            required[f'live_metrics.{key}'] = live.get(key)
        for key in ('benchmark_return', 'excess'):
            optional[f'live_metrics.{key}'] = live.get(key)
    # the R9 rolling window
    if rolling:
        for key in ('window', 'periods', 'passed', 'pass_rate', 'latest_net',
                    'latest_max_drawdown', 'latest_mdd_tolerance'):
            required[f'rolling.{key}'] = rolling.get(key)
        for key in ('latest_excess', 'latest_bench'):
            optional[f'rolling.{key}'] = rolling.get(key)
    # disclosure 8: the market cap profile of what the account holds
    for key in ('days_with_positions', 'positions_measured', 'universe_median_size',
                'median_cap_ratio', 'held_in_top10pct', 'held_in_top10_names',
                'held_in_top50_names'):
        required[f'walter_account.market_cap_profile.{key}'] = cap.get(key)
    for key in ('median_cap_ratio', 'held_in_top10_names'):
        required[f'shadow_track.market_cap_profile.{key}'] = shadow.get(key)
    for key in ('median_cap_ratio', 'held_in_top10_names'):
        required[f'shadow_track.random_cap_profile.{key}'] = rand.get(key)
    # the circuit breaker: the state and the counters the page prints
    circuit = (payload.get('kill_switch') or {}).get('circuit') or {}
    required['kill_switch.circuit.cooldown_days'] = circuit.get('cooldown_days')
    required['kill_switch.circuit.states'] = circuit.get('states')
    # the price every fill came from: the page prints these counts, so they
    # have to exist and they have to add up to the number of trades
    for key in ('account_trades', 'shadow_trades'):
        required[f'price_source.{key}'] = price_src.get(key)
    for track, counts in (('account', ps_account), ('shadow', ps_shadow)):
        for key in ('db', 'snapshot', 'missing'):
            required[f'price_source.{track}.{key}'] = counts.get(key)
    # the live history files vs today's recomputation: the page prints these
    # numbers, so they have to exist and they have to add up
    hist = payload.get('history_files') or {}
    for row in hist.get('rows') or []:
        for key in ('published_equity', 'today_equity', 'delta'):
            required[f'history_files.{row.get("date")}.{key}'] = row.get(key)
    # the second source (the independent import line): the page prints these
    # numbers, so they have to exist and they have to add up
    ss = payload.get('second_source') or {}
    for key in ('table', 'measured_at', 'last_priced_date', 'window_dates',
                'window_rows_total', 'window_priced_dates', 'cross_checkable'):
        required[f'second_source.{key}'] = ss.get(key)
    for row in ss.get('window') or []:
        for key in ('rows', 'priced', 'unpriced'):
            required[f'second_source.window.{row.get("date")}.{key}'] = row.get(key)
    # the position profile: the page prints the distribution and the idle cash
    profile = payload.get('position_profile') or {}
    for key in ('days', 'most_common_count', 'most_common_days'):
        required[f'position_profile.{key}'] = profile.get(key)
    required['position_profile.by_count'] = profile.get('by_count')
    required['position_profile.idle_cash_by_count'] = profile.get('idle_cash_by_count')
    # the valuation fallback (cost price): the page prints how many
    # position-days the fallback had a chance at and how many it fired on
    for track in ('account', 'shadow'):
        vs = (payload.get('valuation_sample') or {}).get(track) or {}
        for key in ('positions', 'position_days', 'without_close',
                    'live_positions', 'live_position_days', 'live_without_close'):
            required[f'valuation_sample.{track}.{key}'] = vs.get(key)
    # the shadow track's realised-P&L concentration: the page prints both numbers
    conc = (payload.get('shadow_track') or {}).get('concentration') or {}
    for key in ('trades', 'closed_trades', 'realised_total', 'top3', 'top3_share_pct'):
        required[f'shadow_track.concentration.{key}'] = conc.get(key)
    # the rule-calendar sample: the page prints how many trading days the
    # sample has and how many of them had no published picks
    required['sample_days'] = _sample_days(payload)
    required['unevaluated_days'] = _unevaluated_days(payload)
    for account, rows in (('live_account', (payload.get('kill_switch') or {}).get('live_account')),
                          ('shadow_account', (payload.get('kill_switch') or {}).get('shadow_account'))):
        for row in rows or []:
            version = row.get('rule_version')
            for key in ('state', 'counter', 'counter_max', 'blocked_days',
                        'windows_judged', 'windows_passed', 'cooldown_days',
                        'tradable_days', 'segment_tradable_days', 'breaker_sessions'):
                required[f'kill_switch.{account}.{version}.{key}'] = row.get(key)
            optional[f'kill_switch.{account}.{version}.tradable_ratio'] = row.get('tradable_ratio')
    # the position count (N): the page prints the measured dispersion of the
    # current N, so every number behind it has to exist
    for key in ('measured_at', 'regime', 'mother_population_class', 'seeds',
                'seed_style', 'pool_size_median', 'market',
                'pool_equal_weight_daily', 'pool_equal_weight_5d',
                'pool_equal_weight_20d', 'pool_buy_and_hold', 'note', 'caveat'):
        required[f'position_count_evidence.{key}'] = pce.get(key)
    for key in ('criterion', 'rebalance', 'rule_zero_cost', 'rule_net',
                'rule_xsp', 'control_median', 'control_best', 'control_worst',
                'control_iqr', 'beats', 'annual_turnover', 'annual_cost'):
        required[f'position_count_evidence.current_n_case.{key}'] = pce_case.get(key)
    disp_rows = pce.get('dispersion_by_n') or []
    if not disp_rows:
        raise RenderAssertionError(
            'position_count_evidence.dispersion_by_n is empty - the N curve '
            'the page prints is missing')
    for row in disp_rows:
        n = row.get('n')
        for key in ('iqr_width_median', 'iqr_width_min', 'iqr_width_max',
                    'ctrl_best_min', 'ctrl_best_max'):
            required[f'position_count_evidence.dispersion_by_n[N={n}].{key}'] = row.get(key)
    # the rebalance period and the E6 turnover cap (D025): the page prints the
    # survivors of the cap and the one cell that looked best, so every number
    # behind them has to exist
    rbe = payload.get('rebalance_evidence') or {}
    for key in ('measured_at', 'regime', 'mother_population_class', 'seeds',
                'seed_style', 'decision', 'cells', 'e6_cap', 'e6_strict',
                'e6_pass_12x', 'e6_pass_8x', 'e6_pass_and_net_positive',
                'passes_all', 'turnover_min', 'turnover_median', 'turnover_max',
                'turnover_grid_20d_min', 'turnover_grid_20d_median',
                'turnover_grid_20d_max', 'exit_driven_ratio_min',
                'exit_driven_ratio_median', 'exit_driven_ratio_max',
                'avg_holding_min', 'avg_holding_median', 'avg_holding_max',
                'hold_cap_sessions', 'pool_upper_60', 'pool_upper_120', 'market',
                'null_p_one_cell_beats_30', 'null_p_40_cells', 'null_p_60_cells',
                'null_p_100_cells', 'observed_hits_40', 'observed_hits_60',
                'observed_hits_total', 'null_expected_total', 'note', 'caveat'):
        required[f'rebalance_evidence.{key}'] = rbe.get(key)
    rbe_surv = rbe.get('e6_survivors') or []
    if not rbe_surv:
        raise RenderAssertionError(
            'rebalance_evidence.e6_survivors is empty - the page prints the '
            'cells that passed the turnover cap')
    for row in rbe_surv:
        tag = f"{row.get('criterion')}/{row.get('period_label')}/N={row.get('n')}"
        for key in ('criterion', 'period_label', 'n', 'net', 'zero_cost_net',
                    'annual_turnover', 'annual_cost', 'net_positive'):
            required[f'rebalance_evidence.e6_survivors[{tag}].{key}'] = row.get(key)
    rbe_best = rbe.get('best_looking_cell') or {}
    for key in ('criterion', 'period_label', 'n', 'decisions_in_regime', 'net',
                'zero_cost_net', 'exposure_paired_excess', 'annual_turnover',
                'annual_cost', 'e6_pass', 'beats_pool_zero_excess',
                'beats_best_seed', 'beats_seed_count', 'beats_seed_of',
                'control_zero_cost_best'):
        required[f'rebalance_evidence.best_looking_cell.{key}'] = rbe_best.get(key)

    # the forward segment and the machine verdict: the page prints both, so
    # every number behind them has to exist
    ls = payload.get('live_segment') or {}
    if ls:
        for key in ('sessions', 'trades', 'entries', 'exits', 'positions_held',
                    'positions_opened_before_live', 'max_positions', 'weight',
                    'cash', 'slot_budget', 'sessions_required',
                    'sessions_remaining', 'state'):
            required[f'live_segment.{key}'] = ls.get(key)
    vcb = payload.get('verdict_codes') or {}
    if vcb.get('available'):
        required['verdict_codes.overall'] = vcb.get('overall')
        for code, v in (vcb.get('verdicts') or {}).items():
            required[f'verdict_codes.verdicts.{code}.name'] = v.get('name')
            required[f'verdict_codes.verdicts.{code}.state'] = v.get('state')
            required[f'verdict_codes.verdicts.{code}.value'] = v.get('value')
            required[f'verdict_codes.verdicts.{code}.decided_by'] = v.get('decided_by')
    checked = []
    # the price-source counts have to add up to the number of trades: a fill
    # whose source is unaccounted for is a silent hole in the D069 fix
    for track, counts in (('account', ps_account), ('shadow', ps_shadow)):
        db = counts.get('db')
        snap = counts.get('snapshot')
        trades_n = price_src.get('account_trades' if track == 'account' else 'shadow_trades')
        if db is None or snap is None or trades_n is None:
            continue          # missing values are caught by the required list above
        if db + snap != trades_n:
            raise RenderAssertionError(
                f'price_source.{track}: db({db}) + snapshot({snap}) != trades({trades_n})')
        # D070: the published snapshot column is not a price source any more.
        # If this ever fires, a fill was priced from a display column - which
        # is what D069 proved can be misaligned - and the page would be
        # printing a price the market never had.
        if snap != 0:
            raise RenderAssertionError(
                f'price_source.{track}: {snap} fill(s) priced from the published '
                f'snapshot column; that path was removed in D070')
    # the live history comparison: the delta the page prints has to be the
    # difference of the two numbers it prints
    for row in (payload.get('history_files') or {}).get('rows') or []:
        published = row.get('published_equity')
        today = row.get('today_equity')
        delta = row.get('delta')
        if published is None or today is None or delta is None:
            continue
        if abs((float(today) - float(published)) - float(delta)) > 0.005:
            raise RenderAssertionError(
                f'history_files.{row.get("date")}: delta {delta!r} is not '
                f'{today!r} - {published!r}')
    # the second source: the per-day counts have to add up, and the summary
    # has to agree with the days it summarises - otherwise the page would
    # print a day it never measured
    _check_second_source(payload.get('second_source') or {}, payload.get('date'))
    # the position profile has to agree with the equity curve it came from
    _check_position_profile(payload.get('position_profile') or {})
    # the shadow track's concentration has to agree with its own trades
    shadow = payload.get('shadow_track') or {}
    conc = shadow.get('concentration') or {}
    if conc.get('trades') != shadow.get('trades'):
        raise RenderAssertionError(
            f'shadow_track.concentration.trades({conc.get("trades")}) is not the '
            f'shadow trade count({shadow.get("trades")})')
    if (conc.get('closed_trades') or 0) > (conc.get('trades') or 0):
        raise RenderAssertionError(
            'shadow_track.concentration has more closed trades than trades')
    if conc.get('top3_share_pct') is not None and conc.get('realised_total'):
        want = round(100.0 * abs(conc.get('top3') or 0.0)
                     / abs(conc.get('realised_total') or 0.0), 1)
        if abs(want - conc.get('top3_share_pct')) > 0.05:
            raise RenderAssertionError(
                f'shadow_track.concentration.top3_share_pct'
                f'({conc.get("top3_share_pct")}) is not {want}')
    if _unevaluated_days(payload) > _sample_days(payload):
        raise RenderAssertionError(
            'more unevaluated trading days than trading days')
    # the valuation fallback's sample: the counts are nested inside each
    # other, so a broken one would print a sample that cannot exist
    for track in ('account', 'shadow'):
        vs = (payload.get('valuation_sample') or {}).get(track) or {}
        positions = vs.get('positions')
        days = vs.get('position_days')
        missing = vs.get('without_close')
        live_positions = vs.get('live_positions')
        live_days = vs.get('live_position_days')
        live_missing = vs.get('live_without_close')
        if None in (positions, days, missing, live_positions, live_days, live_missing):
            continue      # missing values are caught by the required list above
        if days < positions:
            raise RenderAssertionError(
                f'valuation_sample.{track}: position_days({days}) is below '
                f'positions({positions}) - a position is held for at least a day')
        if missing > days:
            raise RenderAssertionError(
                f'valuation_sample.{track}: without_close({missing}) is above '
                f'position_days({days})')
        if live_days > days:
            raise RenderAssertionError(
                f'valuation_sample.{track}: live_position_days({live_days}) is '
                f'above position_days({days})')
        if live_missing > live_days:
            raise RenderAssertionError(
                f'valuation_sample.{track}: live_without_close({live_missing}) '
                f'is above live_position_days({live_days})')
        if live_positions > positions:
            raise RenderAssertionError(
                f'valuation_sample.{track}: live_positions({live_positions}) is '
                f'above positions({positions})')
    # the sample counts the sessions the engine actually held the position for.
    # It can never be larger than the engine's own mark-to-market count.  The
    # nested checks above are satisfied by a padded definition as well - the
    # draft that treated every trade as a position (3,220 days) passed all of
    # them - so this is the check that ties row 13 to the engine, and to the
    # position count row 8 prints from the same replay.
    _check_valuation_sample_bounds(payload)
    # the circuit breaker's own counters: a counter above its own maximum, a
    # negative count or a state outside the three states is a broken
    # measurement, not a measurement
    for account in ('live_account', 'shadow_account'):
        for row in (payload.get('kill_switch') or {}).get(account) or []:
            version = row.get('rule_version')
            state = row.get('state')
            if state not in ('CLOSED', 'OPEN', 'HALF-OPEN'):
                raise RenderAssertionError(
                    f'kill_switch.{account}.{version}.state is {state!r} '
                    f'- not a breaker state')
            counter = row.get('counter')
            counter_max = row.get('counter_max') or RULES['kill_switch_periods']
            if isinstance(counter, (int, float)) and counter > counter_max:
                raise RenderAssertionError(
                    f'kill_switch.{account}.{version}.counter is {counter!r} '
                    f'- above its own maximum {counter_max}')
            for key in ('blocked_days', 'windows_judged', 'windows_passed',
                        'open_days', 'half_opens', 'resumes', 'tradable_days',
                        'segment_tradable_days', 'breaker_sessions'):
                value = row.get(key)
                if isinstance(value, (int, float)) and value < 0:
                    raise RenderAssertionError(
                        f'kill_switch.{account}.{version}.{key} is {value!r} '
                        f'- a count cannot be negative')
            ratio = row.get('tradable_ratio')
            if isinstance(ratio, (int, float)) and not (0.0 <= ratio <= 1.0):
                raise RenderAssertionError(
                    f'kill_switch.{account}.{version}.tradable_ratio is {ratio!r} '
                    f'- a share of days must be between 0 and 1')
            if (row.get('segment_tradable_days') or 0) > (row.get('breaker_sessions') or 0):
                raise RenderAssertionError(
                    f'kill_switch.{account}.{version}: more tradable days than '
                    f'sessions - the counters disagree')
    for name, value in required.items():
        checked.append(name)
        if _is_broken_number(value):
            raise RenderAssertionError(
                f'{name} is {value!r} - the page must not print it')
    for name, value in optional.items():
        checked.append(name)
        if value is not None and _is_broken_number(value):
            raise RenderAssertionError(
                f'{name} is {value!r} - the page must not print it')
    for name, value in list(required.items()) + list(optional.items()):
        low, high = SANITY_RANGES.get(name, (None, None))
        if value is None or low is None:
            continue
        if not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        if value < low or (high is not None and value > high):
            raise RenderAssertionError(
                f'{name} is {value!r} - outside the sanity range '
                f'[{low}, {high}] - the page must not print it')
    return checked


def assert_no_broken_numbers(page_html: str) -> int:
    """Fail the page if a broken number reached the HTML.

    The patterns are deliberately narrow: 'none' also appears in the CSS
    (fill:none), so only number-shaped places are checked.  Returns the
    number of patterns checked.
    """
    for pattern in BROKEN_NUMBER_PATTERNS:
        if pattern in page_html:
            i = page_html.find(pattern)
            raise RenderAssertionError(
                f'broken number {pattern!r} at offset {i}: '
                f'{page_html[max(0, i - 140):i + 140]!r}')
    return len(BROKEN_NUMBER_PATTERNS)


def _pp(value, digits=2, dash='—') -> str:
    if value is None:
        return dash
    return f'{value * 100:+.{digits}f}pp'


def _dir(value) -> str:
    if value is None:
        return ''
    return 'up' if value > 0 else ('down' if value < 0 else '')


def render_html(payload: dict) -> str:
    # The page is public and the disclosure table is the one part of it whose
    # whole job is to be trusted: a broken number must fail the build, not be
    # printed.  Both checks run here - the payload's numbers before the page
    # is built, the rendered text after.
    check_page_numbers(payload)
    total = payload.get('metrics') or {}
    live = payload.get('live_metrics') or {}
    positions = payload.get('positions') or {}
    trades = payload.get('trades') or []
    cap_prof = (payload.get('walter_account') or {}).get('market_cap_profile') or {}
    shadow_prof = (payload.get('shadow_track') or {}).get('market_cap_profile') or {}
    rand_prof = (payload.get('shadow_track') or {}).get('random_cap_profile') or {}
    price_src = payload.get('price_source') or {}
    ps_account = price_src.get('account') or {}
    ps_shadow = price_src.get('shadow') or {}
    date = payload['date']
    verdict = payload.get('verdict', 'unknown')
    mark = {'has_edge': '✅', 'weak_edge': '⚠️', 'no_edge': '❌', 'unknown': '⚪'}.get(verdict, '⚪')
    last_price = {}
    for trade in trades:
        last_price[trade['ticker']] = trade['price']

    rules_rows = ''.join(
        f'<tr><th class="rowhead">{html.escape(r["id"])}</th><td>{html.escape(r["text"])}</td></tr>'
        for r in payload.get('rule_text') or [])

    # ---- the position count (N): a rule parameter, and what it measured
    pce = payload.get('position_count_evidence') or {}
    pce_case = pce.get('current_n_case') or {}
    pce_iqr = pce_case.get('control_iqr') or [None, None]
    pce_iqr_width = (pce_iqr[1] - pce_iqr[0]
                     if pce_iqr[0] is not None and pce_iqr[1] is not None
                     else None)
    pce_turn = pce_case.get('annual_turnover')
    pce_disp_rows = ''
    for row in pce.get('dispersion_by_n') or []:
        pce_disp_rows += (
            f'<tr><th class="rowhead">N={html.escape(str(row.get("n")))}</th>'
            f'<td class="num">{_pct(row.get("iqr_width_median"))}</td>'
            f'<td class="num">{_pct(row.get("ctrl_best_min"))}</td>'
            f'<td class="num">{_pct(row.get("ctrl_best_max"))}</td></tr>')
    position_count_block = (
        '<section>\n'
        '  <h2>部位數 N（規則參數）與它的實測離散度</h2>\n'
        f'  <p class="muted">這條規則目前的 N ＝ '
        f'<strong>{RULES["max_positions"]}</strong> 檔。'
        f'下面的數字是 {html.escape(str(pce.get("measured_at") or ""))} 的一次獨立量測'
        f'（{html.escape(str(pce.get("regime") or ""))}、母體 '
        f'{html.escape(str(pce.get("mother_population_class") or ""))}、'
        f'{pce.get("seeds")} seeds，{html.escape(str(pce.get("seed_style") or ""))}）：'
        'N ∈ {6,12,24,48,96} × 再平衡 {每日,5,20} × 四個排序準則 ＝ 60 格，'
        '每格配「同池、同數量、同週期」的隨機對照。</p>\n'
        '  <table>\n'
        '    <thead><tr><th class="rowhead">項目</th><th>數值</th></tr></thead>\n'
        '    <tbody>'
        f'<tr><th class="rowhead">排序準則</th>'
        f'<td>{html.escape(str(pce_case.get("criterion") or ""))}</td></tr>'
        f'<tr><th class="rowhead">再平衡</th>'
        f'<td>{html.escape(str(pce_case.get("rebalance") or ""))}</td></tr>'
        f'<tr><th class="rowhead">規則零成本淨</th>'
        f'<td class="num {_dir(pce_case.get("rule_zero_cost"))}">'
        f'{_pct(pce_case.get("rule_zero_cost"))}</td></tr>'
        f'<tr><th class="rowhead">同池隨機抽 N 檔：中位</th>'
        f'<td class="num">{_pct(pce_case.get("control_median"))}</td></tr>'
        f'<tr><th class="rowhead">同池隨機抽 N 檔：最好</th>'
        f'<td class="num">{_pct(pce_case.get("control_best"))}</td></tr>'
        f'<tr><th class="rowhead">同池隨機抽 N 檔：最差</th>'
        f'<td class="num">{_pct(pce_case.get("control_worst"))}</td></tr>'
        f'<tr><th class="rowhead">同池隨機抽 N 檔：IQR 寬度</th>'
        f'<td class="num">{_pct(pce_iqr_width)}</td></tr>'
        f'<tr><th class="rowhead">規則贏過幾個隨機抽</th>'
        f'<td>{html.escape(str(pce_case.get("beats") or ""))}</td></tr>'
        f'<tr><th class="rowhead">年化換手</th>'
        f'<td class="num">'
        f'{("—" if pce_turn is None else f"{pce_turn:.1f}x")}</td></tr>'
        f'<tr><th class="rowhead">年化成本</th>'
        f'<td class="num">{_pct(pce_case.get("annual_cost"))}</td></tr>'
        '</tbody>\n'
        '  </table>\n'
        '  <table>\n'
        '    <thead><tr><th class="rowhead">N</th><th>同池隨機對照的 IQR 寬度（中位）</th>'
        '<th>隨機抽的最好一個（最小）</th>'
        '<th>隨機抽的最好一個（最大）</th></tr></thead>\n'
        f'    <tbody>{pce_disp_rows}</tbody>\n'
        '  </table>\n'
        f'  <p class="caveat">{html.escape(str(pce.get("note") or ""))}</p>\n'
        f'  <p class="caveat">⚠️ {html.escape(str(pce.get("caveat") or ""))}</p>\n'
        '</section>')

    # ---- the rebalance period and the E6 turnover cap (D025)
    rbe = payload.get('rebalance_evidence') or {}
    rbe_best = rbe.get('best_looking_cell') or {}
    rbe_surv_rows = ''
    for s in (rbe.get('e6_survivors') or []):
        rbe_surv_rows += (
            f'<tr><th class="rowhead">{html.escape(str(s.get("criterion") or ""))}／'
            f'{html.escape(str(s.get("period_label") or ""))}／N={s.get("n")}</th>'
            f'<td class="num {_dir(s.get("net"))}">{_pct(s.get("net"))}</td>'
            f'<td class="num">{s.get("annual_turnover")}x</td>'
            f'<td class="num">{_pct(s.get("annual_cost"))}</td></tr>')
    rebalance_block = (
        '<section>\n'
        '  <h2>再平衡週期與 E6 換手上限（第二十五輪的實測）</h2>\n'
        f'  <p class="muted">{html.escape(str(rbe.get("decision") or ""))}。'
        f'母體 {html.escape(str(rbe.get("mother_population_class") or ""))}、'
        f'{rbe.get("seeds")} seeds、{html.escape(str(rbe.get("seed_style") or ""))}，'
        f'{rbe.get("cells")} 格（{html.escape(str(rbe.get("regime") or ""))}）。</p>\n'
        '  <table>\n'
        '    <thead><tr><th class="rowhead">項目</th><th>數值</th></tr></thead>\n'
        '    <tbody>'
        f'<tr><th class="rowhead">通過年化換手 ≤ {rbe.get("e6_cap")}x 的格數</th>'
        f'<td class="num">{rbe.get("e6_pass_12x")}／{rbe.get("cells")}</td></tr>'
        f'<tr><th class="rowhead">通過年化換手 ≤ {rbe.get("e6_strict")}x 的格數</th>'
        f'<td class="num">{rbe.get("e6_pass_8x")}／{rbe.get("cells")}</td></tr>'
        f'<tr><th class="rowhead">通過上限且淨報酬為正</th>'
        f'<td class="num">{rbe.get("e6_pass_and_net_positive")}／{rbe.get("cells")}</td></tr>'
        f'<tr><th class="rowhead">本輪年化換手範圍</th>'
        f'<td class="num">{rbe.get("turnover_min")}x～{rbe.get("turnover_max")}x'
        f'（中位 {rbe.get("turnover_median")}x）</td></tr>'
        f'<tr><th class="rowhead">每日／5 日／20 日網格的年化換手範圍</th>'
        f'<td class="num">{rbe.get("turnover_grid_20d_min")}x～'
        f'{rbe.get("turnover_grid_20d_max")}x</td></tr>'
        '</tbody>\n'
        '  </table>\n'
        f'  <p>通過 {rbe.get("e6_cap")}x 上限的每一格：</p>\n'
        '  <table>\n'
        '    <thead><tr><th class="rowhead">準則／週期／N</th><th>淨報酬</th>'
        '<th>年化換手</th><th>年化成本</th></tr></thead>\n'
        f'    <tbody>{rbe_surv_rows}</tbody>\n'
        '  </table>\n'
        f'  <p>實測買進次數是「決策次數 × N」的 {rbe.get("exit_driven_ratio_min")}～'
        f'{rbe.get("exit_driven_ratio_max")} 倍（中位 {rbe.get("exit_driven_ratio_median")}x）。</p>\n'
        f'  <p>平均持有 {rbe.get("avg_holding_min")}～{rbe.get("avg_holding_max")} 個交易日'
        f'（中位 {rbe.get("avg_holding_median")}），小於再平衡週期 60／120 個交易日。</p>\n'
        f'  <p>規則裡「持有滿 {rbe.get("hold_cap_sessions")} 個交易日」的上限是真正在換手的人，'
        '不是再平衡週期。</p>\n'
        '  <table>\n'
        '    <thead><tr><th class="rowhead">項目</th><th>數值</th></tr></thead>\n'
        '    <tbody>'
        f'<tr><th class="rowhead">最好看的一格</th>'
        f'<td>{html.escape(str(rbe_best.get("criterion") or ""))}／'
        f'{html.escape(str(rbe_best.get("period_label") or ""))}／N={rbe_best.get("n")}</td></tr>'
        f'<tr><th class="rowhead">它的淨報酬</th>'
        f'<td class="num {_dir(rbe_best.get("net"))}">{_pct(rbe_best.get("net"))}</td></tr>'
        f'<tr><th class="rowhead">它的零成本淨</th>'
        f'<td class="num">{_pct(rbe_best.get("zero_cost_net"))}</td></tr>'
        f'<tr><th class="rowhead">它的曝險配對超額</th>'
        f'<td class="num">{_pct(rbe_best.get("exposure_paired_excess"))}</td></tr>'
        f'<tr><th class="rowhead">它是否通過 {rbe.get("e6_cap")}x 上限</th>'
        f'<td>{"是" if rbe_best.get("e6_pass") else "否"}'
        f'（年化換手 {rbe_best.get("annual_turnover")}x）</td></tr>'
        f'<tr><th class="rowhead">它一年有幾次決策</th>'
        f'<td class="num">{rbe_best.get("decisions_in_regime")}</td></tr>'
        f'<tr><th class="rowhead">它贏過幾個隨機抽</th>'
        f'<td class="num">{rbe_best.get("beats_seed_count")}／{rbe_best.get("beats_seed_of")}</td></tr>'
        f'<tr><th class="rowhead">同池隨機抽的最好一個（零成本）</th>'
        f'<td class="num">{_pct(rbe_best.get("control_zero_cost_best"))}</td></tr>'
        '</tbody>\n'
        '  </table>\n'
        f'  <p>虛無假設下一格贏過全部 30 個隨機抽的機率是 '
        f'{_pct(rbe.get("null_p_one_cell_beats_30"))}；挑過 40 格之後，'
        f'至少有一格達 30/30 的機率是 {_pct(rbe.get("null_p_40_cells"))}。</p>\n'
        f'  <p>兩個網格合計 100 格，實際出現 {rbe.get("observed_hits_total")} 格 30/30，'
        f'純幸運的期望值是 {rbe.get("null_expected_total")} 格。</p>\n'
        f'  <p class="caveat">{html.escape(str(rbe.get("note") or ""))}</p>\n'
        f'  <p class="caveat">⚠️ {html.escape(str(rbe.get("caveat") or ""))}</p>\n'
        '</section>')

    position_rows = []
    for ticker, position in sorted(positions.items()):
        price = last_price.get(ticker, position['entry_price'])
        pnl = position['shares'] * price - position['cost']
        pnl_pct = pnl / position['cost'] if position['cost'] else 0.0
        position_rows.append(
            '<tr>'
            f'<td class="ticker"><a href="analyze.html?t={ticker}">{ticker}</a>'
            f'<span class="co">{html.escape(position["name"])}</span></td>'
            f'<td class="ind">{html.escape(position["bucket"])}</td>'
            f'<td class="num">{position["entry_date"]}</td>'
            f'<td class="num">{_money(position["entry_price"])}</td>'
            f'<td class="num">{_money(price)}</td>'
            f'<td class="num {_dir(pnl_pct)}">{pnl_pct*100:+.2f}%</td>'
            f'<td class="num {_dir(pnl)}">{_money(pnl)}</td>'
            f'<td class="num">{position["sessions_held"]}</td>'
            f'<td class="reason" title="{html.escape(str(position.get("rationale") or ""))}">'
            f'{html.escape(str(position.get("rationale") or "")[:36])}</td>'
            '</tr>')

    trade_rows = []
    for trade in trades[-40:][::-1]:
        trade_rows.append(
            '<tr>'
            f'<td>{trade["date"]}</td>'
            f'<td class="ticker">{trade["ticker"]}<span class="co">{html.escape(trade["name"])}</span></td>'
            f'<td class="act {"up" if trade["action"] == "buy" else "down"}">{"買" if trade["action"] == "buy" else "賣"}</td>'
            f'<td class="num">{_money(trade["price"])}</td>'
            f'<td class="num">{trade["shares"]:,}</td>'
            f'<td class="num">{_money(trade["fee"] + trade["tax"])}</td>'
            f'<td class="num {_dir(trade["pnl_pct"])}">{trade["pnl_pct"]*100:+.2f}%</td>'
            f'<td class="reason">{html.escape(trade["reason_text"])}</td>'
            '</tr>')

    curve = payload.get('equity') or []
    bench_by_date = {b['date']: b.get('level') for b in payload.get('benchmark') or []}
    polyline = ''
    benchmark_line = ''
    if len(curve) > 1:
        width, height = 960, 180
        first_equity = curve[0]['equity']
        base = bench_by_date.get(curve[0]['date']) or 1.0
        equity_points, bench_points = [], []
        for index, point in enumerate(curve):
            x = 10 + index * (width - 20) / (len(curve) - 1)
            equity_points.append((x, point['equity'] / first_equity))
            level = bench_by_date.get(point['date'])
            if level is not None and base:
                bench_points.append((x, level / base))
        all_values = [v for _, v in equity_points] + [v for _, v in bench_points]
        low, high = min(all_values), max(all_values)
        span = (high - low) or 1.0

        def to_xy(points):
            out = []
            for x, value in points:
                y = height - 10 - (value - low) / span * (height - 20)
                out.append(f'{x:.1f},{y:.1f}')
            return ' '.join(out)
        polyline = to_xy(equity_points)
        benchmark_line = to_xy(bench_points)

    # ---- the old benchmark, side by side, so the change is visible
    legacy = payload.get('metrics_legacy') or {}
    legacy_row = ''
    if legacy:
        legacy_row = (
            '<tr><th class="rowhead">舊口徑（價格水位平均）</th>'
            f'<td class="num">{_pct(legacy.get("benchmark_return"))}</td>'
            f'<td class="num {_dir(legacy.get("excess"))}">{_pp(legacy.get("excess"))}</td>'
            f'<td class="num">{_pct(total.get("savings_period_return"))}</td>'
            f'<td class="num {_dir(total.get("excess_vs_savings"))}">{_pp(total.get("excess_vs_savings"))}</td>'
            f'<td class="num {_dir(total.get("annualised_net_return"))}">{_pct(total.get("annualised_net_return"))}</td>'
            f'<td class="num {_dir(total.get("annualised_excess_vs_savings"))}">{_pp(total.get("annualised_excess_vs_savings"))}</td>'
            '<td class="num muted">基準已被取代</td></tr>')

    # ---- the shadow track, with the disclosures it has to carry
    shadow = payload.get('shadow_track') or {}
    shadow_block = ''
    if shadow:
        m = shadow.get('metrics') or {}
        sm = shadow.get('live_metrics') or {}
        items = ''.join(f'<li>{html.escape(str(text))}</li>'
                        for text in (shadow.get('disclosures') or []))
        shadow_block = f"""
<section>
  <h2>影子帳 {html.escape(str(shadow.get("version") or ""))}</h2>
  <p class="muted">規則：{html.escape(str(shadow.get("rule") or ""))}　狀態：{html.escape(str(shadow.get("status") or ""))}</p>
  <table>
    <thead><tr><th class="rowhead">區段</th><th>淨報酬</th><th>市場</th><th>超額</th>
    <th>同期存款</th><th>超額 vs 同期存款</th><th>年化</th><th>最大回撤</th><th>交易</th></tr></thead>
    <tbody>
      <tr><th class="rowhead">回溯（含事後偏差）</th>
        <td class="num {_dir(m.get("net_return"))}">{_pct(m.get("net_return"))}</td>
        <td class="num {_dir(m.get("benchmark_return"))}">{_pct(m.get("benchmark_return"))}</td>
        <td class="num {_dir(m.get("excess"))}">{_pp(m.get("excess"))}</td>
        <td class="num">{_pct(m.get("savings_period_return"))}</td>
        <td class="num {_dir(m.get("excess_vs_savings"))}">{_pp(m.get("excess_vs_savings"))}</td>
        <td class="num {_dir(m.get("annualised_net_return"))}">{_pct(m.get("annualised_net_return"))}</td>
        <td class="num">{_pct(m.get("max_drawdown"))}</td>
        <td class="num">{shadow.get("trades", 0)}</td></tr>
      <tr><th class="rowhead">live（自 {html.escape(str(shadow.get("live_start") or payload["live_start"]))}）</th>
        <td class="num {_dir(sm.get("net_return"))}">{_pct(sm.get("net_return"))}</td>
        <td class="num {_dir(sm.get("benchmark_return"))}">{_pct(sm.get("benchmark_return"))}</td>
        <td class="num {_dir(sm.get("excess"))}">{_pp(sm.get("excess"))}</td>
        <td class="num">{_pct(sm.get("savings_period_return"))}</td>
        <td class="num {_dir(sm.get("excess_vs_savings"))}">{_pp(sm.get("excess_vs_savings"))}</td>
        <td class="num {_dir(sm.get("annualised_net_return"))}">{_pct(sm.get("annualised_net_return"))}</td>
        <td class="num">{_pct(sm.get("max_drawdown"))}</td>
        <td class="num">{sm.get("sessions", 0)} 日</td></tr>
    </tbody>
  </table>
  <p class="caveat">⚠️ 這條規則<strong>未驗證</strong>，而且它<strong>不交易</strong>——live 段維持 AIV1。
  以下每一條都是必須一起看的揭露：</p>
  <ul class="caveat">{items}</ul>
</section>
"""
    benchmark_note = (
        f'基準口徑已於 {html.escape(payload.get("benchmark_version") or BENCHMARK_VERSION)}  更換：'
        '舊口徑是「每日收盤價格水位平均」（不是報酬），且把 <code>Close = 0</code> 的停牌列算成 −100%，'
        '讓市場看起來跌了 48%；新口徑是「等權日報酬鏈接」，母體與選股相同。')

    # ---- the live history files vs today's recomputation, measured
    hist = payload.get('history_files') or {}
    hist_rows = hist.get('rows') or []
    hist_stale = hist.get('stale') or []
    if hist_stale:
        history_lines = (
            '<br>有落差的檔案（出版當天 → 今天重算）：'
            + '<br>'.join(
                f'{r.get("date")}：{_money(r.get("published_equity"))} → '
                f'{_money(r.get("today_equity"))}'
                f'（落差 {_money(r.get("delta"))}）'
                for r in hist_stale)
            + '<br>落差有<strong>兩個</strong>來源：那一筆錯位成交（D069）'
              '與規則日曆的修正（D063：每個交易日都評估出場規則，見第 3 列）。')
    elif hist_rows:
        history_lines = '<br>目前沒有落差的歷史檔：每一個都與今天的重算一致。'
    else:
        history_lines = '<br>（目前沒有 live 歷史檔。）'

    disclosures = (
        '<section><h2>必須知道的事（揭露，不是辯護）</h2>'
        '<table><tbody>'
        '<tr><th class="rowhead">1</th><td>'
        + _position_row(payload.get('position_profile') or {})
        + '</td></tr>'
        '<tr><th class="rowhead">2</th><td>進場順序＝已發佈清單的「代號升序」，不是依分數、'
        'e240 或 e60 排序 → 選股依據其實是代號順序。</td></tr>'
        '<tr><th class="rowhead">3</th><td><strong>規則日曆已修正</strong>：過去的引擎只在「有發佈精選」的日子'
        f'評估出場規則，樣本裡 <strong>{_sample_days(payload)} 個交易日有 '
        f'{_unevaluated_days(payload)} 天完全沒評估</strong>（停損不會觸發、部位不重估、'
        f'回撤曲線少 {_unevaluated_days(payload)} 個點）。'
        '修正後的數字與舊口徑在上表並列，舊口徑不可再引用。</td></tr>'
        '<tr><th class="rowhead">4</th><td><strong>零股有限制</strong>：零股 1～999 股、盤中 9:00–13:30、'
        '限價 ROD、僅電子單、不得融資融券與借券賣出、'
        '<strong>零股成交價不作為開盤／收盤價</strong> → 「收盤決策、收盤成交」在零股下做不到，'
        '所以 live 段改用「收盤後決策、次一交易日開盤成交」。</td></tr>'
        '<tr><th class="rowhead">5</th><td><strong>kill switch：AIV2 已實作、AIV1 沒有</strong>：'
        'R9 寫「連續 3 個週期不達線 → 停止新進場」。AIV2（2026-11-26 起）把它做成'
        '<strong>熔斷器（CLOSED／OPEN／HALF-OPEN）</strong>：'
        f'每 {RULES["survive_window"]} 個交易日完成一個視窗、判定一次（counter 的單位是「視窗」不是「天」）；'
        f'連續 {RULES["kill_switch_periods"]} 個視窗不達線 → OPEN（停止新進場、計數器凍結、不判定視窗）；'
        f'冷卻 {RULES["circuit_cooldown_days"]} 個交易日 → HALF-OPEN（計數器歸零、'
        f'先累積 {RULES["survive_window"]} 個新交易日的暖身期再重新嘗試）；'
        f'再失敗 {RULES["kill_switch_periods"]} 個視窗回到 OPEN。判定線本身不動。'
        '<strong>舊版純計數器實作會死鎖</strong>（帳戶空倉時報酬恆為 0 → 視窗永不達線 → '
        '永久停止交易），已修正。'
        '<strong>更關鍵的是：舊版的「保護」其實是「帳戶死亡」</strong>——'
        '空帳戶的報酬恆為 0、達線需要 net&gt;0 → 永不達線 → 永不恢復；'
        '熔斷器修正後帳戶會真的重新進場，而<strong>真實的策略結果是負的</strong>'
        '（2024 −15.32%～−56.49%）。'
        '<strong>規則文字與實作不一致的期間（2026-11-26 之前）產生的所有 kill switch 數字都不可信</strong>'
        '——包含那些「kill switch 把 −20% 救成 −0.33%」的說法：那個 −0.33% 是帳戶假死造成的幻覺。'
        '<strong>AIV1 是凍結紀錄，從來沒有這個保護</strong>——'
        '所以 2026-11-25 以前那段帳本裡不存在這個機制。'
        '<strong>它的真實定位是「小幅風險降低器」，不是「救命保護」</strong>：'
        '同一段母體上熔斷器相對 kill OFF 的增益只有 +3.1／+0.03／+2.8／+5.3pp（四個準則）'
        '→ <strong>它救不了沒有 edge 的策略，只能少賺一點點虧損</strong>。</td></tr>'
        '<tr><th class="rowhead">6</th><td><strong>130% 出場規則無法在長樣本驗證</strong>：'
        '維持率資料只從 2026-08-07 起，比帳本的回溯期短；'
        '在這段樣本裡這條規則實際只觸發過 1～4 筆交易。</td></tr>'
        '<tr><th class="rowhead">7</th><td><strong>用語：e60／e240 不是「超額報酬」</strong>：'
        '這兩個欄位名是相容用舊名（excess_return_60d／excess_return_240d），'
        '實際是<strong>以日曆日計算的原始價格報酬</strong>——未還原權值、未含息、'
        '不是相對基準的報酬（來源：<code>db_client.RETURN_DEFINITION = '
        'calendar_day_raw_price_return_v1</code>）。'
        '讀成一句話：e240&gt;0 且 e60&lt;0 ＝「過去 240 個日曆日價格上漲、但過去 60 個日曆日價格下跌」'
        '＝在上升趨勢裡買回檔。<strong>「超額」這個詞只能用在本帳戶對基準市場的比較上</strong>，'
        '不得用在 e60／e240 上。</td></tr>'
        '<tr><th class="rowhead">8</th><td><strong>這個帳戶本質上是大型權值股的曝險</strong>：'
        f'live 帳戶持有部位的市值中位數是當日 universe 市值中位數的 '
        f'<strong>{_num(cap_prof.get("median_cap_ratio"))} 倍</strong>'
        f'（{_num(cap_prof.get("days_with_positions"))} 個有部位的日子、'
        f'{_num(cap_prof.get("positions_measured"))} 個部位；'
        f'universe 中位數 {_num(cap_prof.get("universe_median_size"))} 檔）；'
        f'<strong>{_pct(cap_prof.get("held_in_top10pct"), 1)}</strong> 的部位落在 universe 市值前 10%，'
        f'{_pct(cap_prof.get("held_in_top10_names"), 1)} 在市值前 10 名、'
        f'{_pct(cap_prof.get("held_in_top50_names"), 1)} 在前 50 名。'
        f'影子帳 H3 也一樣（中位數 {_num(shadow_prof.get("median_cap_ratio"))} 倍、'
        f'前 10 名 {_pct(shadow_prof.get("held_in_top10_names"), 1)}）；'
        f'隨機抽 6 檔的對照組是 {_num(rand_prof.get("median_cap_ratio"))} 倍、'
        f'前 10 名 {_pct(rand_prof.get("held_in_top10_names"), 1)}。'
        '<strong>所以「進場順序＝代號升序、沒有選股依據」這句話只對了一半</strong>：'
        '順序確實是代號，但<strong>進場池是市值加權篩出來的</strong>，帳戶拿到的是大型權值股的曝險——'
        '2020 上半年大賺、2026 空頭段大輸，是同一個曝險的兩面。'
        '<strong>口徑提醒</strong>：這裡的「live 帳戶」是<strong>每一個交易日當時生效的規則版本</strong>'
        '（2026-11-26 以前 AIV1、以後 AIV2）實際持有部位的統計，'
        '不是把某一個版本套到整段歷史的假設；'
        '市值＝當日 Close × 當日 SharesOutstanding_shares（point-in-time）。</td></tr>'
        '<tr><th class="rowhead">9</th><td><strong>「跌最深」那個池子本身是賺的</strong>：'
        '2024 年（242 個交易日）把整個通過池（<code>e240 &gt; 0</code> 且 <code>e60 &lt; 0</code>）'
        '等權持有、不挑任何個股，報酬是 <strong>+16.02%</strong>（買進持有）、'
        '<strong>+13.21%</strong>（每月再平衡）、<strong>+3.86%</strong>（每季再平衡）、'
        '<strong>+3.32%</strong>（每日再平衡）。'
        '同期間「每天從池裡隨機抽 6 檔」的對照組是 <strong>−64.08%</strong>——'
        '但它平均只持有 <strong>1.0 天</strong>、年化換手 <strong>115 倍</strong>、'
        '<strong>成本吃掉本金 66.87%</strong>。'
        '→ <strong>那個對照組的虧損幾乎全部是交易成本，不是池子有毒。</strong>'
        '這是 2026-11-26 的一次獨立量測（不是每次建頁重算），'
        '母體分類 <code>CLEAN - price only</code>；'
        '它的意思是「待在這個池子裡」本身有價值，至於「在池子裡怎麼挑」是另一個問題。'
        '</td></tr>'
        '<tr><th class="rowhead">10</th><td><strong>端點規則已實作（D042），'
        '截至 2026-11-27 已發布的 59 場精選 0 檔更名</strong>：'
        'e60／e240 的價格端點原本取「截止日或之前最近一個有效收盤」，'
        '長期停牌會把量測區間拉長成 400+ 日，讓回報失真。'
        '2026-11-28 起改成「<strong>截止日前 30 個交易日內的最近收盤，否則視為缺值</strong>」'
        '（2026-11-26 第十九輪 D042 決定），'
        '實作在 <code>scripts/market_screen.py</code>（呼叫端，不動 <code>db_client</code>）。'
        '以同一支程式對 <strong>59 場已發布場次逐場重算</strong>'
        '（量測日 2026-11-28；母體＝59 場已發布場次 × 全部候選；'
        '來源＝<code>daily_data2_full</code> 與已發布精選）：'
        '轉為缺值的特徵值 <strong>101 個</strong>（458,548 個候選特徵值中的 <strong>0.022%</strong>；'
        '60 日 36、120 日 0、240 日 35、500 日 30），'
        '<strong>精選名單 0 場改變</strong>；'
        '2026-11-24 逐筆比對，名單一模一樣（12 檔全同）。'
        '<strong>頁面上已發布的帳本數字不受影響</strong>——那些數字是用修正前的端點規則算的；'
        '新規則只從之後的選股開始作用。</td></tr>'
        '<tr><th class="rowhead">11</th><td><strong>資料庫裡 2020–2025 的整年凍結假價沒有污染這本帳的數字</strong>：'
        '2026-11-28 把上游的污染路徑逐段量完——'
        '凍結假價 → 240 日價格報酬 e240（長線分數 30% 權重）→ 長線精選 → 本帳戶進場池。'
        '只有 2026-08-12～2026-08-28 共 13 個交易日的 e240 端點會落進凍結年，'
        '其中只有 2026-08-12 一場有發佈精選（那一場 1,943 檔候選中有 <strong>94 檔</strong>的 e240 被改寫）。'
        '用同一支程式、<strong>只把那 94 檔的端點價格換成真實收盤</strong>'
        '（獨立血緣 <code>daily_data</code>、端點日期不動）重算：'
        '<strong>當時 59 場發佈的長線精選，0 場改變</strong>；'
        '受影響那一場用當時的規則重現（12／12 一模一樣），換真值後同樣一檔都沒變。'
        '<strong>所以這條缺陷停在「特徵值」層，沒有進到「選股結果」層</strong>。'
        '但它仍然待修（真值在 <code>daily_data</code>，授權後以兩個獨立來源離線重寫），'
        '而且一旦上游規則對 240 日報酬更敏感，這個結論就必須重算。</td></tr>'
        '<tr><th class="rowhead">12</th><td><strong>live 帳戶曾經有一筆成交的價格來自錯位的那一天'
        '（2026-11-28 已修）</strong>：'
        '2026-09-01 與 2026-09-02 兩場已發布精選帶的是 <strong>2026-09-04 那一場的價格與特徵值</strong>'
        '（逐檔比對：24 檔中 23 檔的 <code>close_at_pick</code> 等於資料庫 09-04 的收盤價；'
        '兩場的 e240 逐位相同）；2026-08-31 那一場則整欄是佔位值'
        '（e60／e240 全 0.000000、market_cap 是 0、score 恆為 99.0000）。'
        '本帳原本用「已發布精選的 <code>close_at_pick</code>」當成交價，'
        '所以 <strong>2026-09-01 買進 2308 那一筆成交在 1825.0，而當天真實收盤是 1865.0</strong>'
        '（低 2.14%，等於用還沒發生過的價格成交）。'
        '<strong>2026-11-28 起改成用資料庫當天的收盤價成交</strong>'
        '（同一個引擎、同一個 100 萬口徑、同一個基準、同一套出場規則；'
        '<strong>兩邊是同一段母體：2026-08-12～2026-11-27 共 72 個交易日</strong>）：'
        '105 筆交易變 <strong>97 筆</strong>、'
        '最後權益 824,400 → <strong>767,269</strong>（−57,132 元）、'
        '淨報酬 −17.56% → <strong>−23.27%</strong>、'
        '對基準超額 −1.79pp → <strong>−7.51pp</strong>、'
        '最大回撤 −33.89% → <strong>−36.23%</strong>。'
        '<strong>這是那一段母體的一次量測，不是每次建頁重算</strong>：'
        '之後每多一個交易日，頁面頭條的數字會往前走，'
        '但這組對照永遠停在 2026-11-27 那一段。'
        '<strong>方向是對帳戶不利的</strong>——先前發布的數字比較好看，'
        '那不是策略變好，是那一筆的價格錯了。'
        '這一筆同時量到<strong>這條帳的路徑很脆</strong>：'
        '一個 2.14% 的成交價差就讓交易筆數差 8 筆、最後權益差 6.9%。'
        '<strong>錯位的是已發布的精選列，不是價格</strong>：'
        '資料庫 2026-09-01 那一列本身是乾淨的（1,930 檔中只有 106 檔的 09-01 收盤價與 09-04 相同，'
        '那是價格沒動的巧合）。'
        '<strong>頁面頭條的數字</strong>已經是修正後的版本（帳本每晚重算）；'
        '2026-11-27 那一次發布的版本含著那一筆錯位成交。'
        f'<strong>成交價的來源是數出來的，不是宣稱的</strong>：'
        f'<strong>成交價只有一個來源：資料庫</strong>'
        f'（當天收盤；次日開盤成交時用下一交易日的開盤）。'
        f'已發布的 <code>close_at_pick</code> 欄位'
        f'<strong>永遠不會</strong>被當成成交價'
        f'（2026-11-28 起這條後備路徑已從程式移除）。'
        f'本帳 <strong>{_num(price_src.get("account_trades"))}</strong> 筆成交 → '
        f'<strong>{_num(ps_account.get("db"))}</strong> 筆的價格來自資料庫、'
        f'<strong>{_num(ps_account.get("snapshot"))}</strong> 筆來自顯示欄位、'
        f'<strong>{_num(ps_account.get("missing"))}</strong> 筆因為資料庫沒有當天價格而沒有成交；'
        f'影子帳 <strong>{_num(price_src.get("shadow_trades"))}</strong> 筆成交 → '
        f'<strong>{_num(ps_shadow.get("db"))}</strong> 筆來自資料庫、'
        f'<strong>{_num(ps_shadow.get("snapshot"))}</strong> 筆來自顯示欄位、'
        f'<strong>{_num(ps_shadow.get("missing"))}</strong> 筆因缺價而沒有成交。'
        '<strong>但 live 歷史檔沒有跟著改</strong>：'
        '<code>public/data/ai-ledger-history/</code> 底下的檔案寫的是'
        '<strong>各自出版當天</strong>的權益；它們<strong>沒有被重寫</strong>'
        '——live 記錄的規則是「一場的紀錄永不重寫」，'
        '要改寫已發布的前瞻紀錄是<strong>你的決定</strong>，不是程式自動做的事；'
        + history_lines +
        '<br>這一頁與 <code>public/data/ai-ledger.json</code> 已經是修正後的數字，'
        '要看修正後的 live 權益請以這一頁為準。</td></tr>'
        '<tr><th class="rowhead">13</th><td>'
        + _valuation_row(payload.get('valuation_sample') or {})
        + '</td></tr>'
        '<tr><th class="rowhead">14</th><td>'
        + _second_source_row(payload.get('second_source') or {})
        + '</td></tr>'
        '<tr><th class="rowhead">15</th><td>'
        + _signal_face_row(payload)
        + '</td></tr>'
        '<tr><th class="rowhead">16</th><td>'
        + _risk_face_row(payload)
        + '</td></tr>'
        '<tr><th class="rowhead">17</th><td>'
        + _cost_face_row(payload)
        + '</td></tr>'
        '<tr><th class="rowhead">18</th><td><strong>歷史價格資料的品質</strong>：'
        + _price_data_row(payload.get('extra_stats') or {})
        + '</td></tr>'
        '<tr><th class="rowhead">19</th><td><strong>未還原權值的价格序列</strong>：'
        + _exdiv_face_row(payload.get('extra_stats') or {}, payload)
        + '</td></tr>'
        '<tr><th class="rowhead">20</th><td><strong>雙價格紀律</strong>：'
        + _exdiv_discipline_row(payload.get('extra_stats') or {})
        + '</td></tr>'
        '<tr><th class="rowhead">21</th><td><strong>部位數</strong>：'
        + _position_count_row(payload)
        + '</td></tr>'
        '<tr><th class="rowhead">22</th><td><strong>前瞻 live 段有沒有交易</strong>：'
        + _live_segment_row(payload)
        + '</td></tr>'
        '<tr><th class="rowhead">23</th><td><strong>真錢門檻的機器裁決</strong>：'
        + _verdict_codes_row(payload)
        + '</td></tr>'
        '</tbody></table></section>')

    live_block = ''
    if live:
        live_reliable = live.get('annualisation_reliable')
        version_note = payload.get('live_version_note') or ''
        switch_note = ''
        if version_note:
            switch_note = (f'<p class="caveat">⚠️ {html.escape(version_note)}：'
                           f'live 段每一天用「當日生效的規則版本」判定，沒有回溯套用。'
                           f'切換日 {html.escape(str(payload.get("policy_switch_date") or ""))}。'
                           f'（AIV1：停損 −{abs(POLICIES["AIV1"]["stop_loss"]) * 100:.0f}%、'
                           f'MDD 容許 {POLICIES["AIV1"]["mdd_tolerance"] * 100:.0f}%、收盤成交；'
                           f'AIV2：停損 −{abs(POLICIES["AIV2"]["stop_loss"]) * 100:.0f}%、'
                           f'MDD 容許 {POLICIES["AIV2"]["mdd_tolerance"] * 100:.0f}%、次日開盤成交）</p>')
        old_live = payload.get('live_metrics_published_days_only') or {}
        old_live_row = ''
        if old_live:
            old_live_row = (
                f'<tr><th class="rowhead">舊口徑（對照）</th>'
                f'<td class="num {_dir(old_live.get("net_return"))}">{_pct(old_live.get("net_return"))}</td>'
                f'<td class="num {_dir(old_live.get("benchmark_return"))}">{_pct(old_live.get("benchmark_return"))}</td>'
                f'<td class="num {_dir(old_live.get("excess"))}">{_pp(old_live.get("excess"))}</td>'
                f'<td class="num">{_pct(old_live.get("savings_period_return"))}</td>'
                f'<td class="num {_dir(old_live.get("excess_vs_savings"))}">{_pp(old_live.get("excess_vs_savings"))}</td>'
                f'<td class="num {_dir(old_live.get("annualised_net_return"))}">{_pct(old_live.get("annualised_net_return"))}</td>'
                f'<td class="num {_dir(old_live.get("max_drawdown"))}">{_pct(old_live.get("max_drawdown"))}</td></tr>')
        live_block = (
            f'<h3>live 記錄（自 {html.escape(payload["live_start"])} 起，{live.get("sessions", 0)} 個交易日）</h3>'
            '<table><tr><th class="rowhead"></th><th>淨報酬</th><th>基準</th><th>超額</th>'
            '<th>同期存款</th><th>超額 vs 同期存款</th><th>年化</th><th>最大回撤</th></tr>'
            f'<tr><th class="rowhead">帳戶</th><td class="num {_dir(live.get("net_return"))}">{_pct(live.get("net_return"))}</td>'
            f'<td class="num {_dir(live.get("benchmark_return"))}">{_pct(live.get("benchmark_return"))}</td>'
            f'<td class="num {_dir(live.get("excess"))}">{_pp(live.get("excess"))}</td>'
            f'<td class="num">{_pct(live.get("savings_period_return"))}</td>'
            f'<td class="num {_dir(live.get("excess_vs_savings"))}">{_pp(live.get("excess_vs_savings"))}</td>'
            f'<td class="num {_dir(live.get("annualised_net_return"))}">{_pct(live.get("annualised_net_return"))}</td>'
            f'<td class="num {_dir(live.get("max_drawdown"))}">{_pct(live.get("max_drawdown"))}</td></tr>'
            + old_live_row + '</table>'
            + switch_note
            + ('' if live_reliable else
               '<p class="caveat">⚠️ 樣本不足：live 段只有 '
               f'{live.get("sessions", 0)} 個交易日，年化數字僅供參考，不可與 1.7% 直接比較。</p>'))


    # ---- the old rule calendar, side by side: the numbers the account used
    # to report (exits were only evaluated on days with a published list).
    old_calendar = payload.get('metrics_published_days_only') or {}
    old_live = payload.get('live_metrics_published_days_only') or {}
    old_calendar_row = ''
    if old_calendar:
        old_calendar_row = (
            '<tr><th class="rowhead">舊口徑（規則只在「有發佈精選」的日子評估）</th>'
            f'<td class="num">{_pct(old_calendar.get("benchmark_return"))}</td>'
            f'<td class="num {_dir(old_calendar.get("excess"))}">{_pp(old_calendar.get("excess"))}</td>'
            f'<td class="num">{_pct(old_calendar.get("savings_period_return"))}</td>'
            f'<td class="num {_dir(old_calendar.get("excess_vs_savings"))}">{_pp(old_calendar.get("excess_vs_savings"))}</td>'
            f'<td class="num {_dir(old_calendar.get("annualised_net_return"))}">{_pct(old_calendar.get("annualised_net_return"))}</td>'
            f'<td class="num {_dir(old_calendar.get("annualised_excess_vs_savings"))}">{_pp(old_calendar.get("annualised_excess_vs_savings"))}</td>'
            '<td class="num muted">已修正，僅供對照</td></tr>')

    # ---- rule version x fill model, same sample, same benchmark
    comparison = payload.get('rule_comparison') or {}
    comparison_rows = ''
    for key in ('AIV1_FILL-CLOSE', 'AIV1_FILL-NEXT-OPEN',
                'AIV2_FILL-CLOSE', 'AIV2_FILL-NEXT-OPEN'):
        block = comparison.get(key) or {}
        m = block.get('metrics') or {}
        if not m:
            continue
        version, fill = key.split('_', 1)
        executable = '可執行' if fill == 'FILL-NEXT-OPEN' else '僅整股'
        comparison_rows += (
            f'<tr><th class="rowhead">{html.escape(version)} · {html.escape(fill)}</th>'
            f'<td class="num {_dir(m.get("net_return"))}">{_pct(m.get("net_return"))}</td>'
            f'<td class="num {_dir(m.get("benchmark_return"))}">{_pct(m.get("benchmark_return"))}</td>'
            f'<td class="num {_dir(m.get("excess"))}">{_pp(m.get("excess"))}</td>'
            f'<td class="num">{_pct(block.get("avg_exposure"))}</td>'
            f'<td class="num {_dir(block.get("excess_vs_exposure_paired"))}">{_pp(block.get("excess_vs_exposure_paired"))}</td>'
            f'<td class="num {_dir(m.get("max_drawdown"))}">{_pct(m.get("max_drawdown"))}</td>'
            f'<td class="num">{block.get("buys", 0)}</td>'
            f'<td class="num muted">{html.escape(executable)}</td></tr>')
    # How to read that table: five numbers decide, the rest is explanation.
    # Writing the five down here stops the table from being read as "the
    # combination with the nicest number wins".
    comparison_note = (
        '<p class="caveat">⚠️ <strong>這張表怎麼讀：只有五個數字參與判定。</strong>'
        '①淨報酬（年化後要贏過 %s／年的銀行定存線）；'
        '②對等權市場的超額（要 &gt; 0）；'
        '③對曝險配對市場的超額（要 &gt; 0——多數日子是空倉時，賺錢要贏過「同樣曝險下的市場」）；'
        '④最大回撤（要 ≤ %s）；'
        '⑤買進次數（交易成本從這裡來，買得越多、剩下的越少）。'
        '<br>其餘欄位是說明用的，不參與判定。'
        '四個組合用的是同一段母體、同一個基準、同一套出場規則，'
        '差別只有規則版本與成交模型——所以差出來的數字是規則造成的，不是母體造成的。</p>'
        % (html.escape('%.2f%%' % (SAVINGS_RATE * 100)),
           html.escape(_pct(RULES['max_drawdown']))))

    # ---- the kill switch: the state right now, and what it would have done
    kill = payload.get('kill_switch') or {}
    # the live account's first live day under the counterfactual: it did not
    # trade at all, so its "0.00%" is not a strategy result
    # Two counterfactuals live here, and they must not be confused with the real
    # live account (whose own breaker is still CLOSED, 0 blocked days):  the
    # circuit breaker as implemented, and the legacy "never resume" control.
    kill_live_day = {}
    kill_never_day = {}
    for row in kill.get('comparison') or []:
        if (row.get('base') or '').startswith('AIV2') and row.get('pool', '').startswith('live'):
            k = row.get('kill') or {}
            entry = {
                'mode': row.get('mode'),
                'first_trigger': k.get('first_trigger'),
                'last_trigger': k.get('last_trigger'),
                'next_half_open': k.get('next_half_open'),
                'blocked_days': k.get('blocked_days'),
                'tradable_days': k.get('tradable_days'),
                'breaker_sessions': k.get('breaker_sessions'),
                'live_net': row.get('live_net'),
                'live_excess': row.get('live_excess'),
                'live_sessions': row.get('live_sessions'),
            }
            mode = row.get('mode') or ''
            if mode.startswith('熔斷器'):
                kill_live_day = entry
            elif mode.startswith('一旦觸發'):
                kill_never_day = entry
    kill_first_caveat = ''
    if kill_live_day or kill_never_day:
        live_market = (live.get('benchmark_return')
                       if isinstance(live, dict) else None)
        parts = []
        if kill_live_day:
            parts.append(
                '現行熔斷器在回溯段自 '
                f'{html.escape(str(kill_live_day.get("first_trigger") or "—"))} 起停止進場、'
                f'停了 <strong>{kill_live_day.get("blocked_days", 0)} 個交易日</strong>'
                f'（下一個半開日 {html.escape(str(kill_live_day.get("next_half_open") or "—"))}）')
        if kill_never_day:
            parts.append(
                '「一旦觸發就永不恢復」的對照組停了 '
                f'<strong>{kill_never_day.get("blocked_days", 0)} 個交易日</strong>'
                f'（該組 {kill_never_day.get("breaker_sessions", 0)} 個 session 中可交易 '
                f'{kill_never_day.get("tradable_days", 0)} 天）')
        ref = kill_live_day or kill_never_day
        kill_first_caveat = (
            '⚠️ <strong>若這個保護從記錄第一天就在運作（反事實對照組，不是實際發生過的事）</strong>：'
            + '；'.join(parts) + '。'
            '該組 live 段第一天的 '
            f'<strong>{_pct(ref.get("live_net"))} 是「沒有下單」，不是策略賺到</strong>'
            f'（同期市場 {_pct(live_market)}，那 {_pp(ref.get("live_excess"))} 的表面超額全部來自空倉）。'
            '<strong>真正的 live 帳戶尚未動作過</strong>（它的熔斷器仍在 CLOSED、停止進場 0 天；'
            'live 段還不夠一個 20 天判定視窗）。'
            '<strong>但 Walter 照單下單前必須知道：這個機制一旦動作，他的帳戶初期可能整段不交易。</strong>')
    kill_status_rows = ''
    for account, rows in (('live 帳戶', kill.get('live_account') or []),
                          ('影子帳 H3', kill.get('shadow_account') or [])):
        for row in rows:
            implemented = '✅ 已實作' if row.get('implemented') else '❌ 尚未實作（凍結紀錄）'
            kill_status_rows += (
                f'<tr><th class="rowhead">{html.escape(account)}</th>'
                f'<td>{html.escape(str(row.get("rule_version") or ""))}</td>'
                f'<td>{implemented}</td>'
                f'<td class="num">{row.get("segment_sessions", 0)}</td>'
                f'<td class="num">{row.get("windows_judged", 0)}／{row.get("windows_passed", 0)}</td>'
                f'<td class="num">{html.escape(str(row.get("state") or "CLOSED"))}</td>'
                f'<td class="num">{row.get("counter", 0)}／{row.get("counter_max", 3)}</td>'
                f'<td class="num">{row.get("blocked_days", 0)}</td>'
                f'<td class="num">{html.escape(str(row.get("last_trigger") or "—"))}</td>'
                f'<td class="num">{html.escape(str(row.get("next_half_open") or "—"))}</td></tr>')
    kill_compare_rows = ''
    for row in kill.get('comparison') or []:
        k = row.get('kill') or {}
        kill_compare_rows += (
            f'<tr><th class="rowhead">{html.escape(str(row.get("base") or ""))}</th>'
            f'<td>{html.escape(str(row.get("pool") or ""))}</td>'
            f'<td>{html.escape(str(row.get("mode") or ""))}</td>'
            f'<td class="num {_dir(row.get("net"))}">{_pct(row.get("net"))}</td>'
            f'<td class="num">{_pct(row.get("exposure"), 1)}</td>'
            f'<td class="num {_dir(row.get("vs_paired"))}">{_pp(row.get("vs_paired"))}</td>'
            f'<td class="num">{_pct(row.get("mdd"))}</td>'
            f'<td class="num">{row.get("buys", 0)}</td>'
            f'<td class="num">{k.get("blocked_days", 0)}</td>'
            f'<td class="num">{html.escape(str(k.get("first_trigger") or "—"))}</td>'
            f'<td class="num">{html.escape(str(k.get("last_trigger") or "—"))}</td>'
            f'<td class="num {_dir(row.get("live_net"))}">{_pct(row.get("live_net"))}</td>'
            f'<td class="num">{_pct(k.get("tradable_ratio"), 1)}</td></tr>')

    # ---- the circuit breaker: the state machine, and where it stands now
    circuit = kill.get('circuit') or {}
    circuit_rows = ''
    for st in circuit.get('states') or []:
        circuit_rows += (
            f'<tr><th class="rowhead">{html.escape(str(st.get("id") or ""))}</th>'
            f'<td>{html.escape(str(st.get("entries") or ""))}</td>'
            f'<td>{html.escape(str(st.get("counter") or ""))}</td>'
            f'<td>{html.escape(str(st.get("verdict") or ""))}</td>'
            f'<td>{html.escape(str(st.get("exit") or ""))}</td></tr>')
    # the live account's own state (the version in force today)
    circuit_now_row = {}
    for row in kill.get('live_account') or []:
        if row.get('rule_version') == (payload.get('rule_version') or 'AIV2'):
            circuit_now_row = row
    if not circuit_now_row:
        for row in kill.get('live_account') or []:
            circuit_now_row = row
    circuit_state = (circuit_now_row.get('state') or 'CLOSED')
    circuit_now_rows = ''
    for label, value in (
            ('目前狀態', circuit_state),
            ('計數器', f'{circuit_now_row.get("counter", 0)}／{circuit_now_row.get("counter_max", 3)}'),
            ('觸發日（首次）', circuit_now_row.get('first_trigger') or '—'),
            ('最後觸發日', circuit_now_row.get('last_trigger') or '—'),
            ('已擋天數', circuit_now_row.get('blocked_days', 0)),
            ('冷卻天數（K）', circuit_now_row.get('cooldown_days', RULES['circuit_cooldown_days'])),
            ('下次半開日期', circuit_now_row.get('next_half_open') or '—'),
            ('半開次數', circuit_now_row.get('half_opens', 0)),
            ('恢復次數（半開後達線）', circuit_now_row.get('resumes', 0)),
            ('各狀態天數', '／'.join(
                f'{k} {(circuit_now_row.get("days_in_state") or {}).get(k, 0)}'
                for k in ('CLOSED', 'OPEN', 'HALF-OPEN'))),
            ('可交易天數占比（帳戶能進場的天數／segment 天數）',
             f'{circuit_now_row.get("segment_tradable_days", 0)}／{circuit_now_row.get("breaker_sessions", 0)}'
             f'＝{_pct(circuit_now_row.get("tradable_ratio"), 1)}'),
            ('判定頻率', f'每 {circuit_now_row.get("judge_every_sessions", RULES["survive_window"])} 個交易日完成一個視窗、判定一次'),
            ('已判定／達線視窗', f'{circuit_now_row.get("windows_judged", 0)}／{circuit_now_row.get("windows_passed", 0)}')):
        circuit_now_rows += (
            f'<tr><th class="rowhead">{html.escape(label)}</th>'
            f'<td class="num">{html.escape(str(value))}</td></tr>')
    transition_text = ''
    transitions = circuit_now_row.get('transitions') or []
    if transitions:
        transition_text = '；'.join(
            f'{t.get("date")} {t.get("from")}→{t.get("to")}' for t in transitions[:8])
        if len(transitions) > 8:
            transition_text += f' …（共 {len(transitions)} 次）'
    else:
        transition_text = '尚無狀態轉換'

    # the three switch settings of the live entry rule, side by side.  The
    # numbers are read from the payload instead of being written into the
    # text: a hard-coded number on a public page goes stale the moment the
    # engine changes, and a stale number is a lie.
    kill_off_row, kill_breaker_row, kill_never_row = {}, {}, {}
    for row in kill.get('comparison') or []:
        if not (row.get('base') or '').startswith('AIV2'):
            continue
        if not (row.get('pool') or '').startswith('live'):
            continue
        mode = row.get('mode') or ''
        if mode.startswith('關閉'):
            kill_off_row = row
        elif mode.startswith('熔斷器'):
            kill_breaker_row = row
        elif mode.startswith('一旦觸發'):
            kill_never_row = row
    kill_cost_caveat = ''
    if kill_off_row and kill_never_row:
        kill_cost_caveat = (
            '在這段母體上，live 進場規則：'
            f'kill switch <strong>關閉</strong> = <strong>{_pct(kill_off_row.get("net"))}</strong>；'
            f'<strong>熔斷器</strong>（新版）= <strong>{_pct(kill_breaker_row.get("net")) if kill_breaker_row else "—"}</strong>；'
            f'<strong>一旦觸發就永不恢復</strong>（舊版那個空帳戶的行為）= '
            f'<strong>{_pct(kill_never_row.get("net"))}</strong>。'
            '<strong>注意「永不恢復」那一欄的漂亮數字不是策略賺到</strong>——'
            '那是帳戶被凍結成空倉後的 0 曝險結果；'
            '舊版純計數器在 2024 熱計數器情境就是這樣：242／242 天全被擋、報酬 0.00%、0 筆買進。'
            '<strong>新版熔斷器把那個空帳戶變成會重新進場的帳戶，數字因此變難看</strong>'
            '（2024 熱計數器實測，<strong>資料庫母體</strong>：新版四個準則 −41.91%／−20.88%／−15.32%／−56.49%，'
            '買進 209～800 筆、曝險 63.5%～80.1%、可交易天數占比 87.5%～91.7%）——'
            '<strong>但那才是真實的策略結果</strong>。'
            '<strong>它的真實定位是「小幅風險降低器」，不是「救命保護」</strong>：'
            '同一段母體上，熔斷器相對 kill OFF 的增益只有 <strong>+3.1／+0.03／+2.8／+5.3pp</strong>'
            '（四個準則）——<strong>它不能救一個沒有 edge 的策略，只能少賺一點點虧損</strong>。'
            '<strong>但那四個數字建在有整年凍結假價的資料庫母體上</strong>：'
            '2026-11-28 用乾淨價格重測同一套母體定義（同一個進場池規則、同一段 2024 regime、'
            '同一個引擎與口徑），熔斷器相對 kill OFF 變成 '
            '<strong>−1.07／+1.98／+3.06pp</strong>（A／B／D；市值準則在乾淨快取上量不到，'
            '因為沒有 point-in-time 股數）——<strong>連「增益的正負號」都會變</strong>，'
            '所以任何歷史母體上的熔斷器數字都必須標明它建在哪一種資料上。'
            '<strong>而且母體的組成本身也會跟著變</strong>：同一個量測窗'
            '（2023-01-02～2024-12-31）的進場池中位規模，'
            '資料庫母體 382、乾淨母體 406 → '
            '<strong>差異不只來自價格，也來自錯價改變了哪些股票進得去</strong>。')

    # ---- D057: the breaker measured on two regimes with clean prices
    breaker_ev = payload.get('breaker_regime_evidence') or {}
    breaker_rows = ''
    for reg in breaker_ev.get('regimes') or []:
        for row in reg.get('rows') or []:
            windows = row.get('windows')
            breaker_rows += (
                f'<tr><th class="rowhead">{html.escape(str(row.get("criterion") or ""))}</th>'
                f'<td>{html.escape(str(reg.get("regime") or ""))}</td>'
                f'<td>{html.escape(str(row.get("mode") or ""))}</td>'
                f'<td class="num {_dir(row.get("net"))}">{_pct(row.get("net"))}</td>'
                f'<td class="num {_dir(row.get("xsp"))}">{_pp(row.get("xsp"))}</td>'
                f'<td class="num">{_pct(row.get("exposure"), 1)}</td>'
                f'<td class="num">{row.get("buys", 0)}</td>'
                f'<td class="num">{row.get("blocked", 0)}</td>'
                f'<td class="num">{_pct(row.get("tradable"), 1)}</td>'
                f'<td class="num">{"—" if windows is None else windows}</td></tr>')
    breaker_ev_note = html.escape(str(breaker_ev.get('rule') or ''))
    breaker_ev_anchor = html.escape(str(breaker_ev.get('anchor') or ''))
    breaker_ev_db = html.escape(str(breaker_ev.get('db_2020h1') or ''))
    breaker_ev_finding = html.escape(str(breaker_ev.get('note') or ''))
    breaker_ev_caveat = html.escape(str(breaker_ev.get('caveat') or ''))

    # ---- the 32 execution combinations
    grid = payload.get('execution_grid') or {}
    grid_rows = ''
    for row in grid.get('rows') or []:
        grid_rows += (
            f'<tr><th class="rowhead">{html.escape(str(row.get("pool") or ""))}</th>'
            f'<td>{html.escape(str(row.get("lot") or ""))}</td>'
            f'<td>{html.escape(str(row.get("fill") or ""))}</td>'
            f'<td class="num">{row.get("n", 0)}</td>'
            f'<td class="num {_dir(row.get("net"))}">{_pct(row.get("net"))}</td>'
            f'<td class="num">{_pct(row.get("exposure"), 1)}</td>'
            f'<td class="num {_dir(row.get("vs_paired"))}">{_pp(row.get("vs_paired"))}</td>'
            f'<td class="num">{_pct(row.get("mdd"))}</td>'
            f'<td class="num">{row.get("buys", 0)}</td></tr>')
    grid_note = html.escape(str(grid.get('note') or ''))
    ai_ledger_window = RULES['survive_window']
    ai_ledger_periods = RULES['kill_switch_periods']
    bench_level = None
    for point in reversed(payload.get('benchmark') or []):
        if point.get('level') is not None:
            bench_level = point['level']
            break
    grid_market = f'{((bench_level or 1.0) - 1) * 100:+.2f}%'
    live_cells = [r for r in grid.get('rows') or [] if str(r.get('pool') or '').startswith('live')]
    h3_cells = [r for r in grid.get('rows') or [] if str(r.get('pool') or '').startswith('H3')]
    best_live = max((r.get('net') or 0 for r in live_cells), default=0.0)
    grid_split = (
        f'精確地說：{len(grid.get("rows") or [])} 格裡有 {len(live_cells)} 格是 live 進場規則'
        f'（全部為負，最好的一格 {best_live*100:+.2f}%）、'
        f'另外 {len(h3_cells)} 格是 H3 影子帳（{sum(1 for r in h3_cells if (r.get("net") or 0) > 0)} 格為正）。')

    # ---- Walter's own account: 300萬, odd lots
    walter = payload.get('walter_account') or {}
    walter_rows = ''
    for label, key in (('零股（可執行口徑）', 'odd_lots'), ('整股（已解除的限制，對照）', 'whole_lots')):
        block = walter.get(key) or {}
        m = block.get('metrics') or {}
        if not m:
            continue
        walter_rows += (
            f'<tr><th class="rowhead">{html.escape(label)}</th>'
            f'<td class="num {_dir(m.get("net_return"))}">{_pct(m.get("net_return"))}</td>'
            f'<td class="num {_dir(m.get("excess"))}">{_pp(m.get("excess"))}</td>'
            f'<td class="num {_dir(m.get("excess_vs_savings"))}">{_pp(m.get("excess_vs_savings"))}</td>'
            f'<td class="num">{_pct(block.get("avg_exposure"))}</td>'
            f'<td class="num {_dir(block.get("excess_vs_exposure_paired"))}">{_pp(block.get("excess_vs_exposure_paired"))}</td>'
            f'<td class="num {_dir(m.get("max_drawdown"))}">{_pct(m.get("max_drawdown"))}</td>'
            f'<td class="num">{block.get("buys", 0)}</td>'
            f'<td class="num">{block.get("distinct_names", 0)}</td>'
            f'<td class="num">{_pct(block.get("avg_effective_rate"), 3)}</td>'
            f'<td class="num">{_pct(block.get("max_effective_rate"), 3)}</td></tr>')

    # ---- the final verdict block (D050 / D054): one fact per line
    verdict_lines_block = ''
    for line in (payload.get('final_verdict') or []):
        verdict_lines_block += ('<p class="fv %s">%s</p>'
                                % (line.get('cls') or 'info',
                                   html.escape(str(line.get('text') or ''))))

    # ---- the signal density and the concentration of the signal
    sig = payload.get('signal_stats') or {}
    conc = sig.get('concentration') or {}
    extra = payload.get('extra_stats') or {}
    density_rows = ''
    density_items = (
        ('帳戶軌平均部位數', sig.get('account_avg_positions'), 'num',
         '由權益曲線實測；規則上限 6 檔'),
        ('影子軌平均部位數', sig.get('shadow_avg_positions'), 'num',
         '由權益曲線實測；規則上限 6 檔'),
        ('發佈交易日數', sig.get('published_sessions'), 'num',
         '帳本自己的母體（2026 起）'),
        ('影子軌零訊號日占比', sig.get('mr_empty_share'), 'pct',
         '帳本自己的母體：發佈日裡沒有任何標的符合進場條件'),
        ('全歷史零訊號日占比', conc.get('zero_signal_share'), 'pct',
         '重建的 2020-2026 母體（母體與上一列不同，不可混用）'),
        ('訊號事件數', conc.get('events'), 'num', '全歷史母體'),
        ('訊號事件的標的數', conc.get('tickers'), 'num',
         '全歷史母體：事件的集中度'),
    )
    for label, value, kind, note in density_items:
        if value is None:
            continue
        shown = _pct(value) if kind == 'pct' else _num(value)
        density_rows += ('<tr><th class="rowhead">%s</th><td class="num">%s</td>'
                         '<td class="muted">%s</td></tr>'
                         % (html.escape(label), shown, html.escape(note)))

    # ---- the forward excess of the signal itself (event study)
    study = extra.get('event_study') or {}
    horizons = study.get('horizons') or []
    years = study.get('by_year') or []
    event_study_block = ''
    if horizons or years:
        if horizons:
            event_study_block += (
                '<table><thead><tr><th class="rowhead">持有期</th><th>平均超額</th>'
                '<th>勝率</th><th>t 值</th><th>事件數</th></tr></thead><tbody>')
            for row in horizons:
                event_study_block += (
                    '<tr><th class="rowhead">%s 個交易日</th>'
                    '<td class="num %s">%s</td>'
                    '<td class="num">%s</td><td class="num">%s</td>'
                    '<td class="num">%s</td></tr>'
                    % (html.escape(str(row.get('days'))),
                       _dir(row.get('mean')), _pp(row.get('mean')),
                       _pct(row.get('hit'), 1), _num(row.get('t')),
                       _num(row.get('n'))))
            event_study_block += '</tbody></table>'
        if years:
            event_study_block += (
                '<h3>逐年（%s 個交易日）</h3>'
                '<table><thead><tr><th class="rowhead">年份</th><th>平均超額</th>'
                '<th>事件數</th></tr></thead><tbody>'
                % html.escape(str(study.get('horizon_label') or 20)))
            for row in years:
                event_study_block += (
                    '<tr><th class="rowhead">%s</th>'
                    '<td class="num %s">%s</td><td class="num">%s</td></tr>'
                    % (html.escape(str(row.get('year'))), _dir(row.get('mean')),
                       _pp(row.get('mean')), _num(row.get('n'))))
            event_study_block += '</tbody></table>'
        event_study_block += (
            '<p class="caveat">⚠️ 這是<strong>訊號層級</strong>的前瞻超額，'
            '不是帳戶層級的結果：訊號有 edge ≠ 帳戶賺得到錢，帳戶還要付成本、'
            '而且很多日子根本沒有訊號可買。</p>')
        if study.get('population'):
            event_study_block += ('<p class="muted">母體：%s</p>'
                                  % html.escape(str(study['population'])))
        if extra.get('generated_at'):
            event_study_block += (
                '<p class="muted">量測時間：%s；價格健全性檢查：%s。</p>'
                % (html.escape(str(extra.get('generated_at'))),
                   html.escape(str(extra.get('price_sanity_verdict') or '未載入'))))

    # ---- the regime table: the signal's excess -> what the account got
    regime_rows = ''
    for regime in (extra.get('regimes') or []):
        for key, label in (('signal_only', '只持有訊號'),
                            ('full_pool', '持有全池等權')):
            block = regime.get(key) or {}
            if not block:
                continue
            regime_rows += (
                '<tr><th class="rowhead">%s</th><td class="muted">%s</td>'
                '<td class="num">%s</td><td class="num">%s</td>'
                '<td class="num">%s</td><td class="num">%s</td>'
                '<td class="num %s">%s</td></tr>'
                % (html.escape(str(regime.get('regime'))), html.escape(label),
                   _pct(block.get('zero_signal_share')),
                   _num(block.get('avg_signals')),
                   _pct(block.get('avg_exposure')),
                   _num(block.get('avg_positions')),
                   _dir(block.get('exposure_paired_excess')),
                   _pp(block.get('exposure_paired_excess'))))
    regime_block = ''
    if regime_rows:
        regime_block = (
            '<table><thead><tr><th class="rowhead">regime</th><th>口徑</th>'
            '<th>零訊號日占比</th><th>平均訊號數</th><th>平均曝險</th>'
            '<th>平均部位數</th><th>曝險配對超額</th></tr></thead>'
            '<tbody>%s</tbody></table>' % regime_rows)

    page = f"""<!DOCTYPE html>
<html lang="zh-Hant">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>🧾 AI 帳 — {date}</title>
<style>
:root {{ --bg:#0a0e1a; --panel:#131b2e; --ink:#e6ecf5; --muted:#8aa0c0; --acc:#5fb1ff;
  --border:#1f2942; --red:#ec7063; --green:#58d68d; --amber:#f5b041; }}
* {{ box-sizing: border-box; }}
body {{ margin:0; background:var(--bg); color:var(--ink);
  font-family:-apple-system,"Microsoft JhengHei","Noto Sans TC",system-ui,sans-serif; line-height:1.5; }}
a {{ color:inherit; text-decoration:none; }}
.module-tabs {{ max-width:1500px; margin:0 auto; padding:24px 24px 0; display:flex; flex-wrap:wrap; gap:6px; }}
.mod-tab {{ padding:7px 14px; border:1px solid var(--border); border-radius:8px; color:var(--muted); font-size:.85rem; }}
.mod-tab:hover {{ background:var(--panel); color:var(--ink); }}
.mod-tab.active {{ background:var(--acc); color:#000; border-color:var(--acc); font-weight:600; }}
.hdr {{ max-width:1500px; margin:0 auto; padding:20px 24px 10px; }}
.hdr h1 {{ margin:0 0 6px; font-size:1.6rem; }}
.hdr .sub {{ color:var(--muted); font-size:.92rem; margin:0 0 10px; }}
.hdr .meta {{ display:flex; flex-wrap:wrap; gap:8px; font-size:.82rem; }}
.hdr .pill {{ background:var(--panel); border:1px solid var(--border); border-radius:14px; padding:4px 12px; color:var(--muted); }}
.hdr .pill b {{ color:var(--ink); }}
main {{ max-width:1500px; margin:0 auto; padding:10px 24px 60px; }}
section {{ background:var(--panel); border:1px solid var(--border); border-radius:12px; padding:14px 16px; margin:0 0 16px; }}
section h2 {{ margin:0 0 8px; font-size:1.02rem; }}
section h3 {{ margin:14px 0 4px; font-size:.9rem; }}
table {{ width:100%; border-collapse:collapse; font-size:.83rem; }}
th {{ text-align:left; padding:7px 10px; color:var(--muted); border-bottom:1px solid var(--border); font-weight:600; white-space:nowrap; }}
td {{ padding:6px 10px; border-bottom:1px solid rgba(31,41,66,.6); vertical-align:top; }}
td.num {{ text-align:right; white-space:nowrap; font-variant-numeric:tabular-nums; }}
td.ticker {{ white-space:nowrap; }}
td.ticker a {{ color:var(--acc); font-weight:600; }}
td.ticker .co {{ display:block; color:var(--muted); font-size:.74rem; max-width:9rem; overflow:hidden; text-overflow:ellipsis; }}
td.ind {{ color:var(--muted); max-width:6rem; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
td.act {{ font-weight:600; }}
td.reason {{ color:var(--muted); max-width:15rem; overflow:hidden; text-overflow:ellipsis; white-space:nowrap; }}
th.rowhead {{ color:var(--muted); font-weight:500; }}
.up {{ color:var(--red); }}
.down {{ color:var(--green); }}
.muted {{ color:var(--muted); }}
.verdict {{ font-size:.92rem; }}
.verdict.has_edge {{ color:var(--green); }}
.verdict.no_edge {{ color:var(--red); }}
.verdict.unknown {{ color:var(--muted); }}
.caveat {{ color:var(--amber); font-size:.82rem; margin:4px 0 0; }}
.chart {{ width:100%; height:180px; }}
.chart .eq {{ fill:none; stroke:var(--acc); stroke-width:2; }}
.chart .bm {{ fill:none; stroke:var(--muted); stroke-width:1.5; stroke-dasharray:4 4; }}
.legend {{ display:flex; gap:16px; font-size:.78rem; color:var(--muted); margin:6px 0 0; }}
.sw {{ display:inline-block; width:18px; height:3px; vertical-align:middle; margin-right:5px; }}
.sw.eq {{ background:var(--acc); }}
.sw.bm {{ background:var(--muted); }}
.fv {{ margin:0 0 6px; font-size:.92rem; }}
.fv.bad {{ color:var(--red); }}
.fv.warn {{ color:var(--amber); }}
.fv.ok {{ color:var(--green); }}
.fv.info {{ color:var(--ink); }}
</style>
</head>
<body>
<nav class="module-tabs">
  <a class="mod-tab" href="readme.html">🏠 首頁</a>
  <a class="mod-tab" href="danger.html">⚠️ 危險名單</a>
  <a class="mod-tab active" href="ai-ledger.html">🧾 AI 帳</a>
  <a class="mod-tab" href="watchlist.html">📊 24 檔精選</a>
  <a class="mod-tab" href="watchlist-history.html">📜 精選歷史</a>
  <a class="mod-tab" href="sectors.html">🌊 板塊輪動</a>
  <a class="mod-tab" href="chips.html">💎 籌碼排行</a>
  <a class="mod-tab" href="concepts.html">🔥 概念股</a>
  <a class="mod-tab" href="chips-advanced.html">📡 籌碼進階</a>
  <a class="mod-tab" href="chips-history.html">🕐 歷史回看</a>
  <a class="mod-tab" href="monitor.html">📲 籌碼監控</a>
</nav>
<div class="hdr">
  <h1>🧾 AI 帳</h1>
  <p class="sub">AI 自己挑、自己買賣的模擬帳戶 — 規則固定、帳本 append-only、績效對同一批交易日的等權全市場</p>
  <div class="meta">
    <div class="pill">📅 資料日 <b>{date}</b></div>
    <div class="pill">💰 權益 <b>{_money(total.get("final_equity"))}</b></div>
    <div class="pill">💵 現金 <b>{_money(total.get("cash"))}</b></div>
    <div class="pill">📦 部位 <b>{total.get("positions", 0)}</b></div>
    <div class="pill">📈 淨報酬 <b class="{_dir(total.get("net_return"))}">{_pct(total.get("net_return"))}</b></div>
    <div class="pill">⚖️ 超額 <b class="{_dir(total.get("excess"))}">{_pp(total.get("excess"))}</b></div>
    <div class="pill">🏦 超額 vs 存款 <b class="{_dir(total.get("excess_vs_savings"))}">{_pp(total.get("excess_vs_savings"))}</b></div>
    <div class="pill">🔻 最大回撤 <b>{_pct(total.get("max_drawdown"))}</b></div>
    <div class="pill">🧭 規則版本 <b>{html.escape(payload["rule_version"])}</b></div>
    <div class="pill">📏 基準口徑 <b>{html.escape(payload.get("benchmark_version") or BENCHMARK_VERSION)}</b></div>
  </div>
</div>
<main>
<section>
  <h2>最終判定（先看這裡）</h2>
{verdict_lines_block}
  <p class="caveat">⚠️ 這一頁是帳本的自我審計，不是績效保證。每一個數字都是量測出來的，
  沒量到的就寫「未載入」，不會用句話補。</p>
</section>
<section>
  <h2>判定</h2>
  <p class="verdict {verdict}">{mark} <b>{html.escape(payload.get("verdict_note") or "")}</b></p>
  <p class="caveat">⚠️ 這一頁是帳本的自我審計，不是績效保證。規則是在看過資料之後定的，
  所以 {html.escape(payload["live_start"])} 之前那段是回溯（含事後偏差），之後才是乾淨的前瞻紀錄。
  進場規則至今沒有被證明有效——帳本只是把市場的漲跌用同一套規則重演一遍。</p>
  <p class="caveat">{kill_first_caveat}</p>
  <p class="caveat">⚠️ <strong>live 帳戶跑的進場規則，在 32 個執行組合裡沒有一格是正的</strong>；
  唯一有正訊號的 H3 在影子帳裡、不會下單。
  {grid_split}
  換句話說：這套進場規則在這段母體上沒有可用的 edge，
  而唯一看起來賺錢的那幾格，架構上就不會成交。</p>
  <table>
    <thead><tr><th class="rowhead">口徑</th><th>市場基準</th><th>超額</th>
    <th>同期存款 {payload.get("savings_rate", SAVINGS_RATE)*100:.1f}%/年</th>
    <th>超額 vs 同期存款</th><th>年化</th><th>年化 vs {payload.get("savings_rate", SAVINGS_RATE)*100:.1f}%</th></tr></thead>
    <tbody>
      <tr><th class="rowhead">{html.escape(payload.get("benchmark_version") or BENCHMARK_VERSION)}（現行）</th>
      <td class="num {_dir(total.get("benchmark_return"))}">{_pct(total.get("benchmark_return"))}</td>
      <td class="num {_dir(total.get("excess"))}">{_pp(total.get("excess"))}</td>
      <td class="num">{_pct(total.get("savings_period_return"))}</td>
      <td class="num {_dir(total.get("excess_vs_savings"))}">{_pp(total.get("excess_vs_savings"))}</td>
      <td class="num {_dir(total.get("annualised_net_return"))}">{_pct(total.get("annualised_net_return"))}</td>
      <td class="num {_dir(total.get("annualised_excess_vs_savings"))}">{_pp(total.get("annualised_excess_vs_savings"))}</td></tr>
      {legacy_row}
      {old_calendar_row}
    </tbody>
  </table>
  <p class="caveat">{benchmark_note}</p>
  {live_block}
</section>
<section>
  <h2>訊號密度與曝險</h2>
  <table>
    <thead><tr><th class="rowhead">量測項目</th><th>數值</th><th>母體／註記</th></tr></thead>
    <tbody>{density_rows}</tbody>
  </table>
</section>
<section>
  <h2>訊號本身的前瞻超額（事件研究）</h2>
  {event_study_block}
</section>
<section>
  <h2>多 regime 分解：訊號層級的超額 → 帳戶層級的結果</h2>
  {regime_block}
</section>
{disclosures}
<section>
  <h2>規則版本 × 成交模型（同一段母體、同一個基準）</h2>
  {comparison_note}
  <p class="muted">{html.escape(str((payload.get('rule_comparison') or {}).get('note') or ''))}</p>
  <table>
    <thead><tr><th class="rowhead">組合</th><th>淨報酬</th><th>市場</th><th>超額</th>
    <th>平均曝險</th><th>vs 曝險配對市場</th><th>最大回撤</th><th>買進</th><th>可執行性</th></tr></thead>
    <tbody>{comparison_rows}</tbody>
  </table>
  <p class="caveat">⚠️ 曝險配對對照組＝同一段期間、同一個曝險率的等權市場（{html.escape(payload.get("benchmark_version") or BENCHMARK_VERSION)}）。
  一條規則如果只是「少做、留現金」，在下跌段看起來會贏；只有跟同曝險的市場比，才能分出有沒有選股能力。</p>
</section>
<section>
  <h2>kill switch（R9 的保護機制：<strong>小幅風險降低器</strong>，不是救命符）</h2>
  <p class="muted">{str(kill.get("note") or "")}</p>
  <table>
    <thead><tr><th class="rowhead">帳戶</th><th>規則版本</th><th>是否實作</th>
    <th>live 段交易日</th><th>已判定／達線視窗</th><th>熔斷器狀態</th><th>目前計數器</th>
    <th>停止進場天數</th><th>最後觸發日</th><th>下次半開日期</th></tr></thead>
    <tbody>{kill_status_rows}</tbody>
  </table>
  <h3>熔斷器狀態機（CLOSED／OPEN／HALF-OPEN）</h3>
  <p class="muted">判定線：{html.escape(str(circuit.get("verdict_line") or ""))}。
  熔斷器只決定「何時恢復進場」，<strong>不放寬判定線，也不讓帳本變綠</strong>。</p>
  <table>
    <thead><tr><th class="rowhead">狀態</th><th>新進場</th><th>計數器</th><th>視窗判定</th><th>離開條件</th></tr></thead>
    <tbody>{circuit_rows}</tbody>
  </table>
  <table>
    <thead><tr><th class="rowhead">live 帳戶的熔斷器現況</th><th>值</th></tr></thead>
    <tbody>{circuit_now_rows}</tbody>
  </table>
  <p class="muted">狀態轉換紀錄：{html.escape(transition_text)}</p>
  <p class="caveat">⚠️ <strong>誠實揭露：舊版實作（純計數器）會死鎖。</strong>
  {html.escape(str(circuit.get("old_defect") or ""))}</p>
  <p class="caveat">⚠️ {str(circuit.get("old_defect_hard") or "")}</p>
  <p class="caveat">⚠️ <strong>熔斷器只決定「何時恢復進場」，不放寬判定、也不讓帳本變綠。</strong>
  判定線仍是 R9 原文：淨 &gt; 0、超額 &gt; 0、回撤 &lt; 容許。
  OPEN 期間「不判定視窗」的理由是：帳戶空倉時報酬恆為 0，那個視窗不是策略表現的證據；
  若照舊版繼續判定，空帳戶就永遠達不到線 → 永久停止交易。</p>
  <p class="caveat">⚠️ <strong>實測（不是模擬）：</strong>
  {str(circuit.get("measured_2024") or "")}</p>
  <p class="caveat">⚠️ 一個視窗要 {html.escape(str(ai_ledger_window))} 個交易日才完成，
  <strong>每完成一個視窗才判定一次</strong>（counter 的單位是「視窗」不是「天」），
  連續 {html.escape(str(ai_ledger_periods))} 個視窗不達線才會動作。
  live 段的交易日數還不夠，
  所以「目前計數器 = 0、停止進場天數 = 0、最後觸發日 = 無」是真的：
  <strong>它還沒有機會動作，不代表它動作過</strong>。</p>
  <p class="caveat">⚠️ <strong>計數器的歸零規則：同一個規則版本內承繼；規則版本一變更就歸零。</strong>
  新版本還沒失敗過任何東西，所以不該背著舊版本的失敗視窗出發——否則前瞻紀錄會一開始就停在
  「停止進場」，量不到任何東西。影子帳是另一回事：它是研究軌，計數器從 live_start 重新起算。</p>
  <p class="caveat">⚠️ <strong>kill switch 不是免費午餐：它賭的是「策略自己會變差」，不是「市場會變差」。</strong>
  {kill_cost_caveat}</p>
  <p class="caveat">⚠️ <strong>舊版純計數器在多頭 regime 裡是災難，但現行熔斷器不是</strong>：
  2026-11-26 之前的舊版實測（2020 上半年、116 個交易日、重建母體）把同一條規則從
  <strong>+30.69% 變成 −9.10%</strong>——那個舊版每個交易日都判定一次滾動視窗，116 天裡擋掉 94 天。
  <strong>那組數字有兩個必須標明的限制</strong>：(1) 純計數器已在 2026-11-26 換成熔斷器，
  純計數器會死鎖（空帳戶報酬恆為 0 → 視窗永不達線 → 永久停止交易）；
  (2) 那個母體建在有缺陷的資料上（2020 年的 240 日報酬在資料庫裡 100% 缺值 → H3 池全空），
  且含 2020–2025 的整年凍結假價。
  <strong>2026-11-28 的乾淨重測</strong>（本機乾淨價格快取、BROAD-POOL 母體、CLEAN - price only、
  2020-01-02～06-30 共 116 個交易日、同一個引擎、同一個基準、300 萬口徑）：
  kill OFF → 現行熔斷器 ＝ A <strong>−9.29% → −10.13%</strong>、B <strong>+12.90% → +17.85%</strong>、
  D <strong>−37.13% → −39.31%</strong>；熔斷器只擋下 <strong>10 個交易日</strong>（可交易 91.4%），
  舊版純計數器在同一個母體上擋 <strong>75～87 天</strong>（可交易 25～35%）、
  把 B 從 +12.90% 打成 −16.75%。
  → <strong>「多頭 regime 會被這個機制打死」是舊版實作的性質，不是現行熔斷器的性質</strong>；
  現行熔斷器在那裡的效果是 ±5pp 以內的小幅風險降低。
  <strong>但這不代表它有 edge</strong>——它只是少做一點，不是多賺。
  兩個 regime 的完整數字在下一張表。</p>
  <h3>熔斷器在兩個 regime 的實測（2026-11-28，乾淨價格）</h3>
  <p class="muted">{breaker_ev_note}。母體分類：{html.escape(str(breaker_ev.get('mother_population_class') or ''))}；
  量測日 {html.escape(str(breaker_ev.get('measured_at') or ''))}。
  <strong>忠實性 anchor</strong>：{breaker_ev_anchor}。
  <strong>資料庫母體的樣子</strong>：{breaker_ev_db}。
  <strong>發現</strong>：{breaker_ev_finding}。</p>
  <table>
    <thead><tr><th class="rowhead">準則</th><th>regime</th><th>kill switch</th>
    <th>淨報酬</th><th>vs 曝險配對市場</th><th>平均曝險</th><th>買進</th>
    <th>停止進場天數</th><th>可交易天數占比</th><th>判定視窗</th></tr></thead>
    <tbody>{breaker_rows}</tbody>
  </table>
  <p class="caveat">⚠️ {breaker_ev_caveat}</p>
  <h3>對照：若這個保護從記錄第一天就在運作（同一段母體、同一個基準、300 萬口徑）</h3>
  <table>
    <thead><tr><th class="rowhead">條款</th><th>進場池</th><th>kill switch</th>
    <th>淨報酬</th><th>平均曝險</th><th>vs 曝險配對市場</th><th>最大回撤</th><th>買進</th>
    <th>停止進場天數</th><th>首次觸發</th><th>最後觸發</th>
    <th>live 段第 1 天</th><th>可交易天數占比</th></tr></thead>
    <tbody>{kill_compare_rows}</tbody>
  </table>
  <p class="caveat">⚠️ 這是「如果」的數字，不是發生過的事。而且它和「少做、留現金」高度綁定：
  樣本期間市場是 {html.escape(str(grid_market))}，一個把曝險從 93% 降到 40% 的規則在下跌段本來就會贏。
  唯一能分出「選股能力」與「只是少做」的，是「vs 曝險配對市場」那一欄。</p>
</section>
<section>
  <h2>執行組合（32 格）</h2>
  <p class="muted">{grid_note}</p>
  <table>
    <thead><tr><th class="rowhead">進場池</th><th>零股/整股</th><th>成交模型</th><th>同時持有</th>
    <th>淨報酬</th><th>平均曝險</th><th>vs 曝險配對市場</th><th>最大回撤</th><th>買進</th></tr></thead>
    <tbody>{grid_rows}</tbody>
  </table>
</section>
<section>
  <h2>Walter 的帳戶口徑（300 萬）</h2>
  <p class="muted">{html.escape(str(walter.get('note') or ''))}</p>
  <table>
    <thead><tr><th class="rowhead">執行方式</th><th>淨報酬</th><th>超額</th><th>超額 vs 同期存款</th>
    <th>平均曝險</th><th>vs 曝險配對市場</th><th>最大回撤</th><th>買進</th><th>檔數</th>
    <th>平均實際費率</th><th>最高實際費率</th></tr></thead>
    <tbody>{walter_rows}</tbody>
  </table>
  <p class="caveat">⚠️ 「實際費率」＝(手續費＋證交稅)／成交金額。零股仍受單筆最低手續費 20 元限制，
  所以小部位的有效費率遠高於名目 0.1425%＋0.3%。</p>
</section>
{shadow_block}
<section>
  <h2>規則（帳本每筆都記錄這個版本）</h2>
  <table><tbody>{rules_rows}</tbody></table>
</section>
{position_count_block}
{rebalance_block}
<section>
  <h2>目前部位</h2>
  <table>
    <thead><tr><th>標的</th><th>價位帶</th><th>進場日</th><th>進場價</th><th>現價</th>
    <th>未實現%</th><th>未實現金額</th><th>持有日</th><th>進場理由</th></tr></thead>
    <tbody>{''.join(position_rows) or '<tr><td class="muted" colspan="9">目前沒有部位</td></tr>'}</tbody>
  </table>
</section>
<section>
  <h2>權益曲線</h2>
  <svg class="chart" viewBox="0 0 960 180" preserveAspectRatio="none">
    <polyline class="bm" points="{benchmark_line}"/>
    <polyline class="eq" points="{polyline}"/>
  </svg>
  <div class="legend"><span><span class="sw eq"></span>帳戶權益</span><span><span class="sw bm"></span>等權全市場</span></div>
</section>
<section>
  <h2>交易帳本（最近 40 筆）</h2>
  <table>
    <thead><tr><th>日期</th><th>標的</th><th>動作</th><th>成交價</th><th>股數</th>
    <th>費用</th><th>損益</th><th>依據</th></tr></thead>
    <tbody>{''.join(trade_rows) or '<tr><td class="muted" colspan="8">尚無交易</td></tr>'}</tbody>
  </table>
</section>
</main>
</body>
</html>
"""
    assert_no_broken_numbers(page)
    return page


def main() -> int:
    from report_inputs import report_date
    date = report_date()
    payload = write(date, ps.PUBLIC)
    total = payload.get('metrics') or {}
    print(f"ai_ledger: date={date} equity={total.get('final_equity', 0):,.0f} "
          f"net={total.get('net_return', 0)*100:+.2f}% excess={total.get('excess', 0)*100:+.2f}pp "
          f"positions={total.get('positions', 0)} trades={len(payload.get('trades') or [])}")
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
