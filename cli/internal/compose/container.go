package compose

// DefaultContainerName resolves the runtime container name for a
// compose service, intended for tool callers that don't otherwise need
// to own a “*Context“.
//
// Uses “NewContext“ to pick up the right project name (so prod
// containers like “laborforge-prod-api-1“ resolve correctly when run
// from a prod environment), with a fallback to the dev project name
// (“laborforge-dev-<service>-1“) when compose can't be located.
// That fallback is intentional: dev-side CLI tools (backup, seed,
// migrate, federation diagnostics) target the dev stack by default and
// shouldn't fail just because the operator ran “lf“ from outside
// the checkout — the dev container name is the same shape they used to
// hardcode.
//
// Operators who explicitly want prod resolution set “LABORFORGE_ROOT“
// + their compose file under “docker/docker-compose.yml“ (no .dev
// suffix). The walk-up resolution in “NewContext“ will find it.
//
// Pre-existing hardcoded “laborforge-dev-<svc>-1“ strings across the
// tool packages should migrate to this helper so prod deployments stop
// silently targeting nonexistent dev containers.
func DefaultContainerName(service string) string {
	if ctx, err := NewContext("", EnvDev); err == nil {
		return ctx.GetContainerName(service)
	}
	return "laborforge-dev-" + service + "-1"
}
