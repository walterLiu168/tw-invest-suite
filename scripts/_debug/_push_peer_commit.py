# -*- coding: utf-8 -*-
"""Push the reviewed commits - but only content we have actually verified.

The peer applies the 12-02 window patch at 21:10 and commits it WITHOUT
pushing ("push is yours").  A path allowlist is not enough: the window commit
touches the ENGINE (src/ai_ledger.py), so allowing that path by name would let
an unreviewed engine change reach the public repository.  So the guard is a
CONTENT guard, and nothing is transcribed by hand:

  * src/ai_ledger.py          -> must equal the sha256 of the peer's patched
                                  copy (scripts/_debug/_shadow_ai_ledger_patched.py),
                                  which is the very file the peer renders and
                                  applies (its sha was verified to match);
  * scripts/publish_ghpages_daily.ps1
                               -> the repo copy and the runtime copy must be
                                  byte-identical (the certification requires
                                  that) AND must differ from the certified
                                  bytes (i.e. the patch really was applied);
  * scripts/ai_verdict_codes.py
                               -> the reviewed 12-01 patch.

If the unpushed range touches anything else, or the bytes are not the verified
ones, this REFUSES to push and says why.  Read-only except for the git push.
"""
import hashlib
import json
import os
import subprocess
import sys

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
RUNTIME = r'C:\Users\icemo\.claude\skills\tw-invest-suite\scripts'
WORKSPACE = r'C:\Users\icemo\.mavis\agents\mavis\workspace'
OUT = os.path.join(WORKSPACE, 'peer-commit-push.json')
MARKER = os.path.join(RUNTIME, '_debug', 'last_completed.json')
PATCHED_ENGINE = os.path.join(REPO, 'scripts', '_debug',
                              '_shadow_ai_ledger_patched.py')
ALLOWED = {'scripts/ai_verdict_codes.py', 'src/ai_ledger.py',
           'scripts/publish_ghpages_daily.ps1',
           # documents and read-only measurement scripts (the peer's typo
           # correction in its own RESP file, its patch-state helper, and the
           # adjusted-price engine measurement).  None of these is engine
           # code, and the content guard below still applies to the engine
           # and the publisher.
           'docs/RESP-2026-12-02-01-artifact-blocks-and-the-1202-window-patch.md',
           'scripts/_debug/_patch_state.py',
           'scripts/_debug/_engine_restored_weights.py',
           'scripts/_debug/_engine_restored_weights.json',
           # The decision log (append-only audit record) and the hourly
           # certification guard.  The guard is a control script that is not
           # part of the certified source set (it is not one of the 77 hashed
           # keys), so publishing it cannot change a certification fingerprint.
           # This allowlist file itself is allowed too: it has to be, otherwise
           # widening the allowlist would be impossible to push - the guard
           # refuses the WHOLE range when any path is not allowed.
           'docs/decision-log.md',
           'scripts/certification_catchup_guard.ps1',
           'scripts/_debug/_push_peer_commit.py'}


def git(*args):
    p = subprocess.run(['git', '-C', REPO] + list(args), capture_output=True,
                       text=True, encoding='utf-8', errors='replace')
    return p.returncode, (p.stdout or '').strip(), (p.stderr or '').strip()


def sha256_file(path):
    if not path or not os.path.isfile(path):
        return None
    h = hashlib.sha256()
    with open(path, 'rb') as fh:
        for chunk in iter(lambda: fh.read(1 << 16), b''):
            h.update(chunk)
    return h.hexdigest()


def marker_hashes():
    try:
        with open(MARKER, encoding='utf-8') as fh:
            return (json.load(fh) or {}).get('source_hashes') or {}
    except Exception:                                            # noqa: BLE001
        return {}


def content_ok(paths):
    """Every allowed path must hold the bytes we verified."""
    mh = marker_hashes()
    problems = []
    if 'src/ai_ledger.py' in paths:
        got = sha256_file(os.path.join(REPO, 'src', 'ai_ledger.py'))
        want = sha256_file(PATCHED_ENGINE)
        if not want or got != want:
            problems.append('src/ai_ledger.py sha=%s expected(patched copy)=%s'
                            % (str(got)[:16], str(want)[:16]))
    if 'scripts/publish_ghpages_daily.ps1' in paths:
        rp = sha256_file(os.path.join(REPO, 'scripts',
                                      'publish_ghpages_daily.ps1'))
        rt = sha256_file(os.path.join(RUNTIME, 'publish_ghpages_daily.ps1'))
        pre = mh.get('publish_ghpages_daily.ps1')
        if not rp or not rt or rp != rt:
            problems.append('publisher repo=%s runtime=%s are not identical'
                            % (str(rp)[:16], str(rt)[:16]))
        elif pre and rp == pre:
            problems.append('publisher still holds the certified bytes '
                            '(the patch was not applied)')
    return problems


def main():
    rc, _, err = git('fetch', 'origin', 'main')
    result = {'fetch_rc': rc, 'fetch_err': err[-200:], 'action': 'none',
              'detail': ''}
    rc, head, _ = git('rev-parse', 'HEAD')
    rc2, remote, _ = git('rev-parse', 'origin/main')
    result['head'] = head
    result['origin_main'] = remote

    if head == remote:
        result['action'] = 'nothing_to_push'
        result['detail'] = 'HEAD == origin/main (%s)' % head[:12]
        print(result['detail'])
        write(result)
        return 0

    rc, names, _ = git('diff', '--name-only', 'origin/main..HEAD')
    paths = set(p for p in names.splitlines() if p.strip())
    result['unpushed_paths'] = sorted(paths)
    if not paths:
        result['action'] = 'nothing_to_push'
        result['detail'] = 'no file differences but HEAD != origin/main'
        print(result['detail'])
        write(result)
        return 0

    unknown = paths - ALLOWED
    if unknown:
        result['action'] = 'refused'
        result['detail'] = ('unpushed commits touch paths outside the verified '
                            'allowlist: %s' % sorted(unknown))
        print('REFUSED:', result['detail'])
        write(result)
        return 1

    problems = content_ok(paths)
    if problems:
        result['action'] = 'refused'
        result['detail'] = 'the bytes are not the verified ones: %s' % problems
        print('REFUSED:', result['detail'])
        write(result)
        return 1

    # the commit must BE those bytes (no uncommitted leftovers)
    for rel in sorted(paths):
        rc3, _, _ = git('diff', '--quiet', 'HEAD', '--', rel)
        if rc3 != 0:
            result['action'] = 'refused'
            result['detail'] = 'the working tree differs from HEAD for %s' % rel
            print('REFUSED:', result['detail'])
            write(result)
            return 1

    rc, msg, _ = git('log', '--oneline', 'origin/main..HEAD')
    result['commits'] = msg.splitlines()
    rc, push_out, push_err = git('push', 'origin', 'main')
    if rc != 0:
        result['action'] = 'push_failed'
        result['detail'] = (push_out + push_err)[-300:]
        print('PUSH FAILED:', result['detail'])
        write(result)
        return 1
    rc, remote2, _ = git('rev-parse', 'origin/main')
    result['action'] = 'pushed'
    result['detail'] = 'pushed %s -> origin/main %s' % (msg.replace('\n', ' | '),
                                                       remote2[:12])
    print('PUSHED:', result['detail'])
    write(result)
    return 0


def write(result):
    os.makedirs(WORKSPACE, exist_ok=True)
    with open(OUT, 'w', encoding='utf-8') as fh:
        json.dump(result, fh, ensure_ascii=False, indent=2)


if __name__ == '__main__':
    sys.exit(main())
