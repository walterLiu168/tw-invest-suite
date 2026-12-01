# -*- coding: utf-8 -*-
"""Wave 2 of the D073/D074 search: rules designed on the FULL candidate universe.

The wave-1 variants could only re-rank the 12 longs the screen published.
This wave can select ANY name in the universe the screen ranked but never
published - so a rule can finally be something the screen never was.

PRE-REGISTERED VARIANT FAMILIES (written before the universe was built, with
an economic reason for each; the parameter choices inside a family are made on
the FIT window only):

  H1 liquidity     the screen's long side has NO liquidity filter at all
                   (the inventory confirmed it) - so the typical losing trade
                   may be a name you cannot actually trade.  -> add a
                   volume filter at the universe median.
  H2 size tilt     the composite score is 50% market-cap percentile, so the
                   screen is largely a large-cap beta.  -> rank by momentum
                   alone, and separately inside a market-cap band.
  H3 pullback      buy names that pulled back inside a long-term uptrend.
  H4 buckets       the screen ranks INSIDE four price buckets, which forces
                   three picks per bucket and mixes micro caps with large
                   ones.  -> rank the whole universe at once.

Measurement: 20-day excess vs TWII, on the DATE-LEVEL mean series, with the
naive t, the Newey-West t (lag 19) and the non-overlapping t all reported
(D074: the naive t is inflated ~sqrt(20)).  Gate: fit window passes the
Bonferroni threshold on BOTH the naive and the NW t, and every calendar year
is >= 0; the test window is the confirmation, not the selection.

Read-only.  Writes one result file in scripts/_debug.
"""
import json
import gzip
import math
import os
import pickle
import sys
from bisect import bisect_right
from collections import defaultdict

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
DBG = os.path.join(REPO, 'scripts', '_debug')
UNIVERSE = os.path.join(DBG, '_universe')
PICKS = os.path.join(DBG, '_history_picks')
PRICE_CACHE = os.path.join(DBG, '_price_history_v3.pkl')
CURVE = os.path.join(DBG, '_market_curve_v2.json')
OUT = os.path.join(DBG, '_search_v2_signal.json')

FIT = ('2020-01-02', '2023-12-29')
TEST = ('2024-01-02', '2026-11-30')
H = 20
KS = (6, 12)
ALPHA = 0.05
TRIM = 0.05

# ---- variant families: (basis, size_band, liquidity, pullback) -------------
FAMILIES = [
    ('er240', None, None, False),      # momentum alone (H2)
    ('er240', None, 'vol50', False),   # + liquidity floor (H1)
    ('er240', None, 'vol50', True),    # + pullback (H3)
    ('er240', (30, 70), None, False),  # momentum inside a size band (H2)
    ('composite', None, None, False),  # the screen's formula, universe-wide (H4)
    ('composite', None, 'vol50', False),
]


def load_universe():
    out = {}
    if not os.path.isdir(UNIVERSE):
        return out
    for name in sorted(os.listdir(UNIVERSE)):
        if not name.endswith('.json.gz'):
            continue
        date = name[:10]
        with gzip.open(os.path.join(UNIVERSE, name), 'rt', encoding='utf-8') as fh:
            out[date] = json.load(fh)
    return out


def load_published():
    out = {}
    for name in sorted(os.listdir(PICKS)):
        if not name.endswith('.json'):
            continue
        with open(os.path.join(PICKS, name), encoding='utf-8') as fh:
            d = json.load(fh)
        date = d.get('date') or name[:-5]
        longs = [p for p in d.get('picks', []) if p.get('horizon') == 'long']
        if longs:
            out[date] = longs
    return out


def pctile(values, field):
    """Universe-wide mid-rank percentile (the screen's method, one universe)."""
    valid = [(t, float(v)) for t, v in values if v is not None]
    res = {t: 0.0 for t, _ in values}
    if not valid:
        return res
    ordered = sorted(valid, key=lambda it: (it[1], it[0]))
    n = len(ordered)
    if n == 1:
        res[ordered[0][0]] = 100.0
        return res
    i = 0
    while i < n:
        j = i
        while j + 1 < n and ordered[j + 1][1] == ordered[i][1]:
            j += 1
        p = ((i + j) / 2) / (n - 1) * 100.0
        for k in range(i, j + 1):
            res[ordered[k][0]] = p
        i = j + 1
    return res


