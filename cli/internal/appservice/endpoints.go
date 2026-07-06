package appservice

import (
	"os"
	"strings"
)

// Local stack endpoints — the single source of truth for where the desktop app
// reaches the running LaborForge. Two origins:
//   - the API (server-side fetches: ecosystems, stats)
//   - the frontend (what the "Open site" buttons navigate to)
//
// Both default to the dev-compose host ports and are overridable for non-default
// setups via env. Resolved once in New() and held on the Service; nothing else
// hardcodes a port or hostname.
const (
	defaultAPIURL      = "http://localhost:17000"
	defaultFrontendURL = "http://localhost:17003"

	envAPIURL      = "LABORFORGE_API_URL"
	envFrontendURL = "LABORFORGE_FRONTEND_URL"
)

func resolveAPIURL() string      { return originFromEnv(envAPIURL, defaultAPIURL) }
func resolveFrontendURL() string { return originFromEnv(envFrontendURL, defaultFrontendURL) }

func originFromEnv(key, def string) string {
	if u := strings.TrimSpace(os.Getenv(key)); u != "" {
		return strings.TrimRight(u, "/")
	}
	return def
}
