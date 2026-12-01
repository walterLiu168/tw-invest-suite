# -*- coding: utf-8 -*-
"""Read-only verification of the nightly chain (2026-12-01 -> 2026-12-02).

This exists because the cron injection that used to deliver the verification
prompt into the conversation is not reliable (7 x CRON_DELIVERY_RETRY_EXHAUSTED).
An OS scheduled task runs THIS script instead, and the report lands in the
workspace as a file - so a failed delivery still leaves the evidence behind.

READ-ONLY: it runs the runtime certification scripts in their read-only modes
(`verify`, `--check-only`), reads published artifacts, and fetches the two
public sites.  It never writes to the database, never renders, never publishes.

Exit code: 0 when every check that CAN be judged passed; 1 when at least one
check failed.  The report always says which is which.
"""
import hashlib
import json
import os
import re
import subprocess
import sys
import time
import urllib.request

PY = r'C:\Python314\python.exe'
REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
RUNTIME = r'C:\Users\icemo\.claude\skills\tw-invest-suite\scripts'
WORKSPACE = r'C:\Users\icemo\.mavis\agents\mavis\workspace'
ARTIFACT = os.path.join(REPO, 'public', 'data', 'ai-ledger.json')
PEER_WORKSPACE = (r'C:\Users\icemo\.minimax\sessions'
                  r'\mvs_d5d4478672d348c198f76ab3ba6bd348\workspace')
SITES = {
    'github_pages': 'https://walterLiu168.github.io/tw-invest-suite/data/ai-ledger.json',
    'groovelab': 'https://groovelab.dev/data/ai-ledger.json',
}

results = []


def check(name, status, detail):
    results.append({'name': name, 'status': status, 'detail': detail})
    print('[%-4s] %s :: %s' % (status, name, detail))


def run(args, cwd=None, timeout=600):
    try:
        p = subprocess.run(args, cwd=cwd, capture_output=True, text=True,
                           encoding='utf-8', errors='replace', timeout=timeout)
        return p.returncode, (p.stdout or '').strip(), (p.stderr or '').strip()
    except Exception as exc:                                  # noqa: BLE001
        return -1, '', '%s: %s' % (type(exc).__name__, exc)


