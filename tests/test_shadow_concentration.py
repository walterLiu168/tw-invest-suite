"""Unit tests for the shadow track's realised-P&L concentration.

No database access: the concentration is measured from a synthetic trade
list.  The point is that the page cannot quote a closed-trade count and a
concentration it did not measure - both of them move with every published
session and with every price correction.

    python -m unittest tests.test_shadow_concentration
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


def trade(action, pnl=None):
    return {'action': action, 'pnl': pnl}


class ShadowConcentration(unittest.TestCase):
    def test_only_closed_trades_count(self):
        result = {'trades': [trade('buy'), trade('sell', 100.0),
                             trade('sell', -50.0), trade('sell', None)]}
        out = ai_ledger._shadow_concentration(result)
        self.assertEqual(out['trades'], 4)
        self.assertEqual(out['closed_trades'], 2)
        self.assertEqual(out['realised_total'], 50.0)

    def test_the_top_three_dominate(self):
        result = {'trades': [trade('sell', 100.0), trade('sell', 50.0),
                             trade('sell', 25.0), trade('sell', -75.0),
                             trade('sell', -10.0)]}
        out = ai_ledger._shadow_concentration(result)
        self.assertEqual(out['top3'], 175.0)
        self.assertEqual(out['realised_total'], 90.0)
        self.assertAlmostEqual(out['top3_share_pct'], 194.4, places=1)

    def test_a_track_without_a_closed_trade_has_no_share(self):
        out = ai_ledger._shadow_concentration({'trades': [trade('buy')]})
        self.assertEqual(out['closed_trades'], 0)
        self.assertEqual(out['top3_share_pct'], None)

    def test_the_source_names_no_numbers(self):
        with io.open(os.path.join(REPO, 'src', 'ai_ledger.py'), encoding='utf-8') as fh:
            source = fh.read()
        self.assertNotIn('21 筆已平倉交易、前 3 筆貢獻 293% 的實現損益', source)


if __name__ == '__main__':
    unittest.main()
