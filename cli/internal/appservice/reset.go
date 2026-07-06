package appservice

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"regexp"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// Reset drives the FULL configuration space, not the narrow reset tool:
//   - ResetSchema reads the canonical schema from `lf reset --schema --json`
//     (16 profiles with their complete feature defaults, the 30-toggle list, the
//     deployable services, seeding strategies).
//   - RunReset assembles a DeploymentProfile spec and applies it with
//     `lf launch --config <spec> --yes` — which hydrates the entire ResetOptions
//     space (Features map = full ToToggleList) and reseeds.
// Execution always goes through the CLI (the GUI drives the same `lf launch` a
// script would); the lifecycle import is used only for pure setup-resolution
// helpers (ResolveSetup / InferSetup), never to run a reset in-process.

// --- schema (rendered by the UI) ---

// SetupModeSchema is one blueprint in the Setup picker. Key/Label/Desc/
// DefaultModifiers come from the CLI schema (the source of truth for the mode
// set); Tagline/Highlights/BestFor/Facts are console presentation, added by
// enrichSetupModes so the picker cards are high-signal without the CLI having
// to carry GUI copy.
type SetupModeSchema struct {
	Key              string   `json:"key"`
	Label            string   `json:"label"`
	Desc             string   `json:"desc"`
	DefaultModifiers []string `json:"default_modifiers,omitempty"`

	Tagline    string   `json:"tagline,omitempty"`    // one-line CTA lead
	Highlights []string `json:"highlights,omitempty"` // capability bullets
	BestFor    string   `json:"best_for,omitempty"`   // "Best for: …" footer
	Facts      []string `json:"facts,omitempty"`      // live-derived chips (seed/providers/spend)
}

// SetupModifierSchema is one modifier chip in the Setup picker.
type SetupModifierSchema struct {
	Key           string   `json:"key"`
	Label         string   `json:"label"`
	Desc          string   `json:"desc"`
	ConflictsWith []string `json:"conflicts_with,omitempty"`
	RequiresMode  []string `json:"requires_mode,omitempty"`
}

// ResolvedSetupView is the launch-ready loadout from mode + modifiers.
type ResolvedSetupView struct {
	Profile    string          `json:"profile"`
	Features   map[string]bool `json:"features"`
	Seeding    string          `json:"seeding"`
	Services   []string        `json:"services"`
	Ecosystems []string        `json:"ecosystems"` // paradigm default ecosystem set — pre-fills the selector
	Label      string          `json:"label"`
	Custom     bool            `json:"custom"`
}

// SetupSelectionView is the inferred mode/modifier state.
type SetupSelectionView struct {
	Mode       string   `json:"mode"`
	Specialist string   `json:"specialist,omitempty"`
	Modifiers  []string `json:"modifiers"`
}

type ResetProfileSchema struct {
	ID              string                  `json:"id"`
	Label           string                  `json:"label"`
	Desc            string                  `json:"desc"`
	Group           string                  `json:"group"`
	Tier            string                  `json:"tier"`
	Strategy        string                  `json:"seeding_strategy"`
	Features        map[string]bool         `json:"features"`
	DefaultServices []string                `json:"default_services"`
	LocalModels     *ResetLocalModelsSchema `json:"local_models,omitempty"`
	SpendFlags      ResetSpendFlagsSchema   `json:"spend_flags"`
}

type ResetLocalModelsSchema struct {
	Text   string `json:"text"`
	Vision string `json:"vision"`
	Embed  string `json:"embed"`
}

type ResetSpendFlagsSchema struct {
	AgentAudit   bool `json:"agent_audit"`
	Onboarding   bool `json:"onboarding"`
	Avatars      bool `json:"avatars"`
	Branding     bool `json:"branding"`
	UsesCloudAPI bool `json:"uses_cloud_api"`
}

type ResetToggleSchema struct {
	Key      string `json:"key"`
	Name     string `json:"name"`
	Desc     string `json:"desc"`
	Category string `json:"category"`
	UsesLLM  bool   `json:"uses_llm,omitempty"`
}

type ResetServiceSchema struct {
	Key       string `json:"key"`
	Name      string `json:"name"`
	Desc      string `json:"desc"`
	DefaultOn bool   `json:"default_on"`
}

