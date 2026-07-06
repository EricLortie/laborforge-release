package lifecycle

import (
	"bufio"
	"os"
	"regexp"
	"sort"
	"strings"
	"testing"
)

// TestMCPManifestLoaderProducesEntries asserts the loader walks the
// imports/packages/mcp_servers/ tree and finds manifests with a runtime
// block. Floor is 40 (the current set of in-compose packages with runtime
// blocks). If it ever drops below that the loader regressed or someone
// deleted a manifest without removing the compose service.
func TestMCPManifestLoaderProducesEntries(t *testing.T) {
	ResetManifestCache()
	t.Cleanup(ResetManifestCache)

	infos, pkgs, err := LoadMCPManifestsFromPackages()
	if err != nil {
		t.Fatalf("loader returned error: %v", err)
	}
	if len(infos) == 0 {
		t.Skip("loader returned no entries — likely running outside repo root; loader is exercised by other tests when imports/ is reachable")
	}
	if len(infos) < 40 {
		t.Fatalf("loader found only %d MCP packages with runtime blocks, expected at least 40", len(infos))
	}
	// Pooled topology: several packages can share ONE compose service name
	// (pool members), so the entries list may be longer than the
	// compose-name-keyed package map. The invariant is that the map covers
	// exactly the unique compose names among the entries.
	uniqueNames := make(map[string]struct{}, len(infos))
	for _, info := range infos {
		uniqueNames[info.Name] = struct{}{}
	}
	if len(pkgs) != len(uniqueNames) {
		t.Fatalf("loader pkg-map covers %d compose names, entries carry %d unique names", len(pkgs), len(uniqueNames))
	}
}

// TestMCPManifestLoaderMatchesFallback is the drift-prevention invariant.
// It asserts the manifest-loaded entries and the hardcoded fallback list
// agree on (name, port, category) for every service. If anyone touches one
// without updating the other this test fires immediately at CI time.
//
// Diffs are reported per-service so the test failure tells you exactly which
// service drifted, not just "the sets are different."
func TestMCPManifestLoaderMatchesFallback(t *testing.T) {
	ResetManifestCache()
	t.Cleanup(ResetManifestCache)

	loaded, _, err := LoadMCPManifestsFromPackages()
	if err != nil {
		t.Fatalf("loader returned error: %v", err)
	}
	if len(loaded) == 0 {
		t.Skip("loader returned no entries — running outside repo root")
	}
	fallback := allMCPServersFallback()

	// Services that intentionally live in the fallback list without a
	// matching package manifest. These are infrastructure gateways or
	// host-software bridges — not packaged servers in their own right.
	// Adding to this list requires a one-line justification.
	fallbackOnly := map[string]string{
		"mcp-runtime":       "MCP runtime gateway — proxies external MCP servers, no platform package",
		"mcp-video-editing": "Local video software bridge — host-installed deps, no platform package",
	}

	loadedByName := make(map[string]MCPServerInfo, len(loaded))
	for _, info := range loaded {
		loadedByName[info.Name] = info
	}
	fallbackByName := make(map[string]MCPServerInfo, len(fallback))
	for _, info := range fallback {
		fallbackByName[info.Name] = info
	}

	for name, info := range fallbackByName {
		got, ok := loadedByName[name]
		if !ok {
			if _, allowed := fallbackOnly[name]; allowed {
				continue
			}
			t.Errorf(
				"service %q in hardcoded fallback but no manifest with runtime block. "+
					"Add a `runtime` field to imports/packages/mcp_servers/<id>/manifest.json "+
					"or, if this is a gateway/bridge without its own package, add to fallbackOnly with a reason.",
				name,
			)
			continue
		}
		if got.Port != info.Port {
			t.Errorf("service %q: port drift — manifest=%d fallback=%d", name, got.Port, info.Port)
		}
		if got.Category != info.Category {
			t.Errorf("service %q: category drift — manifest=%q fallback=%q", name, got.Category, info.Category)
		}
		if got.OverlayFile != info.OverlayFile {
			t.Errorf("service %q: overlay drift — manifest=%q fallback=%q", name, got.OverlayFile, info.OverlayFile)
		}
		if got.ComposeProfile != info.ComposeProfile {
			t.Errorf("service %q: compose_profile drift — manifest=%q fallback=%q", name, got.ComposeProfile, info.ComposeProfile)
		}
		if got.RequiresSiblingDir != info.RequiresSiblingDir {
			t.Errorf("service %q: requires_sibling_dir drift — manifest=%q fallback=%q",
				name, got.RequiresSiblingDir, info.RequiresSiblingDir)
		}
	}
	for name := range loadedByName {
		if _, ok := fallbackByName[name]; !ok {
			t.Errorf(
				"service %q has a manifest with runtime block but no entry in allMCPServersFallback. "+
					"Add it to the fallback list so callers running outside the repo also know about it.",
				name,
			)
		}
	}
}

