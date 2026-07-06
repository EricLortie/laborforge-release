package lifecycle

import "testing"

// TestEcosystemSlugsOptionWinsOverContractAndEnv pins the precedence: an
// explicit in-struct selection (set by the launcher / reset `ecosystems` arg)
// scopes the seed regardless of the active profile's declared ecosystems OR an
// inherited SEED_ECOSYSTEM_SLUGS env var. This matters because GetEnvVars calls
// ActiveSeedEcosystemSlugs (via the SKIP_LIMINAL_GAMING gate) before it has
// exported the struct value to the process env.
func TestEcosystemSlugsOptionWinsOverContractAndEnv(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "polygone") // conflicting ambient value

	opts := &ResetOptions{
		SeedingStrategy: "standard", // would otherwise seed polygone
		EcosystemSlugs:  []string{"admin", "hipster-energy"},
	}
	slugs, err := ActiveSeedEcosystemSlugs(opts)
	if err != nil {
		t.Fatalf("ActiveSeedEcosystemSlugs: %v", err)
	}
	if len(slugs) != 2 || slugs[0] != "admin" || slugs[1] != "hipster-energy" {
		t.Fatalf("in-struct selection should win, got %v", slugs)
	}
	if IsEcosystemSeeded(opts, "polygone", true) {
		t.Fatal("polygone deselected via EcosystemSlugs but IsEcosystemSeeded returned true")
	}
}

// TestGetEnvVarsEmitsEcosystemSubset asserts the selection reaches the seeder
// as SEED_ECOSYSTEM_SLUGS, and that deselecting polygone trips the
// SKIP_LIMINAL_GAMING gate (the tenant-gated container must not start).
func TestGetEnvVarsEmitsEcosystemSubset(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "")

	opts := DefaultOptions()
	opts.EcosystemSlugs = []string{"admin", "hipster-energy"}
	env := opts.GetEnvVars()

	if got := env["SEED_ECOSYSTEM_SLUGS"]; got != "admin,hipster-energy" {
		t.Fatalf("SEED_ECOSYSTEM_SLUGS = %q, want \"admin,hipster-energy\"", got)
	}
	if env["SKIP_LIMINAL_GAMING"] != "1" {
		t.Fatalf("polygone not selected → SKIP_LIMINAL_GAMING should be \"1\", got %q", env["SKIP_LIMINAL_GAMING"])
	}
}

// TestGetEnvVarsOmitsEcosystemSubsetWhenUnset is the regression guard: an
// unconfigured selection must NOT emit SEED_ECOSYSTEM_SLUGS, so existing
// reset invocations produce byte-identical env.
func TestGetEnvVarsOmitsEcosystemSubsetWhenUnset(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "")

	env := DefaultOptions().GetEnvVars() // standard strategy, no EcosystemSlugs
	if got, present := env["SEED_ECOSYSTEM_SLUGS"]; present {
		t.Fatalf("SEED_ECOSYSTEM_SLUGS should be absent when EcosystemSlugs is empty, got %q", got)
	}
}

// TestDiscoverEcosystemsFindsPlatformPackages checks the picker's data source.
// Skips when run outside a repo checkout (DiscoverEcosystems returns nil).
func TestDiscoverEcosystemsFindsPlatformPackages(t *testing.T) {
	infos, err := DiscoverEcosystems()
	if err != nil {
		t.Fatalf("DiscoverEcosystems: %v", err)
	}
	if infos == nil {
		t.Skip("ecosystem packages not reachable from test cwd")
	}

	bySlug := make(map[string]EcosystemInfo, len(infos))
	for _, info := range infos {
		bySlug[info.Slug] = info
		if info.Name == "" {
			t.Errorf("ecosystem %q has empty Name", info.Slug)
		}
	}
	for _, want := range []string{"admin", "hipster-energy"} {
		if _, ok := bySlug[want]; !ok {
			t.Errorf("DiscoverEcosystems missing expected ecosystem %q (found %d)", want, len(infos))
		}
	}
}
