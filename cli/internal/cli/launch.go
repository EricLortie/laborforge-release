package cli

import (
	"encoding/json"
	"fmt"
	"strings"

	tea "github.com/charmbracelet/bubbletea"
	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/tools"
	"github.com/laborforge/cli/internal/tools/lifecycle"
	"github.com/laborforge/cli/internal/tui"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// newLaunchCommand registers `lf launch` (alias `lf deploy`): the multi-screen
// installer that picks an environment, configures features + services, selects
// ecosystems to seed, and runs the deploy. Existing commands are untouched.
func (c *CLI) newLaunchCommand() *cobra.Command {
	var o headlessOpts
	cmd := &cobra.Command{
		Use:     "launch",
		Aliases: []string{"deploy"},
		Short:   "Guided multi-environment deploy (env → features → ecosystems)",
		Long: `Launch the interactive installer: choose an environment (local Docker or
GCP production), configure features and optional services, pick which ecosystems
to seed, then deploy.

Headless: pass --config <file> or --profile <id> to apply a hand-authored or
saved deployment spec with no TUI — the path a coding agent uses to stand the
stack up. A key preflight verifies the declared capabilities/providers have
credentials (from the environment or the gitignored config/api_keys.yaml)
before anything is brought up. Without --yes it is a dry run.`,
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			if o.configPath != "" || o.profileID != "" {
				return c.runHeadlessLaunch(o)
			}
			return c.runLauncher()
		},
	}
	f := cmd.Flags()
	f.StringVar(&o.configPath, "config", "", "Headless: path to a JSON deployment spec to apply (no TUI)")
	f.StringVar(&o.profileID, "profile", "", "Headless: id of a saved launch profile to apply (no TUI)")
	f.BoolVarP(&o.assumeYes, "yes", "y", false, "Headless: apply without confirmation (otherwise dry run)")
	f.BoolVar(&o.allowMissing, "allow-missing-keys", false, "Headless: proceed despite a failed key preflight (keyless deterministic seed)")
	f.StringSliceVar(&o.capabilities, "capabilities", nil, "Headless: override required capabilities (e.g. text,embedding,search)")
	f.StringSliceVar(&o.providers, "providers", nil, "Headless: override required providers by name")
	return cmd
}

// launcher orchestration steps. The GCP config step is skipped for local.
const (
	stepEnv = iota
	stepGCP
	stepFeatures
	stepServices
	stepEcosystems
	stepConfirm
	stepDone
)

