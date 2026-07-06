package appservice

import (
	"context"

	"github.com/laborforge/cli/internal/tools/lifecycle"
)

// ResetPreviewView is the Setup impact panel — heuristic grades + inventory estimates.
type ResetPreviewView struct {
	DurationMinutesEst int                 `json:"duration_minutes_est"`
	DurationLabel      string              `json:"duration_label"`
	ProviderSummary    string              `json:"provider_summary"`
	AutonomySummary    string              `json:"autonomy_summary"`
	ConcurrencySummary string              `json:"concurrency_summary"`
	Grades             []ResetPreviewGrade `json:"grades"`
	Inventory          []ResetPreviewCount `json:"inventory"`
	Notes              []string            `json:"notes"`
}

type ResetPreviewGrade struct {
	Key    string `json:"key"`
	Label  string `json:"label"`
	Score  int    `json:"score"`
	Letter string `json:"letter"`
	Detail string `json:"detail"`
}

type ResetPreviewCount struct {
	Key   string `json:"key"`
	Label string `json:"label"`
	Est   int    `json:"est"`
	Hint  string `json:"hint,omitempty"`
}

// ResetPreview resolves the current Setup options and returns heuristic impact metrics.
func (s *Service) ResetPreview(
	_ context.Context,
	profile string,
	features map[string]bool,
	services []string,
	seeding string,
	runCoreSmoke bool,
) (*ResetPreviewView, error) {
	opts, err := lifecycle.HydrateResetOptions(profile, features, services, seeding)
	if err != nil {
		return nil, err
	}
	p := lifecycle.ComputeResetPreview(opts)
	if runCoreSmoke {
		p.Notes = append(p.Notes, "Core smoke after reset adds ~1 min (no LLM inference).")
	}
	return mapResetPreview(&p), nil
}

func mapResetPreview(p *lifecycle.ResetPreview) *ResetPreviewView {
	if p == nil {
		return &ResetPreviewView{}
	}
	v := &ResetPreviewView{
		DurationMinutesEst: p.DurationMinutesEst,
		DurationLabel:      p.DurationLabel,
		ProviderSummary:    p.ProviderSummary,
		AutonomySummary:    p.AutonomySummary,
		ConcurrencySummary: p.ConcurrencySummary,
		Notes:              append([]string(nil), p.Notes...),
	}
	for _, g := range p.Grades {
		v.Grades = append(v.Grades, ResetPreviewGrade{
			Key: g.Key, Label: g.Label, Score: g.Score, Letter: g.Letter, Detail: g.Detail,
		})
	}
	for _, c := range p.Inventory {
		v.Inventory = append(v.Inventory, ResetPreviewCount{
			Key: c.Key, Label: c.Label, Est: c.Est, Hint: c.Hint,
		})
	}
	return v
}