// TestComposeServicesHaveManifestEntries is the compose-side drift check.
// Walks docker/docker-compose.dev.yml looking for `mcp-*` and `liminal-mcp`
// service blocks; asserts each one has a corresponding manifest with a
// runtime.compose_service_name match.
//
// Past incidents this prevents: mcp-scratchpad, mcp-ecosystem-ui,
// mcp-ui-compose, mcp-import-security, mcp-campaigns — every one was a
// compose service added without the matching registry entry; reset silently
// failed to start the container; MCPServerInstance rows pointed at unresolved
// hostnames.
func TestComposeServicesHaveManifestEntries(t *testing.T) {
	ResetManifestCache()
	t.Cleanup(ResetManifestCache)

	composeFile := findComposeFile()
	if composeFile == "" {
		t.Skip("docker/docker-compose.dev.yml not found — running outside repo root")
	}

	composeServices := readComposeMCPServices(t, composeFile)
	if len(composeServices) == 0 {
		t.Fatalf("found 0 mcp-* services in compose %s — parsing regressed?", composeFile)
	}

	manifestNames := make(map[string]struct{})
	for _, n := range ManifestComposeServiceNames() {
		manifestNames[n] = struct{}{}
	}

	// Services that exist in compose but intentionally have NO package
	// manifest (gateway/proxy services, deprecated). When you remove an
	// entry from this list you're saying "this service now needs a
	// manifest with runtime block."
	composeOnlyAllowlist := map[string]string{
		"mcp-runtime":       "MCP runtime gateway — proxies external MCP servers, not itself a packaged server",
		"mcp-video-editing": "Local video software bridge — host-installed deps, no platform package",
	}

	for _, svc := range composeServices {
		if _, ok := manifestNames[svc]; ok {
			continue
		}
		if _, allow := composeOnlyAllowlist[svc]; allow {
			continue
		}
		t.Errorf(
			"compose service %q has no manifest with runtime.compose_service_name=%q. "+
				"Add `runtime` block to the corresponding imports/packages/mcp_servers/<id>/manifest.json, "+
				"or add to composeOnlyAllowlist with a reason. Without this, reset will not start the "+
				"container and any seeded MCPServerInstance will fail with hostname resolution errors.",
			svc, svc,
		)
	}
}

// TestLeanMCPProfileProducesCoherentSet asserts that lean_mcp on dev
// produces a non-empty, minimum-viable MCP set that includes federation.
func TestLeanMCPProfileProducesCoherentSet(t *testing.T) {
	opts := DevProfile()
	opts.ApplyToggle("lean_mcp", true)
	opts.EnsureLeanMCP()
	if len(opts.IncludeOnlyMCP) == 0 {
		t.Fatal("lean_mcp must set IncludeOnlyMCP")
	}

	included := GetMCPServersForProfile(opts)
	if len(included) == 0 {
		t.Fatal("admin-only produced an empty MCP server set")
	}
	if len(included) >= 40 {
		t.Fatalf("admin-only produced %d MCP servers — that's not 'admin-only', that's everything", len(included))
	}

	wantMinimum := []string{
		"mcp-admin",
		"mcp-federation",
		"mcp-platform-gateway",
		"mcp-memory",
		"mcp-content",
	}
	have := make(map[string]struct{}, len(included))
	for _, n := range included {
		have[n] = struct{}{}
	}
	for _, n := range wantMinimum {
		if _, ok := have[n]; !ok {
			t.Errorf("admin-only profile missing required MCP %q (in set: %v)", n, included)
		}
	}

	// Things that must NOT be in admin-only (no tenants → no social)
	wantAbsent := []string{
		"mcp-social",
		"mcp-discovery",
		"mcp-collaboration",
		"mcp-vision",
		"mcp-browser",
	}
	for _, n := range wantAbsent {
		if _, ok := have[n]; ok {
			t.Errorf("admin-only profile should NOT include %q (no tenants / no vision / no browser)", n)
		}
	}
}

