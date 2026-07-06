package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

// EcoView is one ecosystem the stack hosts, for the sidebar's stack map.
type EcoView struct {
	Slug string `json:"slug"`
	Name string `json:"name"`
}

// Ecosystems lists the stack's ecosystems via the public discover API, so the
// sidebar can map the actual tenants. Returns nil (no error surfaced to the UI
// as fatal) when the stack isn't reachable. Uses the API origin (no CORS, and
// it avoids the site's self-signed HTTPS cert).
func (s *Service) Ecosystems(ctx context.Context) ([]EcoView, error) {
	url := s.apiURL + "/api/discover/ecosystems?limit=100"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	req.Header.Set("X-Ecosystem-ID", "1")

	resp, err := (&http.Client{Timeout: 6 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("ecosystems api: status %d", resp.StatusCode)
	}

	var payload struct {
		Results []EcoView `json:"results"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return nil, err
	}
	return payload.Results, nil
}