type ResetSchemaView struct {
	Profiles          []ResetProfileSchema  `json:"profiles"`
	SetupModes        []SetupModeSchema     `json:"setup_modes"`
	SetupModifiers    []SetupModifierSchema `json:"setup_modifiers"`
	Toggles           []ResetToggleSchema   `json:"toggles"`
	Services          []ResetServiceSchema  `json:"services"`
	SeedingStrategies []string              `json:"seeding_strategies"`
	SpecVersion       int                   `json:"spec_version"`
}

// LocalModelsInput carries optional Ollama model tag overrides for local dev.
type LocalModelsInput struct {
	Text   string `json:"text"`
	Vision string `json:"vision"`
	Embed  string `json:"embed"`
}

// ResetSchema returns the canonical reset config schema via the CLI.
func (s *Service) ResetSchema(ctx context.Context) (*ResetSchemaView, error) {
	cmd, err := s.lfCommand(ctx, "reset", "--schema", "--json")
	if err != nil {
		return nil, err
	}
	out, err := cmd.CombinedOutput()
	if err != nil {
		return nil, fmt.Errorf("reset schema: %w (%s)", err, strings.TrimSpace(string(out)))
	}
	var sc ResetSchemaView
	if err := json.Unmarshal(out, &sc); err != nil {
		return nil, err
	}
	enrichSetupModes(&sc)
	return &sc, nil
}

// blueprintCopy is the curated console presentation for one blueprint.
type blueprintCopy struct {
	tagline    string
	highlights []string
	bestFor    string
}

// blueprintCopyByKey is the console's high-signal copy per blueprint, keyed by
// the CLI mode key. A key with no entry simply renders without extra copy, so
// adding a mode in the CLI degrades gracefully rather than breaking the picker.
var blueprintCopyByKey = map[string]blueprintCopy{
	"solo_agent": {
		tagline: "Drive one capable agent with every tool.",
		highlights: []string{
			"A single admin-tier agent, broad tool access",
			"The codex / hermes single-agent paradigm",
			"Point Claude Code or Cursor at it via an external token",
		},
		bestFor: "Driving one agent like a coding assistant",
	},
	"workspace": {
		tagline: "A LaborForge for a brand, group, or project.",
		highlights: []string{
			"Admin + brand + social platform ecosystems",
			"Many agents across the three, populated",
			"The branded / team shape — demo content stays off",
		},
		bestFor: "Standing up a branded or group LaborForge",
	},
	"specialist": {
		tagline: "One capability, provisioned deep.",
		highlights: []string{
			"Pick an archetype: research or creative",
			"Only the services that archetype needs",
			"Focused seed, not a full population",
		},
		bestFor: "Exercising one capability end-to-end",
	},
	"validate": {
		tagline: "Lean substrate for fast checks and CI.",
		highlights: []string{
			"Platform ecosystems only, minimal seed",
			"Local inference + images by default",
			"Fastest path to a green smoke run",
		},
		bestFor: "Verifying a build or a fresh install",
	},
}

// enrichSetupModes attaches curated copy and live, resolve-derived facts to each
// blueprint so the picker cards differentiate on capability, not just a label.
// Facts are computed once per schema fetch (the frontend caches the schema), not
// per render.
func enrichSetupModes(sc *ResetSchemaView) {
	if sc == nil {
		return
	}
	profByID := make(map[string]ResetProfileSchema, len(sc.Profiles))
	for _, p := range sc.Profiles {
		profByID[p.ID] = p
	}
	for i := range sc.SetupModes {
		m := &sc.SetupModes[i]
		if c, ok := blueprintCopyByKey[m.Key]; ok {
			m.Tagline = c.tagline
			m.Highlights = c.highlights
			m.BestFor = c.bestFor
		}
		m.Facts = blueprintFacts(m, profByID)
	}
}

