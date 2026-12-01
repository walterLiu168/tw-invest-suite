# -*- coding: utf-8 -*-
"""When does the live account trade again?  (read-only)

D069 said the live account is "frozen at 5 names" and implied it never trades
again.  That is too strong: the freeze is the cash check in buy() refusing a
partial fill, and ANY exit frees enough cash for one more slot.  The exits are
already scheduled: R5 sells a position once it has been held 20 sessions, so
the five inherited positions have expiry dates that can be computed from the
published record.

This script computes, from the PUBLISHED artifact only:
  * each open position's hold-expiry decision date and fill date
  * the session on which the live segment reaches 20 sessions (gate G1)
  * the session on which the live segment reaches 10 closed trades (gate G1b)
  * the steady state: exits per session after the inherited book has unwound

The forward calendar is built from the session list in the artifact plus the
historical market-holiday pattern (weekday minus observed sessions), so no
external assumption about December holidays is smuggled in.

NOTHING here writes to the database or to the published artifact.
"""
import json
import datetime as dt
import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ARTIFACT = os.path.join(ROOT, 'public', 'data', 'ai-ledger.json')
OUT = os.path.join(ROOT, 'scripts', '_debug', '_live_trade_resume.json')

HOLD_SESSIONS = 20
G1_SESSIONS = 20
G1B_CLOSED_TRADES = 10
LIVE_START = '2026-11-25'


def d(s):
    return dt.date.fromisoformat(s)


def sessions_of(payload):
    return [p['date'] for p in payload['equity']]


def holiday_pattern(sessions):
    """(month, day) -> True for every market holiday we can observe.

    A market holiday is a WEEKDAY that is not a session.  Only the covered
    range can be observed directly; for the forward calendar the same
    month-day is treated as a holiday, plus 01-01 (New Year's Day, which the
    covered range cannot contain).  Nothing else is assumed.
    """
    session_set = set(sessions)
    first = d(sessions[0])
    last = d(sessions[-1])
    holidays = set()
    day = first
    while day <= last:
        if day.weekday() < 5 and day.isoformat() not in session_set:
            holidays.add((day.month, day.day))
        day += dt.timedelta(days=1)
    holidays.add((1, 1))          # New Year's Day - always a Taiwan market holiday
    return holidays


def forward_sessions(last, count, holidays):
    """The next `count` trading sessions after `last`."""
    out = []
    day = d(last) + dt.timedelta(days=1)
    while len(out) < count:
        if day.weekday() < 5 and (day.month, day.day) not in holidays:
            out.append(day.isoformat())
        day += dt.timedelta(days=1)
    return out


