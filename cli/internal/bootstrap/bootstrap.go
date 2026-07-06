// Package bootstrap turns a detected SystemState into an ordered, OS-specific
// plan for making the host Docker-capable.
//
// It is the "install verbs" half of the dependency story: internal/detect
// reports whether Docker is present; bootstrap decides what to do when it is
// not. See docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md.
//
// This slice implements planning only. Execute is deliberately inert: the
// Docker engine choice is an open design decision (Q1 in the design doc), and
// actually installing Docker is an elevated, host-mutating action that must run
// against a real target rather than be performed speculatively. Callers should
// render the plan and treat the Execute errors as "show, don't mutate".
package bootstrap

import (
	"errors"
	"fmt"
	"runtime"
	"strings"

	"github.com/laborforge/cli/internal/detect"
)

// OS is a normalized host operating system.
type OS string

const (
	OSWindows OS = "windows"
	OSDarwin  OS = "darwin"
	OSLinux   OS = "linux"
	OSUnknown OS = "unknown"
)

// Method is how a step is carried out. It is surfaced so the UI can be honest
// about what will happen and so callers can branch on paths that aren't settled.
type Method string

const (
	MethodWSLEnable   Method = "wsl-enable"      // enable WSL2 Windows features
	MethodWinget      Method = "winget"          // winget install Docker.DockerDesktop
	MethodInstaller   Method = "installer"       // download + silent installer
	MethodBrewCask    Method = "brew-cask"       // brew install --cask docker
	MethodDMG         Method = "dmg"             // download + mount .dmg
	MethodPackageMgr  Method = "package-manager" // apt/dnf/etc Docker Engine
	MethodStartDaemon Method = "start-daemon"    // launch Docker, wait for engine
	MethodManual      Method = "manual"          // no automated path; instruct user
)

// StepID identifies a bootstrap step.
type StepID string

const (
	StepEnableWSL2     StepID = "enable-wsl2"
	StepInstallDocker  StepID = "install-docker"
	StepInstallCompose StepID = "install-compose"
	StepStartDocker    StepID = "start-docker"
)

// Step is one action in a bootstrap plan.
type Step struct {
	ID             StepID
	Title          string
	Detail         string
	Method         Method
	NeedsElevation bool
	MayReboot      bool
	// DecisionRequired marks a step whose execution path is not yet settled
	// (see the design doc's open questions). The plan can be computed and shown,
	// but Execute refuses such a step until the decision is made.
	DecisionRequired bool
	DecisionRef      string // design-doc question id, e.g. "Q1"
}

// Plan is the ordered set of steps to make a host Docker-capable.
type Plan struct {
	OS         OS
	Steps      []Step
	AlreadyMet bool // Docker installed + running + Compose present; nothing to do
	Blocked    bool // no automated path on this OS; manual install required
	Summary    string
}

// NeedsReboot reports whether any planned step may force a restart.
func (p *Plan) NeedsReboot() bool {
	for _, s := range p.Steps {
		if s.MayReboot {
			return true
		}
	}
	return false
}

// NeedsElevation reports whether any planned step requires privilege elevation.
func (p *Plan) NeedsElevation() bool {
	for _, s := range p.Steps {
		if s.NeedsElevation {
			return true
		}
	}
	return false
}

// NeedsDecision reports whether any planned step is gated on an open decision.
func (p *Plan) NeedsDecision() bool {
	for _, s := range p.Steps {
		if s.DecisionRequired {
			return true
		}
	}
	return false
}

// Execution-guard errors. They are sentinels so callers can distinguish a
// not-settled decision, an unwired path, and a manual-only step with errors.Is.
var (
	ErrDecisionRequired = errors.New("bootstrap: step gated on an open design decision")
	ErrNotImplemented   = errors.New("bootstrap: step execution not wired in this build")
	ErrManualStep       = errors.New("bootstrap: step has no automated path; install manually")
)

// ResolveOS maps a detected platform string to an OS, falling back to the
// runtime when the detector did not populate it.
func ResolveOS(platform string) OS {
	switch strings.ToLower(strings.TrimSpace(platform)) {
	case "windows":
		return OSWindows
	case "darwin", "macos", "mac":
		return OSDarwin
	case "linux":
		return OSLinux
	case "":
		return ResolveOS(runtime.GOOS)
	default:
		return OSUnknown
	}
}

// BuildPlan computes the bootstrap plan for a detected system state.
func BuildPlan(state *detect.SystemState) *Plan {
	return planForOS(ResolveOS(state.Hardware.Platform), state.Prerequisites)
}