// blueprintFacts resolves a blueprint's default loadout and returns a few
// legible chips (seed strategy, local vs cloud, whether it spends on LLMs) so
// the differences between blueprints are visible at a glance and always
// accurate to what the mode actually provisions.
func blueprintFacts(m *SetupModeSchema, profByID map[string]ResetProfileSchema) []string {
	sel := lifecycle.SetupSelection{Mode: m.Key, Modifiers: m.DefaultModifiers}
	if m.Key == lifecycle.SetupModeSpecialist {
		sel.Specialist = lifecycle.SetupSpecialistResearch
	}
	resolved, err := lifecycle.ResolveSetup(sel)
	if err != nil || resolved == nil {
		return nil
	}
	var facts []string
	if resolved.Seeding != "" {
		facts = append(facts, resolved.Seeding+" seed")
	}
	// Provider is the cost signal and it differentiates blueprints (local-default
	// modes vs cloud). A separate "LLM spend" chip was redundant with this and
	// read as a contradiction next to "Local-only" (local LLM work is $0).
	if p, ok := profByID[string(resolved.Profile)]; ok && p.SpendFlags.UsesCloudAPI {
		facts = append(facts, "Cloud API")
	} else {
		facts = append(facts, "Local-only")
	}
	return facts
}

// ResolveSetup maps game mode + modifiers (+ expert toggles) to profile + features.
func (s *Service) ResolveSetup(
	_ context.Context,
	mode, specialist string,
	modifiers []string,
	expertFeatures map[string]bool,
) (*ResolvedSetupView, error) {
	sel := lifecycle.SetupSelection{
		Mode:           mode,
		Specialist:     specialist,
		Modifiers:      modifiers,
		ExpertFeatures: expertFeatures,
	}
	resolved, err := lifecycle.ResolveSetup(sel)
	if err != nil {
		return nil, err
	}
	return mapResolvedSetup(resolved), nil
}

// InferSetup maps a profile + features back to mode/modifiers for the UI.
func (s *Service) InferSetup(_ context.Context, profile string, features map[string]bool) (*SetupSelectionView, error) {
	sel := lifecycle.InferSetupSelection(profile, features)
	return &SetupSelectionView{
		Mode:       sel.Mode,
		Specialist: sel.Specialist,
		Modifiers:  sel.Modifiers,
	}, nil
}

func mapResolvedSetup(r *lifecycle.ResolvedSetup) *ResolvedSetupView {
	if r == nil {
		return &ResolvedSetupView{Features: map[string]bool{}}
	}
	return &ResolvedSetupView{
		Profile:    string(r.Profile),
		Features:   r.Features,
		Seeding:    r.Seeding,
		Services:   r.Services,
		Ecosystems: r.Ecosystems,
		Label:      r.Label,
		Custom:     r.Custom,
	}
}

// --- execution ---

// deploymentSpec is the subset of config.DeploymentProfile we author for a
// headless reset. Features carries the full ToToggleList state.
type deploymentSpec struct {
	Environment     string          `json:"environment"`
	Target          string          `json:"target"`
	ResetProfile    string          `json:"reset_profile"`
	SeedingStrategy string          `json:"seeding_strategy,omitempty"`
	Features        map[string]bool `json:"features"`
	Ecosystems      []string        `json:"ecosystems,omitempty"`
	ComposeProfiles []string        `json:"compose_profiles,omitempty"`
	Options         map[string]any  `json:"options,omitempty"`
}