def main():
    with open(ARTIFACT, encoding='utf-8') as fh:
        payload = json.load(fh)
    sessions = sessions_of(payload)
    last = sessions[-1]
    holidays = holiday_pattern(sessions)

    live = payload.get('live_segment') or {}
    open_positions = payload.get('positions') or {}
    live_sessions_done = [s for s in sessions if s >= LIVE_START]

    # ---- 1. the inherited book: when does each position expire?
    horizon = 400
    fwd = forward_sessions(last, horizon, holidays)
    expiry = []
    for ticker, pos in sorted(open_positions.items()):
        held = int(pos.get('sessions_held') or 0)
        need = HOLD_SESSIONS - held
        if need <= 0:
            decision = last
        else:
            decision = fwd[need - 1]
        idx = fwd.index(decision)
        # AIV2 fills at the NEXT session's open -> cash frees one session later
        fill = fwd[idx + 1] if idx + 1 < len(fwd) else None
        expiry.append({
            'ticker': ticker, 'name': pos.get('name'),
            'entry_date': pos.get('entry_date'),
            'sessions_held': held,
            'sessions_to_hold_cap': max(need, 0),
            'hold_cap_decision_date': decision,
            'expected_fill_date': fill,
            'stop_loss': -0.12,
        })

    # ---- 2. the live segment reaches G1 (20 sessions) on ...
    need_g1 = G1_SESSIONS - len(live_sessions_done)
    g1_date = fwd[need_g1 - 1] if need_g1 > 0 else live_sessions_done[-1]

    # ---- 3. the live segment reaches G1b (10 closed trades) on ...
    # Every exit sells one inherited position; each exit frees one slot, so the
    # account buys one new position, which exits 20 sessions after ITS entry.
    exits = []           # (date, ticker)
    for e in expiry:
        if e['expected_fill_date']:
            exits.append((e['expected_fill_date'], e['ticker']))
    exits.sort()
    # new positions enter one session after the cash is free (decision at the
    # close, next-open fill) and exit 20 sessions later
    entries = []
    for fill_date, _t in exits:
        idx = fwd.index(fill_date) if fill_date in fwd else None
        if idx is None or idx + 1 >= len(fwd):
            continue
        entry = fwd[idx + 1]
        entries.append(entry)
        out_idx = idx + 1 + HOLD_SESSIONS
        if out_idx < len(fwd):
            exits.append((fwd[out_idx], 'new'))
    exits.sort()
    g1b_date = exits[G1B_CLOSED_TRADES - 1][0] if len(exits) >= G1B_CLOSED_TRADES else None

    # ---- 4. turnover: how many exits per session once the book is self-
    # sustaining.  The account holds 5 names and each lives 20 sessions, so
    # the steady rate is 5/20 = 0.25 exits per session (one exit every 4
    # sessions) - the account can never hold a 6th name, so it never grows.
    by_date = {}
    for dt_, _t in exits:
        by_date.setdefault(dt_, 0)
        by_date[dt_] += 1
    tail_sessions = fwd[-60:]
    tail_exits = sum(1 for dt_, _t in exits if dt_ in tail_sessions)
    steady_rate = tail_exits / len(tail_sessions) if tail_sessions else 0.0
    steady_from = None
    if exits:
        # the inherited book is fully unwound on the last inherited exit
        inherited = sorted(e['expected_fill_date'] for e in expiry
                           if e['expected_fill_date'])
        steady_from = inherited[-1] if inherited else None

    result = {
        'artifact': os.path.relpath(ARTIFACT, ROOT),
        'artifact_nightly_id': payload.get('nightly_id'),
        'last_session_in_artifact': last,
        'live_start': LIVE_START,
        'live_sessions_done': len(live_sessions_done),
        'live_sessions_needed_for_g1': need_g1,
        'g1_evaluable_from': g1_date,
        'g1b_evaluable_from': g1b_date,
        'g1b_closed_trades_projected': len(exits),
        'inherit_book_expiry': expiry,
        'first_exit_fill_date': exits[0][0] if exits else None,
        'inherited_book_unwound_on': steady_from,
        'steady_exits_per_session': round(steady_rate, 4),
        'steady_exits_per_session_note': ('the account holds 5 names and each lives '
                                          '20 sessions -> 5/20 = 0.25 exits per '
                                          'session; it can never hold a 6th name'),
        'exits_first_12': [{'date': d_, 'ticker': t_} for d_, t_ in exits[:12]],
        'exits_per_session_tail': [
            {'date': k, 'n': v} for k, v in sorted(by_date.items())
        ][-12:],
        'holiday_pattern_month_days': sorted(['%02d-%02d' % m for m in holidays]),
        'note': ('hold_cap-only timeline: it is the LATEST possible date, because '
                 'a position can leave earlier (dropped out of the published 24, '
                 'or -12% stop loss).  Earlier exits only make the gates '
                 'evaluable earlier.'),
    }
    with open(OUT, 'w', encoding='utf-8') as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)

    print('artifact            :', result['artifact'], '| nightly', payload.get('nightly_id'))
    print('last session        :', last)
    print('live sessions done  :', len(live_sessions_done), '/', G1_SESSIONS)
    print('G1 evaluable from   :', g1_date)
    print('G1b evaluable from  :', g1b_date, '(projected closed trades:', len(exits), ')')
    print('first exit fill     :', result['first_exit_fill_date'])
    print('inherited unwound on:', result['inherited_book_unwound_on'])
    print('steady turnover     :', result['steady_exits_per_session'],
          'exits per session (one exit every',
          round(1 / result['steady_exits_per_session'], 1)
          if result['steady_exits_per_session'] else '-', 'sessions)')
    print('--- first 12 projected live-segment exits ---')
    for row in result['exits_first_12']:
        print('  ', row['date'], row['ticker'])
    print('--- inherited book expiry ---')
    for e in expiry:
        print('  %s %-6s entry %s  held %2d  -> hold_cap decision %s  fill %s'
              % (e['ticker'], e['name'] or '', e['entry_date'], e['sessions_held'],
                 e['hold_cap_decision_date'], e['expected_fill_date']))
    print('--- exits per session (tail) ---')
    for row in result['exits_per_session_tail']:
        print('  ', row['date'], '->', row['n'])
    print('written:', OUT)


if __name__ == '__main__':
    sys.exit(main())
