package lifecycle

import "testing"

// clearLocalModelEnv makes the local-model env knobs deterministic for a test
// (localModelTag falls back to these host vars). t.Setenv auto-restores.
func clearLocalModelEnv(t *testing.T) {
	t.Helper()
	t.Setenv("LF_LOCAL_MODELS_TEXT_MODEL", "")
	t.Setenv("LF_LOCAL_MODELS_VISION_MODEL", "")
	t.Setenv("LF_LOCAL_MODELS_EMBED_MODEL", "")
	t.Setenv("LF_LOCAL_MODELS_REASONING_MODEL", "")
	t.Setenv("LF_LOCAL_MODELS_BACKGROUND_MODEL", "")
}

func TestLocalOllamaProfileParsing(t *testing.T) {
	for _, alias := range []string{"local_ollama", "local-ollama", "ollama"} {
		p, err := ParseProfile(alias)
		if err != nil {
			t.Fatalf("ParseProfile(%q) errored: %v", alias, err)
		}
		if p != ArchetypeLocalOllama {
			t.Fatalf("ParseProfile(%q) = %q, want %q", alias, p, ArchetypeLocalOllama)
		}
	}
}

func TestLocalOllamaProfileShape(t *testing.T) {
	opts := GetProfileOptions(ArchetypeLocalOllama)
	if !opts.UseLocalModels {
		t.Error("local_ollama must set UseLocalModels=true")
	}
	if !opts.SkipAgentOnboarding {
		t.Error("local_ollama must set SkipAgentOnboarding=true (consent-exempt, no LLM onboarding)")
	}
	if !opts.SkipVision {
		t.Error("local_ollama inherits SkipVision=true from minimal")
	}
	if opts.SeedingStrategy != "minimal" {
		t.Errorf("local_ollama SeedingStrategy = %q, want minimal", opts.SeedingStrategy)
	}
	// Local image generation: the engine is brought up and branding + avatars
	// are generated through it (the one cloud capability minimal drops, turned
	// back on against the local engine).
	if !opts.UseLocalImageEngine {
		t.Error("local_ollama must set UseLocalImageEngine=true (local image gen)")
	}
	if opts.SkipBranding {
		t.Error("local_ollama must generate ecosystem branding via the local engine (SkipBranding=false)")
	}
	if opts.SkipAvatars {
		t.Error("local_ollama must generate agent avatars via the local engine (SkipAvatars=false)")
	}
}

func TestLocalOllamaImageEnvVars(t *testing.T) {
	clearLocalModelEnv(t)
	t.Setenv("LF_LOCAL_MODELS_IMAGE_MODEL", "")
	opts := GetProfileOptions(ArchetypeLocalOllama)
	env := opts.GetEnvVars()

	// Branding on (not disabled) + avatars explicitly enabled, so the seed's
	// image steps actually fire and route to the local engine.
	if env["ENABLE_ECOSYSTEM_BRANDING_SEEDING"] == "false" {
		t.Error("local_ollama must not disable ecosystem branding seeding")
	}
	if env["ENABLE_AGENT_AVATAR_SEEDING"] != "true" {
		t.Errorf("ENABLE_AGENT_AVATAR_SEEDING = %q, want true", env["ENABLE_AGENT_AVATAR_SEEDING"])
	}
	// No explicit model -> var stays unset so the seed-time overlay applies its
	// default (sdxl).
	if v, ok := env["LF_LOCAL_MODELS_IMAGE_MODEL"]; ok {
		t.Errorf("LF_LOCAL_MODELS_IMAGE_MODEL should be unset by default, got %q", v)
	}

	// Explicit override flows through to the seeder.
	opts.LocalImageModel = "sd-1.5"
	env = opts.GetEnvVars()
	if env["LF_LOCAL_MODELS_IMAGE_MODEL"] != "sd-1.5" {
		t.Errorf("LF_LOCAL_MODELS_IMAGE_MODEL = %q, want sd-1.5", env["LF_LOCAL_MODELS_IMAGE_MODEL"])
	}
}

func TestLocalOllamaEnvVars(t *testing.T) {
	clearLocalModelEnv(t)
	env := GetProfileOptions(ArchetypeLocalOllama).GetEnvVars()
	for k, want := range map[string]string{
		"LF_LOCAL_MODELS_ENABLED": "1",
		"SKIP_RAG_TASKS":          "1",
		"SKIP_AGENT_ONBOARDING":   "1",
		// Strategy stays "minimal" (lean container set, no AI-gen, minimal
		// everything-else) but the seed contract is pinned to the ACTIVE local
		// profile: oss_minimal's body + recurring self-work jobs + slowed cadence.
		"SEEDING_STRATEGY": "minimal",
		"SEED_PROFILE":     "local_active",
	} {
		if env[k] != want {
			t.Errorf("env[%q] = %q, want %q", k, env[k], want)
		}
	}
	// No explicit model selection -> the var stays unset so the seed-time
	// overlay applies its own default.
	if v, ok := env["LF_LOCAL_MODELS_TEXT_MODEL"]; ok {
		t.Errorf("LF_LOCAL_MODELS_TEXT_MODEL should be unset by default, got %q", v)
	}
}

