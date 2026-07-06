package lifecycle

// Read-side mirror of modules/seeding/seed_contracts.py — enough of it to
// answer the question "is ecosystem X seeded by the active profile?" from
// Go, before the api container is even up. The CLI needs this so it can
// decide whether to bring up profile-gated MCP containers (e.g.
// `liminal-mcp` under `--profile gaming`) that only make sense when the
// ecosystem that owns the integration is seeded.
//
// We deliberately keep this lightweight: no `is_platform` resolution, no
// credential replication math, no extraction-config — just the parts of
// the profile needed to enumerate seeded ecosystem slugs, with `extends`
// merging that matches the Python implementation.
//
// Drift risk vs the Python version is bounded by `seed_contracts.yaml`
// being the single source of truth (this loader only reads it) and the
// TestActiveSeedEcosystemsResolvesPolygoneFromContract source-pin test
// flipping red if anyone renames `polygone` in the prod_launch profile.

import (
	"fmt"
	"os"
	"path/filepath"
	"strings"
	"sync"

	"gopkg.in/yaml.v3"
)

// strategyToProfile mirrors STRATEGY_PROFILE_MAP in
// modules/seeding/seed_contracts.py. The reset CLI's SeedingStrategy
// field uses the same vocabulary as the Python seeder so the two pick
// the same profile.
var strategyToProfile = map[string]string{
	"minimal":     "oss_minimal",
	"standard":    "local_launch_dev",
	"development": "local_launch_dev",
	"dev":         "local_launch_dev",
	"full":        "local_launch_dev",
	"production":  "prod_launch",
	"prod":        "prod_launch",
	// Cheap, no-LLM dev body (oss_minimal) + a federated link to prod. Agents
	// live in prod; dev federates to them instead of hosting the population.
	"dev-federated": "local_dev_federated",
	"dev_federated": "local_dev_federated",
	"federated":     "local_dev_federated",
	"triad-dev":     "local_triad_dev",
	"triad_dev":     "local_triad_dev",
	"triad":         "local_triad_dev",
}

// seedContractFile is the canonical on-disk location of the contract,
// relative to the repo root. Matches DEFAULT_CONTRACT_PATHS[0] in Python.
const seedContractFile = "imports/packages/platform/system/seed_contracts.yaml"

// seedContractRaw mirrors the on-disk shape of seed_contracts.yaml. We
// only care about `profiles[*].extends` and `profiles[*].ecosystems`
// here — every other field stays in the generic map and is ignored.
type seedContractRaw struct {
	Profiles map[string]map[string]any `yaml:"profiles"`
}

var (
	loadedSeedContract     *seedContractRaw
	loadedSeedContractPath string
	loadedSeedContractErr  error
	loadedSeedContractOnce sync.Once
)

// ResetSeedContractCache clears the parser cache. Test-only.
func ResetSeedContractCache() {
	loadedSeedContract = nil
	loadedSeedContractPath = ""
	loadedSeedContractErr = nil
	loadedSeedContractOnce = sync.Once{}
}

// loadSeedContract reads imports/packages/platform/system/seed_contracts.yaml
// once per process and caches the result. Returns (nil, nil) when the file
// can't be located (e.g. binary running outside a repo checkout) so callers
// can fall back to safe defaults instead of crashing.
func loadSeedContract() (*seedContractRaw, error) {
	loadedSeedContractOnce.Do(func() {
		root := findRepoRoot()
		if root == "" {
			return
		}
		path := filepath.Join(root, seedContractFile)
		data, err := os.ReadFile(path)
		if err != nil {
			loadedSeedContractErr = fmt.Errorf("read seed contract %s: %w", path, err)
			return
		}
		var raw seedContractRaw
		if err := yaml.Unmarshal(data, &raw); err != nil {
			loadedSeedContractErr = fmt.Errorf("parse seed contract %s: %w", path, err)
			return
		}
		loadedSeedContract = &raw
		loadedSeedContractPath = path
	})
	return loadedSeedContract, loadedSeedContractErr
}

// resolveSeedProfileRaw walks the `extends` chain (mirroring
// _resolve_profile_raw in Python) and returns a flattened map for the
// requested profile. The semantics are "parent first, child overrides"
// — list keys from the child REPLACE the parent's value rather than
// concatenating, matching the Python deep-merge behaviour.
func resolveSeedProfileRaw(raw *seedContractRaw, profile string) (map[string]any, error) {
	if raw == nil {
		return nil, fmt.Errorf("seed contract not loaded")
	}
	current, ok := raw.Profiles[profile]
	if !ok {
		available := make([]string, 0, len(raw.Profiles))
		for name := range raw.Profiles {
			available = append(available, name)
		}
		return nil, fmt.Errorf("unknown seed profile %q (have: %s)", profile, strings.Join(available, ", "))
	}

	// Copy so we don't mutate the cached struct on subsequent calls.
	merged := make(map[string]any, len(current))
	for k, v := range current {
		merged[k] = v
	}

	parentName, _ := merged["extends"].(string)
	if parentName != "" {
		parent, err := resolveSeedProfileRaw(raw, parentName)
		if err != nil {
			return nil, fmt.Errorf("resolve extends %q for %q: %w", parentName, profile, err)
		}
		delete(merged, "extends")
		// Child overrides parent at the top level. We only need
		// `ecosystems` for now; if more keys are read later, switch to a
		// recursive deep-merge that matches _deep_merge in Python.
		for k, v := range parent {
			if _, hasChild := merged[k]; hasChild {
				continue
			}
			merged[k] = v
		}
	}

	return merged, nil
}

