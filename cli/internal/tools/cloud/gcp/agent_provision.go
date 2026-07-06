package gcp

import (
	"encoding/base64"
	"fmt"
	"sort"
	"strings"
)

// ProdAPIContainer is the api container name on the production VM (compose
// project "laborforge", no "-dev" suffix). Mirrors the constant baked into
// cli/internal/tools/passwordgate/tools.go.
const ProdAPIContainer = "laborforge-api-1"

// buildProvisionScript renders the remote bash that runs a fixed Python snippet
// inside the prod api container with operator inputs supplied as env vars.
//
// Everything crosses the SSH boundary base64-encoded and is decoded host-side:
// the Python snippet itself and every env value. The base64 alphabet
// ([A-Za-z0-9+/=]) carries no shell-special characters, so there is no
// injection surface even though the inputs are operator-controlled — the same
// transport rationale as buildSetEnvScript. The snippet is passed to
// `python -c "$SNIPPET"` (double-quoted, so multi-line is preserved as one
// argument), and env values are appended as `-e KEY="$V"` array elements.
func buildProvisionScript(pySnippet string, env map[string]string, container string) string {
	var b strings.Builder
	b.WriteString("set -euo pipefail\n")

	snippetB64 := base64.StdEncoding.EncodeToString([]byte(pySnippet))
	// %q on base64 is safe (no shell-special chars); printf '%s' reproduces it verbatim.
	fmt.Fprintf(&b, "SNIPPET=\"$(printf '%%s' %q | base64 -d)\"\n", snippetB64)

	b.WriteString("ARGS=()\n")
	keys := make([]string, 0, len(env))
	for k := range env {
		keys = append(keys, k)
	}
	sort.Strings(keys) // deterministic script (stable tests, reproducible diffs)
	for _, k := range keys {
		b64 := base64.StdEncoding.EncodeToString([]byte(env[k]))
		fmt.Fprintf(&b, "V=\"$(printf '%%s' %q | base64 -d)\"\n", b64)
		// KEY names are fixed LF_PIA_* constants — safe to interpolate directly.
		fmt.Fprintf(&b, "ARGS+=( -e %s=\"$V\" )\n", k)
	}

	fmt.Fprintf(&b, "docker exec -i \"${ARGS[@]}\" %s python -c \"$SNIPPET\"\n", container)
	return b.String()
}

// ProvisionAgentOnVM runs the production integration-agent provisioner inside
// the prod api container over gcloud SSH and returns the remote stdout (which
// includes the JSON result line — and, on a fresh mint, the one-time token).
//
// The token is an intentional OUTPUT shown once to the operator, transported
// over the encrypted SSH channel — analogous to how generated JWT secrets are
// surfaced once. Operator INPUTS never appear in argv (base64 via env).
func ProvisionAgentOnVM(
	projectRoot, gcloudDir, projectID, zone, instance string,
	pySnippet string,
	env map[string]string,
	timeoutSeconds int,
) (string, error) {
	if timeoutSeconds <= 0 {
		timeoutSeconds = 120
	}
	script := buildProvisionScript(pySnippet, env, ProdAPIContainer)
	result, err := runSSHCommand(projectRoot, gcloudDir, projectID, zone, instance, script, timeoutSeconds)
	if err != nil {
		return "", fmt.Errorf("ssh provision failed: %w", err)
	}
	if result.ExitCode != 0 {
		return "", fmt.Errorf("remote provision failed: %s", strings.TrimSpace(result.Stderr))
	}
	return result.Stdout, nil
}