// runLauncher drives the screen sequence. Selections accumulate in locals, so
// stepping back then forward preserves prior choices.
func (c *CLI) runLauncher() error {
	target := tui.TargetLocal
	var opts *lifecycle.ResetOptions
	composeProfiles := defaultServiceProfiles()
	var ecosystems []string
	ecosystemsVisited := false
	var gcpProject, gcpZone, gcpInstance string

	// Saved launcher profiles surface as one-click replay options on the env
	// screen (Phase 5). Best-effort: an unreadable store just yields none.
	savedList, savedByID := loadSavedLaunchProfiles()

	step := stepEnv
	for step != stepDone {
		switch step {
		case stepEnv:
			m := tui.NewEnvSelectModel(target, savedList)
			fm, err := runScreen(m)
			if err != nil {
				return err
			}
			m = fm.(*tui.EnvSelectModel)
			if m.Outcome().Cancelled() {
				return cancelLaunch()
			}
			// Replaying a saved profile? Hydrate every selection and jump to
			// the confirmation screen (one-click replay; still editable via Esc).
			if pid := m.SelectedProfileID(); pid != "" {
				if p := savedByID[pid]; p != nil {
					target = launchTargetFromEnv(p.Environment)
					opts = hydrateOptsFromProfile(p)
					composeProfiles = p.ComposeProfiles
					ecosystems = p.Ecosystems
					ecosystemsVisited = true
					gcpProject, gcpZone, gcpInstance = p.GCPProject, p.GCPZone, p.GCPInstance
					step = stepConfirm
					continue
				}
			}
			target = m.Target()
			if target == tui.TargetGCP {
				step = stepGCP
			} else {
				step = stepFeatures
			}

		case stepGCP:
			m := tui.NewGCPConfigModel(gcpProject, gcpZone, gcpInstance)
			fm, err := runScreen(m)
			if err != nil {
				return err
			}
			m = fm.(*tui.GCPConfigModel)
			oc := m.Outcome()
			if oc.Cancelled() {
				return cancelLaunch()
			}
			if oc.Back() {
				step = stepEnv
				continue
			}
			gcpProject, gcpZone, gcpInstance = m.Project(), m.Zone(), m.Instance()
			step = stepFeatures

		case stepFeatures:
			m := tui.NewResetMenuModel()
			fm, err := runScreen(m)
			if err != nil {
				return err
			}
			m = fm.(*tui.ResetMenuModel)
			// ResetMenuModel conflates back/cancel; in the wizard, treat either as
			// "step back" (the env/gcp screen's q/esc is the way out).
			if m.IsCancelled() || !m.IsConfirmed() {
				step = previousBeforeFeatures(target)
				continue
			}
			opts = m.GetOptions()
			step = stepServices

		case stepServices:
			m := tui.NewCheckboxScreen(
				"DEPLOYABLE SERVICES",
				"Optional services to bring up. Space toggles; leave as-is for defaults.",
				serviceCheckItems(composeProfiles),
				false,
			)
			fm, err := runScreen(m)
			if err != nil {
				return err
			}
			m = fm.(*tui.CheckboxScreenModel)
			oc := m.Outcome()
			if oc.Cancelled() {
				return cancelLaunch()
			}
			if oc.Back() {
				step = stepFeatures
				continue
			}
			composeProfiles = m.CheckedKeys()
			step = stepEcosystems

		case stepEcosystems:
			items := c.ecosystemCheckItems(opts, ecosystems, ecosystemsVisited)
			ecosystemsVisited = true
			m := tui.NewCheckboxScreen(
				"SELECT ECOSYSTEMS TO SEED",
				"Only these ecosystems are seeded. admin is the platform control plane and is always included.",
				items,
				true, // require at least one
			)
			fm, err := runScreen(m)
			if err != nil {
				return err
			}
			m = fm.(*tui.CheckboxScreenModel)
			oc := m.Outcome()
			if oc.Cancelled() {
				return cancelLaunch()
			}
			if oc.Back() {
				step = stepServices
				continue
			}
			ecosystems = m.CheckedKeys()
			step = stepConfirm

		case stepConfirm:
			summary := tui.LaunchSummary{
				TargetLabel: targetLabel(target),
				Profile:     string(opts.Profile),
				Strategy:    opts.SeedingStrategy,
				Services:    composeProfiles,
				Ecosystems:  ecosystems,
				Destructive: target == tui.TargetLocal,
				GCPProject:  gcpProject,
			}
			m := tui.NewLaunchConfirmModel(summary)
			fm, err := runScreen(m)
			if err != nil {
				return err
			}
			m = fm.(*tui.LaunchConfirmModel)
			oc := m.Outcome()
			if oc.Cancelled() {
				return cancelLaunch()
			}
			if oc.Back() {
				step = stepEcosystems
				continue
			}
			// Verify the instance can do what it's being asked to do before we
			// bring anything up (local only — GCP resolves keys on the VM). On a
			// miss this offers to enter keys (stored in the gitignored
			// api_keys.yaml) and returns the derived capabilities to persist.
			var caps []string
			if target == tui.TargetLocal {
				caps = c.preflightAndMaybePromptKeys(composeProfiles)
			}
			// Persist the assembled config for one-click replay (best-effort),
			// then deploy.
			saveLaunchProfile(target, opts, composeProfiles, ecosystems, caps, gcpProject, gcpZone, gcpInstance)
			return c.executeLaunch(true, target, opts, composeProfiles, ecosystems, gcpProject, gcpZone, gcpInstance)
		}
	}
	return nil
}

// previousBeforeFeatures is the step to return to when backing out of features.
func previousBeforeFeatures(target tui.LaunchTarget) int {
	if target == tui.TargetGCP {
		return stepGCP
	}
	return stepEnv
}

// runScreen runs a single launcher screen as its own alt-screen program and
// returns the final model for outcome inspection.
func runScreen(m tea.Model) (tea.Model, error) {
	p := tea.NewProgram(m, tea.WithAltScreen())
	return p.Run()
}

func cancelLaunch() error {
	fmt.Println(ui.ErrorMessage("Launch cancelled."))
	return nil
}

func targetLabel(t tui.LaunchTarget) string {
	if t == tui.TargetGCP {
		return "GCP (production)"
	}
	return "Local Docker"
}

// defaultServiceProfiles returns the compose profiles checked by default in the
// services screen (DeployableServices entries marked DefaultOn).
func defaultServiceProfiles() []string {
	var out []string
	for _, s := range lifecycle.DeployableServices() {
		if s.DefaultOn {
			out = append(out, s.ComposeProfile)
		}
	}
	return out
}

