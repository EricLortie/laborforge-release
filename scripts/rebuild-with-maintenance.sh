#!/bin/bash
# Rebuild containers with automatic maintenance mode
#
# This script:
# 1. Enables maintenance mode
# 2. Rebuilds specified containers (or all if none specified)
# 3. Restarts the containers
# 4. Waits for API health
# 5. Disables maintenance mode
#
# Usage:
#   ./scripts/rebuild-with-maintenance.sh           # Rebuild all
#   ./scripts/rebuild-with-maintenance.sh api       # Rebuild only API
#   ./scripts/rebuild-with-maintenance.sh api worker  # Rebuild API and worker

set -e

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
NC='\033[0m'

# Configuration
COMPOSE_FILE="${PROJECT_ROOT}/docker/docker-compose.dev.yml"
# Use bare localhost (not laborforge.localhost): this script runs on the HOST,
# where the system resolver does not special-case *.localhost the way browsers
# do (RFC 6761 is a browser-layer behaviour). `localhost` always resolves, the
# nginx :443 block is the default server so any Host routes to it, and the dev
# cert's SAN includes localhost (curl uses -k below regardless).
HEALTH_CHECK_URL="https://localhost/api/health"
HEALTH_CHECK_TIMEOUT=120  # seconds
HEALTH_CHECK_INTERVAL=3   # seconds

echo -e "${BLUE}========================================${NC}"
echo -e "${BLUE} LaborForge Rebuild with Maintenance   ${NC}"
echo -e "${BLUE}========================================${NC}"
echo ""

# Step 1: Enable maintenance mode
echo -e "${YELLOW}[1/5] Enabling maintenance mode...${NC}"
"${SCRIPT_DIR}/maintenance.sh" enable
echo ""

# Step 2: Rebuild containers
echo -e "${YELLOW}[2/5] Rebuilding containers...${NC}"
if [ $# -eq 0 ]; then
    echo "Rebuilding all containers..."
    docker compose -f "$COMPOSE_FILE" build --no-cache
else
    echo "Rebuilding: $*"
    docker compose -f "$COMPOSE_FILE" build --no-cache "$@"
fi
echo ""

# Step 3: Restart containers
echo -e "${YELLOW}[3/5] Restarting containers...${NC}"
if [ $# -eq 0 ]; then
    docker compose -f "$COMPOSE_FILE" up -d
else
    docker compose -f "$COMPOSE_FILE" up -d "$@"
fi
echo ""

# Step 4: Wait for API health
echo -e "${YELLOW}[4/5] Waiting for API health...${NC}"
elapsed=0
healthy=false

while [ $elapsed -lt $HEALTH_CHECK_TIMEOUT ]; do
    # Use curl with insecure flag for self-signed cert
    if curl -sf -k "$HEALTH_CHECK_URL" > /dev/null 2>&1; then
        healthy=true
        break
    fi

    printf "  Waiting... (%d/%d seconds)\r" $elapsed $HEALTH_CHECK_TIMEOUT
    sleep $HEALTH_CHECK_INTERVAL
    elapsed=$((elapsed + HEALTH_CHECK_INTERVAL))
done

echo ""
if [ "$healthy" = true ]; then
    echo -e "${GREEN}  API is healthy!${NC}"
else
    echo -e "${RED}  Warning: API did not become healthy within ${HEALTH_CHECK_TIMEOUT}s${NC}"
    echo -e "${RED}  Disabling maintenance mode anyway...${NC}"
fi
echo ""

# Step 5: Disable maintenance mode
echo -e "${YELLOW}[5/5] Disabling maintenance mode...${NC}"
"${SCRIPT_DIR}/maintenance.sh" disable
echo ""

echo -e "${BLUE}========================================${NC}"
if [ "$healthy" = true ]; then
    echo -e "${GREEN}  Rebuild complete!${NC}"
else
    echo -e "${YELLOW}  Rebuild complete (with warnings)${NC}"
fi
echo -e "${BLUE}========================================${NC}"
