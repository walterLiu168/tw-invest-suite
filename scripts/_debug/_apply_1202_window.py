# -*- coding: utf-8 -*-
"""The 12-02 21:10 window patch: the page's two t values, row 19, the shadow
caveat, and the publisher's wait budget.

Nothing here runs at import time.  The script replaces exact snippets, and it
refuses to continue unless every snippet it was given occurs EXACTLY once in
the target file - so a file that has drifted stops the patch instead of
producing a half-applied page.

    python -X utf8 _apply_1202_window.py            # dry run: diff only
    python -X utf8 _apply_1202_window.py --apply    # write the files

The files it touches are certified sources (src/ai_ledger.py and
scripts/publish_ghpages_daily.ps1 are in pipeline_state.SOURCE_FILES), so the
patch may only be applied in the window - changing them earlier would make the
00:00 catch-up rebuild the whole chain.
"""
from __future__ import annotations

import difflib
import io
import os
import re
import subprocess
import sys
import tempfile

REPO = r'C:\Users\icemo\Projects\tw-invest-suite'
RUNTIME = r'C:\Users\icemo\.claude\skills\tw-invest-suite\scripts'
LEDGER = os.path.join(REPO, 'src', 'ai_ledger.py')
PUBLISHER_REPO = os.path.join(REPO, 'scripts', 'publish_ghpages_daily.ps1')
PUBLISHER_RUNTIME = os.path.join(RUNTIME, 'publish_ghpages_daily.ps1')


# ---------------------------------------------------------------- the page

HELPERS = '''def _tail_correction_text(corr: dict) -> str:
    """The corrected t that belongs to one of the page's two naive t values.

    The page printed a NAIVE t: the 20-session forward windows overlap by 19
    of 20 days, so treating them as independent observations understates the
    standard error.  The corrected value is printed next to the naive one,
    with the method's name and the population it was measured on - a reader
    must never be able to take the naive number for the strength of the claim.

    Every number comes from the artifact's `tail_t_correction` block; a block
    that is not there prints 「未載入」 instead of a guess.
    """
    if not corr:
        return '⚠️ 這個 t 的校正值未載入（母體與方法都沒有量到）。'
    if corr.get('newey_west_t') is None:
        return '⚠️ 這個 t 的校正值未載入。'
    label = corr.get('population_label') or '母體未載入'
    events = corr.get('events_trimmed')
    if events is None:
        events = corr.get('events')
    dates = corr.get('dates')
    if dates is None:
        dates = corr.get('sessions')
    return ('⚠️ 這個 t 是樸素值：%s 場的前瞻窗口彼此重疊 19/20 天，被當成獨立觀察；'
            '同一母體校正後 Newey-West(lag 19) t=%s、非重疊子樣本 t=%s、日期叢聚 t=%s'
            '（母體：%s，%s 筆、%s 個交易日）。'
            % (_num(corr.get('horizon_sessions') or 20),
               ('%.2f' % float(corr['newey_west_t'])),
               ('%.2f' % float(corr['nonoverlap_t']))
               if corr.get('nonoverlap_t') is not None else '—',
               ('%.2f' % float(corr['cluster_robust_t']))
               if corr.get('cluster_robust_t') is not None else '—',
               html.escape(str(label)), _num(events), _num(dates)))


def _exdiv_account_events(tickers, start, end):
    """The account's own ex-dividend events inside its window (read-only).

    It is only needed when the whole database carries events inside the window;
    at the moment it carries none, so this query normally does not run.  A
    failure returns None, and the page then says 未載入 instead of guessing.
    """
    if not tickers or not start or not end:
        return None
    try:
        import db_client as db
        marks = ','.join(['%s'] * len(tickers))
        with db.get_cursor() as cur:
            cur.execute("SELECT Ticker, Date FROM daily_data2_full "
                        "WHERE is_ex_div = 1 AND Ticker IN (%s) "
                        "AND Date BETWEEN %%s AND %%s" % marks,
                        tuple(tickers) + (start, end))
            rows = cur.fetchall()
        return [{'ticker': str(r['Ticker']), 'date': str(r['Date'])} for r in rows]
    except Exception as e:
        print('the account ex-dividend query failed: %s' % e)
        return None


'''

