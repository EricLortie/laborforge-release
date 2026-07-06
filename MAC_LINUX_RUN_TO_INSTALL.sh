#!/usr/bin/env bash
# =============================================
# MAC_LINUX_RUN_TO_INSTALL.sh
#
# Run: ./MAC_LINUX_RUN_TO_INSTALL.sh
#  or: bash MAC_LINUX_RUN_TO_INSTALL.sh
#
# This script:
# 1. Checks if Docker is installed and running
# 2. Builds the LaborForge CLI (or downloads pre-built)
# 3. Launches the interactive chat-driven installer
# =============================================

set -e

# Colors
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
MAGENTA='\033[0;35m'
NC='\033[0m' # No Color
DIM='\033[2m'

# Functions
header() { echo -e "\n${CYAN}$1${NC}"; }
success() { echo -e "  ${GREEN}[OK]${NC} $1"; }
warn() { echo -e "  ${YELLOW}[!]${NC} $1"; }
error() { echo -e "  ${RED}[X]${NC} $1"; }
info() { echo -e "  $1"; }

# Get script directory
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

# Banner
clear
echo -e "${MAGENTA}"
cat << 'EOF'

  _        _    ____   ___  ____  _____ ___  ____   ____ _____
 | |      / \  | __ ) / _ \|  _ \|  ___/ _ \|  _ \ / ___| ____|
 | |     / _ \ |  _ \| | | | |_) | |_ | | | | |_) | |  _|  _|
 | |___ / ___ \| |_) | |_| |  _ <|  _|| |_| |  _ <| |_| | |___
 |_____/_/   \_\____/ \___/|_| \_\_|   \___/|_| \_\\____|_____|

EOF
echo -e "${NC}"
echo -e "${DIM}  Autonomous AI Ecosystem Platform"
echo -e "  =================================${NC}"
echo ""

# Check prerequisites
header "Checking prerequisites..."

# Check Docker
if command -v docker &> /dev/null; then
    if docker info &> /dev/null; then
        success "Docker is installed and running"
    else
        warn "Docker is installed but not running"
        info "Please start Docker and try again"

        # Try to start Docker on Mac
        if [[ "$OSTYPE" == "darwin"* ]]; then
            info "Attempting to start Docker Desktop..."
            open -a Docker 2>/dev/null || true
            info "Please wait for Docker to start, then run this script again"
        fi
        exit 1
    fi
else
    error "Docker is not installed"
    info "Please install Docker from: https://docker.com/get-started"
    exit 1
fi

# Determine binary name based on OS
CLI_NAME="laborforge"
if [[ "$OSTYPE" == "msys" ]] || [[ "$OSTYPE" == "cygwin" ]]; then
    CLI_NAME="laborforge.exe"
fi

# Blessed dev-build path — the same cli/laborforge[.exe] that `make -C cli local`,
# cli/LaborForge.bat, and the README cold-start all produce/run, so every entry
# point agrees on one binary (not the divergent cli/build/ release artifact).
CLI_PATH="$SCRIPT_DIR/cli/$CLI_NAME"

# Check if CLI binary exists
if [[ ! -f "$CLI_PATH" ]]; then
    header "Building LaborForge CLI..."

    # Check for Go
    if command -v go &> /dev/null; then
        info "Go found, building from source..."
        cd "$SCRIPT_DIR/cli"

        # Detect architecture
        GOOS=$(go env GOOS)
        GOARCH=$(go env GOARCH)
        info "Building for $GOOS/$GOARCH..."

        # Build to cli/laborforge (matches `make local`). Do NOT force CGO off —
        # native features (host stats) need it, and `make local` leaves CGO at
        # the host default.
        if go build -o "$CLI_NAME" ./cmd/laborforge; then
            success "CLI built successfully"
            chmod +x "$CLI_NAME"
        else
            error "Build failed"
            exit 1
        fi
        cd "$SCRIPT_DIR"
    else
        # Source-available checkout, not a binary-release channel — there is no
        # published pre-built download. Building needs Go.
        error "Go is required to build the LaborForge CLI, and it isn't installed."
        info "Install Go (1.24+) from https://go.dev/dl/ , then run this script again."
        exit 1
    fi
fi

# Prerequisites the reset needs (the CLI auto-handles api_keys.yaml + docker/.env,
# but the fully-local path also needs host Ollama). Surface it up front.
header "Before you pick a profile..."
info "The CLI auto-creates config/api_keys.yaml and docker/.env for you."
info "For the fully-local, zero-cost profile (local_ollama): install Ollama and pull the models first (one pull per model):"
for model in qwen3:8b qwen3:4b bge-m3 gemma3:4b; do
    info "  ollama pull $model"
done
info "Cloud profiles instead: put real keys in config/api_keys.yaml."
echo ""

# Run the CLI
header "Starting LaborForge..."
info "Launching interactive installer..."
echo ""

exec "$CLI_PATH"