// serviceCheckItems builds the services checkbox list, checking the entries in
// `selected` (the running selection, seeded with defaults on first entry).
func serviceCheckItems(selected []string) []tui.CheckItem {
	sel := make(map[string]bool, len(selected))
	for _, s := range selected {
		sel[s] = true
	}
	var items []tui.CheckItem
	for _, s := range lifecycle.DeployableServices() {
		items = append(items, tui.CheckItem{
			Key:     s.ComposeProfile,
			Label:   s.Name,
			Desc:    s.Description,
			Checked: sel[s.ComposeProfile],
		})
	}
	return items
}

// ecosystemCheckItems builds the ecosystem checkbox list. On first visit
// (visited=false) it default-checks the active seed profile's ecosystems (or
// all discovered when the contract is unreachable); on re-entry it reflects the
// running `selected` set. admin is always checked and non-toggleable.
func (c *CLI) ecosystemCheckItems(opts *lifecycle.ResetOptions, selected []string, visited bool) []tui.CheckItem {
	discovered, _ := lifecycle.DiscoverEcosystems()

	defaults := map[string]bool{}
	if visited {
		for _, s := range selected {
			defaults[s] = true
		}
	} else {
		active, _ := lifecycle.ActiveSeedEcosystemSlugs(opts)
		if len(active) == 0 {
			// Contract unreachable / empty → default-check everything discovered.
			for _, e := range discovered {
				defaults[e.Slug] = true
			}
		} else {
			for _, s := range active {
				defaults[s] = true
			}
		}
	}

	// Fall back to the active profile's slugs as the item list when discovery
	// is unavailable (binary outside a checkout).
	if len(discovered) == 0 {
		active, _ := lifecycle.ActiveSeedEcosystemSlugs(opts)
		seen := map[string]bool{}
		for _, s := range append([]string{"admin"}, active...) {
			if seen[s] {
				continue
			}
			seen[s] = true
			discovered = append(discovered, lifecycle.EcosystemInfo{Slug: s, Name: s})
		}
	}

	items := make([]tui.CheckItem, 0, len(discovered))
	for _, e := range discovered {
		if e.Slug == "admin" {
			items = append(items, tui.CheckItem{
				Key: e.Slug, Label: e.Name, Desc: e.Description, Checked: true, Disabled: true,
			})
			continue
		}
		items = append(items, tui.CheckItem{
			Key: e.Slug, Label: e.Name, Desc: e.Description, Checked: defaults[e.Slug],
		})
	}
	return items
}

// executeLaunch runs the assembled deployment for the chosen target. When
// interactive is false (headless apply) it does not pause for menu input.
func (c *CLI) executeLaunch(
	interactive bool,
	target tui.LaunchTarget,
	opts *lifecycle.ResetOptions,
	composeProfiles, ecosystems []string,
	gcpProject, gcpZone, gcpInstance string,
) error {
	switch target {
	case tui.TargetLocal:
		// Local path: fold the launcher selections into the reset options and
		// run the existing reset flow (which threads ecosystems + compose_profiles
		// through the reset tool — see Phase 2).
		opts.EcosystemSlugs = ecosystems
		opts.ComposeProfiles = composeProfiles
		if c.executeResetWithOptions(opts) {
			fmt.Println(ui.SuccessMessage("Local deploy complete — the reset summary is above (and in logs/reset_results/)."))
		} else {
			fmt.Println(ui.WarningMessage("Local deploy finished with errors — review the output above."))
		}
		// Hold the result on screen; otherwise runMenuMode re-enters the
		// alt-screen and the operator never sees how the reset ended.
		if interactive {
			c.pauseForMenu()
		}
		return nil

	case tui.TargetGCP:
		fmt.Printf("\nDeploying to GCP project %s (zone %s, instance %s)...\n", gcpProject, gcpZone, gcpInstance)
		args := map[string]any{
			"project_id":     gcpProject,
			"zone":           gcpZone,
			"instance_name":  gcpInstance,
			"run_update":     true,
			"run_migrations": true,
			"run_seed":       true,
		}
		if len(ecosystems) > 0 {
			args["seed_ecosystem_slugs"] = strings.Join(ecosystems, ",")
		}
		if len(composeProfiles) > 0 {
			args["compose_profiles"] = strings.Join(composeProfiles, ",")
		}
		if opts.SeedingStrategy != "" {
			args["seeding_strategy"] = opts.SeedingStrategy
		}
		result, err := tools.Global().Execute("gcp_vm_deploy", args)
		if err != nil {
			fmt.Println(ui.ErrorMessage(fmt.Sprintf("GCP deploy error: %v", err)))
			return nil
		}
		if result != nil && result.Message != "" {
			fmt.Println(result.Message)
		}
		if result != nil && !result.Success {
			fmt.Println(ui.ErrorMessage(result.Error))
		}
		if interactive {
			c.pauseForMenu()
		}
		return nil
	}
	return nil
}

