# -*- coding: utf-8 -*-
"""The ex-dividend event table: the whole database, counted by date.

The page has to disclose that the account's returns are computed on RAW closes
(`db_client.RETURN_DEFINITION = calendar_day_raw_price_return_v1`), so on an
ex-rights session the price steps down and the raw series books a loss that
never happened - and the rule set stops a position at -12%.

The page used to print a window that was hardcoded in the artifact
(`["2026-08-12", "2026-11-30"]`), so it went stale as soon as the account
traded one more session.  This script produces the WINDOW-FREE data instead:

  date_counts   every date in `daily_data2_full` that carries an ex-dividend
                flag, with how many rows it carries
  events        every ex-dividend row as (ticker, date)

With those two, the page can count the events inside ITS OWN window - and
inside the window of its own held tickers - without any number being written
down anywhere.  The research population's own event list (the long-pick
universe, with each event's raw return against the previous close) is
measured here as well, so the page's research claim has the same kind of
behind it.

Read-only: SELECTs only, no writes, no schema changes.

    python -X utf8 scripts/_debug/_exdiv_event_table.py
"""
from __future__ import annotations

import io
import json
import os
import sys
from datetime import datetime

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, 'scripts'))
import db_client as db  # noqa: E402

PICKS_DIR = os.environ.get('PICKS_DIR', os.path.join(HERE, '_history_picks'))
RESULT_OUT = os.environ.get('RESULT_OUT', os.path.join(HERE, '_exdiv_event_table.json'))
STOP = -12.0


def long_universe_tickers():
    """The tickers the research population actually holds (long picks)."""
    held = set()
    if not os.path.isdir(PICKS_DIR):
        return sorted(held)
    for name in sorted(os.listdir(PICKS_DIR)):
        if not name.endswith('.json'):
            continue
        try:
            with io.open(os.path.join(PICKS_DIR, name), encoding='utf-8-sig') as fh:
                d = json.load(fh)
        except Exception:
            continue
        for p in d.get('picks') or []:
            if p.get('horizon') == 'long':
                held.add(str(p['ticker']))
    return sorted(held)


def main() -> int:
    out = {
        'measured_at': datetime.now().isoformat(),
        'measured_by': ('scripts/_debug/_exdiv_event_table.py (read-only SELECTs on '
                        'daily_data2_full; the table below is window-free so the page '
                        'can count inside its own window)'),
        'source_table': 'daily_data2_full',
        'source_flag': 'is_ex_div = 1',
        'stop_threshold_pct': STOP,
    }

    with db.get_cursor() as c:
        # ---- the whole table ------------------------------------------------
        c.execute("SELECT COUNT(*) n, COUNT(DISTINCT Ticker) t, MIN(Date) lo, MAX(Date) hi "
                  "FROM daily_data2_full")
        u = c.fetchone()
        out['universe'] = {
            'rows': int(u['n']),
            'tickers': int(u['t']),
            'date_min': str(u['lo']),
            'date_max': str(u['hi']),
        }
        print('daily_data2_full: %s rows, %s tickers, %s..%s'
              % (u['n'], u['t'], u['lo'], u['hi']))

        # ---- the per-date table --------------------------------------------
        c.execute("SELECT Date, COUNT(*) n FROM daily_data2_full WHERE is_ex_div = 1 "
                  "GROUP BY Date ORDER BY Date")
        rows = c.fetchall()
        date_counts = {str(r['Date']): int(r['n']) for r in rows}
        out['date_counts'] = date_counts
        out['events_total'] = sum(date_counts.values())
        out['dates_total'] = len(date_counts)
        print('ex-dividend rows: %s over %s dates (%s..%s)'
              % (out['events_total'], len(date_counts),
                 min(date_counts) if date_counts else None,
                 max(date_counts) if date_counts else None))

        # ---- every event, so the page can filter it by its own window ------
        c.execute("SELECT Ticker, Date FROM daily_data2_full WHERE is_ex_div = 1 "
                  "ORDER BY Date, Ticker")
        rows = c.fetchall()
        out['events'] = [[str(r['Ticker']), str(r['Date'])] for r in rows]
        print('event list: %s rows' % len(out['events']))

        # ---- the research population --------------------------------------
        tickers = long_universe_tickers()
        out['research_population'] = {
            'source': 'the long-pick universe of the frozen published picks',
            'tickers': len(tickers),
        }
        if tickers:
            marks = ','.join(['%s'] * len(tickers))
            c.execute("""
                SELECT a.Ticker, a.Date, a.Close, a.ref_price, b.prev_close
                FROM daily_data2_full a
                JOIN (SELECT Ticker, Date,
                             LAG(Close) OVER (PARTITION BY Ticker ORDER BY Date) AS prev_close
                      FROM daily_data2_full
                      WHERE Close > 0 AND Ticker IN (%s)) b
                  ON b.Ticker = a.Ticker AND b.Date = a.Date
                WHERE a.is_ex_div = 1 AND a.Ticker IN (%s)
                  AND b.prev_close IS NOT NULL AND b.prev_close > 0
                ORDER BY a.Date""" % (marks, marks),
                      tuple(tickers) + tuple(tickers))
            ev = c.fetchall()
            stops = []
            events = []
            raw_total = 0.0
            stop_total = 0.0
            worst = None
            for r in ev:
                raw = (float(r['Close']) / float(r['prev_close']) - 1) * 100
                raw_total += raw
                if worst is None or raw < worst:
                    worst = raw
                events.append([str(r['Ticker']), str(r['Date']), round(raw, 4),
                               float(r['ref_price']) if r['ref_price'] is not None else None])
                if raw <= STOP:
                    stop_total += raw
                    stops.append([str(r['Ticker']), str(r['Date']), round(raw, 4)])
            out['research_population'].update({
                'events': len(events),
                'tickers_with_events': len({e[0] for e in events}),
                'raw_return_sum_pct': round(raw_total, 4),
                'stop_events': len(stops),
                'stop_return_sum_pct': round(stop_total, 4),
                'worst_raw_pct': round(worst, 4) if worst is not None else None,
                'events_list': events,
                'stop_list': stops,
            })
            print('research population: %s tickers, %s events, %s beyond the %.0f%% stop'
                  % (len(tickers), len(events), len(stops), STOP))

    with io.open(RESULT_OUT, 'w', encoding='utf-8', newline='') as fh:
        json.dump(out, fh, ensure_ascii=False, indent=1)
    print('\nsaved: %s' % RESULT_OUT)
    return 0


if __name__ == '__main__':
    sys.exit(main())
