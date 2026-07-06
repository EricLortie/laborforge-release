// Package database provides database management tools for the LaborForge CLI.
package database

import (
	"bytes"
	"fmt"
	"os"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// Container-name resolvers.  Use functions instead of constants so the
// compose context (and any LABORFORGE_ROOT override) gets a fresh read
// at every callsite — prod project names like “laborforge-prod-api-1“
// resolve correctly when the operator points the CLI at a prod
// checkout.  Falls back to “laborforge-dev-<svc>-1“ when compose
// can't be located, which is the historical default.
func apiContainer() string {
	return compose.DefaultContainerName("api")
}

func postgresContainer() string {
	return compose.DefaultContainerName("postgres")
}

// Heavy-write services that hold long-lived connections / open transactions
// and will deadlock against ACCESS EXCLUSIVE locks on DROP/ALTER TABLE.
// Stopping them for the duration of the migration is the most reliable way
// to let DDL acquire its lock without timing out.
var heavyWriteServices = []string{"worker", "worker-low", "celery-beat"}

// MigrateTool runs database migrations
type MigrateTool struct{}

func (t *MigrateTool) Name() string { return "db_migrate" }

func (t *MigrateTool) Description() string {
	return "Run database migrations for LaborForge"
}

func (t *MigrateTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"action": map[string]any{
				"type": "string",
				"description": "Migration action: upgrade (apply), downgrade, " +
					"current (status), history, safe_upgrade (apply with " +
					"worker stop + connection-terminate to avoid AccessExclusiveLock " +
					"contention on DROP/ALTER TABLE)",
				"enum": []string{
					"upgrade", "downgrade", "current", "history", "safe_upgrade",
				},
				"default": "upgrade",
			},
			"revision": map[string]any{
				"type":        "string",
				"description": "Target revision (default: head for upgrade, -1 for downgrade)",
			},
		},
	}
}

func (t *MigrateTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDatabase,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *MigrateTool) Execute(args map[string]any) (*tools.Result, error) {
	action, _ := args["action"].(string)
	if action == "" {
		action = "upgrade"
	}
	revision, _ := args["revision"].(string)

	// safe_upgrade has a fundamentally different shape (it orchestrates
	// compose stop/start + connection termination around the alembic
	// call). Handle it on its own path.
	if action == "safe_upgrade" {
		return executeSafeUpgrade(revision)
	}

	var alembicArgs []string
	switch action {
	case "upgrade":
		if revision == "" {
			revision = "head"
		}
		alembicArgs = []string{"alembic", "upgrade", revision}
	case "downgrade":
		if revision == "" {
			revision = "-1"
		}
		alembicArgs = []string{"alembic", "downgrade", revision}
	case "current":
		alembicArgs = []string{"alembic", "current"}
	case "history":
		alembicArgs = []string{"alembic", "history", "--verbose", "-r", "-5:"}
	default:
		return &tools.Result{
			Success: false,
			Error:   "Unknown action: " + action,
		}, nil
	}

	dockerArgs := append([]string{"exec", apiContainer()}, alembicArgs...)
	cmd := executil.Command("docker", dockerArgs...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr

	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Migration failed: " + err.Error(),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: "Migration " + action + " completed successfully",
		Data: map[string]any{
			"action":   action,
			"revision": revision,
		},
	}, nil
}

