# -*- coding: utf-8 -*-
"""Rebuild the equal-weight universe curve (v2) and compare it with the old one.

Why: `_market_curve.json` was built by `_mr_event_study.py` with a HARDCODED
end date ('2026-11-25'), so it stops three sessions before the data ends - and
it was built BEFORE the price repair (D057), so its daily returns may embed the
corrupted prices.  Everything that reports "excess vs the equal-weight
universe" reads this file, so the old curve's provenance has to be measured,
not assumed.

This script:
  * rebuilds the curve from the CURRENT (repaired) daily_data2_full, to the
    last date the table has;
  * writes it to a NEW file `_market_curve_v2.json` (the old file is left
    untouched so D060/D064 stay reproducible);
  * prints the difference over the overlapping range: how many sessions
    differ, by how much, and where the largest gaps are.

Read-only against the database (SELECT only).  Writes one file in scripts/_debug.
"""
import json
import os
import sys
from collections import defaultdict

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
DBG = os.path.join(REPO, 'scripts', '_debug')
OLD = os.path.join(DBG, '_market_curve.json')
NEW = os.path.join(DBG, '_market_curve_v2.json')

sys.path.insert(0, os.path.join(REPO, 'scripts'))
from db_client import get_db_config  # noqa: E402
import pymysql  # noqa: E402

conn = pymysql.connect(**get_db_config())
cur = conn.cursor(pymysql.cursors.DictCursor)
cur.execute("SELECT MAX(Date) AS d FROM daily_data2_full WHERE Close > 0")
last = str(cur.fetchone()['d'])
print('last date in daily_data2_full:', last)

cur.execute("""
WITH r AS (
  SELECT Date, Ticker, Close,
         LAG(Close) OVER (PARTITION BY Ticker ORDER BY Date) AS prev
  FROM daily_data2_full
  WHERE Date BETWEEN '2020-01-02' AND %s AND Close > 0
)
SELECT Date, AVG(CASE WHEN prev > 0 THEN Close/prev - 1.0 END) AS mret,
       COUNT(CASE WHEN prev > 0 THEN 1 END) AS n
FROM r GROUP BY Date ORDER BY Date
""", (last,))
rows = cur.fetchall()
conn.close()

mret = {str(r['Date']): float(r['mret']) for r in rows if r['mret'] is not None}
mcount = {str(r['Date']): int(r['n']) for r in rows}
dates = sorted(mret)
index = {d: 1.0 for d in dates}
for i in range(1, len(dates)):
    index[dates[i]] = index[dates[i - 1]] * (1 + mret[dates[i]])
json.dump({'dates': dates, 'index': index, 'mret': mret, 'n': mcount},
          open(NEW, 'w'))
print('new curve: %d sessions  %s -> %s  (written %s)'
      % (len(dates), dates[0], dates[-1], os.path.basename(NEW)))

old = json.load(open(OLD, encoding='utf-8'))
odates = old['dates']
oindex = old['index']
omret = old.get('mret') or {}
shared = [d for d in dates if d in odates]
print('\nold curve: %d sessions  %s -> %s' % (len(odates), odates[0], odates[-1]))
print('shared sessions: %d   new-only: %d   old-only: %d'
      % (len(shared), len(dates) - len(shared), len(odates) - len(shared)))

if shared:
    diffs = []
    for d in shared:
        if d in omret:
            diffs.append((abs(mret[d] - omret[d]), d, mret[d], omret[d]))
    diffs.sort(reverse=True)
    n_diff = sum(1 for x in diffs if x[0] > 1e-12)
    print('daily returns differing: %d of %d (%.1f%%)'
          % (n_diff, len(diffs), 100.0 * n_diff / max(1, len(diffs))))
    print('max |daily diff| : %.4f pp on %s (new %+.4f%% vs old %+.4f%%)'
          % (diffs[0][0] * 100, diffs[0][1], diffs[0][2] * 100, diffs[0][3] * 100))
    print('median |daily diff|: %.6f pp'
          % (sorted(x[0] for x in diffs)[len(diffs) // 2] * 100))
    print('\ntop 8 gaps:')
    for x in diffs[:8]:
        print('   %s  new %+7.4f%%  old %+7.4f%%   diff %6.4f pp'
              % (x[1], x[2] * 100, x[3] * 100, x[0] * 100))
    # cumulative level difference at the end of the shared range
    last_shared = shared[-1]
    print('\nindex level at %s: new %.6f  old %.6f  (ratio %.4f)'
          % (last_shared, index[last_shared], oindex[last_shared],
             index[last_shared] / oindex[last_shared]))
    # the same curve's own total return, both versions
    def total(ix, ds):
        return ix[ds[-1]] / ix[ds[0]] - 1.0
    print('total return over shared range: new %+.2f%%  old %+.2f%%'
          % (total(index, shared) * 100, total(oindex, shared) * 100))
    print('\n=> the old curve is %s the current prices.'
          % ('STALE (built before the price repair)' if n_diff else
             'identical on the shared range (only the tail was missing)'))
