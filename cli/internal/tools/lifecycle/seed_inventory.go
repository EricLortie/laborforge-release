package lifecycle

import (
	"encoding/json"
	"os"
	"path/filepath"
	"sort"
	"strings"
	"sync"

	"gopkg.in/yaml.v3"
)

// SeedInventory is the resolved seed scope for a reset/launch configuration.
type SeedInventory struct {
	SeedProfile  string                `json:"seed_profile"`
	FilterActive bool                  `json:"filter_active"`
	FilterSource string                `json:"filter_source,omitempty"` // profile | operator
	Ecosystems   []SeedEcosystemScope  `json:"ecosystems"`
	Summary      SeedInventorySummary  `json:"summary"`
	Reachable    bool                  `json:"reachable"`
}

// SeedEcosystemScope is one ecosystem package and its agent roster for seeding.
type SeedEcosystemScope struct {
	Slug       string           `json:"slug"`
	Name       string           `json:"name"`
	IsPlatform bool             `json:"is_platform"` // admin/brand/social — platform infra, not demo content
	Included   bool             `json:"included"`
	Agents     []SeedAgentScope `json:"agents"`
	Instincts  []SeedAgentScope `json:"instincts"`
}

// SeedAgentScope is one agent slug and whether it will be seeded, plus the
// human-facing detail read from its package manifest (name/description/tags/model)
// so the Console roster picker can render more than a bare slug. Detail fields are
// omitempty: absent when the checkout is unreachable or the manifest is thin, so
// the row degrades cleanly to slug-only.
type SeedAgentScope struct {
	Slug        string   `json:"slug"`
	Included    bool     `json:"included"`
	Name        string   `json:"name,omitempty"`
	Description string   `json:"description,omitempty"`
	Tags        []string `json:"tags,omitempty"`
	Model       string   `json:"model,omitempty"`
}

// SeedInventorySummary rolls up included/excluded counts for the impact panel.
type SeedInventorySummary struct {
	EcosystemsIncluded  int `json:"ecosystems_included"`
	EcosystemsExcluded  int `json:"ecosystems_excluded"`
	AgentsIncluded      int `json:"agents_included"`
	AgentsExcluded      int `json:"agents_excluded"`
	InstinctsIncluded   int `json:"instincts_included"`
	InstinctsExcluded   int `json:"instincts_excluded"`
}

// ComputeSeedInventory derives the seed roster from import manifests + the active
// seed contract. Returns reachable=false when the repo checkout is absent.
func ComputeSeedInventory(opts *ResetOptions) SeedInventory {
	inv := SeedInventory{
		SeedProfile: ActiveSeedProfileName(opts),
		Reachable:   findRepoRoot() != "",
	}

	seededEcoSlugs, err := ActiveSeedEcosystemSlugs(opts)
	if err != nil || seededEcoSlugs == nil {
		return inv
	}
	seededEco := slugSet(seededEcoSlugs)

	allowSlugs, filterActive, filterSource := activeSeedAgentAllowSlugs(opts)
	allow := slugSet(allowSlugs)
	inv.FilterActive = filterActive
	inv.FilterSource = filterSource

	discovered, _ := DiscoverEcosystems()
	nameBySlug := map[string]string{}
	for _, eco := range discovered {
		nameBySlug[eco.Slug] = eco.Name
	}

	// Union of discovered ecosystems + any explicitly seeded slug missing on disk.
	ecoSlugs := make([]string, 0, len(discovered)+len(seededEcoSlugs))
	seenEco := map[string]struct{}{}
	for _, eco := range discovered {
		if _, ok := seenEco[eco.Slug]; ok {
			continue
		}
		seenEco[eco.Slug] = struct{}{}
		ecoSlugs = append(ecoSlugs, eco.Slug)
	}
	for _, slug := range seededEcoSlugs {
		if _, ok := seenEco[slug]; ok {
			continue
		}
		seenEco[slug] = struct{}{}
		ecoSlugs = append(ecoSlugs, slug)
	}
	sort.Strings(ecoSlugs)

	for _, slug := range ecoSlugs {
		includedEco := seededEco[slug]
		name := nameBySlug[slug]
		if name == "" {
			name = slug
		}

		packages, isPlatform, _ := loadEcosystemAgentPackages(slug)
		scope := SeedEcosystemScope{
			Slug:       slug,
			Name:       name,
			IsPlatform: isPlatform,
			Included:   includedEco,
		}
		if !includedEco {
			inv.Ecosystems = append(inv.Ecosystems, scope)
			inv.Summary.EcosystemsExcluded++
			continue
		}
		inv.Summary.EcosystemsIncluded++

		for _, agentSlug := range packages {
			item := SeedAgentScope{Slug: agentSlug}
			if !includedEco {
				item.Included = false
			} else if !filterActive {
				item.Included = true
			} else {
				item.Included = allow[agentSlug]
			}
			detail := agentPackageDetail(agentSlug)
			item.Name = detail.Name
			item.Description = detail.Description
			item.Tags = detail.Tags
			item.Model = detail.Model
			if AgentSeedKind(agentSlug) == "instinct" {
				scope.Instincts = append(scope.Instincts, item)
				if item.Included {
					inv.Summary.InstinctsIncluded++
				} else {
					inv.Summary.InstinctsExcluded++
				}
			} else {
				scope.Agents = append(scope.Agents, item)
				if item.Included {
					inv.Summary.AgentsIncluded++
				} else {
					inv.Summary.AgentsExcluded++
				}
			}
		}
		inv.Ecosystems = append(inv.Ecosystems, scope)
	}

	return inv
}

