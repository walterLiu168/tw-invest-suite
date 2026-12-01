# -*- coding: utf-8 -*-
"""The 12-02 21:10 window runner: four fixes, five gates, one rollback.

It runs unattended from the Windows task scheduler, so every step is guarded:

  gate 0  the clock is still inside the window (before the nightly starts at
          21:30) and no nightly is running
  gate 1  the PATCHED page renders correctly in a shadow repo - the new code is
          exercised before it is allowed anywhere near the real files, and
          nothing in public/ is touched
  gate 2  the patch applies (every snippet has to match exactly once)
  gate 3  the two publisher copies are byte-identical and the page compiles
  gate 4  source_hashes() raises nothing - the certified sources agree with
          the runtime copies

If gate 0, 1 or 2 fails, nothing is written.  If gate 3 or 4 fails, the three
files that were written are put back exactly as they were, so the nightly
that starts at 21:30 finds the sources it certified.

This copy lives in the repository (scripts/_debug) instead of a session
workspace, so the scheduled task does not depend on the life of one chat.

Re-running it is safe.  Before anything else it asks whether the four fixes
are already in place (by the byte image of the patch, or by the two strings
that only exist in the patched files); if they are, it stops with success and
writes nothing.  That is what lets the same task fire twice - at 21:10 and
again at 21:25 - without the second run tripping over its own work.

    python -X utf8 _run_1202_window.py
"""
from __future__ import annotations

import hashlib
import io
import os
import shutil
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

WS = Path(os.path.dirname(os.path.abspath(__file__)))
REPO = Path(r'C:\Users\icemo\Projects\tw-invest-suite')
RUNTIME = Path(r'C:\Users\icemo\.claude\skills\tw-invest-suite\scripts')
PYTHON = r'C:\Python314\python.exe'

LEDGER = REPO / 'src' / 'ai_ledger.py'
PUBLISHER_REPO = REPO / 'scripts' / 'publish_ghpages_daily.ps1'
PUBLISHER_RUNTIME = RUNTIME / 'publish_ghpages_daily.ps1'
LOG = WS / '_window_1202.log'
COMMIT_MSG = WS / '_commit_msg_1202.txt'

# the window: the patch has to be in place before the nightly starts
WINDOW_DAY = '2026-12-02'
WINDOW_END = datetime(2026, 12, 2, 21, 30)

PATCH = WS / '_apply_1202_window.py'
SHADOW = WS / '_shadow_render.py'

# the byte image the patch produces from the sources as they are on 12-02
# 00:59.  They are only a fast path: the two strings below are the fallback
# for the case where somebody touched the sources in between.
PATCHED_PAGE_SHA = '2d547d0cf56aa7cb314ecfe3c09e6520945b2969b42d1f2945af3f06eda3bdc1'
PATCHED_PUBLISHER_SHA = 'a9c0f0f23c3fe56a6a7a84b2b90f5c1155426ff4c7da20744bffca4b3b1aeb07'
# only the patched page prints the plain t next to the corrected one
PAGE_MARKER = '\u6a3e\u7d20 t='
# only the patched publisher knows the stricter of the two wait budgets
PUBLISHER_MARKER = 'publisher wait budget'


def sha256(path: Path) -> str:
    with Path(path).open('rb') as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def log(msg: str) -> None:
    stamp = datetime.now().strftime('%H:%M:%S')
    line = '[%s] %s' % (stamp, msg)
    print(line, flush=True)
    with io.open(LOG, 'a', encoding='utf-8', newline='\n') as fh:
        fh.write(line + '\n')


def run(cmd, label: str, cwd=None) -> int:
    log('--- %s' % label)
    proc = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                          encoding='utf-8', errors='replace')
    out = (proc.stdout or '') + (proc.stderr or '')
    for line in out.strip().splitlines()[-40:]:
        log('    %s' % line)
    log('    exit=%d' % proc.returncode)
    return proc.returncode


def already_applied() -> bool:
    """Are the four fixes already in place?  (the second run of the task)"""
    try:
        page_text = LEDGER.read_text(encoding='utf-8')
        pub_repo_bytes = PUBLISHER_REPO.read_bytes()
        pub_rt_bytes = PUBLISHER_RUNTIME.read_bytes()
    except OSError as e:
        log('the idempotency check could not read the files: %s' % e)
        return False
    if pub_repo_bytes != pub_rt_bytes:
        return False
    page_ok = (sha256(LEDGER) == PATCHED_PAGE_SHA
               or PAGE_MARKER in page_text)
    pub_ok = (sha256(PUBLISHER_REPO) == PATCHED_PUBLISHER_SHA
              or PUBLISHER_MARKER in pub_repo_bytes.decode('utf-8', 'replace'))
    return bool(page_ok and pub_ok)


def nightly_running() -> bool:
    """Is a nightly running right now?  The publisher's own check."""
    try:
        proc = subprocess.run(
            [PYTHON, '-c', "import sys; from daily_certification_catchup import "
                           "owner_running; sys.exit(2 if owner_running() else 0)"],
            cwd=str(REPO / 'scripts'), capture_output=True, text=True)
        if proc.returncode == 2:
            return True
    except Exception as e:
        log('the nightly check failed: %s' % e)
    try:
        proc = subprocess.run(
            ['powershell.exe', '-NoProfile', '-Command',
             "(Get-ScheduledTask -TaskName 'tw-invest-suite-daily-report').State"],
            capture_output=True, text=True)
        if 'Running' in (proc.stdout or ''):
            return True
    except Exception as e:
        log('the scheduled task check failed: %s' % e)
    return False