LEDGER_EDITS = [
    # 1. the signature of the row function
    ("def _exdiv_face_row(extra) -> str:\n"
     '    """What the unadjusted price series does to the numbers.\n',
     "def _exdiv_face_row(extra, payload) -> str:\n"
     '    """What the unadjusted price series does to the numbers.\n'),

    # 2. the docstring says where the window comes from now
    ("    so the series books a loss that never happened - and the rule set stops a\n"
     "    position at -12%.  The exposure is measured here, not asserted.\n"
     '    """\n',
     "    so the series books a loss that never happened - and the rule set stops a\n"
     "    position at -12%.  The exposure is measured here, not asserted.\n"
     "\n"
     "    The window is the ACCOUNT's own window, read from the payload, and the\n"
     "    count inside it is summed from the artifact's per-date table.  The old\n"
     "    artifact carried a hardcoded 2026-08-12..2026-11-30, so the row went\n"
     "    stale as soon as the account traded one more session.\n"
     '    """\n'),

    # 3. the helpers the two rows need
    ("def _exdiv_face_row(extra, payload) -> str:\n",
     HELPERS + "def _exdiv_face_row(extra, payload) -> str:\n"),

    # 4. the window is the payload's, the table is the artifact's
    ("    universe = ex.get('long_universe') or {}\n"
     "    account = ex.get('account_positions') or {}\n"
     "    window = ex.get('live_window') or []\n"
     "    lines = []\n",
     "    universe = ex.get('long_universe') or {}\n"
     "    table = extra.get('exdiv_event_table') or {}\n"
     "    counts = table.get('date_counts') or {}\n"
     "    metrics = payload.get('metrics') or {}\n"
     "    start = metrics.get('start_date')\n"
     "    end = metrics.get('end_date')\n"
     "    lines = []\n"),

    # 5. the account paragraph, counted inside the account's own window
    ("    if account:\n"
     "        lines.append('帳戶可交易窗口（%s～%s）：帳戶持有的 %s 檔、%s 筆成交裡，'\n"
     "                     '除權息事件是 <strong>%s 筆</strong> → '\n"
     "                     '<strong>帳戶這一段的數字沒有被這個偏誤影響</strong>。'\n"
     "                     % (html.escape(str(window[0] if len(window) > 0 else '')),\n"
     "                        html.escape(str(window[1] if len(window) > 1 else '')),\n"
     "                        _num(account.get('positions')), _num(account.get('trades')),\n"
     "                        _num(account.get('events'))))\n",
     "    if start and end and counts:\n"
     "        inside = sum(int(n) for d, n in counts.items() if start <= str(d) <= end)\n"
     "        held = {str(t.get('ticker')) for t in (payload.get('trades') or [])\n"
     "                if t.get('ticker')}\n"
     "        trades = len(payload.get('trades') or [])\n"
     "        own_events = None\n"
     "        if inside == 0:\n"
     "            own = ('帳戶持有的 %s 檔、%s 筆成交裡，除權息事件是 '\n"
     "                   '<strong>0 筆</strong>' % (_num(len(held)), _num(trades)))\n"
     "        else:\n"
     "            own_events = _exdiv_account_events(sorted(held), start, end)\n"
     "            if own_events is None:\n"
     "                own = ('這一段整個資料庫有 <strong>%s 筆</strong>除權息事件，'\n"
     "                       '帳戶自己的部分<strong>未載入</strong>' % _num(inside))\n"
     "            else:\n"
     "                own = ('這一段整個資料庫有 <strong>%s 筆</strong>除權息事件，'\n"
     "                       '帳戶持有的 %s 檔裡有 <strong>%s 筆</strong>'\n"
     "                       % (_num(inside), _num(len(held)), _num(len(own_events))))\n"
     "        lines.append('帳戶可交易窗口（%s～%s，%s 個交易日）：%s；同一段裡'\n"
     "                     '<strong>整個資料庫的除權息事件是 %s 筆</strong>'\n"
     "                     '（對照表量測於 %s；'\n"
     "                     '全庫共 %s 筆、集中在 %s 個日期，最後一筆 %s）。'\n"
     "                     % (html.escape(str(start)), html.escape(str(end)),\n"
     "                        _num(metrics.get('sessions')), own, _num(inside),\n"
     "                        html.escape(str(table.get('measured_at') or '未載入')),\n"
     "                        _num(table.get('events_total')),\n"
     "                        _num(table.get('dates_total')),\n"
     "                        html.escape(str(table.get('date_max') or '未載入'))))\n"
     "        clean = inside == 0 or (own_events is not None and not own_events)\n"
     "        if clean:\n"
     "            lines.append('<strong>→ 帳戶這一段的數字沒有被這個偏誤影響。</strong>')\n"
     "        else:\n"
     "            lines.append('→ 這個偏誤在這一段有可能影響帳戶數字，數字如上。')\n"
     "    else:\n"
     "        lines.append('<strong>除權息對照表未載入</strong>：這一列無法說明帳戶窗口內'\n"
     "                     '有沒有除權息事件（數字未載入）。')\n"),

    # 6. the call site
    ("        + _exdiv_face_row(payload.get('extra_stats') or {})\n",
     "        + _exdiv_face_row(payload.get('extra_stats') or {}, payload)\n"),

    # 7. the shadow concentration reaches the verdict
    ("def _verdict_lines(account, live, shadow, signal_stats, extra,\n"
     "                   live_segment=None) -> list[dict]:\n",
     "def _verdict_lines(account, live, shadow, signal_stats, extra,\n"
     "                   live_segment=None, shadow_conc=None) -> list[dict]:\n"),

    ("    final_verdict = _verdict_lines(total, live_total, shadow_total,\n"
     "                                   signal_stats, extra_stats, live_segment)\n",
     "    final_verdict = _verdict_lines(total, live_total, shadow_total,\n"
     "                                   signal_stats, extra_stats, live_segment,\n"
     "                                   shadow_conc)\n"),

    # 8. the live rule's t: naive AND corrected, with the population
    ("        add('bad',\n"
     "            '❌ 現行進場規則沒有統計優勢：把前瞻報酬分布修剪尾端（去掉前 1%% 事件）後，'\n"
     "            '%s 日前瞻超額 %s（對%s，t=%s）%s，正均值有 %s%% 由尾端貢獻。'\n"
     "            % (facts.get('tail_horizon'),\n"
     "               _pp(facts['tail_trimmed_mean']),\n"
     "               facts.get('tail_benchmark') or '台股指數',\n"
     "               ('%.2f' % float(facts['tail_t'])) if facts.get('tail_t') is not None\n"
     "               else '—',\n"
     "               median_text,\n"
     "               round((facts.get('tail_top1_share') or 0) * 100)))\n",
     "        live_corr = ((extra.get('tail_t_correction') or {}).get('live_rule') or {})\n"
     "        add('bad',\n"
     "            '❌ 現行進場規則沒有統計優勢：把前瞻報酬分布修剪尾端（去掉前 1%% 事件）後，'\n"
     "            '%s 日前瞻超額 %s（對%s，樸素 t=%s）%s，正均值有 %s%% 由尾端貢獻。%s'\n"
     "            % (facts.get('tail_horizon'),\n"
     "               _pp(facts['tail_trimmed_mean']),\n"
     "               facts.get('tail_benchmark') or '台股指數',\n"
     "               ('%.2f' % float(facts['tail_t'])) if facts.get('tail_t') is not None\n"
     "               else '—',\n"
     "               median_text,\n"
     "               round((facts.get('tail_top1_share') or 0) * 100),\n"
     "               _tail_correction_text(live_corr)))\n"),

    # 9. the shadow track is a research track, not forward evidence
    ("    if shadow:\n"
     "        add('info',\n"
     "            '📈 回溯同一段母體：影子軌（MR 規則）淨報酬 %s／對等權市場 %s。'\n"
     "            % (_pct(shadow.get('net_return')), _pp(shadow.get('excess'))))\n",
     "    if shadow:\n"
     "        conc = shadow_conc or {}\n"
     "        caveat = ''\n"
     "        if conc.get('top3_share_pct') is not None:\n"
     "            caveat = ('（研究軌、樣本內挑出，不是前瞻證據：%s 筆平倉裡前 3 筆貢獻 %s 的'\n"
     "                      '實現損益）'\n"
     "                      % (_num(conc.get('closed_trades')),\n"
     "                         _pctval(conc.get('top3_share_pct'))))\n"
     "        add('warn',\n"
     "            '📈 回溯同一段母體：影子軌（MR 規則）淨報酬 %s／對等權市場 %s%s。'\n"
     "            % (_pct(shadow.get('net_return')), _pp(shadow.get('excess')), caveat))\n"),

    # 10. the signal level's t: naive AND corrected, with the population
    ("        add('info',\n"
     "            '🟡 訊號本身有前瞻超額：%s 日平均 %s（勝率 %s、t=%s）。'\n"
     "            % (peak.get('days'), _pp(peak.get('mean')),\n"
     "               _pct(peak.get('hit'), 1), _num(peak.get('t'))))\n",
     "        signal_corr = ((extra.get('tail_t_correction') or {}).get('event_study') or {})\n"
     "        add('info',\n"
     "            '🟡 訊號本身有前瞻超額：%s 日平均 %s（勝率 %s、樸素 t=%s）。%s'\n"
     "            % (peak.get('days'), _pp(peak.get('mean')),\n"
     "               _pct(peak.get('hit'), 1), _num(peak.get('t')),\n"
     "               _tail_correction_text(signal_corr)))\n"),
]


