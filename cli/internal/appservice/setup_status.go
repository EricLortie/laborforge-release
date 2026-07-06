package appservice

import (
	"context"
	"encoding/json"
	"net/http"
	"time"
)

// NeedsSetupProbe is the /api/setup/needs-setup response (no auth required).
type NeedsSetupProbe struct {
	NeedsSetup bool   `json:"needs_setup"`
	State      string `json:"state"`
}

// fetchNeedsSetup queries GET /api/setup/needs-setup. The second return value
// is false when the endpoint is unreachable or non-200 — callers must not treat
// that as "platform is seeded".
func fetchNeedsSetup(ctx context.Context, apiURL string) (*NeedsSetupProbe, bool) {
	url := apiURL + "/api/setup/needs-setup"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, false
	}

	resp, err := (&http.Client{Timeout: 6 * time.Second}).Do(req)
	if err != nil {
		return nil, false
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, false
	}

	var probe NeedsSetupProbe
	if err := json.NewDecoder(resp.Body).Decode(&probe); err != nil {
		return nil, false
	}
	return &probe, true
}

// applyUnseededOverlay adjusts a StatusView when the stack is up but the
// platform has not been bootstrapped yet. No-op unless the base phase is ready.
func applyUnseededOverlay(v *StatusView, probe *NeedsSetupProbe) {
	if v == nil || probe == nil || !probe.NeedsSetup {
		return
	}
	if v.Phase != PhaseReady {
		return
	}
	v.Phase = PhaseUnseeded
	v.NeedsSetup = true
	v.SetupState = probe.State
	v.Headline = headlineFor(PhaseUnseeded, v)
	v.CanInstall = false
	v.CanLaunch = false
}

// probeSetupIfReady fetches needs-setup when the lifecycle phase is ready.
// Exported for tests that inject apiURL without running the full detector.
func (s *Service) probeSetupIfReady(ctx context.Context, v *StatusView) {
	if v == nil || v.Phase != PhaseReady {
		return
	}
	probe, ok := fetchNeedsSetup(ctx, s.apiURL)
	if !ok {
		return
	}
	if !probe.NeedsSetup {
		v.NeedsSetup = false
		v.SetupState = probe.State
		return
	}
	applyUnseededOverlay(v, probe)
}
