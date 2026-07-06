package lifecycle

import "testing"

func TestResetProfilesDoNotSkipAgentOnboarding(t *testing.T) {
	profiles := map[string]*ResetOptions{
		"development":          DevProfile(),
		"creative_workstation": CreativeWorkstationProfile(),
		"minimal":              MinimalProfile(),
		"quiet":                QuietProfile(),
		"full":                 FullProfile(),
	}

	for name, opts := range profiles {
		t.Run(name, func(t *testing.T) {
			if opts.SkipAgentOnboarding {
				t.Fatalf("%s profile must not skip real agent onboarding", name)
			}
		})
	}
}

func TestToEnvExportsSkipAgentOnboardingOnlyWhenSet(t *testing.T) {
	// SKIP_AGENT_ONBOARDING is exported only when the operator explicitly opts
	// in. The backend (agent_lifecycle_service._skip_agent_onboarding_for_seed)
	// HARD-gates it to non-prod and ignores it under LABORFORGE_ENV=prod, so
	// exposing it from the CLI can never weaken a production reset. In dev/test
	// it marks seeded agents consent-exempt instead of running the LLM-driven
	// onboarding workflow, letting a deterministic / no-credit seed finish
	// without the onboarding gate timing out (run_seed.py exit 16).
	off := DevProfile()
	if _, ok := off.GetEnvVars()["SKIP_AGENT_ONBOARDING"]; ok {
		t.Fatal("SKIP_AGENT_ONBOARDING must not be exported when SkipAgentOnboarding=false")
	}

	on := DevProfile()
	on.SkipAgentOnboarding = true
	if on.GetEnvVars()["SKIP_AGENT_ONBOARDING"] != "1" {
		t.Fatal(`SKIP_AGENT_ONBOARDING must be exported as "1" when SkipAgentOnboarding=true`)
	}
}

func TestSkipAgentOnboardingRoundTripsThroughArgsDict(t *testing.T) {
	// Same plumbing-drop class of bug as the use_local_models round-trip test:
	// the menu's executeResetWithOptions args dict must carry skip_onboarding
	// through to the reset tool, else a menu toggle never reaches the seed step.
	original := DefaultOptions()
	original.SkipAgentOnboarding = true
	args := map[string]any{
		"confirm":         true,
		"profile":         string(original.Profile),
		"skip_onboarding": original.SkipAgentOnboarding,
	}
	parsed := buildOptionsFromArgs(args)
	if !parsed.SkipAgentOnboarding {
		t.Fatal("skip_onboarding did not round-trip through args dict -> buildOptionsFromArgs")
	}
	if parsed.GetEnvVars()["SKIP_AGENT_ONBOARDING"] != "1" {
		t.Fatal("expected SKIP_AGENT_ONBOARDING=1 after round-trip")
	}
}

// TestQuietProfile pins the quiet profile's contract: a populated, persistent
// ecosystem (documents/social/RAG kept) with no paid media generation and no
// ongoing scheduled activity, selectable in the launcher.
func TestQuietProfile(t *testing.T) {
	q := QuietProfile()

	for name, got := range map[string]bool{
		"SkipBranding": q.SkipBranding, "SkipAvatars": q.SkipAvatars, "SkipThumbnails": q.SkipThumbnails,
	} {
		if !got {
			t.Errorf("quiet must skip paid media generation: %s should be true", name)
		}
	}
	if !q.SkipScheduledTasks {
		t.Error("quiet must skip scheduled-task seeding (the 'no ongoing activity' lever)")
	}
	if q.RunAgentExerciseAudit {
		t.Error("quiet must not run the post-seed agent exercise (LLM activity)")
	}
	for name, got := range map[string]bool{
		"SkipDocuments": q.SkipDocuments, "SkipSocial": q.SkipSocial, "SkipRAG": q.SkipRAG,
	} {
		if got {
			t.Errorf("quiet must keep the ecosystem substrate: %s should be false", name)
		}
	}
	if q.SeedingStrategy != "standard" {
		t.Errorf("quiet should seed full population (standard), got %q", q.SeedingStrategy)
	}

	if _, err := ParseProfile("quiet"); err != nil {
		t.Errorf("ParseProfile(quiet) failed: %v", err)
	}
	found := false
	for _, p := range ValidProfiles() {
		if p == ProfileQuiet {
			found = true
		}
	}
	if !found {
		t.Error("ProfileQuiet missing from ValidProfiles (won't appear in the launcher)")
	}
}

