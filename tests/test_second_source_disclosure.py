"""Unit tests for the second-source disclosure (the independent import line).

No database access: the measurement is checked against a fake cursor and the
disclosure text against synthetic states.  The point is that the page cannot
print a fact it did not measure - the old wording named a date and a row
count that the nightly rewrites every night, so it was false within hours of
the publication.

    python -m unittest tests.test_second_source_disclosure
"""
import io
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)
if os.path.join(REPO, 'src') not in sys.path:
    sys.path.insert(0, os.path.join(REPO, 'src'))

import ai_ledger  # noqa: E402


class FakeCursor:
    """Answers the two shapes the measurement asks for."""

    def __init__(self, per_day=None, last_priced=''):
        self.per_day = per_day or {}
        self.last_priced = last_priced
        self.calls = []

    def execute(self, sql, args=()):
        self.calls.append((' '.join(sql.split()), args))

    def fetchone(self):
        sql = self.calls[-1][0]
        args = self.calls[-1][1]
        if 'ORDER BY Date DESC LIMIT 1' in sql:
            return {'Date': self.last_priced} if self.last_priced else None
        day = args[0]
        rows, priced = self.per_day.get(day, (0, 0))
        return {'n': rows, 'priced': priced}

    def fetchall(self):
        return []


def state(priced_days=(), rows_per_day=1963, measured_at='2026-11-27',
          last_priced='2026-09-01', days=('2026-11-25', '2026-11-26', '2026-11-27')):
    window = []
    for day in days:
        priced = rows_per_day if day in priced_days else 0
        window.append({'date': day, 'rows': rows_per_day,
                       'priced': priced, 'unpriced': rows_per_day - priced})
    priced_list = [w['date'] for w in window if w['priced'] > 0]
    return {
        'table': 'daily_data',
        'measured_at': measured_at,
        'last_priced_date': last_priced,
        'window_dates': len(window),
        'window_rows_total': sum(w['rows'] for w in window),
        'window_priced_dates': len(priced_list),
        'window_priced_date_list': priced_list,
        'window': window,
        'cross_checkable': bool(priced_list),
    }


class SecondSourceText(unittest.TestCase):
    def test_no_priced_day_keeps_the_original_claim(self):
        text = ai_ledger._second_source_row(state())
        self.assertIn('沒有離線第二來源可以交叉驗證', text)
        self.assertIn('2026-09-01', text)          # the measured value
        self.assertIn('2026-11-27', text)          # when it was measured
        self.assertIn('5,889', text)               # 1963 x 3 rows
        for day in ('2026-11-25', '2026-11-26', '2026-11-27'):
            self.assertIn(day, text)               # the days it measured

    def test_a_priced_day_changes_the_headline(self):
        text = ai_ledger._second_source_row(state(priced_days=('2026-11-27',)))
        self.assertNotIn('沒有離線第二來源', text)
        self.assertIn('1 天可以在第二來源上交叉驗證', text)
        self.assertIn('2026-11-27', text)
        self.assertIn('2026-11-25', text)          # the days without a price

    def test_the_text_carries_the_measured_values_not_a_named_date(self):
        text = ai_ledger._second_source_row(state(last_priced='2027-01-05'))
        self.assertIn('2027-01-05', text)
        self.assertNotIn('2026-09-01', text)

    def test_the_source_names_no_date(self):
        # the regression guard: the old wording was a literal date in the page
        with io.open(os.path.join(REPO, 'src', 'ai_ledger.py'), encoding='utf-8') as fh:
            source = fh.read()
        self.assertNotIn('最後一天是 2026-09-01', source)
        self.assertNotIn('live 窗 11-25／11-26／11-27 各有 1,963 列', source)


class SecondSourceInvariants(unittest.TestCase):
    def test_a_consistent_state_passes(self):
        ai_ledger._check_second_source(state(), '2026-11-27')
        ai_ledger._check_second_source(state(priced_days=('2026-11-27',)), '2026-11-27')

    def test_counts_that_do_not_add_up_are_refused(self):
        broken = state()
        broken['window'][0]['unpriced'] = 1
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_second_source(broken, '2026-11-27')

    def test_a_summary_that_disagrees_with_the_rows_is_refused(self):
        broken = state()
        broken['window_priced_dates'] = 2
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_second_source(broken, '2026-11-27')

        broken = state()
        broken['window_dates'] = 9
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_second_source(broken, '2026-11-27')

        broken = state()
        broken['cross_checkable'] = True
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_second_source(broken, '2026-11-27')

        broken = state()
        broken['window_rows_total'] = 1
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_second_source(broken, '2026-11-27')

    def test_a_measurement_from_another_day_is_refused(self):
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_second_source(state(), '2026-11-28')


class SecondSourceMeasurement(unittest.TestCase):
    def test_the_measurement_reads_the_window_and_the_last_priced_day(self):
        cur = FakeCursor(per_day={'2026-11-25': (1963, 0),
                                   '2026-11-26': (1963, 0),
                                   '2026-11-27': (1963, 1928)},
                         last_priced='2026-11-27')
        out = ai_ledger._second_source_state(
            cur, ['2026-11-25', '2026-11-26', '2026-11-27'])
        self.assertEqual(out['last_priced_date'], '2026-11-27')
        self.assertEqual(out['window_dates'], 3)
        self.assertEqual(out['window_rows_total'], 5889)
        self.assertEqual(out['window_priced_dates'], 1)
        self.assertEqual(out['window_priced_date_list'], ['2026-11-27'])
        self.assertTrue(out['cross_checkable'])
        self.assertEqual(out['window'][2]['unpriced'], 35)
        # the descending lookup, not MAX() with the Close filter
        self.assertTrue(any('ORDER BY Date DESC LIMIT 1' in sql
                            for sql, _ in cur.calls))
        self.assertFalse(any('MAX(Date)' in sql for sql, _ in cur.calls))


if __name__ == '__main__':
    unittest.main()
