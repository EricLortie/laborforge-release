# LaborForge CLI Makefile
# Cross-platform build support

BINARY_NAME=laborforge
VERSION?=$(shell git describe --tags --always --dirty 2>/dev/null || echo "dev")
COMMIT?=$(shell git rev-parse --short HEAD 2>/dev/null || echo "unknown")
DATE?=$(shell date -u +"%Y-%m-%dT%H:%M:%SZ")

# Build flags
LDFLAGS=-ldflags "-s -w -X main.version=$(VERSION) -X main.commit=$(COMMIT) -X main.date=$(DATE) -X github.com/laborforge/cli/internal/app.Version=$(VERSION) -X github.com/laborforge/cli/internal/app.Commit=$(COMMIT) -X github.com/laborforge/cli/internal/app.Date=$(DATE)"

# Go parameters
GOCMD=go
GOBUILD=$(GOCMD) build
GOTEST=$(GOCMD) test
GOMOD=$(GOCMD) mod
GOGET=$(GOCMD) get

# Directories
BUILD_DIR=build
CMD_DIR=cmd/laborforge
GOPATH_BIN=$(shell $(GOCMD) env GOPATH)/bin

# Default target — ``make`` with no args produces the local-launcher
# binary, which is what 95% of dev workflows actually want.  Use
# ``make build`` explicitly when you need the build/ release artefact.
.PHONY: default
.DEFAULT_GOAL := default
default: local

# Build the release artefact into build/. Depends on `local` so the dev-path
# binary (cli/laborforge[.exe]) the host launchers actually run is refreshed
# too — otherwise `make build` left a stale dev binary masking this one (the
# old gotcha #1). Release packaging cross-compiles via build-all, not this.
.PHONY: build
build: local
	$(GOBUILD) $(LDFLAGS) -o $(BUILD_DIR)/$(BINARY_NAME) ./$(CMD_DIR)

# Local development build — produces the binary at the same path the
# host launchers expect (``cli/laborforge.exe`` for ``LaborForge.bat``;
# ``cli/laborforge`` for Linux/Mac).  This is the build target you
# actually want during dev — running ``make build`` instead produces
# ``cli/build/laborforge``, which the .bat file then silently ignores
# in favour of any older cached ``cli/laborforge.exe`` sitting next to
# it.  Documented as gotcha #1 in cli/CLAUDE.md.
#
# Auto-detects the OS so the same ``make local`` works on every
# dev machine.
.PHONY: local
ifeq ($(OS),Windows_NT)
local:
	$(GOBUILD) $(LDFLAGS) -o $(BINARY_NAME).exe ./$(CMD_DIR)
else
local:
	$(GOBUILD) $(LDFLAGS) -o $(BINARY_NAME) ./$(CMD_DIR)
endif

# Run the application
.PHONY: run
run:
	$(GOCMD) run ./$(CMD_DIR)

# Install to GOPATH/bin as BOTH `laborforge` (canonical) and `lf` (the short
# name every doc and example uses). Ensure GOPATH/bin is on your PATH.
.PHONY: install
ifeq ($(OS),Windows_NT)
install:
	$(GOCMD) install $(LDFLAGS) ./$(CMD_DIR)
	$(GOBUILD) $(LDFLAGS) -o "$(GOPATH_BIN)/lf.exe" ./$(CMD_DIR)
	@echo "Installed 'laborforge' and 'lf' to $(GOPATH_BIN) — ensure it is on your PATH."
else
install:
	$(GOCMD) install $(LDFLAGS) ./$(CMD_DIR)
	$(GOBUILD) $(LDFLAGS) -o "$(GOPATH_BIN)/lf" ./$(CMD_DIR)
	@echo "Installed 'laborforge' and 'lf' to $(GOPATH_BIN) — ensure it is on your PATH."
endif

# Run tests
.PHONY: test
test:
	$(GOTEST) -v ./...

# Run tests with coverage
.PHONY: test-coverage
test-coverage:
	$(GOTEST) -v -coverprofile=coverage.out ./...
	$(GOCMD) tool cover -html=coverage.out -o coverage.html

# Run unit tests only (fast)
.PHONY: test-unit
test-unit:
	$(GOTEST) -v -short ./...

# Run integration tests
.PHONY: test-integration
test-integration:
	$(GOTEST) -v -run Integration ./...

# Run benchmarks
.PHONY: bench
bench:
	$(GOTEST) -bench=. -benchmem ./...

# Run tests with race detection
.PHONY: test-race
test-race:
	$(GOTEST) -v -race ./...

# Download dependencies
.PHONY: deps
deps:
	$(GOMOD) download
	$(GOMOD) tidy

# Cross-compilation targets
.PHONY: build-all
build-all: build-linux build-darwin build-windows

.PHONY: build-linux
build-linux:
	GOOS=linux GOARCH=amd64 $(GOBUILD) $(LDFLAGS) -o $(BUILD_DIR)/$(BINARY_NAME)-linux-amd64 ./$(CMD_DIR)
	GOOS=linux GOARCH=arm64 $(GOBUILD) $(LDFLAGS) -o $(BUILD_DIR)/$(BINARY_NAME)-linux-arm64 ./$(CMD_DIR)