// TestAdminOnlyOverridesLaborforgeEnv asserts the profile-env helper emits
// LABORFORGE_ENV=admin_only for the admin-only profile. Compose-file
// interpolation reads this so the seeder picks ADMIN_ONLY_SERVERS — the
// matching set of MCPServerInstance rows.
func TestAdminOnlyOverridesLaborforgeEnv(t *testing.T) {
	opts := DevProfile()
	opts.ApplyToggle("lean_mcp", true)
	overrides := envOverridesForProfile(opts)
	if got := overrides["LABORFORGE_ENV"]; got != "admin_only" {
		t.Fatalf("admin-only LABORFORGE_ENV override = %q, want %q", got, "admin_only")
	}

	// And the merger should actually replace, not duplicate
	base := []string{"LABORFORGE_ENV=local", "HOME=/root"}
	merged := withProfileEnv(opts, base)
	var seenAdmin, seenLocal bool
	for _, kv := range merged {
		if kv == "LABORFORGE_ENV=admin_only" {
			seenAdmin = true
		}
		if kv == "LABORFORGE_ENV=local" {
			seenLocal = true
		}
	}
	if !seenAdmin {
		t.Fatal("withProfileEnv did not inject LABORFORGE_ENV=admin_only for admin-only")
	}
	if seenLocal {
		t.Fatal("withProfileEnv leaked the original LABORFORGE_ENV=local; admin-only must replace it")
	}
}

// TestAdminOnlyMCPSetMatchesPythonEnvProfile asserts the Go AdminOnlyMCPServices
// list matches the Python ADMIN_ONLY_SERVERS set in
// modules/mcp_environment_profiles.py. The two are independent sources of
// truth (one drives `docker compose up`, the other drives MCPServerInstance
// seeding); they must agree to avoid orphan instance rows on the admin-only
// stack.
//
// This is the cross-language invariant test for admin-only specifically.
// When you add/remove a server from AdminOnlyMCPServices() you must also
// update ADMIN_ONLY_SERVERS in Python.
func TestAdminOnlyMCPSetMatchesPythonEnvProfile(t *testing.T) {
	pyPath := findPythonEnvProfiles(t)
	if pyPath == "" {
		t.Skip("modules/mcp_environment_profiles.py not found — running outside repo root")
	}

	pyServers, err := readPythonSet(pyPath, "ADMIN_ONLY_SERVERS")
	if err != nil {
		t.Fatalf("read ADMIN_ONLY_SERVERS from %s: %v", pyPath, err)
	}
	if len(pyServers) == 0 {
		t.Fatal("ADMIN_ONLY_SERVERS empty or unparseable in Python")
	}

	// Convert Go compose-service names (mcp-foo) to Python server names
	// using the manifest's compose_service_name -> server_name mapping
	// (server_name is what Python uses as the env-profile key). Pooled
	// services expand to ALL member server_names — the pool is the atomic
	// startable unit, so including it in admin-only means every member's
	// instance gets seeded on the Python side too.
	goSet := make(map[string]struct{})
	for _, composeName := range AdminOnlyMCPServices() {
		pyNames := ManifestServerNamesForCompose(composeName)
		if len(pyNames) == 0 {
			if fallback := pythonServerNameForCompose(t, composeName); fallback != "" {
				pyNames = []string{fallback}
			}
		}
		if len(pyNames) == 0 {
			t.Errorf("Go admin-only includes %q but no manifest maps that compose name to a server_name", composeName)
			continue
		}
		for _, pyName := range pyNames {
			goSet[pyName] = struct{}{}
		}
	}

	for name := range goSet {
		if _, ok := pyServers[name]; !ok {
			t.Errorf("Go AdminOnlyMCPServices includes %q (server_name) but Python ADMIN_ONLY_SERVERS does not",
				name)
		}
	}
	for name := range pyServers {
		if _, ok := goSet[name]; !ok {
			t.Errorf("Python ADMIN_ONLY_SERVERS includes %q but Go AdminOnlyMCPServices does not",
				name)
		}
	}
}