// executeSafeUpgrade runs `alembic upgrade head` with surrounding service
// management to avoid AccessExclusiveLock contention. The recipe:
//
//  1. Check if migrations are already at head; if so, skip everything.
//  2. Stop worker / worker-low / celery-beat via docker compose. These
//     services own the long-lived sessions that most often hold the
//     transactions that block DDL.
//  3. Terminate any remaining laborforge_app sessions via
//     pg_terminate_backend(). The api container itself doesn't need to
//     stop -- its pool will reconnect within milliseconds; killing the
//     connections is enough to release the AccessShareLock that blocks
//     DROP TABLE.
//  4. Run `alembic upgrade head` against the api container.
//  5. Restart the stopped services (best-effort: if migration succeeded
//     but restart fails, the user still gets a non-zero result so they
//     can retry).
//
// Documented as the next-PR fix in the convergence series; see the
// "DROP TABLE agent_scheduled_tasks" debugging session.
func executeSafeUpgrade(revision string) (*tools.Result, error) {
	if revision == "" {
		revision = "head"
	}

	// Step 1: detect whether anything is actually pending. Saves the
	// stop/start churn when invoked routinely (e.g. by `lf install`
	// after a fresh boot, when the DB is already current).
	pending, currentRev, headRev, err := checkPending()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to check migration status: " + err.Error(),
		}, nil
	}
	if !pending {
		// Print directly to stdout so the operator sees the no-op
		// regardless of how the calling code surfaces ``Result.Message``.
		// Some callers print Message, others don't; this guarantees the
		// "nothing to do" outcome is never silent.
		msg := fmt.Sprintf(
			"Already at head (%s); no migrations to apply.", currentRev,
		)
		fmt.Println(msg)
		return &tools.Result{
			Success: true,
			Message: msg,
			Data: map[string]any{
				"action":     "safe_upgrade",
				"applied":    false,
				"current":    currentRev,
				"head":       headRev,
				"stopped":    []string{},
				"terminated": 0,
			},
		}, nil
	}

	fmt.Printf(
		"Pending migrations detected (%s -> %s). Running safe upgrade...\n",
		currentRev, headRev,
	)

	// Take an advisory lock so two simultaneous safe_upgrade calls
	// queue rather than racing (and possibly deadlocking each other on
	// the access-exclusive lock attempts later).  ``pg_try_advisory_lock``
	// is non-blocking — we fail fast with a clear message if another
	// safe_upgrade is already in flight rather than wait indefinitely.
	//
	// The lock key (4242) is arbitrary but stable across processes;
	// pg_advisory_lock is keyed by int64 and the matching unlock at the
	// end of this function releases the same key.
	const advisoryLockKey = 4242
	got, lockErr := tryAcquireAdvisoryLock(advisoryLockKey)
	if lockErr != nil {
		// Best-effort: log + continue.  A failure to acquire the lock
		// shouldn't block a migration that would have succeeded anyway
		// (e.g. if postgres became briefly unreachable between
		// checkPending and here).
		fmt.Printf(
			"  Warning: could not acquire safe_upgrade advisory lock (%v); proceeding without serialization\n",
			lockErr,
		)
	} else if !got {
		return &tools.Result{
			Success: false,
			Error: "another safe_upgrade is already running against this database " +
				"(advisory lock " + fmt.Sprintf("%d", advisoryLockKey) + " held). " +
				"Wait for it to finish, then retry.",
		}, nil
	} else {
		// Make sure we release on every exit path below.  The named
		// return + defer pattern is overkill here; a plain defer of an
		// inline closure is enough.
		defer releaseAdvisoryLock(advisoryLockKey)
	}

	// Step 2: stop the heavy-write services so they're not holding
	// open transactions. Best-effort -- if compose isn't available we
	// still try to migrate (the connection terminate below covers the
	// common case anyway).
	ctx, ctxErr := compose.NewContext("", compose.EnvDev)
	stoppedServices := []string{}
	if ctxErr == nil {
		fmt.Printf("Stopping %s...\n", strings.Join(heavyWriteServices, ", "))
		if err := ctx.Stop(heavyWriteServices...); err != nil {
			// Non-fatal -- continue. The pg_terminate_backend step
			// below will still kick out lingering connections.
			fmt.Printf("  Warning: stop failed: %v (continuing)\n", err)
		} else {
			stoppedServices = append(stoppedServices, heavyWriteServices...)
		}
	} else {
		fmt.Printf(
			"  Warning: could not build compose context (%v); skipping service stop\n",
			ctxErr,
		)
	}

	// Step 3: terminate remaining laborforge_app connections. The
	// api's pool reconnects on next use; nothing user-facing breaks.
	// pg_backend_pid() excludes the running psql itself.
	terminated, termErr := terminateAppConnections()
	if termErr != nil {
		// Restart what we stopped before returning the error so the
		// stack isn't left in a half-stopped state.
		if ctxErr == nil && len(stoppedServices) > 0 {
			_ = ctx.Start(stoppedServices...)
		}
		return &tools.Result{
			Success: false,
			Error: "Failed to terminate laborforge_app connections: " +
				termErr.Error(),
		}, nil
	}
	fmt.Printf("Terminated %d laborforge_app connection(s).\n", terminated)

	// Step 4: actually run the migration.
	fmt.Println("Running alembic upgrade " + revision + "...")
	alembicArgs := []string{"exec", apiContainer(), "alembic", "upgrade", revision}
	migrateCmd := executil.Command("docker", alembicArgs...)
	migrateCmd.Stdout = os.Stdout
	migrateCmd.Stderr = os.Stderr
	migrateErr := migrateCmd.Run()

	// Step 5: restart stopped services regardless of migration outcome.
	// Leaving workers down would silently freeze the platform.
	if ctxErr == nil && len(stoppedServices) > 0 {
		fmt.Printf("Restarting %s...\n", strings.Join(stoppedServices, ", "))
		if startErr := ctx.Start(stoppedServices...); startErr != nil {
			restartMsg := fmt.Sprintf(
				"Migration result above, but failed to restart services: %v",
				startErr,
			)
			return &tools.Result{
				Success: migrateErr == nil,
				Error:   restartMsg,
				Data: map[string]any{
					"action":     "safe_upgrade",
					"applied":    migrateErr == nil,
					"stopped":    stoppedServices,
					"terminated": terminated,
				},
			}, nil
		}
	}

	if migrateErr != nil {
		return &tools.Result{
			Success: false,
			Error:   "Migration failed: " + migrateErr.Error(),
			Data: map[string]any{
				"action":     "safe_upgrade",
				"applied":    false,
				"stopped":    stoppedServices,
				"terminated": terminated,
			},
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf(
			"safe_upgrade applied %s -> %s (stopped: %v, terminated %d conn).",
			currentRev, headRev, stoppedServices, terminated,
		),
		Data: map[string]any{
			"action":     "safe_upgrade",
			"applied":    true,
			"current":    headRev,
			"previous":   currentRev,
			"stopped":    stoppedServices,
			"terminated": terminated,
		},
	}, nil
}

