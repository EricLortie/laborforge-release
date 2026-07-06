#!/bin/bash
# Maintenance mode control script for LaborForge
#
# Usage:
#   ./scripts/maintenance.sh enable   - Enable maintenance mode
#   ./scripts/maintenance.sh disable  - Disable maintenance mode
#   ./scripts/maintenance.sh status   - Check current status
#
# This script manages the maintenance mode flag in the nginx/web container.
# When enabled, nginx returns a maintenance page for all requests.
#
# Works with both dev (laborforge-dev-nginx-1) and prod (laborforge-web-1) containers.
# Auto-detects which environment is running.

set -e

# Configuration
FLAG_FILE="/etc/nginx/maintenance_state/maintenance_enabled"

# Auto-detect container if not specified
detect_container() {
    if [ -n "${LABORFORGE_NGINX_CONTAINER:-}" ]; then
        echo "$LABORFORGE_NGINX_CONTAINER"
        return
    fi

    # Check prod containers first
    for c in laborforge-web-1 laborforge-nginx-1; do
        if docker ps --format '{{.Names}}' | grep -q "^${c}$"; then
            echo "$c"
            return
        fi
    done

    # Check dev containers
    for c in laborforge-dev-nginx-1 laborforge-dev-web-1; do
        if docker ps --format '{{.Names}}' | grep -q "^${c}$"; then
            echo "$c"
            return
        fi
    done

    # Default fallback
    echo "laborforge-web-1"
}

CONTAINER=$(detect_container)

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
NC='\033[0m' # No Color

# Check if docker is available
if ! command -v docker &> /dev/null; then
    echo -e "${RED}Error: docker command not found${NC}"
    exit 1
fi

# Check if container is running
check_container() {
    if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER}$"; then
        echo -e "${RED}Error: Container '${CONTAINER}' is not running${NC}"
        echo "Start the dev environment first: docker compose -f docker/docker-compose.dev.yml up -d"
        exit 1
    fi
}

enable_maintenance() {
    check_container
    echo -e "${YELLOW}Enabling maintenance mode...${NC}"

    # Create the maintenance flag file
    docker exec "$CONTAINER" touch "$FLAG_FILE"

    # Reload nginx to pick up the change
    docker exec "$CONTAINER" nginx -s reload 2>/dev/null || true

    echo -e "${GREEN}✓ Maintenance mode enabled${NC}"
    echo ""
    echo "Users will now see the maintenance page."
    echo "API calls will receive a 503 JSON response."
    echo ""
    echo "To disable: ./scripts/maintenance.sh disable"
}

disable_maintenance() {
    check_container
    echo -e "${YELLOW}Disabling maintenance mode...${NC}"

    # Remove the maintenance flag file
    docker exec "$CONTAINER" rm -f "$FLAG_FILE"

    # Reload nginx to pick up the change
    docker exec "$CONTAINER" nginx -s reload 2>/dev/null || true

    echo -e "${GREEN}✓ Maintenance mode disabled${NC}"
    echo ""
    echo "Normal operation resumed."
}

check_status() {
    check_container

    if docker exec "$CONTAINER" test -f "$FLAG_FILE" 2>/dev/null; then
        echo -e "${YELLOW}Maintenance mode: ENABLED${NC}"
        echo ""
        echo "Users are seeing the maintenance page."
        echo "API calls are receiving 503 responses."
        return 0
    else
        echo -e "${GREEN}Maintenance mode: DISABLED${NC}"
        echo ""
        echo "Normal operation is active."
        return 1
    fi
}

# Main command handler
case "${1:-}" in
    enable|on)
        enable_maintenance
        ;;
    disable|off)
        disable_maintenance
        ;;
    status|check)
        check_status
        ;;
    *)
        echo "LaborForge Maintenance Mode Control"
        echo ""
        echo "Usage: $0 {enable|disable|status}"
        echo ""
        echo "Commands:"
        echo "  enable   - Enable maintenance mode (show maintenance page)"
        echo "  disable  - Disable maintenance mode (resume normal operation)"
        echo "  status   - Check current maintenance mode status"
        echo ""
        echo "Environment Variables:"
        echo "  LABORFORGE_NGINX_CONTAINER - Override nginx/web container name"
        echo "                               Auto-detects: laborforge-web-1 (prod)"
        echo "                                             laborforge-dev-nginx-1 (dev)"
        echo ""
        echo "Alternative (via CLI tool):"
        echo "  ./cli/laborforge tools run maintenance_mode mode=enable"
        echo "  ./cli/laborforge tools run maintenance_mode mode=disable"
        echo "  ./cli/laborforge tools run maintenance_mode mode=status"
        exit 1
        ;;
esac
