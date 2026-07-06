package bootstrap

import (
	"testing"

	"github.com/laborforge/cli/internal/detect"
)

func TestResolveOS(t *testing.T) {
	cases := map[string]OS{
		"windows": OSWindows,
		"Windows": OSWindows,
		"darwin":  OSDarwin,
		"macos":   OSDarwin,
		"linux":   OSLinux,
		"plan9":   OSUnknown,
	}
	for in, want := range cases {
		if got := ResolveOS(in); got != want {
			t.Errorf("ResolveOS(%q) = %q, want %q", in, got, want)
		}
	}
	// Empty falls back to the runtime; it must resolve to a real, non-unknown OS
	// on any platform the test suite runs on.
	if got := ResolveOS(""); got == OSUnknown {
		t.Errorf("ResolveOS(\"\") fell back to unknown; want a concrete runtime OS")
	}
}

func TestPlanAlreadyMet(t *testing.T) {
	p := planForOS(OSWindows, detect.PrerequisiteState{
		DockerInstalled:  true,
		DockerRunning:    true,
		ComposeAvailable: true,
	})
	if !p.AlreadyMet {
		t.Fatalf("expected AlreadyMet")
	}
	if len(p.Steps) != 0 {
		t.Fatalf("expected 0 steps when already met, got %d", len(p.Steps))
	}
	if p.NeedsDecision() || p.NeedsReboot() {
		t.Errorf("a met plan should need neither decision nor reboot")
	}
}

func TestPlanInstalledNotRunning(t *testing.T) {
	for _, os := range []OS{OSWindows, OSDarwin, OSLinux} {
		p := planForOS(os, detect.PrerequisiteState{
			DockerInstalled:  true,
			DockerRunning:    false,
			ComposeAvailable: true,
		})
		if p.AlreadyMet {
			t.Errorf("%s: not running should not be AlreadyMet", os)
		}
		if len(p.Steps) != 1 || p.Steps[0].ID != StepStartDocker {
			t.Fatalf("%s: expected single start-docker step, got %+v", os, p.Steps)
		}
		// Starting an already-installed daemon is decision-free and never reboots.
		if p.NeedsDecision() || p.NeedsReboot() || p.NeedsElevation() {
			t.Errorf("%s: starting an installed daemon should be unguarded", os)
		}
	}
}

func TestPlanComposeMissingDoesNotReinstall(t *testing.T) {
	// Docker installed + running but Compose v2 absent must NOT fall through to a
	// full engine reinstall (regression guard).
	prereq := detect.PrerequisiteState{DockerInstalled: true, DockerRunning: true, ComposeAvailable: false}

	// Linux: install just the Compose plugin.
	lin := planForOS(OSLinux, prereq)
	if lin.AlreadyMet {
		t.Error("compose-missing should not be AlreadyMet")
	}
	if len(lin.Steps) != 1 || lin.Steps[0].ID != StepInstallCompose {
		t.Fatalf("linux: expected a single install-compose step, got %+v", lin.Steps)
	}
	for _, s := range lin.Steps {
		if s.ID == StepInstallDocker || s.ID == StepEnableWSL2 {
			t.Errorf("linux: must not reinstall the engine, got step %q", s.ID)
		}
	}

	// Windows/macOS: Docker Desktop bundles Compose, so this is a repair, blocked.
	win := planForOS(OSWindows, prereq)
	if !win.Blocked {
		t.Error("windows compose-missing should be Blocked (repair Docker Desktop)")
	}
	if len(win.Steps) != 1 || win.Steps[0].ID != StepInstallCompose {
		t.Fatalf("windows: expected a single repair step, got %+v", win.Steps)
	}
	if win.Steps[0].ID == StepInstallDocker {
		t.Error("windows: must not reinstall Docker Desktop wholesale")
	}
}

func TestPlanWindowsNotInstalled(t *testing.T) {
	p := planForOS(OSWindows, detect.PrerequisiteState{})
	wantIDs := []StepID{StepEnableWSL2, StepInstallDocker, StepStartDocker}
	if len(p.Steps) != len(wantIDs) {
		t.Fatalf("expected %d steps, got %d", len(wantIDs), len(p.Steps))
	}
	for i, id := range wantIDs {
		if p.Steps[i].ID != id {
			t.Errorf("step %d = %q, want %q", i, p.Steps[i].ID, id)
		}
	}
	if !p.NeedsReboot() {
		t.Errorf("Windows clean install should flag a possible reboot (WSL2)")
	}
	if !p.NeedsElevation() {
		t.Errorf("Windows clean install should require elevation")
	}
	// Q1 is resolved (Docker Desktop via winget), so no step is decision-gated.
	if p.NeedsDecision() {
		t.Errorf("Windows plan should no longer be gated on an open decision")
	}
	if p.Steps[1].ID != StepInstallDocker || p.Steps[1].Method != MethodWinget {
		t.Errorf("install step should use winget (Docker Desktop), got %+v", p.Steps[1])
	}
	// The WSL2 step is the one that reboots and elevates.
	if p.Steps[0].ID != StepEnableWSL2 || !p.Steps[0].MayReboot {
		t.Errorf("first step should be a rebooting WSL2 enable, got %+v", p.Steps[0])
	}
}

func TestPlanDarwinNotInstalled(t *testing.T) {
	p := planForOS(OSDarwin, detect.PrerequisiteState{})
	if len(p.Steps) != 2 {
		t.Fatalf("expected 2 steps on darwin, got %d", len(p.Steps))
	}
	if p.NeedsReboot() {
		t.Errorf("darwin install should not require a reboot")
	}
	if p.NeedsDecision() {
		t.Errorf("darwin plan should no longer be gated on an open decision")
	}
}

func TestPlanLinuxNotInstalled(t *testing.T) {
	p := planForOS(OSLinux, detect.PrerequisiteState{})
	if len(p.Steps) != 2 || p.Steps[0].ID != StepInstallDocker {
		t.Fatalf("unexpected linux plan: %+v", p.Steps)
	}
	if !p.Steps[0].NeedsElevation {
		t.Errorf("linux package install should require elevation")
	}
}

func TestPlanUnknownOSBlocked(t *testing.T) {
	p := planForOS(OSUnknown, detect.PrerequisiteState{})
	if !p.Blocked {
		t.Errorf("unknown OS with no Docker should be Blocked")
	}
	if len(p.Steps) != 1 || p.Steps[0].Method != MethodManual {
		t.Fatalf("expected a single manual step, got %+v", p.Steps)
	}
}

func TestBuildPlanUsesDetectedPlatform(t *testing.T) {
	// BuildPlan must route on the detected platform string, not the host runtime.
	state := &detect.SystemState{}
	state.Hardware.Platform = "windows"
	state.Prerequisites = detect.PrerequisiteState{}
	p := BuildPlan(state)
	if p.OS != OSWindows {
		t.Fatalf("BuildPlan ignored detected platform: got %q", p.OS)
	}
	if p.Steps[0].ID != StepEnableWSL2 {
		t.Errorf("expected Windows plan from detected platform, got %+v", p.Steps)
	}
}
