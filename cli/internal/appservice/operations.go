package appservice

import (
	"context"
	"strings"
)

// runLF runs an `lf` subcommand and returns its combined output. This is the
// shared shell-out behind the Console's operator actions (Doctor / Backup /
// RecoverSeeding / Autonomy …) — the same single-source path as RunReset and
// TriggerAutonomy, so the GUI drives the exact CLI a script would and the logic
// stays tested once, in the CLI. Best-effort: a missing binary or a non-zero
// exit returns the captured output alongside the error so the caller can show it.
func (s *Service) runLF(ctx context.Context, args ...string) (string, error) {
	cmd, err := s.lfCommand(ctx, args...)
	if err != nil {
		return "", err
	}
	out, err := cmd.CombinedOutput()
	return strings.TrimSpace(string(out)), err
}

// Doctor runs the prerequisite/diagnostic check (`lf doctor`): Docker, compose,
// container status, API/frontend health, config files, Postgres RLS roles.
func (s *Service) Doctor(ctx context.Context) (string, error) {
	return s.runLF(ctx, "doctor")
}

// RecoverSeeding retries LLM-dependent seeding steps skipped during a prior reset
// (`lf recover`) — branding / avatars / bootstrap that failed on credit or
// provider errors. Distinct from RecoverDegradations, which clears degradation
// states; this re-runs *seed* work after you fix provider config/credits.
func (s *Service) RecoverSeeding(ctx context.Context) (string, error) {
	return s.runLF(ctx, "recover")
}

// Backup creates a compressed archive of db + config + uploads + vector data
// (`lf backup`). Can take a while on a large stack; the caller shows progress.
// Exclusive: backing up mid-reset/rebuild would archive a half-built stack.
func (s *Service) Backup(ctx context.Context) (string, error) {
	release, err := s.excl.begin("a backup")
	if err != nil {
		return "", err
	}
	defer release()
	return s.runLF(ctx, "backup")
}

// AutonomyPause puts the platform into low-autonomy / low-power mode
// (`lf autonomy pause`). full also pauses interactive chat (a full stop, not
// just ambient/scheduled work).
func (s *Service) AutonomyPause(ctx context.Context, full bool) (string, error) {
	args := []string{"autonomy", "pause"}
	if full {
		args = append(args, "--full")
	}
	return s.runLF(ctx, args...)
}

// AutonomyResume clears an operator autonomy pause (`lf autonomy resume`).
func (s *Service) AutonomyResume(ctx context.Context) (string, error) {
	return s.runLF(ctx, "autonomy", "resume")
}

// Converge advances launch convergence so deferred work can flow
// (`lf autonomy converge`); force completes it immediately — the lean/local
// escape hatch when a content gate (e.g. summary_pct) will never be met.
func (s *Service) Converge(ctx context.Context, force bool) (string, error) {
	args := []string{"autonomy", "converge"}
	if force {
		args = append(args, "--force")
	}
	return s.runLF(ctx, args...)
}
