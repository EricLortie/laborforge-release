# MCP Runtime Gateway — Node.js service that spawns stdio-based MCP servers
# on behalf of the Python backend.
#
# Base image is Debian (bookworm-slim) instead of Alpine so that Playwright's
# chromium binary works without musl-libc gymnastics. Playwright + chromium
# get pre-installed here because the gateway spawns `npx -y @playwright/mcp`
# on demand and the spawned subprocess expects the browsers on disk —
# downloading them at first-spawn would tank the cold-start latency and
# fail intermittently on flaky networks.
#
# When new stdio MCP servers with native deps are added, install their
# system requirements here (not in Dockerfile.mcp) — keeps the 37 Python
# MCP container images lean.
FROM node:22-bookworm-slim

# git: required for npx to install MCP servers sourced from GitHub.
# Other system deps come from playwright's install-deps below.
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      git \
      curl \
      ca-certificates \
 && rm -rf /var/lib/apt/lists/*

WORKDIR /app

################################################################################
# 1) Install Playwright browser binaries + chromium system deps
################################################################################
# Pattern mirrored from docker/Dockerfile (the api image) so spawned
# @playwright/mcp processes find browsers without re-downloading at
# first call.
#
# @playwright/mcp specifically uses the chromium-headless-shell build
# (NOT the full chromium browser), via what it calls "chrome-for-testing"
# in its own browser-install vocabulary. Installing only the full
# chromium leaves @playwright/mcp asking for chrome-for-testing on every
# call. The combination below covers both:
#
#   - playwright-core install-deps chromium  → system libs (apt-managed)
#   - @playwright/mcp install-browser chrome-for-testing → headless-shell
#     binary at /root/.cache/ms-playwright/chromium_headless_shell-*
#
# We avoid the `--no-shell` flag here; @playwright/mcp REQUIRES the
# headless-shell build.
RUN npx -y playwright-core install-deps chromium \
 && rm -rf /var/lib/apt/lists/*

################################################################################
# 2) Pre-install the headless-shell browser used by @playwright/mcp
################################################################################
# This also pre-warms the @playwright/mcp package cache so first-spawn
# is fast (the package itself is ~50MB; the headless-shell ~115MB).
#
# CRITICAL: ``npx -y @playwright/mcp install-browser ...`` has been observed
# to exit 0 even when the binary download failed (silent partial install),
# leaving the image with only the full chromium binary and no
# ``chromium_headless_shell-*`` directory. Every browser tool call then
# fails at runtime with ``Browser "chrome-for-testing" is not installed``.
# Verify the artifact lands and fail the build loudly if it didn't —
# silently shipping a broken image is worse than a build failure that
# the operator can retry.
RUN npx -y @playwright/mcp install-browser chrome-for-testing \
 && ls -d /root/.cache/ms-playwright/chromium_headless_shell-* > /dev/null 2>&1 \
    || (echo "FATAL: chrome-for-testing install did not produce a chromium_headless_shell-* directory under /root/.cache/ms-playwright/. Cache contents:" && ls -la /root/.cache/ms-playwright/ 2>&1 && exit 1)

################################################################################
# 3) Install gateway dependencies (cached layer for normal rebuilds)
################################################################################
# Install dependencies first (for layer caching)
COPY package.json ./
RUN npm install --omit=dev

# Copy TypeScript config and source
COPY tsconfig.json ./
COPY src ./src

# Build TypeScript
RUN npm install -D typescript @types/node @types/express @types/uuid && \
    npm run build && \
    npm prune --omit=dev

################################################################################
# 4) Runtime config
################################################################################
# Health check matches the gateway's /health endpoint
HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -fsS http://localhost:8090/health > /dev/null || exit 1

# Run the gateway
CMD ["npm", "start"]
