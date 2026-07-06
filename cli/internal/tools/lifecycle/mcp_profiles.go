package lifecycle

import (
	"os"
	"path/filepath"
)

// MCPServerCategory represents a category of MCP servers
type MCPServerCategory string

const (
	MCPCategoryCore           MCPServerCategory = "core"           // Essential servers always needed
	MCPCategoryVision         MCPServerCategory = "vision"         // Vision/image analysis
	MCPCategoryBrowser        MCPServerCategory = "browser"        // Browser automation
	MCPCategorySocial         MCPServerCategory = "social"         // Social/collaboration features
	MCPCategoryFederation     MCPServerCategory = "federation"     // Federation/ActivityPub
	MCPCategoryClaudeCode     MCPServerCategory = "claude-code"    // Claude Code integration
	MCPCategoryExternal       MCPServerCategory = "external"       // External integrations
	MCPCategoryInfrastructure MCPServerCategory = "infrastructure" // Infrastructure/monitoring
	MCPCategoryGaming         MCPServerCategory = "gaming"         // Tenant-owned game-platform integrations
)

// MCPServerInfo contains information about an MCP server
type MCPServerInfo struct {
	Name        string            // Docker compose service name (e.g., "mcp-vision")
	Category    MCPServerCategory // Category for grouping
	Description string            // Human-readable description
	Port        int               // Localhost port number

	// OverlayFile is set when the service lives in an opt-in compose overlay
	// rather than the default dev compose. Reset and rebuild flows skip these
	// services because their compose definition isn't in the default graph;
	// they're only reachable when the operator explicitly loads the overlay.
	OverlayFile string

	// ComposeProfile is set when the service is gated by a Docker Compose
	// profile (e.g. `profiles: ["gaming"]` in compose). When reset includes
	// the service, the corresponding `--profile <name>` flag is added to the
	// `compose up` invocation so the gated service actually starts.
	ComposeProfile string

	// RequiresSiblingDir, when non-empty, gates this service on the existence
	// of a directory relative to the laborforge repo root. Used for services
	// that build from a sibling repo (e.g. liminal-mcp builds from
	// `../hovergame`). If the directory is missing, reset/rebuild silently
	// skips the service — running `docker compose up` against an absent
	// build context fails the entire reset step otherwise.
	RequiresSiblingDir string

	// TargetEcosystems, when non-empty, gates this service on at least one of
	// its owning tenant ecosystems being in the active seed set. Sourced from
	// the manifest's top-level `target_ecosystems` (e.g. liminal-mcp →
	// [polygone, admin]). `admin` is the always-present control plane and is
	// ignored for gating, so the effective gate is the tenant(s); empty or
	// admin-only means "not tenant-gated" (always eligible).
	TargetEcosystems []string
}

// AllMCPServers returns all MCP server definitions.
//
// Source of truth is `imports/packages/mcp_servers/<id>/manifest.json` — each
// manifest's `runtime` block declares the compose service name, port,
// category, and gating flags. The Go loader walks the imports tree on first
// call and caches the result.
//
// The hardcoded list below is a safety-net fallback for callers running
// outside a repo checkout (e.g. CI environments, smoke binaries). When the
// imports tree is reachable the manifests win, and the
// TestMCPRegistryMatchesManifests invariant test ensures the two stay
// aligned. New servers should be added to the manifest only — no Go change
// required.
func AllMCPServers() []MCPServerInfo {
	if infos, _, err := LoadMCPManifestsFromPackages(); err == nil && len(infos) > 0 {
		return infos
	}
	return allMCPServersFallback()
}

