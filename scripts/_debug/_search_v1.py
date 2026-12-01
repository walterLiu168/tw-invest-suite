# -*- coding: utf-8 -*-
"""Wave 1 of the D073 search: which SELECTION has an edge that is not a tail?

Protocol (pre-registered in D073, before any variant was computed):
  * fit window   2020-01-02 .. 2023-12-29   (selection happens here)
  * test window  2024-01-02 .. 2026-11-30   (confirmation happens here)
  * signal gate  trimmed 20-day excess vs TWII, t > 3 (Bonferroni-corrected
                 for the number of variants), every calendar year >= 0
  * primary horizon 20 days only; 10 and 60 are reported as sensitivity and
    are NOT used for selection (that would be extra multiplicity)
  * the t-statistic is computed on the DATE-LEVEL mean series (one number per
    session), because the cross-sectional series inflates t by ignoring the
    correlation between the names picked on the same day.  (The published
    t values in D055/D062 use the flattened cross-sectional series, so they
    are larger than the date-level ones computed here; both are reported.)

Variants are built only from fields that exist in the historical pick files,
so every variant can be reproduced offline without the screen.  The script
prints which fields it actually found, so a missing field is visible rather
than silently defaulted.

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
OUT = os.path.join(DBG, '_search_v1.json')

FIT = ('2020-01-02', '2023-12-29')
TEST = ('2024-01-02', '2026-11-30')
H = 20
PRIMARY_HORIZON = 20
SENSITIVITY_HORIZONS = (10, 60)
TRIM = 0.05

# ---- inputs ----------------------------------------------------------------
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
cur.execute("SELECT Date, Close, Adj_Close FROM tw_index "
            "WHERE Date >= '2019-01-01' ORDER BY Date")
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
    """Forward return over h sessions from `date`, on the market calendar."""
    i = cdidx.get(date)
    if i is None or i + h >= len(cdates):
        return None
    d1 = cdates[i + h]
    p0, p1 = price_at(t, date), price_at(t, d1)
    if p0 is None or p1 is None or p0 <= 0:
        return None
    return p1 / p0 - 1.0


def bench(date, h, which='twii'):
    if which == 'twii':
        i = tw_idx.get(date)
        if i is None or i + h >= len(tw_dates):
            return None
        d1 = tw_dates[i + h]
        if date not in tw or d1 not in tw:
            return None
        return tw[d1] / tw[date] - 1.0
    i = cdidx.get(date)
    if i is None or i + h >= len(cdates):
        return None
    return mc['index'][cdates[i + h]] / mc['index'][date] - 1.0


# ---- picks -----------------------------------------------------------------
picks = {}
found_keys = set()
for name in sorted(os.listdir(PICKS)):
    if not name.endswith('.json'):
        continue
    with open(os.path.join(PICKS, name), encoding='utf-8') as fh:
        d = json.load(fh)
    date = d.get('date') or name[:-5]
    longs = [p for p in d.get('picks', []) if p.get('horizon') == 'long']
    if not longs:
        continue
    for p in longs:
        found_keys.update(p.keys())
    picks[date] = longs
sdates = sorted(picks)
print('pick files: %d dates  %s .. %s' % (len(sdates), sdates[0], sdates[-1]))
print('per-pick fields available: %s' % ', '.join(sorted(found_keys)))

E60_KEYS = ('excess_return_60d', 'e60')
E240_KEYS = ('excess_return_240d', 'e240')


def getf(p, keys):
    for k in keys:
        if p.get(k) is not None:
            try:
                return float(p[k])
            except (TypeError, ValueError):
                return None
    return None


def price_momentum(t, date, back=60):
    """close_at_pick relative to the price `back` sessions earlier."""
    p1 = price_at(t, date)
    i = cdidx.get(date)
    if p1 is None or i is None:
        return None
    j = i - back
    if j < 0:
        return None
    p0 = price_at(t, cdates[j])
    if p0 is None or p0 <= 0:
        return None
    return p1 / p0 - 1.0


# ---- variants --------------------------------------------------------------
BASES = ('score', 'ticker', 'e240', 'pmom60')
KS = (3, 6, 12)
FILTERS = ('none', 'e240>0', 'e60<0', 'mr')


def rank_key(basis):
    if basis == 'score':
        return lambda p: -(p.get('score') or 0)
    if basis == 'ticker':
        return lambda p: str(p['ticker'])
    if basis == 'e240':
        return lambda p: -(getf(p, E240_KEYS) or -9e9)
    if basis == 'pmom60':
        return lambda p: -(price_momentum(str(p['ticker']), _DATE[0]) or -9e9)
    raise ValueError(basis)


def build_selection(date, basis, k, filt):
    """The names this variant would have bought on `date`."""
    out = []
    for p in picks[date]:
        e60 = getf(p, E60_KEYS)
        e240 = getf(p, E240_KEYS)
        if filt == 'e240>0' and not (e240 is not None and e240 > 0):
            continue
        if filt == 'e60<0' and not (e60 is not None and e60 < 0):
            continue
        if filt == 'mr' and not (e60 is not None and e240 is not None
                                 and e60 < 0 and e240 > 0):
            continue
        out.append(p)
    if basis == 'pmom60':
        _DATE[0] = date
        out.sort(key=lambda p: -(price_momentum(str(p['ticker']), date) or -9e9))
    else:
        out.sort(key=rank_key(basis))
    return out[:k]


_DATE = [None]


# ---- statistics ------------------------------------------------------------
def trim_stats(vals, trim=TRIM):
    s = sorted(vals)
    n = len(s)
    if n == 0:
        return None
    k = int(n * trim)
    core = s[k:n - k] if n - 2 * k > 0 else s
    mean = sum(s) / n
    tm = sum(core) / len(core)
    med = s[n // 2]
    var = sum((x - tm) ** 2 for x in core) / max(1, len(core) - 1)
    t = tm / ((var ** 0.5) / len(core) ** 0.5) if len(core) > 1 else 0.0
    total = sum(s)
    top = sum(s[-max(1, n // 100):]) / total if total > 0 else 0.0
    return {'n': n, 'mean': mean, 'median': med, 'trim': tm, 't': t,
            'top1_share': top}


def date_level_t(series):
    """t on the per-session mean series (cross-sectional correlation kept)."""
    n = len(series)
    if n < 3:
        return 0.0, 0.0
    m = sum(series) / n
    sd = (sum((x - m) ** 2 for x in series) / (n - 1)) ** 0.5
    if sd == 0:
        return m, 0.0
    return m, m / (sd / n ** 0.5)


def window(name, lo, hi):
    return [d for d in sdates if lo <= d <= hi]


def measure(variant, h, bench_name, lo, hi):
    basis, k, filt = variant
    per_name, per_date, by_year = [], [], defaultdict(list)
    for date in window('w', lo, hi):
        sel = build_selection(date, basis, k, filt)
        if not sel:
            continue
        b = bench(date, h, bench_name)
        if b is None:
            continue
        exc = []
        for p in sel:
            t = str(p['ticker'])
            r = fwd(t, date, h)
            if r is None:
                continue
            e = r - b
            exc.append(e)
            per_name.append(e)
        if exc:
            per_date.append(sum(exc) / len(exc))
            by_year[date[:4]].append(sum(exc) / len(exc))
    if not per_date:
        return {'status': 'NOT_EVALUABLE', 'reason': 'no observations'}
    ts = trim_stats(per_name)
    dm, dt_ = date_level_t(per_date)
    years = {y: sum(v) / len(v) for y, v in sorted(by_year.items())}
    return {'status': 'OK', 'n_dates': len(per_date), 'n_names': len(per_name),
            'date_mean': dm, 'date_t': dt_, 'date_median': trim_stats(per_date)['median'],
            'name_mean': ts['mean'], 'name_median': ts['median'],
            'name_trim': ts['trim'], 'name_t_flat': ts['t'],
            'top1_share': ts['top1_share'], 'years': years,
            'years_all_nonneg': all(v >= 0 for v in years.values())}


# ---- run -------------------------------------------------------------------
variants = [(b, k, f) for b in BASES for k in KS for f in FILTERS]
print('\nvariants: %d  (= %d bases x %d K x %d filters)'
      % (len(variants), len(BASES), len(KS), len(FILTERS)))
print('  primary horizon %d days, benchmark TWII, signal gate: date-level '
      't > 3 (Bonferroni) AND every year >= 0' % PRIMARY_HORIZON)

results = {}
for v in variants:
    tag = '%s_K%d_%s' % v
    fit = measure(v, PRIMARY_HORIZON, 'twii', *FIT)
    test = measure(v, PRIMARY_HORIZON, 'twii', *TEST)
    results[tag] = {'variant': v, 'fit': fit, 'test': test}

alpha = 0.05
tcrit = 2.64          # placeholder, replaced below by the Bonferroni value
try:
    from scipy.stats import t as _t
    tcrit = float(_t.ppf(1 - alpha / (2 * len(variants)),
                         df=1200))
except Exception:
    tcrit = 3.5
print('\nBonferroni-corrected t threshold for %d variants (alpha=%.3f): t > %.3f'
      % (len(variants), alpha, tcrit))

hdr = ('%-22s %-8s %8s %7s %8s %8s %-9s %-9s' %
       ('variant', 'window', 'n_date', 't', 'mean', 'median', 'years>=0', 'years'))
print(hdr)
survivors = []
for tag, r in results.items():
    for wname in ('fit', 'test'):
        w = r[wname]
        if w.get('status') != 'OK':
            print('%-22s %-8s %s' % (tag, wname, w.get('reason')))
            continue
        ys = ' '.join('%s:%+.2f' % (y, v * 100) for y, v in w['years'].items())
        flag = 'OK' if w['years_all_nonneg'] else 'NO'
        print('%-22s %-8s %8d %+7.2f %+7.2f%% %+7.2f%% %-9s %s'
              % (tag, wname, w['n_dates'], w['date_t'], w['date_mean'] * 100,
                 w['date_median'] * 100, flag, ys))
        if wname == 'fit' and w['date_t'] > tcrit and w['years_all_nonneg']:
            survivors.append(tag)

print('\n--- survivors of the FIT window (t > %.2f and every year >= 0): %d ---'
      % (tcrit, len(survivors)))
for tag in survivors:
    r = results[tag]
    print('  %-22s fit t=%+.2f mean=%+.3f%% | test t=%+.2f mean=%+.3f%% years_ok=%s'
          % (tag, r['fit']['date_t'], r['fit']['date_mean'] * 100,
             r['test']['date_t'], r['test']['date_mean'] * 100,
             r['test']['years_all_nonneg']))

out = {'protocol': {'fit': FIT, 'test': TEST, 'horizon': PRIMARY_HORIZON,
                     'benchmark': 'TWII', 'variants': len(variants),
                     't_crit_bonferroni': tcrit, 'alpha': alpha,
                     'trim': TRIM, 'statistic': 'date-level mean series'},
       'available_pick_fields': sorted(found_keys),
       'price_matrix': os.path.basename(CACHE),
       'results': results}
json.dump(out, open(OUT, 'w', encoding='utf-8'), ensure_ascii=False, indent=1)
print('\nsaved: %s' % OUT)
