#!/usr/bin/env bash
#
# make_oss_snapshot.sh — produce + verify the source-available release tree.
#
# Codifies docs/SOURCE_AVAILABLE_READINESS.md §7 (the dry-run-proven procedure) into a
# repeatable, verified operation. It exports the tracked tree at HEAD (git
# archive — so gitignored secrets/artifacts never copy) into a fresh directory,
# drops the removed-tenant content + slop docs, then runs the verification gates.
# It STOPS before the real
# `git init`/commit/publish — that final "pull the trigger" stays a human step
# (review the staged set, add the LICENSE files, then commit + make public).
#
# Nothing here is destructive to the source checkout: it only reads + copies.
#
# Perf: on Windows/Git Bash the tar extract + tree scan of ~10k files is slow
# (minutes). WSL or a Linux/macOS shell is much faster. Requires `git` + `tar`
# (both in Git Bash); `gitleaks` optional (a grep fallback runs without it).
#
# Usage:
#   scripts/release/make_oss_snapshot.sh <dest-dir>     # dest must NOT already exist
#   scripts/release/make_oss_snapshot.sh ../laborforge-release
#
# After it passes, finish per §7 step 8:
#   cd <dest>            # the snapshot already has a verification `git init`
#   # review `git ls-files`, re-sign edited packages (see RE-SIGN note it prints),
#   # add LICENSE / LICENSE-ADDITIONAL-GRANT.md / NOTICE, then commit + publish.
set -euo pipefail

DEST="${1:-}"
if [ -z "$DEST" ]; then echo "usage: $0 <dest-dir> (must not exist)"; exit 2; fi
if [ -e "$DEST" ]; then echo "ERROR: $DEST already exists — choose a fresh path"; exit 2; fi

# Resolve the repo root (this script lives in scripts/release/).
SRC="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
echo "Source : $SRC"
echo "Dest   : $DEST"

# --- §7-2a: removed-tenant content (kept locally, excluded from the snapshot) ---
TENANT_EXCLUDES=(
  "imports/packages/platform/ecosystems/eric"
  "imports/packages/platform/ecosystems/sonder-uncertainly"
  "imports/packages/platform/ecosystems/polygone"
  "imports/packages/platform/ecosystems/athenaeum"
  "imports/ecosystems-to-migrate/sonder-uncertainly"
  # polygone agent packages
  "imports/packages/agents/apex" "imports/packages/agents/edge"
  "imports/packages/agents/grid" "imports/packages/agents/node"
  "imports/packages/agents/prism" "imports/packages/agents/signal"
  "imports/packages/agents/vector" "imports/packages/agents/vertex"
  "imports/packages/agents/void"
  # eric / sonder agent packages
  "imports/packages/agents/buddy" "imports/packages/agents/internal"
  "imports/packages/agents/uncertain-eric"
  # tenant-dedicated job packages
  "imports/packages/jobs/game-commander" "imports/packages/jobs/game-director"
  "imports/packages/jobs/game-engineer" "imports/packages/jobs/game-observer"
  "imports/packages/jobs/game-tester" "imports/packages/jobs/liminal-game-orchestrator"
  "imports/packages/jobs/polygone-dev" "imports/packages/jobs/polygone-marketing"
  "imports/packages/jobs/polygone-studio-rhythm"
  "imports/packages/jobs/sonder-uncertainly-publisher"
  "imports/packages/jobs/eric-public-brand"
  # game / Liminal MCP servers
  "imports/packages/mcp_servers/liminal-game" "imports/packages/mcp_servers/unity-mcp"
  # per-tenant env overlays (the parent manifests were already de-referenced)
  "imports/packages/environments/local/ecosystems/eric.yaml"
  "imports/packages/environments/production/ecosystems/eric.yaml"
  "imports/packages/environments/production/ecosystems/polygone.yaml"
  "imports/packages/environments/production/ecosystems/sonder-uncertainly.yaml"
)

# --- §7-2 / R1 / B5: secrets, runtime data, build artifacts (must-not-ship) ---
ARTIFACT_EXCLUDES=(
  ".git" "logs" "uploads"
  "*.pem" "*.key" "*.crt" "*.exe"
  "config/api_keys.yaml" "config/*_secrets.yaml" ".env" ".env.*"
  "node_modules" "__pycache__" "*.pyc"
  "*.backup" "*.bak" "*.REMOVED"
  "docker/ssl"
  "SECURITY_FIX_PLAN*.md" "SECURITY_AUDIT_*.md" "PLAN*.md" "MERGE_BLOCKERS.md"
)