// SeedProfileForStrategy maps a CLI SeedingStrategy ("minimal" / "standard"
// / "development" / "full") to the matching profile name in
// seed_contracts.yaml. Exported so reset.go and tests can share the
// mapping without duplicating the switch.
func SeedProfileForStrategy(strategy string) string {
	strategy = strings.ToLower(strings.TrimSpace(strategy))
	if mapped, ok := strategyToProfile[strategy]; ok {
		return mapped
	}
	// Default matches Python's resolve_active_seed_profile fallback.
	return "local_launch_dev"
}

// normalizeSlugList trims whitespace and drops empty entries from a slug list.
func normalizeSlugList(in []string) []string {
	out := make([]string, 0, len(in))
	for _, s := range in {
		s = strings.TrimSpace(s)
		if s != "" {
			out = append(out, s)
		}
	}
	return out
}

// ActiveSeedEcosystemSlugs returns the set of ecosystem slugs the active
// seed profile will seed. Resolution order matches the Python side:
//  1. `SEED_ECOSYSTEM_SLUGS` env var, if set, wins outright.
//  2. Otherwise, parse the contract YAML, resolve the profile (via
//     `SeedingStrategy`), walk its `extends` chain, and return the
//     resulting `ecosystems` list.
//
// Returns (nil, nil) when the contract is unreachable (binary outside
// repo). Callers should treat that as "unknown" — i.e. do not gate
// features that default to "on" on a polygone-shaped check.
func ActiveSeedEcosystemSlugs(opts *ResetOptions) ([]string, error) {
	// An explicit in-struct selection (set by the launcher / reset `ecosystems`
	// arg) beats everything. GetEnvVars emits it as SEED_ECOSYSTEM_SLUGS, but at
	// the point GetEnvVars calls this (the SKIP_LIMINAL_GAMING gate) the process
	// env isn't set yet — so read the struct field directly to keep that gate
	// consistent with the operator's selection.
	if opts != nil && len(opts.EcosystemSlugs) > 0 {
		return normalizeSlugList(opts.EcosystemSlugs), nil
	}
	// Explicit env-var override next (matches get_seed_ecosystem_filter in Python).
	if env := strings.TrimSpace(os.Getenv("SEED_ECOSYSTEM_SLUGS")); env != "" {
		return normalizeSlugList(strings.Split(env, ",")), nil
	}

	raw, err := loadSeedContract()
	if err != nil {
		return nil, err
	}
	if raw == nil {
		// Contract file not reachable from this binary's working dir.
		// Returning nil lets callers fall back to "default on" behaviour
		// (the historical pre-fix state).
		return nil, nil
	}

	// Resolve the active profile name. SEED_PROFILE wins, then strategy.
	profileName := strings.TrimSpace(os.Getenv("SEED_PROFILE"))
	if profileName == "" && opts != nil {
		profileName = SeedProfileForStrategy(opts.SeedingStrategy)
	}
	if profileName == "" {
		profileName = "local_launch_dev"
	}

	merged, err := resolveSeedProfileRaw(raw, profileName)
	if err != nil {
		return nil, err
	}

	ecosystemsAny, ok := merged["ecosystems"]
	if !ok {
		return nil, nil
	}
	list, ok := ecosystemsAny.([]any)
	if !ok {
		return nil, nil
	}
	slugs := make([]string, 0, len(list))
	for _, item := range list {
		if s, ok := item.(string); ok {
			s = strings.TrimSpace(s)
			if s != "" {
				slugs = append(slugs, s)
			}
		}
	}
	return slugs, nil
}

// IsEcosystemSeeded reports whether the given ecosystem slug appears in
// the active seed profile's ecosystem list. Returns the deterministic
// answer when the contract is reachable; falls back to `fallback` when
// the contract can't be read (binary outside repo, broken YAML).
//
// Callers should pass `true` as the fallback for features that were
// historically always-on (so the new gating is purely additive: opted
// in when we can prove the ecosystem is excluded, otherwise unchanged).
func IsEcosystemSeeded(opts *ResetOptions, slug string, fallback bool) bool {
	slugs, err := ActiveSeedEcosystemSlugs(opts)
	if err != nil || slugs == nil {
		return fallback
	}
	for _, s := range slugs {
		if s == slug {
			return true
		}
	}
	return false
}
