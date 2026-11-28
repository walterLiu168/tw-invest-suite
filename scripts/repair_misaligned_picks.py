"""Option B executor for the three misaligned published sessions - gated.

The plan (`repair_misaligned_picks_plan.json`, next to this script) lists, for
every row of the 2026-08-31 / 09-01 / 09-02 published picks, the value that is
stored today and the value the screener's own endpoint rule would have
produced.  This script applies that plan.

It is deliberately hard to run by accident:

  * no flag            -> dry run: prints what would change and whether the
                           database still matches the plan's before-values
  * --verify           -> same check, exit code 1 when the plan has drifted
  * --write            -> applies the plan (needs Walter's explicit word;
                           this script does not and cannot grant it)
  * --rollback FILE    -> restores the before-values from a rollback file

Gates before any write:
  1. the plan file must exist and cover exactly the planned rows;
  2. every row's current value must still equal the plan's before-value
     (a drift means somebody else touched the rows -> refuse);
  3. each UPDATE carries the old value in its WHERE clause, so a row that
     changed between the check and the write is refused by the database.

The whole repair runs in ONE transaction (db.get_cursor() commits on success
and rolls back on any exception), and the new values are re-read and compared
inside that same transaction before it commits.  A repair that does not
verify itself is not applied.

Nothing here touches public/ or the certified release.

Usage:
    python scripts/repair_misaligned_picks.py            # dry run
    python scripts/repair_misaligned_picks.py --verify   # drift check only
    python scripts/repair_misaligned_picks.py --write    # apply (needs authorization)
    python scripts/repair_misaligned_picks.py --rollback scripts/repair_misaligned_picks_rollback.json
"""
import io
import json
import os
import sys
from decimal import Decimal, ROUND_HALF_UP

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
WORKSPACE = (r'C:\Users\icemo\.minimax\sessions'
             r'\mvs_d5d4478672d348c198f76ab3ba6bd348\workspace')
sys.path.insert(0, os.path.join(REPO, 'scripts'))

import db_client as db  # noqa: E402

PLAN_NAME = 'repair_misaligned_picks_plan.json'
PLAN = os.path.join(HERE, PLAN_NAME)
if not os.path.isfile(PLAN):
    PLAN = os.path.join(WORKSPACE, '_d070_repair_plan.json')
ROLLBACK = os.path.join(HERE, 'repair_misaligned_picks_rollback.json')
FIELDS = ('excess_return_60d', 'excess_return_240d', 'close_at_pick')
DECIMALS = {'excess_return_60d': 6, 'excess_return_240d': 6, 'close_at_pick': 2}


def literal(field, value):
    """The exact DECIMAL literal MySQL should store (no float rounding)."""
    if value is None:
        return None
    q = Decimal(1).scaleb(-DECIMALS[field])
    return str(Decimal(repr(float(value))).quantize(q, rounding=ROUND_HALF_UP))


def same(a, b):
    if a is None or b is None:
        return a is None and b is None
    return abs(float(a) - float(b)) < 1e-9


def read_rows(cur, ids):
    """The current state of the planned rows."""
    if not ids:
        return {}
    ph = ','.join(['%s'] * len(ids))
    cur.execute("""SELECT id, excess_return_60d, excess_return_240d, close_at_pick
                   FROM market_screen_picks WHERE id IN (""" + ph + ')', tuple(ids))
    return {int(r['id']): r for r in cur.fetchall()}


def drift(plan, current):
    """Rows whose current value no longer matches the plan's before-value."""
    out = []
    for item in plan:
        row = current.get(item['id'])
        if row is None:
            out.append({'id': item['id'], 'why': 'row is gone'})
            continue
        for field, (_old, _new) in item['changes'].items():
            stored = row.get(field)
            if stored is None:
                out.append({'id': item['id'], 'field': field, 'why': 'now NULL'})
            elif not same(stored, item['before'].get(field)):
                out.append({'id': item['id'], 'field': field, 'why': 'value changed',
                            'stored': str(stored),
                            'planned_before': item['before'].get(field)})
    return out


def dry_run(plan, current):
    print('=' * 74)
    print('DRY RUN - nothing is written')
    print('=' * 74)
    drifts = drift(plan, current)
    by_date = {}
    for item in plan:
        by_date.setdefault(item['run_date'], []).append(item)
    for date in sorted(by_date):
        rows = by_date[date]
        fields = {}
        for item in rows:
            for f in item['changes']:
                fields[f] = fields.get(f, 0) + 1
        print('\n%s: %d rows, fields: %s' % (date, len(rows), fields))
        for item in rows[:3]:
            print('   ', json.dumps({'id': item['id'], 'ticker': item['ticker'],
                                     'horizon': item['horizon'],
                                     'changes': item['changes']},
                                    ensure_ascii=False))
        if len(rows) > 3:
            print('    ... and %d more' % (len(rows) - 3))
    print('\ntotal rows the plan would change :', len(plan))
    print('drifted rows (plan no longer matches the database):', len(drifts))
    for d in drifts[:10]:
        print('   ', json.dumps(d, ensure_ascii=False))
    if not drifts:
        print('\nthe database still matches the plan -> a --write run would apply it')
    return not drifts


