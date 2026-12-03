# The only scheduled publisher. Wait for the actual nightly, then certify and publish.
# The wait budget is DERIVED from the two scheduled tasks' own settings, and
# it has to satisfy BOTH limits at once:
#
#   publisher_deadline = min( nightly_start + stage_budget + buffer,
#                         publish_start + task_limit - publish_duration )
#
# The first term is how long the nightly may still need (its own execution
# limit plus a margin, measured from the session it started).  The second
# term is how long THIS task is allowed to run: the publish work needs its
# own room after the wait ends.  The stricter of the two wins.
#
# Both numbers come from the tasks themselves, so they cannot drift apart
# again: if the nightly's limit is raised and this task's limit is not, the
# wait budget stops at this task's limit instead of promising a deadline it
# cannot keep.  Set -WaitMinutes 10 only for manual one-off debugging when
# you know the chain is already finished.
#
# It also waits for the two producers that run after the nightly (company-refresh
# at 23:25 and sync-legacy at 23:30), because the postflight's company_null check
# reads the company names they fill in. Publishing before they run failed that
# check, which skipped the Groove-Lab sync and the Telegram push and left the live
# site one session behind until the after-midnight catch-up ran.
[CmdletBinding()]
param([switch]$PrepareOnly, [int]$WaitMinutes = 0)
$ErrorActionPreference = 'Stop'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
Set-Location 'C:\Users\icemo\Projects\tw-invest-suite\scripts'
# ---- the wait budget: derived, unless a value was given on the command line
$deadline = $null
if ($WaitMinutes -gt 0) {
    $deadline = (Get-Date).AddMinutes($WaitMinutes)
    Write-Output ("publisher wait budget: {0} minutes (given on the command line)" -f $WaitMinutes)
} else {
    $now = Get-Date
    $buffer = 15           # minutes of margin after the nightly's own limit
    $publishDuration = 50  # minutes the publish work needs once the wait ends
    $stageBudget = 0
    $taskLimit = 0
    $nightlyStart = $null
    try {
        $nightlyTask = Get-ScheduledTask -TaskName 'tw-invest-suite-daily-report' -ErrorAction SilentlyContinue
        if ($nightlyTask) {
            $limit = [string]$nightlyTask.Settings.ExecutionTimeLimit
            if ($limit -and $limit -ne 'PT0S') {
                $stageBudget = [int][math]::Floor([System.Xml.XmlConvert]::ToTimeSpan($limit).TotalMinutes)
            }
            $timeOfDay = $null
            foreach ($tr in $nightlyTask.Triggers) {
                if ($tr.StartBoundary) {
                    if ($tr.StartBoundary -is [datetime]) {
                        $timeOfDay = ([datetime]$tr.StartBoundary).ToString('HH:mm:ss')
                    } else {
                        $s = [string]$tr.StartBoundary
                        if ($s -match 'T(\d{2}:\d{2}:\d{2})') { $timeOfDay = $Matches[1] }
                    }
                    break
                }
            }
            if ($timeOfDay) {
                $startToday = [datetime]::ParseExact((Get-Date -Format 'yyyy-MM-dd') + ' ' + $timeOfDay, 'yyyy-MM-dd HH:mm:ss', $null)
                if ($startToday -gt $now) { $startToday = $startToday.AddDays(-1) }
                $nightlyStart = $startToday
            }
            $nightlyInfo = $nightlyTask | Get-ScheduledTaskInfo -ErrorAction SilentlyContinue
            if ($nightlyInfo -and $nightlyStart -and $nightlyInfo.LastRunTime -gt $nightlyStart) {
                $nightlyStart = $nightlyInfo.LastRunTime
            }
        }
        $ownTask = Get-ScheduledTask -TaskName 'tw-invest-suite-publish' -ErrorAction SilentlyContinue
        if ($ownTask) {
            $limit = [string]$ownTask.Settings.ExecutionTimeLimit
            if ($limit -and $limit -ne 'PT0S') {
                $taskLimit = [int][math]::Floor([System.Xml.XmlConvert]::ToTimeSpan($limit).TotalMinutes)
            }
        }
    } catch {
        Write-Output ("the scheduled tasks could not be read ({0}); using the old 130-minute budget" -f $_.Exception.Message)
    }
    if ($stageBudget -le 0) { $stageBudget = 115 }
    if ($taskLimit -le 0) { $taskLimit = 130 }
    if (-not $nightlyStart) { $nightlyStart = $now }
    $nightlyDeadline = $nightlyStart.AddMinutes($stageBudget + $buffer)
    $taskDeadline = $now.AddMinutes($taskLimit - $publishDuration)
    if ($nightlyDeadline -lt $taskDeadline) { $deadline = $nightlyDeadline } else { $deadline = $taskDeadline }
    $WaitMinutes = [int][math]::Floor(($deadline - $now).TotalMinutes)
    if ($WaitMinutes -le 0) { $WaitMinutes = 1 }
    Write-Output ("publisher wait budget: {0} minutes (nightly {1} + {2} limit + {3} margin -> {4}; this task {5} limit - {6} publish -> {7}; the stricter one wins)" -f $WaitMinutes, $nightlyStart.ToString('MM-dd HH:mm'), $stageBudget, $buffer, $nightlyDeadline.ToString('MM-dd HH:mm'), $taskLimit, $publishDuration, $taskDeadline.ToString('MM-dd HH:mm'))
}
# Wait for the nightly whichever task started it.  The scheduled daily-report
# task is not the only one: the hourly catch-up can start a nightly too, and
# publishing against a state file that a running nightly is about to replace
# fails the marker verification for no good reason.
while ($true) {
    $scheduledNightlyRunning = (Get-ScheduledTask -TaskName 'tw-invest-suite-daily-report').State -eq 'Running'
    & C:\Python314\python.exe -c "import sys; from daily_certification_catchup import owner_running; sys.exit(2 if owner_running() else 0)" *> $null
    $catchupNightlyRunning = ($LASTEXITCODE -eq 2)
    if (-not $scheduledNightlyRunning -and -not $catchupNightlyRunning) { break }
    if ((Get-Date) -ge $deadline) { Write-Error 'Nightly still running at publish deadline'; exit 1 }
    Start-Sleep -Seconds 15
}