// planForOS is the pure core: given the OS and prerequisite facts, it returns
// the ordered plan. Kept independent of runtime.GOOS so every platform's plan
// is unit-testable from any host.
func planForOS(os OS, p detect.PrerequisiteState) *Plan {
	plan := &Plan{OS: os}

	// Fast path: Docker present, running, and Compose available.
	if p.DockerInstalled && p.DockerRunning && p.ComposeAvailable {
		plan.AlreadyMet = true
		plan.Summary = "Docker is installed, running, and Compose is available — no bootstrap needed."
		return plan
	}

	// Installed but the daemon is down: starting it is decision-free on every OS.
	if p.DockerInstalled && !p.DockerRunning {
		plan.Steps = append(plan.Steps, Step{
			ID:     StepStartDocker,
			Title:  "Start the Docker engine",
			Detail: "Docker is installed but the daemon is not responding. Launch it and wait for the engine to come up.",
			Method: MethodStartDaemon,
		})
		plan.Summary = summarize(plan)
		return plan
	}

	// Docker is installed and running but Compose v2 is missing. Do NOT reinstall
	// the engine — Docker Desktop (Win/Mac) bundles Compose, so this is a repair
	// there and a plugin install on Linux.
	if p.DockerInstalled && p.DockerRunning && !p.ComposeAvailable {
		switch os {
		case OSLinux:
			plan.Steps = append(plan.Steps, Step{
				ID:             StepInstallCompose,
				Title:          "Install the Docker Compose plugin",
				Detail:         "Docker is running but Compose v2 was not found. Install the docker-compose-plugin via the package manager.",
				Method:         MethodPackageMgr,
				NeedsElevation: true,
			})
		default:
			plan.Blocked = true
			plan.Steps = append(plan.Steps, Step{
				ID:     StepInstallCompose,
				Title:  "Repair Docker Desktop (Compose v2 missing)",
				Detail: "Docker is running but Compose v2 was not found. Docker Desktop normally bundles it — repair/reinstall Docker Desktop or enable Compose v2 in its settings.",
				Method: MethodManual,
			})
		}
		plan.Summary = summarize(plan)
		return plan
	}

	// Not installed: OS-specific install path (Q1: Docker Desktop via winget).
	switch os {
	case OSWindows:
		plan.Steps = append(plan.Steps,
			Step{
				ID:             StepEnableWSL2,
				Title:          "Enable WSL2",
				Detail:         "Enable the Windows Subsystem for Linux and Virtual Machine Platform features. This usually requires a restart.",
				Method:         MethodWSLEnable,
				NeedsElevation: true,
				MayReboot:      true,
			},
			Step{
				ID:             StepInstallDocker,
				Title:          "Install Docker Desktop",
				Detail:         "Install Docker Desktop via winget — it bundles its own engine, WSL2 integration, and Compose, and is the easiest path for the most users. Falls back to the signed installer when winget is unavailable.",
				Method:         MethodWinget,
				NeedsElevation: true,
			},
			Step{
				ID:     StepStartDocker,
				Title:  "Start the Docker engine",
				Detail: "Launch Docker and wait for the daemon to come up.",
				Method: MethodStartDaemon,
			},
		)
	case OSDarwin:
		plan.Steps = append(plan.Steps,
			Step{
				ID:     StepInstallDocker,
				Title:  "Install Docker Desktop",
				Detail: "Install Docker Desktop via Homebrew cask (brew install --cask docker), or the signed .dmg.",
				Method: MethodBrewCask,
			},
			Step{
				ID:     StepStartDocker,
				Title:  "Start the Docker engine",
				Detail: "Launch Docker and wait for the daemon to come up.",
				Method: MethodStartDaemon,
			},
		)
	case OSLinux:
		plan.Steps = append(plan.Steps,
			Step{
				ID:             StepInstallDocker,
				Title:          "Install the Docker engine",
				Detail:         "Install Docker Engine + the Compose plugin via the distribution package manager.",
				Method:         MethodPackageMgr,
				NeedsElevation: true,
			},
			Step{
				ID:     StepStartDocker,
				Title:  "Start the Docker engine",
				Detail: "Enable and start the Docker service.",
				Method: MethodStartDaemon,
			},
		)
	default:
		plan.Blocked = true
		plan.Steps = append(plan.Steps, Step{
			ID:     StepInstallDocker,
			Title:  "Install Docker manually",
			Detail: "No automated install path for this platform. Install Docker manually, then re-run.",
			Method: MethodManual,
		})
	}

	plan.Summary = summarize(plan)
	return plan
}

// summarize builds a short, honest one-liner for a plan.
func summarize(p *Plan) string {
	if len(p.Steps) == 0 {
		return "Nothing to do."
	}
	notes := []string{fmt.Sprintf("%d step(s) to make %s Docker-capable", len(p.Steps), p.OS)}
	if p.NeedsElevation() {
		notes = append(notes, "needs elevation")
	}
	if p.NeedsReboot() {
		notes = append(notes, "may require a restart")
	}
	if p.NeedsDecision() {
		notes = append(notes, "pending an open decision")
	}
	if p.Blocked {
		notes = append(notes, "no automated path")
	}
	return strings.Join(notes, "; ") + "."
}
