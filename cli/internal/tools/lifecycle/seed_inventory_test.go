package lifecycle

import (
	"testing"
)

func TestComputeSeedInventorySoloAgent(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "")
	t.Setenv("SEED_AGENT_SLUGS", "")

	opts := SoloAgentProfile()
	inv := ComputeSeedInventory(opts)
	if !inv.Reachable {
		t.Skip("repo checkout not reachable from test cwd")
	}
	if inv.SeedProfile != "solo_agent" {
		t.Fatalf("seed profile = %q, want solo_agent", inv.SeedProfile)
	}
	if !inv.FilterActive || inv.FilterSource != "profile" {
		t.Fatalf("filter = %v source=%q, want active profile filter", inv.FilterActive, inv.FilterSource)
	}
	if inv.Summary.EcosystemsIncluded != 1 {
		t.Fatalf("ecosystems included = %d, want 1", inv.Summary.EcosystemsIncluded)
	}
	if inv.Summary.AgentsIncluded != 1 {
		t.Fatalf("agents included = %d, want 1 (admin only)", inv.Summary.AgentsIncluded)
	}
	if inv.Summary.InstinctsIncluded != 10 {
		t.Fatalf("instincts included = %d, want 10", inv.Summary.InstinctsIncluded)
	}
	if inv.Summary.AgentsExcluded < 10 {
		t.Fatalf("agents excluded = %d, want >= 10 specialists dropped", inv.Summary.AgentsExcluded)
	}
}

func TestComputeSeedInventoryMinimalUnfiltered(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "")
	t.Setenv("SEED_AGENT_SLUGS", "")

	opts := MinimalProfile()
	inv := ComputeSeedInventory(opts)
	if !inv.Reachable {
		t.Skip("repo checkout not reachable from test cwd")
	}
	if inv.FilterActive {
		t.Fatal("minimal profile should not filter agents")
	}
	if inv.Summary.AgentsIncluded+inv.Summary.InstinctsIncluded < 20 {
		t.Fatalf("expected full admin roster, got agents=%d instincts=%d",
			inv.Summary.AgentsIncluded, inv.Summary.InstinctsIncluded)
	}
}

func TestPreviewSoloSplitsAgentsAndInstincts(t *testing.T) {
	resolved, err := ResolveSetup(SetupSelection{
		Mode:      SetupModeSoloAgent,
		Modifiers: []string{SetupModLocalInference},
	})
	if err != nil {
		t.Fatal(err)
	}
	if resolved.Profile != ArchetypeSoloAgent {
		t.Fatalf("profile = %q, want solo_agent", resolved.Profile)
	}
	opts, err := HydrateResetOptions(string(resolved.Profile), resolved.Features, nil, resolved.Seeding)
	if err != nil {
		t.Fatal(err)
	}
	p := ComputeResetPreview(opts)
	agents := previewCountByKey(p, "agents")
	instincts := previewCountByKey(p, "instincts")
	if !ComputeSeedInventory(opts).Reachable {
		if agents != 1 || instincts != 10 {
			t.Fatalf("heuristic solo preview agents=%d instincts=%d, want 1/10", agents, instincts)
		}
		return
	}
	if agents != 1 {
		t.Errorf("agents est = %d, want 1", agents)
	}
	if instincts != 10 {
		t.Errorf("instincts est = %d, want 10", instincts)
	}
}

func previewCountByKey(p ResetPreview, key string) int {
	for _, c := range p.Inventory {
		if c.Key == key {
			return c.Est
		}
	}
	return -1
}

// The seed inventory must surface access_policy.is_platform so the Console can
// badge platform ecosystems (admin/brand/social) distinctly from opt-in demo
// ones — the operator asked for platform ecosystems to be "indicated as such".
func TestEcosystemIsPlatformSurfaced(t *testing.T) {
	if findRepoRoot() == "" {
		t.Skip("repo checkout not reachable from test cwd")
	}
	for _, slug := range []string{"admin", "brand", "social"} {
		if _, isPlatform, err := loadEcosystemAgentPackages(slug); err != nil || !isPlatform {
			t.Errorf("%s is_platform = %v (err %v), want true (platform ecosystem)", slug, isPlatform, err)
		}
	}
	if _, isPlatform, _ := loadEcosystemAgentPackages("hipster-energy"); isPlatform {
		t.Error("hipster-energy is_platform = true, want false (demo ecosystem)")
	}
}
