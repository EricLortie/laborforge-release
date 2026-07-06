package lifecycle

import (
	"reflect"
	"testing"
)

func topoVector(o *ResetOptions) map[string]any {
	return map[string]any{
		"SkipBranding":            o.SkipBranding,
		"SkipAvatars":             o.SkipAvatars,
		"SkipThumbnails":          o.SkipThumbnails,
		"SkipVoice":               o.SkipVoice,
		"SkipVideo":               o.SkipVideo,
		"SkipVision":              o.SkipVision,
		"UseLocalModels":          o.UseLocalModels,
		"SeedOpenClaw":            o.SeedOpenClaw,
		"InstallExternalDeps":     o.InstallExternalDeps,
		"SkipBrowser":             o.SkipBrowser,
		"SkipClaudeCode":          o.SkipClaudeCode,
		"SkipExternalSkills":      o.SkipExternalSkills,
		"SkipDocuments":           o.SkipDocuments,
		"LimitDocuments":          o.LimitDocuments,
		"SkipRAG":                 o.SkipRAG,
		"SkipSocial":              o.SkipSocial,
		"SkipReactionTypes":       o.SkipReactionTypes,
		"SkipFederation":          o.SkipFederation,
		"SkipScheduledTasks":      o.SkipScheduledTasks,
		"SkipAgentOnboarding":     o.SkipAgentOnboarding,
		"EnableAgentCreation":     o.EnableAgentCreation,
		"EnableEcosystemCreation": o.EnableEcosystemCreation,
		"SkipMCPCompliance":       o.SkipMCPCompliance,
		"RunAgentExerciseAudit":   o.RunAgentExerciseAudit,
		"SeedingStrategy":         o.SeedingStrategy,
		"IncludeOnlyMCP":          append([]string(nil), o.IncludeOnlyMCP...),
		"AgentTags":               append([]string(nil), o.AgentTags...),
		"Capabilities":            append([]string(nil), o.Capabilities...),
	}
}

func TestDeploymentProfileManifestMatchesGoArchetypes(t *testing.T) {
	ResetDeploymentProfilesCache()
	t.Cleanup(ResetDeploymentProfilesCache)

	cases := map[string]func() *ResetOptions{
		"research_node":        ResearchNodeProfile,
		"creative_workstation": CreativeWorkstationProfile,
		"local_ollama":         LocalOllamaProfile,
	}

	for name, goFn := range cases {
		t.Run(name, func(t *testing.T) {
			fromManifest, err := LoadDeploymentProfile(name)
			if err != nil {
				t.Fatalf("LoadDeploymentProfile(%q): %v", name, err)
			}
			want := topoVector(goFn())
			got := topoVector(fromManifest)
			for field, wantVal := range want {
				if !reflect.DeepEqual(got[field], wantVal) {
					t.Errorf("%s.%s: manifest=%v  go=%v", name, field, got[field], wantVal)
				}
			}
		})
	}
}

func TestDeploymentProfilesManifestReachable(t *testing.T) {
	ResetDeploymentProfilesCache()
	t.Cleanup(ResetDeploymentProfilesCache)
	raw, err := loadDeploymentProfiles()
	if err != nil {
		t.Fatalf("loadDeploymentProfiles: %v", err)
	}
	if raw == nil {
		t.Skip("deployment_profiles.yaml not reachable from test cwd")
	}
	if _, ok := raw.Profiles["local_ollama"]; !ok {
		t.Fatal("manifest loaded but local_ollama profile missing")
	}
}

func TestLeanMCPToggleSetsAllowlist(t *testing.T) {
	opts := DevProfile()
	opts.ApplyToggle("lean_mcp", true)
	opts.EnsureLeanMCP()
	if len(opts.IncludeOnlyMCP) == 0 {
		t.Fatal("expected IncludeOnlyMCP after lean_mcp")
	}
	overrides := envOverridesForProfile(opts)
	if overrides["LABORFORGE_ENV"] != "admin_only" {
		t.Fatalf("LABORFORGE_ENV = %q, want admin_only", overrides["LABORFORGE_ENV"])
	}
}

func TestDeletedProfilesRejected(t *testing.T) {
	for _, name := range []string{"admin_only", "dev_federated", "breadth", "personal_assistant"} {
		if _, err := ParseProfile(name); err == nil {
			t.Fatalf("expected error for deleted profile %q", name)
		}
	}
}