// checkPending compares `alembic current` to `alembic heads`. Returns
// (pending=true, current, head, nil) when there's work to do.
func checkPending() (bool, string, string, error) {
	current, err := runDockerCapture("exec", apiContainer(), "alembic", "current")
	if err != nil {
		return false, "", "", err
	}
	heads, err := runDockerCapture("exec", apiContainer(), "alembic", "heads")
	if err != nil {
		return false, "", "", err
	}
	curRev := extractRevisionToken(current)
	headRev := extractRevisionToken(heads)
	return curRev != headRev, curRev, headRev, nil
}

// extractRevisionToken pulls the first revision hash from alembic output
// like "d7e2f1a9c4b3 (head)" or "INFO  [alembic.runtime.migration] ...\nd7e2f1a9c4b3".
// Returns "" if no token is found.
func extractRevisionToken(out string) string {
	for _, line := range strings.Split(out, "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "INFO") {
			continue
		}
		// Take just the first whitespace-delimited token.
		fields := strings.Fields(line)
		if len(fields) > 0 {
			return fields[0]
		}
	}
	return ""
}

// tryAcquireAdvisoryLock attempts a non-blocking “pg_try_advisory_lock“
// against the bootstrap superuser connection so two concurrent
// safe_upgrade invocations don't race on access-exclusive locks. Returns
// “(true, nil)“ when the lock was acquired, “(false, nil)“ when
// somebody else holds it, and “(_, err)“ on transport failure.
func tryAcquireAdvisoryLock(key int) (bool, error) {
	out, err := runDockerCapture(
		"exec", postgresContainer(),
		"psql", "-U", "postgres", "-d", "app_db",
		"-tA", "-c", fmt.Sprintf("SELECT pg_try_advisory_lock(%d);", key),
	)
	if err != nil {
		return false, err
	}
	for _, line := range strings.Split(strings.TrimSpace(out), "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "NOTICE") {
			continue
		}
		return line == "t" || line == "true", nil
	}
	return false, fmt.Errorf("pg_try_advisory_lock returned no rows")
}

// releaseAdvisoryLock releases the lock acquired by
// “tryAcquireAdvisoryLock“. Best-effort: errors are logged but never
// surfaced, because by the time we're releasing the migration outcome
// has already been decided.
func releaseAdvisoryLock(key int) {
	_, _ = runDockerCapture(
		"exec", postgresContainer(),
		"psql", "-U", "postgres", "-d", "app_db",
		"-tA", "-c", fmt.Sprintf("SELECT pg_advisory_unlock(%d);", key),
	)
}