# ------------------------------------------------------------ the publisher

PUBLISHER_EDITS = [
    ("# WaitMinutes budget covers the typical 21:30 → about 23:02 nightly duration\n"
     "# plus a safety margin. The 22:50 publisher normally waits about 12 minutes;\n"
     "# a 130-minute budget gives it an absolute 01:00 deadline. Set to 10 only for manual one-off debugging\n"
     "# when you know the chain is already finished.\n",
     "# The wait budget is DERIVED from the two scheduled tasks' own settings, and\n"
     "# it has to satisfy BOTH limits at once:\n"
     "#\n"
     "#   publisher_deadline = min( nightly_start + stage_budget + buffer,\n"
     "#                         publish_start + task_limit - publish_duration )\n"
     "#\n"
     "# The first term is how long the nightly may still need (its own execution\n"
     "# limit plus a margin, measured from the session it started).  The second\n"
     "# term is how long THIS task is allowed to run: the publish work needs its\n"
     "# own room after the wait ends.  The stricter of the two wins.\n"
     "#\n"
     "# Both numbers come from the tasks themselves, so they cannot drift apart\n"
     "# again: if the nightly's limit is raised and this task's limit is not, the\n"
     "# wait budget stops at this task's limit instead of promising a deadline it\n"
     "# cannot keep.  Set -WaitMinutes 10 only for manual one-off debugging when\n"
     "# you know the chain is already finished.\n"),

    ("param([switch]$PrepareOnly, [int]$WaitMinutes = 130)\n",
     "param([switch]$PrepareOnly, [int]$WaitMinutes = 0)\n"),

    ("$deadline = (Get-Date).AddMinutes($WaitMinutes)\n",
     "# ---- the wait budget: derived, unless a value was given on the command line\n"
     "$deadline = $null\n"
     "if ($WaitMinutes -gt 0) {\n"
     "    $deadline = (Get-Date).AddMinutes($WaitMinutes)\n"
     "    Write-Output (\"publisher wait budget: {0} minutes (given on the command line)\" -f $WaitMinutes)\n"
     "} else {\n"
     "    $now = Get-Date\n"
     "    $buffer = 15           # minutes of margin after the nightly's own limit\n"
     "    $publishDuration = 50  # minutes the publish work needs once the wait ends\n"
     "    $stageBudget = 0\n"
     "    $taskLimit = 0\n"
     "    $nightlyStart = $null\n"
     "    try {\n"
     "        $nightlyTask = Get-ScheduledTask -TaskName 'tw-invest-suite-daily-report' -ErrorAction SilentlyContinue\n"
     "        if ($nightlyTask) {\n"
     "            $limit = [string]$nightlyTask.Settings.ExecutionTimeLimit\n"
     "            if ($limit -and $limit -ne 'PT0S') {\n"
     "                $stageBudget = [int][math]::Floor([System.Xml.XmlConvert]::ToTimeSpan($limit).TotalMinutes)\n"
     "            }\n"
     "            $timeOfDay = $null\n"
     "            foreach ($tr in $nightlyTask.Triggers) {\n"
     "                if ($tr.StartBoundary) {\n"
     "                    if ($tr.StartBoundary -is [datetime]) {\n"
     "                        $timeOfDay = ([datetime]$tr.StartBoundary).ToString('HH:mm:ss')\n"
     "                    } else {\n"
     "                        $s = [string]$tr.StartBoundary\n"
     "                        if ($s -match 'T(\\d{2}:\\d{2}:\\d{2})') { $timeOfDay = $Matches[1] }\n"
     "                    }\n"
     "                    break\n"
     "                }\n"
     "            }\n"
     "            if ($timeOfDay) {\n"
     "                $startToday = [datetime]::ParseExact((Get-Date -Format 'yyyy-MM-dd') + ' ' + $timeOfDay, 'yyyy-MM-dd HH:mm:ss', $null)\n"
     "                if ($startToday -gt $now) { $startToday = $startToday.AddDays(-1) }\n"
     "                $nightlyStart = $startToday\n"
     "            }\n"
     "            $nightlyInfo = $nightlyTask | Get-ScheduledTaskInfo -ErrorAction SilentlyContinue\n"
     "            if ($nightlyInfo -and $nightlyStart -and $nightlyInfo.LastRunTime -gt $nightlyStart) {\n"
     "                $nightlyStart = $nightlyInfo.LastRunTime\n"
     "            }\n"
     "        }\n"
     "        $ownTask = Get-ScheduledTask -TaskName 'tw-invest-suite-publish' -ErrorAction SilentlyContinue\n"
     "        if ($ownTask) {\n"
     "            $limit = [string]$ownTask.Settings.ExecutionTimeLimit\n"
     "            if ($limit -and $limit -ne 'PT0S') {\n"
     "                $taskLimit = [int][math]::Floor([System.Xml.XmlConvert]::ToTimeSpan($limit).TotalMinutes)\n"
     "            }\n"
     "        }\n"
     "    } catch {\n"
     "        Write-Output (\"the scheduled tasks could not be read ({0}); using the old 130-minute budget\" -f $_.Exception.Message)\n"
     "    }\n"
     "    if ($stageBudget -le 0) { $stageBudget = 115 }\n"
     "    if ($taskLimit -le 0) { $taskLimit = 130 }\n"
     "    if (-not $nightlyStart) { $nightlyStart = $now }\n"
     "    $nightlyDeadline = $nightlyStart.AddMinutes($stageBudget + $buffer)\n"
     "    $taskDeadline = $now.AddMinutes($taskLimit - $publishDuration)\n"
     "    if ($nightlyDeadline -lt $taskDeadline) { $deadline = $nightlyDeadline } else { $deadline = $taskDeadline }\n"
     "    $WaitMinutes = [int][math]::Floor(($deadline - $now).TotalMinutes)\n"
     "    if ($WaitMinutes -le 0) { $WaitMinutes = 1 }\n"
     "    Write-Output (\"publisher wait budget: {0} minutes (nightly {1} + {2} limit + {3} margin -> {4}; this task {5} limit - {6} publish -> {7}; the stricter one wins)\" -f $WaitMinutes, $nightlyStart.ToString('MM-dd HH:mm'), $stageBudget, $buffer, $nightlyDeadline.ToString('MM-dd HH:mm'), $taskLimit, $publishDuration, $taskDeadline.ToString('MM-dd HH:mm'))\n"
     "}\n"),
]


