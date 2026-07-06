// Package seedcmd builds the remote bash command that runs the gated seed
// inside the api container on a prod VM. It is a tiny leaf package (no internal
// imports) so both the cloud provider abstraction (cloud/operations.go) and the
// GCP deploy tool (cloud/gcp/vm.go) can share ONE definition of the canonical
// entrypoint and the env-flag/shell-quoting shape — there must not be two
// drifting copies of "how the remote seed is invoked".
package seedcmd

import (
	"fmt"
	"sort"
	"strings"
)

// RemoteSeedEntrypoint is the canonical, gated seed entrypoint, run inside the
// api container. This is scripts/seed/run_seed.py — NOT
// `python -m modules.seed_complete_database`, whose __main__ is not the gated
// launch path (it exposes seed functions that run_seed.py imports). run_seed.py
// is profile-aware and exit-code-rich (it can fail a deploy on a launch-contract
// breach), so switching to it makes GCP deploys enforce the same gates as local.
const RemoteSeedEntrypoint = "python -u scripts/seed/run_seed.py"

// composeFile is the prod compose file; repoDir is the prod checkout location.
const (
	composeFile = "docker/docker-compose.yml"
	repoDir     = "/opt/laborforge"
)

// ShellQuote single-quotes a value for safe interpolation into a remote bash
// command (POSIX: ' becomes '\”). Seed slugs/profiles/flags don't strictly
// need it today, but it keeps the path robust to any future value.
func ShellQuote(s string) string {
	return "'" + strings.ReplaceAll(s, "'", `'\''`) + "'"
}

// ExecEnvArgs renders the `-e KEY='VALUE' ...` fragment for a `docker compose
// exec`, sorted by key for deterministic output (testability + stable logs).
// Returns "" for an empty/nil map.
func ExecEnvArgs(env map[string]string) string {
	if len(env) == 0 {
		return ""
	}
	keys := make([]string, 0, len(env))
	for k := range env {
		keys = append(keys, k)
	}
	sort.Strings(keys)
	parts := make([]string, 0, len(keys))
	for _, k := range keys {
		parts = append(parts, "-e "+k+"="+ShellQuote(env[k]))
	}
	return strings.Join(parts, " ")
}

// Build returns the full remote bash command to run the gated seed with the
// given env. The `-e` flags land BEFORE the `api` service token — the correct
// position for `docker compose exec` (flags after the service name are passed
// to the in-container process, not to compose).
func Build(env map[string]string) string {
	execArgs := ExecEnvArgs(env)
	if execArgs != "" {
		execArgs += " "
	}
	return fmt.Sprintf(
		"set -euo pipefail; cd %s; docker compose -f %s exec -T %sapi %s",
		repoDir, composeFile, execArgs, RemoteSeedEntrypoint,
	)
}
