# -*- coding: utf-8 -*-
"""Rebuild the FULL candidate universe the screen saw on every session.

Why: the published list only keeps 3 names per bucket per horizon, and the
history pick files only keep those 24.  The candidates the screen RANKS but did
not publish are gone - so no offline rule can select a name the screen never
published, and the score's components (the percentiles) cannot be recomputed
offline (the 120-day return is not in the files).

This rebuild keeps the screen's own arithmetic - same snapshot query, same
buckets, same mid-rank percentile, same composite weights - but stores every
candidate, so new rules can be designed on a universe the screen never ranked.

Honesty rules:
  * point-in-time: db.latest_date is pinned to the target session, exactly as
    _rebuild_picks.py does, so the snapshot is the as-of one;
  * VERIFIED against the published picks: the top 3 per bucket by (-score,
    ticker) must equal the longs in _history_picks/<date>.json, with the same
    scores, market caps and 60/240-day returns;
  * read-only against the database (SELECT only).  Writes only into
    scripts/_debug/_universe/ (gitignored, NOT public/).

Usage:
  python _universe_rebuild.py --mode verify --sample 24
  python _universe_rebuild.py --mode build --from 2020-01-02 --to 2026-11-30
"""
import argparse
import contextlib
import datetime as dt
import gzip
import io
import json
import os
import sys
import time
from array import array
from bisect import bisect_right
from pathlib import Path

ROOT = Path(r'C:\Users\icemo\Projects\tw-invest-suite')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

import db_client as db          # noqa: E402
import market_screen as ms      # noqa: E402

OUT_DIR = ROOT / 'scripts' / '_debug' / '_universe'
PRICE_CACHE = ROOT / 'scripts' / '_debug' / '_price_history_v3.pkl'
WEIGHTS = {'cap': 0.50, 'er240': 0.30, 'er120': 0.10, 'er60': 0.10}


# ---------------------------------------------------------------- price history
def build_price_history():
    """ticker -> (array of session indices, array of closes), plus the calendar.

    One pass over daily_data2_full; the endpoint lookups then run in memory
    instead of five 2000-branch UNION queries per session.

    The calendar MUST be sorted by date: the rows arrive ordered by Ticker, so
    the order in which dates are first seen is NOT chronological, and bisect
    over an unsorted index silently returns wrong endpoints.
    """
    import pickle
    if PRICE_CACHE.is_file():
        with PRICE_CACHE.open('rb') as fh:
            return pickle.load(fh)
    print('building the price history (one pass over daily_data2_full)…', flush=True)
    with db.get_cursor() as cur:
        cur.execute("""SELECT DISTINCT Date FROM daily_data2_full
                       WHERE Date >= '2018-06-01' AND Close > 0
                         AND Ticker REGEXP '^[0-9]{4}$|^[0-9]{4}[A-Z]$'
                       ORDER BY Date""")
        cal = [str(r['Date']) for r in cur.fetchall()]
    cal_index = {d: i for i, d in enumerate(cal)}
    # the MARKET calendar (every date the market traded, no ticker filter) is a
    # different list: D042's 30-session window is counted on it
    with db.get_cursor() as cur:
        cur.execute("""SELECT DISTINCT Date FROM daily_data2_full
                       WHERE Date >= '2018-06-01' AND Close > 0 ORDER BY Date""")
        mcal = [str(r['Date']) for r in cur.fetchall()]
    hist: dict = {}
    with db.get_cursor() as cur:
        cur.execute("""
            SELECT Ticker, Date, Close FROM daily_data2_full
            WHERE Date >= '2018-06-01' AND Close > 0
              AND Ticker REGEXP '^[0-9]{4}$|^[0-9]{4}[A-Z]$'
            ORDER BY Ticker, Date
        """)
        for row in cur:
            t = str(row['Ticker'])
            h = hist.get(t)
            if h is None:
                h = (array('i'), array('f'))
                hist[t] = h
            h[0].append(cal_index[str(row['Date'])])
            h[1].append(float(row['Close']))
    data = {'calendar': cal, 'mcal': mcal, 'hist': hist}
    with PRICE_CACHE.open('wb') as fh:
        pickle.dump(data, fh, protocol=4)
    print('  calendar %d sessions, %d tickers' % (len(cal), len(hist)), flush=True)
    return data


def endpoint_close(hist, ticker, cal, cut_idx):
    """The ticker's latest close at or before calendar session `cut_idx`."""
    h = hist.get(ticker)
    if not h:
        return None
    idxs = h[0]
    i = bisect_right(idxs, cut_idx) - 1
    if i < 0:
        return None
    return h[1][i]


def calendar_cutoff(cal, cal_index, date_str, days):
    """Index of the last session on/before (date - `days` calendar days)."""
    from datetime import date, timedelta
    y, m, d = (int(x) for x in date_str.split('-'))
    cutoff = (date(y, m, d) - timedelta(days=days)).isoformat()
    if cutoff in cal_index:
        return cal_index[cutoff]
    earlier = [c for c in cal if c <= cutoff]
    return cal_index[earlier[-1]] if earlier else -1


