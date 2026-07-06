package bootstrap

import (
	"context"
	"fmt"
	"strings"
	"time"
)

const (
	defaultDaemonWait  = 90 * time.Second
	defaultPollEvery   = 2 * time.Second
	defaultStepTimeout = 10 * time.Minute
)

// Executor carries out bootstrap steps against a Runner. The Runner indirection
// keeps command construction unit-testable without mutating the host.
//
// NOTE: the host-mutating paths (winget/wsl/brew install, daemon launch) are
// unit-tested for *what they dispatch* via a fake Runner, but have not been
// exercised end-to-end on a clean target. That is the manual QA gate before
// release — see docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md.
type Executor struct {
	Runner      Runner
	DaemonWait  time.Duration // bound on the "wait for daemon" poll; 0 = default
	PollEvery   time.Duration // daemon poll interval; 0 = default
	StepTimeout time.Duration // bound on install/enable steps (winget/wsl/brew); 0 = default
}

// stepTimeout bounds an install/enable step so a stalled installer or an
// unanswered elevation/interactive prompt surfaces as a clear timeout error
// instead of hanging the caller (and the GUI showing "Installing…" forever) —
// the underlying command's own context previously had no deadline at all.
func (e *Executor) stepTimeout() time.Duration {
	if e.StepTimeout > 0 {
		return e.StepTimeout
	}
	return defaultStepTimeout
}

// NewExecutor returns an Executor backed by the real host runner.
func NewExecutor() *Executor { return &Executor{Runner: DefaultRunner()} }

// Do executes a single step for the given OS, dispatching on the step's Method.
// It never elevates on its own — on Windows the caller must already be running
// elevated (the GUI shell relaunches with a UAC prompt; the CLI expects an
// elevated shell).
func (e *Executor) Do(ctx context.Context, os OS, step Step) error {
	if step.DecisionRequired {
		return fmt.Errorf("%w: %s (%s)", ErrDecisionRequired, step.Title, step.DecisionRef)
	}

	switch step.Method {
	case MethodWSLEnable:
		ctx, cancel := context.WithTimeout(ctx, e.stepTimeout())
		defer cancel()
		// Enable WSL2 without installing a distro; Docker Desktop supplies its own.
		return e.run(ctx, "wsl", "--install", "--no-distribution")

	case MethodWinget:
		if _, err := e.Runner.Look("winget"); err != nil {
			// Signed-installer fallback is a documented TODO, not silently faked.
			return fmt.Errorf("%w: winget not found, installer fallback not wired", ErrNotImplemented)
		}
		ctx, cancel := context.WithTimeout(ctx, e.stepTimeout())
		defer cancel()
		return e.run(ctx, "winget", "install", "-e", "--id", "Docker.DockerDesktop",
			"--accept-package-agreements", "--accept-source-agreements")

	case MethodBrewCask:
		ctx, cancel := context.WithTimeout(ctx, e.stepTimeout())
		defer cancel()
		return e.run(ctx, "brew", "install", "--cask", "docker")

	case MethodStartDaemon:
		return e.startDaemon(ctx, os)

	case MethodPackageMgr, MethodInstaller, MethodDMG:
		return fmt.Errorf("%w: %s (%s)", ErrNotImplemented, step.Title, step.Method)

	case MethodManual:
		return fmt.Errorf("%w: %s", ErrManualStep, step.Title)

	default:
		return fmt.Errorf("%w: unknown method %q", ErrNotImplemented, step.Method)
	}
}

// startDaemon launches the engine for the OS, then waits for it to answer.
func (e *Executor) startDaemon(ctx context.Context, os OS) error {
	switch os {
	case OSWindows:
		_ = e.try(ctx, "cmd", "/C", "start", "", "Docker Desktop")
	case OSDarwin:
		_ = e.try(ctx, "open", "-a", "Docker")
	case OSLinux:
		_ = e.try(ctx, "systemctl", "enable", "--now", "docker")
	}
	return e.waitForDaemon(ctx)
}

// waitForDaemon polls `docker info` until it succeeds or the bound elapses.
func (e *Executor) waitForDaemon(ctx context.Context) error {
	wait := e.DaemonWait
	if wait <= 0 {
		wait = defaultDaemonWait
	}
	poll := e.PollEvery
	if poll <= 0 {
		poll = defaultPollEvery
	}

	deadline, cancel := context.WithTimeout(ctx, wait)
	defer cancel()
	for {
		if _, err := e.Runner.Run(deadline, "docker", "info"); err == nil {
			return nil
		}
		select {
		case <-deadline.Done():
			return fmt.Errorf("docker daemon did not become ready within %s", wait)
		case <-time.After(poll):
		}
	}
}

// run executes a command and wraps any failure with its output.
func (e *Executor) run(ctx context.Context, name string, args ...string) error {
	out, err := e.Runner.Run(ctx, name, args...)
	if err != nil {
		return fmt.Errorf("%s: %w: %s", name, err, strings.TrimSpace(string(out)))
	}
	return nil
}

// try runs a command best-effort, discarding output (used for launches whose
// failure is non-fatal because waitForDaemon is the real readiness gate).
func (e *Executor) try(ctx context.Context, name string, args ...string) error {
	_, err := e.Runner.Run(ctx, name, args...)
	return err
}
