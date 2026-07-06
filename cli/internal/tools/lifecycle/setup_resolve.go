package lifecycle

import (
	"fmt"
	"sort"
	"strings"
)

// Setup mode keys (paradigm — one pick: WHAT you're here to do).
const (
	SetupModeSoloAgent  = "solo_agent"
	SetupModeWorkspace  = "workspace"
	SetupModeSpecialist = "specialist"
	SetupModeValidate   = "validate"
)

// Specialist sub-mode keys (when SetupModeSpecialist). "solo" was promoted to a
// top-level paradigm (SetupModeSoloAgent) — driving one broad agent is its own
// intent, not a capability archetype. "showcase" was retired entirely: it was a
// population SCALE masquerading as an intent (population is now the opt-in demo
// ecosystems, not a blueprint card).
const (
	SetupSpecialistResearch = "research"
	SetupSpecialistCreative = "creative"
)

// Setup modifier chip keys (multi-select).
const (
	SetupModLocalInference   = "local_inference"
	SetupModLocalImages      = "local_images"
	SetupModIdleAutonomy     = "idle_autonomy"
	SetupModLeanMCP          = "lean_mcp"
	SetupModFullVerify       = "full_verify"
	SetupModTriad            = "triad"
	SetupModFederatedDev     = "federated_dev"
	SetupModSeedAllProviders = "seed_all_providers"
)

// SetupSelection is the Console Setup loadout before expert overrides.
type SetupSelection struct {
	Mode           string
	Specialist     string
	Modifiers      []string
	ExpertFeatures map[string]bool
}

// ResolvedSetup is the launch-ready profile + full toggle map.
type ResolvedSetup struct {
	Profile  ResetProfile
	Features map[string]bool
	Seeding  string
	Services []string
	// Ecosystems is the paradigm's default seeded-ecosystem set — the payload the
	// Console pre-fills its ecosystem selector with (operator can still adjust).
	// admin only, except the branded workspace (or an explicit triad modifier),
	// which adds brand + social. Demo ecosystems are never defaulted on.
	Ecosystems []string
	Label      string
	Custom     bool
}

// SetupModeMeta describes one game mode for schema/UI.
type SetupModeMeta struct {
	Key              string
	Label            string
	Desc             string
	DefaultModifiers []string
}

// SetupModifierMeta describes one modifier chip for schema/UI.
type SetupModifierMeta struct {
	Key           string
	Label         string
	Desc          string
	ConflictsWith []string
	RequiresMode  []string
}

// SetupModes returns canonical mode metadata for schema export.
func SetupModes() []SetupModeMeta {
	return []SetupModeMeta{
		{
			Key: SetupModeSoloAgent, Label: "One broad agent",
			Desc:             "Drive a single capable agent with every tool — the codex / hermes paradigm.",
			DefaultModifiers: []string{SetupModLocalInference, SetupModLocalImages},
		},
		{
			Key: SetupModeWorkspace, Label: "Branded workspace",
			Desc: "A LaborForge for a brand, group, or project — admin + brand + social ecosystems, populated.",
		},
		{
			Key: SetupModeSpecialist, Label: "One capability, deep",
			Desc: "Capability-focused archetype — research or creative.",
		},
		{
			Key: SetupModeValidate, Label: "Just validate",
			Desc:             "Fast smoke / CI — lean substrate, platform ecosystems only.",
			DefaultModifiers: []string{SetupModLocalInference, SetupModLocalImages},
		},
	}
}

// SetupModifiers returns canonical modifier metadata for schema export.
func SetupModifiers() []SetupModifierMeta {
	return []SetupModifierMeta{
		{Key: SetupModLocalInference, Label: "Local inference", Desc: "$0 cloud — host Ollama for text/embed"},
		{Key: SetupModLocalImages, Label: "Local images", Desc: "LocalAI image gen for branding/avatars"},
		{Key: SetupModIdleAutonomy, Label: "Idle autonomy", Desc: "Pause scheduled tasks after seed"},
		{Key: SetupModLeanMCP, Label: "Lean MCP", Desc: "~21 admin-tier MCP containers"},
		{Key: SetupModFullVerify, Label: "Full verify", Desc: "Post-seed tests + simulations"},
		{Key: SetupModSeedAllProviders, Label: "Seed all providers", Desc: "Every provider from api_keys.yaml, incl. keyless — visible but inert (kick the tires)"},
		{
			Key: SetupModTriad, Label: "Triad slice", Desc: "Admin + brand + social (3 platform ecosystems)",
			ConflictsWith: []string{SetupModFederatedDev}, RequiresMode: []string{SetupModeValidate, SetupModeWorkspace},
		},
		{
			Key: SetupModFederatedDev, Label: "Federated dev", Desc: "Admin-only body federated to prod",
			ConflictsWith: []string{SetupModTriad}, RequiresMode: []string{SetupModeValidate, SetupModeWorkspace},
		},
	}
}

