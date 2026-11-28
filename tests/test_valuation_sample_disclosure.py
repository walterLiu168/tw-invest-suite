"""Unit tests for the valuation-fallback sample (disclosure row 13).

No database access: the sample is measured from synthetic trades and closes.
The point is that the page cannot quote a count it did not measure.  The
first draft quoted 3,220 "position x trading day" pairs; that count took
every trade - buys and sells alike - as a position held until the end of
the sample, so the days after a position was sold were counted again and
again (2,788 of the 3,220 pairs were never held days).  The real sample is
one interval per position: buy -> sell, or buy -> the last session.

    python -m unittest tests.test_valuation_sample_disclosure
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

SESSIONS = ['2026-01-02', '2026-01-05', '2026-01-06', '2026-01-07', '2026-01-08']
LIVE_SESSIONS = ['2026-11-24', '2026-11-25', '2026-11-26']


def closes_for(tickers, sessions=None):
    sessions = sessions or SESSIONS
    return {(t, d): 100.0 for t in tickers for d in sessions}


def trade(action, ticker, date):
    return {'action': action, 'ticker': ticker, 'date': date}


class ValuationSample(unittest.TestCase):
    def test_a_closed_position_is_one_interval(self):
        trades = [trade('buy', '2330', '2026-01-02'),
                  trade('sell', '2330', '2026-01-06')]
        out = ai_ledger._valuation_sample(trades, SESSIONS, closes_for(['2330']))
        self.assertEqual(out['positions'], 1)
        # 01-02, 01-05, 01-06 - the two sessions after the exit are not held
        self.assertEqual(out['position_days'], 3)
        self.assertEqual(out['without_close'], 0)

    def test_an_open_position_runs_to_the_last_session(self):
        out = ai_ledger._valuation_sample([trade('buy', '2330', '2026-01-02')],
                                          SESSIONS, closes_for(['2330']))
        self.assertEqual(out['positions'], 1)
        self.assertEqual(out['position_days'], len(SESSIONS))

    def test_two_buys_one_sell_are_paired_fifo(self):
        trades = [trade('buy', '2330', '2026-01-02'),
                  trade('buy', '2330', '2026-01-05'),
                  trade('sell', '2330', '2026-01-06')]
        out = ai_ledger._valuation_sample(trades, SESSIONS, closes_for(['2330']))
        self.assertEqual(out['positions'], 2)
        # closed interval 01-02 -> 01-06 (3 days) plus the open one 01-05 -> 01-08 (4)
        self.assertEqual(out['position_days'], 7)

    def test_a_missing_close_is_the_fallback_firing(self):
        closes = closes_for(['2330'])
        del closes[('2330', '2026-01-05')]
        trades = [trade('buy', '2330', '2026-01-02'),
                  trade('sell', '2330', '2026-01-06')]
        out = ai_ledger._valuation_sample(trades, SESSIONS, closes)
        self.assertEqual(out['position_days'], 3)
        self.assertEqual(out['without_close'], 1)
        self.assertEqual(out['examples'], [{'ticker': '2330', 'date': '2026-01-05'}])

    def test_the_live_split_is_by_session_not_by_entry(self):
        # opened before live_start, still held inside the live window:
        # those sessions are live position-days
        closes = closes_for(['2330'], LIVE_SESSIONS)
        trades = [trade('buy', '2330', '2026-11-24')]
        out = ai_ledger._valuation_sample(trades, LIVE_SESSIONS, closes)
        self.assertEqual(out['positions'], 1)
        self.assertEqual(out['position_days'], 3)
        self.assertEqual(out['live_positions'], 1)
        self.assertEqual(out['live_position_days'], 2)
        self.assertEqual(out['live_without_close'], 0)

    def test_the_counts_are_nested(self):
        out = ai_ledger._valuation_sample([trade('buy', '2330', '2026-01-02')],
                                          SESSIONS, closes_for(['2330']))
        self.assertGreaterEqual(out['position_days'], out['positions'])
        self.assertLessEqual(out['without_close'], out['position_days'])
        self.assertLessEqual(out['live_position_days'], out['position_days'])
        self.assertLessEqual(out['live_without_close'], out['live_position_days'])
        self.assertLessEqual(out['live_positions'], out['positions'])

    def test_no_trades_is_an_empty_sample(self):
        out = ai_ledger._valuation_sample([], SESSIONS, closes_for(['2330']))
        self.assertEqual(out['positions'], 0)
        self.assertEqual(out['position_days'], 0)
        self.assertEqual(out['without_close'], 0)


class ValuationRow(unittest.TestCase):
    def sample(self, **over):
        account = {'positions': 51, 'position_days': 432, 'without_close': 0,
                   'live_positions': 0, 'live_position_days': 0,
                   'live_without_close': 0}
        shadow = {'positions': 28, 'position_days': 210, 'without_close': 0,
                  'live_positions': 0, 'live_position_days': 0,
                  'live_without_close': 0}
        account.update(over.get('account') or {})
        shadow.update(over.get('shadow') or {})
        return {'account': account, 'shadow': shadow}

    def test_the_row_carries_the_measurement(self):
        text = ai_ledger._valuation_row(self.sample())
        self.assertIn('432 個「部位×交易日」（51 個部位）', text)
        self.assertIn('210 個「部位×交易日」（28 個部位）', text)
        self.assertIn('0 次觸發', text)
        self.assertIn('樣本怎麼算的', text)

    def test_an_empty_live_window_says_so(self):
        text = ai_ledger._valuation_row(self.sample())
        self.assertIn('live 窗還沒有部位，沒有可觸發的機會', text)

    def test_a_live_window_with_positions_is_counted(self):
        text = ai_ledger._valuation_row(
            self.sample(account={'live_positions': 2, 'live_position_days': 6,
                                  'live_without_close': 0}))
        self.assertIn('live 窗的 6 個「部位×交易日」也是 0 次', text)

    def test_a_fired_fallback_is_reported(self):
        text = ai_ledger._valuation_row(
            self.sample(account={'without_close': 3},
                        shadow={'without_close': 1}))
        self.assertIn('被用到 4 次', text)
        self.assertIn('live 帳戶 3 次、影子帳 1 次', text)

    def test_no_sample_says_so(self):
        self.assertIn('沒有量到估值後備的樣本', ai_ledger._valuation_row({}))


class SourceHasNoHardcodedSample(unittest.TestCase):
    """The regression guard: the count must not be written into the source."""

    def source(self):
        with io.open(os.path.join(REPO, 'src', 'ai_ledger.py'), encoding='utf-8') as fh:
            return fh.read()

    def test_the_page_does_not_hardcode_the_old_count(self):
        source = self.source()
        self.assertNotIn('3,220 個「部位×交易日」', source)
        self.assertNotIn('全樣本 <strong>3,220', source)

    def test_the_row_is_built_from_the_measurement(self):
        source = self.source()
        self.assertIn('_valuation_row(payload.get(\'valuation_sample\')', source)


if __name__ == '__main__':
    unittest.main()
