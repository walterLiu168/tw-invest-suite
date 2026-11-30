# -*- coding: utf-8 -*-
"""Machine verdict codes for the AI ledger's real-money gate.

Shape (agreed with the release session):

  verdict layer (this module)  each criterion computes its own state and the
                               numbers that decided it; a criterion that cannot
                               be evaluated is NOT_EVALUABLE, never PASS
  text layer                   the page interpolates the sentences and the
                               numbers from these codes - no number is typed
                               by hand, no judgement sentence is hard-coded
  assertion layer              the render asserts that the codes are self
                               consistent (see `integrity`), not that a typed
                               sentence equals a computed one - so a forgotten
                               wording change can never block a release

Read-only.  Importing this module has no side effects.  `evaluate()` takes the
two payloads as arguments so it can be called from a render, a test, or a
one-off script; `evaluate_files()` loads the published artefacts from disk.

Exit states of `evaluate()`:
    'PASS'        every criterion passed -> a real-money verdict is justified
    'FAIL'        at least one criterion failed -> do not trade with real money
    'UNVERIFIED'  the inputs cannot be trusted (the price data is not certified
                  or the artefact disagrees with itself) -> no verdict at all
"""
from __future__ import annotations

import hashlib
import json
import os

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
LEDGER_PATH = os.path.join(REPO, 'public', 'data', 'ai-ledger.json')
ARTIFACT_PATH = os.path.join(REPO, 'scripts', 'ai_ledger_extra_stats.json')

LIVE_SESSIONS_REQUIRED = 20
LIVE_MIN_CLOSED_TRADES = 10
DEFAULT_MDD_LIMIT = 0.25
TRADING_DAYS_PER_YEAR = 252
EPS = 1e-12

PASS = 'PASS'
FAIL = 'FAIL'
NOT_EVALUABLE = 'NOT_EVALUABLE'
UNVERIFIED = 'UNVERIFIED'

# every criterion: code -> (name, requirement, decided_by)
CRITERIA = {
    'P0': ('the price data is certified and the artefact agrees with itself',
           'the price gate says PASS and every integrity check passes',
           'price_sanity_verdict + artefact integrity'),
    'G1': ('the forward live sample is long enough',
           '>= %d sessions' % LIVE_SESSIONS_REQUIRED,
           'live_metrics.sessions'),
    'G1b': ('the forward live sample actually traded',
            '>= %d closed trades in the live segment' % LIVE_MIN_CLOSED_TRADES,
            'live_metrics.closed_trades (needs the payload to carry it)'),
    'G2': ('the trimmed exposure-paired excess is positive',
           '> 0',
           'live_rule_tail_test.trimmed_mean_twii (20d, TAIEX)'),
    'G3': ('the evaluation sample drawdown stays inside the limit',
           '>= the real-money MDD bar',
           'live_metrics.max_drawdown'),
    'G4': ('the rule-level portfolio drawdown stays inside the limit',
           '>= the real-money MDD bar',
           'portfolio_gate.mdd'),
    'G5': ('friction does not exceed half the trimmed gross edge',
           'friction <= half of the gross edge, and the gross edge > 0',
           'cost_max_annual vs gross_edge_annual/2'),
    'G6': ('the account track drawdown (the full history) stays inside the limit',
           '>= the real-money MDD bar',
           'metrics.max_drawdown'),
}


def _close(a, b, tol=1e-9):
    if a is None or b is None:
        return False
    if isinstance(a, str) or isinstance(b, str):
        return str(a) == str(b)
    return abs(float(a) - float(b)) <= tol


