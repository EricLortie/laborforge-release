package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

// RateView is one generic over-time rate (actions/min, conversations/hr, …).
type RateView struct {
	Label string  `json:"label"`
	Unit  string  `json:"unit"`
	Count int     `json:"count"`
	Rate  float64 `json:"rate"`
}

// ThroughputView is the platform's live activity, from
// /api/public/metrics/throughput. CostPerMin is omitted by the API when public
// cost visibility is disabled, so it may be zero. Rates holds the generic
// over-time counts (keyed: actions, messages, conversations, workflows).
// Issues holds error/warning/failure counts over the same window (keyed:
// errors, warnings, llm_failures, tool_failures).
type ThroughputView struct {
	TokensPerSec  float64             `json:"tokens_per_sec"`
	CostPerMin    float64             `json:"cost_per_min"`
	WindowSeconds int                 `json:"window_seconds"`
	Samples       int                 `json:"samples"`
	Tokens        int                 `json:"tokens"`
	Rates         map[string]RateView `json:"rates"`
	Health        *DegradationHealth  `json:"health"`
	Issues        map[string]RateView `json:"issues"`
}

// DegradationHealth is the count of entities the degradation system has currently
// paused/disabled (un-recovered), surfaced by /api/public/metrics/throughput so
// the Activity readout can show "something is wrong" next to the activity rate.
type DegradationHealth struct {
	DegradedTotal      int `json:"degraded_total"`
	DegradedEcosystems int `json:"degraded_ecosystems"`
	DegradedAgents     int `json:"degraded_agents"`
	DegradedPlatform   int `json:"degraded_platform"`
}

// Throughput fetches the platform's live activity rate. Best-effort: returns an
// error when the API isn't reachable (the Overview hides the readout then).
func (s *Service) Throughput(ctx context.Context) (*ThroughputView, error) {
	url := s.apiURL + "/api/public/metrics/throughput"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := (&http.Client{Timeout: 6 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("throughput api: status %d", resp.StatusCode)
	}
	var v ThroughputView
	if err := json.NewDecoder(resp.Body).Decode(&v); err != nil {
		return nil, err
	}
	return &v, nil
}