def select(day, basis, band, liq, pullback, k, cached):
    """The names this variant would have bought on `day`."""
    rows = cached['rows']
    if not rows:
        return []
    p = cached['pct']
    if band:
        lo, hi = band
        rows = [r for r in rows if lo <= p['mc'][r['t']] <= hi]
    if liq == 'vol50':
        rows = [r for r in rows if r['v'] >= cached['vol50']]
    if pullback:
        rows = [r for r in rows if r.get('e60') is not None and r['e60'] < 0]
    key = {'er240': 'e240', 'er120': 'e120', 'er60': 'e60',
           'composite': 'score'}[basis]
    if basis == 'composite':
        # the screen's composite, recomputed on the universe-wide percentiles
        sc = {}
        for r in rows:
            sc[r['t']] = round(p['mc'][r['t']] * 0.50 + p['e240'][r['t']] * 0.30
                               + p['e120'][r['t']] * 0.10 + p['e60'][r['t']] * 0.10, 4)
        rows.sort(key=lambda r: (-sc[r['t']], r['t']))
        return [r['t'] for r in rows[:k]]
    rows.sort(key=lambda r: (-p[key].get(r['t'], 0.0), r['t']))
    return [r['t'] for r in rows[:k]]


def naive_t(x):
    n = len(x)
    if n < 3:
        return 0.0, 0.0
    m = sum(x) / n
    sd = (sum((v - m) ** 2 for v in x) / (n - 1)) ** 0.5
    return m, (m / (sd / n ** 0.5) if sd else 0.0)


def nw_t(x, lag):
    n = len(x)
    if n < 4:
        return 0.0, 0.0
    m = sum(x) / n
    e = [v - m for v in x]
    g0 = sum(v * v for v in e) / n
    lrv = g0
    for l in range(1, min(lag, n - 1) + 1):
        w = 1.0 - l / (lag + 1.0)
        lrv += 2.0 * w * (sum(e[i] * e[i + l] for i in range(n - l)) / n)
    if lrv <= 0:
        return m, 0.0
    return m, m / (lrv / n) ** 0.5