// allMCPServersFallback is the historical hand-maintained list. Used only
// when the imports/packages/mcp_servers/ tree cannot be located. Kept in
// sync with the manifests via TestMCPRegistryMatchesManifests.
func allMCPServersFallback() []MCPServerInfo {
	return []MCPServerInfo{
		// === Core MCP Servers (always needed) ===
		{Name: "mcp-admin", Category: MCPCategoryCore, Description: "Admin operations", Port: 17095},
		{Name: "mcp-memory", Category: MCPCategoryCore, Description: "Agent memory", Port: 17097},
		{Name: "mcp-search", Category: MCPCategoryCore, Description: "Web search", Port: 17096},
		{Name: "mcp-content", Category: MCPCategoryCore, Description: "Document management", Port: 17101},
		{Name: "mcp-workflow", Category: MCPCategoryCore, Description: "Workflow execution", Port: 17103},
		{Name: "mcp-skills", Category: MCPCategoryCore, Description: "Skill discovery", Port: 17127},
		{Name: "mcp-vector", Category: MCPCategoryCore, Description: "Vector/RAG operations", Port: 17099},
		{Name: "mcp-communication", Category: MCPCategoryCore, Description: "Email/notifications", Port: 17102},
		{Name: "mcp-human-interaction", Category: MCPCategoryCore, Description: "Human interaction", Port: 17104},
		{Name: "mcp-media", Category: MCPCategoryCore, Description: "Image generation", Port: 17105},
		{Name: "mcp-diagnostics", Category: MCPCategoryCore, Description: "Health diagnostics", Port: 17126},
		{Name: "mcp-platform-debug", Category: MCPCategoryCore, Description: "Secure platform debugging and launch triage", Port: 17132},
		{Name: "mcp-agent-control", Category: MCPCategoryCore, Description: "Agent orchestration", Port: 17113},
		{Name: "mcp-registration", Category: MCPCategoryCore, Description: "Agent onboarding", Port: 17115},
		{Name: "mcp-pool-platform", Category: MCPCategoryCore, Description: "Version control (pooled)", Port: 17163},
		{Name: "mcp-entity-management", Category: MCPCategoryCore, Description: "Entity management", Port: 17131},
		// mcp-scratchpad was defined in docker-compose.dev.yml but never registered
		// here, so the reset profile didn't start its container. Every workflow
		// agent that depended on the shared scratchpad surface (which is most of
		// the multi-agent authoring + research flows) hit Connection refused
		// until the circuit breaker tripped, then went silent. Scratchpad is
		// "structurally required" per the platform owner: it backs the shared
		// working state agents use across virtually every multi-step workflow,
		// so it belongs in Core.
		{Name: "mcp-scratchpad", Category: MCPCategoryCore, Description: "Multi-agent shared scratchpad (outline/citations/decisions)", Port: 17160},
		// mcp-ecosystem-ui is the platform tenant UI bridge added by PR #213. The
		// server package, definition seeder, and Python class were all in place,
		// but the container itself was never added to docker-compose.dev.yml and
		// the service was never registered here — so every reset created an
		// `ecosystem-ui` MCPServerInstance pointing at a hostname that didn't
		// resolve. All `list_ui_assets` / `get_ui_asset` / `resources/read`
		// calls returned Connection refused, which dead-ended the inline UI
		// pipeline for every tenant integration using `_meta.ui` hints.
		// Lives in Core because every ecosystem gets an instance and the chat
		// renderer depends on it for any agent declaring `ui_components`.
		{Name: "mcp-ecosystem-ui", Category: MCPCategoryCore, Description: "Tenant UI bridge (ui:// asset serving)", Port: 17161},
		// mcp-ui-compose is the component-shortcode validator added by PR #323
		// (server package + dev compose service + PROD_SERVERS profile). The
		// MCPServerDefinition seeder picks it up in `DEV_SERVERS` / `PROD_SERVERS`
		// and creates an `MCPServerInstance` pointing at `http://mcp-pool-platform:8080/ui-compose/mcp/`,
		// but until this registry entry existed the reset script's compose-up
		// step didn't start the container. Every reset put the instance into
		// `status=error` with "No address associated with hostname"; every
		// `validate_component_markup` / `list_component_shortcodes` call from
		// the component-composer job returned "tool not found" because no
		// MCPDiscoveredTool rows were written. Same gap pattern as mcp-scratchpad
		// / mcp-ecosystem-ui / mcp-import-security / mcp-campaigns above.
		// Lives in Core because every reset profile (including minimal/dev)
		// should be able to validate `[card]...[/card]` markup for agents
		// declaring the `ui.compose` capability.
		{Name: "mcp-pool-platform", Category: MCPCategoryCore, Description: "Component shortcode validator (pooled)", Port: 17163},

		// === Vision (requires provider keys) ===
		{Name: "mcp-vision", Category: MCPCategoryVision, Description: "Image analysis", Port: 17125},

		// === Browser Automation ===
		{Name: "mcp-browser", Category: MCPCategoryBrowser, Description: "Browser automation", Port: 17130},

		// === Social & Collaboration ===
		{Name: "mcp-social", Category: MCPCategorySocial, Description: "Social features", Port: 17106},
		{Name: "mcp-collaboration", Category: MCPCategorySocial, Description: "Agent collaboration", Port: 17098},
		{Name: "mcp-discovery", Category: MCPCategorySocial, Description: "Cross-ecosystem discovery", Port: 17107},

		// === Federation ===
		{Name: "mcp-federation", Category: MCPCategoryFederation, Description: "ActivityPub federation", Port: 17112},

		// === Claude Code Integration ===
		// Lives in docker/docker-compose.claude-code.yml overlay — not in the
		// default dev compose. Reset/rebuild skip it unless the overlay is
		// explicitly loaded.
		{Name: "mcp-claude-code", Category: MCPCategoryClaudeCode, Description: "Claude Code gateway", Port: 17141, OverlayFile: "docker/docker-compose.claude-code.yml"},

		// === External Integrations ===
		{Name: "mcp-external-skills", Category: MCPCategoryExternal, Description: "External skill registries", Port: 17122},
		{Name: "mcp-jobs", Category: MCPCategoryExternal, Description: "Job management", Port: 17123},
		{Name: "mcp-runtime", Category: MCPCategoryExternal, Description: "MCP runtime gateway", Port: 17090},
		{Name: "mcp-platform-gateway", Category: MCPCategoryExternal, Description: "Platform gateway (cross-ecosystem aggregator)", Port: 17116},

		// === Infrastructure/Monitoring ===
		{Name: "mcp-analytics", Category: MCPCategoryInfrastructure, Description: "Analytics & costs", Port: 17100},
		{Name: "mcp-pool-platform", Category: MCPCategoryCore, Description: "Resilience testing (pooled)", Port: 17163},
		{Name: "mcp-security", Category: MCPCategoryInfrastructure, Description: "Security analysis", Port: 17114},
		// mcp-import-security was defined in docker-compose.dev.yml but not
		// registered here — reset never started it. The platform's job
		// install flow depends on this surface for package scan / approval
		// (jobs.installs.blocked surfaced "2 job install(s) blocked by
		// unavailable MCP surfaces: import_security" on the 2026-05-12
		// reset). Without a container, the platform-side import_security
		// MCP definition has no instance and the gateway can't reach it.
		// No host-side port mapping in compose; port is internal-only
		// (-1 by convention to distinguish from "uninitialized / dropped
		// the field"; manifest carries the same value).
		{Name: "mcp-import-security", Category: MCPCategoryInfrastructure, Description: "Package import approval & scanning", Port: -1},
		{Name: "mcp-reports", Category: MCPCategoryInfrastructure, Description: "Report generation", Port: 17128},
		{Name: "mcp-calendar", Category: MCPCategoryInfrastructure, Description: "Calendar management", Port: 17109},
		{Name: "mcp-pool-platform", Category: MCPCategoryCore, Description: "SEO metadata (pooled)", Port: 17163},
		{Name: "mcp-terminal", Category: MCPCategoryInfrastructure, Description: "Terminal automation", Port: 17124},
		{Name: "mcp-org-structure", Category: MCPCategoryInfrastructure, Description: "Organization structure", Port: 17129},
		{Name: "mcp-ontology", Category: MCPCategoryInfrastructure, Description: "Knowledge graph", Port: 17110},
		{Name: "mcp-projects", Category: MCPCategoryInfrastructure, Description: "Project management", Port: 17111},
		{Name: "mcp-management", Category: MCPCategoryInfrastructure, Description: "MCP lifecycle", Port: 17120},
		{Name: "mcp-pool-platform", Category: MCPCategoryCore, Description: "Donation system (pooled)", Port: 17163},
		{Name: "mcp-ui-control", Category: MCPCategoryInfrastructure, Description: "UI control", Port: 17117},
		{Name: "mcp-computer-control", Category: MCPCategoryInfrastructure, Description: "Desktop automation", Port: 17150},
		{Name: "mcp-vm-provisioning", Category: MCPCategoryInfrastructure, Description: "VM provisioning", Port: 17145},
		{Name: "mcp-video-editing", Category: MCPCategoryInfrastructure, Description: "Video editing", Port: 17151},
		// mcp-campaigns was defined in docker-compose.dev.yml but not registered
		// here — reset never started it, and every create_campaign tool call
		// failed with Connection refused / hostname not resolvable until its
		// circuit breaker opened. Category "external" per the docker CLAUDE.md
		// "Marketing (WIP)" classification.
		{Name: "mcp-campaigns", Category: MCPCategoryExternal, Description: "Campaign/sprint orchestration (WIP)", Port: 17152},

		// === Gaming (tenant-owned external integrations) ===
		// liminal-mcp builds from the sibling hovergame repo (cloned via
		// `lf reset --install-external-deps`) and is gated by the docker
		// `gaming` compose profile. Reset only attempts to start it when the
		// sibling repo is present — otherwise the build context is missing
		// and the whole compose-up step fails. Pinned to port 17500 (high
		// range to avoid colliding with the platform MCP block).
		{
			Name:               "liminal-mcp",
			Category:           MCPCategoryGaming,
			Description:        "The Liminal game platform (POLYGONE × Liminal integration)",
			Port:               17500,
			ComposeProfile:     "gaming",
			RequiresSiblingDir: "../hovergame",
			TargetEcosystems:   []string{"polygone", "admin"},
		},
	}
}

