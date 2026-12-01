# -*- coding: utf-8 -*-
"""Are the published t-statistics valid?  Overlapping windows inflate them.

Every 20-day forward excess measured on consecutive sessions shares 19 of its 20
days with its neighbour, so the effective number of independent observations is
roughly n/h, not n.  A t-statistic computed as if the n session means were
independent is therefore overstated by about sqrt(h) - about 4.5x at h=20.

This script measures the same series three ways:
  naive   : t as published (each session's mean treated as an observation)
  NW      : Newey-West HAC standard error, lag = h-1 (allows the overlap)
  non-ovl : t on a non-overlapping subsample (every h-th session)

It also prints the published-style cross-sectional (per-name) t for reference.

Read-only.  Writes one result file in scripts/_debug.
"""
import json
import os
import sys
from bisect import bisect_right
from collections import defaultdict

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
DBG = os.path.join(REPO, 'scripts', '_debug')
PICKS = os.path.join(DBG, '_history_picks')
CACHE = os.environ.get('PRICE_MATRIX', os.path.join(DBG, '_price_matrix.json'))
CURVE = os.path.join(DBG, '_market_curve_v2.json')
OUT = os.path.join(DBG, '_search_v1b_significance.json')

FIT = ('2020-01-02', '2023-12-29')
TEST = ('2024-01-02', '2026-11-30')
H = 20
VARIANTS = [('score', 6, 'none'), ('score', 3, 'none'), ('ticker', 6, 'none'),
            ('e240', 3, 'none'), ('e240', 6, 'none'),
            ('score', 6, 'e60<0'), ('score', 6, 'mr')]

px = json.load(open(CACHE, encoding='utf-8'))
dates_of = {t: [d for d, _ in sorted(s.items())] for t, s in px.items()}
closes = {t: [c for _, c in sorted(s.items())] for t, s in px.items()}
mc = json.load(open(CURVE, encoding='utf-8'))
cdates = mc['dates']
cdidx = {d: i for i, d in enumerate(cdates)}

sys.path.insert(0, os.path.join(REPO, 'scripts'))
from db_client import get_db_config  # noqa: E402
import pymysql  # noqa: E402
conn = pymysql.connect(**get_db_config())
cur = conn.cursor(pymysql.cursors.DictCursor)
cur.execute("SELECT Date, Close, Adj_Close FROM tw_index WHERE Date >= '2019-01-01' ORDER BY Date")
rows = cur.fetchall()
conn.close()
tw_close = {str(r['Date']): float(r['Adj_Close'] or r['Close']) for r in rows}
tw_dates = sorted(tw_close)
tw = {d: tw_close[d] / tw_close[tw_dates[0]] for d in tw_dates}
tw_idx = {d: i for i, d in enumerate(tw_dates)}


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
    p0, p1 = price_at(t, date), price_at(t, date)
    if p0 is None:
        return None
    p1 = price_at(t, cdates[i + h])
    if p1 is None or p0 <= 0:
        return None
    return p1 / p0 - 1.0


def bench(date, h):
    i = tw_idx.get(date)
    if i is None or i + h >= len(tw_dates):
        return None
    d1 = tw_dates[i + h]
    if date not in tw or d1 not in tw:
        return None
    return tw[d1] / tw[date] - 1.0


E60 = ('excess_return_60d', 'e60')
E240 = ('excess_return_240d', 'e240')


def getf(p, keys):
    for k in keys:
        if p.get(k) is not None:
            try:
                return float(p[k])
            except (TypeError, ValueError):
                return None
    return None


picks = {}
for name in sorted(os.listdir(PICKS)):
    if not name.endswith('.json'):
        continue
    with open(os.path.join(PICKS, name), encoding='utf-8') as fh:
        d = json.load(fh)
    date = d.get('date') or name[:-5]
    longs = [p for p in d.get('picks', []) if p.get('horizon') == 'long']
    if longs:
        picks[date] = longs
sdates = sorted(picks)