// RunReset applies a full reset spec, streaming output via emit. When
// runCoreSmoke is true, runs the core smoke suite after a successful reset.
// The destructive flagship journey: it claims the exclusive slot (no concurrent
// mutations) and runs through opTracker, so progress has a durable log file and
// survives a webview reload (OpStatus recovery), same as rebuild/update.
func (s *Service) RunReset(ctx context.Context, profile string, features map[string]bool, services, ecosystems []string, seeding string, localModels *LocalModelsInput, agentSlugs []string, posture string, seedAllProviders bool, runCoreSmoke bool, emit func(string)) (string, error) {
	if profile == "" {
		profile = "local_ollama"
	}
	if features == nil {
		features = map[string]bool{}
	}
	release, err := s.excl.begin("a reset")
	if err != nil {
		return "", err
	}
	defer release()
	rec := s.ops.start("reset", "Setup: "+profile)
	log := func(l string) { rec(l); emit(l) } // durable + reload-safe, and live
	fail := func(status string, err error) (string, error) {
		s.ops.finish(false)
		return status, err
	}

	spec := deploymentSpec{
		Environment:     "local",
		Target:          "docker",
		ResetProfile:    profile,
		SeedingStrategy: seeding,
		Features:        features,
		Ecosystems:      ecosystems,
		ComposeProfiles: services,
	}
	// spec.Options is unmarshaled directly into lifecycle.ResetOptions by the
	// launch config path (hydrateOptsFromProfile), so a key here that matches a
	// ResetOptions field name populates it. AgentSlugs → opts.AgentSlugs →
	// SEED_AGENT_SLUGS: the global agent allow-list the seeder filters on. Empty =
	// no filter (every agent in the selected ecosystems seeds).
	opts := map[string]any{}
	if localModels != nil {
		if localModels.Text != "" {
			opts["LocalTextModel"] = localModels.Text
		}
		if localModels.Vision != "" {
			opts["LocalVisionModel"] = localModels.Vision
		}
		if localModels.Embed != "" {
			opts["LocalEmbedModel"] = localModels.Embed
		}
	}
	if len(agentSlugs) > 0 {
		opts["AgentSlugs"] = agentSlugs
	}
	// InstallPosture → opts.InstallPosture → LF_INSTALL_POSTURE. Declares who
	// the install is for: persists a marker and gates registration/creation
	// defaults + non-admin human-user (PII) seeding at the seed layer. Emitted
	// for any explicit choice so the marker is explicit; solo is behaviorally
	// the baseline (humans still seed).
	if p := strings.TrimSpace(strings.ToLower(posture)); p == "solo" || p == "team" || p == "community" || p == "autonomous" {
		opts["InstallPosture"] = p
	}
	// SeedAllProviders → opts.SeedAllProviders → SEED_ALL_PROVIDERS. The "Kick the
	// tires" blueprint seeds every provider block (incl. placeholders) so the full
	// provider surface is visible; placeholder rows are mirrored inert.
	if seedAllProviders {
		opts["SeedAllProviders"] = true
	}
	if len(opts) > 0 {
		spec.Options = opts
	}
	data, err := json.MarshalIndent(spec, "", "  ")
	if err != nil {
		return fail("", err)
	}
	home, _ := os.UserHomeDir()
	dir := filepath.Join(home, ".laborforge")
	if err := os.MkdirAll(dir, 0o755); err != nil {
		return fail("", err)
	}
	path := filepath.Join(dir, "reset-spec.json")
	if err := os.WriteFile(path, data, 0o644); err != nil {
		return fail("", err)
	}

	args := []string{"launch", "--config", path, "--yes"}
	// --allow-missing-keys downgrades a failed provider-key preflight to a
	// keyless deterministic seed. That's right for local/keyless setups, but for
	// a cloud profile it would silently suppress the exact "add keys" gate the
	// user needs to see — so only pass it when cloud keys aren't required.
	if s.allowMissingKeys(ctx, profile, localModels) {
		args = append(args, "--allow-missing-keys")
	}
	log(fmt.Sprintf("Applying reset (profile: %s, %d features, services: %s)…", profile, len(features), strings.Join(orNone(services), ",")))
	log("$ lf " + strings.Join(args, " "))
	status, err := s.streamLF(ctx, args, log)
	if err != nil || status != "done" {
		return fail(status, err)
	}
	if runCoreSmoke {
		log("")
		log("Post-reset verification: core smoke suite…")
		if _, smokeErr := s.runSmoke(ctx, "core", log); smokeErr != nil {
			// The reset itself SUCCEEDED — verification found issues. Return
			// the distinct status as the VALUE with a nil error: Wails maps a
			// non-nil error to a rejected promise, which used to swallow this
			// status and show the user a raw "Error: …" over a healthy install
			// (first-login audit, 2026-07-03). The op finishes ok — the reset
			// is done and usable; the log above carries the smoke detail.
			log("Smoke verification failed: " + smokeErr.Error())
			log("The reset itself completed — the platform is up; review the failures above.")
			s.ops.finish(true)
			return "smoke_failed", nil
		}
	}
	s.ops.finish(true)
	return status, nil
}

