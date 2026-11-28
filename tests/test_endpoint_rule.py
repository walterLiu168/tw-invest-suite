"""The D042 endpoint rule: an endpoint older than 30 trading sessions is missing.

Walter, 2026-11-26 (D042 §3): the endpoint of a long-horizon return must be
the most recent close within 30 TRADING days before the cutoff.  A longer gap
means the stock was not trading, so the number is not an e60/e120/e240/e500
return at all -- it is "the return since it last traded".  Such a feature is
missing, not a number.

The rule itself needs no database: the caller decides which endpoints are
still fresh (the screen reads it from daily_data2_full), and the rule only
keeps the features whose endpoint is fresh.  These tests therefore pin the
rule, not the query.
"""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
import market_screen as ms


class EndpointRuleTests(unittest.TestCase):
    def test_a_fresh_endpoint_keeps_its_value(self):
        returns = {'2330': {'ret_60d': 0.1, 'ret_240d': 0.4}}
        endpoints = {'ret_60d': {'2330': '2026-08-27'},
                     'ret_240d': {'2330': '2026-03-31'}}
        self.assertEqual(ms.apply_endpoint_rule(returns, endpoints), returns)

    def test_a_stale_endpoint_makes_the_feature_missing(self):
        # no row inside the 30 sessions before the cutoff -> the endpoint is
        # older than the rule allows
        returns = {'2330': {'ret_60d': 0.1, 'ret_240d': 0.4}}
        endpoints = {'ret_60d': {'2330': '2026-08-27'},
                     'ret_240d': {}}
        kept = ms.apply_endpoint_rule(returns, endpoints)
        self.assertEqual(kept['2330'], {'ret_60d': 0.1})

    def test_the_rule_is_decided_per_horizon(self):
        # a ticker that stopped trading after the 60-day window still has a
        # valid 240-day endpoint
        returns = {'2330': {'ret_60d': 0.1, 'ret_240d': 0.4}}
        endpoints = {'ret_60d': {},
                     'ret_240d': {'2330': '2026-03-31'}}
        kept = ms.apply_endpoint_rule(returns, endpoints)
        self.assertEqual(kept['2330'], {'ret_240d': 0.4})

    def test_a_ticker_without_any_fresh_endpoint_keeps_no_feature(self):
        returns = {'2330': {'ret_60d': 0.1, 'ret_240d': 0.4}}
        kept = ms.apply_endpoint_rule(returns, {'ret_60d': {}, 'ret_240d': {}})
        self.assertEqual(kept['2330'], {})

    def test_a_ticker_without_any_value_is_not_invented(self):
        kept = ms.apply_endpoint_rule({'2330': {}},
                                      {'ret_60d': {'2330': '2026-08-27'}})
        self.assertEqual(kept['2330'], {})

    def test_a_horizon_the_rule_does_not_govern_keeps_its_value(self):
        # db_client also returns a 20-day return; the rule governs 60/120/240/500
        # only, so the 20-day value must survive untouched.
        returns = {'2330': {'ret_20d': 0.02, 'ret_60d': 0.1}}
        endpoints = {'ret_60d': {'2330': '2026-08-27'}}
        kept = ms.apply_endpoint_rule(returns, endpoints)
        self.assertEqual(kept['2330'], {'ret_20d': 0.02, 'ret_60d': 0.1})

    def test_a_governed_horizon_without_a_fresh_endpoint_drops_the_value(self):
        returns = {'2330': {'ret_60d': 0.1, 'ret_240d': 0.4}}
        endpoints = {'ret_60d': {'2330': '2026-08-27'}, 'ret_240d': {}}
        kept = ms.apply_endpoint_rule(returns, endpoints)
        self.assertEqual(kept['2330'], {'ret_60d': 0.1})

    def test_the_rule_keeps_the_value_it_was_given(self):
        returns = {'2330': {'ret_60d': -0.25}}
        kept = ms.apply_endpoint_rule(returns, {'ret_60d': {'2330': '2026-08-27'}})
        self.assertEqual(kept['2330']['ret_60d'], -0.25)


if __name__ == '__main__':
    unittest.main()