def main():
    universe = load_universe()
    published = load_published()
    if not universe:
        raise SystemExit('no universe files: run _universe_rebuild.py --mode build first')
    with open(PRICE_CACHE, 'rb') as fh:
        ph = pickle.load(fh)
    cal, hist = ph['calendar'], ph['hist']
    cal_index = {d: i for i, d in enumerate(cal)}
    mc = json.load(open(CURVE, encoding='utf-8'))
    cdates = mc['dates']
    cdidx = {d: i for i, d in enumerate(cdates)}

    sys.path.insert(0, os.path.join(REPO, 'scripts'))
    from db_client import get_db_config
    import pymysql
    conn = pymysql.connect(**get_db_config())
    cur = conn.cursor(pymysql.cursors.DictCursor)
    cur.execute("SELECT Date, Close, Adj_Close FROM tw_index WHERE Date >= '2019-01-01' "
                "ORDER BY Date")
    rows = cur.fetchall()
    conn.close()
    twc = {str(r['Date']): float(r['Adj_Close'] or r['Close']) for r in rows}
    twd = sorted(twc)
    tw = {d: twc[d] / twc[twd[0]] for d in twd}
    twidx = {d: i for i, d in enumerate(twd)}

    def fwd(t, date, h):
        i = cdidx.get(date)
        if i is None or i + h >= len(cdates):
            return None
        hh = hist.get(t)
        if not hh:
            return None
        j = bisect_right(hh[0], cdidx[date]) - 1
        if j < 0:
            return None
        p0 = hh[1][j]
        k = bisect_right(hh[0], cdidx[cdates[i + h]]) - 1
        if k < 0:
            return None
        p1 = hh[1][k]
        if p0 <= 0:
            return None
        return p1 / p0 - 1.0

    def bench(date, h):
        i = twidx.get(date)
        if i is None or i + h >= len(twd):
            return None
        d1 = twd[i + h]
        if date not in tw or d1 not in tw:
            return None
        return tw[d1] / tw[date] - 1.0

    # per-day universe percentiles (cache per date: the ranking inputs)
    day_cache = {}
    for date, payload in universe.items():
        rows = []
        for members in payload.get('buckets', {}).values():
            rows.extend(members)
        if not rows:
            continue
        p = {
            'mc': pctile([(r['t'], r.get('mc')) for r in rows], 'mc'),
            'e240': pctile([(r['t'], r.get('e240')) for r in rows], 'e240'),
            'e120': pctile([(r['t'], r.get('e120')) for r in rows], 'e120'),
            'e60': pctile([(r['t'], r.get('e60')) for r in rows], 'e60'),
        }
        vols = sorted(r['v'] for r in rows)
        vol50 = vols[len(vols) // 2] if vols else 0
        day_cache[date] = {'rows': rows, 'pct': p, 'vol50': vol50}

    dates = sorted(day_cache)
    print('universe sessions: %d (%s .. %s)' % (len(dates), dates[0], dates[-1]))

    variants = []
    for fam in FAMILIES:
        for k in KS:
            variants.append((fam, k))
    for k in KS:                       # controls: the screen's published rule
        variants.append((('control_score', None, None, False), k))
        variants.append((('control_ticker', None, None, False), k))
    tcrit = 3.05        # Bonferroni for ~16 variants, alpha 0.05 (conservative)
    try:
        from scipy.stats import t as _t
        tcrit = float(_t.ppf(1 - ALPHA / (2 * len(variants)), df=1200))
    except Exception:
        pass
    print('variants: %d | Bonferroni t threshold: %.3f\n' % (len(variants), tcrit))

    def measure(variant, lo, hi):
        fam, k = variant
        basis, band, liq, pullback = fam
        per_date, per_name = [], []
        by_year = defaultdict(list)
        for date in dates:
            if not (lo <= date <= hi):
                continue
            b = bench(date, H)
            if b is None:
                continue
            if basis.startswith('control'):
                longs = published.get(date) or []
                longs = sorted(longs, key=lambda p: str(p['ticker']))
                if basis == 'control_score':
                    longs = sorted(longs, key=lambda p: (-(p.get('score') or 0),
                                                         str(p['ticker'])))
                names = [str(p['ticker']) for p in longs[:k]]
            else:
                names = select(date, basis, band, liq, pullback, k, day_cache[date])
            exc = []
            for t in names:
                r = fwd(t, date, H)
                if r is None:
                    continue
                exc.append(r - b)
            if exc:
                per_date.append(sum(exc) / len(exc))
                per_name.extend(exc)
                by_year[date[:4]].append(sum(exc) / len(exc))
        if not per_date:
            return {'status': 'NOT_EVALUABLE'}
        m, t_n = naive_t(per_date)
        _mnw, t_nw = nw_t(per_date, H - 1)
        sub = per_date[::H]
        _ms, t_no = naive_t(sub)
        s = sorted(per_name)
        n = len(s)
        kk = int(n * TRIM)
        core = s[kk:n - kk] if n - 2 * kk > 0 else s
        trim = sum(core) / len(core)
        med = s[n // 2]
        years = {y: sum(v) / len(v) for y, v in sorted(by_year.items())}
        return {'status': 'OK', 'n_dates': len(per_date), 'mean': m, 't_naive': t_n,
                't_nw': t_nw, 't_nonovl': t_no, 'n_nonovl': len(sub),
                'name_trim': trim, 'name_median': med, 'name_n': n,
                'years': years, 'years_ok': all(v >= 0 for v in years.values())}

    results = {}
    survivors = []
    hdr = ('%-46s %-5s %7s %8s %8s %8s %9s %9s %-9s'
           % ('variant', 'window', 'n', 'mean', 't_naive', 't_nw', 'trim_name',
              'med_name', 'years>=0'))
    print(hdr)
    for v in variants:
        tag = '%s%s_K%d' % (v[0][0], '' if v[0][1] is None else '_band', v[1])
        tag = tag.replace('None', 'x')
        for wname, (lo, hi) in (('fit', FIT), ('test', TEST)):
            r = measure(v, lo, hi)
            results['%s|%s' % (tag, wname)] = r
            if r['status'] != 'OK':
                print('%-46s %-5s %s' % (tag, wname, r['status']))
                continue
            ys = ' '.join('%s:%+.1f' % (y, x * 100) for y, x in r['years'].items())
            print('%-46s %-5s %7d %+7.2f%% %+8.2f %+8.2f %+8.3f%% %+8.3f%% %-9s %s'
                  % (tag, wname, r['n_dates'], r['mean'] * 100, r['t_naive'],
                     r['t_nw'], r['name_trim'] * 100, r['name_median'] * 100,
                     'OK' if r['years_ok'] else 'NO', ys))
            if wname == 'fit' and r['t_naive'] > tcrit and r['t_nw'] > tcrit \
                    and r['years_ok']:
                survivors.append(tag)

    print('\nsurvivors of the FIT window (naive t > %.2f AND NW t > %.2f AND every '
          'year >= 0): %d' % (tcrit, tcrit, len(survivors)))
    for tag in survivors:
        f = results.get('%s|fit' % tag, {})
        t = results.get('%s|test' % tag, {})
        print('  %-46s fit t_nw %+.2f trim %+.3f%% | test t_nw %+.2f trim %+.3f%% '
              'years_ok %s'
              % (tag, f.get('t_nw', 0), (f.get('name_trim') or 0) * 100,
                 t.get('t_nw', 0), (t.get('name_trim') or 0) * 100, t.get('years_ok')))

    json.dump({'protocol': {'fit': FIT, 'test': TEST, 'horizon': H,
                             't_crit': tcrit, 'variants': len(variants),
                             'families': [list(f) for f in FAMILIES]},
               'results': results, 'survivors': survivors},
              open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
    print('\nsaved: %s' % OUT)


if __name__ == '__main__':
    main()
