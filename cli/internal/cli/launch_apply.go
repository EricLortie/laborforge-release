package cli

import (
	"bufio"
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/installspec"
	apikeys "github.com/laborforge/cli/internal/tools/config"
	"github.com/laborforge/cli/internal/tui"
	"github.com/laborforge/cli/internal/ui"
)

// headlessOpts carries the flags for a non-interactive `lf launch`.
type headlessOpts struct {
	configPath   string
	profileID    string
	assumeYes    bool
	allowMissing bool
	capabilities []string
	providers    []string
}

// runHeadlessLaunch applies a saved or hand-authored deployment spec with no
// TUI — the path a coding agent uses to stand the stack up. Without --yes it is
// a dry run (prints the plan + key preflight and stops); with --yes it applies.
func (c *CLI) runHeadlessLaunch(o headlessOpts) error {
	prof, err := o.loadSpec()
	if err != nil {
		return err
	}

	target := launchTargetFromEnv(prof.Environment)
	opts := hydrateOptsFromProfile(prof)
	composeProfiles := prof.ComposeProfiles
	ecosystems := prof.Ecosystems

	fmt.Println(ui.SectionHeader("Headless launch"))
	fmt.Printf("  Target:     %s\n", targetLabel(target))
	fmt.Printf("  Profile:    %s\n", string(opts.Profile))
	fmt.Printf("  Ecosystems: %s\n", strings.Join(orPlaceholder(ecosystems, "(active profile default)"), ", "))
	if len(composeProfiles) > 0 {
		fmt.Printf("  Services:   %s\n", strings.Join(composeProfiles, ", "))
	}

	// Key preflight is meaningful only for a local apply; a GCP deploy resolves
	// credentials on the VM, not from this host's env/api_keys.yaml.
	if target == tui.TargetLocal {
		req, err := requirementsFromSpec(prof, o.capabilities, o.providers)
		if err != nil {
			return fmt.Errorf("provider strategy: %w", err)
		}
		res := installspec.NewKeyResolver().Preflight(req)
		fmt.Println(res.Format())
		if !res.OK() && !o.allowMissing {
			return fmt.Errorf("key preflight failed: %d unmet requirement(s) — add keys (lf config set / env vars) or pass --allow-missing-keys for a keyless deterministic seed", len(res.Missing))
		}
		if !res.OK() {
			fmt.Println(ui.WarningMessage("Proceeding with missing keys (--allow-missing-keys): the stack seeds deterministically; capabilities backfill once keys are added."))
		}
	}

	if !o.assumeYes {
		fmt.Println(ui.WarningMessage("Dry run — re-run with --yes to apply. (A local apply is destructive: it resets the stack.)"))
		return nil
	}

	return c.executeLaunch(false, target, opts, composeProfiles, ecosystems, prof.GCPProject, prof.GCPZone, prof.GCPInstance)
}

// loadSpec resolves the deployment spec from --config (a JSON file) or
// --profile (a saved launch profile id).
func (o headlessOpts) loadSpec() (*config.DeploymentProfile, error) {
	switch {
	case o.configPath != "":
		return loadLaunchConfigFile(o.configPath)
	case o.profileID != "":
		return loadSavedProfileByID(o.profileID)
	default:
		return nil, fmt.Errorf("headless launch requires --config <file> or --profile <id>")
	}
}

// loadLaunchConfigFile reads a JSON DeploymentProfile spec from disk. JSON
// matches the persisted profiles.json shape, so an agent can author one
// directly (and a saved profile can be exported and edited).
func loadLaunchConfigFile(path string) (*config.DeploymentProfile, error) {
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, fmt.Errorf("read spec %q: %w", path, err)
	}
	var p config.DeploymentProfile
	if err := json.Unmarshal(data, &p); err != nil {
		return nil, fmt.Errorf("parse spec %q (expected a JSON deployment profile): %w", path, err)
	}
	return &p, nil
}

// loadSavedProfileByID finds a previously-saved launch profile by id.
func loadSavedProfileByID(id string) (*config.DeploymentProfile, error) {
	sm, err := config.NewStateManager()
	if err != nil {
		return nil, err
	}
	profs, err := sm.ListProfiles()
	if err != nil {
		return nil, err
	}
	for _, p := range profs {
		if p.ID == id {
			return p, nil
		}
	}
	return nil, fmt.Errorf("saved profile %q not found — run `lf launch` once to create one", id)
}

