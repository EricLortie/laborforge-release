package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

// WorkQueueView is the platform's background-work backlog plus a rough drain ETA,
// from the `workQueue` group in /api/public/stats (the observability metric added
// in #1436). It's the "is there a large queue of work?" signal for the Overview's
// Activity readout — the first half of the elastic-scaling picture (the other
// half, host headroom, is already in the Host card).
type WorkQueueView struct {
	Available         bool     `json:"available"`
	Pending           int      `json:"pending"`             // active backlog: queued/processing/pending/retrying/running
	CompletedLastHour int      `json:"completed_last_hour"` // throughput over the last hour
	ThroughputPerMin  float64  `json:"throughput_per_min"`
	EtaMinutes        *float64 `json:"eta_minutes"` // null when backlog exists but nothing's draining it (stalled)
}

// WorkQueue fetches the work-queue depth + drain ETA. Best-effort: returns an
// error when the API isn't reachable, so the readout simply hides.
func (s *Service) WorkQueue(ctx context.Context) (*WorkQueueView, error) {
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

	// Parse the structured group (not _flat) so the null ETA survives as nil
	// rather than collapsing to 0.0 ("instant") in a float map.
	var payload struct {
		WorkQueue *struct {
			Pending           int      `json:"pending"`
			CompletedLastHour int      `json:"completedLastHour"`
			ThroughputPerMin  float64  `json:"throughputPerMin"`
			EtaMinutes        *float64 `json:"etaMinutes"`
			Available         bool     `json:"available"`
		} `json:"workQueue"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return nil, err
	}

	v := &WorkQueueView{}
	if payload.WorkQueue != nil {
		v.Available = payload.WorkQueue.Available
		v.Pending = payload.WorkQueue.Pending
		v.CompletedLastHour = payload.WorkQueue.CompletedLastHour
		v.ThroughputPerMin = payload.WorkQueue.ThroughputPerMin
		v.EtaMinutes = payload.WorkQueue.EtaMinutes
	}
	return v, nil
}