func slugSet(slugs []string) map[string]bool {
	out := make(map[string]bool, len(slugs))
	for _, s := range slugs {
		s = strings.TrimSpace(s)
		if s != "" {
			out[s] = true
		}
	}
	return out
}

// loadEcosystemAgentPackages reads an ecosystem package's ecosystem.yaml and
// returns its agent-package slugs and whether it is a PLATFORM ecosystem
// (access_policy.is_platform — admin/brand/social), so the Console can badge
// platform infra distinctly from opt-in demo ecosystems.
func loadEcosystemAgentPackages(ecosystemSlug string) ([]string, bool, error) {
	root := findRepoRoot()
	if root == "" {
		return nil, false, nil
	}
	path := filepath.Join(root, filepath.FromSlash(ecosystemsRel), ecosystemSlug, "ecosystem.yaml")
	data, err := os.ReadFile(path)
	if err != nil {
		return nil, false, err
	}
	var doc struct {
		AgentPackages []string `yaml:"agent_packages"`
		AccessPolicy  struct {
			IsPlatform bool `yaml:"is_platform"`
		} `yaml:"access_policy"`
	}
	if err := yaml.Unmarshal(data, &doc); err != nil {
		return nil, false, err
	}
	out := make([]string, 0, len(doc.AgentPackages))
	for _, s := range doc.AgentPackages {
		s = strings.TrimSpace(s)
		if s != "" {
			out = append(out, s)
		}
	}
	return out, doc.AccessPolicy.IsPlatform, nil
}

// agentPackagesRel is the on-disk location of compiled agent packages, each a
// <slug>/manifest.json with the human-facing detail the roster picker surfaces.
const agentPackagesRel = "imports/packages/agents"

// agentDetail is the subset of an agent package manifest the Console roster
// picker renders (title, one-line description, tags, pinned model).
type agentDetail struct {
	Name        string
	Description string
	Tags        []string
	Model       string
}

// agentDetailCache memoizes manifest reads for the process lifetime — manifests
// are static on disk during a Console session and SeedInventory is recomputed on
// every preview refresh, so a per-slug cache avoids re-reading/parsing each pass.
var (
	agentDetailMu    sync.RWMutex
	agentDetailCache = map[string]agentDetail{}
)

