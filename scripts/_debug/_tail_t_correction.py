# -*- coding: utf-8 -*-
"""Correct the two NAIVE t values the published page still prints.

The page prints:
  line  2:  20-day forward excess, trimmed, t = -2.71   (the live rule, vs TAIEX)
  line 14:  20-day forward excess, signal level, t = +4.07 (the MR pool)

Both are naive t values: 20-session windows that overlap by 19/20 days are
treated as independent observations, so the standard error is understated.

Step 1 is a REPRODUCTION: the naive t has to come back at the published value
or nothing is reported.  Step 2 is the correction, and it is applied to the
same series:
  - date-clustered robust t (the independent unit is the DATE, because the
    overlap lives between the events of neighbouring dates)
  - Newey-West HAC t on the session means, lag h-1 = 19, Bartlett kernel
  - a non-overlapping subsample (every 20th session)

The measurement is read-only and touches no database: the price matrix, the
TAIEX series, the equal-weight market curve and the frozen picks are all local
files.  Every input records its own sha256, so the artifact can name the exact
files the numbers came from (D069).

Inputs (all optional, they default to scripts/_debug/):
    PRICE_MATRIX   repaired raw closes
    MARKET_CURVE   equal-weight market curve (its session list IS the horizon
                   clock - the upstream convention; using the TAIEX series'
                   own sessions instead changes both the event set and the
                   values)
    TWII_SERIES    TAIEX closes
    PICKS_DIR      the frozen published picks (one json per session)
    RESULT_OUT     where the result json goes
    EVENTS_OUT     optional: the per-event sample (large)
    REPRO_LIVE_T   the live-rule t that has to be reproduced (default: the
                   value the page printed on 2026-12-01)
    REPRO_EVENT_T  the signal-level session-mean t that has to be reproduced

    python -X utf8 scripts/_debug/_tail_t_correction.py
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
from bisect import bisect_right
from collections import defaultdict

HERE = os.path.dirname(os.path.abspath(__file__))
DBG = HERE

PRICE_MATRIX = os.environ.get('PRICE_MATRIX', os.path.join(DBG, '_price_matrix.json'))
MARKET_CURVE = os.environ.get('MARKET_CURVE', os.path.join(DBG, '_market_curve_v2.json'))
TWII_SERIES = os.environ.get('TWII_SERIES', os.path.join(DBG, '_twii.json'))
PICKS_DIR = os.environ.get('PICKS_DIR', os.path.join(DBG, '_history_picks'))
RESULT_OUT = os.environ.get('RESULT_OUT', os.path.join(DBG, '_tail_t_correction.json'))
EVENTS_OUT = os.environ.get('EVENTS_OUT', '')

H = 20
FIT = ('2020-01-02', '2023-12-29')
TEST = ('2024-01-02', '2026-11-30')

# The values the page published on 2026-12-01.  The builder overrides them
# with the artifact's own published values, so a silent move of a published
# number is caught here as well as in the builder.
DEFAULT_REPRO_LIVE_T = -2.7054646696892233
DEFAULT_REPRO_EVENT_T = 4.07


def sha256_of(path: str) -> str:
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b''):
            h.update(chunk)
    return h.hexdigest()


def load_json(path: str):
    with io.open(path, encoding='utf-8-sig') as fh:
        return json.load(fh)


def naive_t(x):
    n = len(x)
    if n < 3:
        return 0.0, 0.0
    m = sum(x) / n
    sd = (sum((v - m) ** 2 for v in x) / (n - 1)) ** 0.5
    if sd == 0:
        return m, 0.0
    return m, m / (sd / n ** 0.5)


def nw_t(x, lag):
    """Newey-West HAC t for the mean, Bartlett kernel."""
    n = len(x)
    if n < 4:
        return 0.0, 0.0
    m = sum(x) / n
    e = [v - m for v in x]
    lrv = sum(v * v for v in e) / n
    for l in range(1, min(lag, n - 1) + 1):
        w = 1.0 - l / (lag + 1.0)
        cov = sum(e[i] * e[i + l] for i in range(n - l)) / n
        lrv += 2.0 * w * cov
    if lrv <= 0:
        return m, 0.0
    return m, m / (lrv / n) ** 0.5


def cluster_t(values_by_date):
    """Date-clustered robust t for the mean of a per-event sample."""
    flat = [v for vs in values_by_date.values() for v in vs]
    n = len(flat)
    if n < 3:
        return None, None
    m = sum(flat) / n
    acc = 0.0
    for vs in values_by_date.values():
        s = sum(v - m for v in vs)
        acc += s * s
    var = acc / (n * n)
    if var <= 0:
        return None, None
    return m, m / var ** 0.5


def stats(vals):
    """The tail test's own convention (scripts/_debug/_edge_tail_test.py)."""
    n = len(vals)
    if n == 0:
        return None
    s = sorted(vals)
    mean = sum(vals) / n
    med = s[n // 2]
    k = int(n * 0.05)
    trimmed = s[k:n - k] if n - 2 * k > 0 else s
    tm = sum(trimmed) / len(trimmed)
    cap = 0.30
    w = [max(-cap, min(cap, v)) for v in vals]
    wm = sum(w) / n
    var = sum((x - tm) ** 2 for x in trimmed) / max(1, len(trimmed) - 1)
    t = tm / ((var ** 0.5) / len(trimmed) ** 0.5) if len(trimmed) > 1 else 0.0
    top = sum(s[-max(1, n // 100):]) / max(1e-12, sum(s)) if sum(s) > 0 else 0.0
    return {'n': n, 'mean': mean, 'median': med, 'trim5': tm, 'wins30': wm,
            't_trim': t, 'top1pct_share': top}


def main() -> int:
    for path in (PRICE_MATRIX, MARKET_CURVE, TWII_SERIES):
        if not os.path.isfile(path):
            print('missing input: %s' % path)
            return 2
    if not os.path.isdir(PICKS_DIR):
        print('missing picks dir: %s' % PICKS_DIR)
        return 2

    repro_live_t = float(os.environ.get('REPRO_LIVE_T', DEFAULT_REPRO_LIVE_T))
    repro_event_t = float(os.environ.get('REPRO_EVENT_T', DEFAULT_REPRO_EVENT_T))

    px = load_json(PRICE_MATRIX)
    dates_of = {t: [d for d, _ in sorted(s.items())] for t, s in px.items()}
    closes = {t: [c for _, c in sorted(s.items())] for t, s in px.items()}
    mc = load_json(MARKET_CURVE)
    cdates = mc['dates']
    cdidx = {d: i for i, d in enumerate(cdates)}
    tw_close = load_json(TWII_SERIES)
    tw_dates = sorted(tw_close)
    tw = {d: tw_close[d] / tw_close[tw_dates[0]] for d in tw_dates}

    def price_at(t, cutoff):
        dl = dates_of.get(t)
        if not dl:
            return None
        i = bisect_right(dl, cutoff) - 1
        return None if i < 0 else closes[t][i]

    def fwd(t, date, h):
        i = cdidx.get(date)
        if i is None or i + h >= len(cdates):
            return None
        p0 = price_at(t, date)
        p1 = price_at(t, cdates[i + h])
        if p0 is None or p1 is None or p0 <= 0:
            return None
        return p1 / p0 - 1.0

    def bench_twii(date, h):
        """The upstream's own convention: the horizon endpoint is the h-th
        session of the MARKET CURVE, and the event is skipped when that date
        is not in the TAIEX series (or the date itself is not)."""
        i = cdidx.get(date)
        if i is None or i + h >= len(cdates):
            return None
        d1 = cdates[i + h]
        if date not in tw or d1 not in tw:
            return None
        return tw[d1] / tw[date] - 1.0

    def bench_eq(date, h):
        i = cdidx.get(date)
        if i is None or i + h >= len(cdates):
            return None
        return mc['index'][cdates[i + h]] / mc['index'][cdates[i]] - 1.0

    picks = {}
    for name in sorted(os.listdir(PICKS_DIR)):
        if not name.endswith('.json'):
            continue
        d = load_json(os.path.join(PICKS_DIR, name))
        date = d.get('date') or name[:-5]
        longs = [p for p in d.get('picks', []) if p.get('horizon') == 'long']
        if longs:
            picks[date] = longs
    sdates = sorted(picks)

    out = {
        'measured_by': ('scripts/_debug/_tail_t_correction.py (read-only, local files '
                        'only; the price matrix, the market curve, the TAIEX series '
                        'and the frozen picks each record their own sha256 below)'),
        'horizon_sessions': H,
        'inputs': {
            'price_matrix': {'file': PRICE_MATRIX, 'sha256': sha256_of(PRICE_MATRIX)},
            'market_curve': {'file': MARKET_CURVE, 'sha256': sha256_of(MARKET_CURVE),
                             'sessions': len(cdates),
                             'date_min': cdates[0] if cdates else None,
                             'date_max': cdates[-1] if cdates else None},
            'twii_series': {'file': TWII_SERIES, 'sha256': sha256_of(TWII_SERIES),
                            'sessions': len(tw_dates)},
            'picks_dir': {'file': PICKS_DIR, 'sessions': len(sdates)},
        },
        'conventions': {
            'horizon_clock': ("the market curve's own session list - the upstream's own "
                              "convention; the TAIEX series' session list is NOT used "
                              "as the clock (using it changes the event set and the "
                              "values)"),
            'trim': "5% of the events are dropped from each tail before the t is computed",
            'cluster': "one-way clustering on the event date",
            'newey_west': "HAC t of the session means, Bartlett kernel, lag h-1 = 19",
            'nonoverlap': "every 20th session (no two windows overlap)",
        },
    }

    # =================================================================== (1)
    events = []
    for date in sdates:
        b = bench_twii(date, H)
        if b is None:
            continue
        for p in sorted(picks[date], key=lambda q: str(q['ticker']))[:6]:
            r = fwd(str(p['ticker']), date, H)
            if r is None:
                continue
            events.append((date, str(p['ticker']), r - b))
    st = stats([e[2] for e in events])
    print('=== (1) the live rule, %d sessions, vs TAIEX ===' % H)
    print('  n=%d mean=%+.3fpp median=%+.3fpp trim5=%+.3fpp t_trim=%+.6f '
          'wins30=%+.3fpp top1%%=%.1f%%'
          % (st['n'], st['mean'] * 100, st['median'] * 100, st['trim5'] * 100,
             st['t_trim'], st['wins30'] * 100, st['top1pct_share'] * 100))

    ok_live = abs(st['t_trim'] - repro_live_t) < 1e-9
    print('  reproduces the published tail test: %s (target %.12f)'
          % ('YES' if ok_live else 'NO', repro_live_t))
    if not ok_live:
        print('  the published value was %+.12f and this measurement is %+.12f'
              % (repro_live_t, st['t_trim']))

    vals = sorted(e[2] for e in events)
    k = int(len(vals) * 0.05)
    trimmed_vals = vals[k:len(vals) - k]
    keep = set(id(v) for v in trimmed_vals)
    trimmed_events = [e for e in events if id(e[2]) in keep]

    by_date = defaultdict(list)
    for date, _t, v in trimmed_events:
        by_date[date].append(v)
    m_cl, t_cl = cluster_t(by_date)

    per_date = [sum(by_date[d]) / len(by_date[d]) for d in sorted(by_date)]
    m_pd, t_pd = naive_t(per_date)
    _m, t_nw = nw_t(per_date, H - 1)
    sub = per_date[::H]
    m_no, t_no = naive_t(sub)
    m_naive, t_naive = naive_t(trimmed_vals)

    print('  the same sample, four ways:')
    print('    naive per-event t (what the page prints)      %+8.3f  (n=%d)'
          % (t_naive, len(trimmed_vals)))
    print('    date-clustered robust t (the honest fix)      %+8.3f  (n=%d events / %d dates)'
          % (t_cl, len(trimmed_vals), len(by_date)))
    print('    session-mean t, Newey-West lag %d             %+8.3f  (n=%d sessions)'
          % (H - 1, t_nw, len(per_date)))
    print('    non-overlapping subsample (every %dth session) %+7.3f  (n=%d sessions)'
          % (H, t_no, len(sub)))

    out['live_rule'] = {
        'population': ("the live rule's own selection (the first 6 long picks of each "
                       "session, ticker order) over the frozen 2020-2026 published "
                       "picks, %d sessions" % len(sdates)),
        'population_label': ('現行進場規則：每場前 6 檔 long pick（依代號排序），'
                             '2020–2026 凍結發佈母體'),
        'benchmark': 'TAIEX',
        'horizon_sessions': H,
        'events_all': len(events),
        'events_trimmed': len(trimmed_vals),
        'dates': len(by_date),
        'published_naive_t': repro_live_t,
        'reproduced_naive_t': t_naive,
        'reproduces_published': ok_live,
        'naive_trimmed_mean': m_naive,
        'session_mean': m_pd,
        'cluster_robust_t': t_cl,
        'newey_west_t': t_nw,
        'nonoverlap_t': t_no,
        'nonoverlap_sessions': len(sub),
        'by_window': {},
    }

    for label, (lo, hi) in (('fit', FIT), ('test', TEST)):
        sub_events = [e for e in trimmed_events if lo <= e[0] <= hi]
        bd = defaultdict(list)
        for date, _t, v in sub_events:
            bd[date].append(v)
        pd_ = [sum(bd[d]) / len(bd[d]) for d in sorted(bd)]
        _m, t1 = naive_t([v for vs in bd.values() for v in vs])
        _m, t2 = cluster_t(bd)
        _m, t3 = nw_t(pd_, H - 1)
        _m, t4 = naive_t(pd_[::H])
        print('    %-5s n_dates=%3d  naive %+7.3f | clustered %+7.3f | NW %+7.3f | nonovl %+7.3f'
              % (label, len(pd_), t1, t2, t3, t4))
        out['live_rule']['by_window'][label] = {
            'window': [lo, hi],
            'naive_t': t1, 'cluster_robust_t': t2, 'newey_west_t': t3,
            'nonoverlap_t': t4, 'dates': len(pd_),
        }

    # =================================================================== (2)
    mr_events = []
    for date in sdates:
        b = bench_eq(date, H)
        if b is None:
            continue
        for p in picks[date]:
            e60 = p.get('excess_return_60d')
            e240 = p.get('excess_return_240d')
            if e60 is None or e240 is None:
                continue
            if float(e60) < 0 and float(e240) > 0:
                r = fwd(str(p['ticker']), date, H)
                if r is None:
                    continue
                mr_events.append((date, str(p['ticker']), r - b))
    vals = [e[2] for e in mr_events]
    n = len(vals)
    mean = sum(vals) / n
    med = sorted(vals)[n // 2]
    hit = sum(1 for v in vals if v > 0) / n
    _m, t_mr = naive_t(vals)
    bd = defaultdict(list)
    for date, _t, v in mr_events:
        bd[date].append(v)
    pd_ = [sum(bd[d]) / len(bd[d]) for d in sorted(bd)]
    _m, t_mr_pd = naive_t(pd_)
    _m, t_mr_cl = cluster_t(bd)
    _m, t_mr_nw = nw_t(pd_, H - 1)
    _m, t_mr_no = naive_t(pd_[::H])
    print('\n=== (2) the signal level: MR pool, %d sessions, vs the equal-weight market ===' % H)
    print('  events=%d hit=%.3f mean=%+.3fpp median=%+.3fpp naive_t=%+.3f (published %+.2f)'
          % (n, hit, mean * 100, med * 100, t_mr, repro_event_t))
    ok_event = abs(t_mr_pd - repro_event_t) < 0.005
    print('  reproduces the published session-mean t: %s (target %.6f)'
          % ('YES' if ok_event else 'NO', repro_event_t))
    print('    session-mean naive t (the published one)      %+8.3f  (n=%d sessions)'
          % (t_mr_pd, len(pd_)))
    print('    date-clustered robust t                      %+8.3f  (n=%d events)'
          % (t_mr_cl, n))
    print('    Newey-West lag %d on the session means        %+8.3f  (n=%d sessions)'
          % (H - 1, t_mr_nw, len(pd_)))
    print('    non-overlapping subsample (every %d)       %+7.3f  (n=%d sessions)'
          % (H, t_mr_no, len(pd_[::H])))
    out['event_study'] = {
        'population': ("the MR entry pool (e240 > 0 and e60 < 0) over the frozen "
                       "2020-2026 published picks, %d sessions" % len(sdates)),
        'population_label': ('訊號層：MR 進場池（e240 > 0 且 e60 < 0），'
                             '2020–2026 凍結發佈母體'),
        'benchmark': 'equal-weight market curve',
        'horizon_sessions': H,
        'events': n,
        'hit': hit,
        'mean': mean,
        'median': med,
        'sessions': len(pd_),
        'published_t': repro_event_t,
        'reproduced_t': t_mr_pd,
        'reproduces_published': ok_event,
        'naive_per_event_t': t_mr,
        'cluster_robust_t': t_mr_cl,
        'newey_west_t': t_mr_nw,
        'nonoverlap_t': t_mr_no,
        'nonoverlap_sessions': len(pd_[::H]),
    }

    if EVENTS_OUT:
        with io.open(EVENTS_OUT, 'w', encoding='utf-8', newline='') as fh:
            json.dump([[d, t, round(v, 12)] for d, t, v in events], fh,
                      ensure_ascii=False)
        print('\nsaved the per-event sample: %s' % EVENTS_OUT)

    with io.open(RESULT_OUT, 'w', encoding='utf-8', newline='') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print('\nsaved: %s' % RESULT_OUT)

    if not (ok_live and ok_event):
        print('\nFAILED: the naive t values did not reproduce the published ones')
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
