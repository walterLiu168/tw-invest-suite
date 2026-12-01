# -*- coding: utf-8 -*-
"""Read the canonical 64-cell sweep (production engine) and show the gates.

`_n_sweep_canonical.py` swept N x hold x exposure x order with the PRODUCTION
engine (AIV2 terms, kill switch off, FILL-NEXT-OPEN, stop -12%, 130% rule on)
and wrote `_n_sweep_canonical.json`.  D068 concluded "0 of 64 pass"; this
script shows WHICH gate each cell fails, because "0/64" hides the difference
between "no cell can hold the drawdown bar" and "no cell's typical trade makes
money".

Read-only.
"""
import json
import os

DBG = r'C:\Users\icemo\Projects\tw-invest-suite\scripts\_debug'
SRC = os.path.join(DBG, '_n_sweep_canonical.json')
DEPOSIT = 0.017

with open(SRC, encoding='utf-8') as fh:
    data = json.load(fh)

print('top-level keys:', list(data)[:20])
for k, v in data.items():
    if isinstance(v, dict):
        print('  %s: dict with %d keys -> %s' % (k, len(v), list(v)[:6]))
    elif isinstance(v, list):
        print('  %s: list with %d items' % (k, len(v)))
        if v and isinstance(v[0], dict):
            print('     first item keys: %s' % list(v[0]))
    else:
        print('  %s: %r' % (k, str(v)[:120]))

# find the cells
cells = None
for k, v in data.items():
    if isinstance(v, dict) and len(v) > 8:
        sample = list(v.values())[0]
        if isinstance(sample, dict):
            cells = (k, v)
            break
if cells is None:
    for k, v in data.items():
        if isinstance(v, list) and v and isinstance(v[0], dict):
            cells = (k, {i: x for i, x in enumerate(v)})
            break

if cells is None:
    raise SystemExit('no cell container found')

key, rows = cells
print('\nusing container %r with %d rows' % (key, len(rows)))
sample = list(rows.values())[0]
print('row fields: %s' % list(sample))

if key != 'results':
    raise SystemExit('unexpected container')

print('\ngate_counts (D068): %s' % json.dumps(data.get('gate_counts'),
                                             ensure_ascii=False, indent=1))
print('mdd bars: %s | savings %s' % (data.get('mdd_bars'), data.get('savings_rate')))
print('trimming: %s' % json.dumps(data.get('trimming_convention'),
                                  ensure_ascii=False)[:400])

out = []
for tag, r in rows.items():
    g = r.get('gates') or {}
    out.append((tag, r, g))
out.sort(key=lambda x: x[1].get('mdd') or -9)

print('\n%-24s %8s %8s %8s %7s %8s %8s %8s  gates'
      % ('cell', 'net', 'CAGR', 'MDD', 'expo', 'cost/y', 'rt/y', 'med_trade'))
for tag, r, g in out:
    print('%-24s %+7.1f%% %+7.2f%% %+7.2f%% %6.1f%% %7.2f%% %7.1f %+7.2f%%  %s'
          % (tag, (r.get('net') or 0) * 100, (r.get('cagr') or 0) * 100,
             (r.get('mdd') or 0) * 100, (r.get('avg_exposure') or 0) * 100,
             (r.get('cost_per_avg_equity_year') or 0) * 100,
             r.get('round_trips_per_year') or 0,
             (r.get('trimmed_trade_mean') or 0) * 100,
             ','.join(k for k, v in g.items() if v)))

mdd_ok = [(t, r) for t, r, g in out if (r.get('mdd') or -9) > -0.25]
print('\ncells inside MDD 25%%: %d of %d' % (len(mdd_ok), len(out)))

# the D074 gate set: replace "CAGR > the deposit" (64/64 pass -> no
# discriminating power) with D048's exposure-paired excess, and keep the
# per-trade bulk gates.
sample_row = out[0][1]
print('\none row: gates=%s' % json.dumps(sample_row.get('gates'), ensure_ascii=False))
print('       trades keys=%s' % list((sample_row.get('trades') or {})))
print('\n%-24s %9s %9s %9s %9s  %s'
      % ('cell', 'excess_paired', 'trim_mean', 'trim_med', 'MDD', 'D074 gate'))
d074_pass = []
for tag, r, g in out:
    tr = r.get('trades') or {}
    tm = tr.get('trimmed_5pct_mean')
    md = tr.get('median')
    ex = r.get('excess_paired_taiex')
    gate = []
    if (r.get('mdd') or -9) > -0.25:
        gate.append('MDD<=25')
    if ex is not None and ex > 0:
        gate.append('paired>0')
    if tm is not None and tm > 0:
        gate.append('trim>0')
    if md is not None and md > 0:
        gate.append('median>0')
    if len(gate) == 4:
        d074_pass.append(tag)
    print('%-24s %+8.2f%% %9s %9s %+8.2f%%  %s'
          % (tag, (ex or 0) * 100,
             ('%+.2f%%' % (tm * 100)) if tm is not None else '-',
             ('%+.2f%%' % (md * 100)) if md is not None else '-',
             (r.get('mdd') or 0) * 100, ','.join(gate)))
print('\nD074 gate set (MDD<=25 AND paired>0 AND trim>0 AND median>0): %d pass'
      % len(d074_pass))

for t, r in mdd_ok:
    print('  %-24s CAGR %+7.2f%%/yr  cost %5.2f%%/eq-yr  rt %6.1f/yr  '
          'avg_pos %5.1f  expo %5.1f%%  net %+8.1f%%'
          % (t, (r.get('cagr') or 0) * 100, (r.get('cost_per_avg_equity_year') or 0) * 100,
             r.get('round_trips_per_year') or 0, r.get('avg_positions') or 0,
             (r.get('avg_exposure') or 0) * 100, (r.get('net') or 0) * 100))
    if r.get('year_by_year'):
        print('      per year: %s'
              % ', '.join('%s %+.1f%%' % (k, v * 100) if isinstance(v, (int, float))
                          else '%s %s' % (k, v)
                          for k, v in r['year_by_year'].items()))