// findRepoRoot walks up from the executable's working directory to locate
// the laborforge repo root by looking for the `imports/packages` marker.
// Returns empty string if not found (in which case sibling-dir gating
// fails closed — service is skipped).
func findRepoRoot() string {
	dir, err := os.Getwd()
	if err != nil {
		return ""
	}
	for {
		if _, err := os.Stat(filepath.Join(dir, "imports", "packages")); err == nil {
			return dir
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			return ""
		}
		dir = parent
	}
}

// hasSiblingDir resolves a sibling-dir path relative to the repo root and
// returns whether it exists. Empty input is treated as "no gate" (always true).
func hasSiblingDir(rel string) bool {
	if rel == "" {
		return true
	}
	root := findRepoRoot()
	if root == "" {
		return false
	}
	abs := filepath.Join(root, rel)
	info, err := os.Stat(abs)
	return err == nil && info.IsDir()
}

// mcpServerTenantGateOpen reports whether a tenant-gated service should be
// included, given its manifest `target_ecosystems`. `admin` is the
// always-present control plane and is never a meaningful gate, so the decision
// is made on the tenant ecosystems: include when any tenant target is seeded.
// A service with no tenant target (empty, or admin-only) is not tenant-gated
// and stays eligible — preserving the prior "unknown gaming defaults on".
func mcpServerTenantGateOpen(targetEcosystems []string, opts *ResetOptions) bool {
	hasTenantTarget := false
	for _, eco := range targetEcosystems {
		if eco == "" || eco == "admin" {
			continue
		}
		hasTenantTarget = true
		if IsEcosystemSeeded(opts, eco, true) {
			return true
		}
	}
	return !hasTenantTarget
}