def apply_edits(text: str, edits, label: str) -> str:
    """Replace every snippet exactly once, on LF-normalised text."""
    for i, (old, new) in enumerate(edits, 1):
        norm = text.replace('\r\n', '\n')
        count = norm.count(old)
        if count != 1:
            raise SystemExit("%s: edit %d matches %d times (expected 1):\n%s"
                             % (label, i, count, old[:200]))
        text = text.replace(old, new)
    return text


def apply_edits_keeping_eol(text: str, edits, label: str) -> str:
    """Replace every snippet exactly once and keep the file's own line endings.

    The publisher script mixes CRLF and bare LF (a header comment was patched
    in with LF once), so the snippet is located with a pattern that accepts
    either ending, and every line of the replacement inherits the ending of
    the line it replaces.
    """
    for i, (old, new) in enumerate(edits, 1):
        pattern = r'\r?\n'.join(re.escape(part) for part in old.split('\n'))
        matches = list(re.finditer(pattern, text))
        if len(matches) != 1:
            raise SystemExit("%s: edit %d matches %d times (expected 1):\n%s"
                             % (label, i, len(matches), old[:200]))
        start, end = matches[0].span()
        region = text[start:end]
        eols = []
        j = 0
        while True:
            nl = region.find('\n', j)
            if nl == -1:
                break
            eols.append('\r\n' if (nl > 0 and region[nl - 1] == '\r') else '\n')
            j = nl + 1
        if not eols:
            eols = ['\r\n']
        parts = new.split('\n')
        rebuilt = []
        for k, part in enumerate(parts[:-1]):
            rebuilt.append(part + (eols[k] if k < len(eols) else eols[-1]))
        rebuilt.append(parts[-1])
        text = text[:start] + ''.join(rebuilt) + text[end:]
    return text


