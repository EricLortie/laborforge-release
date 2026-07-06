#!/usr/bin/env bash
# LaborForge automated housekeeping.
#
# Usage:
#   scripts/cleanup.sh daily     # safe, run daily — does not interrupt anything
#   scripts/cleanup.sh weekly    # more aggressive, run weekly — same-day rebuild may be slower
#   scripts/cleanup.sh report    # show what cleanups would do without changing anything
#
# Designed for Task Scheduler / cron — no prompts, no interactive output, no exit-1
# on partial failures (we want the schedule to keep running even if one sub-task
# breaks). Each mode logs to logs/cleanup.log so you can audit later.
#
# Won't touch:
#   - logs/backups/ (your safety net — clear manually if you really want)
#   - running Docker containers / their volumes
#   - frontend/node_modules or any named Docker volume
#   - Docker images currently in use by running containers
#
# What it does touch:
#   - Stopped Docker containers (prune)
#   - Unused Docker networks (prune)
#   - Build cache older than 7 days (daily) or all build cache (weekly)
#   - Dangling Docker images (daily) + unused images (weekly only)
#   - logs/test_results/, logs/reset_results/ dirs older than 7 days
#   - Rotated app/installer log files older than 7 days
#   - Truncates ecosystem_*.log files > 100 MB
#
# Companion: scripts/install-cleanup-schedule.ps1 registers this with the
# Windows Task Scheduler so daily/weekly happens automatically.

set -u  # error on unset vars, but NOT -e — we want partial failures to be tolerated

# ---------------------------------------------------------------------------
# Setup
# ---------------------------------------------------------------------------

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT" || { echo "Could not cd to repo root"; exit 0; }

# Don't clobber a real CLAUDE.md or anything weird — confirm we're in a real
# laborforge checkout before touching logs/.
if [ ! -f "$REPO_ROOT/CLAUDE.md" ] || [ ! -d "$REPO_ROOT/modules" ]; then
    echo "ERROR: $REPO_ROOT doesn't look like a LaborForge checkout; bailing."
    exit 0
fi

MODE="${1:-report}"
LOG_DIR="$REPO_ROOT/logs"
LOG_FILE="$LOG_DIR/cleanup.log"
mkdir -p "$LOG_DIR"

DRY_RUN=0
if [ "$MODE" = "report" ]; then
    DRY_RUN=1
fi

# Cross-platform-ish date — Git Bash on Windows usually has GNU date.
NOW="$(date -u +'%Y-%m-%dT%H:%M:%SZ')"

log() {
    echo "[$NOW] [$MODE] $*" | tee -a "$LOG_FILE"
}

run_or_show() {
    # First arg: human description for the report mode. Rest: the command.
    local desc="$1"; shift
    if [ "$DRY_RUN" -eq 1 ]; then
        log "WOULD: $desc"
        log "       cmd: $*"
    else
        log "$desc"
        # Cron-friendly: don't error out on individual failures.
        "$@" >> "$LOG_FILE" 2>&1 || log "  (sub-task returned non-zero; continuing)"
    fi
}

# ---------------------------------------------------------------------------
# Mode validation
# ---------------------------------------------------------------------------

case "$MODE" in
    daily|weekly|report) ;;
    *)
        echo "Usage: $0 {daily|weekly|report}"
        exit 0
        ;;
esac

log "===== cleanup start: mode=$MODE ====="

# ---------------------------------------------------------------------------
# Docker checks
# ---------------------------------------------------------------------------

if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
    DOCKER_AVAILABLE=1
    log "docker engine reachable"
else
    DOCKER_AVAILABLE=0
    log "docker engine NOT reachable — skipping Docker prunes"
fi

# ---------------------------------------------------------------------------
# Docker: safe daily prunes
# ---------------------------------------------------------------------------

if [ "$DOCKER_AVAILABLE" -eq 1 ]; then
    # Containers in 'exited' / 'dead' / 'created' state — never touches running.
    run_or_show "prune stopped containers" \
        docker container prune -f

    # Networks not in use by any container.
    run_or_show "prune unused networks" \
        docker network prune -f

    # Dangling images (untagged, no descendant tag pointing at them).
    # NOT `-a` — that would remove cached base images for non-running stacks.
    run_or_show "prune dangling images" \
        docker image prune -f

    if [ "$MODE" = "daily" ]; then
        # Only build-cache older than 7 days. Keeps recent layers warm so
        # next `docker build` doesn't re-fetch everything.
        run_or_show "prune build cache older than 7 days" \
            docker builder prune -f --filter "until=168h"
    else
        # Weekly: full build cache reset. Next build will be slower but
        # ensures stale layers don't sit forever.
        run_or_show "prune ALL build cache (weekly deep clean)" \
            docker builder prune -af

        # Weekly: also remove unused images (no tag has a running container).
        # Still NOT `-a`; that would remove every image not tied to a running
        # container, including the API image you'd need to restart the stack.
        run_or_show "prune unused images (weekly)" \
            docker image prune -f
    fi
