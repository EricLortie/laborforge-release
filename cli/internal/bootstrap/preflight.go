package bootstrap

import (
	"context"
	"fmt"
	"net/http"
	"regexp"
	"strconv"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/detect"
)

// Severity grades a single preflight check.
type Severity string

const (
	SevPass  Severity = "pass"  // requirement met
	SevWarn  Severity = "warn"  // not ideal, but installation can proceed
	SevBlock Severity = "block" // installation should not proceed as-is
)

// Check is one system-requirement result. Value/Want give a control-panel
// readout (the measured reading vs. what it's tested against); Detail is the
// human sentence and Fix the remediation hint when it isn't passing.
type Check struct {
	Name     string
	Severity Severity
	Detail   string
	Fix      string
	Value    string // measured reading, e.g. "59.7 GB", "amd64", "build 26200"
	Want     string // threshold tested against, e.g. "≥ 4 GB · 12 GB+ rec."
}

// Preflight is the aggregated requirements report for a host.
type Preflight struct {
	OS      OS
	Checks  []Check
	Blocked bool // at least one SevBlock
	Warned  bool // at least one SevWarn
}

func (p *Preflight) add(c Check) {
	p.Checks = append(p.Checks, c)
	switch c.Severity {
	case SevBlock:
		p.Blocked = true
	case SevWarn:
		p.Warned = true
	}
}

// Thresholds. These are CLI UX guardrails, grounded where possible: the RAM
// floor is Docker Desktop's documented 4 GB minimum; the RAM/disk "warn" lines
// track detect's full-profile tier and the real image footprint; the Windows
// build floor is WSL2's documented requirement.
const (
	minRAMBlockMB   = 4096  // Docker Desktop minimum
	minRAMWarnMB    = 12288 // detect's "full profile" line
	minDiskBlockMB  = 5120  // not even room for base images
	minDiskWarnMB   = 20480 // full stack pulls well more than a few GB
	minWindowsBuild = 19041 // Windows 10 2004 — WSL2 requirement
)

// Preflighter runs the checks. Subprocess probes go through Runner and the
// connectivity probe through Online, so the whole thing is unit-testable.
type Preflighter struct {
	Runner Runner
	Online func(ctx context.Context) bool
}

// NewPreflighter wires the real host probes.
func NewPreflighter() *Preflighter {
	return &Preflighter{Runner: DefaultRunner(), Online: httpOnline}
}

// Run evaluates requirements for the detected state and the planned steps.
// The plan is consulted so elevation/winget are only checked when the plan
// actually needs them.
func (pf *Preflighter) Run(ctx context.Context, state *detect.SystemState, plan *Plan) *Preflight {
	os := ResolveOS(state.Hardware.Platform)
	pre := &Preflight{OS: os}

	pre.add(checkRAM(state.Hardware.TotalMemoryMB))
	pre.add(checkDisk(state.Hardware.DiskFreeMB))
	pre.add(checkArch(state.Hardware.Architecture))

	if os == OSWindows {
		pre.add(pf.checkWindowsVersion(ctx))
		pre.add(pf.checkVirtualization(ctx))
		if plan != nil && plan.NeedsElevation() {
			pre.add(pf.checkElevation(ctx))
		}
		if plan != nil && planUsesWinget(plan) {
			pre.add(pf.checkWinget())
		}
	}

	pre.add(pf.checkConnectivity(ctx))
	return pre
}

func gb(mb int64) float64 { return float64(mb) / 1024 }

func checkRAM(totalMB int64) Check {
	c := Check{Name: "Memory", Want: "≥ 4 GB · 12 GB+ rec."}
	if totalMB <= 0 {
		c.Severity, c.Value, c.Detail = SevWarn, "unknown", "Could not determine system RAM."
		return c
	}
	c.Value = fmt.Sprintf("%.1f GB", gb(totalMB))
	switch {
	case totalMB < minRAMBlockMB:
		c.Severity = SevBlock
		c.Detail = fmt.Sprintf("%.1f GB RAM — below Docker Desktop's 4 GB minimum.", gb(totalMB))
		c.Fix = "Use a machine with at least 4 GB RAM (16 GB recommended for the full stack)."
	case totalMB < minRAMWarnMB:
		c.Severity = SevWarn
		c.Detail = fmt.Sprintf("%.1f GB RAM — runs, but the full stack is heavy below ~12 GB.", gb(totalMB))
		c.Fix = "16 GB+ recommended; expect slower startup."
	default:
		c.Severity = SevPass
		c.Detail = fmt.Sprintf("%.1f GB RAM.", gb(totalMB))
	}
	return c
}

func checkDisk(freeMB int64) Check {
	c := Check{Name: "Disk space", Want: "≥ 5 GB · 20 GB+ rec."}
	if freeMB <= 0 {
		c.Severity, c.Value, c.Detail = SevWarn, "unknown", "Could not determine free disk space."
		return c
	}
	c.Value = fmt.Sprintf("%.1f GB free", gb(freeMB))
	switch {
	case freeMB < minDiskBlockMB:
		c.Severity = SevBlock
		c.Detail = fmt.Sprintf("%.1f GB free — not enough room for Docker images.", gb(freeMB))
		c.Fix = "Free up space; the full stack needs ~20 GB."
	case freeMB < minDiskWarnMB:
		c.Severity = SevWarn
		c.Detail = fmt.Sprintf("%.1f GB free — tight for the full image set.", gb(freeMB))
		c.Fix = "~20 GB recommended."
	default:
		c.Severity = SevPass
		c.Detail = fmt.Sprintf("%.1f GB free.", gb(freeMB))
	}
	return c
}