func TestResetProfilesEnableAgentExerciseAuditExceptMinimal(t *testing.T) {
	profiles := map[string]*ResetOptions{
		"standard":             DefaultOptions(),
		"dev":                  DevProfile(),
		"creative_workstation": CreativeWorkstationProfile(),
		"full":                 FullProfile(),
	}

	for name, opts := range profiles {
		t.Run(name, func(t *testing.T) {
			if !opts.RunAgentExerciseAudit {
				t.Fatalf("%s profile should enable reset agent exercise audit", name)
			}
			if opts.AgentExerciseBlocking {
				t.Fatalf("%s profile should keep reset agent exercise audit non-blocking by default", name)
			}
		})
	}

	if MinimalProfile().RunAgentExerciseAudit {
		t.Fatal("minimal profile should not run reset agent exercise audit by default")
	}
}

// TestCoreMCPServersRegistered locks in registry coverage for the MCP
// services that have historically been added to docker-compose.dev.yml
// without their corresponding AllMCPServers() entry. When a service is in
// compose but not the registry, `lf reset` won't start its container — the
// MCPServerDefinition seeder still creates an instance pointing at the
// hostname, every tool call against that instance fails with
// "Connection refused / No address associated with hostname", and the
// gap is silent until an integrity-check audit surfaces it hours later.
//
// Past incidents this assertion would have caught:
//   - mcp-scratchpad (every multi-agent workflow broke for weeks)
//   - mcp-ecosystem-ui (inline UI pipeline dead-ended for all tenants)
//   - mcp-import-security (jobs.installs.blocked spam, package
//     scan/approval surface unreachable)
//   - mcp-campaigns (every create_campaign call returned Connection refused)
//   - mcp-ui-compose (validate_component_markup not found; every
//     `[card]...[/card]` validation a component-composer-job agent
//     attempted came back as "tool not found")
//
// New services added to docker-compose.dev.yml MUST also land in
// AllMCPServers() with appropriate Category (usually Core for stateless
// always-on services; Infrastructure for monitoring-tier). Add to this
// list when you add to the registry — it's a regression pin, not an
// exhaustive list.
func TestCoreMCPServersRegistered(t *testing.T) {
	mustBeRegistered := map[string]MCPServerCategory{
		"mcp-scratchpad":   MCPCategoryCore,
		"mcp-ecosystem-ui": MCPCategoryCore,
		// ui-compose moved into the mcp-pool-platform pooled service (with
		// seo/donations/versioning/simulation); the pool carries the Core
		// pin so a missing pool still fails this regression test.
		"mcp-pool-platform":   MCPCategoryCore,
		"mcp-import-security": MCPCategoryInfrastructure,
		"mcp-campaigns":       MCPCategoryExternal,
	}

	byName := make(map[string]MCPServerInfo, len(AllMCPServers()))
	for _, s := range AllMCPServers() {
		byName[s.Name] = s
	}

	for name, expectedCategory := range mustBeRegistered {
		t.Run(name, func(t *testing.T) {
			srv, ok := byName[name]
			if !ok {
				t.Fatalf(
					"%s is in docker-compose.dev.yml but not in AllMCPServers(); "+
						"reset will create a DB instance pointing at a hostname that "+
						"won't resolve. Add it to the registry with category=%q.",
					name, expectedCategory,
				)
			}
			if srv.Category != expectedCategory {
				t.Fatalf(
					"%s registered with Category=%q, want %q",
					name, srv.Category, expectedCategory,
				)
			}
			if srv.OverlayFile != "" {
				t.Fatalf(
					"%s is in the default compose graph; OverlayFile must be empty (got %q)",
					name, srv.OverlayFile,
				)
			}
		})
	}
}