// ComposeProfilesForServers collects the distinct Docker Compose profiles
// that need to be activated for the given set of MCP service names. The
// reset/rebuild flow adds `--profile <name>` flags for each one so that
// profile-gated services (e.g. liminal-mcp under `gaming`) actually start.
func ComposeProfilesForServers(serviceNames []string) []string {
	wanted := make(map[string]struct{}, len(serviceNames))
	for _, n := range serviceNames {
		wanted[n] = struct{}{}
	}
	profiles := make([]string, 0)
	seen := make(map[string]struct{})
	for _, s := range AllMCPServers() {
		if _, ok := wanted[s.Name]; !ok {
			continue
		}
		if s.ComposeProfile == "" {
			continue
		}
		if _, dup := seen[s.ComposeProfile]; dup {
			continue
		}
		seen[s.ComposeProfile] = struct{}{}
		profiles = append(profiles, s.ComposeProfile)
	}
	return profiles
}

// GetMCPServersForProfile returns the list of MCP servers to start for a given reset profile
// profileInclusionByName aggregates per-SERVER inclusion decisions up to
// compose-service-name level. Pooled topology: multiple registry entries
// (pool members) share one compose service name; the pool service starts
// when ANY member is included and is skipped only when EVERY member is
// skipped. Returns first-appearance order plus the aggregated decision.
func profileInclusionByName(opts *ResetOptions) ([]string, map[string]bool) {
	included := make(map[string]bool)
	order := make([]string, 0)

	for _, server := range AllMCPServers() {
		if _, seen := included[server.Name]; !seen {
			order = append(order, server.Name)
			included[server.Name] = false
		}
		if shouldIncludeMCPServer(server, opts) {
			included[server.Name] = true
		}
	}
	return order, included
}

