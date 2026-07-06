# =============================================
# WINDOWS_CLICK_TO_INSTALL.ps1
#
# Double-click WINDOWS_CLICK_TO_INSTALL.bat
# or run: powershell -ExecutionPolicy Bypass -File WINDOWS_CLICK_TO_INSTALL.ps1
#
# This script:
# 1. Checks if Docker is installed and running
# 2. Builds the LaborForge CLI (or downloads pre-built)
# 3. Launches the interactive chat-driven installer
# =============================================

$ErrorActionPreference = "Stop"

# Colors for output
function Write-Header { param($msg) Write-Host "`n$msg" -ForegroundColor Cyan }
function Write-Success { param($msg) Write-Host "  [OK] $msg" -ForegroundColor Green }
function Write-Warning { param($msg) Write-Host "  [!] $msg" -ForegroundColor Yellow }
function Write-Error { param($msg) Write-Host "  [X] $msg" -ForegroundColor Red }
function Write-Info { param($msg) Write-Host "  $msg" -ForegroundColor White }

Clear-Host
Write-Host @"

  _        _    ____   ___  ____  _____ ___  ____   ____ _____
 | |      / \  | __ ) / _ \|  _ \|  ___/ _ \|  _ \ / ___| ____|
 | |     / _ \ |  _ \| | | | |_) | |_ | | | | |_) | |  _|  _|
 | |___ / ___ \| |_) | |_| |  _ <|  _|| |_| |  _ <| |_| | |___
 |_____/_/   \_\____/ \___/|_| \_\_|   \___/|_| \_\\____|_____|

"@ -ForegroundColor Magenta

Write-Host "  Autonomous AI Ecosystem Platform" -ForegroundColor DarkGray
Write-Host "  =================================" -ForegroundColor DarkGray
Write-Host ""

# Check prerequisites
Write-Header "Checking prerequisites..."

# Check Docker
$dockerInstalled = $null -ne (Get-Command docker -ErrorAction SilentlyContinue)
if ($dockerInstalled) {
    $dockerRunning = (docker info 2>$null) -ne $null
    if ($dockerRunning) {
        Write-Success "Docker is installed and running"
    } else {
        Write-Warning "Docker is installed but not running"
        Write-Info "Please start Docker Desktop and try again"
        Read-Host "Press Enter to exit"
        exit 1
    }
} else {
    Write-Error "Docker is not installed"
    Write-Info "Please install Docker Desktop from: https://docker.com/get-started"
    Read-Host "Press Enter to exit"
    exit 1
}

# Check if CLI binary exists. This is the blessed dev-build path - the same
# cli\laborforge.exe that 'make -C cli local', cli\LaborForge.bat, and the
# README cold-start all produce/run, so every entry point agrees on one binary.
$cliPath = Join-Path $PSScriptRoot "cli\laborforge.exe"
$cliExists = Test-Path $cliPath

if (-not $cliExists) {
    Write-Header "Building LaborForge CLI..."

    # Check for Go
    $goInstalled = $null -ne (Get-Command go -ErrorAction SilentlyContinue)

    if ($goInstalled) {
        Write-Info "Go found, building from source..."
        Push-Location (Join-Path $PSScriptRoot "cli")

        # Build to cli\laborforge.exe (matches 'make local' / cli\LaborForge.bat).
        # Do NOT force CGO off - native features (host stats, screenshot) need it,
        # and 'make local' leaves CGO at the host default.
        go build -o "laborforge.exe" "./cmd/laborforge"

        if ($LASTEXITCODE -eq 0) {
            Write-Success "CLI built successfully"
        } else {
            Write-Error "Build failed"
            Pop-Location
            Read-Host "Press Enter to exit"
            exit 1
        }
        Pop-Location
    } else {
        # This is a source-available checkout, not a binary-release channel;
        # there is no published pre-built download. Building needs Go.
        Write-Error "Go is required to build the LaborForge CLI, and it isn't installed."
        Write-Info "Install Go (1.24+) from https://go.dev/dl/ , then double-click this file again."
        Write-Info "Go is a single installer; after it, this script builds the CLI for you."
        Read-Host "Press Enter to exit"
        exit 1
    }
}

# Prerequisites the reset needs (the CLI auto-handles api_keys.yaml + docker/.env,
# but the fully-local path also needs host Ollama). Surface it up front so a
# local-path user isn't surprised mid-reset.
Write-Header "Before you pick a profile..."
Write-Info "The CLI auto-creates config/api_keys.yaml and docker/.env for you."
Write-Info "For the fully-local, zero-cost profile (local_ollama): install Ollama and pull the models first (one pull per model):"
foreach ($model in @("qwen3:8b", "qwen3:4b", "bge-m3", "gemma3:4b")) {
    Write-Info "  ollama pull $model"
}
Write-Info "Cloud profiles instead: put real keys in config/api_keys.yaml."
Write-Host ""

# Run the CLI
Write-Header "Starting LaborForge..."
Write-Info "Launching interactive installer..."
Write-Host ""

& $cliPath

# Keep window open if launched by double-click
if ($Host.Name -eq "ConsoleHost") {
    Write-Host ""
    Read-Host "Press Enter to exit"
}