func TestOverlayGatedMCPServersExcludedFromDefaultGraph(t *testing.T) {
	// Overlay-gated services live in opt-in compose overlays, not the default
	// dev compose. Reset/rebuild against the default file would fail with
	// "no such service" if these are listed.
	overlayGated := map[string]string{
		"mcp-claude-code": "docker/docker-compose.claude-code.yml",
	}

	for _, srv := range AllMCPServers() {
		expected, isGated := overlayGated[srv.Name]
		if !isGated {
			continue
		}
		if srv.OverlayFile != expected {
			t.Fatalf("%s: OverlayFile=%q, want %q", srv.Name, srv.OverlayFile, expected)
		}
	}

	allNames := AllMCPServiceNames()
	for name := range overlayGated {
		for _, n := range allNames {
			if n == name {
				t.Fatalf("AllMCPServiceNames must exclude overlay-gated %q (full rebuild would error)", name)
			}
		}
	}

	opts := DefaultOptions()
	opts.SkipClaudeCode = false
	for _, name := range GetMCPServersForProfile(opts) {
		if _, gated := overlayGated[name]; gated {
			t.Fatalf("GetMCPServersForProfile returned overlay-gated %q even with SkipClaudeCode=false; reset would try to start a non-existent service", name)
		}
	}
}

func TestUseLocalModelsDisablesAgentExerciseAudit(t *testing.T) {
	// When local-mode is on, the post-seed agent-tool-exercise audit hangs
	// indefinitely: the platform's circuit-recovery beat task probes the
	// (typically unfunded) cloud provider, marks it degraded, and the
	// degradation guard defers every dispatched agent-exercise task 300s
	// forever. Skip the audit when local mode is on.
	args := map[string]any{
		"profile":          "standard",
		"use_local_models": true,
	}
	opts := buildOptionsFromArgs(args)
	if !opts.UseLocalModels {
		t.Fatal("UseLocalModels should be true")
	}
	if opts.RunAgentExerciseAudit {
		t.Fatal("RunAgentExerciseAudit must be false when UseLocalModels is true")
	}
	if opts.AgentExerciseBlocking {
		t.Fatal("AgentExerciseBlocking must be false when UseLocalModels is true")
	}
}

func TestUseLocalModelsRoundTripsThroughArgsDict(t *testing.T) {
	// Regression: the TUI menu's executeResetWithOptions used to build a
	// hardcoded args dict that didn't include "use_local_models". So even
	// with UseLocalModels=true on the menu (correct confirm-screen display),
	// the arg got dropped before reaching the reset tool. The tool then built
	// its own ResetOptions from the args dict, UseLocalModels stayed false,
	// GetEnvVars never exported LF_LOCAL_MODELS_ENABLED, and the seeder
	// didn't apply local-models mode.
	//
	// This test asserts the full round-trip: setting UseLocalModels=true on
	// the menu's options, serializing to the args dict the same way menu.go
	// does, then parsing back via buildOptionsFromArgs must preserve the
	// flag. If it ever drops out of the dict again, this test catches it.
	original := DefaultOptions()
	original.UseLocalModels = true

	// Mirror exactly what cli/internal/cli/menu.go's executeResetWithOptions
	// constructs. Update both that dict and this one in lockstep when adding
	// new toggles.
	args := map[string]any{
		"confirm":            true,
		"profile":            string(original.Profile),
		"preserve_documents": original.PreserveDocuments,
		"limit_documents":    original.LimitDocuments,
		"skip_branding":      original.SkipBranding,
		"run_tests":          original.RunPostSeedTests,
		"run_simulations":    original.RunPostSeedSimulations,
		"verbose":            original.Verbose,
		"review":             original.ReviewWithAgent,
		"seed_openclaw":      original.SeedOpenClaw,
		"use_local_models":   original.UseLocalModels,
		"skip_onboarding":    original.SkipAgentOnboarding,
	}

	parsed := buildOptionsFromArgs(args)
	if !parsed.UseLocalModels {
		t.Fatal("UseLocalModels=true did not round-trip through menu args dict -> buildOptionsFromArgs")
	}
	env := parsed.GetEnvVars()
	if env["LF_LOCAL_MODELS_ENABLED"] != "1" {
		t.Fatalf("expected LF_LOCAL_MODELS_ENABLED=1 after round-trip, got %q", env["LF_LOCAL_MODELS_ENABLED"])
	}
}

