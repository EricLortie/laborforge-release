#requires -Version 5.1
<#
.SYNOPSIS
    Register LaborForge cleanup script with Windows Task Scheduler.

.DESCRIPTION
    Schedules scripts/cleanup.sh to run automatically:
      - "LaborForge Daily Cleanup"   — every day at 02:00 local time, mode=daily
      - "LaborForge Weekly Cleanup"  — every Sunday at 03:00 local time, mode=weekly

    Both tasks run as the current user via Git Bash. Output goes to
    logs/cleanup.log. The script is safe to re-run — existing tasks with
    the same name are replaced.

.PARAMETER GitBashPath
    Path to bash.exe. Defaults to "C:\Program Files\Git\bin\bash.exe".

.PARAMETER RepoPath
    Absolute path to the LaborForge repo. Defaults to the parent of this
    script's directory (i.e. assumes this script lives in <repo>/scripts/).

.PARAMETER DailyTime
    Local time for the daily task. Default: 02:00.

.PARAMETER WeeklyDay
    Day of week for the weekly task. Default: Sunday.

.PARAMETER WeeklyTime
    Local time for the weekly task. Default: 03:00.

.EXAMPLE
    .\scripts\install-cleanup-schedule.ps1

.EXAMPLE
    # Custom Git Bash path + non-default times
    .\scripts\install-cleanup-schedule.ps1 `
        -GitBashPath "D:\Tools\Git\bin\bash.exe" `
        -DailyTime 03:30 -WeeklyTime 04:30

.NOTES
    To remove the tasks later:
        .\scripts\install-cleanup-schedule.ps1 -Uninstall
#>

[CmdletBinding()]
param(
    [string] $GitBashPath = "C:\Program Files\Git\bin\bash.exe",
    [string] $RepoPath    = (Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)),
    [string] $DailyTime   = "02:00",
    [ValidateSet("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday")]
    [string] $WeeklyDay   = "Sunday",
    [string] $WeeklyTime  = "03:00",
    [switch] $Uninstall
)

$ErrorActionPreference = "Stop"

# ---------------------------------------------------------------------------
# Sanity checks
# ---------------------------------------------------------------------------

$dailyTaskName  = "LaborForge Daily Cleanup"
$weeklyTaskName = "LaborForge Weekly Cleanup"

function Remove-IfPresent {
    param([string] $Name)
    $existing = Get-ScheduledTask -TaskName $Name -ErrorAction SilentlyContinue
    if ($existing) {
        Write-Host "Removing existing scheduled task: $Name" -ForegroundColor Yellow
        Unregister-ScheduledTask -TaskName $Name -Confirm:$false
    }
}

if ($Uninstall) {
    Remove-IfPresent -Name $dailyTaskName
    Remove-IfPresent -Name $weeklyTaskName
    Write-Host "Uninstall complete." -ForegroundColor Green
    return
}

# Verify Git Bash is reachable.
if (-not (Test-Path -LiteralPath $GitBashPath)) {
    throw "bash.exe not found at $GitBashPath. Install Git for Windows or pass -GitBashPath."
}

# Verify the cleanup script is present.
$cleanupScript = Join-Path $RepoPath "scripts/cleanup.sh"
if (-not (Test-Path -LiteralPath $cleanupScript)) {
    throw "Cleanup script not found at $cleanupScript. Make sure -RepoPath is the laborforge repo root."
}

# Verify we're really in a LaborForge checkout (look for CLAUDE.md + modules/).
if (-not (Test-Path -LiteralPath (Join-Path $RepoPath "CLAUDE.md"))) {
    throw "$RepoPath doesn't look like a LaborForge checkout (no CLAUDE.md). Use -RepoPath to point at the right directory."
}

# ---------------------------------------------------------------------------
# Build the bash invocation
# ---------------------------------------------------------------------------

# We invoke bash with -lc so it inherits PATH from the user's profile (so
# `docker`, `git`, etc. resolve). The script changes to RepoPath itself.
$bashCommand = @{
    daily  = "cd '$RepoPath' && bash scripts/cleanup.sh daily"
    weekly = "cd '$RepoPath' && bash scripts/cleanup.sh weekly"
}

function Register-Cleanup {
    param(
        [string] $Name,
        [string] $Mode,
        [Microsoft.PowerShell.Cmdletization.GeneratedTypes.CimCmdlets.CimInstance] $Trigger
    )

    $argList = "-lc `"$($bashCommand[$Mode])`""
    $action = New-ScheduledTaskAction -Execute $GitBashPath -Argument $argList

    # Settings: don't run if on battery (avoids surprising the laptop),
    # run as soon as possible if missed, allow up to 1 hour to complete.
    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries:$false `
        -DontStopIfGoingOnBatteries:$false `
        -StartWhenAvailable `
        -ExecutionTimeLimit (New-TimeSpan -Hours 1) `
        -Compatibility Win8

    $principal = New-ScheduledTaskPrincipal `
        -UserId ($env:USERNAME) `
        -LogonType Interactive `
        -RunLevel Limited

    Remove-IfPresent -Name $Name

    Register-ScheduledTask `
        -TaskName $Name `
        -Description "Run $Mode LaborForge housekeeping (docker prune + log rotation). See scripts/cleanup.sh." `
        -Action $action `
        -Trigger $Trigger `
        -Settings $settings `
        -Principal $principal | Out-Null

    Write-Host "Registered: $Name" -ForegroundColor Green
}

# ---------------------------------------------------------------------------
# Triggers
# ---------------------------------------------------------------------------

$dailyTrigger  = New-ScheduledTaskTrigger -Daily -At $DailyTime
$weeklyTrigger = New-ScheduledTaskTrigger -Weekly -DaysOfWeek $WeeklyDay -At $WeeklyTime

Register-Cleanup -Name $dailyTaskName  -Mode "daily"  -Trigger $dailyTrigger
Register-Cleanup -Name $weeklyTaskName -Mode "weekly" -Trigger $weeklyTrigger

Write-Host ""
Write-Host "Done. To verify:" -ForegroundColor Cyan
Write-Host "  Get-ScheduledTask -TaskName 'LaborForge*'"
Write-Host "  Get-ScheduledTaskInfo -TaskName 'LaborForge Daily Cleanup'"
Write-Host ""
Write-Host "To trigger a run right now (sanity check):" -ForegroundColor Cyan
Write-Host "  Start-ScheduledTask -TaskName 'LaborForge Daily Cleanup'"
Write-Host ""
Write-Host "Cleanup log will be appended to:" -ForegroundColor Cyan
Write-Host "  $RepoPath\logs\cleanup.log"
