package lifecycle

// Per-profile environment overrides for docker compose interpolation.
//
// Background: the dev compose file interpolates a handful of platform env vars
// (LABORFORGE_ENV, APP_SECRET, etc.) with `${VAR:-default}` syntax. Reset
// profiles like admin_only need to override these so the seeded
// MCPServerInstance rows align with the containers the CLI actually starts.
//
// withProfileEnv returns a [name=value, ...] env slice (the format
// exec.Cmd.Env wants) with profile-specific overrides applied on top of the
// caller's environment. Pass to exec.Cmd.Env directly:
//
//	cmd := executil.Command("docker", "compose", ...)
//	cmd.Env = withProfileEnv(opts, os.Environ())
//
// Adding a new profile-driven env var:
//   - Add it to the `overrides` map in envOverridesForProfile
//   - Wire it into the compose file with ${NAME:-default} interpolation
//   - Document the binding in the profile constructor comment

// envOverridesForProfile computes the set of env-var overrides this reset
// profile wants applied to the compose process. Returns name->value pairs.
// Empty map means "no overrides — caller's env is used as-is."
func envOverridesForProfile(opts *ResetOptions) map[string]string {
	if opts == nil {
		return nil
	}
	opts.EnsureLeanMCP()
	overrides := make(map[string]string)
	if opts.LeanMCP || len(opts.IncludeOnlyMCP) > 0 {
		overrides["LABORFORGE_ENV"] = "admin_only"
	}
	switch opts.Profile {
	case ProfileMinimal:
		if _, set := overrides["LABORFORGE_ENV"]; !set {
			overrides["LABORFORGE_ENV"] = "minimal"
		}
	case ArchetypeLocalOllama:
		if _, set := overrides["LABORFORGE_ENV"]; !set {
			overrides["LABORFORGE_ENV"] = "minimal"
		}
	}
	// UseLocalModels doesn't change MCP env profile but does change provider
	// resolution — handled by GetEnvVars() / seeder overlay, not here.
	return overrides
}

// withProfileEnv merges envOverridesForProfile on top of the supplied base
// environment (typically os.Environ()) and returns the merged slice. Existing
// values are overwritten by the profile overrides — the profile is the
// authoritative source for these specific vars.
func withProfileEnv(opts *ResetOptions, base []string) []string {
	overrides := envOverridesForProfile(opts)
	if len(overrides) == 0 {
		return base
	}
	out := make([]string, 0, len(base)+len(overrides))
	for _, kv := range base {
		eq := -1
		for i := 0; i < len(kv); i++ {
			if kv[i] == '=' {
				eq = i
				break
			}
		}
		if eq < 0 {
			out = append(out, kv)
			continue
		}
		key := kv[:eq]
		if _, override := overrides[key]; override {
			// Drop the base value; we'll append the override below.
			continue
		}
		out = append(out, kv)
	}
	for k, v := range overrides {
		out = append(out, k+"="+v)
	}
	return out
}