// requirementsFromSpec resolves the install's key requirements: explicit
// declarations on the spec (or flag overrides) win; otherwise a baseline is
// derived from the selected service profiles.
func requirementsFromSpec(p *config.DeploymentProfile, capsOverride, provsOverride []string) (installspec.Requirements, error) {
	req := installspec.Requirements{
		Capabilities: p.Capabilities,
		Providers:    p.RequiredProviders,
	}
	if len(capsOverride) > 0 {
		req.Capabilities = capsOverride
	}
	if len(provsOverride) > 0 {
		req.Providers = provsOverride
	}
	if req.Empty() {
		req = installspec.DeriveRequirements(p.ComposeProfiles)
	}
	// Provider strategy shapes what the preflight checks: local-only drops the
	// capabilities a local engine serves; single constrains every capability to
	// one provider (the first declared provider).
	single := ""
	if len(req.Providers) > 0 {
		single = req.Providers[0]
	}
	return req.ForStrategy(p.ProviderStrategy, single)
}

// preflightAndMaybePromptKeys runs the key preflight for an interactive local
// launch. On a miss it offers to enter the missing keys (stored in the
// gitignored config/api_keys.yaml), then proceeds — a keyless seed is allowed
// (deterministic floor; capabilities backfill later). Returns the derived
// capability list so it can be persisted on the saved profile for replay.
func (c *CLI) preflightAndMaybePromptKeys(composeProfiles []string) []string {
	req := installspec.DeriveRequirements(composeProfiles)
	res := installspec.NewKeyResolver().Preflight(req)
	if res.OK() {
		fmt.Println(ui.SuccessMessage("Key preflight passed (" + strings.Join(req.Capabilities, ", ") + ")."))
		return req.Capabilities
	}

	fmt.Println(ui.WarningMessage(res.Format()))
	reader := bufio.NewReader(os.Stdin)
	for _, m := range res.Missing {
		if m.Kind != "capability" || len(m.Acceptable) == 0 {
			continue
		}
		prov := m.Acceptable[0]
		fmt.Printf("Enter %s API key to enable %q (leave blank to skip): ", prov, m.Name)
		line, _ := reader.ReadString('\n')
		key := strings.TrimSpace(line)
		if key == "" {
			continue
		}
		if err := storeGlobalKey(prov, key); err != nil {
			fmt.Println(ui.ErrorMessage("Could not store key: " + err.Error()))
			continue
		}
		fmt.Println(ui.SuccessMessage(fmt.Sprintf("Stored %s key in config/api_keys.yaml (gitignored).", prov)))
	}

	if res2 := installspec.NewKeyResolver().Preflight(req); !res2.OK() {
		fmt.Println(ui.WarningMessage("Proceeding without: " + missingNames(res2) +
			" — the stack will seed deterministically; add keys later with `lf config set` and reseed."))
	}
	return req.Capabilities
}

// storeGlobalKey writes a provider key into the gitignored config/api_keys.yaml,
// creating the file if a fresh checkout has none yet. Keys live only here (and
// in env) — never in a persisted deployment spec.
func storeGlobalKey(provider, key string) error {
	path, err := apikeys.FindConfigPath()
	var cfg *apikeys.APIKeysConfig
	if err != nil {
		// Fresh checkout: no api_keys.yaml yet — create one at the default path.
		path = filepath.Join("config", "api_keys.yaml")
		if mkErr := os.MkdirAll(filepath.Dir(path), 0o755); mkErr != nil {
			return mkErr
		}
		cfg = &apikeys.APIKeysConfig{Providers: map[string]apikeys.ProviderConfig{}}
	} else {
		cfg, err = apikeys.LoadAPIKeysConfig(path)
		if err != nil {
			return err
		}
	}
	if err := apikeys.SetGlobalAPIKey(cfg, provider, key); err != nil {
		return err
	}
	return apikeys.SaveAPIKeysConfig(cfg, path)
}

func missingNames(res installspec.PreflightResult) string {
	names := make([]string, 0, len(res.Missing))
	for _, m := range res.Missing {
		names = append(names, m.Name)
	}
	return strings.Join(names, ", ")
}

func orPlaceholder(s []string, placeholder string) []string {
	if len(s) == 0 {
		return []string{placeholder}
	}
	return s
}
