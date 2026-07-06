package appservice

import (
	"context"
	"os/exec"
	"runtime"
	"strconv"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/executil"
	"github.com/shirou/gopsutil/v4/cpu"
	"github.com/shirou/gopsutil/v4/disk"
	"github.com/shirou/gopsutil/v4/host"
	"github.com/shirou/gopsutil/v4/mem"
)

// HostStatsView is live HOST hardware telemetry for the Overview's Host audit —
// the whole machine, independent of Docker, so it renders even when the stack is
// down. Each source is best-effort: a failing probe leaves its fields zero
// rather than failing the whole view. GPU is NVIDIA-only (nvidia-smi) and may be
// empty on machines without it.
type HostStatsView struct {
	CPUModel    string    `json:"cpu_model"`
	CPUCores    int       `json:"cpu_cores"`
	CPUPercent  float64   `json:"cpu_percent"`
	CPUMHz      float64   `json:"cpu_mhz"`
	MemUsedGB   float64   `json:"mem_used_gb"`
	MemTotalGB  float64   `json:"mem_total_gb"`
	MemPercent  float64   `json:"mem_percent"`
	DiskUsedGB  float64   `json:"disk_used_gb"`
	DiskTotalGB float64   `json:"disk_total_gb"`
	DiskPercent float64   `json:"disk_percent"`
	UptimeHours float64   `json:"uptime_hours"`
	GPUs        []GPUStat `json:"gpus"`
}

// GPUStat is a single GPU's live telemetry (from nvidia-smi).
type GPUStat struct {
	Name        string  `json:"name"`
	UtilPercent float64 `json:"util_percent"`
	MemUsedMB   float64 `json:"mem_used_mb"`
	MemTotalMB  float64 `json:"mem_total_mb"`
	TempC       float64 `json:"temp_c"`
	PowerW      float64 `json:"power_w"`
}

// HostStats reads live host hardware telemetry. Never returns an error for a
// single failed source — it degrades field-by-field.
func (s *Service) HostStats(ctx context.Context) (*HostStatsView, error) {
	v := &HostStatsView{CPUCores: runtime.NumCPU()}

	// CPU usage — a short blocking sample gives an instantaneous figure rather
	// than the since-boot average.
	if pct, err := cpu.PercentWithContext(ctx, 200*time.Millisecond, false); err == nil && len(pct) > 0 {
		v.CPUPercent = round1(pct[0])
	}
	if info, err := cpu.InfoWithContext(ctx); err == nil && len(info) > 0 {
		v.CPUModel = strings.TrimSpace(info[0].ModelName)
		v.CPUMHz = round1(info[0].Mhz)
	}

	// Host RAM.
	if m, err := mem.VirtualMemoryWithContext(ctx); err == nil && m != nil {
		v.MemTotalGB = round1(float64(m.Total) / 1e9)
		v.MemUsedGB = round1(float64(m.Used) / 1e9)
		v.MemPercent = round1(m.UsedPercent)
	}

	// Disk — the volume the platform lives on.
	if u, err := disk.UsageWithContext(ctx, hostDiskPath()); err == nil && u != nil {
		v.DiskTotalGB = round1(float64(u.Total) / 1e9)
		v.DiskUsedGB = round1(float64(u.Used) / 1e9)
		v.DiskPercent = round1(u.UsedPercent)
	}

	if up, err := host.UptimeWithContext(ctx); err == nil {
		v.UptimeHours = round1(float64(up) / 3600)
	}

	v.GPUs = readNvidiaGPUs(ctx)
	return v, nil
}

func hostDiskPath() string {
	if runtime.GOOS == "windows" {
		return "C:\\"
	}
	return "/"
}

// readNvidiaGPUs queries nvidia-smi if present. Best-effort: returns nil if the
// tool is absent (no NVIDIA GPU / drivers) or the call fails.
func readNvidiaGPUs(ctx context.Context) []GPUStat {
	if _, err := exec.LookPath("nvidia-smi"); err != nil {
		return nil
	}
	cctx, cancel := context.WithTimeout(ctx, 4*time.Second)
	defer cancel()
	cmd := executil.CommandContext(cctx, "nvidia-smi",
		"--query-gpu=name,utilization.gpu,memory.used,memory.total,temperature.gpu,power.draw",
		"--format=csv,noheader,nounits")
	out, err := cmd.Output()
	if err != nil {
		return nil
	}
	return parseNvidiaCSV(string(out))
}

// parseNvidiaCSV parses nvidia-smi's `--format=csv,noheader,nounits` rows. Split
// out for testing without a GPU present.
func parseNvidiaCSV(out string) []GPUStat {
	var gpus []GPUStat
	for _, line := range strings.Split(strings.TrimSpace(out), "\n") {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		f := strings.Split(line, ",")
		if len(f) < 6 {
			continue
		}
		gpus = append(gpus, GPUStat{
			Name:        strings.TrimSpace(f[0]),
			UtilPercent: parseGPUNum(f[1]),
			MemUsedMB:   parseGPUNum(f[2]),
			MemTotalMB:  parseGPUNum(f[3]),
			TempC:       parseGPUNum(f[4]),
			PowerW:      parseGPUNum(f[5]),
		})
	}
	return gpus
}

func parseGPUNum(s string) float64 {
	f, _ := strconv.ParseFloat(strings.TrimSpace(s), 64)
	return f
}