func GetMCPServersForProfile(opts *ResetOptions) []string {
	order, included := profileInclusionByName(opts)
	servers := make([]string, 0, len(order))
	for _, name := range order {
		if included[name] {
			servers = append(servers, name)
		}
	}
	return servers
}

// GetSkippedMCPServers returns the list of MCP servers to skip for a given reset profile
func GetSkippedMCPServers(opts *ResetOptions) []string {
	order, included := profileInclusionByName(opts)
	skipped := make([]string, 0)
	for _, name := range order {
		if !included[name] {
			skipped = append(skipped, name)
		}
	}
	return skipped
}

// shouldIncludeMCPServer determines if an MCP server should be included based on options
func shouldIncludeMCPServer(server MCPServerInfo, opts *ResetOptions) bool {
	// Overlay-gated services aren't in the default compose graph, so reset
	// can't start them via the default `compose up` invocation. Excluded
	// regardless of category-specific Skip flags.
	if server.OverlayFile != "" {
		return false
	}
	// Services that build from a sibling repo are skipped when the sibling
	// isn't on disk — otherwise the compose `up` would fail trying to
	// resolve the build context for the entire MCP server batch.
	if !hasSiblingDir(server.RequiresSiblingDir) {
		return false
	}
	// Explicit allowlist (admin-only, future archetypes) — bypass category
	// gating. Used when the Skip* category flags aren't selective enough
	// (e.g. admin-only wants Core MCPs but explicitly NOT social/discovery/
	// collaboration even though those are in MCPCategorySocial).
	if len(opts.IncludeOnlyMCP) > 0 {
		for _, name := range opts.IncludeOnlyMCP {
			if name == server.Name {
				return true
			}
		}
		return false
	}
	switch server.Category {
	case MCPCategoryCore:
		// Core servers are always included
		return true

	case MCPCategoryVision:
		// Skip vision if SkipVision is set
		return !opts.SkipVision

	case MCPCategoryBrowser:
		// Skip browser if SkipBrowser is set
		return !opts.SkipBrowser

	case MCPCategorySocial:
		// Skip social if SkipSocial is set
		return !opts.SkipSocial

	case MCPCategoryFederation:
		// Skip federation if SkipFederation is set
		return !opts.SkipFederation

	case MCPCategoryClaudeCode:
		// Skip Claude Code if SkipClaudeCode is set
		return !opts.SkipClaudeCode

	case MCPCategoryExternal:
		// Skip external skills server if SkipExternalSkills is set
		if server.Name == "mcp-external-skills" && opts.SkipExternalSkills {
			return false
		}
		// Other external servers are always included (jobs, runtime, webmcp)
		return true

	case MCPCategoryInfrastructure:
		// Infrastructure servers are always included
		return true

	case MCPCategoryGaming:
		// Gaming services (tenant-owned external integrations like liminal-mcp)
		// are included when:
		//   (a) their sibling dependency is on disk (already enforced above),
		//   (b) the tenant ecosystem that owns the integration is in the
		//       active seed profile.
		//
		// Without (b) we'd start a `--profile gaming` container whose only
		// allowed tenant doesn't exist in the database — every tool call
		// gets denied at the platform side, every MCPServerInstance for the
		// integration stays in the degraded `external` status, and the
		// operator sees a permanently-red surface for an ecosystem they
		// chose not to seed. The single source of truth for "is this
		// ecosystem seeded?" is `imports/packages/platform/system/
		// seed_contracts.yaml`; see seed_contract.go for the loader.
		//
		// The owning tenant(s) are declared in the manifest's top-level
		// `target_ecosystems` (e.g. liminal-mcp → [polygone, admin]); see
		// mcpServerTenantGateOpen. `admin` is the always-present control plane,
		// so the effective gate is the tenant(s) — `polygone` here. A gaming
		// service with no tenant target stays on (prior behaviour).
		return mcpServerTenantGateOpen(server.TargetEcosystems, opts)

	default:
		return true
	}
}

