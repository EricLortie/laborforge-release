package appservice

import (
	"context"

	"github.com/laborforge/cli/internal/bootstrap"
	"github.com/laborforge/cli/internal/detect"
)

// BootstrapResult summarizes a bootstrap run for the GUI.
type BootstrapResult string

const (
	BootstrapReady    BootstrapResult = "ready"   // Docker already present
	BootstrapBlocked  BootstrapResult = "blocked" // preflight blocks install
	BootstrapReboot   BootstrapResult = "reboot"  // paused for a restart
	BootstrapDone     BootstrapResult = "done"    // completed; Docker ready
	BootstrapError    BootstrapResult = "error"   // a step failed
	BootstrapNoAction BootstrapResult = "no-op"   // nothing to do
)

// RunBootstrap installs/starts Docker per the plan, reporting progress through
// emit (one line per event). It is safe on a configured host: an already-ready
// Docker short-circuits to BootstrapReady and mutates nothing. emit keeps this
// package GUI-agnostic — the caller turns lines into Wails events.
func (s *Service) RunBootstrap(ctx context.Context, emit func(string)) (BootstrapResult, error) {
	release, err := s.excl.begin("a Docker install")
	if err != nil {
		return BootstrapError, err
	}
	defer release()
	rec := s.ops.start("bootstrap", "Install Docker")
	log := func(l string) { rec(l); emit(l) }
	res, err := s.runBootstrap(ctx, log)
	s.ops.finish(err == nil && res != BootstrapBlocked && res != BootstrapError)
	return res, err
}

// runBootstrap is the unguarded core of the Docker install journey.
func (s *Service) runBootstrap(ctx context.Context, emit func(string)) (BootstrapResult, error) {
	state := detect.NewDetector().DetectForLocalInstall()
	plan := bootstrap.BuildPlan(state)

	if plan.AlreadyMet {
		emit("Docker is installed and running — nothing to install.")
		return BootstrapReady, nil
	}

	pre := bootstrap.NewPreflighter().Run(ctx, state, plan)
	if pre.Blocked {
		emit("System requirements aren't met:")
		for _, c := range pre.Checks {
			if c.Severity == bootstrap.SevBlock {
				emit("  - " + c.Name + ": " + c.Detail)
				if c.Fix != "" {
					emit("    " + c.Fix)
				}
			}
		}
		return BootstrapBlocked, nil
	}

	ex := bootstrap.NewExecutor()
	resumePath, _ := bootstrap.DefaultResumePath()
	resume, _ := bootstrap.LoadResume(resumePath)

	for _, step := range plan.Steps {
		if resume.IsDone(step.ID) {
			emit("✓ " + step.Title + " (already done)")
			continue
		}
		emit("→ " + step.Title + " …")
		if err := ex.Do(ctx, plan.OS, step); err != nil {
			emit("✗ " + step.Title + ": " + err.Error())
			saveResume(resumePath, resume, emit)
			return BootstrapError, err
		}
		resume.OS = plan.OS
		resume.Mark(step.ID)
		saveResume(resumePath, resume, emit)
		if step.MayReboot {
			emit("This step may require a restart. Reboot, then run Install again — it resumes.")
			return BootstrapReboot, nil
		}
	}

	_ = bootstrap.ClearResume(resumePath)
	emit("Docker is ready.")
	return BootstrapDone, nil
}

// saveResume persists the bootstrap resume state, surfacing (not swallowing) a
// write failure — a lost resume file means a reboot-resume re-runs completed
// installer steps, which the operator should know about.
func saveResume(path string, r *bootstrap.ResumeState, emit func(string)) {
	if err := bootstrap.SaveResume(path, r); err != nil {
		emit("Warning: could not save install progress (" + err.Error() + ") — a resumed install may repeat completed steps.")
	}
}
