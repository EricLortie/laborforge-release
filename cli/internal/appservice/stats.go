package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

// Stats returns the platform's flat stat counts (agents, content, workflows…)
// from /api/public/stats, for the LaborForge panel's lazy-loaded badges. Keys
// match the API's `_flat` block (e.g. "agents", "content", "mcp_servers").
func (s *Service) Stats(ctx context.Context) (map[string]float64, error) {
	url := s.apiURL + "/api/public/stats"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("X-Ecosystem-ID", "1")

	resp, err := (&http.Client{Timeout: 8 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("stats api: status %d", resp.StatusCode)
	}

	var payload struct {
		Flat map[string]float64 `json:"_flat"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return nil, err
	}
	return payload.Flat, nil
}