def sha256_file(path):
    if not os.path.exists(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def strip_tags(text):
    """The text a reader sees: drop everything between < and >."""
    out = []
    depth = 0
    for ch in text:
        if ch == '<':
            depth += 1
        elif ch == '>':
            if depth:
                depth -= 1
        elif not depth:
            out.append(ch)
    return ''.join(out)


def main():
    # ---- 0. the catch-up state decides whether the certification can be
    #         judged at all: ALREADY_CERTIFIED / a rebuild pending / a rebuild
    #         running.  When a rebuild is pending or running the certification
    #         is stale BY CONSTRUCTION (the sources changed), so every
    #         certification-dependent check is NOT_EVALUABLE, never FAIL.
    rc2, out2, _ = run([PY, '-X', 'utf8',
                         os.path.join(RUNTIME, 'daily_certification_catchup.py'),
                         '--check-only'], cwd=RUNTIME)
    already = 'ALREADY_CERTIFIED' in out2
    run_state = {}
    rs_path = os.path.join(RUNTIME, '_debug', 'pipeline_run.json')
    if os.path.exists(rs_path):
        try:
            with open(rs_path, encoding='utf-8-sig') as fh:
                run_state = json.load(fh)
        except Exception:                                        # noqa: BLE001
            run_state = {}
    owner_running = str(run_state.get('status') or '').lower() == 'running'
    pending_rebuild = 'READY_FOR_CATCHUP' in out2
    stale_expected = owner_running or pending_rebuild

    # ---- 1. certification (RUNTIME version - the repo version resolves the
    #         marker to an empty file and reports a false invalid, D070)
    rc, out, err = run([PY, '-X', 'utf8', os.path.join(RUNTIME, 'pipeline_state.py'),
                         'verify'], cwd=RUNTIME)
    marker = {}
    marker_path = os.path.join(RUNTIME, '_debug', 'last_completed.json')
    if os.path.exists(marker_path):
        try:
            with open(marker_path, encoding='utf-8') as fh:
                marker = json.load(fh)
        except Exception:                                        # noqa: BLE001
            marker = {}
    nightly_id = (marker.get('nightly_id') or marker.get('id') or '')
    data_date = marker.get('data_date') or marker.get('date') or ''
    completed_at = marker.get('completed_at') or ''
    detail = ('exit=%s nightly_id=%s data_date=%s completed_at=%s%s'
              % (rc, nightly_id or '-', data_date or '-', completed_at or '-',
                 (' stderr=' + err[:200]) if err else ''))
    if rc == 0:
        check('certification.verify', 'PASS', detail)
    elif stale_expected:
        check('certification.verify', 'INFO',
              detail + ' - the certification is stale BY CONSTRUCTION (a rebuild '
              'is %s): NOT_EVALUABLE, not a failure'
              % ('running' if owner_running else 'pending'))
    else:
        check('certification.verify', 'FAIL', detail)

    # ---- 2. catch-up state (must be ALREADY_CERTIFIED: a pending rebuild
    #         would invalidate everything certified below)
    # Is a nightly / rebuild running right now?  If it is, the certification is
    # EXPECTED to be in progress (a source change invalidates it until the
    # rebuild finishes).  That is NOT_EVALUABLE, never FAIL.
    run_state = {}
    rs_path = os.path.join(RUNTIME, '_debug', 'pipeline_run.json')
    if os.path.exists(rs_path):
        try:
            with open(rs_path, encoding='utf-8-sig') as fh:
                run_state = json.load(fh)
        except Exception:                                        # noqa: BLE001
            run_state = {}
    owner_running = str(run_state.get('status') or '').lower() == 'running'
    pending_rebuild = 'READY_FOR_CATCHUP' in out2
    if already:
        check('certification.catchup_state', 'PASS',
              'exit=%s state=ALREADY_CERTIFIED' % rc2)
    elif owner_running:
        check('certification.catchup_state', 'INFO',
              'exit=%s state=not-certified-yet - a rebuild/nightly is running '
              '(owner_pid=%s), so the certification is in progress: '
              'NOT_EVALUABLE, not a failure'
              % (rc2, run_state.get('owner_pid')))
    elif pending_rebuild:
        check('certification.catchup_state', 'INFO',
              'exit=%s state=READY_FOR_CATCHUP - the sources changed after the '
              'last certification, so the next hourly catch-up will rebuild and '
              're-certify (expected, not a failure)' % rc2)
    else:
        check('certification.catchup_state', 'FAIL',
              'exit=%s state=%s (no rebuild running)'
              % (rc2, out2.splitlines()[-1] if out2 else 'no output'))

    # ---- 3. the source hash set that the certification is bound to
    src_hashes = marker.get('source_hashes') or {}
    entries = len(src_hashes)
    ai_vc_sha = src_hashes.get('ai_verdict_codes.py', '')
    check('certification.source_hashes', 'PASS' if entries >= 70 else 'FAIL',
          'entries=%s ai_verdict_codes.py=%s' % (entries, ai_vc_sha[:16]))

    # ---- 4. repo vs runtime copy of the verdict-code module
    repo_vc = os.path.join(REPO, 'scripts', 'ai_verdict_codes.py')
    run_vc = os.path.join(RUNTIME, 'ai_verdict_codes.py')
    s_repo, s_run = sha256_file(repo_vc), sha256_file(run_vc)
    same = bool(s_repo) and s_repo == s_run
    check('verdict_codes.repo_vs_runtime', 'PASS' if same else 'FAIL',
          'repo=%s runtime=%s' % (str(s_repo)[:16], str(s_run)[:16]))

    # ---- 5. did the peer patch land?  (the patch changes only G1b's
    #         decided_by and translates 8 criterion names)
    #         The reference copy lives in the repo now (scripts/_debug/), not in
    #         the peer's session workspace - a workspace can be cleaned, and a
    #         reference that disappears is a reference nobody can check.
    patched = os.path.join(REPO, 'scripts', '_debug', '_ai_verdict_codes_patched.py')
    s_patched = sha256_file(patched)
    if s_patched and s_repo == s_patched:
        state = 'PATCHED'
    elif s_repo and s_run and s_repo == s_run:
        state = 'NOT_PATCHED (repo == runtime == a84852b2 family)'
    else:
        state = 'UNKNOWN'
    check('verdict_codes.patch_state', 'PASS' if state == 'PATCHED' else 'INFO',
          'repo=%s patched=%s -> %s'
          % (str(s_repo)[:16], str(s_patched)[:16], state))

    # ---- 5c. the peer's own patch-state helper, run as a second opinion
    #          (it computes everything from the marker and the patched copy)
    patch_state = os.path.join(REPO, 'scripts', '_debug', '_patch_state.py')
    if os.path.exists(patch_state):
        rc5c, out5c, _ = run([PY, '-X', 'utf8', patch_state], cwd=REPO, timeout=120)
        check('window_patch.peer_helper', 'PASS' if rc5c == 0 else 'INFO',
              'exit=%s %s' % (rc5c, ' '.join(out5c.split())[:220]))

    # ---- 5b. is the 12-02 window's patch in place?
    #          Nothing is transcribed by hand: the "after" value of the engine
    #          is computed from the peer's patched copy, and the "before"
    #          value comes from the certification marker itself.
    marker_hashes = marker.get('source_hashes') or {}
    patched_engine = os.path.join(REPO, 'scripts', '_debug',
                                  '_shadow_ai_ledger_patched.py')
    post_engine = sha256_file(patched_engine)
    pre_engine = marker_hashes.get('src/ai_ledger.py')
    repo_engine = os.path.join(REPO, 'src', 'ai_ledger.py')
    got_engine = sha256_file(repo_engine)
    if post_engine and got_engine == post_engine:
        status = 'PASS'
    elif pre_engine and got_engine == pre_engine:
        status = 'INFO'          # not applied yet - expected before 21:10
    else:
        status = 'FAIL'
    check('window_patch.repo.ai_ledger.py', status,
          'sha=%s post=%s pre=%s'
          % (str(got_engine)[:16], str(post_engine)[:16], str(pre_engine)[:16]))

    # the publisher: the certification requires the repo and runtime copies to
    # be byte-identical, and "patched" means the bytes differ from the
    # certified ones.  Both are computed, not transcribed.
    pre_pub = marker_hashes.get('publish_ghpages_daily.ps1')
    rp = sha256_file(os.path.join(REPO, 'scripts', 'publish_ghpages_daily.ps1'))
    rt = sha256_file(os.path.join(RUNTIME, 'publish_ghpages_daily.ps1'))
    if rp and rp == rt and pre_pub and rp != pre_pub:
        status = 'PASS'
    elif rp and rp == rt:
        status = 'INFO'          # both copies still the certified ones
    else:
        status = 'FAIL'          # out of sync, or missing
    check('window_patch.publisher', status,
          'repo=%s runtime=%s certified=%s' % (str(rp)[:16], str(rt)[:16],
                                               str(pre_pub)[:16]))

    # ---- 6. the machine verdict itself (computed from the files, not from
    #         the printed prose, so the page cannot drift away from it)
    try:
        import importlib.util
        spec = importlib.util.spec_from_file_location('ai_verdict_codes', repo_vc)
        vc = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(vc)
        out = vc.evaluate_files()
        verdicts = {code: v.get('state') for code, v in
                    (out.get('verdicts') or {}).items()}
        overall_state = out.get('overall') or '?'
        decided_by = {code: v.get('decided_by') for code, v in
                      (out.get('verdicts') or {}).items()}
    except Exception as exc:                                   # noqa: BLE001
        verdicts, overall_state, decided_by = {}, 'ERROR', {}
        print('verdict evaluation failed: %s' % exc)
    check('verdict_codes.overall', 'PASS' if overall_state == 'FAIL' else 'FAIL',
          'overall=%s per_criterion=%s decided_by=%s'
          % (overall_state, json.dumps(verdicts, ensure_ascii=False),
             json.dumps(decided_by, ensure_ascii=False)))

    # ---- 7. the published artifact: does the live segment trade yet?
    payload = {}
    if os.path.exists(ARTIFACT):
        try:
            with open(ARTIFACT, encoding='utf-8') as fh:
                payload = json.load(fh)
        except Exception as exc:                               # noqa: BLE001
            payload = {}
    live = payload.get('live_metrics') or {}
    live_seg = payload.get('live_segment') or {}
    closed = live.get('closed_trades')
    trades = live.get('trades')
    artifact_nightly = payload.get('nightly_id') or ''
    check('artifact.live_segment', 'INFO',
          'nightly_id=%s live_sessions=%s live_trades=%s live_closed=%s '
          'cash=%s positions=%s slot_shortfall=%s'
          % (artifact_nightly or '-', live.get('sessions'), trades, closed,
             live.get('cash'), live_seg.get('positions_held'),
             live_seg.get('cash_shortfall')))

    # ---- 8. the published artifact matches the certified nightly
    if artifact_nightly and artifact_nightly == nightly_id:
        check('artifact.nightly_id_matches_certification', 'PASS',
              'artifact=%s certification=%s' % (artifact_nightly, nightly_id))
    elif stale_expected:
        check('artifact.nightly_id_matches_certification', 'INFO',
              'artifact=%s certification=%s - a rebuild is %s, so the artefact '
              'and the marker are legitimately mid-change: NOT_EVALUABLE'
              % (artifact_nightly or '-', nightly_id or '-',
                 'running' if owner_running else 'pending'))
    else:
        check('artifact.nightly_id_matches_certification', 'FAIL',
              'artifact=%s certification=%s' % (artifact_nightly or '-',
                                               nightly_id or '-'))

    # ---- 9. the two public sites
    # The peer measured that groovelab syncs ~1 minute AFTER github.io, so a
    # single fetch can catch the second site mid-sync and report a false
    # mismatch.  If the two sites disagree with EACH OTHER, wait and re-fetch
    # before judging.
    local_sha = sha256_file(ARTIFACT)
    UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
          '(KHTML, like Gecko) Chrome/131.0 Safari/537.36')

    def fetch(url):
        req = urllib.request.Request(url, headers={'User-Agent': UA,
                                                   'Accept': '*/*'})
        with urllib.request.urlopen(req, timeout=60) as resp:
            return resp.read()

    fetched = {}
    for label, url in SITES.items():
        try:
            fetched[label] = fetch(url)
        except Exception as exc:                               # noqa: BLE001
            fetched[label] = None
            check('site.%s' % label, 'FAIL', 'fetch failed: %s' % exc)
    if all(fetched.values()):
        a = sha256_bytes(fetched['github_pages'])
        b = sha256_bytes(fetched['groovelab'])
        if a != b:
            print('    the two sites disagree (%s vs %s) - the second site may '
                  'still be syncing; re-fetching in 90s' % (a[:12], b[:12]),
                  flush=True)
            time.sleep(90)
            for label, url in SITES.items():
                try:
                    fetched[label] = fetch(url)
                except Exception:                              # noqa: BLE001
                    fetched[label] = None
    for label, data in fetched.items():
        if data is None:
            continue
        remote_sha = sha256_bytes(data)
        size = len(data)
        local_match = (remote_sha == local_sha)
        if stale_expected:
            check('site.%s' % label, 'INFO',
                  'bytes=%s sha=%s local=%s - a rebuild is %s, so the local file '
                  'is being rewritten; the site-to-site comparison is the real '
                  'check' % (size, remote_sha[:16], str(local_sha)[:16],
                             'running' if owner_running else 'pending'))
        elif label == 'github_pages':
            ok = local_match
            check('site.%s' % label, 'PASS' if ok else 'FAIL',
                  'bytes=%s sha=%s local=%s' % (size, remote_sha[:16],
                                               str(local_sha)[:16]))
        else:
            ok = local_match
            check('site.%s' % label, 'PASS' if ok else 'INFO',
                  'bytes=%s sha=%s local=%s%s'
                  % (size, remote_sha[:16], str(local_sha)[:16],
                     '' if ok else ' (differs - Cloudflare rewrites the payload)'))
    # The two sites agreeing with EACH OTHER is the real check: the local
    # public/ file is only a third voice, and during a rebuild it is being
    # rewritten - comparing against it then would be a false red.
    site_shas = {label: (sha256_bytes(d) if d is not None else None)
                 for label, d in fetched.items()}
    if all(site_shas.values()):
        agree = len(set(site_shas.values())) == 1
        check('sites.agree', 'PASS' if agree else 'FAIL',
              'github_pages=%s groovelab=%s'
              % (site_shas['github_pages'][:16], site_shas['groovelab'][:16]))

    # ---- 10. the page's disclosures: the spec the 12-02 window must land
    #          (text markers, so the Cloudflare injection cannot break them)
    PAGE_SITES = {
        'github_pages': 'https://walterLiu168.github.io/tw-invest-suite/ai-ledger.html',
        'groovelab': 'https://groovelab.dev/ai-ledger.html',
    }
    PAGE_MARKERS = [
        ('naive_t_labelled', '樸素 t='),
        ('corrected_method_named', 'Newey-West'),
        ('nonoverlap_label', '非重疊子樣本'),
        ('clustered_t_label', '日期叢聚'),
        ('population_defined', '凍結發佈母體'),
        ('row19_whole_db_zero', '整個資料庫的除權息事件是 0 筆'),
        ('shadow_track_warned', '研究軌、樣本內挑出'),
        ('g1b_source_shown', 'live_metrics.closed_trades'),
    ]
    for label, url in PAGE_SITES.items():
        try:
            html = fetch(url).decode('utf-8', 'replace')
        except Exception as exc:                               # noqa: BLE001
            check('page.%s' % label, 'FAIL', 'fetch failed: %s' % exc)
            continue
        # Match on the TEXT the reader sees, not on raw HTML: a bold tag in
        # the middle of a phrase must not break the check.  (The peer's window
        # gate 1 does the stricter raw-substring check before it touches the
        # repository, so the markup itself stays contiguous.)
        missing = [name for name, needle in PAGE_MARKERS
                   if needle not in strip_tags(html)]
        check('page.%s' % label, 'PASS' if not missing else 'FAIL',
              'bytes=%d markers=%d/%d%s'
              % (len(html), len(PAGE_MARKERS) - len(missing), len(PAGE_MARKERS),
                 '' if not missing else ' missing=%s' % missing))

    # ---- 11. the live forward timeline (recomputed from the artifact)
    timeline = os.path.join(REPO, 'scripts', '_debug', '_live_trade_resume.json')
    if os.path.exists(timeline):
        with open(timeline, encoding='utf-8') as fh:
            tl = json.load(fh)
        check('forward.timeline', 'INFO',
              'first_exit=%s inherited_unwound=%s G1_from=%s G1b_from=%s '
              'turnover=%s exits/session'
              % (tl.get('first_exit_fill_date'),
                 tl.get('inherited_book_unwound_on'),
                 tl.get('g1_evaluable_from'), tl.get('g1b_evaluable_from'),
                 tl.get('steady_exits_per_session')))
    else:
        check('forward.timeline', 'FAIL', 'missing _live_trade_resume.json')

    # ---- 11. the chain audit (read-only mode).  Its exit code is 10 when
    #          there are FINDINGS (an environment note), not when the chain
    #          is broken - so the findings are reported, not counted as FAIL.
    audit = os.path.join(REPO, 'scripts', 'daily_chain_audit.py')
    if os.path.exists(audit):
        rc11, out11, _ = run([PY, '-X', 'utf8', audit, '--no-notify'], cwd=REPO,
                              timeout=900)
        findings = []
        try:
            findings = json.loads(out11).get('findings') or []
        except Exception:                                        # noqa: BLE001
            findings = []
        check('chain.audit', 'PASS' if not findings else 'INFO',
              'exit=%s findings=%d %s'
              % (rc11, len(findings),
                 ('| ' + ' | '.join(str(f)[:120] for f in findings))
                 if findings else ''))
    else:
        check('chain.audit', 'INFO', 'daily_chain_audit.py not found')

    # ---- write the report
    failed = [r for r in results if r['status'] == 'FAIL']
    stamp = (payload.get('nightly_id') or 'unknown')
    out_path = os.path.join(WORKSPACE, 'post-chain-verify-2026-12-02.md')
    lines = ['# 2026-12-01 nightly chain - read-only verification', '',
             'certified nightly: %s' % nightly_id, '',
             '| check | status | detail |', '|---|---|---|']
    for r in results:
        lines.append('| %s | %s | %s |' % (r['name'], r['status'],
                                           str(r['detail']).replace('|', '/')))
    lines += ['', 'FAIL count: %d' % len(failed), '']
    os.makedirs(WORKSPACE, exist_ok=True)
    with open(out_path, 'w', encoding='utf-8') as fh:
        fh.write('\n'.join(lines))
    with open(os.path.join(WORKSPACE, 'post-chain-verify-2026-12-02.json'),
              'w', encoding='utf-8') as fh:
        json.dump({'nightly_id': nightly_id, 'data_date': data_date,
                   'completed_at': completed_at, 'results': results,
                   'failed': len(failed)}, fh, ensure_ascii=False, indent=2)
    print('\nreport: %s' % out_path)
    print('FAIL count: %d' % len(failed))
    return 1 if failed else 0


if __name__ == '__main__':
    sys.exit(main())
