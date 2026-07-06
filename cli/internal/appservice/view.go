package appservice

import (
	"github.com/laborforge/cli/internal/bootstrap"
	"github.com/laborforge/cli/internal/detect"
	"github.com/laborforge/cli/internal/diskcleanup"
)

// CheckView is one preflight requirement, JSON-shaped for the frontend.
type CheckView struct {
	Name     string `json:"name"`
	Severity string `json:"severity"` // pass | warn | block
	Detail   string `json:"detail"`
	Fix      string `json:"fix,omitempty"`
	Value    string `json:"value,omitempty"` // measured reading
	Want     string `json:"want,omitempty"`  // threshold tested against
}

// StepView is one bootstrap step.
type StepView struct {
	Title          string `json:"title"`
	Detail         string `json:"detail"`
	NeedsElevation bool   `json:"needs_elevation"`
	MayReboot      bool   `json:"may_reboot"`
}

// StatusView is the complete lifecycle snapshot the GUI renders.
type StatusView struct {
	Phase            Phase       `json:"phase"`
	Headline         string      `json:"headline"`
	OS               string      `json:"os"`
	Arch             string      `json:"arch"`
	RAMGB            float64     `json:"ram_gb"`
	DockerInstalled  bool        `json:"docker_installed"`
	DockerRunning    bool        `json:"docker_running"`
	ComposeAvailable bool        `json:"compose_available"`
	StackHealthy     bool        `json:"stack_healthy"`
	FrontendURL      string      `json:"frontend_url"`
	Preflight        []CheckView `json:"preflight"`
	PreflightBlocked bool        `json:"preflight_blocked"`
	Plan             []StepView  `json:"plan"`
	NeedsReboot      bool        `json:"needs_reboot"`
	CanInstall       bool        `json:"can_install"`           // primary action: install Docker
	CanLaunch        bool        `json:"can_launch"`            // primary action: bring up the stack
	NeedsSetup       bool        `json:"needs_setup"`           // true when platform reports unseeded (see PhaseUnseeded)
	SetupState       string      `json:"setup_state,omitempty"` // platform setup state from /api/setup/needs-setup
}

// DerivePhase maps detected state + preflight into the single lifecycle Phase.
// Pure — no host access — so it is exhaustively unit-tested.
func DerivePhase(state *detect.SystemState, pre *bootstrap.Preflight) Phase {
	dockerReady := state.Prerequisites.DockerInstalled &&
		state.Prerequisites.DockerRunning &&
		state.Prerequisites.ComposeAvailable
	if !dockerReady {
		if pre != nil && pre.Blocked {
			return PhaseBlocked
		}
		// Docker installed + compose present, but the daemon probe timed out → the
		// daemon is alive but slow (cold start / heavy load), not missing. Surface
		// a distinct "verifying" phase so we don't show the alarming install path.
		if state.Prerequisites.DockerInstalled && state.Prerequisites.ComposeAvailable &&
			state.Prerequisites.DockerSlow {
			return PhaseDockerStarting
		}
		return PhaseDepsMissing
	}
	switch state.State {
	case detect.StateRunning:
		return PhaseReady
	case detect.StateDegraded:
		return PhaseDegraded
	default:
		return PhaseStackDown
	}
}

// BuildStatus assembles the view from detected state, plan, and preflight. Pure.
func BuildStatus(state *detect.SystemState, plan *bootstrap.Plan, pre *bootstrap.Preflight, frontendURL string) *StatusView {
	phase := DerivePhase(state, pre)
	v := &StatusView{
		Phase:            phase,
		OS:               state.Hardware.Platform,
		Arch:             state.Hardware.Architecture,
		RAMGB:            float64(state.Hardware.TotalMemoryMB) / 1024,
		DockerInstalled:  state.Prerequisites.DockerInstalled,
		DockerRunning:    state.Prerequisites.DockerRunning,
		ComposeAvailable: state.Prerequisites.ComposeAvailable,
		StackHealthy:     state.API.Reachable && state.API.HealthOK,
		FrontendURL:      frontendURL,
	}
	if pre != nil {
		v.PreflightBlocked = pre.Blocked
		for _, c := range pre.Checks {
			v.Preflight = append(v.Preflight, CheckView{
				Name: c.Name, Severity: string(c.Severity), Detail: c.Detail, Fix: c.Fix,
				Value: c.Value, Want: c.Want,
			})
		}
	}
	if plan != nil {
		v.NeedsReboot = plan.NeedsReboot()
		for _, st := range plan.Steps {
			v.Plan = append(v.Plan, StepView{
				Title: st.Title, Detail: st.Detail,
				NeedsElevation: st.NeedsElevation, MayReboot: st.MayReboot,
			})
		}
	}
	v.CanInstall = phase == PhaseDepsMissing
	v.CanLaunch = phase == PhaseStackDown
	v.Headline = headlineFor(phase, v)
	return v
}

func headlineFor(p Phase, v *StatusView) string {
	switch p {
	case PhaseReady:
		return "LaborForge is running."
	case PhaseUnseeded:
		return "The stack is up — set up the platform to continue."
	case PhaseStackDown:
		return "Docker is ready — start the stack."
	case PhaseDockerStarting:
		return "Docker is starting or busy — verifying…"
	case PhaseDepsMissing:
		switch {
		case !v.DockerInstalled:
			return "Docker isn't installed — install it to continue."
		case !v.DockerRunning:
			return "Docker is installed but not running — start it."
		default:
			return "Docker Compose v2 isn't available."
		}
	case PhaseBlocked:
		return "System requirements aren't met — see the checks below."
	case PhaseDegraded:
		return "The stack is running but unhealthy."
	default:
		return "Checking your system…"
	}
}

// DiskView is the disk-usage snapshot (same data as `lf cleanup`).
type DiskView struct {
	DockerDf        string   `json:"docker_df"`
	DormantProjects []string `json:"dormant_projects"`
	VhdxPath        string   `json:"vhdx_path,omitempty"`
	VhdxSizeGB      float64  `json:"vhdx_size_gb,omitempty"`
	DriveFreeGB     float64  `json:"drive_free_gb,omitempty"`
	Windows         bool     `json:"windows"`
}

// BuildDisk maps a diskcleanup.Report into the view-model.
func BuildDisk(r *diskcleanup.Report) *DiskView {
	return &DiskView{
		DockerDf:        r.DockerDf,
		DormantProjects: r.DormantProjects,
		VhdxPath:        r.VhdxPath,
		VhdxSizeGB:      r.VhdxSizeGB,
		DriveFreeGB:     r.DriveFreeGB,
		Windows:         r.Windows,
	}
}
