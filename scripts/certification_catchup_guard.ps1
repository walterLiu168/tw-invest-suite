# Guard for the independent hourly certification catch-up task.
# Skip only when the target session, both sites, reports and Telegram agree.
# The publisher can hang.  On 2026-11-30 09:01 it stayed alive for almost three
# hours after the release had already been verified, which kept this scheduled
# task in Running state.  Task Scheduler then refuses to start another
# instance, so every later hourly catch-up was silently skipped.  Run the
# publisher as a child process with a hard deadline and kill the whole tree
# when it overruns.
param([int]$PublishTimeoutSeconds = 2700, [int]$CatchupTimeoutSeconds = 9900, [int]$CatchupStallSeconds = 900)
$ErrorActionPreference = 'Continue'
$runtime = 'C:\Users\icemo\.claude\skills\tw-invest-suite\scripts'
Set-Location $runtime
$debug = Join-Path $runtime '_debug'
New-Item -ItemType Directory -Force -Path $debug | Out-Null
$log = Join-Path $debug 'certification_catchup_guard.log'
function Log([string]$Message) {
    $line = "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss')] $Message"
    Add-Content -LiteralPath $log -Value $line -Encoding UTF8
    Write-Host $line
}
function Invoke-BoundedChild([string]$FilePath, [string]$ArgumentString, [int]$TimeoutSeconds, [string]$Tag) {
    # Run a short child process with a hard deadline and a tree kill.  A child
    # that never returns must not be able to freeze this hourly guard.
    $stamp = Get-Date -Format 'yyyyMMdd_HHmmss'
    $stdout = Join-Path $debug "${Tag}_$stamp.stdout.log"
    $stderr = Join-Path $debug "${Tag}_$stamp.stderr.log"
    $proc = Start-Process -FilePath $FilePath `
        -ArgumentList $ArgumentString `
        -WorkingDirectory $runtime `
        -PassThru -WindowStyle Hidden `
        -RedirectStandardOutput $stdout -RedirectStandardError $stderr
    # Cache the handle before the child exits: without it .ExitCode comes back
    # empty, and an empty exit code compares equal to 0.
    $null = $proc.Handle
    if (-not $proc.WaitForExit($TimeoutSeconds * 1000)) {
        & taskkill.exe /PID $proc.Id /T /F | Out-Null
        return @{ exit = $null; timedOut = $true; stdout = $stdout; stderr = $stderr }
    }
    $proc.WaitForExit()
    return @{ exit = $proc.ExitCode; timedOut = $false; stdout = $stdout; stderr = $stderr }
}
function Test-Delivery([string]$TargetDate) {
    & C:\Python314\python.exe -c "import sys; from daily_chain_audit import resolve_config, artifact_snapshot, ai_snapshot; c=resolve_config(); t=sys.argv[1]; sys.exit(0 if not artifact_snapshot(c,t)['findings'] and not ai_snapshot(c,t)['findings'] else 1)" $TargetDate
    return ($LASTEXITCODE -eq 0)
}

# Respect a healthy active nightly before inspecting mutable release files.
# This call is bounded too: on 2026-11-30 19:00 an hourly instance stayed in
# Running state for 80 minutes with no child process left, and because the
# task uses MultipleInstances=IgnoreNew every later catch-up was skipped.
$ownerCheck = Invoke-BoundedChild 'C:\Python314\python.exe' `
    '-c "import sys; from daily_certification_catchup import owner_running; sys.exit(2 if owner_running() else 0)"' `
    120 'owner_check'
if ($ownerCheck.timedOut) {
    Log 'owner check timed out after 120 s; assuming a nightly is running and retrying next hour'
    exit 0
}
if ($ownerCheck.exit -eq 2) {
    Log 'NIGHTLY_ALREADY_RUNNING'
    exit 0
}
if ($ownerCheck.exit -ne 0) {
    Log "Unable to verify nightly owner (exit $($ownerCheck.exit))"
    exit 10
}