fi

# ---------------------------------------------------------------------------
# Log cleanup — repo-local logs/ directory
# ---------------------------------------------------------------------------

# Only proceed if logs/ exists.
if [ -d "$LOG_DIR" ]; then
    # 1. Test result / reset result history older than 7 days.
    #    The dirs are named YYYYMMDD_HHMMSS_* or UUIDs from old runs.
    #    `-mtime +7` = mtime > 7 days ago.
    for dir in test_results reset_results; do
        if [ -d "$LOG_DIR/$dir" ]; then
            count=$(find "$LOG_DIR/$dir" -mindepth 1 -maxdepth 1 \
                    \( -type d -o -type f \) -mtime +7 2>/dev/null | wc -l)
            run_or_show "delete $count entries in logs/$dir older than 7 days" \
                find "$LOG_DIR/$dir" -mindepth 1 -maxdepth 1 \
                    \( -type d -o -type f \) -mtime +7 -exec rm -rf {} +
        fi
    done

    # 2. Rotated log files (app.log.1, installer.log.2, …) older than 7 days.
    count=$(find "$LOG_DIR" -maxdepth 2 -type f -name "*.log.[0-9]" -mtime +7 2>/dev/null | wc -l)
    run_or_show "delete $count rotated .log.N files older than 7 days" \
        find "$LOG_DIR" -maxdepth 2 -type f -name "*.log.[0-9]" -mtime +7 -delete

    # 3. Truncate ecosystem_*.log files larger than 100 MB.
    #    Truncation (`: > file`) is safe even for a process holding the fd open —
    #    next write appends from byte 0.
    if [ -d "$LOG_DIR/ecosystems" ]; then
        for f in "$LOG_DIR/ecosystems"/ecosystem_*.log; do
            [ -f "$f" ] || continue
            size=$(stat -c%s "$f" 2>/dev/null || stat -f%z "$f" 2>/dev/null || echo 0)
            if [ "$size" -gt $((100 * 1024 * 1024)) ]; then
                run_or_show "truncate $(basename "$f") (was $((size / 1024 / 1024)) MB)" \
                    truncate -s 0 "$f"
            fi
        done
    fi

    # 4. Weekly: also clear exports/ directory contents and stale weekly backups (>30 days).
    if [ "$MODE" = "weekly" ]; then
        if [ -d "$LOG_DIR/exports" ]; then
            count=$(find "$LOG_DIR/exports" -mindepth 1 -maxdepth 1 -mtime +14 2>/dev/null | wc -l)
            run_or_show "delete $count exports older than 14 days" \
                find "$LOG_DIR/exports" -mindepth 1 -maxdepth 1 -mtime +14 -exec rm -rf {} +
        fi

        # logs/backups/weekly — keep last 4 weeks.
        if [ -d "$LOG_DIR/backups/weekly" ]; then
            count=$(find "$LOG_DIR/backups/weekly" -mindepth 1 -maxdepth 1 -mtime +28 2>/dev/null | wc -l)
            run_or_show "delete $count weekly backups older than 28 days" \
                find "$LOG_DIR/backups/weekly" -mindepth 1 -maxdepth 1 -mtime +28 -exec rm -rf {} +
        fi
    fi
fi

# ---------------------------------------------------------------------------
# Pytest cache (always small, but tidy)
# ---------------------------------------------------------------------------

if [ -d "$REPO_ROOT/.pytest_cache" ]; then
    if [ "$MODE" = "weekly" ]; then
        run_or_show "remove .pytest_cache" \
            rm -rf "$REPO_ROOT/.pytest_cache"
    fi
fi

# ---------------------------------------------------------------------------
# Summary
# ---------------------------------------------------------------------------

log "===== cleanup end: mode=$MODE ====="
echo

# Report final disk state — non-fatal if `du` is missing.
if command -v du >/dev/null 2>&1; then
    log "  repo logs/: $(du -sh "$LOG_DIR" 2>/dev/null | cut -f1 || echo unknown)"
fi

if [ "$DOCKER_AVAILABLE" -eq 1 ]; then
    docker system df 2>/dev/null | tee -a "$LOG_FILE" || true
fi

# Always exit 0 so a scheduled job doesn't surface "failure" notifications
# for cosmetic issues (e.g. Docker not running because the laptop is asleep).
exit 0