func TestLocalOllamaModelOverrideExports(t *testing.T) {
	clearLocalModelEnv(t)
	opts := GetProfileOptions(ArchetypeLocalOllama)
	opts.LocalTextModel = "llama3.1:8b"
	env := opts.GetEnvVars()
	if env["LF_LOCAL_MODELS_TEXT_MODEL"] != "llama3.1:8b" {
		t.Errorf("LF_LOCAL_MODELS_TEXT_MODEL = %q, want llama3.1:8b", env["LF_LOCAL_MODELS_TEXT_MODEL"])
	}
}

// TestLocalReasoningModelEnvForwarded pins the ≥16 GB upgrade path: an operator
// who sets LF_LOCAL_MODELS_REASONING_MODEL on the host must have it reach the
// seed subprocess, or the heavy-tier override is silently dropped and admin
// stays on the standard model. (Same for the background/economy tier.)
func TestLocalReasoningModelEnvForwarded(t *testing.T) {
	clearLocalModelEnv(t)
	t.Setenv("LF_LOCAL_MODELS_REASONING_MODEL", "qwen3:30b-a3b")
	t.Setenv("LF_LOCAL_MODELS_BACKGROUND_MODEL", "qwen3:1.7b")
	env := GetProfileOptions(ArchetypeLocalOllama).GetEnvVars()
	if env["LF_LOCAL_MODELS_REASONING_MODEL"] != "qwen3:30b-a3b" {
		t.Errorf("LF_LOCAL_MODELS_REASONING_MODEL = %q, want qwen3:30b-a3b (override dropped)", env["LF_LOCAL_MODELS_REASONING_MODEL"])
	}
	if env["LF_LOCAL_MODELS_BACKGROUND_MODEL"] != "qwen3:1.7b" {
		t.Errorf("LF_LOCAL_MODELS_BACKGROUND_MODEL = %q, want qwen3:1.7b (override dropped)", env["LF_LOCAL_MODELS_BACKGROUND_MODEL"])
	}
}

func TestLocalRequiredModels(t *testing.T) {
	clearLocalModelEnv(t)

	// local_ollama skips vision -> standard + economy text tiers are required
	// (the reasoning tier is optional — see LocalRequiredModels).
	got := GetProfileOptions(ArchetypeLocalOllama).LocalRequiredModels()
	if len(got) != 2 || got[0] != defaultLocalTextModel || got[1] != defaultLocalBackgroundModel {
		t.Errorf("local_ollama LocalRequiredModels = %v, want [%s %s]", got, defaultLocalTextModel, defaultLocalBackgroundModel)
	}

	// Vision enabled -> standard + economy + vision defaults.
	withVision := GetProfileOptions(ArchetypeLocalOllama)
	withVision.SkipVision = false
	got = withVision.LocalRequiredModels()
	if len(got) != 3 || got[0] != defaultLocalTextModel || got[1] != defaultLocalBackgroundModel || got[2] != defaultLocalVisionModel {
		t.Errorf("vision-on LocalRequiredModels = %v, want [%s %s %s]", got, defaultLocalTextModel, defaultLocalBackgroundModel, defaultLocalVisionModel)
	}

	// Explicit text override wins over the default; economy tier still required.
	override := GetProfileOptions(ArchetypeLocalOllama)
	override.LocalTextModel = "llama3.1:8b"
	got = override.LocalRequiredModels()
	if len(got) != 2 || got[0] != "llama3.1:8b" || got[1] != defaultLocalBackgroundModel {
		t.Errorf("override LocalRequiredModels = %v, want [llama3.1:8b %s]", got, defaultLocalBackgroundModel)
	}
}

func TestLocalRequiredModelsEnvFallback(t *testing.T) {
	clearLocalModelEnv(t)
	t.Setenv("LF_LOCAL_MODELS_TEXT_MODEL", "qwen3.6:9b")
	got := GetProfileOptions(ArchetypeLocalOllama).LocalRequiredModels()
	if len(got) != 2 || got[0] != "qwen3.6:9b" || got[1] != defaultLocalBackgroundModel {
		t.Errorf("env-fallback LocalRequiredModels = %v, want [qwen3.6:9b %s]", got, defaultLocalBackgroundModel)
	}
}

func TestLocalOllamaUsesMinimalMCPEnv(t *testing.T) {
	overrides := envOverridesForProfile(GetProfileOptions(ArchetypeLocalOllama))
	if overrides["LABORFORGE_ENV"] != "minimal" {
		t.Errorf("local_ollama LABORFORGE_ENV = %q, want minimal", overrides["LABORFORGE_ENV"])
	}
}
