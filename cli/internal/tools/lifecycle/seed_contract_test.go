package lifecycle

import (
	"os"
	"testing"
)

// TestSeedProfileForStrategyMatchesPythonMap pins the Go strategy→profile
// mapping to the values modules/seeding/seed_contracts.py uses. If they
// drift, the CLI's "polygone in seed?" answer disagrees with the
// seeder's, and the compose layer ends up starting (or not starting)
// the wrong tenant-gated MCP container.
func TestSeedProfileForStrategyMatchesPythonMap(t *testing.T) {
	cases := map[string]string{
		"minimal":     "oss_minimal",
		"standard":    "local_launch_dev",
		"development": "local_launch_dev",
		"dev":         "local_launch_dev",
		"full":        "local_launch_dev",
		"production":  "prod_launch",
		"prod":        "prod_launch",
		// Empty/unknown strategies fall through to local_launch_dev,
		// matching resolve_active_seed_profile() in Python.
		"":         "local_launch_dev",
		"bogus":    "local_launch_dev",
		"STANDARD": "local_launch_dev", // case-insensitive
	}
	for input, want := range cases {
		t.Run(input, func(t *testing.T) {
			got := SeedProfileForStrategy(input)
			if got != want {
				t.Fatalf("SeedProfileForStrategy(%q) = %q, want %q", input, got, want)
			}
		})
	}
}

// TestActiveSeedEcosystemsResolvesPolygoneFromContract is the source-pin
// for the user-facing invariant: the default `lf reset` (standard /
// development / full strategies) seeds polygone, but `lf reset --profile
// minimal` does not. This is what gates whether the CLI auto-activates
// the docker `gaming` compose profile.
//
// If anyone removes `polygone` from prod_launch in
// imports/packages/platform/system/seed_contracts.yaml, the dev/standard
// case below fires red and the operator knows the auto-gaming wiring
// will silently regress.
func TestActiveSeedEcosystemsResolvesDefaultFromContract(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)

	// Use opts to drive strategy; do not let an inherited SEED_PROFILE
	// or SEED_ECOSYSTEM_SLUGS env var from the test runner contaminate
	// the result. (CI containers sometimes inherit reset-time env.)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "")

	cases := []struct {
		name      string
		strategy  string
		wantPoly  bool
		mustHave  []string
		mustMiss  []string
		allowSkip bool
	}{
		// OSS-release default (post seed-reshape): the default profile seeds
		// admin + public only. polygone/eric/sonder were removed entirely.
		{
			name:     "standard strategy seeds admin+public (local_launch_dev → extends prod_launch)",
			strategy: "standard",
			wantPoly: false,
			mustHave: []string{"admin", "public"},
			mustMiss: []string{"polygone"},
		},
		{
			name:     "development strategy seeds admin+public (same profile as standard)",
			strategy: "development",
			wantPoly: false,
			mustHave: []string{"admin", "public"},
			mustMiss: []string{"polygone"},
		},
		{
			name:     "full strategy seeds admin+public (same profile as standard)",
			strategy: "full",
			wantPoly: false,
			mustHave: []string{"admin", "public"},
			mustMiss: []string{"polygone"},
		},
		{
			name:     "minimal strategy seeds admin only — no polygone, no public",
			strategy: "minimal",
			wantPoly: false,
			mustHave: []string{"admin"},
			mustMiss: []string{"polygone", "public"},
		},
	}

	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			opts := &ResetOptions{SeedingStrategy: tc.strategy}
			slugs, err := ActiveSeedEcosystemSlugs(opts)
			if err != nil {
				t.Fatalf("ActiveSeedEcosystemSlugs: %v", err)
			}
			if slugs == nil {
				if tc.allowSkip {
					t.Skip("seed contract not reachable from test cwd")
				}
				t.Fatalf("ActiveSeedEcosystemSlugs returned nil — seed contract not reachable from test cwd")
			}

			seen := make(map[string]struct{}, len(slugs))
			for _, s := range slugs {
				seen[s] = struct{}{}
			}
			for _, want := range tc.mustHave {
				if _, ok := seen[want]; !ok {
					t.Errorf("strategy %q resolved ecosystems = %v; missing required slug %q",
						tc.strategy, slugs, want)
				}
			}
			for _, banned := range tc.mustMiss {
				if _, ok := seen[banned]; ok {
					t.Errorf("strategy %q resolved ecosystems = %v; must not include %q",
						tc.strategy, slugs, banned)
				}
			}

			gotPoly := IsEcosystemSeeded(opts, "polygone", false)
			if gotPoly != tc.wantPoly {
				t.Errorf("IsEcosystemSeeded(%q, polygone) = %v, want %v (resolved: %v)",
					tc.strategy, gotPoly, tc.wantPoly, slugs)
			}
		})
	}
}

