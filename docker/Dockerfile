# docker/Dockerfile

################################################################################
# 1) Base image + env
################################################################################
FROM python:3.11-slim

# set a consistent locale & disable .pyc files
ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    LC_ALL=C.UTF-8 \
    LANG=C.UTF-8 \
    PYTHONPATH=/app \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

################################################################################
# 2) System dependencies (minimal; no audio libs in API image)
################################################################################
RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      build-essential \
      curl \
      tzdata \
      graphviz \
      libgraphviz-dev \
      pkg-config \
      ca-certificates \
      gnupg \
      tesseract-ocr \
      tesseract-ocr-eng \
      git \
 && rm -rf /var/lib/apt/lists/*

# ``git`` is here for the /status deployment diagnostics block — it shells
# out to ``git rev-parse`` to surface the commit/branch/date the running
# container was launched from. Without it the public status page reports
# "git unavailable in current runtime" for every request. Adds ~30MB to
# the image; worth it for the operator visibility.

################################################################################
# 2b) Install Node.js LTS for stdio MCP servers (playwright, github, etc.)
################################################################################
# Node.js is required to run npm-based MCP servers via npx
# Using NodeSource for Node.js 22 LTS
# Note: Removed 'npm install -g npm@latest' - nodesource's npm works fine and
# upgrading can fail due to missing modules in their package
RUN curl -fsSL https://deb.nodesource.com/setup_22.x | bash - \
 && apt-get install -y --no-install-recommends nodejs \
 && rm -rf /var/lib/apt/lists/* \
 && node --version && npm --version && npx --version

################################################################################
# 2c) Install Playwright MCP and browser dependencies
################################################################################
# Following official @playwright/mcp Dockerfile approach:
# 1. Install system deps for chromium
# 2. Install chromium browser binary
# The --no-shell flag skips headless shell (reduces size)
RUN npx -y playwright-core install-deps chromium \
 && npx -y playwright-core install --no-shell chromium \
 && rm -rf /var/lib/apt/lists/*

################################################################################
# 3) Install Python dependencies (pip only)
################################################################################
# copy requirements first to leverage Docker layer cache
COPY docker/requirements.txt /app/requirements.txt
RUN pip install --upgrade pip \
 && pip install --no-cache-dir --prefer-binary -r /app/requirements.txt

################################################################################
# 3b) Install Cisco AI Skill Scanner (separate due to google-generativeai conflict)
################################################################################
# The cisco-ai-skill-scanner requires google-generativeai which pins
# google-ai-generativelanguage to an exact version that conflicts with
# langchain-google-genai. We install with --no-deps and add compatible deps.
RUN pip install --no-cache-dir --no-deps cisco-ai-skill-scanner==1.0.2 \
 && pip install --no-cache-dir yara-python python-frontmatter tabulate

################################################################################
# 4) Copy your application code
################################################################################
# Keep the dev/runtime image narrow. docker-compose.dev.yml bind-mounts the
# repo over /app, but the baked image is still used for cold starts, workers,
# and dependency cache. A broad `COPY .` accidentally included local agent
# state, exports, logs, and other large non-runtime folders.
COPY modules/ /app/modules/
COPY runtime/ /app/runtime/
COPY config/ /app/config/
COPY imports/ /app/imports/
COPY alembic/ /app/alembic/
COPY scripts/ /app/scripts/
COPY alembic.ini /app/

################################################################################
# 5) Run the service
################################################################################
CMD ["uvicorn", "runtime.api:app", "--host", "0.0.0.0", "--port", "8000"]
