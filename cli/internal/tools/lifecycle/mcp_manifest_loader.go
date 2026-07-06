package lifecycle

// Manifest-driven MCP server registry loader.
//
// Historical context: `AllMCPServers()` in mcp_profiles.go was a hand-maintained
// Go literal that duplicated data already on disk in each
// `imports/packages/mcp_servers/<name>/manifest.json`. The two drifted
// repeatedly — new services were added to docker-compose.dev.yml without a
// matching entry here, and reset silently failed to start their containers.
//
// This file reads the `runtime` block out of each manifest and produces the
// same []MCPServerInfo that the hardcoded list produced, with one source of
// truth (the manifest). It is consumed by AllMCPServers() with a fallback to
// the hardcoded list when the loader can't find the imports/ tree (e.g., the
// binary is being run outside a repo checkout, or the test fixture is bare).
//
// Adding a new MCP server:
//   1. Create imports/packages/mcp_servers/<id>/manifest.json with a `runtime`
//      block (port, category, env_profiles, optional skip_flag/compose_profile/
//      overlay_file/requires_sibling_dir).
//   2. Add the service to docker/docker-compose.dev.yml (and prod compose if
//      it ships to production).
//   3. Run the invariant test (TestMCPRegistryMatchesManifests) to verify.
//
// No Go code changes required for the typical case.

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"sort"
	"sync"
)

// mcpManifest is a minimal Go struct for parsing manifest.json. We only
// unmarshal the fields the CLI cares about; other fields (signature,
// provides_capabilities, etc.) are left in extra and ignored.
type mcpManifest struct {
	PackageID         string `json:"package_id"`
	PackageType       string `json:"package_type"`
	DisplayName       string `json:"display_name"`
	Description       string `json:"description"`
	ServerName        string `json:"server_name"`
	ServerDisplayName string `json:"server_display_name"`
	// TargetEcosystems (top-level) names the tenant ecosystems this server
	// belongs to. Used to gate tenant-owned external integrations (e.g.
	// liminal-mcp → [polygone, admin]) on their owning tenant being seeded.
	TargetEcosystems []string               `json:"target_ecosystems"`
	Runtime          *mcpManifestRuntime    `json:"runtime,omitempty"`
	Extra            map[string]interface{} `json:"-"`
}

type mcpManifestRuntime struct {
	ComposeServiceName string   `json:"compose_service_name"`
	Port               int      `json:"port"`
	Category           string   `json:"category"`
	ComposeProfile     string   `json:"compose_profile"`
	OverlayFile        string   `json:"overlay_file"`
	RequiresSiblingDir string   `json:"requires_sibling_dir"`
	SkipFlag           string   `json:"skip_flag"`
	EnvProfiles        []string `json:"env_profiles"`
}

// loadedManifests is the package-level cache. Loaded once per process to avoid
// re-walking the imports tree on every AllMCPServers() call. Tests can reset
// the cache via ResetManifestCache.
var (
	loadedManifests    []MCPServerInfo
	loadedManifestPkgs map[string]string // compose service name -> package_id (last writer on pools)
	// compose service name -> server_name(s). Pooled topology makes this
	// 1:N — several packages share one pool compose service.
	loadedServerNames map[string][]string
	loadOnce          sync.Once
	loadError         error
)

// ResetManifestCache clears the cache. Test-only.
func ResetManifestCache() {
	loadOnce = sync.Once{}
	loadedManifests = nil
	loadedManifestPkgs = nil
	loadedServerNames = nil
	loadError = nil
}