$markerPath = Join-Path $debug 'last_completed.json'
$publicationPath = Join-Path $debug 'publication_result.json'
$maintenancePath = Join-Path $debug 'maintenance_fetch.json'
if (Test-Path $markerPath) {
    try {
        $marker = Get-Content -Raw $markerPath | ConvertFrom-Json
        $publication = if (Test-Path $publicationPath) { Get-Content -Raw $publicationPath | ConvertFrom-Json } else { $null }
        $maintenance = if (Test-Path $maintenancePath) { Get-Content -Raw $maintenancePath | ConvertFrom-Json } else { $null }
        $target = & C:\Python314\python.exe -c "from daily_certification_catchup import expected_catchup_date; print(expected_catchup_date())"
        if ($LASTEXITCODE -ne 0) { throw 'Cannot resolve official target session' }
        # A readable JSON marker is not enough.  Re-run the canonical verifier so
        # publish-only recovery cannot consume stale files or changed source.
        & C:\Python314\python.exe (Join-Path $runtime 'pipeline_state.py') verify *> $null
        $markerVerified = ($LASTEXITCODE -eq 0)
        $reportVerified = ($publication.status -eq 'verified' -and
            $publication.report_status -eq 'verified')
        # A weekend re-render inherits the previous run's maintenance receipt:
        # it re-renders the same canonical inputs without refreshing them, so the
        # receipt that certified those inputs is still the right one.  The rule
        # lives in one place - pipeline_state.maintenance_claim_holds().
        & C:\Python314\python.exe -X utf8 -c "import sys, json; from pathlib import Path; import pipeline_state as ps; m=json.loads(Path(r'$markerPath').read_text(encoding='utf-8-sig')); f=json.loads(Path(r'$maintenancePath').read_text(encoding='utf-8-sig')); sys.exit(0 if ps.maintenance_claim_holds(m, f) else 1)"
        $maintenanceVerified = ($LASTEXITCODE -eq 0)
        $markerReady = ($markerVerified -and $marker.data_date -eq $target -and $marker.status -eq 'ok' -and
            $marker.marker_version -eq 'D056-3' -and $maintenanceVerified)
        $matchingRelease = ($markerReady -and
            $publication.nightly_id -eq $marker.nightly_id -and
            $publication.data_date -eq $marker.data_date -and
            $publication.published_commit -and $reportVerified -and
            $publication.postflight_exit -eq 0)
        if ($matchingRelease) {
            if (Test-Delivery $target) {
                Log "ALREADY_DELIVERED data_date=$($marker.data_date) nightly_id=$($marker.nightly_id)"
                exit 0
            }
            Log 'Delivery evidence incomplete; do not report already delivered'
        }
        $publishedRelease = ($markerVerified -and $marker.data_date -eq $target -and $marker.status -eq 'ok' -and
            $publication.nightly_id -eq $marker.nightly_id -and
            $publication.data_date -eq $marker.data_date -and
            $publication.published_commit -and $reportVerified)
        if ($publishedRelease -and -not $maintenanceVerified) {
            Log "repairing canonical maintenance evidence data_date=$($marker.data_date) nightly_id=$($marker.nightly_id)"
            $env:TW_NIGHTLY_ID = [string]$marker.nightly_id
            $env:TW_DATA_DATE = [string]$marker.data_date
            $stamp = Get-Date -Format 'yyyyMMdd'
            $stageBase = Join-Path $debug "stage_logs\${stamp}_$($marker.nightly_id)_stage1_finmind_maint"
            New-Item -ItemType Directory -Force -Path (Split-Path $stageBase) | Out-Null
            & C:\Python314\python.exe (Join-Path $runtime 'run_stage.py') `
                --label stage1_finmind_maint `
                --out "$stageBase.log" `
                --err "$stageBase.err" `
                --exit-code-file "$stageBase.exit" `
                --timeout 1440 `
                --workdir $runtime `
                'C:\Users\icemo\Projects\tw-invest-suite\src\margin_rebound\finmind_maint.py'
            if ($LASTEXITCODE -eq 0) {
                Log "canonical maintenance evidence repaired"
                $maintenanceVerified = $true
                $markerReady = $markerVerified -and $marker.status -eq 'ok' -and $marker.marker_version -eq 'D056-3'
            } else {
                Log "canonical maintenance repair failed exit=$LASTEXITCODE"
                exit $LASTEXITCODE
            }
        }
        if ($markerReady) {
            # Late provider recovery can finish the certified nightly before the
            # hourly catch-up fires.  Complete only the mutable DB metadata and
            # delivery tail; rebuilding the nightly would create a new marker and
            # invalidate the already certified artifacts.
            # Do not start a second publisher while one is already running.  The
            # publisher chain is publish_verified_sites.ps1 -> (child)
            # publish_ghpages_daily.ps1 -> publish_ghpages.py, so while a publish
            # is in flight two powershell.exe processes exist and each carries one
            # of those two .ps1 names in its command line; the python child only
            # carries .py names.  Matching the two .ps1 names is therefore what
            # makes the parent visible.  This guard's own command line names
            # certification_catchup_guard.ps1 and never matches either of them.
            # Measured edge: this filter may only be used inside this file with
            # -like matching.  If it were moved into an inline command, the
            # querying process would match itself (its own command line carries
            # the two style strings).  The scheduled action runs this file with
            # -File, so the guard's own command line carries no such name.
            # The check must stay before Start-Process below, otherwise it would
            # only ever see its own child.
            # This check is best-effort: it relies on the publisher's command
            # line being readable.  A publisher started as SYSTEM / in Session 0
            # would be invisible here, and the guard would fail open and publish
            # anyway.  The airtight version is the publisher-side mutual
            # exclusion, which does not depend on process introspection.
            $publisherRunning = $false
            try {
                $publisherProcesses = @(Get-CimInstance Win32_Process -ErrorAction Stop |
                    Where-Object { $_.CommandLine -like '*publish_verified_sites.ps1*' -or
                                  $_.CommandLine -like '*publish_ghpages_daily.ps1*' })
                if ($publisherProcesses.Count -gt 0) { $publisherRunning = $true }
            } catch {
                $publisherRunning = $false
                Log "publisher check unavailable; failing open ($($_.Exception.Message))"
            }
            if ($publisherRunning) {
                Log 'publisher already running; skipping this catch-up instead of publishing twice'
                exit 10
            }
            Log "PUBLISH_ONLY data_date=$($marker.data_date) nightly_id=$($marker.nightly_id)"
            & C:\Python314\python.exe -X utf8 (Join-Path $runtime 'company_refresh.py') 2>&1 |
                Tee-Object -FilePath (Join-Path $debug 'certification_company_refresh_latest.log')
            if ($LASTEXITCODE -ne 0) {
                Log "company refresh failed exit=$LASTEXITCODE"
                exit $LASTEXITCODE
            }
            # Bounded publish.  The publisher has hung before, and a hung publish
            # blocks every later hourly catch-up, so give it a hard deadline and
            # kill the tree when it overruns.
            $publishScript = Join-Path $runtime 'publish_verified_sites.ps1'
            $publishStamp = Get-Date -Format 'yyyyMMdd_HHmmss'
            $publishStdout = Join-Path $debug "publish_verified_sites_$publishStamp.stdout.log"
            $publishStderr = Join-Path $debug "publish_verified_sites_$publishStamp.stderr.log"
            $publishProcess = Start-Process -FilePath 'powershell.exe' `
                -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', $publishScript) `
                -PassThru -WindowStyle Hidden `
                -RedirectStandardOutput $publishStdout -RedirectStandardError $publishStderr
            # Cache the handle before the child exits: without it .ExitCode comes
            # back empty, and an empty exit code compares equal to 0 - a failed
            # publish would then be reported as a success.
            $null = $publishProcess.Handle
            $publishDeadline = (Get-Date).AddSeconds($PublishTimeoutSeconds)
            while (-not $publishProcess.HasExited) {
                if ((Get-Date) -ge $publishDeadline) {
                    Log "publish overran $PublishTimeoutSeconds s; killing pid $($publishProcess.Id) with its children"
                    & taskkill.exe /PID $publishProcess.Id /T /F | Out-Null
                    Log 'publish killed after timeout; the next hourly catch-up retries'
                    exit 10
                }
                Start-Sleep -Seconds 10
            }
            $publishProcess.WaitForExit()
            $publishExit = $publishProcess.ExitCode
            if ($null -eq $publishExit) {
                Log 'publish exit code was not readable; treating the run as failed'
                exit 10
            }
            Log "publish finished exit=$publishExit stdout=$publishStdout"
            if ($publishExit -eq 0 -and -not (Test-Delivery $target)) {
                Log 'Publication returned success but delivery evidence remains incomplete'
                exit 10
            }
            Log "publish-only completed exit=$publishExit"
            exit $publishExit
        }
    } catch {
        Log "receipt read failed; delegating to catch-up: $($_.Exception.Message)"
    }
}

Log 'delegating to daily_certification_catchup.py'
# The delegation needs a deadline too.  On 2026-11-30 19:00 the python child
# never wrote its result line and this guard stayed alive for 80 minutes, so
# the task stayed in Running state (MultipleInstances=IgnoreNew) and every
# later hourly catch-up was silently skipped.  The publisher above was already
# fixed this way; the delegation was not.  Run the child with file
# redirection instead of a live pipe - a pipe that never reaches EOF is what
# kept this guard alive - and give up when the child stops making progress.
$catchupStamp = Get-Date -Format 'yyyyMMdd_HHmmss'
$catchupStdout = Join-Path $debug "certification_catchup_$catchupStamp.stdout.log"
$catchupStderr = Join-Path $debug "certification_catchup_$catchupStamp.stderr.log"
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONUTF8 = '1'
$catchupProcess = Start-Process -FilePath 'C:\Python314\python.exe' `
    -ArgumentList @('daily_certification_catchup.py') `
    -WorkingDirectory $runtime `
    -PassThru -WindowStyle Hidden `
    -RedirectStandardOutput $catchupStdout -RedirectStandardError $catchupStderr
# Cache the handle before the child exits: without it .ExitCode comes back
# empty, and an empty exit code compares equal to 0 - a failed catch-up would
# then be reported as a success.
$null = $catchupProcess.Handle
$catchupDeadline = (Get-Date).AddSeconds($CatchupTimeoutSeconds)
$lastProgress = Get-Date
$lastSize = -1
while (-not $catchupProcess.HasExited) {
    if ((Get-Date) -ge $catchupDeadline) {
        Log "catch-up overran $CatchupTimeoutSeconds s; killing pid $($catchupProcess.Id) with its children"
        & taskkill.exe /PID $catchupProcess.Id /T /F | Out-Null
        Log 'catch-up killed after timeout; the next hourly catch-up retries'
        exit 10
    }
    # Progress = the child wrote more output, or it is running a real
    # sub-process (a rebuilt nightly).  With neither signal the child is stuck
    # and the hourly slot must not be burned on it.
    $size = 0
    foreach ($f in @($catchupStdout, $catchupStderr)) {
        if (Test-Path $f) { $size += (Get-Item $f).Length }
    }
    $children = @(Get-CimInstance Win32_Process -Filter "ParentProcessId=$($catchupProcess.Id)" -ErrorAction SilentlyContinue)
    if ($size -ne $lastSize -or $children.Count -gt 0) {
        $lastProgress = Get-Date
        $lastSize = $size
    }
    elseif (((Get-Date) - $lastProgress).TotalSeconds -ge $CatchupStallSeconds) {
        Log "catch-up made no progress for $CatchupStallSeconds s; killing pid $($catchupProcess.Id) with its children"
        & taskkill.exe /PID $catchupProcess.Id /T /F | Out-Null
        Log 'catch-up killed after stall; the next hourly catch-up retries'
        exit 10
    }
    Start-Sleep -Seconds 15
}
$catchupProcess.WaitForExit()
$catchupExit = $catchupProcess.ExitCode
if ($null -eq $catchupExit) {
    Log 'catch-up exit code was not readable; treating the run as failed'
    exit 10
}
# Keep the canonical latest log readable by the same consumers as before.
$catchupOutput = ''
if (Test-Path $catchupStdout) {
    $catchupOutput = [System.IO.File]::ReadAllText($catchupStdout, [System.Text.Encoding]::UTF8)
}
if (-not [string]::IsNullOrWhiteSpace($catchupOutput)) {
    $catchupOutput | Tee-Object -FilePath (Join-Path $debug 'certification_catchup_latest.log')
}
Log "catch-up finished exit=$catchupExit stdout=$catchupStdout"
exit $catchupExit