# --- §7-2b: slop documentation (internal exhaust dirs) ---
# docs/runbooks is deliberately NOT in this list: it's operator-facing
# integration install guides (DISCORD_AGENT_INSTALL.md, SLACK_AGENT_INSTALL.md,
# etc.) — exactly the "how do I use this feature" docs a public consumer
# needs, not internal process exhaust.
SLOP_DOC_DIRS=(
  docs/analysis docs/implementation-history docs/implementation docs/future-projects
  docs/reports docs/bugs docs/project-management docs/archive docs/generated
  docs/operations docs/planning docs/_maintenance docs/migrations docs/design
)

echo "==> export tracked tree at HEAD (git archive: no .git, no gitignored secrets/artifacts)"
# git archive ships only TRACKED files — gitignored secrets (.env, api_keys.yaml,
# *.pem), build artifacts (*.exe), node_modules, etc. are auto-excluded. This is
# the fresh-repo model (§0): the snapshot == the tracked tree, minus what we drop.
mkdir -p "$DEST"
git -C "$SRC" archive --format=tar HEAD | tar -x -C "$DEST"

echo "==> drop removed-tenant content (kept locally; excluded from the release)"
for e in "${TENANT_EXCLUDES[@]}"; do rm -rf "$DEST/$e"; done

echo "==> drop slop-doc dirs + defensively any tracked must-not-ship files"
for d in "${SLOP_DOC_DIRS[@]}"; do rm -rf "$DEST/$d"; done
for e in "${ARTIFACT_EXCLUDES[@]}"; do
  case "$e" in .git|node_modules|__pycache__|"*.pyc"|"*.pem"|"*.key"|"*.crt"|"*.exe") continue;; esac
  rm -rf "$DEST"/$e 2>/dev/null || true
done

# §7-2b: prune slop-pattern .md files everywhere (incl. inside kept docs dirs)
echo "==> prune slop-pattern docs"
find "$DEST/docs" -type f -name '*.md' \( \
  -iname '*_AUDIT*' -o -iname '*HANDOFF*' -o -iname '*_SUMMARY*' \
  -o -iname '*_COMPLETE*' -o -iname '*COMPLETION*' -o -iname '*PROGRESS*' \
  -o -iname '*_FIX*' -o -iname '*INVESTIGATION*' -o -iname '*REMEDIATION*' \
  -o -iname '*TRANCHE*' -o -iname '*POST_PR*' \
  -o -iname '*202[56]-[0-9][0-9]*' \) -delete 2>/dev/null || true

echo "==> file counts"
echo "  source tracked : $(cd "$SRC" && git ls-files | wc -l)"
echo "  snapshot files : $(find "$DEST" -type f | wc -l)"

# --- verification gates (§7 step 4 + 7) ---
echo "==> SECRET SCAN"
if command -v gitleaks >/dev/null 2>&1; then
  gitleaks detect --no-git --source "$DEST" || echo "  !! gitleaks findings — resolve before publishing"
else
  echo "  (gitleaks not installed; fallback grep — install gitleaks for a real scan)"
  grep -rIlE 'BEGIN (RSA |EC |OPENSSH )?PRIVATE KEY|api[_-]?key.*[A-Za-z0-9]{24,}' "$DEST" 2>/dev/null | head || echo "  none (fallback)"
fi

echo "==> EXCLUSION CHECK (must be empty)"
HITS=$(grep -rIlE 'eric@laborforge|ericlortie' "$DEST/imports/packages/platform/ecosystems/admin" "$DEST/imports/packages/platform/system" 2>/dev/null || true)
test -z "$HITS" && echo "  default-seed PII: clean" || { echo "  !! PII in default seed:"; echo "$HITS"; }
for d in eric sonder-uncertainly polygone athenaeum; do
  test -e "$DEST/imports/packages/platform/ecosystems/$d" && echo "  !! removed tenant present: $d" || true
done
echo "  removed-tenant ecosystem dirs present: $({ ls -d "$DEST"/imports/packages/platform/ecosystems/{eric,sonder-uncertainly,polygone,athenaeum} 2>/dev/null || true; } | wc -l) (want 0)"

echo
echo "==> NEXT (human — the actual trigger):"
echo "  1. lf analyze --root \"$DEST/imports/packages\"   # must PASS (no dangling refs)"
echo "  2. RE-SIGN edited platform packages with keys/manifest_private.pem"
echo "     (ManifestSigner, cli/internal/tools/packages/signing.go); ship only manifest_public.pem"
echo "  3. cd \"$DEST\" && git init && git add -A && git ls-files | grep -iE 'pem|key|crt|secret|\\.env|\\.exe|api_keys' (expect none)"
echo "  4. add LICENSE / LICENSE-ADDITIONAL-GRANT.md / NOTICE, rewrite README for launch, commit, publish"
echo
echo "Snapshot ready at: $DEST"
