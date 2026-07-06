package appservice

import (
	"testing"

	"github.com/laborforge/cli/internal/bootstrap"
	"github.com/laborforge/cli/internal/detect"
)

func mkState(installed, running, compose bool, st detect.InstallState) *detect.SystemState {
	s := &detect.SystemState{State: st}
	s.Prerequisites = detect.PrerequisiteState{
		DockerInstalled: installed, DockerRunning: running, ComposeAvailable: compose,
	}
	s.Hardware = detect.HardwareState{Platform: "windows", Architecture: "amd64", TotalMemoryMB: 32768}
	return s
}

func TestDerivePhase(t *testing.T) {
	cases := []struct {
		name    string
		state   *detect.SystemState
		blocked bool
		want    Phase
	}{
		{"no docker", mkState(false, false, false, detect.StateNotInstalled), false, PhaseDepsMissing},
		{"docker stopped", mkState(true, false, true, detect.StateInstalled), false, PhaseDepsMissing},
		{"no compose", mkState(true, true, false, detect.StateInstalled), false, PhaseDepsMissing},
		{"blocked preflight", mkState(false, false, false, detect.StateNotInstalled), true, PhaseBlocked},
		{"docker ready, stack down", mkState(true, true, true, detect.StateInstalled), false, PhaseStackDown},
		{"stack running", mkState(true, true, true, detect.StateRunning), false, PhaseReady},
		{"stack degraded", mkState(true, true, true, detect.StateDegraded), false, PhaseDegraded},
	}
	for _, tc := range cases {
		pre := &bootstrap.Preflight{Blocked: tc.blocked}
		if got := DerivePhase(tc.state, pre); got != tc.want {
			t.Errorf("%s: got %s, want %s", tc.name, got, tc.want)
		}
	}
}

func TestDerivePhaseDockerSlowIsStarting(t *testing.T) {
	// Daemon installed + compose present + probe TIMED OUT → alive-but-slow.
	slow := mkState(true, false, true, detect.StateInstalled)
	slow.Prerequisites.DockerSlow = true
	if got := DerivePhase(slow, &bootstrap.Preflight{}); got != PhaseDockerStarting {
		t.Errorf("docker slow: got %s, want %s", got, PhaseDockerStarting)
	}
	// A genuinely-stopped daemon (fast fail, NOT slow) stays deps-missing.
	stopped := mkState(true, false, true, detect.StateInstalled)
	if got := DerivePhase(stopped, &bootstrap.Preflight{}); got != PhaseDepsMissing {
		t.Errorf("docker stopped: got %s, want %s", got, PhaseDepsMissing)
	}
	// A blocked preflight still takes precedence over the slow-daemon path.
	blocked := mkState(true, false, true, detect.StateInstalled)
	blocked.Prerequisites.DockerSlow = true
	if got := DerivePhase(blocked, &bootstrap.Preflight{Blocked: true}); got != PhaseBlocked {
		t.Errorf("blocked beats slow: got %s, want %s", got, PhaseBlocked)
	}
}

func TestDerivePhaseBlockedOnlyWhenDepsMissing(t *testing.T) {
	// A blocking preflight must NOT override a healthy, already-running stack —
	// blocks only matter when we're about to install.
	ready := mkState(true, true, true, detect.StateRunning)
	if got := DerivePhase(ready, &bootstrap.Preflight{Blocked: true}); got != PhaseReady {
		t.Errorf("ready stack with a stale block should stay Ready, got %s", got)
	}
}

func TestBuildStatusActionsAndHeadline(t *testing.T) {
	// Deps missing → CanInstall, has a headline, plan + preflight mapped.
	state := mkState(false, false, false, detect.StateNotInstalled)
	plan := bootstrap.BuildPlan(state)
	pre := bootstrap.NewPreflighter() // not run; supply a minimal preflight instead
	_ = pre
	pf := &bootstrap.Preflight{Checks: []bootstrap.Check{{Name: "Memory", Severity: bootstrap.SevPass, Detail: "32 GB"}}}

	v := BuildStatus(state, plan, pf, "http://localhost:17003")
	if v.Phase != PhaseDepsMissing {
		t.Fatalf("expected deps_missing, got %s", v.Phase)
	}
	if !v.CanInstall || v.CanLaunch {
		t.Errorf("deps_missing should be CanInstall and not CanLaunch, got install=%v launch=%v", v.CanInstall, v.CanLaunch)
	}
	if v.Headline == "" {
		t.Error("headline should be set")
	}
	if len(v.Plan) == 0 {
		t.Error("plan steps should be mapped for a fresh install")
	}
	if len(v.Preflight) != 1 || v.Preflight[0].Name != "Memory" {
		t.Errorf("preflight should be mapped, got %+v", v.Preflight)
	}
	if v.FrontendURL != "http://localhost:17003" {
		t.Errorf("frontend url not carried: %s", v.FrontendURL)
	}
}

func TestBuildStatusStackDownCanLaunch(t *testing.T) {
	state := mkState(true, true, true, detect.StateInstalled)
	v := BuildStatus(state, bootstrap.BuildPlan(state), &bootstrap.Preflight{}, "")
	if v.Phase != PhaseStackDown {
		t.Fatalf("expected stack_down, got %s", v.Phase)
	}
	if v.CanInstall || !v.CanLaunch {
		t.Errorf("stack_down should be CanLaunch and not CanInstall, got install=%v launch=%v", v.CanInstall, v.CanLaunch)
	}
	if len(v.Plan) != 0 {
		t.Errorf("a Docker-ready host should have an empty plan, got %+v", v.Plan)
	}
}

func TestBuildStatusReadyHasNoPrimaryAction(t *testing.T) {
	state := mkState(true, true, true, detect.StateRunning)
	v := BuildStatus(state, bootstrap.BuildPlan(state), &bootstrap.Preflight{}, "")
	if v.Phase != PhaseReady {
		t.Fatalf("expected ready, got %s", v.Phase)
	}
	if v.CanInstall || v.CanLaunch {
		t.Error("a ready stack needs no install/launch action")
	}
}