def apply_plan(plan, cur):
    """Apply the plan.  Returns the number of rows written."""
    written = 0
    for item in plan:
        sets = []
        args = []
        where = ['id = %s']
        where_args = [item['id']]
        for field, (_old, new) in item['changes'].items():
            sets.append(field + ' = %s')
            args.append(literal(field, new))
            where.append(field + ' = %s')
            where_args.append(literal(field, _old))
        sql = ('UPDATE market_screen_picks SET ' + ', '.join(sets)
               + ' WHERE ' + ' AND '.join(where))
        cur.execute(sql, tuple(args) + tuple(where_args))
        if cur.rowcount != 1:
            raise RuntimeError('row %s changed under us (rowcount %s) - refusing'
                               % (item['id'], cur.rowcount))
        written += 1
    return written


def verify_written(plan, cur):
    """Re-read and compare, inside the same transaction."""
    current = read_rows(cur, [i['id'] for i in plan])
    bad = []
    for item in plan:
        row = current.get(item['id'])
        if row is None:
            bad.append({'id': item['id'], 'why': 'row vanished'})
            continue
        for field, (_old, new) in item['changes'].items():
            stored = row.get(field)
            if stored is None or not same(stored, new):
                bad.append({'id': item['id'], 'field': field,
                            'stored': str(stored), 'expected': str(new)})
    return bad


def write_rollback(plan, path):
    payload = {'source_plan': os.path.basename(PLAN),
               'rows': [{'id': i['id'], 'run_date': i['run_date'],
                         'ticker': i['ticker'], 'before': i['before'],
                         'after': {f: n for f, (_o, n) in i['changes'].items()}}
                        for i in plan]}
    with io.open(path, 'w', encoding='utf-8', newline='') as fh:
        json.dump(payload, fh, ensure_ascii=False, indent=1)
    print('rollback file written:', path)


def do_rollback(path, cur):
    with io.open(path, 'r', encoding='utf-8') as fh:
        payload = json.load(fh)
    rows = payload.get('rows') or []
    current = read_rows(cur, [r['id'] for r in rows])
    bad = []
    for r in rows:
        row = current.get(r['id'])
        if row is None:
            bad.append({'id': r['id'], 'why': 'row is gone'})
            continue
        for field, new in (r.get('after') or {}).items():
            stored = row.get(field)
            if stored is None or not same(stored, new):
                bad.append({'id': r['id'], 'field': field, 'stored': str(stored),
                            'expected_after': str(new)})
    if bad:
        print('ROLLBACK REFUSED - the rows do not look like the ones this file repaired:')
        for b in bad[:10]:
            print('   ', json.dumps(b, ensure_ascii=False))
        return False
    for r in rows:
        sets = []
        args = []
        for field, old in (r.get('before') or {}).items():
            sets.append(field + ' = %s')
            args.append(literal(field, old))
        if not sets:
            continue
        cur.execute('UPDATE market_screen_picks SET ' + ', '.join(sets)
                    + ' WHERE id = %s', tuple(args) + (r['id'],))
    print('rollback applied to %d rows' % len(rows))
    return True


def main():
    args = sys.argv[1:]
    if not os.path.isfile(PLAN):
        print('MISSING plan:', PLAN)
        print('regenerate it read-only with _d070_repair_plan.py, or restore it '
              'from scripts/%s' % PLAN_NAME)
        return 2
    with io.open(PLAN, 'r', encoding='utf-8') as fh:
        plan = json.load(fh)
    items = plan.get('plan') or []
    summary = plan.get('summary') or {}
    print('plan file :', PLAN)
    print('plan rows :', len(items), ' summary:', json.dumps(summary, ensure_ascii=False))

    if '--rollback' in args:
        path = args[args.index('--rollback') + 1]
        with db.get_cursor() as cur:
            ok = do_rollback(path, cur)
        return 0 if ok else 1

    if '--write' in args:
        print('\n' + '=' * 74)
        print('WRITE MODE - this changes the published feature columns in the')
        print("database.  It must only run with Walter's explicit word.")
        print('=' * 74)
        with db.get_cursor() as cur:
            current = read_rows(cur, [i['id'] for i in items])
            drifts = drift(items, current)
            if drifts:
                print('REFUSED - %d row(s) drifted since the plan was made:'
                      % len(drifts))
                for d in drifts[:10]:
                    print('   ', json.dumps(d, ensure_ascii=False))
                return 1
            expected_rows = summary.get('rows_changed')
            if expected_rows is not None and expected_rows != len(items):
                print('REFUSED - the plan says %s rows, the file has %s'
                      % (expected_rows, len(items)))
                return 1
            write_rollback(items, ROLLBACK)
            written = apply_plan(items, cur)
            bad = verify_written(items, cur)
            if bad:
                print('VERIFICATION FAILED - the transaction is rolled back:')
                for b in bad[:10]:
                    print('   ', json.dumps(b, ensure_ascii=False))
                raise SystemExit('repair not applied')
        print('\nrepaired %d rows (verified inside the transaction, committed)'
              % written)
        print('rollback file:', ROLLBACK)
        return 0

    with db.get_cursor() as cur:
        current = read_rows(cur, [i['id'] for i in items])
        ok = dry_run(items, current)
    if '--verify' in args:
        return 0 if ok else 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