func TestUseLocalModelsTogglePlumbing(t *testing.T) {
	off := DefaultOptions()
	if _, ok := off.GetEnvVars()["LF_LOCAL_MODELS_ENABLED"]; ok {
		t.Fatal("LF_LOCAL_MODELS_ENABLED must not be exported when UseLocalModels=false")
	}

	off.ApplyToggle("use_local_models", true)
	if !off.UseLocalModels {
		t.Fatal("ApplyToggle(use_local_models, true) did not flip UseLocalModels")
	}
	if got := off.GetEnvVars()["LF_LOCAL_MODELS_ENABLED"]; got != "1" {
		t.Fatalf("expected LF_LOCAL_MODELS_ENABLED=1, got %q", got)
	}

	found := false
	for _, item := range off.ToToggleList() {
		if item.Key != "use_local_models" {
			continue
		}
		found = true
		if item.Category != "Local Models" {
			t.Fatalf("expected category=\"Local Models\", got %q", item.Category)
		}
		if !item.Enabled {
			t.Fatal("toggle should reflect enabled=true after ApplyToggle")
		}
	}
	if !found {
		t.Fatal("use_local_models toggle missing from ToToggleList")
	}
}

func TestToEnvExportsAgentExerciseAuditFlags(t *testing.T) {
	opts := DevProfile()
	env := opts.GetEnvVars()

	if env["RESET_AGENT_EXERCISE_ENABLED"] != "1" {
		t.Fatalf("expected RESET_AGENT_EXERCISE_ENABLED=1, got %q", env["RESET_AGENT_EXERCISE_ENABLED"])
	}
	if env["RESET_AGENT_EXERCISE_STRICT"] != "0" {
		t.Fatalf("expected RESET_AGENT_EXERCISE_STRICT=0, got %q", env["RESET_AGENT_EXERCISE_STRICT"])
	}

	opts.RunAgentExerciseAudit = false
	opts.AgentExerciseBlocking = true
	env = opts.GetEnvVars()
	if env["RESET_AGENT_EXERCISE_ENABLED"] != "0" {
		t.Fatalf("expected RESET_AGENT_EXERCISE_ENABLED=0, got %q", env["RESET_AGENT_EXERCISE_ENABLED"])
	}
	if env["RESET_AGENT_EXERCISE_STRICT"] != "1" {
		t.Fatalf("expected RESET_AGENT_EXERCISE_STRICT=1, got %q", env["RESET_AGENT_EXERCISE_STRICT"])
	}
}

func TestToEnvExportsCreationGateFlags(t *testing.T) {
	launch := DefaultOptions()
	env := launch.GetEnvVars()
	if env["ENABLE_AGENT_CREATION"] != "0" {
		t.Fatalf("standard profile should lock agent creation, got %q", env["ENABLE_AGENT_CREATION"])
	}
	if env["ENABLE_ECOSYSTEM_CREATION"] != "0" {
		t.Fatalf("standard profile should lock ecosystem creation, got %q", env["ENABLE_ECOSYSTEM_CREATION"])
	}

	dev := MinimalProfile()
	env = dev.GetEnvVars()
	if env["ENABLE_AGENT_CREATION"] != "1" {
		t.Fatalf("minimal profile should enable agent creation, got %q", env["ENABLE_AGENT_CREATION"])
	}
	if env["ENABLE_ECOSYSTEM_CREATION"] != "1" {
		t.Fatalf("minimal profile should enable ecosystem creation, got %q", env["ENABLE_ECOSYSTEM_CREATION"])
	}
}
