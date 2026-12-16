# Keep a developer's copy of Afterword, run from this git checkout, up to date with origin/main.
#
#     powershell -ExecutionPolicy Bypass -File scripts\follow_main.ps1              check once, now
#     powershell -ExecutionPolicy Bypass -File scripts\follow_main.ps1 -Install     every 10 minutes, from Task Scheduler
#     powershell -ExecutionPolicy Bypass -File scripts\follow_main.ps1 -Uninstall   stop doing that
#
# For the developer's own computer only: installed copies update from release zips (app/updates.py).
#
# Each check, when origin/main has commits this folder lacks:
# 1. It goes ahead only if the folder is on main, has no commits of its own, and no file main changes is
#    edited or untracked here (other sessions work in this folder; their edits are never touched).
# 2. A running Afterword is asked to quit if idle (scripts/ask_running_app.py). It quits only when no
#    recording, processing or AI work would be cut short, no dialog is open and its window is not the
#    one in use. Otherwise this check gives up and the next one tries again.
# 3. The folder is fast-forwarded to origin/main, and the libraries synced if uv.lock changed.
# 4. Afterword is started again as it was: window shown, or in the tray. One that was not running stays so.
# What it does is written to follow-main.log in Afterword's data folder.

param(
    [switch]$Install,
    [switch]$Uninstall,
    [int]$Minutes = 10
)

$ErrorActionPreference = "Stop"
$repo = Split-Path $PSScriptRoot -Parent
$taskName = "Afterword follow main"
$dataDir = if ($env:AFTERWORD_DATA) { $env:AFTERWORD_DATA } else { Join-Path $env:LOCALAPPDATA "Afterword" }
$logFile = Join-Path $dataDir "follow-main.log"

function Write-Log([string]$Text) {
    New-Item -ItemType Directory -Force $dataDir | Out-Null
    $line = "{0}  {1}" -f (Get-Date -Format "yyyy-MM-dd HH:mm:ss"), $Text
    Add-Content -Path $logFile -Value $line -Encoding UTF8
    $line
    $lines = @(Get-Content $logFile -Encoding UTF8)
    if ($lines.Count -gt 1000) { Set-Content -Path $logFile -Value $lines[-500..-1] -Encoding UTF8 }
}

if ($Uninstall) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false -ErrorAction SilentlyContinue
    Write-Log "Stopped following main: the scheduled task is removed."
    return
}

if ($Install) {
    $script = Join-Path $PSScriptRoot "follow_main.ps1"
    # conhost --headless runs PowerShell without a window flashing up every few minutes.
    $action = New-ScheduledTaskAction -Execute "conhost.exe" -WorkingDirectory $repo `
        -Argument "--headless powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File `"$script`""
    $trigger = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes $Minutes)
    $settings = New-ScheduledTaskSettingsSet -MultipleInstances IgnoreNew -StartWhenAvailable `
        -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Minutes 30)
    $principal = New-ScheduledTaskPrincipal -UserId ([Security.Principal.WindowsIdentity]::GetCurrent().Name) -LogonType Interactive -RunLevel Limited
    Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $trigger -Settings $settings -Principal $principal `
        -Description "Keeps the Afterword in $repo up to date with origin/main (scripts\follow_main.ps1)." -Force | Out-Null
    Write-Log "Following main every $Minutes minutes for $repo."
    return
}

Set-Location $repo
# git writes progress and hints on the error stream, which Windows PowerShell would treat as a failure.
$ErrorActionPreference = "Continue"
function Invoke-Git { $out = & git @args 2>&1; $script:gitOk = $LASTEXITCODE -eq 0; return $out }

$branch = (Invoke-Git symbolic-ref --short HEAD) -join ""
if ($branch -ne "main") { Write-Log "Skipped: this folder is on '$branch', not main."; return }
Invoke-Git fetch --quiet origin | Out-Null
if (-not $gitOk) { Write-Log "Skipped: could not fetch from GitHub."; return }
$here = ((Invoke-Git rev-parse HEAD) -join "").Trim()
$there = ((Invoke-Git rev-parse origin/main) -join "").Trim()
if ($here -eq $there) { return }  # up to date: nothing to log
Invoke-Git merge-base --is-ancestor HEAD origin/main | Out-Null
if (-not $gitOk) { Write-Log "Skipped: this folder's main has commits that origin/main lacks."; return }

# A file main changes that is edited or untracked here would stop the fast-forward: wait for its owner.
$changing = @(Invoke-Git diff --name-only HEAD origin/main)
$dirty = @(Invoke-Git status --porcelain --untracked-files=all | ForEach-Object { "$_".Substring(3).Trim('"') })
$blocking = @($changing | Where-Object { $dirty -contains $_ })
if ($blocking) { Write-Log ("Waiting: edited here and changed on main: " + ($blocking -join ", ")); return }

$python = Join-Path $repo ".venv\Scripts\python.exe"
$running = @(Get-CimInstance Win32_Process -Filter "Name = 'Afterword.exe' OR Name = 'pythonw.exe'" |
    Where-Object { $_.CommandLine -like "*app.main*" -and $_.ExecutablePath -like "$repo\.venv\*" })
$shown = $false
if ($running) {
    $shown = @($running | Where-Object { (Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue).MainWindowHandle -ne 0 }).Count -gt 0
    & $python (Join-Path $PSScriptRoot "ask_running_app.py") quit-if-idle 2>&1 | Out-Null
    $deadline = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $deadline -and @($running | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })) {
        Start-Sleep -Seconds 2
    }
    if (@($running | Where-Object { Get-Process -Id $_.ProcessId -ErrorAction SilentlyContinue })) {
        Write-Log "Waiting: Afterword is busy or in use, so it was left running."
        return
    }
}

$lockBefore = ((Invoke-Git rev-parse HEAD:uv.lock) -join "").Trim()
$merged = Invoke-Git merge --ff-only --quiet origin/main
if ($gitOk) {
    $lockAfter = ((Invoke-Git rev-parse HEAD:uv.lock) -join "").Trim()
    $titles = @(Invoke-Git log --first-parent --format=%s "$here..HEAD")
    Write-Log ("Updated to " + $there.Substring(0, 7) + ": " + ($titles -join "; "))
    if ($lockAfter -ne $lockBefore) {
        # --inexact keeps packages other sessions added to this shared venv.
        $sync = & py -3.12 -m uv sync --frozen --inexact 2>&1
        if ($LASTEXITCODE -eq 0) { Write-Log "Libraries synced to the new uv.lock." }
        else { Write-Log ("Library sync failed: " + (($sync | Select-Object -Last 3) -join " ")) }
    }
} else {
    Write-Log ("Fast-forward failed: " + (($merged | Select-Object -Last 3) -join " "))
}

if ($running) {
    $arguments = @("-X", "utf8", "-m", "app.main")
    if (-not $shown) { $arguments += "--tray" }
    Start-Process -FilePath (Join-Path $repo ".venv\Scripts\Afterword.exe") -ArgumentList $arguments -WorkingDirectory $repo
    Write-Log ("Afterword started again" + $(if ($shown) { "." } else { ", in the tray." }))
}
