# -*- coding: utf-8 -*-
"""The production engine on the research population: raw prices vs restored weights.

WHAT IT ANSWERS
    The verdict was measured on RAW prices.  On every ex-dividend date a raw
    series steps down by the adjustment factor, so it records a loss the
    portfolio did not suffer - and the rule's stop is -12%, exactly the range
    those steps fall into.  D064 measured the realised-trade distribution on
    both price sets with a SIMPLIFIED engine (next-close fills, clipped
    prices).  This measures the PRODUCTION engine (src/ai_ledger.py's
    simulate(): FILL-NEXT-OPEN, stop -12%, N=6, the hold cap, the maintenance
    exits) on both price sets.

THE POPULATION
    The frozen published picks (scripts/_debug/_history_picks, 1,608 sessions
    from 2020-01-02) - not the live-era runs.  Their long names are exactly
    the 271 tickers of the price matrix, so the matrix IS this population's
    price set and every pick can be priced.  The rule is the live rule: the
    first 6 long picks by ticker order.

THE COMPARISON IS INTERNAL
    Both sides run the same picks, the same sessions, the same rules and the
    same benchmark (the population's equal-weight curve on raw prices), so
    only the price set changes.  These are not the published page's numbers
    (the page's benchmark is the whole market, and the page's account is the
    live segment); they are an A/B of one engine under two price sets.

SELF-CHECK
    The adjusted closes are recomputed with the project's own rule
    (scripts/_debug/_build_adjusted_matrix.py) and compared cell for cell
    with the published _price_matrix_adj.json.  A mismatch stops the script:
    the adjusted opens come from the same factors, so a mismatch would
    silently poison the answer.

READ-ONLY
    It reads the database, the price matrices and the frozen picks, and
    writes only into this workspace.  It never touches public/ or the repo.

    python -X utf8 _engine_restored_weights.py
"""
from __future__ import annotations

import importlib.util
import io
import json
import os
import sys
from collections import defaultdict
from datetime import datetime

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
DEBUG = os.path.join(REPO, 'scripts', '_debug')
PICKS_DIR = os.path.join(DEBUG, '_history_picks')
WS = os.path.dirname(os.path.abspath(__file__))
OUT = os.path.join(WS, '_engine_restored_weights.json')

sys.path.insert(0, os.path.join(REPO, 'scripts'))
import db_client as db  # noqa: E402
import pymysql  # noqa: E402

_spec = importlib.util.spec_from_file_location(
    'ai_ledger_engine', os.path.join(REPO, 'src', 'ai_ledger.py'))
L = importlib.util.module_from_spec(_spec)
sys.modules['ai_ledger_engine'] = L
_spec.loader.exec_module(L)


def log(msg: str) -> None:
    print(msg, flush=True)


