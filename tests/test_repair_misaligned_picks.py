"""Unit tests for the option-B repair executor's pure logic.

No database access: the executor's write path is exercised against a fake
cursor, and the drift detector against synthetic rows.  The point is that the
SQL shape and the "refuse when the rows drifted" behaviour are checked before
anything is ever written to the database.

    python -m unittest tests.test_repair_misaligned_picks
"""
import os
import sys
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
if REPO not in sys.path:
    sys.path.insert(0, REPO)

from scripts import repair_misaligned_picks as ex  # noqa: E402


class FakeCursor:
    def __init__(self, rowcount=1):
        self.calls = []
        self.rowcount = rowcount

    def execute(self, sql, args=()):
        self.calls.append((sql, args))


PLAN = [
    {'id': 1, 'run_date': '2026-09-01', 'ticker': 'AAA',
     'changes': {'excess_return_60d': [0.1, 0.2]},
     'before': {'excess_return_60d': 0.1, 'excess_return_240d': None,
                'close_at_pick': None}},
    {'id': 2, 'run_date': '2026-09-02', 'ticker': 'BBB',
     'changes': {'close_at_pick': [10.0, 11.0]},
     'before': {'excess_return_60d': None, 'excess_return_240d': None,
                'close_at_pick': 10.0}},
]


class LiteralTests(unittest.TestCase):
    def test_the_decimals_are_exact(self):
        self.assertEqual(ex.literal('excess_return_60d', 0.108878), '0.108878')
        self.assertEqual(ex.literal('excess_return_240d', -0.126965), '-0.126965')
        self.assertEqual(ex.literal('close_at_pick', 234.5), '234.50')
        self.assertEqual(ex.literal('close_at_pick', 130), '130.00')
        self.assertEqual(ex.literal('excess_return_60d', 0.1234565), '0.123457')

    def test_none_stays_none(self):
        self.assertIsNone(ex.literal('close_at_pick', None))


class SameTests(unittest.TestCase):
    def test_equal_values(self):
        self.assertTrue(ex.same(1.0, 1.0))
        self.assertTrue(ex.same(1.0, 1.0000000001))

    def test_different_values(self):
        self.assertFalse(ex.same(1.0, 1.1))
        self.assertFalse(ex.same(None, 0.0))

    def test_none_equals_none(self):
        self.assertTrue(ex.same(None, None))


class DriftTests(unittest.TestCase):
    def setUp(self):
        self.current = {
            1: {'id': 1, 'excess_return_60d': 0.1, 'excess_return_240d': None,
                'close_at_pick': None},
            2: {'id': 2, 'excess_return_60d': None, 'excess_return_240d': None,
                'close_at_pick': 10.0},
        }

    def test_a_matching_database_has_no_drift(self):
        self.assertEqual(ex.drift(PLAN, self.current), [])

    def test_a_changed_value_is_drift(self):
        changed = dict(self.current)
        changed[1] = dict(self.current[1], excess_return_60d=0.15)
        found = ex.drift(PLAN, changed)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['why'], 'value changed')

    def test_a_nulled_value_is_drift(self):
        nulled = dict(self.current)
        nulled[2] = dict(self.current[2], close_at_pick=None)
        found = ex.drift(PLAN, nulled)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['why'], 'now NULL')

    def test_a_missing_row_is_drift(self):
        found = ex.drift(PLAN, {1: self.current[1]})
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]['why'], 'row is gone')


class SqlShapeTests(unittest.TestCase):
    def test_every_update_carries_the_old_value(self):
        cur = FakeCursor()
        written = ex.apply_plan(PLAN, cur)
        self.assertEqual(written, 2)
        self.assertEqual(len(cur.calls), 2)
        for sql, args in cur.calls:
            self.assertTrue(sql.startswith('UPDATE market_screen_picks SET '))
            self.assertIn(' WHERE id = %s AND ', sql)
            fields = len(sql.split('SET ')[1].split(' WHERE ')[0].split(','))
            self.assertEqual(len(args), fields + 2)   # new values + id + old values

    def test_a_row_that_changed_under_us_is_refused(self):
        cur = FakeCursor(rowcount=0)
        with self.assertRaises(RuntimeError):
            ex.apply_plan(PLAN, cur)


class PlanFileTests(unittest.TestCase):
    def test_the_plan_file_next_to_the_script_is_complete(self):
        import json
        path = os.path.join(os.path.dirname(os.path.abspath(ex.__file__)),
                            'repair_misaligned_picks_plan.json')
        self.assertTrue(os.path.isfile(path), 'the plan file must ship with the script')
        with open(path, 'r', encoding='utf-8') as fh:
            plan = json.load(fh)
        items = plan.get('plan') or []
        self.assertEqual(len(items), 72)
        summary = plan.get('summary') or {}
        self.assertEqual(summary.get('rows_changed'), 72)
        for item in items:
            self.assertIn('id', item)
            self.assertIn('before', item)
            self.assertTrue(item.get('changes'))
            for field in item['changes']:
                self.assertIn(field, ('excess_return_60d', 'excess_return_240d',
                                      'close_at_pick'))


if __name__ == '__main__':
    unittest.main()