// TestSeedEcosystemSlugsEnvOverrideWins documents the precedence rule:
// SEED_ECOSYSTEM_SLUGS is the operator's escape hatch, identical to the
// Python get_seed_ecosystem_filter behaviour. If it's set, the contract
// is ignored entirely.
func TestSeedEcosystemSlugsEnvOverrideWins(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)

	// Default strategy would seed polygone via the contract.
	opts := &ResetOptions{SeedingStrategy: "standard"}

	// Override: only seed admin + hipster-energy. Polygone explicitly excluded.
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "admin,hipster-energy")
	t.Setenv("SEED_PROFILE", "")

	slugs, err := ActiveSeedEcosystemSlugs(opts)
	if err != nil {
		t.Fatalf("ActiveSeedEcosystemSlugs: %v", err)
	}
	wantLen := 2
	if len(slugs) != wantLen {
		t.Fatalf("env override should return exactly %d slugs, got %d: %v", wantLen, len(slugs), slugs)
	}
	if IsEcosystemSeeded(opts, "polygone", false) {
		t.Fatal("SEED_ECOSYSTEM_SLUGS=admin,hipster-energy should exclude polygone, but IsEcosystemSeeded returned true")
	}
	if !IsEcosystemSeeded(opts, "admin", false) {
		t.Fatal("SEED_ECOSYSTEM_SLUGS should include admin, but IsEcosystemSeeded returned false")
	}
}

// TestGamingMCPGatedByPolygoneInSeed is the integration assertion that
// glues the seed-contract resolution to the MCP-server inclusion gate.
// This is the test that fires if anyone breaks the user-facing
// invariant: "if polygone is in the seed, liminal-mcp comes up; if
// polygone is excluded, liminal-mcp does NOT come up."
//
// Skipped automatically when the sibling hovergame repo isn't checked
// out, because the sibling-dir gate already filters liminal-mcp in
// that case (separate concern from the polygone gate).
func TestGamingMCPGatedByPolygoneInSeed(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "")

	liminal := MCPServerInfo{
		Name:               "liminal-mcp",
		Category:           MCPCategoryGaming,
		ComposeProfile:     "gaming",
		RequiresSiblingDir: "../hovergame",
	}

	// Don't run the sibling-dir assertion if the operator hasn't cloned
	// hovergame — shouldIncludeMCPServer short-circuits to false on the
	// sibling gate before the polygone gate ever runs, and the polygone
	// behaviour is what this test cares about.
	if !hasSiblingDir(liminal.RequiresSiblingDir) {
		t.Skip("sibling hovergame repo not checked out; the polygone gate is unreachable behind the sibling gate")
	}

	cases := []struct {
		strategy    string
		wantInclude bool
	}{
		{strategy: "standard", wantInclude: true},
		{strategy: "development", wantInclude: true},
		{strategy: "full", wantInclude: true},
		{strategy: "minimal", wantInclude: false},
	}
	for _, tc := range cases {
		t.Run(tc.strategy, func(t *testing.T) {
			opts := &ResetOptions{SeedingStrategy: tc.strategy}
			got := shouldIncludeMCPServer(liminal, opts)
			if got != tc.wantInclude {
				t.Fatalf("liminal-mcp inclusion for strategy=%q: got %v, want %v",
					tc.strategy, got, tc.wantInclude)
			}
		})
	}
}

// TestGetEnvVarsExportsSkipLiminalGamingForNonPolygoneProfiles is the
// Python-handoff side of the gate. The Python seeder reads
// SKIP_LIMINAL_GAMING (modules/mcp_environment_profiles.py
// _SKIP_ENV_VAR_TO_SERVERS) to decide whether to seed the `liminal-game`
// MCPServerInstance row. The CLI must set the env var when the active
// profile excludes polygone, or the operator ends up with a permanently-
// degraded instance row pointing at a container the CLI never started.
//
// Symmetric assertion to TestGamingMCPGatedByPolygoneInSeed — but at
// the seed-env layer rather than the compose-up layer.
func TestGetEnvVarsExportsSkipLiminalGamingForNonPolygoneProfiles(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	t.Setenv("SEED_PROFILE", "")
	t.Setenv("SEED_ECOSYSTEM_SLUGS", "")

	cases := []struct {
		name     string
		strategy string
		want     bool // true = SKIP_LIMINAL_GAMING should be set
	}{
		// Post seed-reshape polygone was removed from every default profile, so
		// the liminal-game MCP is always gated off (SKIP_LIMINAL_GAMING set).
		{name: "standard excludes polygone — must skip liminal-game", strategy: "standard", want: true},
		{name: "development excludes polygone — must skip liminal-game", strategy: "development", want: true},
		{name: "full excludes polygone — must skip liminal-game", strategy: "full", want: true},
		{name: "minimal excludes polygone — must skip liminal-game", strategy: "minimal", want: true},
	}
	for _, tc := range cases {
		t.Run(tc.name, func(t *testing.T) {
			opts := DefaultOptions()
			opts.SeedingStrategy = tc.strategy
			env := opts.GetEnvVars()
			_, present := env["SKIP_LIMINAL_GAMING"]
			if present != tc.want {
				t.Fatalf("strategy=%q: SKIP_LIMINAL_GAMING present=%v, want=%v (env=%v)",
					tc.strategy, present, tc.want, env)
			}
			if tc.want && env["SKIP_LIMINAL_GAMING"] != "1" {
				t.Fatalf("SKIP_LIMINAL_GAMING should be \"1\", got %q", env["SKIP_LIMINAL_GAMING"])
			}
		})
	}
}

