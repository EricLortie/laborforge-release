# Automated cleanup

Two scripts that keep local Docker + log dir from filling C:.

| File | Purpose |
|---|---|
| `scripts/cleanup.sh` | Bash script that does the work. Modes: `daily`, `weekly`, `report`. |
| `scripts/install-cleanup-schedule.ps1` | PowerShell installer that registers it with Windows Task Scheduler. |

## What it cleans

| Resource | Daily | Weekly | Notes |
|---|---|---|---|
| Stopped Docker containers | ✓ | ✓ | `docker container prune -f` |
| Unused Docker networks | ✓ | ✓ | `docker network prune -f` |
| Dangling Docker images | ✓ | ✓ | `docker image prune -f` (without `-a`) |
| Build cache > 7 days | ✓ | — | `docker builder prune --filter "until=168h"` |
| Build cache ALL | — | ✓ | `docker builder prune -af` |
| Unused (non-dangling) images | — | ✓ | `docker image prune -f` |
| `logs/test_results`, `logs/reset_results` > 7 days | ✓ | ✓ | per-dir `rm -rf` |
| Rotated `*.log.N` files > 7 days | ✓ | ✓ | `find -delete` |
| `logs/ecosystems/*.log` if > 100 MB | ✓ | ✓ | `truncate -s 0` |
| `logs/exports/*` > 14 days | — | ✓ | per-entry `rm -rf` |
| `logs/backups/weekly/*` > 28 days | — | ✓ | per-entry `rm -rf` |
| `.pytest_cache` | — | ✓ | full wipe |

## What it never touches

- Running containers / their data
- Named Docker volumes (`postgres_data`, `redis_data`, `chroma_data`, `frontend_node_modules`)
- `logs/backups/daily` (your safety net — clear by hand if you really mean it)
- `logs/app.log` (live), `logs/installer.log` (live), `logs/security_audit.log` (live)

## Important caveat about reclaimed space

Docker on Windows runs in a WSL VHD at
`%LOCALAPPDATA%\Docker\wsl\disk\docker_data.vhdx`. The VHD is
thin-provisioned: when these scripts free space *inside* it, the file
on C: **does not shrink**. To return space to C:, you have to compact
the VHD manually:

```powershell
# In an elevated PowerShell window — Docker Desktop must be Quit first.
wsl --shutdown
diskpart
# Inside diskpart:
select vdisk file="C:\Users\<you>\AppData\Local\Docker\wsl\disk\docker_data.vhdx"
attach vdisk readonly
compact vdisk
detach vdisk
exit
# Then restart Docker Desktop.
```

This is intentionally NOT automated — it requires quitting Docker
Desktop, which interrupts whatever you're doing. Run it monthly or
when C: gets uncomfortably full.

## Install

```powershell
# From the repo root, in PowerShell (elevation NOT required):
.\scripts\install-cleanup-schedule.ps1
```

Registers two Task Scheduler entries:

| Name | Schedule | Mode |
|---|---|---|
| `LaborForge Daily Cleanup` | 02:00 local, every day | `daily` |
| `LaborForge Weekly Cleanup` | 03:00 local, every Sunday | `weekly` |

Both tasks:
- Run as your interactive user (`-RunLevel Limited`)
- **Do not run on battery power** — avoids surprising the laptop
- Run as soon as possible if the schedule fires while the machine is asleep
- Have a 1-hour execution cap
- Append output to `logs/cleanup.log`

### Customizing the schedule

```powershell
.\scripts\install-cleanup-schedule.ps1 -DailyTime 04:00 -WeeklyTime 05:00 -WeeklyDay Saturday
```

### Verifying it's installed

```powershell
Get-ScheduledTask -TaskName "LaborForge*"
Get-ScheduledTaskInfo -TaskName "LaborForge Daily Cleanup"
```

### Triggering a run right now

```powershell
Start-ScheduledTask -TaskName "LaborForge Daily Cleanup"
# Tail the log:
Get-Content logs\cleanup.log -Wait
```

### Uninstall

```powershell
.\scripts\install-cleanup-schedule.ps1 -Uninstall
```

## Running the bash script directly

```bash
# Preview what daily mode WOULD do (no changes)
bash scripts/cleanup.sh report

# Actually run daily mode
bash scripts/cleanup.sh daily

# Weekly (more aggressive)
bash scripts/cleanup.sh weekly
```

The script always exits 0 (so scheduled jobs don't surface false failures
when e.g. Docker isn't running because the laptop just woke up). Real
errors are logged to `logs/cleanup.log`.
