package cli

import (
	"testing"

	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// TestFeatureMapHydrateRoundTrip pins the save→replay reconstruction: capturing
// a config's toggles + strategy + selections into a DeploymentProfile and
// hydrating it back yields the same effective options.
func TestFeatureMapHydrateRoundTrip(t *testing.T) {
	opts := lifecycle.GetProfileOptions(lifecycle.ProfileDev)
	// Tweak a toggle away from the dev preset's default (dev skips branding).
	opts.SkipBranding = false
	opts.SkipVision = true

	prof := &config.DeploymentProfile{
		Environment:     string("local"),
		ResetProfile:    string(opts.Profile),
		SeedingStrategy: opts.SeedingStrategy,
		Features:        featureMap(opts),
		Ecosystems:      []string{"admin", "hipster-energy"},
		ComposeProfiles: []string{"voice", "ops_ui"},
	}

	got := hydrateOptsFromProfile(prof)

	if got.SkipBranding != false {
		t.Errorf("SkipBranding not restored: got %v, want false", got.SkipBranding)
	}
	if got.SkipVision != true {
		t.Errorf("SkipVision not restored: got %v, want true", got.SkipVision)
	}
	if got.SeedingStrategy != opts.SeedingStrategy {
		t.Errorf("SeedingStrategy = %q, want %q", got.SeedingStrategy, opts.SeedingStrategy)
	}
	if len(got.EcosystemSlugs) != 2 || got.EcosystemSlugs[0] != "admin" {
		t.Errorf("EcosystemSlugs = %v, want [admin hipster-energy]", got.EcosystemSlugs)
	}
	if len(got.ComposeProfiles) != 2 || got.ComposeProfiles[1] != "ops_ui" {
		t.Errorf("ComposeProfiles = %v, want [voice ops_ui]", got.ComposeProfiles)
	}
}

func TestTargetConfigTargetMapping(t *testing.T) {
	if got := targetToConfigTarget("gcp"); got != "gcp" {
		t.Errorf("gcp target = %q, want gcp", got)
	}
	if got := targetToConfigTarget("local"); got != "docker" {
		t.Errorf("local target = %q, want docker", got)
	}
}