def integrity_checks(vf, lr, tt, art):
    """The artefact must agree with itself before any of it can be a gate."""
    checks = []

    def add(name, a, b, tol=1e-9):
        checks.append({'check': name, 'ok': _close(a, b, tol),
                       'summary': a, 'detail': b})

    add('tail_trimmed_mean == live_rule_tail_test.trimmed_mean_twii',
        vf.get('tail_trimmed_mean'), lr.get('trimmed_mean_twii'))
    add('tail_t == live_rule_tail_test.t', vf.get('tail_t'), lr.get('t'))
    add('tail_median == live_rule_tail_test.median', vf.get('tail_median'), lr.get('median'))
    add('tail_mean == live_rule_tail_test.mean', vf.get('tail_mean'), lr.get('mean'))
    add('tail_winsorised_mean == live_rule_tail_test.winsorised_mean',
        vf.get('tail_winsorised_mean'), lr.get('winsorised_mean'))
    add('tail_top1_share == live_rule_tail_test.top1_share',
        vf.get('tail_top1_share'), lr.get('top1_share'))
    add('tail_events == live_rule_tail_test.events', vf.get('tail_events'), lr.get('events'))
    if vf.get('tail_horizon') and lr.get('horizon'):
        expect = lr['trimmed_mean_twii'] * (TRADING_DAYS_PER_YEAR / float(lr['horizon']))
        add('gross_edge_annual == trimmed_mean * (252/horizon)',
            vf.get('gross_edge_annual'), expect, 1e-6)
    add('live_rule_tail_test == tail_test.S1_20_twii.trim5',
        lr.get('trimmed_mean_twii'), (tt.get('S1_20_twii') or {}).get('trim5'))
    add('price_sanity_verdict == second_edition.verdict',
        art.get('price_sanity_verdict'),
        (art.get('price_sanity_second_edition') or {}).get('verdict'))
    rows_compared = ((art.get('price_sanity_second_edition') or {})
                     .get('checks', {}).get('C3_lineage_agreement', {}).get('rows_compared'))
    checks.append({'check': 'the price gate compared rows against a second source',
                   'ok': bool(rows_compared and rows_compared > 0),
                   'summary': 'rows_compared', 'detail': rows_compared})
    return checks


