"""Unit tests for the position profile (row 1) and the rule-calendar sample.

No database access: the profile is measured from a synthetic equity curve.
The point is that the page cannot quote a count it did not measure - the old
wording said "70 trading days" when the sample was 72, and "10-16% idle cash"
when the measured band was 8.49%-16.50%.

    python -m unittest tests.test_position_profile_disclosure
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


def curve(points):
    """points: (positions, equity, cash)"""
    return [{'date': '2026-01-%02d' % (i + 1), 'positions': n, 'equity': eq, 'cash': c}
            for i, (n, eq, c) in enumerate(points)]


class PositionProfile(unittest.TestCase):
    def test_the_distribution_is_counted(self):
        equity = curve([(5, 1000000.0, 100000.0), (5, 1000000.0, 120000.0),
                        (6, 1000000.0, 1000.0), (6, 1000000.0, 2000.0)])
        out = ai_ledger._position_profile(equity)
        self.assertEqual(out['days'], 4)
        self.assertEqual(out['by_count'], {'5': 2, '6': 2})
        self.assertEqual(out['most_common_count'], 5)
        self.assertEqual(out['most_common_days'], 2)

    def test_the_idle_cash_band_is_measured(self):
        equity = curve([(5, 1000000.0, 100000.0), (5, 1000000.0, 150000.0),
                        (6, 1000000.0, 1000.0)])
        out = ai_ledger._position_profile(equity)
        band = out['idle_cash_by_count']['5']
        self.assertEqual(band['min'], 10.0)
        self.assertEqual(band['max'], 15.0)
        self.assertEqual(band['median'], 15.0)
        self.assertEqual(out['idle_cash_by_count']['6']['max'], 0.1)

    def test_an_empty_curve_is_not_a_profile(self):
        self.assertEqual(ai_ledger._position_profile([]), {})
        self.assertEqual(ai_ledger._position_profile(None), {})

    def test_the_row_carries_the_measurement(self):
        equity = curve([(5, 1000000.0, 100000.0), (5, 1000000.0, 150000.0),
                        (6, 1000000.0, 1000.0)])
        text = ai_ledger._position_row(ai_ledger._position_profile(equity))
        self.assertIn('3 個交易日', text)
        self.assertIn('5 檔 2 天', text)
        self.assertIn('6 檔 1 天', text)
        self.assertIn('10.0%～15.0%', text)

    def test_the_source_names_no_range(self):
        with io.open(os.path.join(REPO, 'src', 'ai_ledger.py'), encoding='utf-8') as fh:
            source = fh.read()
        self.assertNotIn('10–16% 的資金是常駐現金', source)
        self.assertNotIn('樣本裡 70 個交易日有 13 天', source)


class PositionProfileInvariants(unittest.TestCase):
    def test_a_consistent_profile_passes(self):
        equity = curve([(5, 1000000.0, 100000.0), (6, 1000000.0, 1000.0)])
        ai_ledger._check_position_profile(ai_ledger._position_profile(equity))

    def test_an_empty_profile_is_refused(self):
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_position_profile({})

    def test_a_days_count_that_does_not_add_up_is_refused(self):
        profile = {'days': 9, 'by_count': {'5': 2}, 'most_common_count': 5,
                   'most_common_days': 2, 'idle_cash_by_count': {}}
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_position_profile(profile)

    def test_a_most_common_count_that_is_not_the_most_common_is_refused(self):
        profile = {'days': 4, 'by_count': {'5': 1, '6': 3}, 'most_common_count': 5,
                   'most_common_days': 1, 'idle_cash_by_count': {}}
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_position_profile(profile)

    def test_an_unordered_band_is_refused(self):
        profile = {'days': 2, 'by_count': {'5': 2}, 'most_common_count': 5,
                   'most_common_days': 2,
                   'idle_cash_by_count': {'5': {'min': 15.0, 'median': 10.0, 'max': 5.0}}}
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_position_profile(profile)

    def test_an_empty_band_is_refused(self):
        profile = {'days': 2, 'by_count': {'5': 2}, 'most_common_count': 5,
                   'most_common_days': 2, 'idle_cash_by_count': {'5': None}}
        with self.assertRaises(ai_ledger.RenderAssertionError):
            ai_ledger._check_position_profile(profile)


class RuleCalendarSample(unittest.TestCase):
    def test_the_sample_days_are_the_equity_points(self):
        payload = {'equity': [{}, {}, {}], 'sessions_available': 2}
        self.assertEqual(ai_ledger._sample_days(payload), 3)
        self.assertEqual(ai_ledger._unevaluated_days(payload), 1)

    def test_a_missing_published_count_is_not_a_negative_number(self):
        payload = {'equity': [{}, {}], 'sessions_available': None}
        self.assertEqual(ai_ledger._unevaluated_days(payload), 2)


if __name__ == '__main__':
    unittest.main()