// loadSavedLaunchProfiles loads launcher-saved deployment profiles for the env
// screen's replay options. Returns the display list and an id→profile lookup.
// Best-effort: an unreadable store yields (nil, nil).
func loadSavedLaunchProfiles() ([]tui.SavedLaunchProfile, map[string]*config.DeploymentProfile) {
	sm, err := config.NewStateManager()
	if err != nil {
		return nil, nil
	}
	profs, err := sm.ListProfiles()
	if err != nil {
		return nil, nil
	}
	var list []tui.SavedLaunchProfile
	byID := make(map[string]*config.DeploymentProfile)
	for _, p := range profs {
		if p.Environment == "" {
			continue // only profiles saved by the launcher carry Environment
		}
		list = append(list, tui.SavedLaunchProfile{
			ID:          p.ID,
			Label:       p.Name,
			Description: fmt.Sprintf("replay: %s · %d ecosystem(s)", p.ResetProfile, len(p.Ecosystems)),
			Target:      launchTargetFromEnv(p.Environment),
		})
		byID[p.ID] = p
	}
	return list, byID
}

func launchTargetFromEnv(env string) tui.LaunchTarget {
	if env == string(tui.TargetGCP) {
		return tui.TargetGCP
	}
	return tui.TargetLocal
}

func targetToConfigTarget(t tui.LaunchTarget) string {
	if t == tui.TargetGCP {
		return "gcp"
	}
	return "docker"
}

// hydrateOptsFromProfile reconstructs ResetOptions from a saved profile: start
// from the named base profile, apply the saved toggle deltas, then restore the
// strategy + ecosystem/service selections. The full toggle map makes this
// faithful even if the base resolves to defaults.
func hydrateOptsFromProfile(p *config.DeploymentProfile) *lifecycle.ResetOptions {
	base, _ := lifecycle.ParseProfile(p.ResetProfile)
	opts := lifecycle.GetProfileOptions(base)
	for k, v := range p.Features {
		opts.ApplyToggle(k, v)
	}
	if p.SeedingStrategy != "" {
		opts.SeedingStrategy = p.SeedingStrategy
	}
	opts.EcosystemSlugs = p.Ecosystems
	opts.ComposeProfiles = p.ComposeProfiles
	resolvedProfile := opts.Profile
	if len(p.Options) > 0 {
		if b, err := json.Marshal(p.Options); err == nil {
			_ = json.Unmarshal(b, opts)
		}
	}
	opts.Profile = resolvedProfile
	return opts
}

// featureMap captures the full reset toggle state for persistence.
func featureMap(opts *lifecycle.ResetOptions) map[string]bool {
	m := make(map[string]bool)
	for _, t := range opts.ToToggleList() {
		m[t.Key] = t.Enabled
	}
	return m
}

// saveLaunchProfile persists the assembled launcher config under a stable id
// (one per target / GCP project) so the next `lf launch` offers it for replay.
// Best-effort: a persistence failure is surfaced but never blocks the deploy.
func saveLaunchProfile(
	target tui.LaunchTarget,
	opts *lifecycle.ResetOptions,
	composeProfiles, ecosystems, capabilities []string,
	gcpProject, gcpZone, gcpInstance string,
) {
	sm, err := config.NewStateManager()
	if err != nil {
		return
	}
	id, name := "launch-local", "Local — "+string(opts.Profile)
	if target == tui.TargetGCP {
		id, name = "launch-gcp:"+gcpProject, "GCP — "+gcpProject
	}
	prof := &config.DeploymentProfile{
		ID:              id,
		Name:            name,
		Target:          targetToConfigTarget(target),
		Environment:     string(target),
		ResetProfile:    string(opts.Profile),
		SeedingStrategy: opts.SeedingStrategy,
		Features:        featureMap(opts),
		Ecosystems:      ecosystems,
		ComposeProfiles: composeProfiles,
		Capabilities:    capabilities,
		GCPProject:      gcpProject,
		GCPZone:         gcpZone,
		GCPInstance:     gcpInstance,
	}
	if err := sm.UpsertProfile(prof, true); err != nil {
		fmt.Println(ui.WarningMessage(fmt.Sprintf("Could not save deployment profile: %v", err)))
		return
	}
	fmt.Printf("Saved deployment profile %q — replay it next time via `lf launch`.\n", name)
}