// terminateAppConnections kills every laborforge_app session except
// the running psql itself. Returns the number terminated.
func terminateAppConnections() (int, error) {
	// `SELECT count(*) FROM pg_terminate_backend(...)` returns a row
	// per terminated backend with a boolean column. Wrapping it in a
	// CTE + count gives us the integer we want without parsing.
	query := `
WITH terminated AS (
    SELECT pg_terminate_backend(pid) AS killed
    FROM pg_stat_activity
    WHERE datname = 'app_db'
      AND usename = 'laborforge_app'
      AND pid <> pg_backend_pid()
)
SELECT COUNT(*) FROM terminated WHERE killed;
`
	out, err := runDockerCapture(
		"exec", postgresContainer(),
		"psql", "-U", "laborforge_admin", "-d", "app_db",
		"-tA", "-c", query,
	)
	if err != nil {
		return 0, err
	}
	out = strings.TrimSpace(out)
	if out == "" {
		return 0, nil
	}
	// Use the same field-extraction trick from extractRevisionToken
	// to skip any INFO/NOTICE lines.
	for _, line := range strings.Split(out, "\n") {
		line = strings.TrimSpace(line)
		if line == "" || strings.HasPrefix(line, "NOTICE") ||
			strings.HasPrefix(line, "INFO") {
			continue
		}
		var n int
		if _, scanErr := fmt.Sscanf(line, "%d", &n); scanErr == nil {
			return n, nil
		}
	}
	return 0, nil
}

// runDockerCapture runs `docker <args...>` and returns stdout.
//
// On success: stderr is discarded.  Alembic chats on stderr at INFO and
// we don't want every status check to look noisy.
//
// On failure: stderr is folded into the returned error so the operator
// sees the actual upstream message instead of a bare “exit status 1“.
// This is load-bearing for diagnosis -- the bootstrap-script gap that
// triggered today's failure ("must be a member of pg_signal_backend")
// only landed in stderr and was being thrown away.
func runDockerCapture(args ...string) (string, error) {
	cmd := executil.Command("docker", args...)
	var stdout, stderr bytes.Buffer
	cmd.Stdout = &stdout
	cmd.Stderr = &stderr
	err := cmd.Run()
	return stdout.String(), formatExecError(stdout.String(), stderr.String(), err)
}

// formatExecError folds stderr into the error returned by “cmd.Run()“
// so the operator sees the actual upstream message instead of an opaque
// exit status.  Extracted from “runDockerCapture“ so the formatting
// behaviour is testable without depending on “docker“ being on PATH.
//
//   - err is nil  → returns nil (no formatting).
//   - stderr has content → folds it in: “<exec error>: <stderr>“.
//   - stderr is empty → falls back to stdout (some psql failures route
//     diagnostics there in “-tA“ quiet mode).
//   - both buffers empty → returns the raw error so “exit status N“
//     still surfaces.
func formatExecError(stdout, stderr string, err error) error {
	if err == nil {
		return nil
	}
	msg := strings.TrimSpace(stderr)
	if msg == "" {
		msg = strings.TrimSpace(stdout)
	}
	if msg == "" {
		return err
	}
	return fmt.Errorf("%w: %s", err, msg)
}

// MigrationStatusTool shows detailed migration status
type MigrationStatusTool struct{}

func (t *MigrationStatusTool) Name() string { return "db_migration_status" }

func (t *MigrationStatusTool) Description() string {
	return "Show detailed database migration status including pending migrations"
}

func (t *MigrationStatusTool) Parameters() map[string]any {
	return map[string]any{
		"type":       "object",
		"properties": map[string]any{},
	}
}

func (t *MigrationStatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDatabase,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *MigrationStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	api := apiContainer()
	// Get current revision
	currentCmd := executil.Command("docker", "exec", api, "alembic", "current")
	currentOutput, _ := currentCmd.Output()

	// Get heads
	headsCmd := executil.Command("docker", "exec", api, "alembic", "heads")
	headsOutput, _ := headsCmd.Output()

	var sb strings.Builder
	sb.WriteString("Database Migration Status:\n")
	sb.WriteString("==========================\n\n")
	sb.WriteString("Current revision:\n")
	sb.WriteString(string(currentOutput))
	sb.WriteString("\nHead revisions:\n")
	sb.WriteString(string(headsOutput))

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data: map[string]any{
			"current": strings.TrimSpace(string(currentOutput)),
			"heads":   strings.TrimSpace(string(headsOutput)),
		},
	}, nil
}
