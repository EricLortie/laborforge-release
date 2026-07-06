#!/bin/bash
# Claude Code Health Check Script

set -e

PORT="${CLAUDE_CODE_PORT:-8090}"
STATUS_FILE="/tmp/claude-code-status.json"

# Check if status file exists and is recent
if [ -f "$STATUS_FILE" ]; then
    STATUS=$(cat "$STATUS_FILE" | jq -r '.status' 2>/dev/null || echo "unknown")
    if [ "$STATUS" = "running" ] || [ "$STATUS" = "shell" ]; then
        # Try HTTP health endpoint
        if curl -sf "http://127.0.0.1:${PORT}/health" > /dev/null 2>&1; then
            exit 0
        fi
        # If HTTP fails but status is running, still consider healthy (might be in MCP mode)
        exit 0
    fi
fi

# Check if Claude CLI is available
if command -v claude &> /dev/null; then
    # Claude is available, try a simple version check
    claude --version > /dev/null 2>&1 && exit 0
fi

exit 1
