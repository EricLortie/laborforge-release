package appservice

import (
	"context"

	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// SeedAgentItemView is one agent slug in the seed inventory panel, plus the
// human-facing detail (name/description/tags/model) the roster picker renders.
// Detail fields are omitempty — absent when the checkout is unreachable or the
// manifest is thin, so the row degrades to slug-only.
type SeedAgentItemView struct {
	Slug        string   `json:"slug"`
	Included    bool     `json:"included"`
	Name        string   `json:"name,omitempty"`
	Description string   `json:"description,omitempty"`
	Tags        []string `json:"tags,omitempty"`
	Model       string   `json:"model,omitempty"`
}

// SeedEcosystemInventoryView is one ecosystem and its conversational + instinct roster.
type SeedEcosystemInventoryView struct {
	Slug      string              `json:"slug"`
	Name      string              `json:"name"`
	Included  bool                `json:"included"`
	Agents    []SeedAgentItemView `json:"agents"`
	Instincts []SeedAgentItemView `json:"instincts"`
}

// SeedInventorySummaryView rolls up seed-scope counts for the Setup panel header.
type SeedInventorySummaryView struct {
	EcosystemsIncluded int `json:"ecosystems_included"`
	EcosystemsExcluded int `json:"ecosystems_excluded"`
	AgentsIncluded     int `json:"agents_included"`
	AgentsExcluded     int `json:"agents_excluded"`
	InstinctsIncluded  int `json:"instincts_included"`
	InstinctsExcluded  int `json:"instincts_excluded"`
}

// SeedInventoryView is the Setup seed-scope inventory (read-only v1).
type SeedInventoryView struct {
	SeedProfile  string                        `json:"seed_profile"`
	FilterActive bool                          `json:"filter_active"`
	FilterSource string                        `json:"filter_source,omitempty"`
	Reachable    bool                          `json:"reachable"`
	Ecosystems   []SeedEcosystemInventoryView  `json:"ecosystems"`
	Summary      SeedInventorySummaryView      `json:"summary"`
}

// SeedInventory resolves the seed roster for the current Setup options. The
// ecosystems + agentSlugs selection (from the interactive scope panel) narrows
// the roster: ecosystems restricts which ecosystem packages seed (empty = the
// profile default), and agentSlugs is a global allow-list of agent slugs (empty
// = every agent in the selected ecosystems). ComputeSeedInventory reads both, so
// the returned included/excluded flags reflect the operator's live choices.
func (s *Service) SeedInventory(
	_ context.Context,
	profile string,
	features map[string]bool,
	services []string,
	seeding string,
	ecosystems []string,
	agentSlugs []string,
) (*SeedInventoryView, error) {
	opts, err := lifecycle.HydrateResetOptions(profile, features, services, seeding)
	if err != nil {
		return nil, err
	}
	if len(ecosystems) > 0 {
		opts.EcosystemSlugs = append([]string(nil), ecosystems...)
	}
	if len(agentSlugs) > 0 {
		opts.AgentSlugs = append([]string(nil), agentSlugs...)
	}
	return mapSeedInventory(lifecycle.ComputeSeedInventory(opts)), nil
}

func mapSeedInventory(inv lifecycle.SeedInventory) *SeedInventoryView {
	v := &SeedInventoryView{
		SeedProfile:  inv.SeedProfile,
		FilterActive: inv.FilterActive,
		FilterSource: inv.FilterSource,
		Reachable:    inv.Reachable,
		Summary: SeedInventorySummaryView{
			EcosystemsIncluded: inv.Summary.EcosystemsIncluded,
			EcosystemsExcluded: inv.Summary.EcosystemsExcluded,
			AgentsIncluded:     inv.Summary.AgentsIncluded,
			AgentsExcluded:     inv.Summary.AgentsExcluded,
			InstinctsIncluded:  inv.Summary.InstinctsIncluded,
			InstinctsExcluded:  inv.Summary.InstinctsExcluded,
		},
	}
	for _, eco := range inv.Ecosystems {
		row := SeedEcosystemInventoryView{
			Slug:     eco.Slug,
			Name:     eco.Name,
			Included: eco.Included,
		}
		for _, a := range eco.Agents {
			row.Agents = append(row.Agents, seedAgentItem(a))
		}
		for _, a := range eco.Instincts {
			row.Instincts = append(row.Instincts, seedAgentItem(a))
		}
		v.Ecosystems = append(v.Ecosystems, row)
	}
	return v
}

// seedAgentItem projects a lifecycle SeedAgentScope onto the wire view, carrying
// the manifest-derived detail through to the Console roster picker.
func seedAgentItem(a lifecycle.SeedAgentScope) SeedAgentItemView {
	return SeedAgentItemView{
		Slug:        a.Slug,
		Included:    a.Included,
		Name:        a.Name,
		Description: a.Description,
		Tags:        a.Tags,
		Model:       a.Model,
	}
}