// TestAllArchetypesParseRoundTrip verifies every declared archetype profile
// is reachable via ParseProfile and produces a non-nil options object. Catches
// the "added to enum but forgot to wire into ParseProfile/GetProfileOptions"
// drift class.
func TestAllArchetypesParseRoundTrip(t *testing.T) {
	for _, p := range AllProfiles() {
		t.Run(string(p), func(t *testing.T) {
			parsed, err := ParseProfile(string(p))
			if err != nil {
				t.Fatalf("ParseProfile(%q) returned error: %v", p, err)
			}
			if parsed != p {
				t.Fatalf("ParseProfile(%q) = %q, want %q", p, parsed, p)
			}
			opts := GetProfileOptions(parsed)
			if opts == nil {
				t.Fatalf("GetProfileOptions(%q) returned nil", parsed)
			}
			if opts.Profile != parsed {
				t.Errorf("GetProfileOptions(%q).Profile = %q, want %q", parsed, opts.Profile, parsed)
			}
			if d := parsed.Describe(); d == "Unknown profile" {
				t.Errorf("profile %q has no Describe() entry", parsed)
			}
		})
	}
}

// TestAllProfilesProduceCoherentSets is the "every reset profile works"
// regression check. For each declared profile it:
//   - resolves options via GetProfileOptions
//   - computes the MCP container set
//   - asserts it's non-empty (unless the profile is explicitly minimal)
//   - asserts every included service name exists in the registry
//   - asserts overlay-gated and missing-sibling services are NEVER included
//
// Catches "profile silently produces empty container set" and "profile
// references an MCP that no longer exists" — both of which would cause reset
// to limp along with degraded state instead of failing loudly.
func TestAllProfilesProduceCoherentSets(t *testing.T) {
	registryByName := make(map[string]MCPServerInfo)
	for _, info := range AllMCPServers() {
		registryByName[info.Name] = info
	}

	for _, p := range AllProfiles() {
		t.Run(string(p), func(t *testing.T) {
			opts := GetProfileOptions(p)
			if opts == nil {
				t.Fatal("GetProfileOptions returned nil")
			}
			included := GetMCPServersForProfile(opts)
			if len(included) == 0 {
				t.Fatalf("profile %q produced empty MCP set — every profile should bring up at least core admin", p)
			}

			// Every included name must exist in the registry
			seen := make(map[string]struct{}, len(included))
			for _, name := range included {
				if _, dup := seen[name]; dup {
					t.Errorf("profile %q includes %q twice", p, name)
				}
				seen[name] = struct{}{}
				info, ok := registryByName[name]
				if !ok {
					t.Errorf("profile %q includes %q but no registry entry exists", p, name)
					continue
				}
				if info.OverlayFile != "" {
					t.Errorf("profile %q includes overlay-gated %q — reset would fail with 'no such service'", p, name)
				}
				// Sibling-gated services are allowed if the sibling dir exists;
				// the gate is already enforced in shouldIncludeMCPServer.
			}

			// Every profile must include mcp-admin (the platform admin tier
			// is the floor)
			if _, ok := seen["mcp-admin"]; !ok {
				t.Errorf("profile %q does not include mcp-admin — every reset must start the platform admin surface", p)
			}

			// Skipped + included must sum to the full registry — every
			// server lands in exactly one bucket.
			skipped := GetSkippedMCPServers(opts)
			total := len(included) + len(skipped)
			if total != len(registryByName) {
				t.Errorf("profile %q: included(%d) + skipped(%d) = %d, expected %d (full registry)",
					p, len(included), len(skipped), total, len(registryByName))
			}

			// Overlay-gated services must always be in skipped (never started
			// by the default compose-up flow).
			for _, info := range registryByName {
				if info.OverlayFile == "" {
					continue
				}
				if _, ok := seen[info.Name]; ok {
					t.Errorf("profile %q includes overlay-gated %q — should always be skipped", p, info.Name)
				}
			}
		})
	}
}

