package cli

import (
	"encoding/json"
	"fmt"

	"github.com/laborforge/cli/internal/tools/lifecycle"
	"github.com/spf13/cobra"
)

// reset config schema — the single source the desktop console renders from, so
// its profile/toggle/service options never drift from the canonical reset
// system. Actual resets run via the interactive menu, `lf tools call reset`, or
// `lf launch --config <spec>` (the full ResetOptions space).

type resetLocalModelsSchema struct {
	Text   string `json:"text"`
	Vision string `json:"vision"`
	Embed  string `json:"embed"`
}

type resetSpendFlagsSchema struct {
	AgentAudit   bool `json:"agent_audit"`
	Onboarding   bool `json:"onboarding"`
	Avatars      bool `json:"avatars"`
	Branding     bool `json:"branding"`
	UsesCloudAPI bool `json:"uses_cloud_api"`
}

type resetProfileSchema struct {
	ID              string                  `json:"id"`
	Label           string                  `json:"label"`
	Desc            string                  `json:"desc"`
	Group           string                  `json:"group"`
	Tier            string                  `json:"tier"` // primary | secondary
	Strategy        string                  `json:"seeding_strategy"`
	Features        map[string]bool         `json:"features"`
	DefaultServices []string                `json:"default_services"`
	LocalModels     *resetLocalModelsSchema `json:"local_models,omitempty"`
	SpendFlags      resetSpendFlagsSchema   `json:"spend_flags"`
}

type resetToggleSchema struct {
	Key      string `json:"key"`
	Name     string `json:"name"`
	Desc     string `json:"desc"`
	Category string `json:"category"`
	UsesLLM  bool   `json:"uses_llm,omitempty"`
}

type resetServiceSchema struct {
	Key       string `json:"key"`
	Name      string `json:"name"`
	Desc      string `json:"desc"`
	DefaultOn bool   `json:"default_on"`
}

type setupModeSchema struct {
	Key              string   `json:"key"`
	Label            string   `json:"label"`
	Desc             string   `json:"desc"`
	DefaultModifiers []string `json:"default_modifiers,omitempty"`
}

type setupModifierSchema struct {
	Key           string   `json:"key"`
	Label         string   `json:"label"`
	Desc          string   `json:"desc"`
	ConflictsWith []string `json:"conflicts_with,omitempty"`
	RequiresMode  []string `json:"requires_mode,omitempty"`
}

type resetSchema struct {
	Profiles          []resetProfileSchema  `json:"profiles"`
	SetupModes        []setupModeSchema     `json:"setup_modes"`
	SetupModifiers    []setupModifierSchema `json:"setup_modifiers"`
	Toggles           []resetToggleSchema   `json:"toggles"`
	Services          []resetServiceSchema  `json:"services"`
	SeedingStrategies []string              `json:"seeding_strategies"`
	SpecVersion       int                   `json:"spec_version"`
}

// resetProfileMeta is the curated display layer (label/desc/group/tier); the toggle
// DEFAULTS come from the canonical lifecycle profiles, not from here.
var resetProfileMeta = []struct{ id, label, desc, group, tier string }{
	{"local_ollama", "Local dev", "Host Ollama, $0 cloud, optional LocalAI images.", "Primary", "primary"},
	{"quiet", "Stable workspace", "Populated + persistent; no paid media or ongoing activity.", "Primary", "primary"},
	{"standard", "Full demo", "Normal full seeding — rich platform demo.", "Primary", "primary"},
	{"minimal", "Smoke test", "Bare minimum — quick smoke test (~2 min).", "Primary", "primary"},
	{"dev", "Federated dev", "Admin-only local body federated to prod (~5 min).", "Secondary", "secondary"},
	{"triad", "Triad", "Admin + brand + social slice, reduced cadence.", "Secondary", "secondary"},
	{"solo_agent", "Solo Agent", "Admin ecosystem + single admin agent + instinct reflexes.", "Secondary", "secondary"},
	{"full", "Full + verify", "Comprehensive with post-seed tests + simulations (~30 min).", "Secondary", "secondary"},
	{"creative_workstation", "Creative", "Media production — video/image/audio + external deps.", "Secondary", "secondary"},
	{"research_node", "Research", "Deep research — browser + full documents + RAG.", "Secondary", "secondary"},
}