// DefaultSetupSelection is the recommended daily-driver loadout: the powerful
// local solo agent (admin ecosystem, one broad-tool agent) on $0 local models —
// the way this actually gets used (the "desire path"), not the full platform.
func DefaultSetupSelection() SetupSelection {
	return SetupSelection{
		Mode:      SetupModeSoloAgent,
		Modifiers: []string{SetupModLocalInference, SetupModLocalImages},
	}
}

// OptionsFeatureMap captures the full toggle state for comparison / launch specs.
func OptionsFeatureMap(o *ResetOptions) map[string]bool {
	if o == nil {
		return nil
	}
	m := make(map[string]bool)
	for _, t := range o.ToToggleList() {
		m[t.Key] = t.Enabled
	}
	return m
}

// ResolveSetup maps mode + modifiers (+ optional expert toggles) to profile + features.
func ResolveSetup(sel SetupSelection) (*ResolvedSetup, error) {
	mode := strings.TrimSpace(strings.ToLower(sel.Mode))
	if mode == "" {
		mode = SetupModeValidate
	}
	mods := normalizeModifiers(sel.Modifiers, mode)

	base, err := baseProfileForSelection(mode, sel.Specialist, mods)
	if err != nil {
		return nil, err
	}
	opts := cloneResetOptions(GetProfileOptions(base))
	applySetupModifiers(opts, mods, mode)
	promoteCanonicalProfile(opts, base)
	baseFeatures := OptionsFeatureMap(opts)

	if sel.ExpertFeatures != nil {
		for k, v := range sel.ExpertFeatures {
			opts.ApplyToggle(k, v)
		}
	}
	promoteCanonicalProfile(opts, base)

	custom := false
	if sel.ExpertFeatures != nil {
		for k, v := range sel.ExpertFeatures {
			if baseFeatures[k] != v {
				custom = true
				break
			}
		}
	}

	return &ResolvedSetup{
		Profile:    opts.Profile,
		Features:   OptionsFeatureMap(opts),
		Seeding:    opts.SeedingStrategy,
		Services:   nil,
		Ecosystems: paradigmEcosystems(mode, mods),
		Label:      buildSetupLabel(mode, sel.Specialist, mods, opts.Profile),
		Custom:     custom,
	}, nil
}

// paradigmEcosystems is the default seeded-ecosystem set a paradigm emits — the
// payload the Console pre-fills its ecosystem selector with. admin is the
// always-on core; only the branded workspace (or an explicit triad modifier)
// adds the brand + social platform ecosystems. Demo ecosystems are never
// defaulted on — they are opt-in in the selector. The all-3-seeded shape is the
// laborforge.io prod/branded config, not the open-source baseline.
func paradigmEcosystems(mode string, mods []string) []string {
	if containsModifier(mods, SetupModTriad) {
		return []string{"admin", "brand", "social"}
	}
	switch mode {
	case SetupModeWorkspace:
		return []string{"admin", "brand", "social"}
	default: // solo_agent, specialist, validate — the admin-only core
		return []string{"admin"}
	}
}

// InferSetupSelection reverse-maps a profile + features to mode/modifiers for the UI.
func InferSetupSelection(profile string, features map[string]bool) SetupSelection {
	legacy := legacyProfileSelections()
	if sel, ok := legacy[profile]; ok {
		out := sel
		if features != nil {
			if exp, err := ResolveSetup(sel); err == nil {
				out.ExpertFeatures = expertDelta(exp.Features, features)
			}
		}
		return out
	}

	p, err := ParseProfile(profile)
	if err != nil {
		return DefaultSetupSelection()
	}
	canon := GetProfileOptions(p)
	if features != nil {
		for k, v := range features {
			canon.ApplyToggle(k, v)
		}
	}
	promoteCanonicalProfile(canon, canon.Profile)

	for _, id := range legacyProfileInferOrder {
		sel := legacy[id]
		exp, err := ResolveSetup(sel)
		if err != nil {
			continue
		}
		if string(exp.Profile) == id && exp.Profile == canon.Profile && featureMapsEqual(exp.Features, OptionsFeatureMap(canon)) {
			out := sel
			if features != nil {
				out.ExpertFeatures = expertDelta(exp.Features, features)
			}
			return out
		}
	}

	// Fallback: profile id hint + modifier inference from quiet/local flags.
	// Standard/Full no longer have their own Console card (Showcase retired) —
	// they map to the multi-agent workspace paradigm, the closest intent.
	out := SetupSelection{Mode: SetupModeWorkspace, Modifiers: inferModifiersFromFeatures(OptionsFeatureMap(canon))}
	switch canon.Profile {
	case ProfileMinimal, ArchetypeLocalOllama:
		out.Mode = SetupModeValidate
	case ProfileQuiet, ProfileStandard, ProfileFull:
		out.Mode = SetupModeWorkspace
	case ArchetypeResearchNode:
		out.Mode, out.Specialist = SetupModeSpecialist, SetupSpecialistResearch
	case ArchetypeCreativeWorkstation:
		out.Mode, out.Specialist = SetupModeSpecialist, SetupSpecialistCreative
	case ArchetypeSoloAgent:
		out.Mode = SetupModeSoloAgent
	case ProfileTriad:
		out.Modifiers = append(out.Modifiers, SetupModTriad)
	case ProfileDev:
		out.Modifiers = append(out.Modifiers, SetupModFederatedDev)
	}
	if features != nil {
		if base, err := ResolveSetup(out); err == nil {
			out.ExpertFeatures = expertDelta(base.Features, features)
		}
	}
	return out
}

