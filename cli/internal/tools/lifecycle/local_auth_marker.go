package lifecycle

import (
	"os"
	"path/filepath"
)

// ensureLocalAuthBypassMarker creates config/local_auth_bypass.flag — the
// last link in the dev auth-bypass gate chain (modules/dev/local_auth.py).
//
// The chain is deliberately belt-and-braces: the bypass activates only when
// ALL of these hold — ENVIRONMENT=development (explicit; unset is production
// and fail-closed), the LABORFORGE_LOCAL_AUTH_BYPASS env var carries the
// magic value, the request host is local, AND this marker file exists. The
// dev compose ships the first two; the marker is the operator-intent bit
// that lives on disk, is gitignored, and is asserted ABSENT by the
// production boot assertion. Creating it here — at the same dev-reset
// chokepoint that provisions docker/.env secrets — is what makes a fresh
// clone's first login actually work (the Console's "Superadmin access"
// button), instead of dead-ending at a password form no seeded user can
// pass (the 2026-07-03 first-login wall).
//
// Idempotent: an existing marker is left untouched. Delete the file to
// disable the bypass on your machine.
func ensureLocalAuthBypassMarker(repoRoot string) error {
	path := filepath.Join(repoRoot, "config", "local_auth_bypass.flag")
	if _, err := os.Stat(path); err == nil {
		return nil
	}
	content := `Local dev auth bypass marker.

Created by the dev reset (lf reset / Console Setup) so the Console's
"Superadmin access" sign-in works on a local development stack.

This file alone grants nothing: the API also requires ENVIRONMENT=development
(explicit), the LABORFORGE_LOCAL_AUTH_BYPASS env value, and a local request
host (see modules/dev/local_auth.py). Production boots assert this file is
absent. Gitignored. Delete it to disable local bypass sign-in.
`
	if err := os.MkdirAll(filepath.Dir(path), 0o755); err != nil {
		return err
	}
	return os.WriteFile(path, []byte(content), 0o600)
}
