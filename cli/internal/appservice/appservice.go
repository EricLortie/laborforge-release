// Package appservice is the GUI-agnostic backend that the desktop shell (Wails)
// binds. It combines detect + bootstrap + preflight + diskcleanup into
// JSON-serializable view-models and a single lifecycle Phase, so the GUI is a
// thin renderer and the same contract is unit-tested without a window or a
// running stack. See docs/plans/DESKTOP_APP_AND_DEPENDENCY_BOOTSTRAP.md.
package appservice

import (
	"context"

	"github.com/laborforge/cli/internal/bootstrap"
	"github.com/laborforge/cli/internal/detect"
	"github.com/laborforge/cli/internal/diskcleanup"
)

// Phase is the single lifecycle state the GUI renders and branches its primary
// action on. It mirrors the state machine in the design doc.
type Phase string

const (
	PhaseUnknown        Phase = "unknown"
	PhaseBlocked        Phase = "blocked"         // preflight blocks dependency install
	PhaseDepsMissing    Phase = "deps_missing"    // Docker absent / not running / no compose
	PhaseDockerStarting Phase = "docker_starting" // Docker installed but daemon slow to answer (alive, verifying)
	PhaseStackDown      Phase = "stack_down"      // Docker ready, LaborForge stack not up
	PhaseUnseeded       Phase = "unseeded"        // stack up, platform not bootstrapped
	PhaseReady          Phase = "ready"           // stack healthy and seeded
	PhaseDegraded       Phase = "degraded"        // stack up but unhealthy
)

// Service is the object the Wails app binds. Construct with New(); its methods
// return view-models the frontend renders directly.
type Service struct {
	runner      bootstrap.Runner
	apiURL      string        // local API origin (server-side fetches)
	frontendURL string        // local frontend origin ("Open site")
	ops         opTracker     // current/last streamed op (reset/bootstrap/smoke/rebuild/pull/update/tuning)
	excl        exclusiveGate // serializes mutating journeys (see exclusive.go)
	// streamRunner is the seam for line-streamed subprocess calls (StartStack's
	// `docker compose up`), separate from runner because bootstrap.Runner is
	// batch-only (no live callback). Defaults to the real streamCommand in New();
	// tests inject a fake so they never shell out to a real docker binary.
	streamRunner func(ctx context.Context, name string, args []string, emit func(string)) (string, error)
}

// New wires the real host runner and resolves the local stack endpoints once
// (see endpoints.go for the single source + env overrides).
func New() *Service {
	return &Service{
		runner:       bootstrap.DefaultRunner(),
		apiURL:       resolveAPIURL(),
		frontendURL:  resolveFrontendURL(),
		streamRunner: streamCommand,
	}
}

// stream dispatches to streamRunner, falling back to the real streamCommand
// for a Service constructed as a literal without one (only expected in tests
// that don't touch a streaming call at all; any that do must set the field).
func (s *Service) stream(ctx context.Context, name string, args []string, emit func(string)) (string, error) {
	if s.streamRunner != nil {
		return s.streamRunner(ctx, name, args, emit)
	}
	return streamCommand(ctx, name, args, emit)
}

// Status inspects the host (detect → plan → preflight) and returns the current
// lifecycle view. Safe to call regardless of whether the stack is healthy.
func (s *Service) Status(ctx context.Context) (*StatusView, error) {
	state := detect.NewDetector().DetectForLocalInstall()
	plan := bootstrap.BuildPlan(state)
	pre := bootstrap.NewPreflighter().Run(ctx, state, plan)
	v := BuildStatus(state, plan, pre, s.frontendURL)
	s.probeSetupIfReady(ctx, v)
	return v, nil
}

// Disk returns the disk-usage view (the same data as `lf cleanup`).
func (s *Service) Disk(ctx context.Context) (*DiskView, error) {
	rep, err := diskcleanup.GenerateReport(ctx, s.runner)
	if err != nil {
		return nil, err
	}
	return BuildDisk(rep), nil
}