func legacyProfileSelections() map[string]SetupSelection {
	return map[string]SetupSelection{
		"minimal":              {Mode: SetupModeValidate},
		"local_ollama":         {Mode: SetupModeValidate, Modifiers: []string{SetupModLocalInference, SetupModLocalImages}},
		"quiet":                {Mode: SetupModeWorkspace},
		"dev":                  {Mode: SetupModeWorkspace, Modifiers: []string{SetupModFederatedDev}},
		"triad":                {Mode: SetupModeWorkspace, Modifiers: []string{SetupModTriad}},
		"solo_agent":           {Mode: SetupModeSoloAgent},
		"research_node":        {Mode: SetupModeSpecialist, Specialist: SetupSpecialistResearch},
		"creative_workstation": {Mode: SetupModeSpecialist, Specialist: SetupSpecialistCreative},
	}
	// standard/full have no Console card (Showcase retired); InferSetupSelection's
	// fallback maps them to the workspace paradigm. They stay valid CLI profiles.
}

// More specific profiles first — solo_agent shares toggle state with minimal.
var legacyProfileInferOrder = []string{
	"local_ollama",
	"solo_agent",
	"research_node",
	"creative_workstation",
	"triad",
	"dev",
	"quiet",
	"minimal",
}

func normalizeModifiers(mods []string, mode string) []string {
	seen := make(map[string]bool)
	var out []string
	for _, m := range mods {
		m = strings.TrimSpace(strings.ToLower(m))
		if m == "" || seen[m] {
			continue
		}
		// Single-purpose paradigms (specialist archetype, one broad agent) don't
		// take the ecosystem-slice modifiers — they own their population shape.
		if (mode == SetupModeSpecialist || mode == SetupModeSoloAgent) && (m == SetupModTriad || m == SetupModFederatedDev) {
			continue
		}
		seen[m] = true
		out = append(out, m)
	}
	if seen[SetupModTriad] && seen[SetupModFederatedDev] {
		out = withoutModifier(out, SetupModFederatedDev)
	}
	sort.Strings(out)
	return out
}

func withoutModifier(mods []string, drop string) []string {
	var out []string
	for _, m := range mods {
		if m != drop {
			out = append(out, m)
		}
	}
	return out
}

func baseProfileForSelection(mode, specialist string, mods []string) (ResetProfile, error) {
	if containsModifier(mods, SetupModTriad) {
		return ProfileTriad, nil
	}
	if containsModifier(mods, SetupModFederatedDev) {
		return ProfileDev, nil
	}
	switch mode {
	case SetupModeSoloAgent:
		return ArchetypeSoloAgent, nil
	case SetupModeSpecialist:
		switch strings.TrimSpace(strings.ToLower(specialist)) {
		case SetupSpecialistCreative:
			return ArchetypeCreativeWorkstation, nil
		default:
			return ArchetypeResearchNode, nil
		}
	case SetupModeWorkspace:
		return ProfileQuiet, nil
	case SetupModeValidate:
		return ProfileMinimal, nil
	default:
		return ProfileMinimal, fmt.Errorf("unknown setup mode %q", mode)
	}
}

func applySetupModifiers(opts *ResetOptions, mods []string, mode string) {
	if opts == nil {
		return
	}
	// Set fields directly — ApplyToggle marks ProfileCustom, which breaks archetype
	// profiles (solo_agent + local_inference must stay solo_agent for seed + preview).
	//
	// "Seed all providers" (kick the tires): an orthogonal overlay on any
	// blueprint that seeds every provider block (incl. placeholders). This is a
	// non-toggle field (absent from ToToggleList) so it never perturbs
	// promoteCanonicalProfile's feature-map match — the actual reset also threads
	// it explicitly through RunReset. Set here so the resolve/preview reflects it.
	if containsModifier(mods, SetupModSeedAllProviders) {
		opts.SeedAllProviders = true
	}
	if containsModifier(mods, SetupModLocalInference) {
		opts.UseLocalModels = true
	}
	if containsModifier(mods, SetupModLocalImages) {
		opts.UseLocalImageEngine = true
		opts.SkipBranding = false
		opts.SkipAvatars = false
		if mode == SetupModeValidate {
			opts.SkipAgentOnboarding = true
		}
	}
	if containsModifier(mods, SetupModIdleAutonomy) {
		opts.SkipScheduledTasks = true
	}
	if containsModifier(mods, SetupModLeanMCP) {
		opts.LeanMCP = true
	}
	if containsModifier(mods, SetupModFullVerify) && opts.Profile != ProfileFull {
		opts.RunPostSeedTests = true
		opts.RunPostSeedSimulations = true
	}
}

