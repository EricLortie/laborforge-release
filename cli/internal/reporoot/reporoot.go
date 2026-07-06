// Package reporoot is the single source of truth for resolving "where is
// the LaborForge checkout" from the environment.
//
// Three env vars historically meant the same thing, each read by a
// different subsystem: LABORFORGE_ROOT (compose context),
// LABORFORGE_REPO (app-service lifecycle), and LABORFORGE_REPO_ROOT
// (persona loading). LABORFORGE_ROOT is the primary, documented
// variable; the other two are accepted as aliases so existing operator
// setups keep working.
package reporoot

import (
	"os"
	"strings"
)

// PrimaryEnv is the documented env var operators should set.
const PrimaryEnv = "LABORFORGE_ROOT"

// envVars lists every accepted variable, primary first. Order is the
// resolution precedence.
var envVars = []string{
	PrimaryEnv,
	"LABORFORGE_REPO",      // legacy alias (app-service lifecycle)
	"LABORFORGE_REPO_ROOT", // legacy alias (persona loading)
}

// FromEnv returns the checkout root from the environment, or "" when
// none of the accepted variables is set (after trimming whitespace).
// No stat is performed — if the operator set it, that's the answer.
func FromEnv() string {
	for _, key := range envVars {
		if v := strings.TrimSpace(os.Getenv(key)); v != "" {
			return v
		}
	}
	return ""
}

// EnvHint names the primary variable and its aliases for error messages,
// so operators learn the canonical name wherever the failure surfaces.
func EnvHint() string {
	return PrimaryEnv + " (aliases: " + strings.Join(envVars[1:], ", ") + ")"
}
