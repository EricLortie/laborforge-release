package lifecycle

import "testing"

// The stdio MCP gateway (mcp-runtime) has no manifest in
// imports/packages/mcp_servers/ because it is infrastructure, not a catalog
// server — so the manifest-driven registry never lists it. Before the
// MCPServersToStart fix, neither reset nor rebuild started it, leaving the
// playwright MCPServerInstance permanently in status=error ("Name or service
// not known" for mcp-runtime:8090). These tests lock in that the gateway is
// always part of the reset start set, regardless of profile.

func countOccurrences(ss []string, target string) int {
	n := 0
	for _, s := range ss {
		if s == target {
			n++
		}
	}
	return n
}

func TestInfraGatewayServicesIncludesRuntime(t *testing.T) {
	if countOccurrences(InfraGatewayServices(), "mcp-runtime") != 1 {
		t.Fatalf("InfraGatewayServices() must contain mcp-runtime exactly once, got %v", InfraGatewayServices())
	}
}

func TestMCPServersToStartIncludesRuntimeForAllProfiles(t *testing.T) {
	cases := map[string]*ResetOptions{
		"nil(full)":            nil,
		"dev":                  DevProfile(),
		"minimal":              MinimalProfile(),
		"creative_workstation": CreativeWorkstationProfile(),
		"full":                 FullProfile(),
	}

	for name, opts := range cases {
		t.Run(name, func(t *testing.T) {
			start := MCPServersToStart(opts)

			// The gateway must be present exactly once (dedup holds even if a
			// manifest is later added for it).
			if got := countOccurrences(start, "mcp-runtime"); got != 1 {
				t.Fatalf("%s: MCPServersToStart must include mcp-runtime exactly once, got %d in %v", name, got, start)
			}

			// It must be a superset of the profile's catalog servers — the infra
			// gateway is appended, not a replacement. Every profile includes the
			// core servers, so mcp-admin is a stable witness.
			if countOccurrences(start, "mcp-admin") != 1 {
				t.Fatalf("%s: MCPServersToStart dropped catalog servers (no mcp-admin): %v", name, start)
			}
		})
	}
}