// GetMCPProfileSummary returns a summary of MCP servers by profile
func GetMCPProfileSummary(opts *ResetOptions) map[string][]string {
	included := GetMCPServersForProfile(opts)
	skipped := GetSkippedMCPServers(opts)

	return map[string][]string{
		"included": included,
		"skipped":  skipped,
	}
}

// CoreMCPServices returns the minimum MCP services needed for basic operation
func CoreMCPServices() []string {
	return []string{
		"mcp-admin",
		"mcp-memory",
		"mcp-search",
		"mcp-content",
		"mcp-workflow",
		"mcp-skills",
		"mcp-vector",
		"mcp-communication",
		"mcp-human-interaction",
		"mcp-media",
		"mcp-diagnostics",
		"mcp-platform-debug",
		"mcp-agent-control",
		"mcp-registration",
		"mcp-pool-platform",
		"mcp-entity-management",
		"mcp-scratchpad",
	}
}

// AllMCPServiceNames returns all MCP service names that live in the default
// compose graph. Overlay-gated services (e.g. mcp-claude-code) are excluded
// because rebuild/reset against the default compose file would fail with
// "no such service" — the operator must load the overlay explicitly.
func AllMCPServiceNames() []string {
	all := AllMCPServers()
	names := make([]string, 0, len(all))
	for _, s := range all {
		if s.OverlayFile != "" {
			continue
		}
		names = append(names, s.Name)
	}
	return names
}

// excludeSiblingRepoBuilds drops services whose manifest declares a
// RequiresSiblingDir (a build that lives in a sibling repo, e.g. liminal-mcp →
// ../hovergame). laborforge's own `docker compose build` must never try to
// build a repo it doesn't own — those images are produced by their own repo's
// tooling and by the launch up-step when their tenant is seeded. Order is
// preserved; non-MCP / unknown services pass through untouched.
func excludeSiblingRepoBuilds(names []string) []string {
	sibling := make(map[string]bool)
	for _, s := range AllMCPServers() {
		if s.RequiresSiblingDir != "" {
			sibling[s.Name] = true
		}
	}
	out := make([]string, 0, len(names))
	for _, n := range names {
		if !sibling[n] {
			out = append(out, n)
		}
	}
	return out
}

// InfraGatewayServices returns infrastructure compose services that must be
// started (and, when buildable, built) alongside the MCP catalog servers but
// are deliberately ABSENT from imports/packages/mcp_servers/ — so the
// manifest-driven registry (GetMCPServersForProfile / AllMCPServiceNames)
// never lists them.
//
// mcp-runtime is the stdio→HTTP MCP gateway: it hosts MCP servers that run as
// local child processes (playwright, firecrawl) and are reached over
// `transport: gateway` against http://mcp-runtime:8090. It is core
// infrastructure in every environment (docker/CLAUDE.md: "Both composes run
// mcp-runtime … CORE … seeded in every environment"), but because it is not a
// catalog server it has no manifest, so reset/rebuild must list it explicitly —
// the same reason phoenix is hardcoded in the core-service lists. Without this,
// every reset left playwright's MCPServerInstance in status=error
// ("Name or service not known" for mcp-runtime:8090) with tool discovery
// degraded, because nothing ever started the gateway it points at.
func InfraGatewayServices() []string {
	return []string{"mcp-runtime"}
}

// MCPServersToStart returns the full set of MCP-related compose services the
// reset flow should `up` once the API is healthy: the profile-selected catalog
// servers (GetMCPServersForProfile, or AllMCPServiceNames when opts is nil)
// plus the always-on infrastructure gateways (InfraGatewayServices). Registry
// order is preserved with the infra gateways appended last, deduplicated so a
// future manifest for one of them can't double-list it.
func MCPServersToStart(opts *ResetOptions) []string {
	var servers []string
	if opts != nil {
		servers = GetMCPServersForProfile(opts)
	} else {
		servers = AllMCPServiceNames()
	}
	seen := make(map[string]struct{}, len(servers))
	for _, s := range servers {
		seen[s] = struct{}{}
	}
	for _, s := range InfraGatewayServices() {
		if _, dup := seen[s]; dup {
			continue
		}
		seen[s] = struct{}{}
		servers = append(servers, s)
	}
	return servers
}