.PHONY: build-darwin
build-darwin:
	GOOS=darwin GOARCH=amd64 $(GOBUILD) $(LDFLAGS) -o $(BUILD_DIR)/$(BINARY_NAME)-darwin-amd64 ./$(CMD_DIR)
	GOOS=darwin GOARCH=arm64 $(GOBUILD) $(LDFLAGS) -o $(BUILD_DIR)/$(BINARY_NAME)-darwin-arm64 ./$(CMD_DIR)

.PHONY: build-windows
build-windows:
	GOOS=windows GOARCH=amd64 $(GOBUILD) $(LDFLAGS) -o $(BUILD_DIR)/$(BINARY_NAME)-windows-amd64.exe ./$(CMD_DIR)
	GOOS=windows GOARCH=arm64 $(GOBUILD) $(LDFLAGS) -o $(BUILD_DIR)/$(BINARY_NAME)-windows-arm64.exe ./$(CMD_DIR)

# Create release archives
.PHONY: release
release: build-all
	@mkdir -p $(BUILD_DIR)/release
	@cd $(BUILD_DIR) && tar -czf release/$(BINARY_NAME)-$(VERSION)-linux-amd64.tar.gz $(BINARY_NAME)-linux-amd64
	@cd $(BUILD_DIR) && tar -czf release/$(BINARY_NAME)-$(VERSION)-linux-arm64.tar.gz $(BINARY_NAME)-linux-arm64
	@cd $(BUILD_DIR) && tar -czf release/$(BINARY_NAME)-$(VERSION)-darwin-amd64.tar.gz $(BINARY_NAME)-darwin-amd64
	@cd $(BUILD_DIR) && tar -czf release/$(BINARY_NAME)-$(VERSION)-darwin-arm64.tar.gz $(BINARY_NAME)-darwin-arm64
	@cd $(BUILD_DIR) && zip release/$(BINARY_NAME)-$(VERSION)-windows-amd64.zip $(BINARY_NAME)-windows-amd64.exe
	@cd $(BUILD_DIR) && zip release/$(BINARY_NAME)-$(VERSION)-windows-arm64.zip $(BINARY_NAME)-windows-arm64.exe

# Clean build artifacts
.PHONY: clean
clean:
	rm -rf $(BUILD_DIR)
	rm -f coverage.out coverage.html

# Show version information
.PHONY: version
version:
	@echo "Version: $(VERSION)"
	@echo "Commit:  $(COMMIT)"
	@echo "Date:    $(DATE)"

# Go vet
.PHONY: vet
vet:
	$(GOCMD) vet ./...

# Lint the code
.PHONY: lint
lint:
	golangci-lint run ./...

# Format code
.PHONY: fmt
fmt:
	$(GOCMD) fmt ./...

# Verify module
.PHONY: verify
verify:
	$(GOMOD) verify

# Development with hot reload
.PHONY: dev
dev:
	air

# Check code before commit
.PHONY: check
check: fmt lint test
	@echo "All checks passed!"

# Quick development check (no tests)
.PHONY: quick-check
quick-check: fmt lint
	@echo "Quick check passed!"

# Setup development environment
.PHONY: setup
setup: deps
	@echo "Installing development tools..."
	go install github.com/golangci/golangci-lint/cmd/golangci-lint@latest
	go install github.com/cosmtrek/air@latest
	@echo "Development environment ready!"

# Show help
.PHONY: help
help:
	@echo "LaborForge CLI Build System"
	@echo ""
	@echo "Usage: make [target]"
	@echo ""
	@echo "Development:"
	@echo "  dev             Run with hot reload (air)"
	@echo "  run             Run the application"
	@echo "  check           Run fmt, lint, and test"
	@echo "  quick-check     Run fmt and lint only"
	@echo "  setup           Setup development environment"
	@echo ""
	@echo "Building:"
	@echo "  build           Build for current platform"
	@echo "  build-all       Build for all platforms"
	@echo "  build-linux     Build for Linux (amd64, arm64)"
	@echo "  build-darwin    Build for macOS (amd64, arm64)"
	@echo "  build-windows   Build for Windows (amd64, arm64)"
	@echo "  install         Install 'laborforge' + 'lf' to GOPATH/bin"
	@echo "  release         Create release archives"
	@echo ""
	@echo "Testing:"
	@echo "  test            Run all tests"
	@echo "  test-unit       Run unit tests only (fast)"
	@echo "  test-integration Run integration tests"
	@echo "  test-coverage   Run tests with coverage"
	@echo "  test-race       Run tests with race detection"
	@echo "  bench           Run benchmarks"
	@echo ""
	@echo "Quality:"
	@echo "  lint            Run linter"
	@echo "  fmt             Format code"
	@echo "  vet             Run go vet"
	@echo ""
	@echo "Maintenance:"
	@echo "  deps            Download and tidy dependencies"
	@echo "  verify          Verify module dependencies"
	@echo "  clean           Remove build artifacts"
	@echo "  version         Show version information"
	@echo "  help            Show this help"
