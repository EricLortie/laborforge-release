package appservice

import "context"

// ServiceHealthView summarizes the local stack's container health for the
// Overview's "is anything wrong" signal. It's derived from `docker` directly
// (via stackServices), so it's available whenever Docker is — even when the
// platform API is down, which is exactly when it matters most.
type ServiceHealthView struct {
	Total     int      `json:"total"`
	Running   int      `json:"running"`
	Unhealthy []string `json:"unhealthy"` // running but failing their healthcheck
	Down      []string `json:"down"`      // exited / dead / restarting / created / paused
}

// ServiceHealth derives container health from the stack's docker state. Never
// errors: an unavailable Docker just yields an empty view (Total 0), which the
// caller renders as "stack down" rather than a fault.
func (s *Service) ServiceHealth(ctx context.Context) (*ServiceHealthView, error) {
	v := &ServiceHealthView{}
	for _, sv := range s.stackServices(ctx) {
		v.Total++
		if sv.State == "running" {
			v.Running++
			if sv.Health == "unhealthy" {
				v.Unhealthy = append(v.Unhealthy, sv.Name)
			}
		} else {
			v.Down = append(v.Down, sv.Name)
		}
	}
	return v, nil
}