var canonicalProfileCandidates = []ResetProfile{
	ArchetypeLocalOllama,
	ProfileMinimal,
	ProfileQuiet,
	ProfileStandard,
	ProfileFull,
	ProfileDev,
	ProfileTriad,
	ArchetypeResearchNode,
	ArchetypeCreativeWorkstation,
	ArchetypeSoloAgent,
}

func promoteCanonicalProfile(opts *ResetOptions, base ResetProfile) {
	if opts == nil {
		return
	}
	got := OptionsFeatureMap(opts)
	var fallback *ResetOptions
	for _, p := range canonicalProfileCandidates {
		canon := GetProfileOptions(p)
		if !featureMapsEqual(got, OptionsFeatureMap(canon)) {
			continue
		}
		if p == base || canon.Profile == base {
			opts.Profile = canon.Profile
			opts.Archetype = canon.Archetype
			if canon.SeedingStrategy != "" {
				opts.SeedingStrategy = canon.SeedingStrategy
			}
			return
		}
		if fallback == nil {
			cp := *canon
			fallback = &cp
		}
	}
	if fallback != nil {
		opts.Profile = fallback.Profile
		opts.Archetype = fallback.Archetype
		if fallback.SeedingStrategy != "" {
			opts.SeedingStrategy = fallback.SeedingStrategy
		}
	}
}

func featureMapsEqual(a, b map[string]bool) bool {
	if len(a) != len(b) {
		return false
	}
	for k, v := range a {
		if b[k] != v {
			return false
		}
	}
	return true
}

func containsModifier(mods []string, key string) bool {
	for _, m := range mods {
		if m == key {
			return true
		}
	}
	return false
}

func cloneResetOptions(o *ResetOptions) *ResetOptions {
	if o == nil {
		return DefaultOptions()
	}
	b, err := jsonCloneResetOptions(o)
	if err != nil {
		cp := *o
		return &cp
	}
	return b
}

func jsonCloneResetOptions(o *ResetOptions) (*ResetOptions, error) {
	// Avoid adding encoding/json to hot path for a large struct — shallow copy suffices
	// because ApplyToggle only mutates fields we touch after clone.
	cp := *o
	if o.IncludeOnlyMCP != nil {
		cp.IncludeOnlyMCP = append([]string(nil), o.IncludeOnlyMCP...)
	}
	if o.AgentTags != nil {
		cp.AgentTags = append([]string(nil), o.AgentTags...)
	}
	if o.Capabilities != nil {
		cp.Capabilities = append([]string(nil), o.Capabilities...)
	}
	if o.ComposeProfiles != nil {
		cp.ComposeProfiles = append([]string(nil), o.ComposeProfiles...)
	}
	return &cp, nil
}

func inferModifiersFromFeatures(f map[string]bool) []string {
	var mods []string
	if f["use_local_models"] {
		mods = append(mods, SetupModLocalInference)
	}
	if f["use_local_image_engine"] {
		mods = append(mods, SetupModLocalImages)
	}
	if f["skip_scheduled_tasks"] {
		mods = append(mods, SetupModIdleAutonomy)
	}
	if f["lean_mcp"] {
		mods = append(mods, SetupModLeanMCP)
	}
	if f["run_tests"] && f["run_simulations"] {
		mods = append(mods, SetupModFullVerify)
	}
	sort.Strings(mods)
	return mods
}

func expertDelta(base, actual map[string]bool) map[string]bool {
	if actual == nil {
		return nil
	}
	delta := make(map[string]bool)
	for k, v := range actual {
		if base[k] != v {
			delta[k] = v
		}
	}
	if len(delta) == 0 {
		return nil
	}
	return delta
}

func buildSetupLabel(mode, specialist string, mods []string, profile ResetProfile) string {
	parts := []string{mode}
	if mode == SetupModeSpecialist && specialist != "" {
		parts = append(parts, specialist)
	}
	if len(mods) > 0 {
		parts = append(parts, strings.Join(mods, "+"))
	}
	parts = append(parts, "→", string(profile))
	return strings.Join(parts, " ")
}
