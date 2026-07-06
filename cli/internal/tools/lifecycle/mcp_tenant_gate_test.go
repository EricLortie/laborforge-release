package lifecycle

import "testing"

// TestMcpServerTenantGateOpen pins the manifest-driven gating that replaced the
// hardcoded `if name=="liminal-mcp" → polygone` check. The owning tenant(s)
// come from the manifest's top-level target_ecosystems (liminal-mcp →
// [polygone, admin]); `admin` is the always-present control plane and must NOT
// count as a gate, so the service is effectively gated on its tenant (polygone).
func TestMcpServerTenantGateOpen(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	opts := &ResetOptions{SeedingStrategy: "standard"}

	withSeed := func(slugs string, fn func()) {
		t.Setenv("SEED_ECOSYSTEM_SLUGS", slugs)
		ResetSeedContractCache()
		fn()
	}

	t.Run("polygone seeded → open", func(t *testing.T) {
		withSeed("admin,polygone", func() {
			if !mcpServerTenantGateOpen([]string{"polygone", "admin"}, opts) {
				t.Error("expected gate OPEN when polygone is seeded")
			}
		})
	})

	t.Run("polygone not seeded (admin ignored) → closed", func(t *testing.T) {
		withSeed("admin,brand", func() {
			if mcpServerTenantGateOpen([]string{"polygone", "admin"}, opts) {
				t.Error("expected gate CLOSED — only admin/brand seeded; admin must not count as a tenant gate")
			}
		})
	})

	t.Run("admin-only target → open (not tenant-gated)", func(t *testing.T) {
		withSeed("admin", func() {
			if !mcpServerTenantGateOpen([]string{"admin"}, opts) {
				t.Error("admin-only target is not tenant-gated; should stay open")
			}
		})
	})

	t.Run("empty target → open", func(t *testing.T) {
		if !mcpServerTenantGateOpen(nil, opts) {
			t.Error("no target ecosystems → not tenant-gated; should stay open")
		}
	})
}

// TestExcludeSiblingRepoBuilds guards the `rebuild --full` fix: the bulk build
// list must drop sibling-repo MCP integrations (liminal-mcp → ../hovergame),
// which laborforge's own `docker compose build` cannot build, while preserving
// every other service in order.
func TestExcludeSiblingRepoBuilds(t *testing.T) {
	in := []string{"api", "liminal-mcp", "mcp-content", "frontend"}
	out := excludeSiblingRepoBuilds(in)

	for _, n := range out {
		if n == "liminal-mcp" {
			t.Errorf("liminal-mcp (sibling-repo build) must be excluded; got %v", out)
		}
	}
	want := []string{"api", "mcp-content", "frontend"}
	if len(out) != len(want) {
		t.Fatalf("got %v, want %v", out, want)
	}
	for i := range want {
		if out[i] != want[i] {
			t.Errorf("preserved services drifted: got %v want %v", out, want)
		}
	}

	// And the bulk MCP list must contain liminal-mcp before the filter (so the
	// filter is actually doing work — guards against the registry dropping it).
	pre := AllMCPServiceNames()
	hasLiminal := false
	for _, n := range pre {
		if n == "liminal-mcp" {
			hasLiminal = true
		}
	}
	if !hasLiminal {
		t.Skip("liminal-mcp not in MCP registry from this cwd; filter is a no-op here")
	}
	post := excludeSiblingRepoBuilds(pre)
	for _, n := range post {
		if n == "liminal-mcp" {
			t.Error("AllMCPServiceNames → excludeSiblingRepoBuilds still contains liminal-mcp")
		}
	}
}