def trade_stats(trades) -> dict:
    """The same statistics D064 prints, so the two can be read side by side."""
    rets = [t['pnl_pct'] for t in trades if t.get('action') == 'sell']
    n = len(rets)
    if not n:
        return {'n': 0}
    s = sorted(rets)
    k = int(n * 0.05)
    trimmed = s[k:n - k] if n - 2 * k > 0 else s
    mean = sum(rets) / n
    tm = sum(trimmed) / len(trimmed)
    var = sum((x - tm) ** 2 for x in trimmed) / max(1, len(trimmed) - 1)
    t = tm / ((var ** 0.5) / len(trimmed) ** 0.5) if len(trimmed) > 1 else 0.0
    top1 = sum(s[-max(1, n // 100):]) / sum(s) if sum(s) > 0 else None
    return {'n': n, 'mean': mean, 'median': s[n // 2], 'trim5': tm, 't': t, 'top1': top1}


def load_frozen_picks() -> dict:
    runs = {}
    for name in sorted(os.listdir(PICKS_DIR)):
        if not name.endswith('.json'):
            continue
        with open(os.path.join(PICKS_DIR, name), encoding='utf-8') as fh:
            d = json.load(fh)
        date = d.get('date') or name[:-5]
        picks = []
        for p in d.get('picks') or []:
            picks.append({
                'ticker': str(p['ticker']),
                'name': p.get('name') or '',
                'industry': p.get('industry') or '',
                'horizon': p.get('horizon') or '',
                'bucket': p.get('bucket') or '',
                'close': float(p['close_at_pick']) if p.get('close_at_pick') else None,
                'change_pct': p.get('change_pct'),
                'e60': p.get('excess_return_60d'),
                'e240': p.get('excess_return_240d'),
                'score': p.get('score'),
                'rationale': p.get('rationale') or '',
                'status': 'active',
            })
        picks.sort(key=lambda p: p['ticker'])
        runs[date] = {'date': date, 'picks': picks}
    return runs


def main() -> int:
    raw = json.load(open(os.path.join(DEBUG, '_price_matrix.json'), encoding='utf-8'))
    adj_published = json.load(open(os.path.join(DEBUG, '_price_matrix_adj.json'), encoding='utf-8'))
    tickers = sorted(raw)
    dates = sorted({d for series in raw.values() for d in series})
    first, last = dates[0], dates[-1]
    runs = load_frozen_picks()
    runs_by_date = {d: r for d, r in runs.items() if first <= d <= last}
    log('research population: %d tickers, %d price sessions, %s..%s | frozen picks: %d sessions'
        % (len(tickers), len(dates), first, last, len(runs_by_date)))

    conn = pymysql.connect(**db.get_db_config())
    cur = conn.cursor(pymysql.cursors.DictCursor)
    ph = ','.join(['%s'] * len(tickers))

    log('reading the opens ...')
    cur.execute("""SELECT Ticker, Date, Open FROM daily_data2_full
                   WHERE Ticker IN (%s) AND Date >= '2019-01-01' AND Close > 0""" % ph,
                tuple(tickers))
    rows = cur.fetchall()
    log('  rows: %d' % len(rows))

    log('reading the ex-dividend events ...')
    cur.execute("""SELECT Ticker, Date, Close, ref_price, prev_close FROM (
          SELECT Ticker, Date, Close, ref_price, is_ex_div,
                 LAG(Close) OVER (PARTITION BY Ticker ORDER BY Date) AS prev_close
          FROM daily_data2_full
          WHERE Ticker IN (%s) AND Date >= '2019-01-01') x
        WHERE is_ex_div = 1 AND ref_price IS NOT NULL AND ref_price > 0
          AND prev_close IS NOT NULL AND prev_close > 0""" % ph, tuple(tickers))
    event_rows = cur.fetchall()
    log('  events: %d' % len(event_rows))

    log('reading the sessions and the maintenance flags ...')
    cur.execute("""SELECT DISTINCT Date FROM daily_data2_full
                   WHERE Date >= %s AND Date <= %s ORDER BY Date""", (first, last))
    sessions = [str(r['Date']) for r in cur.fetchall()]
    flags = L.maintenance_flags(cur, sorted(runs_by_date))
    conn.close()

    events = defaultdict(list)
    for r in event_rows:
        events[str(r['Ticker'])].append(
            (str(r['Date']), float(r['ref_price']), float(r['prev_close'])))
    ex_dates = {d for series in events.values() for d, _r, _p in series}

    def factor(ticker: str, date: str) -> float:
        f = 1.0
        for ex_date, ref, prev in events.get(ticker, ()):
            if ex_date > date:          # the factor applies to the prices BEFORE E
                f *= ref / prev
        return f

    closes_raw, closes_adj, opens_raw, opens_adj = {}, {}, {}, {}
    n_rows = n_no_open = 0
    mismatch = []
    for r in rows:
        t = str(r['Ticker'])
        d = str(r['Date'])
        series = raw.get(t)
        if series is None or d not in series:
            continue
        n_rows += 1
        c = float(series[d])
        f = factor(t, d)
        published = float(adj_published[t][d])
        if abs(c * f - published) > 1e-6 * max(1.0, abs(published)):
            mismatch.append((t, d, c * f, published))
        closes_raw[(t, d)] = c
        closes_adj[(t, d)] = published
        o = r['Open']
        if o is not None and float(o) > 0:
            opens_raw[(t, d)] = float(o)
            opens_adj[(t, d)] = float(o) * f
        else:
            n_no_open += 1

    log('price rows: %d | rows without an open: %d' % (n_rows, n_no_open))
    log('self-check: the recomputed adjusted closes vs the published matrix: %d mismatches'
        % len(mismatch))
    if mismatch:
        for t, d, mine, theirs in mismatch[:10]:
            log('   %s %s  mine %.6f  published %.6f' % (t, d, mine, theirs))
        raise SystemExit('the adjustment factors do not reproduce the published '
                         'adjusted matrix - the adjusted opens would be wrong')

    bench_raw = L.benchmark_curve(sessions, closes_raw)
    bench_adj = L.benchmark_curve(sessions, closes_adj)
    aiv2 = L.POLICIES['AIV2']
    no_kill = {**aiv2, 'kill_switch': None}

    def run(closes, opens, policy, label, bench):
        res = L.simulate(sessions, runs_by_date, flags, closes, opens,
                         policy_for_date=lambda _d, p=policy: p,
                         benchmark=bench, kill_scope='policy',
                         max_positions=L.RULES['max_positions'])
        equity = res['equity']
        trades = res.get('trades') or []
        m = L.metrics(equity, bench)
        st = trade_stats(trades)
        reasons = defaultdict(int)
        stop_on_ex = 0
        for tr in trades:
            reasons[str(tr.get('reason'))] += 1
            if tr.get('reason') == 'stop_loss' and str(tr.get('date')) in ex_dates:
                stop_on_ex += 1
        log('  %-34s net %+7.2f%%  mdd %+7.2f%%  trades %4d  trim5/trade %+0.3f%%  '
            'median %+0.3f%%  t %+5.2f  stop-loss on an ex-div date %d'
            % (label, (m.get('net_return') or 0) * 100, (m.get('max_drawdown') or 0) * 100,
               st.get('n') or 0, (st.get('trim5') or 0) * 100,
               (st.get('median') or 0) * 100, st.get('t') or 0.0, stop_on_ex))
        return {'metrics': m, 'trade_stats': st, 'trade_reasons': dict(reasons),
                'trades': len(trades), 'stop_loss_on_an_ex_dividend_date': stop_on_ex,
                'sessions': len(equity),
                'closed_trades': [{'date': t['date'], 'ticker': t['ticker'],
                                   'reason': t.get('reason'), 'pnl': t.get('pnl'),
                                   'pnl_pct': t.get('pnl_pct'),
                                   'held_sessions': t.get('held_sessions'),
                                   'entry_date': t.get('entry_date')}
                                  for t in trades if t.get('action') == 'sell']}

    results = {}
    log('running the engine on the research population ...')
    results['raw_no_kill'] = run(closes_raw, opens_raw, no_kill,
                                  'raw prices, kill switch off', bench_raw)
    results['restored_no_kill'] = run(closes_adj, opens_adj, no_kill,
                                      'restored weights, kill switch off', bench_raw)
    results['raw_with_kill'] = run(closes_raw, opens_raw, aiv2,
                                    'raw prices, kill switch on', bench_raw)
    results['restored_with_kill'] = run(closes_adj, opens_adj, aiv2,
                                        'restored weights, kill switch on', bench_raw)

    payload = {
        'measured_at': datetime.now().isoformat(),
        'question': ('the production engine on the frozen research population, raw prices '
                     'vs forward-adjusted (restored) prices; same picks, same sessions, '
                     'same rules, same benchmark'),
        'population': {
            'source': 'scripts/_debug/_history_picks (the frozen published picks)',
            'tickers': len(tickers),
            'price_sessions': len(dates),
            'published_sessions': len(runs_by_date),
            'first': first,
            'last': last,
            'price_rows': n_rows,
            'ex_events': len(event_rows),
            'note': ('the frozen long names are exactly the 271 tickers of the price '
                     'matrix, so every pick can be priced; the benchmark here is the '
                     'population\'s own equal-weight curve, not the whole market'),
        },
        'rules': {
            'policy': aiv2['version'],
            'fill_model': aiv2['fill_model'],
            'lot_mode': aiv2['lot_mode'],
            'stop_loss': aiv2['stop_loss'],
            'max_positions': L.RULES['max_positions'],
            'kill_scope': 'policy',
            'capital': L.RULES['initial_capital'],
            'entry_rule': 'the first 6 long picks by ticker order',
        },
        'benchmark': ("the population's equal-weight curve on raw prices, identical on "
                      "both sides; the adjusted-benchmark numbers are reported as well"),
        'results': results,
    }
    # the benchmark's own return, so the excess can be read
    payload['benchmark_return_raw'] = bench_raw[-1].get('level') - 1 if bench_raw else None
    payload['benchmark_return_adjusted'] = bench_adj[-1].get('level') - 1 if bench_adj else None

    with io.open(OUT, 'w', encoding='utf-8', newline='') as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1, default=str)
    log('written: %s' % OUT)
    return 0


if __name__ == '__main__':
    sys.exit(main())