func checkArch(arch string) Check {
	a := strings.ToLower(strings.TrimSpace(arch))
	c := Check{Name: "Architecture", Want: "amd64 / arm64", Value: a}
	switch a {
	case "amd64", "arm64":
		c.Severity, c.Detail = SevPass, a+" is supported."
	case "":
		c.Severity, c.Value, c.Detail = SevWarn, "unknown", "Could not determine CPU architecture."
	default:
		c.Severity, c.Detail, c.Fix = SevWarn, a+" is unusual for Docker Desktop.", "amd64 or arm64 recommended."
	}
	return c
}

var winVerRe = regexp.MustCompile(`(\d+)\.(\d+)\.(\d+)`)

func (pf *Preflighter) checkWindowsVersion(ctx context.Context) Check {
	c := Check{Name: "Windows version", Want: fmt.Sprintf("≥ build %d (WSL2)", minWindowsBuild)}
	out, err := pf.Runner.Run(ctx, "cmd", "/C", "ver")
	if err != nil {
		c.Severity, c.Value, c.Detail = SevWarn, "unknown", "Could not read Windows version."
		return c
	}
	m := winVerRe.FindStringSubmatch(string(out))
	if len(m) < 4 {
		c.Severity, c.Value, c.Detail = SevWarn, "unknown", "Could not parse Windows build number."
		return c
	}
	build, _ := strconv.Atoi(m[3])
	c.Value = fmt.Sprintf("build %d", build)
	if build < minWindowsBuild {
		c.Severity = SevBlock
		c.Detail = fmt.Sprintf("Build %d — WSL2 needs build %d (Windows 10 2004) or newer.", build, minWindowsBuild)
		c.Fix = "Update to Windows 10 version 2004+ or Windows 11."
		return c
	}
	c.Severity = SevPass
	c.Detail = fmt.Sprintf("Build %d supports WSL2.", build)
	return c
}

func (pf *Preflighter) checkVirtualization(ctx context.Context) Check {
	c := Check{Name: "Virtualization", Want: "VT-x/AMD-V active"}
	out, err := pf.Runner.Run(ctx, "powershell", "-NoProfile", "-Command",
		"(Get-CimInstance Win32_ComputerSystem).HypervisorPresent")
	if err == nil && strings.TrimSpace(strings.ToLower(string(out))) == "true" {
		c.Severity = SevPass
		c.Value = "hypervisor present"
		c.Detail = "Hypervisor present — virtualization is active."
		return c
	}
	// A "false"/unknown result is not a hard block: `wsl --install` can enable
	// the platform, or VT is on in firmware but Hyper-V isn't running yet.
	c.Severity = SevWarn
	c.Value = "unconfirmed"
	c.Detail = "Could not confirm virtualization is active."
	c.Fix = "If install fails, enable virtualization (VT-x/AMD-V) in BIOS/UEFI."
	return c
}

func (pf *Preflighter) checkElevation(ctx context.Context) Check {
	c := Check{Name: "Administrator", Want: "elevated for install"}
	// `net session` succeeds only in an elevated session.
	if _, err := pf.Runner.Run(ctx, "net", "session"); err == nil {
		c.Severity, c.Value = SevPass, "elevated"
		c.Detail = "Running with administrator rights."
		return c
	}
	c.Severity, c.Value = SevBlock, "standard"
	c.Detail = "Not elevated — install steps (winget, wsl) need administrator rights."
	c.Fix = "Re-run from an elevated terminal (Run as administrator)."
	return c
}

func (pf *Preflighter) checkWinget() Check {
	c := Check{Name: "winget", Want: "present for auto-install"}
	if _, err := pf.Runner.Look("winget"); err == nil {
		c.Severity, c.Value = SevPass, "available"
		c.Detail = "winget is available."
		return c
	}
	c.Severity, c.Value = SevWarn, "not found"
	c.Detail = "winget not found — the signed-installer fallback is not wired yet."
	c.Fix = "Install 'App Installer' from the Microsoft Store, or install Docker Desktop manually."
	return c
}

func (pf *Preflighter) checkConnectivity(ctx context.Context) Check {
	c := Check{Name: "Connectivity", Want: "online for pulls"}
	if pf.Online == nil {
		c.Severity, c.Value, c.Detail = SevPass, "skipped", "Connectivity check skipped."
		return c
	}
	if pf.Online(ctx) {
		c.Severity, c.Value, c.Detail = SevPass, "reachable", "Internet reachable."
		return c
	}
	c.Severity, c.Value = SevWarn, "offline"
	c.Detail = "Could not reach the internet — installer download and image pulls may fail."
	c.Fix = "Check your connection or proxy settings."
	return c
}

func planUsesWinget(p *Plan) bool {
	for _, s := range p.Steps {
		if s.Method == MethodWinget {
			return true
		}
	}
	return false
}

// httpOnline probes connectivity with a short HEAD to the Docker Desktop CDN.
func httpOnline(ctx context.Context) bool {
	ctx, cancel := context.WithTimeout(ctx, 5*time.Second)
	defer cancel()
	req, err := http.NewRequestWithContext(ctx, http.MethodHead, "https://desktop.docker.com/", nil)
	if err != nil {
		return false
	}
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return false
	}
	_ = resp.Body.Close()
	return true
}