def commit_the_two_sources() -> None:
    """Commit the two certified sources, and only those two.

    The message goes through a file (bare LF, UTF-8) so that the Chinese text
    never has to survive a Windows command line, and the pathspec keeps
    anybody else's staged work out of this commit.
    """
    message = (
        "fix(page): the two t values carry their correction, row 19 follows the "
        "account window, the shadow track says it is a research track, and the "
        "publisher waits as long as the nightly may run\n"
        "\n"
        "The plain t and the corrected t are printed side by side with the "
        "population each one is computed on.  Row 19 takes the ex-dividend "
        "count from the account window instead of a hardcoded range.  The "
        "shadow track line says it is a research track, picked inside the "
        "sample.  The publisher's wait budget is the stricter of the two "
        "limits: the nightly's stage budget and this task's own limit.\n"
    )
    with io.open(COMMIT_MSG, 'w', encoding='utf-8', newline='') as fh:
        fh.write(message)
    run(['git', '-C', str(REPO), 'add', '--', 'src/ai_ledger.py',
         'scripts/publish_ghpages_daily.ps1'], 'stage the two changed sources')
    run(['git', '-C', str(REPO), 'commit', '-F', str(COMMIT_MSG), '--',
         'src/ai_ledger.py', 'scripts/publish_ghpages_daily.ps1'],
        'commit the two changed sources')


def main() -> int:
    log('=== the 12-02 21:10 window starts ===')
    now = datetime.now()
    log('now = %s' % now.isoformat())

    # ---- the second run of the task finds the work already done
    if already_applied():
        log('the four fixes are already in place - nothing to write')
        log('=== the window is done (already applied) ===')
        return 0

    # ---- gate 0: the clock and the running chain
    if now >= WINDOW_END or now.date().isoformat() != WINDOW_DAY:
        log('GATE 0 FAILED: it is %s - the window is %s before 21:30'
            % (now.isoformat(), WINDOW_DAY))
        return 2
    if nightly_running():
        log('GATE 0 FAILED: a nightly is running')
        return 2
    log('gate 0 passed (inside the window, no nightly running)')

    # ---- gate 1: the patched page renders in a shadow repo
    if run([PYTHON, '-X', 'utf8', str(SHADOW), '--patched'],
           'gate 1: the patched page renders in a shadow repo') != 0:
        log('GATE 1 FAILED: the patched page does not render - nothing was written')
        return 3
    log('gate 1 passed')

    if '--dry-run' in sys.argv:
        log('dry run: stopping before the apply (nothing was written)')
        return 0

    # ---- the files as they are now, so a later gate can put them back
    backup = {}
    for path in (LEDGER, PUBLISHER_REPO, PUBLISHER_RUNTIME):
        backup[path] = path.read_bytes()
        log('backed up %s (%d bytes)' % (path, len(backup[path])))

    # ---- gate 2: apply
    if run([PYTHON, '-X', 'utf8', str(PATCH), '--apply'],
           'gate 2: apply the patch') != 0:
        log('GATE 2 FAILED: the patch did not apply')
        for path, blob in backup.items():
            path.write_bytes(blob)
        log('the files were put back')
        return 4
    log('gate 2 passed')

    ok = True
    # ---- gate 3: the two publisher copies agree, the page compiles
    if PUBLISHER_REPO.read_bytes() != PUBLISHER_RUNTIME.read_bytes():
        log('GATE 3 FAILED: the two publisher copies are not byte-identical')
        ok = False
    else:
        log('gate 3a passed: the publisher copies are byte-identical')
    if run([PYTHON, '-m', 'py_compile', str(LEDGER)], 'gate 3b: the page compiles') != 0:
        log('GATE 3 FAILED: the patched page does not compile')
        ok = False
    else:
        log('gate 3b passed')

    # ---- gate 4: the certified sources agree with the runtime copies
    sys.path.insert(0, str(REPO / 'scripts'))
    try:
        import pipeline_state as ps
        digests = ps.source_hashes()
        log('gate 4 passed: %d source hashes agree' % len(digests))
    except Exception as e:
        log('GATE 4 FAILED: %s' % e)
        ok = False

    if not ok:
        for path, blob in backup.items():
            path.write_bytes(blob)
        log('the files were put back - the nightly at 21:30 finds the old sources')
        return 5

    log('=== the four fixes are in place ===')

    # ---- the publish task has to be allowed to wait as long as the publisher
    #      (the coordinator has already raised it to PT5H; this only touches the
    #      limit, and only when it is not PT5H yet - the rest of the task's
    #      settings are read back and written back unchanged)
    run(['powershell.exe', '-NoProfile', '-Command',
         "$t = Get-ScheduledTask -TaskName 'tw-invest-suite-publish'; "
         "if ([string]$t.Settings.ExecutionTimeLimit -eq 'PT5H') { 'already PT5H' } else { "
         "$s = $t.Settings; $s.ExecutionTimeLimit = 'PT5H'; "
         "Set-ScheduledTask -TaskName 'tw-invest-suite-publish' -Settings $s | Out-Null; "
         "'raised to PT5H' }"],
        'the publish task now waits as long as the publisher does')

    # ---- commit the two certified sources
    commit_the_two_sources()

    log('=== the window is done ===')
    return 0


if __name__ == '__main__':
    sys.exit(main())
