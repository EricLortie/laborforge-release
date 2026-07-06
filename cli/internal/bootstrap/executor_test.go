package bootstrap

import (
	"context"
	"errors"
	"fmt"
	"strings"
	"testing"
	"time"
)

// fakeRunner records dispatched commands and returns scripted results, so we can
// assert what an executor *would* run without touching the host.
type fakeRunner struct {
	calls   [][]string        // each entry is name + args
	missing map[string]bool   // commands reported absent by Look
	fail    map[string]error  // error to return when a command name is run
	stdout  map[string]string // scripted stdout per command name
}

func newFakeRunner() *fakeRunner {
	return &fakeRunner{missing: map[string]bool{}, fail: map[string]error{}, stdout: map[string]string{}}
}

func (f *fakeRunner) Look(name string) (string, error) {
	if f.missing[name] {
		return "", fmt.Errorf("not found: %s", name)
	}
	return "/usr/bin/" + name, nil
}

func (f *fakeRunner) Run(_ context.Context, name string, args ...string) ([]byte, error) {
	f.calls = append(f.calls, append([]string{name}, args...))
	out := []byte("ok")
	if s, ok := f.stdout[name]; ok {
		out = []byte(s)
	}
	if err := f.fail[name]; err != nil {
		return out, err
	}
	return out, nil
}

func (f *fakeRunner) lastCall() []string {
	if len(f.calls) == 0 {
		return nil
	}
	return f.calls[len(f.calls)-1]
}

func joined(call []string) string { return strings.Join(call, " ") }

func TestExecuteDispatchesWinget(t *testing.T) {
	f := newFakeRunner()
	e := &Executor{Runner: f}
	step := Step{ID: StepInstallDocker, Method: MethodWinget}
	if err := e.Do(context.Background(), OSWindows, step); err != nil {
		t.Fatalf("Do: %v", err)
	}
	got := joined(f.lastCall())
	for _, want := range []string{"winget", "install", "Docker.DockerDesktop"} {
		if !strings.Contains(got, want) {
			t.Errorf("winget dispatch missing %q: %s", want, got)
		}
	}
}

func TestExecuteWingetMissingFallsToNotImplemented(t *testing.T) {
	f := newFakeRunner()
	f.missing["winget"] = true
	e := &Executor{Runner: f}
	err := e.Do(context.Background(), OSWindows, Step{Method: MethodWinget})
	if !errors.Is(err, ErrNotImplemented) {
		t.Errorf("absent winget: got %v, want ErrNotImplemented", err)
	}
	if len(f.calls) != 0 {
		t.Errorf("should not have run anything when winget is absent, ran %v", f.calls)
	}
}

func TestExecuteDispatchesWSLEnable(t *testing.T) {
	f := newFakeRunner()
	e := &Executor{Runner: f}
	if err := e.Do(context.Background(), OSWindows, Step{Method: MethodWSLEnable}); err != nil {
		t.Fatalf("Do: %v", err)
	}
	got := joined(f.lastCall())
	if !strings.Contains(got, "wsl") || !strings.Contains(got, "--install") {
		t.Errorf("wsl dispatch wrong: %s", got)
	}
}

func TestExecuteDispatchesBrewCask(t *testing.T) {
	f := newFakeRunner()
	e := &Executor{Runner: f}
	if err := e.Do(context.Background(), OSDarwin, Step{Method: MethodBrewCask}); err != nil {
		t.Fatalf("Do: %v", err)
	}
	if got := joined(f.lastCall()); !strings.Contains(got, "brew") || !strings.Contains(got, "--cask") {
		t.Errorf("brew dispatch wrong: %s", got)
	}
}

func TestExecuteStartDaemonWaitsForDocker(t *testing.T) {
	f := newFakeRunner() // docker info returns ok immediately
	e := &Executor{Runner: f, DaemonWait: time.Second, PollEvery: time.Millisecond}
	if err := e.Do(context.Background(), OSWindows, Step{Method: MethodStartDaemon}); err != nil {
		t.Fatalf("Do: %v", err)
	}
	// Last call should be the readiness probe.
	if got := joined(f.lastCall()); !strings.Contains(got, "docker info") {
		t.Errorf("expected a `docker info` readiness probe, got %s", got)
	}
}

func TestExecuteStartDaemonTimesOut(t *testing.T) {
	f := newFakeRunner()
	f.fail["docker"] = errors.New("daemon down") // never becomes ready
	e := &Executor{Runner: f, DaemonWait: 30 * time.Millisecond, PollEvery: 5 * time.Millisecond}
	err := e.Do(context.Background(), OSLinux, Step{Method: MethodStartDaemon})
	if err == nil || !strings.Contains(err.Error(), "did not become ready") {
		t.Errorf("expected daemon timeout, got %v", err)
	}
}

// blockingRunner ignores scripted results and hangs until its context is
// cancelled — simulating a stalled installer (an unanswered elevation prompt,
// an interactive "already installed" question `--force` doesn't cover, a
// stuck network fetch) that would otherwise block Do() forever.
type blockingRunner struct{ lookOK bool }

func (b blockingRunner) Look(name string) (string, error) {
	if b.lookOK {
		return "/usr/bin/" + name, nil
	}
	return "", fmt.Errorf("not found: %s", name)
}

func (blockingRunner) Run(ctx context.Context, _ string, _ ...string) ([]byte, error) {
	<-ctx.Done()
	return nil, ctx.Err()
}

func TestExecuteWingetStepTimesOutInsteadOfHanging(t *testing.T) {
	e := &Executor{Runner: blockingRunner{lookOK: true}, StepTimeout: 20 * time.Millisecond}
	err := e.Do(context.Background(), OSWindows, Step{Method: MethodWinget})
	if err == nil {
		t.Fatal("expected a timeout error, got nil")
	}
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Errorf("expected context.DeadlineExceeded, got %v", err)
	}
}

func TestExecuteWSLEnableStepTimesOutInsteadOfHanging(t *testing.T) {
	e := &Executor{Runner: blockingRunner{lookOK: true}, StepTimeout: 20 * time.Millisecond}
	err := e.Do(context.Background(), OSWindows, Step{Method: MethodWSLEnable})
	if !errors.Is(err, context.DeadlineExceeded) {
		t.Errorf("expected context.DeadlineExceeded, got %v", err)
	}
}

func TestExecuteManualStep(t *testing.T) {
	e := &Executor{Runner: newFakeRunner()}
	err := e.Do(context.Background(), OSUnknown, Step{Method: MethodManual})
	if !errors.Is(err, ErrManualStep) {
		t.Errorf("manual step: got %v, want ErrManualStep", err)
	}
}

func TestExecuteRefusesDecisionGated(t *testing.T) {
	e := &Executor{Runner: newFakeRunner()}
	err := e.Do(context.Background(), OSWindows, Step{Method: MethodWinget, DecisionRequired: true, DecisionRef: "Q9"})
	if !errors.Is(err, ErrDecisionRequired) {
		t.Errorf("decision-gated step should be refused defensively, got %v", err)
	}
}

func TestExecuteSurfacesCommandFailure(t *testing.T) {
	f := newFakeRunner()
	f.fail["winget"] = errors.New("exit 1")
	e := &Executor{Runner: f}
	err := e.Do(context.Background(), OSWindows, Step{Method: MethodWinget})
	if err == nil || !strings.Contains(err.Error(), "winget") {
		t.Errorf("expected wrapped winget failure, got %v", err)
	}
}