func (c *CLI) newResetCommand() *cobra.Command {
	var schema, jsonOut bool
	cmd := &cobra.Command{
		Use:   "reset",
		Short: "Reset config schema (--schema); run a reset via the menu, `lf tools call reset`, or `lf launch --config`",
		RunE: func(cmd *cobra.Command, args []string) error {
			if schema {
				return dumpResetSchema(jsonOut)
			}
			fmt.Println("Run a reset interactively (lf → Setup), or:")
			fmt.Println("  lf tools call reset --param profile=local_ollama --param confirm=true")
			fmt.Println("  lf launch --config <spec.json> --yes        # full custom config")
			return nil
		},
	}
	cmd.Flags().BoolVar(&schema, "schema", false, "Output the reset config schema (profiles, toggles, services)")
	cmd.Flags().BoolVar(&jsonOut, "json", false, "JSON output (use with --schema)")
	return cmd
}

func dumpResetSchema(jsonOut bool) error {
	s := buildResetSchema()
	if jsonOut {
		data, err := json.MarshalIndent(s, "", "  ")
		if err != nil {
			return err
		}
		fmt.Println(string(data))
		return nil
	}
	fmt.Printf("%d profiles, %d toggles, %d optional services, %d seeding strategies\n",
		len(s.Profiles), len(s.Toggles), len(s.Services), len(s.SeedingStrategies))
	return nil
}

func defaultServicesForProfile(id string, opts *lifecycle.ResetOptions) []string {
	switch id {
	case "local_ollama", "minimal":
		return nil
	case "quiet", "standard", "full", "dev", "triad", "solo_agent", "creative_workstation", "research_node":
		return nil
	default:
		_ = opts
		return nil
	}
}

func spendFlagsFor(opts *lifecycle.ResetOptions) resetSpendFlagsSchema {
	return resetSpendFlagsSchema{
		AgentAudit:   opts.RunAgentExerciseAudit,
		Onboarding:   !opts.SkipAgentOnboarding,
		Avatars:      !opts.SkipAvatars,
		Branding:     !opts.SkipBranding,
		UsesCloudAPI: !opts.UseLocalModels,
	}
}

func localModelsFor(opts *lifecycle.ResetOptions) *resetLocalModelsSchema {
	if !opts.UseLocalModels && opts.Profile != lifecycle.ArchetypeLocalOllama {
		return nil
	}
	text := opts.LocalTextModel
	if text == "" {
		text = "qwen3:8b"
	}
	vision := opts.LocalVisionModel
	if vision == "" {
		vision = "gemma3:4b"
	}
	embed := opts.LocalEmbedModel
	if embed == "" {
		embed = "bge-m3"
	}
	return &resetLocalModelsSchema{Text: text, Vision: vision, Embed: embed}
}

func buildResetSchema() resetSchema {
	var profiles []resetProfileSchema
	for _, m := range resetProfileMeta {
		p, err := lifecycle.ParseProfile(m.id)
		if err != nil {
			continue
		}
		opts := lifecycle.GetProfileOptions(p)
		profiles = append(profiles, resetProfileSchema{
			ID: m.id, Label: m.label, Desc: m.desc, Group: m.group, Tier: m.tier,
			Strategy: opts.SeedingStrategy, Features: featureMap(opts),
			DefaultServices: defaultServicesForProfile(m.id, opts),
			LocalModels:     localModelsFor(opts),
			SpendFlags:      spendFlagsFor(opts),
		})
	}

	var toggles []resetToggleSchema
	for _, t := range lifecycle.DefaultOptions().ToToggleList() {
		usesLLM := t.Key == "run_agent_exercise_audit" || t.Key == "skip_onboarding" ||
			t.Key == "skip_avatars" || t.Key == "skip_branding"
		toggles = append(toggles, resetToggleSchema{
			Key: t.Key, Name: t.Name, Desc: t.Description, Category: t.Category, UsesLLM: usesLLM,
		})
	}

	var services []resetServiceSchema
	for _, sv := range lifecycle.DeployableServices() {
		services = append(services, resetServiceSchema{Key: sv.Key, Name: sv.Name, Desc: sv.Description, DefaultOn: sv.DefaultOn})
	}

	var modes []setupModeSchema
	for _, m := range lifecycle.SetupModes() {
		modes = append(modes, setupModeSchema{
			Key: m.Key, Label: m.Label, Desc: m.Desc, DefaultModifiers: m.DefaultModifiers,
		})
	}
	var modifiers []setupModifierSchema
	for _, m := range lifecycle.SetupModifiers() {
		modifiers = append(modifiers, setupModifierSchema{
			Key: m.Key, Label: m.Label, Desc: m.Desc,
			ConflictsWith: m.ConflictsWith, RequiresMode: m.RequiresMode,
		})
	}

	return resetSchema{
		Profiles:          profiles,
		SetupModes:        modes,
		SetupModifiers:    modifiers,
		Toggles:           toggles,
		Services:          services,
		SeedingStrategies: []string{"minimal", "development", "standard", "full", "dev-federated", "triad-dev"},
		SpecVersion:       3,
	}
}
