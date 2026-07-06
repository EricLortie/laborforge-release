package bootstrap

import (
	"context"
	"errors"
	"testing"

	"github.com/laborforge/cli/internal/detect"
)

func TestCheckRAM(t *testing.T) {
	cases := []struct {
		mb   int64
		want Severity
	}{
		{0, SevWarn},
		{2048, SevBlock},
		{8192, SevWarn},
		{32768, SevPass},
	}
	for _, tc := range cases {
		if got := checkRAM(tc.mb).Severity; got != tc.want {
			t.Errorf("checkRAM(%d) = %s, want %s", tc.mb, got, tc.want)
		}
	}
}

func TestCheckDisk(t *testing.T) {
	cases := []struct {
		mb   int64
		want Severity
	}{
		{0, SevWarn},
		{2048, SevBlock},
		{10240, SevWarn},
		{102400, SevPass},
	}
	for _, tc := range cases {
		if got := checkDisk(tc.mb).Severity; got != tc.want {
			t.Errorf("checkDisk(%d) = %s, want %s", tc.mb, got, tc.want)
		}
	}
}

func TestCheckArch(t *testing.T) {
	if checkArch("amd64").Severity != SevPass {
		t.Error("amd64 should pass")
	}
	if checkArch("arm64").Severity != SevPass {
		t.Error("arm64 should pass")
	}
	if checkArch("").Severity != SevWarn {
		t.Error("unknown arch should warn")
	}
	if checkArch("386").Severity != SevWarn {
		t.Error("odd arch should warn")
	}
}

func TestCheckWindowsVersion(t *testing.T) {
	pf := &Preflighter{Runner: newFakeRunner().withStdout("cmd", "Microsoft Windows [Version 10.0.26200.1]")}
	if got := pf.checkWindowsVersion(context.Background()).Severity; got != SevPass {
		t.Errorf("modern build should pass, got %s", got)
	}

	old := &Preflighter{Runner: newFakeRunner().withStdout("cmd", "Microsoft Windows [Version 10.0.18000.1]")}
	if got := old.checkWindowsVersion(context.Background()).Severity; got != SevBlock {
		t.Errorf("pre-WSL2 build should block, got %s", got)
	}

	junk := &Preflighter{Runner: newFakeRunner().withStdout("cmd", "no version here")}
	if got := junk.checkWindowsVersion(context.Background()).Severity; got != SevWarn {
		t.Errorf("unparseable version should warn, got %s", got)
	}
}

func TestCheckVirtualization(t *testing.T) {
	on := &Preflighter{Runner: newFakeRunner().withStdout("powershell", "True")}
	if got := on.checkVirtualization(context.Background()).Severity; got != SevPass {
		t.Errorf("hypervisor present should pass, got %s", got)
	}
	// Anything other than a clear "true" warns (never hard-blocks).
	off := &Preflighter{Runner: newFakeRunner().withStdout("powershell", "False")}
	if got := off.checkVirtualization(context.Background()).Severity; got != SevWarn {
		t.Errorf("unconfirmed virtualization should warn, got %s", got)
	}
}

func TestCheckElevation(t *testing.T) {
	elevated := &Preflighter{Runner: newFakeRunner()}
	if got := elevated.checkElevation(context.Background()).Severity; got != SevPass {
		t.Errorf("net session success should pass, got %s", got)
	}

	f := newFakeRunner()
	f.fail["net"] = errors.New("access denied")
	notElevated := &Preflighter{Runner: f}
	if got := notElevated.checkElevation(context.Background()).Severity; got != SevBlock {
		t.Errorf("net session failure should block, got %s", got)
	}
}

func TestCheckWinget(t *testing.T) {
	if (&Preflighter{Runner: newFakeRunner()}).checkWinget().Severity != SevPass {
		t.Error("present winget should pass")
	}
	f := newFakeRunner()
	f.missing["winget"] = true
	if (&Preflighter{Runner: f}).checkWinget().Severity != SevWarn {
		t.Error("absent winget should warn")
	}
}

func TestCheckConnectivity(t *testing.T) {
	online := &Preflighter{Online: func(context.Context) bool { return true }}
	if online.checkConnectivity(context.Background()).Severity != SevPass {
		t.Error("online should pass")
	}
	offline := &Preflighter{Online: func(context.Context) bool { return false }}
	if offline.checkConnectivity(context.Background()).Severity != SevWarn {
		t.Error("offline should warn")
	}
	skipped := &Preflighter{Online: nil}
	if skipped.checkConnectivity(context.Background()).Severity != SevPass {
		t.Error("nil probe should skip as pass")
	}
}

func TestRunAggregatesBlock(t *testing.T) {
	// A clean Windows install on a too-small, non-elevated host: RAM blocks and
	// elevation blocks, so the whole preflight is blocked.
	f := newFakeRunner()
	f.fail["net"] = errors.New("not admin")
	f.stdout["cmd"] = "Microsoft Windows [Version 10.0.26200.1]"
	f.stdout["powershell"] = "True"
	pf := &Preflighter{Runner: f, Online: func(context.Context) bool { return true }}

	state := &detect.SystemState{}
	state.Hardware.Platform = "windows"
	state.Hardware.Architecture = "amd64"
	state.Hardware.TotalMemoryMB = 2048 // below the floor
	state.Hardware.DiskFreeMB = 100000

	plan := BuildPlan(state) // not installed → Windows plan with elevation + winget
	pre := pf.Run(context.Background(), state, plan)

	if !pre.Blocked {
		t.Fatalf("expected a blocked preflight, got %+v", pre.Checks)
	}
	// Elevation must have been evaluated because the plan needs it.
	if !hasCheck(pre, "Administrator") {
		t.Error("expected an elevation check for a plan that needs elevation")
	}
	if !hasCheck(pre, "winget") {
		t.Error("expected a winget check for a plan that uses winget")
	}
}

func TestRunHealthyHostPasses(t *testing.T) {
	f := newFakeRunner()
	f.stdout["cmd"] = "Microsoft Windows [Version 10.0.26200.1]"
	f.stdout["powershell"] = "True"
	pf := &Preflighter{Runner: f, Online: func(context.Context) bool { return true }}

	state := &detect.SystemState{}
	state.Hardware.Platform = "windows"
	state.Hardware.Architecture = "amd64"
	state.Hardware.TotalMemoryMB = 32768
	state.Hardware.DiskFreeMB = 200000
	// Docker already present → empty plan, so elevation/winget checks are skipped.
	state.Prerequisites = detect.PrerequisiteState{DockerInstalled: true, DockerRunning: true, ComposeAvailable: true}

	pre := pf.Run(context.Background(), state, BuildPlan(state))
	if pre.Blocked || pre.Warned {
		t.Errorf("healthy host should be clean, got %+v", pre.Checks)
	}
}

// withStdout is a tiny fluent helper for the version/virtualization tests.
func (f *fakeRunner) withStdout(name, out string) *fakeRunner {
	f.stdout[name] = out
	return f
}

func hasCheck(p *Preflight, name string) bool {
	for _, c := range p.Checks {
		if c.Name == name {
			return true
		}
	}
	return false
}