def selection(date, basis, k, filt):
    out = []
    for p in picks[date]:
        e60, e240 = getf(p, E60), getf(p, E240)
        if filt == 'e240>0' and not (e240 is not None and e240 > 0):
            continue
        if filt == 'e60<0' and not (e60 is not None and e60 < 0):
            continue
        if filt == 'mr' and not (e60 is not None and e240 is not None and e60 < 0 and e240 > 0):
            continue
        out.append(p)
    if basis == 'score':
        out.sort(key=lambda p: (-(p.get('score') or 0), str(p['ticker'])))
    elif basis == 'ticker':
        out.sort(key=lambda p: str(p['ticker']))
    elif basis == 'e240':
        out.sort(key=lambda p: (-(getf(p, E240) if getf(p, E240) is not None else -9e9),
                                str(p['ticker'])))
    return out[:k]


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
    """Newey-West HAC t for the mean, with Bartlett kernel and `lag` lags."""
    n = len(x)
    if n < 4:
        return 0.0, 0.0
    m = sum(x) / n
    e = [v - m for v in x]
    g0 = sum(v * v for v in e) / n
    lrv = g0
    for l in range(1, min(lag, n - 1) + 1):
        w = 1.0 - l / (lag + 1.0)
        cov = sum(e[i] * e[i + l] for i in range(n - l)) / n
        lrv += 2.0 * w * cov
    if lrv <= 0:
        return m, 0.0
    return m, m / (lrv / n) ** 0.5


def series(variant, lo, hi):
    basis, k, filt = variant
    per_date, per_name = [], []
    for date in sdates:
        if not (lo <= date <= hi):
            continue
        b = bench(date, H)
        if b is None:
            continue
        exc = []
        for p in selection(date, basis, k, filt):
            r = fwd(str(p['ticker']), date, H)
            if r is None:
                continue
            exc.append(r - b)
        if exc:
            per_date.append(sum(exc) / len(exc))
            per_name.extend(exc)
    return per_date, per_name


print('h = %d sessions.  Overlapping windows: a session mean at d and at d+1 '
      'share 19 of 20 days.\n' % H)
print('%-16s %-5s %6s %9s %9s %9s %9s' %
      ('variant', 'window', 'n', 'naive_t', 'NW_t', 'nonovl_t', 'name_t'))
out = {}
for v in VARIANTS:
    tag = '%s_K%d_%s' % v
    for wname, (lo, hi) in (('fit', FIT), ('test', TEST)):
        pd_, pn_ = series(v, lo, hi)
        if len(pd_) < 4:
            continue
        m_naive, t_naive = naive_t(pd_)
        m_nw, t_nw = nw_t(pd_, H - 1)
        sub = pd_[::H]
        m_no, t_no = naive_t(sub)
        m_nm, t_nm = naive_t(pn_)
        out['%s|%s' % (tag, wname)] = {'n': len(pd_), 'mean': m_naive,
                                       't_naive': t_naive, 't_nw': t_nw,
                                       't_nonoverlap': t_no, 'n_nonoverlap': len(sub),
                                       't_name_flat': t_nm}
        print('%-16s %-5s %6d %+9.2f %+9.2f %+9.2f %+9.2f'
              % (tag, wname, len(pd_), t_naive, t_nw, t_no, t_nm))

print('\n--- gate reading (t > 3.287 Bonferroni for 48 variants) ---')
for k, v in out.items():
    print('%-22s naive %s | NW %s | non-overlap %s (n=%d)'
          % (k, 'PASS' if v['t_naive'] > 3.287 else 'fail',
             'PASS' if v['t_nw'] > 3.287 else 'fail',
             'PASS' if v['t_nonoverlap'] > 3.287 else 'fail', v['n_nonoverlap']))

json.dump({'h': H, 'note': 'naive t treats overlapping session means as '
                            'independent; NW = Newey-West lag h-1; non-ovl = '
                            'every h-th session',
           'results': out}, open(OUT, 'w', encoding='utf-8'),
          ensure_ascii=False, indent=1)
print('\nsaved: %s' % OUT)
