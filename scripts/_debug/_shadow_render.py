# -*- coding: utf-8 -*-
"""Render the AI ledger page from a SHADOW copy of the repo, into a temp dir.

Two things this has to be:
  - it must not write anything into public/ (D049: public/ is the canonical
    output of the nightly's certify + publish, a local render may never touch
    it)
  - it must be able to render a PATCHED src/ai_ledger.py without the patch
    being applied to the repo first - that is what makes the 12-02 21:10
    window safe: the new code is exercised in a shadow repo, and only a
    render that comes out right is allowed near the real files.

The shadow repo is a directory with the modules the page needs:

    tmp/src/ai_ledger.py            (the copy under test)
    tmp/scripts/pipeline_state.py    (its paths stay absolute -> the real repo)
    tmp/scripts/ai_verdict_codes.py
    tmp/scripts/db_client.py
    tmp/scripts/market_calendar.py
    tmp/scripts/ai_ledger_extra_stats.json

    python -X utf8 _shadow_render.py            # render the repo's own file
    python -X utf8 _shadow_render.py --patched  # render the 12-02 patched file
"""
from __future__ import annotations

import argparse
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(r'C:\Users\icemo\Projects\tw-invest-suite')
WS = Path(os.path.dirname(os.path.abspath(__file__)))
NEEDED = ('pipeline_state.py', 'ai_verdict_codes.py', 'db_client.py',
          'market_calendar.py', 'cache_manager.py', 'ai_ledger_extra_stats.json')
NEEDED_SRC = ('report_inputs.py',)


def build_shadow(patched: bool) -> Path:
    root = Path(tempfile.mkdtemp(prefix='ai_ledger_shadow_'))
    (root / 'src').mkdir(parents=True, exist_ok=True)
    (root / 'scripts').mkdir(parents=True, exist_ok=True)
    for name in NEEDED:
        shutil.copyfile(REPO / 'scripts' / name, root / 'scripts' / name)
    for name in NEEDED_SRC:
        shutil.copyfile(REPO / 'src' / name, root / 'src' / name)
    source = REPO / 'src' / 'ai_ledger.py'
    if patched:
        # the patched file is produced by the patch script, into a temp copy
        target = WS / '_shadow_ai_ledger_patched.py'
        proc = subprocess.run([sys.executable, '-X', 'utf8',
                               str(WS / '_apply_1202_window.py'),
                               '--emit-patched', str(target)],
                              capture_output=True, text=True)
        if proc.returncode != 0 or not target.is_file():
            raise SystemExit('the patched page could not be produced:\n%s\n%s'
                             % (proc.stdout[-1500:], proc.stderr[-1500:]))
        source = target
    shutil.copyfile(source, root / 'src' / 'ai_ledger.py')
    return root


def render(root: Path):
    sys.path.insert(0, str(root / 'scripts'))
    sys.path.insert(0, str(root / 'src'))
    spec = importlib.util.spec_from_file_location(
        'ai_ledger_shadow', str(root / 'src' / 'ai_ledger.py'))
    module = importlib.util.module_from_spec(spec)
    sys.modules['ai_ledger_shadow'] = module
    spec.loader.exec_module(module)
    from report_inputs import report_date  # noqa: E402  (the repo's own helper)
    date = report_date()
    out = Path(tempfile.mkdtemp(prefix='ai_ledger_render_'))
    started = time.time()
    payload = module.write(date, out)
    elapsed = time.time() - started
    html = (out / 'ai-ledger.html').read_text(encoding='utf-8')
    return date, payload, html, elapsed, out


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument('--patched', action='store_true',
                        help='render the 12-02 patched page, not the repo one')
    args = parser.parse_args()

    root = build_shadow(args.patched)
    print('shadow repo: %s' % root)
    date, payload, html, elapsed, out = render(root)
    print('rendered %s in %.1fs -> %s' % (date, elapsed, out))
    verdict = payload.get('final_verdict') or []
    print('final verdict lines: %d' % len(verdict))
    for line in verdict:
        print('  [%s] %s' % (line.get('cls'), line.get('text')))

    problems = []
    if len(verdict) != 17:
        problems.append('the final verdict has %d lines (expected 17)' % len(verdict))

    text = '\n'.join(str(l.get('text') or '') for l in verdict)
    if args.patched:
        # the eight markers the daily acceptance checks on the live page, as
        # RAW substrings of the rendered HTML (no tag stripping)
        MARKERS = ('樸素 t=', 'Newey-West', '非重疊子樣本', '日期叢聚', '凍結發佈母體',
                   '整個資料庫的除權息事件是 0 筆', '研究軌、樣本內挑出',
                   'live_metrics.closed_trades')
        print('\nthe eight markers, as raw substrings of the rendered HTML:')
        for marker in MARKERS:
            hit = marker in html
            print('  %-28s %s' % (marker, 'OK' if hit else 'MISSING'))
            if not hit:
                problems.append('the rendered page is missing the marker %r' % marker)
        for token in ('樸素 t=', 'Newey-West(lag 19)', '非重疊子樣本', '母體：'):
            if token not in text:
                problems.append('the patched verdict is missing %r' % token)
        if '研究軌、樣本內挑出，不是前瞻證據' not in text:
            problems.append('the shadow track line does not carry its caveat')
        if '影子軌（MR 規則）淨報酬' not in text:
            problems.append('the shadow track line is gone')
        m = payload.get('metrics') or {}
        start, end = m.get('start_date'), m.get('end_date')
        table = (payload.get('extra_stats') or {}).get('exdiv_event_table') or {}
        counts = table.get('date_counts') or {}
        inside = sum(int(n) for d, n in counts.items() if start <= str(d) <= end)
        print('the account window %s..%s carries %d ex-dividend events '
              '(the whole database)' % (start, end, inside))
        # row 19 has to carry the ACCOUNT's window, not the old hardcoded one
        numbered = list(re.finditer(r'<th class="rowhead">(\d+)</th>', html))
        row19 = ''
        for i, mm in enumerate(numbered):
            if mm.group(1) == '19':
                end_i = numbered[i + 1].start() if i + 1 < len(numbered) else len(html)
                row19 = html[mm.start():end_i]
                break
        if not row19:
            problems.append('row 19 is not on the rendered page')
        else:
            if '%s～%s' % (start, end) not in row19:
                problems.append('row 19 does not carry the account window %s..%s'
                                % (start, end))
            if '2026-08-12～2026-11-30' in row19:
                problems.append('row 19 still carries the hardcoded window')
            if '除權息對照表未載入' in row19:
                problems.append('row 19 says the ex-dividend table is not loaded')
            if '整個資料庫的除權息事件是' not in re.sub(r'<[^>]+>', '', row19):
                problems.append('row 19 does not carry the database-wide count')
            print('row 19 window text: %s'
                  % (re.search(r'帳戶可交易窗口（[^）]*）', row19).group(0)
                     if re.search(r'帳戶可交易窗口（[^）]*）', row19) else '(not found)'))
        if '除權息對照表未載入' in html:
            problems.append('the ex-dividend table did not reach the page')
    else:
        if '樸素 t=' in text:
            problems.append('the unpatched page already prints 樸素 t=')

    print('\nPROBLEMS: %s' % (problems if problems else 'none'))
    return 1 if problems else 0


if __name__ == '__main__':
    sys.exit(main())