# Wait for the producers that run after the nightly. The postflight's
# company_null check needs daily_data2_full.company to be filled for the
# target date, and that is the company-refresh task at 23:25.
$nightlyInfo = Get-ScheduledTask -TaskName 'tw-invest-suite-daily-report' | Get-ScheduledTaskInfo
if ($nightlyInfo.LastRunTime.Date -eq (Get-Date).Date) {
    foreach ($producer in @('tw-invest-suite-company-refresh', 'tw-invest-suite-sync-legacy')) {
        $producerDone = $false
        while ((Get-Date) -lt $deadline) {
            $producerTask = Get-ScheduledTask -TaskName $producer -ErrorAction SilentlyContinue
            if ($producerTask) {
                $producerInfo = $producerTask | Get-ScheduledTaskInfo -ErrorAction SilentlyContinue
                if ($producerInfo -and $producerInfo.LastRunTime.Date -eq (Get-Date).Date) {
                    $producerDone = $true
                    break
                }
            }
            Start-Sleep -Seconds 20
        }
        if (-not $producerDone) { Write-Warning "$producer did not run today; the postflight may fail" }
    }
}
& C:\Python314\python.exe pipeline_state.py verify
if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
$ts = Get-Date -Format 'yyyyMMdd_HHmmss'
$log = Join-Path $PSScriptRoot "_debug\publish_ghpages_$ts.log"
$flag = if ($PrepareOnly) { '--prepare-only' } else { '--publish' }
& C:\Python314\python.exe -u publish_ghpages.py $flag 2>&1 | Tee-Object -FilePath $log
$rc = $LASTEXITCODE
Add-Content -LiteralPath $log -Value "publish_ghpages_daily.ps1 done (exit $rc)" -Encoding UTF8
exit $rc