def evaluate(ledger, artifact):
    """Return the verdict codes, the integrity checks and the overall state."""
    vf = artifact.get('verdict_facts') or {}
    lr = artifact.get('live_rule_tail_test') or {}
    pg = artifact.get('portfolio_gate') or {}
    tt = artifact.get('tail_test') or {}
    live = ledger.get('live_metrics') or {}
    metrics = ledger.get('metrics') or {}

    checks = integrity_checks(vf, lr, tt, artifact)
    integrity_ok = all(c['ok'] for c in checks)

    mdd_limit = vf.get('risk_limit') or DEFAULT_MDD_LIMIT
    verdicts = {}

    def put(code, state, value, note=''):
        name, requirement, decided_by = CRITERIA[code]
        verdicts[code] = {'code': code, 'name': name, 'state': state,
                           'requirement': requirement, 'decided_by': decided_by,
                           'value': value, 'note': note}

    # P0 - the price data must be certified, and the gate must not have passed
    #      vacuously (zero rows compared = no second source = nothing checked)
    p0_ok = (artifact.get('price_sanity_verdict') == 'PASS' and integrity_ok)
    put('P0', PASS if p0_ok else FAIL,
        'price_sanity_verdict=%s, integrity %d/%d'
        % (artifact.get('price_sanity_verdict'),
           sum(1 for c in checks if c['ok']), len(checks)),
        '' if integrity_ok else 'the artefact disagrees with itself')

    live_sessions = live.get('sessions')
    sample_long_enough = (live_sessions or 0) >= LIVE_SESSIONS_REQUIRED
    put('G1', PASS if sample_long_enough else FAIL, live_sessions,
        'the live segment started %s' % ledger.get('live_start'))

    # G1b - a long run of sessions in which the account never traded is not
    # evidence of anything, so the gate also needs the forward segment to have
    # closed trades.  If the published payload does not carry that count, the
    # criterion is NOT_EVALUABLE: we cannot tell "did not trade" from
    # "not reported".
    closed = None
    for key in ('closed_trades', 'trades', 'sells'):
        v = live.get(key)
        if isinstance(v, int):
            closed = v
            break
    if closed is None:
        put('G1b', NOT_EVALUABLE, None,
            'the published payload does not carry the live segment\'s trade count, so '
            '"did not trade" and "not reported" cannot be told apart')
    else:
        put('G1b', PASS if closed >= LIVE_MIN_CLOSED_TRADES else FAIL, closed,
            'the live segment has %d closed trades' % closed)

    trimmed = lr.get('trimmed_mean_twii')
    put('G2', PASS if (trimmed or 0) > EPS else FAIL, trimmed,
        'the untrimmed mean is %s and the median %s - a positive mean that is a tail'
        % (lr.get('mean'), lr.get('median')))

    # G3 can only be evaluated once the sample is long enough: a 4-session
    # drawdown is not evidence, and reading it as PASS is the same "vacuous
    # PASS" mistake the price gate was criticised for.
    live_mdd = live.get('max_drawdown')
    if sample_long_enough:
        state = PASS if (live_mdd is not None and abs(live_mdd) <= mdd_limit + EPS) else FAIL
        note = ''
    else:
        state = NOT_EVALUABLE
        note = ('the forward sample is only %s sessions - its drawdown is not '
                'evidence yet' % live_sessions)
    put('G3', state, live_mdd, note)

    rule_mdd = pg.get('mdd')
    put('G4', PASS if (rule_mdd is not None and abs(rule_mdd) <= mdd_limit + EPS) else FAIL,
        rule_mdd, 'the best of the %s measured combinations is %s'
        % (vf.get('risk_combinations'), vf.get('risk_mdd_best')))

    gross = vf.get('gross_edge_annual')
    cost = vf.get('cost_max_annual')
    put('G5', PASS if ((gross or 0) > EPS and cost is not None and cost <= gross / 2.0) else FAIL,
        'cost_max=%s, gross_edge_annual=%s' % (cost, gross),
        'the worst measured friction is %s per year at %s round trips per year'
        % (vf.get('cost_max_annual'), vf.get('round_trips_per_year')))

    back_mdd = metrics.get('max_drawdown')
    put('G6', PASS if (back_mdd is not None and abs(back_mdd) <= mdd_limit + EPS) else FAIL,
        back_mdd, 'the real-money bar is %.2f%%' % (mdd_limit * 100))

    if verdicts['P0']['state'] != PASS:
        overall = UNVERIFIED
    elif any(v['state'] == FAIL for v in verdicts.values()):
        overall = FAIL
    elif any(v['state'] == NOT_EVALUABLE for v in verdicts.values()):
        overall = FAIL          # a criterion we cannot evaluate must not be
                                 # silently treated as satisfied
    else:
        overall = PASS

    return {
        'verdicts': verdicts,
        'integrity': checks,
        'overall': overall,
        'mdd_limit': mdd_limit,
        'numbers': {
            'live_sessions': live_sessions,
            'live_net_return': live.get('net_return'),
            'live_excess': live.get('excess'),
            'live_max_drawdown': live_mdd,
            'trimmed_excess_twii_20d': trimmed,
            'trimmed_excess_t': lr.get('t'),
            'trimmed_excess_median': lr.get('median'),
            'trimmed_excess_mean_untrimmed': lr.get('mean'),
            'top1_share': lr.get('top1_share'),
            'gross_edge_annual': gross,
            'screen_rule_trimmed_mean_annual': vf.get('screen_rule_trimmed_mean_annual'),
            'rule_portfolio_mdd': rule_mdd,
            'risk_mdd_best': vf.get('risk_mdd_best'),
            'risk_mdd_worst': vf.get('risk_mdd_worst'),
            'friction_min_annual': vf.get('cost_min_annual'),
            'friction_max_annual': cost,
            'savings_rate': ledger.get('savings_rate'),
            'price_sanity_verdict': artifact.get('price_sanity_verdict'),
            'artifact_generated_at': artifact.get('generated_at'),
            'ledger_nightly_id': ledger.get('nightly_id'),
            'ledger_date': ledger.get('date'),
        },
    }


def evaluate_files(ledger_path=LEDGER_PATH, artifact_path=ARTIFACT_PATH):
    with open(ledger_path, encoding='utf-8-sig') as fh:
        ledger = json.load(fh)
    with open(artifact_path, encoding='utf-8-sig') as fh:
        artifact = json.load(fh)
    return evaluate(ledger, artifact)


if __name__ == '__main__':
    import sys
    out = evaluate_files()
    print('overall: %s' % out['overall'])
    for code, v in out['verdicts'].items():
        print('  [%-13s] %s' % (v['state'], v['name']))
        print('                 %s | requires %s | value %s'
              % (v['decided_by'], v['requirement'], v['value']))
        if v['note']:
            print('                 note: %s' % v['note'])
    print('integrity: %d/%d'
          % (sum(1 for c in out['integrity'] if c['ok']), len(out['integrity'])))
    for c in out['integrity']:
        if not c['ok']:
            print('   FAILED: %s (summary=%s detail=%s)'
                  % (c['check'], c['summary'], c['detail']))
    sys.exit(0 if out['overall'] == 'PASS' else (3 if out['overall'] == UNVERIFIED else 2))
