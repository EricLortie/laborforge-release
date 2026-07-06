// Package dockerenv provisions the local stack's docker/.env on first run.
//
// Why this exists: docker/.env is gitignored (a generated artifact), so a fresh
// clone has none. The dev compose (docker/docker-compose.dev.yml) gives
// APP_SECRET and AUTH_SECRET dev fallbacks, but requires INTERNAL_SERVICE_JWT_SECRET
// with no default (`${INTERNAL_SERVICE_JWT_SECRET:?required}`). Nothing else on a
// fresh clone generates that secret — so the very first `docker compose up`, and
// therefore `lf reset` / `lf launch` (which run compose internally), fail at
// interpolation before the stack ever starts. That is the wall a clone-and-run
// user hits.
//
// EnsureSecrets closes the gap: the first time the stack is brought up it writes
// independently-generated values for the three trust-domain secrets
// (APP_SECRET, AUTH_SECRET, INTERNAL_SERVICE_JWT_SECRET — see
// docs/architecture/CREDENTIAL_ARCHITECTURE.md), and it is a no-op on every run
// after. This keeps the dev compose honestly fail-closed (the `:?required` stays)
// while making the documented `lf reset` cold-start work with no manual step, and
// it gives every install unique secrets rather than a shared, publicly-known
// fallback. Production operators still supply their own docker/.env from
// docker/env.template; EnsureSecrets never overwrites a value that is already set.
package dockerenv

import (
	"crypto/rand"
	"encoding/base64"
	"fmt"
	"os"
	"path/filepath"
	"strings"
)

// ManagedSecrets are the trust-domain secrets EnsureSecrets provisions, in a
// stable order so a freshly-created file reads predictably. Each is an
// independent trust domain (encryption-at-rest, user-auth JWT, service-to-service
// JWT) and so gets its own generated value.
var ManagedSecrets = []string{
	"APP_SECRET",
	"AUTH_SECRET",
	"INTERNAL_SERVICE_JWT_SECRET",
}

// EnsureSecrets makes sure <repoRoot>/docker/.env exists and defines every
// managed trust-domain secret with a non-empty value, generating a fresh one for
// any that is missing or empty. It returns the names it generated (nil when the
// file already had them all).
//
// It is idempotent and safe to call on every bring-up: it never overwrites an
// existing non-empty value (so an operator-provided prod .env, or a prior dev
// run, is preserved) and it writes ONLY these secret keys — no cloud/prod
// configuration — so a dev box never inherits production-only settings that would
// trip the production-safety boot assertion. The file is written 0600.
func EnsureSecrets(repoRoot string) ([]string, error) {
	if strings.TrimSpace(repoRoot) == "" {
		return nil, fmt.Errorf("dockerenv: empty repo root")
	}
	path := filepath.Join(repoRoot, "docker", ".env")

	values, lines := readEnv(path)

	var generated []string
	for _, key := range ManagedSecrets {
		if strings.TrimSpace(values[key]) != "" {
			continue
		}
		secret, err := generateSecret()
		if err != nil {
			return nil, err
		}
		values[key] = secret
		generated = append(generated, key)
	}
	if len(generated) == 0 {
		return nil, nil
	}

	out := upsert(lines, values, generated)
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return nil, fmt.Errorf("dockerenv: create docker dir: %w", err)
	}
	if err := os.WriteFile(path, []byte(out), 0o600); err != nil {
		return nil, fmt.Errorf("dockerenv: write %s: %w", path, err)
	}
	return generated, nil
}

// readEnv parses KEY=VALUE lines from path into a map and returns the raw lines
// for in-place rewriting. A missing file yields an empty map and nil lines.
func readEnv(path string) (map[string]string, []string) {
	values := map[string]string{}
	data, err := os.ReadFile(path)
	if err != nil {
		return values, nil
	}
	lines := strings.Split(string(data), "\n")
	for _, line := range lines {
		raw := strings.TrimRight(line, "\r")
		t := strings.TrimSpace(raw)
		if t == "" || strings.HasPrefix(t, "#") {
			continue
		}
		eq := strings.IndexByte(raw, '=')
		if eq < 0 {
			continue
		}
		key := strings.TrimSpace(raw[:eq])
		values[key] = strings.TrimSpace(raw[eq+1:])
	}
	return values, lines
}

// upsert rewrites the given keys into the existing lines — replacing an existing
// (possibly empty) line in place, or appending under a header when the key has no
// line yet — and returns the file content. Every other line is preserved verbatim.
func upsert(lines []string, values map[string]string, keys []string) string {
	want := make(map[string]bool, len(keys))
	for _, k := range keys {
		want[k] = true
	}
	seen := map[string]bool{}
	for i, line := range lines {
		raw := strings.TrimRight(line, "\r")
		t := strings.TrimSpace(raw)
		if t == "" || strings.HasPrefix(t, "#") {
			continue
		}
		eq := strings.IndexByte(raw, '=')
		if eq < 0 {
			continue
		}
		key := strings.TrimSpace(raw[:eq])
		if want[key] && !seen[key] {
			lines[i] = key + "=" + values[key]
			seen[key] = true
		}
	}

	var add []string
	for _, key := range keys { // stable order
		if !seen[key] {
			add = append(add, key+"="+values[key])
		}
	}
	if len(add) > 0 {
		if hasContent(lines) {
			if strings.TrimSpace(lastNonEmpty(lines)) != "" {
				lines = append(lines, "")
			}
		}
		lines = append(lines,
			"# LaborForge — auto-generated local dev secrets (gitignored; do not commit).",
			"# Generated on first `lf reset` / `lf launch`. Production: supply your own via docker/env.template.")
		lines = append(lines, add...)
	}

	out := strings.Join(lines, "\n")
	if !strings.HasSuffix(out, "\n") {
		out += "\n"
	}
	return out
}

func hasContent(lines []string) bool {
	for _, l := range lines {
		if strings.TrimSpace(l) != "" {
			return true
		}
	}
	return false
}

func lastNonEmpty(lines []string) string {
	for i := len(lines) - 1; i >= 0; i-- {
		if strings.TrimSpace(lines[i]) != "" {
			return lines[i]
		}
	}
	return ""
}

// generateSecret returns 32 bytes of OS entropy as a URL-safe base64 string —
// the same shape as `python -c "import secrets; print(secrets.token_urlsafe(32))"`,
// which docker/env.template and the prod compose suggest for these keys.
func generateSecret() (string, error) {
	buf := make([]byte, 32)
	if _, err := rand.Read(buf); err != nil {
		return "", fmt.Errorf("dockerenv: read entropy: %w", err)
	}
	return base64.RawURLEncoding.EncodeToString(buf), nil
}
