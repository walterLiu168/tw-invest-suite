# -*- coding: utf-8 -*-
"""Re-screen the D068 grid (32 configs) against the gate that actually matters.

D068's conclusion was "0 of 64 configs pass" - but that criterion was the
PER-TRADE trimmed mean / median, not the money gate.  The money gate (D048) is
MDD <= 25% AND the account beats the 1.70%/yr deposit.  Those two questions
are different, so this re-screens the saved grid on the gate:

  * which configs sit inside MDD <= 25%?
  * of those, which beat the deposit, and what do they pay in friction?

Read-only.  It only reads the saved result file.
"""
import json
import os
import glob

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
DBG = os.path.join(REPO, 'scripts', '_debug')
DEPOSIT = 0.017

files = sorted(glob.glob(os.path.join(DBG, '_position_count_test*.json')))
print('saved result files:')
for f in files:
    print('  %s  (%d bytes)' % (os.path.basename(f), os.path.getsize(f)))

for f in files:
    with open(f, encoding='utf-8') as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or 'score_N6_H20_E0.50' not in data:
        continue
    print('\n=== %s ===' % os.path.basename(f))
    rows = []
    for key, s in data.items():
        rule, n, h, e = key.split('_')
        rows.append({
            'key': key,
            'rule': rule[0].upper(),
            'N': int(n[1:]),
            'H': int(h[1:]),
            'E': float(e[1:]),
            'net': s.get('net'),
            'cagr': s.get('cagr'),
            'mdd': s.get('mdd'),
            'cost': s.get('cost_of_avg_equity_annual'),
            'rt': s.get('rt_per_year'),
            'avgpos': s.get('avg_positions'),
            'med': s.get('median_ret'),
            'mean': s.get('mean_ret'),
        })
    rows.sort(key=lambda r: r['mdd'], reverse=True)
    hdr = ('%-14s %-5s %3s %4s %9s %9s %8s %9s %7s %7s %8s %8s %s'
           % ('config', 'rule', 'N', 'expo', 'net', 'CAGR', 'MDD', 'cost/eq-yr',
              'rt/yr', 'avgpos', 'median', 'mean', 'gate'))
    print(hdr)
    for r in rows:
        gate = []
        if r['mdd'] is not None and r['mdd'] > -0.25:
            gate.append('MDD<=25')
        if r['cagr'] is not None and r['cagr'] > DEPOSIT:
            gate.append('beats deposit')
        if r['med'] is not None and r['med'] > 0:
            gate.append('median>0')
        if r['mean'] is not None and r['mean'] > 0:
            gate.append('mean>0')
        print('%-14s %-5s %3d %4.0f%% %+8.2f%% %+8.2f%% %+7.2f%% %8.2f%% %7.1f %7.1f '
              '%+7.2f%% %+7.2f%% %s'
              % (r['key'], r['rule'], r['N'], r['E'] * 100, r['net'] * 100,
                 r['cagr'] * 100, r['mdd'] * 100,
                 (r['cost'] or 0) * 100, r['rt'] or 0, r['avgpos'] or 0,
                 (r['med'] or 0) * 100, (r['mean'] or 0) * 100, ', '.join(gate)))

    mdd_ok = [r for r in rows if r['mdd'] is not None and r['mdd'] > -0.25]
    both = [r for r in mdd_ok if r['cagr'] is not None and r['cagr'] > DEPOSIT]
    print('\ninside MDD <= 25%%: %d of %d -> %s'
          % (len(mdd_ok), len(rows), [r['key'] for r in mdd_ok]))
    print('  ...and beats the deposit: %d -> %s'
          % (len(both), [r['key'] for r in both]))
    for r in mdd_ok:
        print('   %-14s CAGR %+7.2f%%/yr  cost %5.2f%%/eq-yr  median %+6.2f%%  mean %+6.2f%%'
              % (r['key'], (r['cagr'] or 0) * 100, (r['cost'] or 0) * 100,
                 (r['med'] or 0) * 100, (r['mean'] or 0) * 100))
    print('\n  exposure grid: which exposure values were tested? %s'
          % sorted({r['E'] for r in rows}))
    print('  N values tested: %s | holding values: %s | rules: %s'
          % (sorted({r['N'] for r in rows}), sorted({r['H'] for r in rows}),
             sorted({r['rule'] for r in rows})))
