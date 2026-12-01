# -*- coding: utf-8 -*-
"""Compare the rebuild against the screen itself, field by field.

The rebuild does not reproduce the published top 3 per bucket on every date.
Two possible reasons: (a) the candidate set differs, (b) a feature value
differs (market_cap / 60 / 120 / 240-day return).  This runs the SCREEN itself
for one date with the zen analyzer stubbed out (the zen text is only
rationale) and captures its candidate objects, then compares them with the
rebuild's rows for the same tickers.

Read-only.
"""
import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(r'C:\Users\icemo\Projects\tw-invest-suite')
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / 'scripts'))

import db_client as db          # noqa: E402
import market_screen as ms      # noqa: E402

DATE = sys.argv[1] if len(sys.argv) > 1 else '2023-12-29'


class FakeZen:
    def analyze(self, *a, **k):
        return type('R', (), {'position': None, 'bias': None, 'center': None})()

    def format_read(self, r):
        return ''


ms.zen = FakeZen()

captured = {}
_orig = ms.enrich_long_term_returns


def spy(candidates, target_date):
    _orig(candidates, target_date)
    captured['cands'] = candidates


ms.enrich_long_term_returns = spy

original_latest = db.latest_date
db.latest_date = lambda table='daily_data2_full': DATE
t0 = time.time()
try:
    with db.report_date(DATE):
        result = ms.screen_market(enforce_features=False)
finally:
    db.latest_date = original_latest
print('screen ran in %.1fs' % (time.time() - t0))

cands = captured.get('cands') or []
screen = {}
for c in cands:
    screen[c.ticker] = {
        'close': c.close,
        'mc': c.market_cap,
        'e60': c.excess_return_60d,
        'e120': getattr(c, 'excess_return_120d', None),
        'e240': c.excess_return_240d,
    }
print('screen candidates: %d' % len(screen))

# the rebuild's rows for the same date
sys.path.insert(0, str(ROOT / 'scripts' / '_debug'))
import _universe_rebuild as ur   # noqa: E402

data = ur.build_price_history()
cal, hist = data['calendar'], data['hist']
cal_index = {d: i for i, d in enumerate(cal)}
industry_map = db.all_industries()
shares_map = db.all_shares_outstanding()
buckets, rows = ur.rebuild_session(DATE, hist, cal, cal_index, industry_map, shares_map)
mine = {r['t']: r for r in rows}
print('rebuild candidates: %d' % len(mine))

only_screen = sorted(set(screen) - set(mine))
only_mine = sorted(set(mine) - set(screen))
print('only in screen: %d %s' % (len(only_screen), only_screen[:8]))
print('only in rebuild: %d %s' % (len(only_mine), only_mine[:8]))

diff = {'close': [], 'mc': [], 'e60': [], 'e120': [], 'e240': []}
for t in sorted(set(screen) & set(mine)):
    s, m = screen[t], mine[t]
    for key, sk in (('close', 'close'), ('mc', 'mc'), ('e60', 'e60'),
                    ('e120', 'e120'), ('e240', 'e240')):
        a, b = s.get(sk), m.get(key)
        if a is None and b is None:
            continue
        if a is None or b is None:
            diff[key].append((t, a, b))
            continue
        tol = max(1e-6, abs(float(a)) * 1e-9)
        if abs(float(a) - float(b)) > tol:
            diff[key].append((t, a, b))
for key, rows_ in diff.items():
    print('%-6s differing: %d  %s' % (key, len(rows_), rows_[:4]))

# the screen's own top 3 per bucket vs the rebuild's
print('\n--- published vs rebuilt top 3 per bucket ---')
for label, _lo, _hi in ms.PRICE_BUCKETS:
    mine_top = [r['t'] for r in sorted(buckets.get(label, []),
                                       key=lambda r: (-r['score'], r['t']))[:3]]
    theirs = sorted([c.ticker for c in result.get(label, {}).get('long', [])])
    print('%-9s screen=%s rebuild=%s %s' % (label, theirs, mine_top,
                                           'OK' if theirs == mine_top else 'DIFF'))
    if theirs != mine_top:
        for t in theirs:
            if t in screen and t in mine:
                print('    %s screen mc=%s e60=%s e120=%s e240=%s | rebuild mc=%s '
                      'e60=%s e120=%s e240=%s'
                      % (t, screen[t]['mc'], screen[t]['e60'], screen[t]['e120'],
                         screen[t]['e240'], mine[t]['mc'], mine[t]['e60'],
                         mine[t]['e120'], mine[t]['e240']))
        for t in mine_top:
            if t not in theirs and t in mine:
                print('    (rebuild only) %s mc=%s e240=%s' % (t, mine[t]['mc'],
                                                              mine[t]['e240']))