// LoadMCPManifestsFromPackages walks imports/packages/mcp_servers/ and returns
// MCPServerInfo entries for every package with a `runtime` block. Packages
// without runtime (user-scoped, credential-gated, legacy) are intentionally
// omitted from the active registry — they may have a Pydantic manifest but
// no deployment role.
//
// Returns (entries, packageMap, error) where packageMap maps compose service
// name to source package_id for diagnostic / drift-detection purposes.
//
// If the imports tree cannot be located (binary running outside repo root),
// returns (nil, nil, nil) — callers fall back to the hardcoded registry.
func LoadMCPManifestsFromPackages() ([]MCPServerInfo, map[string]string, error) {
	loadOnce.Do(func() {
		root := findRepoRoot()
		if root == "" {
			// No repo root → caller falls back to hardcoded list.
			return
		}
		serversDir := filepath.Join(root, "imports", "packages", "mcp_servers")
		entries, err := os.ReadDir(serversDir)
		if err != nil {
			loadError = fmt.Errorf("read mcp_servers dir: %w", err)
			return
		}

		var infos []MCPServerInfo
		pkgMap := make(map[string]string)
		serverNameMap := make(map[string][]string)

		for _, entry := range entries {
			if !entry.IsDir() {
				continue
			}
			name := entry.Name()
			if len(name) > 0 && (name[0] == '_' || name[0] == '.') {
				continue
			}
			manifestPath := filepath.Join(serversDir, name, "manifest.json")
			data, err := os.ReadFile(manifestPath)
			if err != nil {
				// Missing manifest = not a package = silently skip.
				continue
			}
			var m mcpManifest
			if err := json.Unmarshal(data, &m); err != nil {
				// Surface JSON parse errors loudly — the analyzer should
				// have caught this but the CLI shouldn't paper over it.
				loadError = fmt.Errorf("parse %s: %w", manifestPath, err)
				continue
			}
			if m.PackageType != "mcp_server" {
				continue
			}
			if m.Runtime == nil {
				// Package without a runtime block is user-scoped, credential-
				// gated, or legacy. Don't include in the active registry.
				continue
			}

			compose := m.Runtime.ComposeServiceName
			if compose == "" {
				// Default: mcp-<package_id>. Most packages don't need to
				// override this.
				compose = "mcp-" + m.PackageID
			}

			info := MCPServerInfo{
				Name:               compose,
				Category:           MCPServerCategory(m.Runtime.Category),
				Description:        m.DisplayName,
				Port:               m.Runtime.Port,
				OverlayFile:        m.Runtime.OverlayFile,
				ComposeProfile:     m.Runtime.ComposeProfile,
				RequiresSiblingDir: m.Runtime.RequiresSiblingDir,
				TargetEcosystems:   m.TargetEcosystems,
			}
			// Prefer the longer description if display_name is too terse.
			if m.Description != "" && len(m.Description) < 240 {
				info.Description = m.Description
			}

			infos = append(infos, info)
			pkgMap[compose] = m.PackageID
			// server_name is what Python's mcp_environment_profiles.py uses
			// as the key (underscores) vs Go's compose_service_name (hyphens
			// + mcp- prefix). Keep the mapping so cross-language tests can
			// compare sets without hand-coding hyphen↔underscore conversion.
			if m.ServerName != "" {
				serverNameMap[compose] = append(serverNameMap[compose], m.ServerName)
			} else {
				// Default: derive a Python-shaped name from package_id by
				// swapping hyphens for underscores. Matches the historical
				// convention.
				serverNameMap[compose] = append(serverNameMap[compose], m.PackageID)
			}
		}

		// Stable order by compose service name so test diffs are deterministic.
		sort.Slice(infos, func(i, j int) bool { return infos[i].Name < infos[j].Name })

		loadedManifests = infos
		loadedManifestPkgs = pkgMap
		loadedServerNames = serverNameMap
	})
	return loadedManifests, loadedManifestPkgs, loadError
}

// ManifestServerNamesForCompose returns ALL server_names (Python identifiers)
// declared for a compose service name. One entry for a dedicated container;
// several for a pooled service (multiple packages sharing one pool). Nil when
// no manifest claims the compose name. Used by cross-language tests to bridge
// Go compose names ↔ Python env-profile keys.
func ManifestServerNamesForCompose(composeName string) []string {
	_, _, _ = LoadMCPManifestsFromPackages()
	if loadedServerNames == nil {
		return nil
	}
	return loadedServerNames[composeName]
}

// ManifestServerNameForCompose returns the first server_name for a compose
// service name (back-compat for single-server callers). Empty string when no
// manifest claims the compose name. Pool-aware callers should use
// ManifestServerNamesForCompose.
func ManifestServerNameForCompose(composeName string) string {
	names := ManifestServerNamesForCompose(composeName)
	if len(names) == 0 {
		return ""
	}
	return names[0]
}

// ManifestPackageForComposeName returns the source package_id for a compose
// service name. Empty string when no manifest claims that name. Used by the
// invariant test and diagnostic tooling.
func ManifestPackageForComposeName(composeName string) string {
	_, pkgs, _ := LoadMCPManifestsFromPackages()
	if pkgs == nil {
		return ""
	}
	return pkgs[composeName]
}

// ManifestComposeServiceNames returns the set of compose service names
// declared by manifest runtime blocks.
func ManifestComposeServiceNames() []string {
	_, pkgs, _ := LoadMCPManifestsFromPackages()
	names := make([]string, 0, len(pkgs))
	for name := range pkgs {
		names = append(names, name)
	}
	sort.Strings(names)
	return names
}
