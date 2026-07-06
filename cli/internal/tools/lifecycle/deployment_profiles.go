package lifecycle

// Declarative deployment-profile loader.
//
// Phase 2 of the configuration/onboarding roadmap: build ResetOptions FROM the
// declarative manifest (imports/packages/platform/system/deployment_profiles.yaml)
// instead of the hardcoded Go archetype functions. The equivalence test
// (deployment_profiles_test.go) asserts that, for every profile, the manifest
// (base + topology overrides) reproduces the legacy Go archetype — so once green
// the Go bodies can be retired and a "profile" is truly data (authorable via
// import / MCP / UI, or by an agent installing for itself).
//
// Keep applyTopologyOverrides in lockstep with the ResetOptions feature flags.

import (
	"fmt"
	"os"
	"path/filepath"
	"sync"

	"gopkg.in/yaml.v3"
)

const deploymentProfilesFile = "imports/packages/platform/system/deployment_profiles.yaml"

// deploymentProfileRaw mirrors one entry under `profiles:` in the manifest. Only
// the fields that map onto ResetOptions are read here; host / provider_strategy /
// capabilities / population / scale are declarative axes consumed elsewhere (the
// install picker + preflight) and are intentionally ignored when building options.
type deploymentProfileRaw struct {
	Extends            string         `yaml:"extends"`         // granularity base: minimal|development|standard|full
	ExtendsProfile     string         `yaml:"extends_profile"` // compose from another profile (e.g. dev_federated <- admin_only)
	Topology           map[string]any `yaml:"topology"`
	AgentTags          []string       `yaml:"agent_tags"`
	CapabilitiesFilter []string       `yaml:"capabilities_filter"`
}

type deploymentProfilesRaw struct {
	Profiles map[string]deploymentProfileRaw `yaml:"profiles"`
}

var (
	loadedDeploymentProfiles     *deploymentProfilesRaw
	loadedDeploymentProfilesErr  error
	loadedDeploymentProfilesOnce sync.Once
)

// ResetDeploymentProfilesCache clears the parser cache. Test-only.
func ResetDeploymentProfilesCache() {
	loadedDeploymentProfiles = nil
	loadedDeploymentProfilesErr = nil
	loadedDeploymentProfilesOnce = sync.Once{}
}

// loadDeploymentProfiles reads + caches the manifest. Returns (nil, nil) when the
// file can't be located (binary outside a checkout) so callers fall back to the
// Go archetypes rather than crashing — mirrors loadSeedContract.
func loadDeploymentProfiles() (*deploymentProfilesRaw, error) {
	loadedDeploymentProfilesOnce.Do(func() {
		root := findRepoRoot()
		if root == "" {
			return
		}
		path := filepath.Join(root, deploymentProfilesFile)
		data, err := os.ReadFile(path)
		if err != nil {
			loadedDeploymentProfilesErr = fmt.Errorf("read deployment profiles %s: %w", path, err)
			return
		}
		var raw deploymentProfilesRaw
		if err := yaml.Unmarshal(data, &raw); err != nil {
			loadedDeploymentProfilesErr = fmt.Errorf("parse deployment profiles %s: %w", path, err)
			return
		}
		loadedDeploymentProfiles = &raw
	})
	return loadedDeploymentProfiles, loadedDeploymentProfilesErr
}

func baseOptionsFor(extends string) (*ResetOptions, error) {
	switch extends {
	case "minimal":
		return MinimalProfile(), nil
	case "development":
		return DevProfile(), nil
	case "standard":
		return DefaultOptions(), nil
	case "full":
		return FullProfile(), nil
	default:
		return nil, fmt.Errorf("unknown granularity base %q (want minimal|development|standard|full)", extends)
	}
}

func asBool(v any) bool     { b, _ := v.(bool); return b }
func asString(v any) string { s, _ := v.(string); return s }

