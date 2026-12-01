# -*- coding: utf-8 -*-
"""Push the peer's verdict-code commit - but only when it is exactly that.

The peer applies the verdict-code patch at 21:10 and commits it WITHOUT
pushing ("push is yours").  Its script stages exactly one path:
scripts/ai_verdict_codes.py - the file I have already reviewed (patched sha
eb209487..., decision logic unchanged, only G1b's decided_by and 8 criterion
names translated).

This script pushes that commit to origin/main and nothing else.  If the
unpushed range touches ANY other path, it refuses to push and says so - an
unreviewed change must not be published by a scheduler.

Read-only except for the `git push` it is built for.
"""
import json
import os
import subprocess
import sys

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
WORKSPACE = r'C:\Users\icemo\.mavis\agents\mavis\workspace'
ALLOWED_PATHS = {'scripts/ai_verdict_codes.py'}
OUT = os.path.join(WORKSPACE, 'peer-commit-push.json')


def git(*args):
    p = subprocess.run(['git', '-C', REPO] + list(args), capture_output=True,
                       text=True, encoding='utf-8', errors='replace')
    return p.returncode, (p.stdout or '').strip(), (p.stderr or '').strip()


def main():
    rc, out, err = git('fetch', 'origin', 'main')
    fetch_state = {'rc': rc, 'err': err[-200:]}
    rc, head, _ = git('rev-parse', 'HEAD')
    rc2, remote, _ = git('rev-parse', 'origin/main')
    result = {'head': head, 'origin_main': remote, 'fetch': fetch_state,
              'action': 'none', 'detail': ''}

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

    if not paths <= ALLOWED_PATHS:
        result['action'] = 'refused'
        result['detail'] = ('unpushed commits touch paths outside the allowlist: %s'
                            % sorted(paths - ALLOWED_PATHS))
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
