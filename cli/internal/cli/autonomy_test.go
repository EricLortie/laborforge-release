package cli

import (
	"strings"
	"testing"
)

func TestAutonomyDockerArgsCarryInputsViaEnv(t *testing.T) {
	args := autonomyDockerArgs("laborforge-dev-api-1", "pause", true, "", false /*keepChat*/, false, "low power")
	joined := strings.Join(args, "\x00")
	// Operator inputs ride -e env vars; they are never interpolated into the
	// Python snippet (no shell/eval injection surface).
	for _, want := range []string{
		"LF_AC_ACTION=pause", "LF_AC_PLATFORM=1", "LF_AC_KEEPCHAT=0",
		"LF_AC_FORCE=0", "LF_AC_REASON=low power", "LF_AC_SLUG=",
	} {
		if !strings.Contains(joined, want) {
			t.Errorf("missing env arg %q in %v", want, args)
		}
	}
	// Tail is the fixed `python -c <snippet>`; the snippet calls the setter and
	// is constant (built from no inputs).
	if len(args) < 4 || args[len(args)-3] != "python" || args[len(args)-2] != "-c" {
		t.Fatalf("expected ... python -c <snippet>, got %v", args)
	}
	if !strings.Contains(args[len(args)-1], "control.pause_activity") {
		t.Error("snippet should call the operator setter")
	}
	if args[0] != "exec" {
		t.Errorf("expected docker exec, got %q", args[0])
	}
}

func TestAuditDockerArgsCarryScopeViaEnv(t *testing.T) {
	args := auditDockerArgs("laborforge-dev-api-1", "7", "scheduled,paused")
	joined := strings.Join(args, "\x00")
	// Scope + statuses ride -e env vars; never interpolated into the snippet.
	for _, want := range []string{
		"LF_AUDIT_ECO=7", "LF_AUDIT_STATUSES=scheduled,paused",
	} {
		if !strings.Contains(joined, want) {
			t.Errorf("missing env arg %q in %v", want, args)
		}
	}
	// Tail is the fixed `python -c <snippet>`; the snippet builds the audit.
	if len(args) < 4 || args[len(args)-3] != "python" || args[len(args)-2] != "-c" {
		t.Fatalf("expected ... python -c <snippet>, got %v", args)
	}
	if !strings.Contains(args[len(args)-1], "AutonomyAuditService") {
		t.Error("snippet should call AutonomyAuditService")
	}
	if args[0] != "exec" {
		t.Errorf("expected docker exec, got %q", args[0])
	}
}

// A platform-wide audit passes an empty ecosystem env value (eco_id -> None).
func TestAuditDockerArgsPlatformWideEmptyEco(t *testing.T) {
	args := auditDockerArgs("api", "", "")
	if !strings.Contains(strings.Join(args, "\x00"), "LF_AUDIT_ECO=") {
		t.Error("platform-wide audit should still set an (empty) LF_AUDIT_ECO env")
	}
}

// The systemwide trigger snippet takes no operator inputs (fixed constant) and
// drives the autonomy-moment enqueue path for every active ecosystem.
func TestTriggerDockerArgsAreFixedAndDriveAutonomyMoment(t *testing.T) {
	args := triggerDockerArgs("laborforge-dev-api-1")
	if args[0] != "exec" {
		t.Errorf("expected docker exec, got %q", args[0])
	}
	if args[len(args)-4] != "laborforge-dev-api-1" {
		t.Errorf("expected target container before python -c, got %v", args)
	}
	if args[len(args)-3] != "python" || args[len(args)-2] != "-c" {
		t.Fatalf("expected ... python -c <snippet>, got %v", args)
	}
	snippet := args[len(args)-1]
	for _, want := range []string{
		"agent_autonomy_moment",
		"_enqueue_scheduler_task_immediately",
		"sync_autonomy_tasks_for_ecosystem",
		"is_active", // only active ecosystems are bumped
	} {
		if !strings.Contains(snippet, want) {
			t.Errorf("trigger snippet should reference %q", want)
		}
	}
	// No LF_* operator inputs — nothing interpolated, no injection surface.
	if strings.Contains(strings.Join(args, "\x00"), "LF_AC_") {
		t.Error("trigger takes no operator inputs; should carry no LF_AC_* env")
	}
}

// The converge snippet carries its one boolean (force) via env and drives the
// launch-convergence advance/complete path.
func TestConvergeDockerArgsCarryForceViaEnv(t *testing.T) {
	args := convergeDockerArgs("laborforge-dev-api-1", true)
	if !strings.Contains(strings.Join(args, "\x00"), "LF_CONVERGE_FORCE=1") {
		t.Errorf("force should ride LF_CONVERGE_FORCE=1, got %v", args)
	}
	if !strings.Contains(strings.Join(convergeDockerArgs("api", false), "\x00"), "LF_CONVERGE_FORCE=0") {
		t.Error("default should set LF_CONVERGE_FORCE=0")
	}
	if args[len(args)-3] != "python" || args[len(args)-2] != "-c" {
		t.Fatalf("expected ... python -c <snippet>, got %v", args)
	}
	snippet := args[len(args)-1]
	for _, want := range []string{
		"advance_launch_convergence",
		"_complete_convergence_state",
		"get_platform_convergence_phase",
	} {
		if !strings.Contains(snippet, want) {
			t.Errorf("converge snippet should reference %q", want)
		}
	}
}

func TestScopeForDefaultsToPlatform(t *testing.T) {
	if !scopeFor(false, "") {
		t.Error("no ecosystem named should default to platform-wide")
	}
	if scopeFor(false, "brand") {
		t.Error("an explicit ecosystem must scope to that ecosystem, not platform-wide")
	}
}
