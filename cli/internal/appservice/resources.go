package appservice

import (
	"context"
	"math"
	"runtime"
	"strconv"
	"strings"
)

// ResourcesView is the live load the stack puts on the host — for the Overview's
// "Host" audit (how hard the platform is working this machine right now).
type ResourcesView struct {
	Containers int     `json:"containers"`
	CPUPercent float64 `json:"cpu_percent"` // summed across containers; can exceed 100
	CPUCores   int     `json:"cpu_cores"`   // host cores → capacity = cores*100%
	MemUsedGB  float64 `json:"mem_used_gb"`
	MemLimitGB float64 `json:"mem_limit_gb"` // host memory
}

// Resources samples `docker stats` once and aggregates CPU + memory across the
// stack's containers. ~1–2s (docker takes a sample).
func (s *Service) Resources(ctx context.Context) (*ResourcesView, error) {
	out, err := s.runner.Run(ctx, "docker", "stats", "--no-stream",
		"--format", "{{.CPUPerc}}|{{.MemUsage}}")
	if err != nil {
		return nil, err
	}
	v := &ResourcesView{CPUCores: runtime.NumCPU()}
	for _, line := range strings.Split(strings.TrimSpace(string(out)), "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		parts := strings.SplitN(line, "|", 2)
		if len(parts) < 2 {
			continue
		}
		v.Containers++
		v.CPUPercent += parsePercent(parts[0])
		used, limit := parseMemUsage(parts[1])
		v.MemUsedGB += used
		if limit > v.MemLimitGB {
			v.MemLimitGB = limit
		}
	}
	v.CPUPercent = round1(v.CPUPercent)
	v.MemUsedGB = round1(v.MemUsedGB)
	v.MemLimitGB = round1(v.MemLimitGB)
	return v, nil
}

func parsePercent(s string) float64 {
	f, _ := strconv.ParseFloat(strings.TrimSuffix(strings.TrimSpace(s), "%"), 64)
	return f
}

// parseMemUsage parses docker's "1.5GiB / 60GiB" into (usedGB, limitGB).
func parseMemUsage(s string) (float64, float64) {
	parts := strings.Split(s, "/")
	if len(parts) < 2 {
		return 0, 0
	}
	return toGB(parts[0]), toGB(parts[1])
}

// toGB converts a docker size string (B/KiB/MiB/GiB or kB/MB/GB) to GiB.
func toGB(s string) float64 {
	s = strings.TrimSpace(s)
	units := []struct {
		suf string
		gb  float64
	}{
		{"GiB", 1}, {"MiB", 1.0 / 1024}, {"KiB", 1.0 / (1024 * 1024)},
		{"GB", 1}, {"MB", 1.0 / 1024}, {"kB", 1.0 / (1024 * 1024)},
		{"B", 1.0 / (1024 * 1024 * 1024)},
	}
	for _, u := range units { // most-specific suffixes first (GiB before B)
		if strings.HasSuffix(s, u.suf) {
			f, _ := strconv.ParseFloat(strings.TrimSpace(strings.TrimSuffix(s, u.suf)), 64)
			return f * u.gb
		}
	}
	return 0
}

func round1(f float64) float64 { return math.Round(f*10) / 10 }