# ---------------------------------------------------------------- one session
def rebuild_session(date, hist, cal, cal_index, industry_map, shares_map, mcal=None):
    """Return (buckets, candidates) for one session, screen arithmetic."""
    original_latest = db.latest_date
    db.latest_date = lambda table='daily_data2_full': date
    try:
        with db.report_date(date):
            snap = db.market_snapshot()
    finally:
        db.latest_date = original_latest
    if not snap:
        return {}, []

    cuts = {k: calendar_cutoff(cal, cal_index, date, k)
            for k in (60, 120, 240)}
    # D042 endpoint rule (market_screen.MAX_STALE_SESSIONS = 30): a ticker that
    # did not trade in the 30 market sessions before a horizon's cutoff has a
    # stale endpoint, and that feature becomes missing.
    mcal = mcal or cal
    win = {}
    for k in (60, 120, 240):
        cutoff = (dt.date(*[int(x) for x in date.split('-')])
                  - dt.timedelta(days=k)).isoformat()
        i = bisect_right(mcal, cutoff)
        if i <= 0:
            win[k] = None
            continue
        window_i = (i - 1) - 30
        window_start = mcal[window_i] if window_i >= 0 else mcal[0]
        win[k] = (bisect_right(mcal, window_start) - 1, i - 1)

    rows = []
    for row in snap:
        t = str(row['Ticker'])
        close = float(row.get('Close') or 0)
        if close <= 0:
            continue
        h = hist.get(t)
        if h is None:
            continue
        # the screen's long_term_returns_batch uses the close ON the target
        # session (Date = %s), not the last close before it
        cur = close
        ret = {}
        for label, days in (('er60', 60), ('er120', 120), ('er240', 240)):
            prior = endpoint_close(hist, t, cal, cuts[days])
            val = ((cur - prior) / prior) if prior else None
            w = win.get(days)
            if val is not None and w is not None:
                ws_idx, cut_idx = w
                j = bisect_right(h[0], cut_idx) - 1
                if j < 0 or h[0][j] < ws_idx:
                    val = None      # stale endpoint -> the feature is missing
            ret[label] = val
        shares = row.get('SharesOutstanding_shares') or shares_map.get(t)
        try:
            shares = float(shares) if shares else None
        except (TypeError, ValueError):
            shares = None
        rows.append({
            't': t,
            'c': close,
            'v': int(row.get('Volume') or 0),
            'mc': (close * shares) if shares else None,
            'e60': ret['er60'], 'e120': ret['er120'], 'e240': ret['er240'],
        })
    if not rows:
        return {}, []

    # bucket by price, then the screen's mid-rank percentiles INSIDE the bucket
    buckets = {label: [] for label, _lo, _hi in ms.PRICE_BUCKETS}
    for r in rows:
        for label, lo, hi in ms.PRICE_BUCKETS:
            if lo <= r['c'] < hi:
                buckets[label].append(r)
                break

    out = {}
    for label, members in buckets.items():
        if not members:
            out[label] = []
            continue
        p_cap = _pct(members, 'mc')
        p_240 = _pct(members, 'e240')
        p_120 = _pct(members, 'e120')
        p_60 = _pct(members, 'e60')
        for r in members:
            r['p_cap'] = p_cap[r['t']]
            r['p240'] = p_240[r['t']]
            r['p120'] = p_120[r['t']]
            r['p60'] = p_60[r['t']]
            r['score'] = round(r['p_cap'] * WEIGHTS['cap'] + r['p240'] * WEIGHTS['er240']
                               + r['p120'] * WEIGHTS['er120'] + r['p60'] * WEIGHTS['er60'], 4)
        members.sort(key=lambda r: (-r['score'], r['t']))
        out[label] = members
    return out, rows


def _pct(members, field):
    """market_screen._percentile_scores, on plain dicts."""
    valid = [(r['t'], float(r[field])) for r in members if r.get(field) is not None]
    result = {r['t']: 0.0 for r in members}
    if not valid:
        return result
    ordered = sorted(valid, key=lambda it: (it[1], it[0]))
    n = len(ordered)
    if n == 1:
        result[ordered[0][0]] = 100.0
        return result
    i = 0
    while i < n:
        j = i
        while j + 1 < n and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        pct = ((i + j) / 2) / (n - 1) * 100.0
        for k in range(i, j + 1):
            result[ordered[k][0]] = pct
        i = j + 1
    return result