def show_diff(path: str, before: str, after: str) -> None:
    diff = list(difflib.unified_diff(before.splitlines(), after.splitlines(),
                                     fromfile=path + ' (now)',
                                     tofile=path + ' (patched)', lineterm=''))
    print('\n'.join(diff))


def main() -> int:
    apply = '--apply' in sys.argv

    # --emit-patched <path>: write the patched page to <path> and stop.  It is
    # how the shadow render gets a patched copy without touching the repo.
    if '--emit-patched' in sys.argv:
        out = sys.argv[sys.argv.index('--emit-patched') + 1]
        raw = open(LEDGER, 'rb').read()
        before = raw.decode('utf-8')
        patched = apply_edits(before, LEDGER_EDITS, 'src/ai_ledger.py')
        with io.open(out, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(patched)
        print('emitted the patched page to %s' % out)
        return 0

    # --emit-publisher <path>: the patched publisher script, for testing its
    # wait-budget derivation without ever running the publish
    if '--emit-publisher' in sys.argv:
        out = sys.argv[sys.argv.index('--emit-publisher') + 1]
        raw = open(PUBLISHER_REPO, 'rb').read()
        bom = raw.startswith(b'\xef\xbb\xbf')
        text = apply_edits_keeping_eol(raw.decode('utf-8-sig'), PUBLISHER_EDITS,
                                       PUBLISHER_REPO)
        blob = text.encode('utf-8')
        if bom:
            blob = b'\xef\xbb\xbf' + blob
        with open(out, 'wb') as fh:
            fh.write(blob)
        print('emitted the patched publisher to %s' % out)
        return 0

    # ---- the page (bare LF, no BOM)
    raw = open(LEDGER, 'rb').read()
    if raw.startswith(b'\xef\xbb\xbf'):
        raise SystemExit('src/ai_ledger.py has a BOM; the patch expects the repo form')
    if b'\r\n' in raw:
        raise SystemExit('src/ai_ledger.py has CRLF; the patch expects bare LF')
    before = raw.decode('utf-8')
    patched_page = apply_edits(before, LEDGER_EDITS, 'src/ai_ledger.py')
    show_diff(LEDGER, before, patched_page)

    # the patched file has to compile before anything is written
    fd, tmp = tempfile.mkstemp(suffix='_ledger_patch_check.py')
    os.close(fd)
    try:
        with io.open(tmp, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(patched_page)
        proc = subprocess.run([sys.executable, '-m', 'py_compile', tmp],
                              capture_output=True, text=True)
        if proc.returncode != 0:
            raise SystemExit('the patched page does not compile:\n%s' % proc.stderr[-2000:])
        print('\nthe patched page compiles.')
    finally:
        try:
            os.remove(tmp)
        except OSError:
            pass

    # ---- the publisher, in the repo and in the runtime (they must stay
    #      byte-identical: the file is in the certified source set)
    publisher_patched = {}
    for path in (PUBLISHER_REPO, PUBLISHER_RUNTIME):
        if not os.path.isfile(path):
            raise SystemExit('missing publisher script: %s' % path)
        raw = open(path, 'rb').read()
        bom = raw.startswith(b'\xef\xbb\xbf')
        before = raw.decode('utf-8-sig')
        after = apply_edits_keeping_eol(before, PUBLISHER_EDITS, path)
        show_diff(path, before, after)
        publisher_patched[path] = (bom, after)

    if apply:
        with io.open(LEDGER, 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(patched_page)
        for path, (bom, text) in publisher_patched.items():
            blob = text.encode('utf-8')
            if bom:
                blob = b'\xef\xbb\xbf' + blob
            with open(path, 'wb') as fh:
                fh.write(blob)
        print('\nAPPLIED')
    else:
        print('\n(dry run - nothing was written)')
    return 0


if __name__ == '__main__':
    sys.exit(main())