// TestSeedContractFileIsReachableFromTest is a sanity check: if this
// test fires the loader can't locate the contract YAML from the test's
// CWD, and all the other contract-driven tests in this file will skip.
// Catches "moved the contract file" or "test runner cwd changed."
func TestSeedContractFileIsReachableFromTest(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)

	raw, err := loadSeedContract()
	if err != nil {
		t.Fatalf("loadSeedContract returned error: %v", err)
	}
	if raw == nil {
		// Not a hard failure — running outside the repo is OK in some
		// environments, the source-pin tests skip in that case.
		if _, statErr := os.Stat(seedContractFile); statErr == nil {
			t.Fatalf("contract exists on disk but loader couldn't reach it (loader bug, not env)")
		}
		t.Skip("seed contract not on disk from test cwd; other tests will skip too")
	}
	if _, ok := raw.Profiles["prod_launch"]; !ok {
		t.Fatal("contract loaded but `prod_launch` profile is missing — schema regression?")
	}
	if _, ok := raw.Profiles["oss_minimal"]; !ok {
		t.Fatal("contract loaded but `oss_minimal` profile is missing — schema regression?")
	}
	if _, ok := raw.Profiles["local_launch_dev"]; !ok {
		t.Fatal("contract loaded but `local_launch_dev` profile is missing — schema regression?")
	}
}

// TestLocalActiveContractResolves guards the autonomous local profile: it must
// resolve (extends oss_minimal), inherit the admin-only ecosystem set, carry the
// self-work jobs, and declare the slowed cadence. local_ollama seeds this (via the
// SEED_PROFILE override) so a fully-local stack chugs along instead of idling.
func TestLocalActiveContractResolves(t *testing.T) {
	ResetSeedContractCache()
	t.Cleanup(ResetSeedContractCache)
	raw, err := loadSeedContract()
	if err != nil {
		t.Fatalf("loadSeedContract: %v", err)
	}
	if raw == nil {
		t.Skip("seed_contracts.yaml not reachable from test cwd")
	}
	merged, err := resolveSeedProfileRaw(raw, "local_active")
	if err != nil {
		t.Fatalf("resolve local_active: %v", err)
	}

	// Inherits oss_minimal's admin-only ecosystem set.
	ecos, _ := merged["ecosystems"].([]any)
	if len(ecos) != 1 || ecos[0] != "admin" {
		t.Fatalf("local_active should inherit ecosystems [admin], got %v", merged["ecosystems"])
	}

	// Carries the self-work jobs (the whole point).
	jobs, _ := merged["jobs"].(map[string]any)
	cats, _ := jobs["categories"].(map[string]any)
	crit, _ := cats["critical_activity"].([]any)
	found := false
	for _, v := range crit {
		if s, ok := v.(string); ok && s == "project-manager" {
			found = true
		}
	}
	if !found {
		t.Fatalf("local_active.critical_activity must include project-manager, got %v", crit)
	}

	// And the slowed cadence.
	sched, _ := merged["scheduling"].(map[string]any)
	if cm, _ := sched["cadence_multiplier"].(float64); cm != 2.0 {
		t.Fatalf("local_active scheduling.cadence_multiplier = %v, want 2.0", sched["cadence_multiplier"])
	}
	if fanout, _ := sched["job_schedule_runner_max_fanout_tasks"].(int); fanout != 4 {
		t.Fatalf("local_active scheduling.job_schedule_runner_max_fanout_tasks = %v, want 4", sched["job_schedule_runner_max_fanout_tasks"])
	}
}