# ---------------------------------------------------------------- verification
def verify(date, buckets, hist_picks_dir):
    """Compare the rebuild's top 3 per bucket against the published longs."""
    path = Path(hist_picks_dir) / ('%s.json' % date)
    if not path.is_file():
        return None
    with path.open(encoding='utf-8') as fh:
        published = json.load(fh)
    longs = [p for p in published.get('picks', []) if p.get('horizon') == 'long']
    pub = {}
    for p in longs:
        pub.setdefault(p['bucket'], []).append(p)
    report = {'date': date, 'buckets': {}, 'clean': True, 'n_published': len(longs)}
    for label, members in buckets.items():
        mine = members[:3]
        theirs = sorted(pub.get(label, []), key=lambda p: str(p['ticker']))
        mine_t = sorted(r['t'] for r in mine)
        theirs_t = sorted(str(p['ticker']) for p in theirs)
        entry = {'tickers_equal': mine_t == theirs_t, 'mine': mine_t, 'published': theirs_t}
        if mine_t == theirs_t:
            diffs = []
            for r in mine:
                p = next(x for x in theirs if str(x['ticker']) == r['t'])
                for key, field in (('score', 'score'), ('mc', 'market_cap'),
                                   ('e60', 'excess_return_60d'),
                                   ('e240', 'excess_return_240d')):
                    a, b = r.get(key), p.get(field)
                    if a is None and b is None:
                        continue
                    if a is None or b is None:
                        diffs.append((r['t'], key, a, b))
                        continue
                    tol = 1e-4 if key == 'score' else max(1e-4, abs(float(b)) * 1e-3)
                    if abs(float(a) - float(b)) > tol:
                        diffs.append((r['t'], key, a, b))
            entry['value_diffs'] = diffs[:8]
            entry['n_value_diffs'] = len(diffs)
        else:
            entry['n_value_diffs'] = None
        if not entry['tickers_equal'] or entry['n_value_diffs']:
            report['clean'] = False
        report['buckets'][label] = entry
    return report


# ---------------------------------------------------------------- main
def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mode', choices=('verify', 'build', 'both'), default='verify')
    ap.add_argument('--from', dest='start', default='2020-01-02')
    ap.add_argument('--to', dest='end', default='2026-11-30')
    ap.add_argument('--sample', type=int, default=24)
    ap.add_argument('--out', default=str(OUT_DIR))
    ap.add_argument('--force', action='store_true')
    args = ap.parse_args()

    data = build_price_history()
    cal = data['calendar']
    hist = data['hist']
    cal_index = {d: i for i, d in enumerate(cal)}

    industry_map = db.all_industries()
    shares_map = db.all_shares_outstanding()
    print('industries %d, shares %d' % (len(industry_map), len(shares_map)), flush=True)

    with db.get_cursor() as cur:
        cur.execute("""SELECT DISTINCT Date FROM daily_data2_full
                       WHERE Date BETWEEN %s AND %s AND Close > 0
                         AND Ticker REGEXP '^[0-9]{4}$|^[0-9]{4}[A-Z]$'
                       ORDER BY Date""", (args.start, args.end))
        dates = [str(r['Date']) for r in cur.fetchall()]
    print('sessions in range: %d (%s .. %s)' % (len(dates), dates[0], dates[-1]),
          flush=True)

    out_dir = Path(args.out)
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.mode in ('verify', 'both'):
        step = max(1, len(dates) // max(1, args.sample))
        probe = dates[::step][:args.sample]
        print('\nVERIFY on %d sessions (every %dth)\n' % (len(probe), step), flush=True)
        clean = 0
        for i, date in enumerate(probe, 1):
            t0 = time.time()
            buckets, rows = rebuild_session(date, hist, cal, cal_index,
                                            industry_map, shares_map,
                                            mcal=data.get('mcal'))
            rep = verify(date, buckets, ROOT / 'scripts' / '_debug' / '_history_picks')
            if rep is None:
                print('  %s  no published picks to compare' % date, flush=True)
                continue
            flag = 'CLEAN' if rep['clean'] else 'DIFF'
            clean += 1 if rep['clean'] else 0
            print('  [%d/%d] %s %5.1fs candidates=%d %s'
                  % (i, len(probe), date, time.time() - t0, len(rows), flag), flush=True)
            if not rep['clean']:
                for label, e in rep['buckets'].items():
                    if not e['tickers_equal']:
                        print('      bucket %-8s mine=%s published=%s'
                              % (label, e['mine'], e['published']))
                    elif e['n_value_diffs']:
                        print('      bucket %-8s value diffs: %s'
                              % (label, e['value_diffs'][:4]))
        print('\nverify: %d/%d sessions reproduced the published picks exactly'
              % (clean, len(probe)), flush=True)
        if args.mode == 'verify':
            return

    if args.mode in ('build', 'both'):
        print('\nBUILD: %d sessions -> %s\n' % (len(dates), out_dir), flush=True)
        t0 = time.time()
        done = 0
        for i, date in enumerate(dates, 1):
            target = out_dir / ('%s.json.gz' % date)
            if target.is_file() and not args.force:
                done += 1
                continue
            buckets, rows = rebuild_session(date, hist, cal, cal_index,
                                            industry_map, shares_map,
                                            mcal=data.get('mcal'))
            payload = {'date': date, 'n_candidates': len(rows),
                       'buckets': {label: members for label, members in buckets.items()}}
            with gzip.open(target, 'wt', encoding='utf-8') as fh:
                json.dump(payload, fh, ensure_ascii=False, separators=(',', ':'))
            done += 1
            if i % 25 == 0 or i == len(dates):
                el = time.time() - t0
                print('  [%d/%d] %s  %.1fs elapsed, %.1fs/session'
                      % (i, len(dates), date, el, el / max(1, i)), flush=True)
        print('build done: %d sessions in %.1f min' % (done, (time.time() - t0) / 60))


if __name__ == '__main__':
    main()