// applyTopologyOverrides maps the manifest's snake_case topology keys onto the
// ResetOptions feature flags. An unknown key is an error (so the manifest can't
// silently drift from the struct).
func applyTopologyOverrides(o *ResetOptions, t map[string]any) error {
	for k, v := range t {
		switch k {
		case "skip_branding":
			o.SkipBranding = asBool(v)
		case "skip_avatars":
			o.SkipAvatars = asBool(v)
		case "skip_thumbnails":
			o.SkipThumbnails = asBool(v)
		case "skip_voice":
			o.SkipVoice = asBool(v)
		case "skip_video":
			o.SkipVideo = asBool(v)
		case "skip_vision":
			o.SkipVision = asBool(v)
		case "use_local_models":
			o.UseLocalModels = asBool(v)
		case "use_local_image_engine":
			o.UseLocalImageEngine = asBool(v)
		case "local_image_model":
			o.LocalImageModel = asString(v)
		case "seed_openclaw":
			o.SeedOpenClaw = asBool(v)
		case "install_external_deps":
			o.InstallExternalDeps = asBool(v)
		case "skip_browser":
			o.SkipBrowser = asBool(v)
		case "skip_claude_code":
			o.SkipClaudeCode = asBool(v)
		case "skip_external_skills":
			o.SkipExternalSkills = asBool(v)
		case "skip_documents":
			o.SkipDocuments = asBool(v)
		case "limit_documents":
			o.LimitDocuments = asBool(v)
		case "skip_rag":
			o.SkipRAG = asBool(v)
		case "skip_social":
			o.SkipSocial = asBool(v)
		case "skip_reaction_types":
			o.SkipReactionTypes = asBool(v)
		case "skip_federation":
			o.SkipFederation = asBool(v)
		case "skip_scheduled_tasks":
			o.SkipScheduledTasks = asBool(v)
		case "skip_agent_onboarding":
			o.SkipAgentOnboarding = asBool(v)
		case "enable_agent_creation":
			o.EnableAgentCreation = asBool(v)
		case "enable_ecosystem_creation":
			o.EnableEcosystemCreation = asBool(v)
		case "skip_mcp_compliance":
			o.SkipMCPCompliance = asBool(v)
		case "run_agent_exercise_audit":
			o.RunAgentExerciseAudit = asBool(v)
		case "seeding_strategy":
			o.SeedingStrategy = asString(v)
		case "include_only_mcp":
			switch s := asString(v); s {
			case "admin_only":
				o.IncludeOnlyMCP = AdminOnlyMCPServices()
			case "", "null":
				// leave nil (full category-gated set)
			default:
				return fmt.Errorf("unknown include_only_mcp preset %q", s)
			}
		default:
			return fmt.Errorf("unknown topology key %q", k)
		}
	}
	return nil
}

// LoadDeploymentProfile builds ResetOptions from the declarative manifest:
// resolve the base (granularity profile, or another profile via extends_profile),
// then apply topology overrides + the agent-tag / capability filters.
func LoadDeploymentProfile(name string) (*ResetOptions, error) {
	raw, err := loadDeploymentProfiles()
	if err != nil {
		return nil, err
	}
	if raw == nil {
		return nil, fmt.Errorf("deployment profiles manifest not found (binary outside a checkout?)")
	}
	p, ok := raw.Profiles[name]
	if !ok {
		return nil, fmt.Errorf("unknown deployment profile %q", name)
	}

	var opts *ResetOptions
	if p.ExtendsProfile != "" {
		opts, err = LoadDeploymentProfile(p.ExtendsProfile)
		if err != nil {
			return nil, fmt.Errorf("profile %q: resolve extends_profile %q: %w", name, p.ExtendsProfile, err)
		}
	} else {
		opts, err = baseOptionsFor(p.Extends)
		if err != nil {
			return nil, fmt.Errorf("profile %q: %w", name, err)
		}
	}

	if err := applyTopologyOverrides(opts, p.Topology); err != nil {
		return nil, fmt.Errorf("profile %q: %w", name, err)
	}
	if p.AgentTags != nil {
		opts.AgentTags = p.AgentTags
	}
	if p.CapabilitiesFilter != nil {
		opts.Capabilities = p.CapabilitiesFilter
	}
	return opts, nil
}
