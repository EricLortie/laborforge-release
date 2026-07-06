package appservice

import (
	"context"
	"sort"
	"strings"
)

// ServiceStat is one container in the local stack, for the Overview's service
// grid. It's derived from `docker` directly, so it's available whenever Docker
// is up — even when the platform API itself is down (which is exactly when it's
// most useful, since it explains *why* the stack is unhealthy).
type ServiceStat struct {
	Name   string `json:"name"`   // compose service name (api, frontend, postgres…)
	State  string `json:"state"`  // running | created | exited | restarting | paused | dead
	Health string `json:"health"` // healthy | unhealthy | starting | "" (no healthcheck)
	Status string `json:"status"` // raw docker status line
}

// SnapshotView is the Overview's live read of the stack. The two tiers degrade
// independently: Services comes from docker (up whenever Docker is), while Stats
// and Ecosystems come from the platform API and are nil when it isn't reachable.
type SnapshotView struct {
	Services     []ServiceStat      `json:"services"`
	Running      int                `json:"running"`
	Total        int                `json:"total"`
	APIReachable bool               `json:"api_reachable"`
	Stats        map[string]float64 `json:"stats"`
	Ecosystems   []EcoView          `json:"ecosystems"`
}

// Snapshot aggregates container health and (best-effort) the platform's public
// stats + ecosystems. Never returns a hard error for a partial stack: a down API
// still yields the service grid.
func (s *Service) Snapshot(ctx context.Context) (*SnapshotView, error) {
	v := &SnapshotView{Services: s.stackServices(ctx)}
	for _, sv := range v.Services {
		v.Total++
		if sv.State == "running" {
			v.Running++
		}
	}
	if stats, err := s.Stats(ctx); err == nil && stats != nil {
		v.Stats = stats
		v.APIReachable = true
	}
	if ecos, err := s.Ecosystems(ctx); err == nil {
		v.Ecosystems = ecos
	}
	return v, nil
}

// stackServices lists the project's containers via docker, parsing the compose
// service name, state, and health. Returns nil when docker is unavailable.
func (s *Service) stackServices(ctx context.Context) []ServiceStat {
	out, err := s.runner.Run(ctx, "docker", "ps", "-a",
		"--filter", "name=laborforge",
		"--format", `{{.Label "com.docker.compose.service"}}|{{.State}}|{{.Status}}`)
	if err != nil {
		return nil
	}
	var svcs []ServiceStat
	for _, line := range strings.Split(strings.TrimSpace(string(out)), "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		parts := strings.SplitN(line, "|", 3)
		if len(parts) < 3 || parts[0] == "" {
			continue
		}
		svcs = append(svcs, ServiceStat{
			Name:   parts[0],
			State:  parts[1],
			Health: parseHealth(parts[2]),
			Status: parts[2],
		})
	}
	sort.Slice(svcs, func(i, j int) bool { return svcs[i].Name < svcs[j].Name })
	return svcs
}

// parseHealth pulls the healthcheck verdict out of docker's status line
// (e.g. "Up 9 hours (healthy)").
func parseHealth(status string) string {
	s := strings.ToLower(status)
	switch {
	case strings.Contains(s, "(unhealthy)"):
		return "unhealthy"
	case strings.Contains(s, "(healthy)"):
		return "healthy"
	case strings.Contains(s, "health: starting"):
		return "starting"
	default:
		return ""
	}
}