// =============================================================================
// Helpers
// =============================================================================

var mcpServiceLine = regexp.MustCompile(`^  (mcp-[a-z0-9-]+|liminal-mcp):\s*$`)

// findPythonEnvProfiles walks up from the test working dir to locate
// modules/mcp_environment_profiles.py. Returns empty string when not found
// (test should skip).
func findPythonEnvProfiles(t *testing.T) string {
	t.Helper()
	dir, err := os.Getwd()
	if err != nil {
		return ""
	}
	for {
		candidate := dir + string(os.PathSeparator) + "modules" + string(os.PathSeparator) + "mcp_environment_profiles.py"
		if _, err := os.Stat(candidate); err == nil {
			return candidate
		}
		parent := dirOf(dir)
		if parent == dir {
			return ""
		}
		dir = parent
	}
}

func dirOf(p string) string {
	for i := len(p) - 1; i >= 0; i-- {
		if p[i] == '/' || p[i] == '\\' {
			return p[:i]
		}
	}
	return p
}

// pythonServerNameForCompose looks up the manifest's server_name (Python
// identifier) for a compose service name. Falls back to a hyphen→underscore
// conversion when no manifest is found (admin-only services should all
// have manifests, but the conversion guards against test fragility).
func pythonServerNameForCompose(t *testing.T, composeName string) string {
	t.Helper()
	if name := ManifestServerNameForCompose(composeName); name != "" {
		return name
	}
	// mcp-foo-bar -> foo_bar (best-effort fallback)
	trimmed := strings.TrimPrefix(composeName, "mcp-")
	return strings.ReplaceAll(trimmed, "-", "_")
}

// pySetLine matches `'name',` inside a Python set literal. Extracts `name`.
var pySetLine = regexp.MustCompile(`^\s*['"]([a-zA-Z0-9_\-]+)['"]\s*,?\s*(?:#.*)?$`)

// readPythonSet finds `<setName> = { ... }` in a Python file and returns
// the set of string literals inside. Hand-rolled rather than running Python
// because the test should work in pure-Go CI.
func readPythonSet(path, setName string) (map[string]struct{}, error) {
	f, err := os.Open(path)
	if err != nil {
		return nil, err
	}
	defer f.Close()

	out := make(map[string]struct{})
	header := setName + " = {"
	headerSeen := false
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 1<<20), 1<<20)
	for scanner.Scan() {
		line := scanner.Text()
		if !headerSeen {
			if strings.Contains(line, header) {
				headerSeen = true
			}
			continue
		}
		// Closing brace ends the set
		if strings.TrimSpace(line) == "}" {
			break
		}
		// Members are single-quoted (Python style)
		if m := pySetLine.FindStringSubmatch(line); m != nil {
			out[m[1]] = struct{}{}
		}
	}
	if err := scanner.Err(); err != nil {
		return nil, err
	}
	return out, nil
}

// readComposeMCPServices parses the dev compose YAML for top-level service
// names matching `mcp-*` or `liminal-mcp`. Light-touch — no yaml.v3 dep,
// just a regex matching the leading-2-spaces declaration shape.
func readComposeMCPServices(t *testing.T, path string) []string {
	t.Helper()
	f, err := os.Open(path)
	if err != nil {
		t.Fatalf("open compose: %v", err)
	}
	defer f.Close()

	var services []string
	seen := make(map[string]struct{})
	scanner := bufio.NewScanner(f)
	scanner.Buffer(make([]byte, 1<<20), 1<<20)
	for scanner.Scan() {
		line := scanner.Text()
		m := mcpServiceLine.FindStringSubmatch(line)
		if m == nil {
			continue
		}
		name := m[1]
		if _, dup := seen[name]; dup {
			continue
		}
		seen[name] = struct{}{}
		services = append(services, name)
	}
	if err := scanner.Err(); err != nil {
		t.Fatalf("scan compose: %v", err)
	}
	sort.Strings(services)
	return services
}

// unused-but-handy: keeps an extra anchor for grep/audit so the regex stays
// findable when someone is hunting for compose-parsing logic.
var _ = strings.ToLower