// allowMissingKeys decides whether the reset may proceed without provider API
// keys: yes for local-model runs and for profiles that never touch a cloud API;
// no for cloud profiles, so `lf launch`'s key preflight surfaces its gate. Fails
// open (true) when the schema can't be read — never block a reset on a broken
// schema fetch.
func (s *Service) allowMissingKeys(ctx context.Context, profile string, localModels *LocalModelsInput) bool {
	if localModels != nil {
		return true
	}
	sc, err := s.ResetSchema(ctx)
	if err != nil {
		return true
	}
	for _, p := range sc.Profiles {
		if p.ID == profile {
			return !p.SpendFlags.UsesCloudAPI
		}
	}
	return true
}

func orNone(s []string) []string {
	if len(s) == 0 {
		return []string{"(default)"}
	}
	return s
}

// lfBinary resolves the CLI binary. It prefers the binary co-located with the
// desktop executable — the bundled install, or the dev build at
// cli/desktop/build/bin/ resolving up to cli/ — so the GUI runs the CLI it was
// built alongside, not a stale binary from whichever checkout happens to host
// the running stack. Falls back to the stack's repo cli/ dir.
func (s *Service) lfBinary(ctx context.Context) string {
	names := []string{"laborforge.exe", "laborforge"}

	if exe, err := os.Executable(); err == nil {
		self, _ := filepath.Abs(exe)
		dir := filepath.Dir(exe)
		// same dir (bundled), and three/four levels up (dev: build/bin -> cli).
		bases := []string{
			dir,
			filepath.Join(dir, "..", "..", ".."),
			filepath.Join(dir, "..", "..", "..", ".."),
		}
		for _, base := range bases {
			for _, n := range names {
				p := filepath.Join(base, n)
				if !fileExists(p) {
					continue
				}
				// Windows is case-insensitive: "laborforge.exe" matches the
				// desktop's own "LaborForge.exe". Never shell ourselves — that
				// just trips the single-instance lock and returns no output.
				if ap, _ := filepath.Abs(p); self != "" && strings.EqualFold(ap, self) {
					continue
				}
				return p
			}
		}
	}

	if repo := s.repoRoot(ctx); repo != "" {
		for _, n := range names {
			if p := filepath.Join(repo, "cli", n); fileExists(p) {
				return p
			}
		}
	}
	return ""
}

// streamCommand runs name+args, emitting stdout+stderr line-by-line.
func streamCommand(ctx context.Context, name string, args []string, emit func(string)) (string, error) {
	cmd := executil.CommandContext(ctx, name, args...)
	lw := &lineWriter{emit: emit}
	cmd.Stdout = lw
	cmd.Stderr = lw
	err := cmd.Run()
	lw.flush()
	if err != nil {
		return "failed", err
	}
	return "done", nil
}

type lineWriter struct {
	emit func(string)
	buf  []byte
}

func (w *lineWriter) Write(p []byte) (int, error) {
	w.buf = append(w.buf, p...)
	for {
		i := bytes.IndexByte(w.buf, '\n')
		if i < 0 {
			break
		}
		w.emit(cleanLine(w.buf[:i]))
		w.buf = w.buf[i+1:]
	}
	return len(p), nil
}

func (w *lineWriter) flush() {
	if len(w.buf) > 0 {
		w.emit(cleanLine(w.buf))
		w.buf = nil
	}
}

// ansiRE matches ANSI escape sequences (CSI … final-byte, plus a bare trailing
// ESC). Subprocess output the Console streams — notably the platform's Python
// data_validator inside the container — is colorized; LF_GUI_CHILD only quiets
// lf's own banners, not grandchild processes. Stripping here keeps the reset /
// smoke / rebuild Output panes readable instead of littered with `^[[32m`.
var ansiRE = regexp.MustCompile("\x1b\\[[0-9;?]*[ -/]*[@-~]|\x1b")

// cleanLine trims a trailing CR and strips ANSI colour codes from one line.
func cleanLine(b []byte) string {
	return ansiRE.ReplaceAllString(strings.TrimRight(string(b), "\r"), "")
}