// agentPackageDetail returns the memoized detail for an agent package slug,
// reading imports/packages/agents/<slug>/manifest.json on first use. A missing or
// unparseable manifest (or an unreachable checkout) yields the zero value, so the
// caller simply renders a slug-only row.
func agentPackageDetail(slug string) agentDetail {
	slug = strings.TrimSpace(slug)
	if slug == "" {
		return agentDetail{}
	}
	agentDetailMu.RLock()
	cached, ok := agentDetailCache[slug]
	agentDetailMu.RUnlock()
	if ok {
		return cached
	}
	d := readAgentPackageDetail(slug)
	agentDetailMu.Lock()
	agentDetailCache[slug] = d
	agentDetailMu.Unlock()
	return d
}

func readAgentPackageDetail(slug string) agentDetail {
	root := findRepoRoot()
	if root == "" {
		return agentDetail{}
	}
	path := filepath.Join(root, filepath.FromSlash(agentPackagesRel), slug, "manifest.json")
	data, err := os.ReadFile(path)
	if err != nil {
		return agentDetail{}
	}
	var m struct {
		DisplayName  string   `json:"display_name"`
		AgentName    string   `json:"agent_name"`
		Description  string   `json:"description"`
		Tags         []string `json:"tags"`
		DefaultModel string   `json:"default_model"`
	}
	if err := json.Unmarshal(data, &m); err != nil {
		return agentDetail{}
	}
	name := strings.TrimSpace(m.DisplayName)
	if name == "" {
		name = strings.TrimSpace(m.AgentName)
	}
	return agentDetail{
		Name:        name,
		Description: clampInventoryText(m.Description, 220),
		Tags:        cleanTagList(m.Tags),
		Model:       strings.TrimSpace(m.DefaultModel),
	}
}

// clampInventoryText collapses whitespace and truncates on a rune boundary so a
// block-scalar description doesn't bloat the payload or wrap a picker row.
func clampInventoryText(s string, max int) string {
	s = strings.TrimSpace(s)
	if s == "" {
		return ""
	}
	s = strings.Join(strings.Fields(s), " ")
	r := []rune(s)
	if len(r) > max {
		s = strings.TrimSpace(string(r[:max])) + "…"
	}
	return s
}

func cleanTagList(in []string) []string {
	out := make([]string, 0, len(in))
	for _, t := range in {
		t = strings.TrimSpace(t)
		if t != "" {
			out = append(out, t)
		}
	}
	if len(out) == 0 {
		return nil
	}
	return out
}

// activeSeedAgentAllowSlugs returns the agent slug filter, if any, and its source.
func activeSeedAgentAllowSlugs(opts *ResetOptions) (slugs []string, active bool, source string) {
	if opts != nil && len(opts.AgentSlugs) > 0 {
		return normalizeSlugList(opts.AgentSlugs), true, "operator"
	}
	if env := strings.TrimSpace(os.Getenv("SEED_AGENT_SLUGS")); env != "" {
		return normalizeSlugList(strings.Split(env, ",")), true, "operator"
	}

	raw, err := loadSeedContract()
	if err != nil || raw == nil {
		return nil, false, ""
	}
	merged, err := resolveSeedProfileRaw(raw, ActiveSeedProfileName(opts))
	if err != nil {
		return nil, false, ""
	}
	agentsAny, ok := merged["agents"].(map[string]any)
	if !ok {
		return nil, false, ""
	}
	listAny, ok := agentsAny["allow_slugs"].([]any)
	if !ok {
		return nil, false, ""
	}
	out := make([]string, 0, len(listAny))
	for _, item := range listAny {
		if s, ok := item.(string); ok {
			s = strings.TrimSpace(s)
			if s != "" {
				out = append(out, s)
			}
		}
	}
	if len(out) == 0 {
		return nil, false, ""
	}
	return out, true, "profile"
}

// ActiveSeedProfileName resolves the SEED_PROFILE value the reset would emit.
func ActiveSeedProfileName(opts *ResetOptions) string {
	if opts == nil {
		return "local_launch_dev"
	}
	if opts.Profile == ArchetypeLocalOllama || opts.Archetype == "local_ollama" {
		return "local_active"
	}
	if opts.Profile == ArchetypeSoloAgent || opts.Archetype == "solo_agent" {
		return "solo_agent"
	}
	return SeedProfileForStrategy(opts.SeedingStrategy)
}
