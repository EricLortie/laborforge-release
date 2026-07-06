#!/bin/bash
# Celery Beat Startup Script
# Ensures fresh schedule on every start to prevent stale task issues

set -e

echo "[CELERY-BEAT] Starting with fresh schedule..."

# Remove stale schedule file to force rebuild from code
# This ensures any new tasks in celery_app.py beat_schedule are picked up
SCHEDULE_FILE="/app/celerybeat-schedule"
if [ -f "$SCHEDULE_FILE" ]; then
    echo "[CELERY-BEAT] Removing stale schedule file: $SCHEDULE_FILE"
    rm -f "$SCHEDULE_FILE"
fi

# Also check for .db extension variant
if [ -f "${SCHEDULE_FILE}.db" ]; then
    echo "[CELERY-BEAT] Removing stale schedule db: ${SCHEDULE_FILE}.db"
    rm -f "${SCHEDULE_FILE}.db"
fi

echo "[CELERY-BEAT] Schedule cleared. Starting celery beat..."

# Start celery beat with the app
exec celery -A modules.celery_app beat --loglevel=info
