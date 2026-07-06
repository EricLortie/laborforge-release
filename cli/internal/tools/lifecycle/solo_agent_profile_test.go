package lifecycle

import "testing"

func TestSoloAgentProfileParsing(t *testing.T) {
	for _, alias := range []string{"solo_agent", "solo-agent", "solo", "single_agent"} {
		p, err := ParseProfile(alias)
		if err != nil {
			t.Fatalf("ParseProfile(%q) errored: %v", alias, err)
		}
		if p != ArchetypeSoloAgent {
			t.Fatalf("ParseProfile(%q) = %q, want %q", alias, p, ArchetypeSoloAgent)
		}
	}
}

func TestSoloAgentProfileShape(t *testing.T) {
	opts := GetProfileOptions(ArchetypeSoloAgent)
	if opts.Profile != ArchetypeSoloAgent {
		t.Errorf("Profile = %q, want %q", opts.Profile, ArchetypeSoloAgent)
	}
	// Inherits MinimalProfile's lean, no-LLM-tolerant body.
	if opts.SeedingStrategy != "minimal" {
		t.Errorf("solo_agent SeedingStrategy = %q, want minimal", opts.SeedingStrategy)
	}
	// Onboarding stays ON (admin self-onboards; the consent flow resolves to the
	// single agent via the role resolver). Mirrors MinimalProfile.
	if opts.SkipAgentOnboarding {
		t.Error("solo_agent must keep agent onboarding on (SkipAgentOnboarding=false)")
	}
	// Agent selection is owned by the solo_agent seed contract (agents.allow_slugs),
	// NOT the Go body — so it must not hardcode an agent slug/tag filter here.
	if len(opts.AgentSlugs) != 0 {
		t.Errorf("solo_agent must not set AgentSlugs in Go (contract owns it); got %v", opts.AgentSlugs)
	}
	if len(opts.AgentTags) != 0 {
		t.Errorf("solo_agent must not set AgentTags in Go (contract owns it); got %v", opts.AgentTags)
	}
}

func TestSoloAgentEnvVars(t *testing.T) {
	env := GetProfileOptions(ArchetypeSoloAgent).GetEnvVars()
	// Strategy stays "minimal" (lean container set), but the seed contract is
	// pinned to solo_agent — the admin ecosystem + single admin agent + instinct
	// reflex layer.
	for k, want := range map[string]string{
		"SEEDING_STRATEGY": "minimal",
		"SEED_PROFILE":     "solo_agent",
	} {
		if env[k] != want {
			t.Errorf("env[%q] = %q, want %q", k, env[k], want)
		}
	}
	// The Go archetype must NOT emit SEED_AGENT_SLUGS — the solo_agent contract's
	// agents.allow_slugs drives agent selection on the Python side. If Go set it,
	// the env var would override the contract.
	if v, ok := env["SEED_AGENT_SLUGS"]; ok {
		t.Errorf("solo_agent must not emit SEED_AGENT_SLUGS (contract owns the allowlist), got %q", v)
	}
}

// Regression: picking solo_agent then toggling ANY modifier must STILL seed the
// solo_agent contract (one agent), not silently downgrade to oss_minimal (~25
// agents). ApplyToggle clobbers Profile→custom but leaves the immutable Archetype
// intact; GetEnvVars keys SEED_PROFILE on the surviving Archetype. The bug: solo
// + the default local_inference modifier — the single most common one-click for
// this persona — seeded the full admin roster instead of one agent.
func TestSoloAgentSurvivesModifiers(t *testing.T) {
	opts := SoloAgentProfile()
	opts.ApplyToggle("use_local_models", true) // the default Console modifier that tripped the bug
	if opts.Profile != ProfileCustom {
		t.Fatalf("expected ApplyToggle to mark Profile custom, got %q", opts.Profile)
	}
	if opts.Archetype != string(ArchetypeSoloAgent) {
		t.Fatalf("Archetype must survive ApplyToggle, got %q", opts.Archetype)
	}
	if got := opts.GetEnvVars()["SEED_PROFILE"]; got != "solo_agent" {
		t.Fatalf("solo_agent + modifier SEED_PROFILE = %q, want solo_agent (bug: downgraded to oss_minimal)", got)
	}
}

// Same defense for the local_ollama archetype's local_active pin — it has the
// identical Profile-clobber exposure.
func TestLocalOllamaSurvivesModifiers(t *testing.T) {
	opts := GetProfileOptions(ArchetypeLocalOllama)
	opts.ApplyToggle("skip_branding", true)
	if opts.Archetype != string(ArchetypeLocalOllama) {
		t.Fatalf("Archetype must survive ApplyToggle, got %q", opts.Archetype)
	}
	if got := opts.GetEnvVars()["SEED_PROFILE"]; got != "local_active" {
		t.Fatalf("local_ollama + modifier SEED_PROFILE = %q, want local_active", got)
	}
}
