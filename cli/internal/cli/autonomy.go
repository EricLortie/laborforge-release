package cli

import (
	"encoding/json"
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/ui"
	"github.com/spf13/cobra"
)

// autonomyPySnippet is the fixed Python driver run inside the api container. All
// operator inputs arrive via LF_AC_* env vars (never interpolated into this
// code) so there's no shell/eval injection surface. It calls the canonical
// operator setter in modules/activity_control/control.py and prints a JSON result.
const autonomyPySnippet = `
import json, os
from modules.database import AdminSessionLocal
from modules.activity_control import control
db = AdminSessionLocal()
try:
    action = os.environ.get("LF_AC_ACTION", "status")
    platform = os.environ.get("LF_AC_PLATFORM") == "1"
    slug = os.environ.get("LF_AC_SLUG") or None
    keep_chat = os.environ.get("LF_AC_KEEPCHAT", "1") == "1"
    force = os.environ.get("LF_AC_FORCE") == "1"
    reason = os.environ.get("LF_AC_REASON") or "Operator-requested low-autonomy mode"
    if action == "pause":
        r = control.pause_activity(db, platform=platform, slug=slug, keep_chat=keep_chat, reason=reason)
    elif action == "resume":
        r = control.resume_activity(db, platform=platform, slug=slug, force=force)
    else:
        r = control.get_activity_status(db, platform=platform, slug=slug)
    print(json.dumps(r))
finally:
    db.close()
`

func boolFlag(b bool) string {
	if b {
		return "1"
	}
	return "0"
}

// autonomyDockerArgs builds the `docker exec` argv for an autonomy action. Pure
// + testable; operator inputs ride -e env vars, so the Python snippet stays a
// fixed constant with no injection surface.
func autonomyDockerArgs(container, action string, platform bool, slug string, keepChat, force bool, reason string) []string {
	return []string{
		"exec", "-i",
		"-e", "LF_AC_ACTION=" + action,
		"-e", "LF_AC_PLATFORM=" + boolFlag(platform),
		"-e", "LF_AC_SLUG=" + slug,
		"-e", "LF_AC_KEEPCHAT=" + boolFlag(keepChat),
		"-e", "LF_AC_FORCE=" + boolFlag(force),
		"-e", "LF_AC_REASON=" + reason,
		container, "python", "-c", autonomyPySnippet,
	}
}

// auditPySnippet is the fixed Python driver for `lf autonomy audit`. Scope +
// statuses arrive via LF_AUDIT_* env vars (never interpolated) so there is no
// injection surface. It calls AutonomyAuditService — the same source as the
// admin MCP tool and REST endpoint — under AdminSessionLocal so a platform-wide
// audit can read every ecosystem's tasks (cross-tenant, read-only).
const auditPySnippet = `
import json, os
from modules.database import AdminSessionLocal
from modules.services.autonomy_audit_service import (
    AutonomyAuditService, render_audit_summary, DEFAULT_AUDIT_STATUSES,
)
db = AdminSessionLocal()
try:
    eco = (os.environ.get("LF_AUDIT_ECO") or "").strip()
    eco_id = int(eco) if eco else None
    raw = os.environ.get("LF_AUDIT_STATUSES") or ""
    statuses = [s.strip() for s in raw.split(",") if s.strip()] or list(DEFAULT_AUDIT_STATUSES)
    snap = AutonomyAuditService(db).build_snapshot(ecosystem_id=eco_id, statuses=statuses)
    snap["summary_markdown"] = render_audit_summary(snap)
    print(json.dumps(snap))
finally:
    db.close()
`

// auditDockerArgs builds the `docker exec` argv for an audit. Pure + testable;
// scope rides -e env vars so the Python snippet stays a fixed constant.
func auditDockerArgs(container, ecosystemID, statuses string) []string {
	return []string{
		"exec", "-i",
		"-e", "LF_AUDIT_ECO=" + ecosystemID,
		"-e", "LF_AUDIT_STATUSES=" + statuses,
		container, "python", "-c", auditPySnippet,
	}
}

// triggerPySnippet fires an autonomy moment for every active agent NOW. It
// mirrors the platform's POST /agent-ops/system/trigger (scheduler.py
// trigger_agent_ops_systemwide): for each ACTIVE ecosystem it syncs the autonomy
// task set, then enqueues every non-paused agent_autonomy_moment immediately —
// so paused/degraded agents are skipped, exactly as the gate intends. No
// operator inputs, so the snippet is a fixed constant with no injection surface;
// it runs under AdminSessionLocal (cross-tenant, BYPASSRLS) like the audit path.
const triggerPySnippet = `
import json
from modules.database import AdminSessionLocal
from modules.models import Task, Ecosystem
from modules.scheduler.agent_autonomy_manager import sync_autonomy_tasks_for_ecosystem
from modules.api.scheduler import _enqueue_scheduler_task_immediately
db = AdminSessionLocal()
try:
    tt = "agent_autonomy_moment"
    out = {"success": True, "ecosystems": 0, "triggered": 0, "skipped_paused": 0, "errors": []}
    for eco in db.query(Ecosystem).filter(Ecosystem.is_active.is_(True)).order_by(Ecosystem.id.asc()).all():
        out["ecosystems"] += 1
        try:
            sync_autonomy_tasks_for_ecosystem(int(eco.id), db)
        except Exception:
            pass
        for t in db.query(Task).filter(Task.ecosystem_id == int(eco.id), Task.task_type == tt).all():
            if t.status == "paused":
                out["skipped_paused"] += 1
                continue
            try:
                _enqueue_scheduler_task_immediately(db, task_id=str(t.task_id), ecosystem_id=t.ecosystem_id)
                out["triggered"] += 1
            except Exception as e:
                out["errors"].append(str(t.task_id) + ": " + str(e))
    print(json.dumps(out))
finally:
    db.close()
`

// triggerDockerArgs builds the `docker exec` argv for a systemwide autonomy
// trigger. Pure + testable; the snippet takes no inputs.
func triggerDockerArgs(container string) []string {
	return []string{"exec", "-i", container, "python", "-c", triggerPySnippet}
}

// convergePySnippet advances (or force-completes) launch convergence. Launch
// convergence (seed->vectorize->onboard->summarize->active) gates autonomous
// work after a reset: until it reaches "active" a TASK_GUARD defers most
// scheduled work. Default: nudge it forward via the metric/timeout gates
// (advance_launch_convergence). With LF_CONVERGE_FORCE=1: complete it now —
// the escape hatch for a lean/local seed whose content gates (summary_pct) will
// never be met because the work was skipped. The force path mirrors what
// advance does when a phase reaches "active" (_complete_convergence_state). One
// boolean rides an env var; the code is a fixed constant (no injection surface).
const convergePySnippet = `
import json, os
from modules.database import SessionLocal
from modules.launch.convergence_policy import (
    advance_launch_convergence, get_platform_convergence_phase,
    _get_platform_convergence_state, _complete_convergence_state, _phase_from_metadata,
)
from modules.models import LoadState
from modules.services.load_state_service import ACTIVE_LOAD_STATE_STATUSES
force = os.environ.get("LF_CONVERGE_FORCE") == "1"
db = SessionLocal()
try:
    before = get_platform_convergence_phase(db)
    if force:
        forced = []
        ps = _get_platform_convergence_state(db)
        if ps and _phase_from_metadata(ps.status_metadata) not in (None, "active"):
            _complete_convergence_state(db, ps); forced.append("platform")
        seen = set()
        for st in db.query(LoadState).filter(LoadState.scope == "ecosystem", LoadState.status.in_(ACTIVE_LOAD_STATE_STATUSES)).all():
            if st.entity_id is None or st.entity_id in seen: continue
            if _phase_from_metadata(st.status_metadata) not in (None, "active"):
                _complete_convergence_state(db, st); seen.add(st.entity_id); forced.append("eco:%s" % st.entity_id)
        db.commit()
        print(json.dumps({"success": True, "action": "force-complete", "forced": forced, "before": before, "after": get_platform_convergence_phase(db)}))
    else:
        res = advance_launch_convergence(db); db.commit()
        print(json.dumps({"success": True, "action": "advance", "result": res, "before": before, "after": get_platform_convergence_phase(db)}))
finally:
    db.close()
`

// convergeDockerArgs builds the `docker exec` argv for a convergence advance.
// Pure + testable; the single boolean rides an -e env var.
func convergeDockerArgs(container string, force bool) []string {
	return []string{
		"exec", "-i",
		"-e", "LF_CONVERGE_FORCE=" + boolFlag(force),
		container, "python", "-c", convergePySnippet,
	}
}

// newAutonomyCommand registers `lf autonomy` — a runtime pause/resume switch for
// autonomous (ambient/scheduled) agent activity, WITHOUT re-seeding. It writes
// the ecosystems.settings.activity_control config the activity-control gate
// already honors (the same lever the degradation system uses), via the operator
// setter in modules/activity_control/control.py.
func (c *CLI) newAutonomyCommand() *cobra.Command {
	cmd := &cobra.Command{
		Use:   "autonomy",
		Short: "Pause/resume autonomous agent activity at runtime (low-power mode)",
		Long: `Put the platform (or one ecosystem) into a low-autonomy / low-power state
without re-seeding: scheduled tasks, autonomy moments, agent-to-agent, inbound
email, MCP calls and curator work are paused while interactive chat stays
available (use --full to pause chat too).

This is the runtime complement to the 'quiet' reset profile (which suppresses
the cadence at seed time). It writes ecosystems.settings.activity_control — the
same gate the degradation system uses — with source="operator".`,
	}

	var (
		platform  bool
		ecosystem string
		full      bool
		force     bool
		reason    string
	)
	addScope := func(sc *cobra.Command) {
		sc.Flags().BoolVar(&platform, "platform", false, "Apply platform-wide (admin ecosystem; the default when no --ecosystem is given)")
		sc.Flags().StringVar(&ecosystem, "ecosystem", "", "Target a single ecosystem by slug instead of the whole platform")
	}

	pauseCmd := &cobra.Command{
		Use:           "pause",
		Short:         "Pause autonomous activity (interactive chat stays on unless --full)",
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runAutonomy("pause", scopeFor(platform, ecosystem), ecosystem, !full, force, reason)
		},
	}
	addScope(pauseCmd)
	pauseCmd.Flags().BoolVar(&full, "full", false, "Also pause interactive chat (a full stop, not just low-autonomy)")
	pauseCmd.Flags().StringVar(&reason, "reason", "Operator-requested low-autonomy mode", "Reason recorded on the pause")

	resumeCmd := &cobra.Command{
		Use:           "resume",
		Short:         "Resume activity (clears an operator pause)",
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runAutonomy("resume", scopeFor(platform, ecosystem), ecosystem, true, force, reason)
		},
	}
	addScope(resumeCmd)
	resumeCmd.Flags().BoolVar(&force, "force", false, "Also clear a degradation-sourced pause (normally left for the degradation system)")

	statusCmd := &cobra.Command{
		Use:           "status",
		Short:         "Show the current activity-control state",
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runAutonomy("status", scopeFor(platform, ecosystem), ecosystem, true, false, reason)
		},
	}
	addScope(statusCmd)

	var (
		auditEcosystemID int
		auditStatuses    string
		auditJSON        bool
	)
	auditCmd := &cobra.Command{
		Use:   "audit",
		Short: "Snapshot the scheduled-task backlog + autonomy posture (slop check)",
		Long: `Aggregate, read-only audit of the scheduled-task backlog — platform-wide or
for one ecosystem. Buckets pending tasks by ecosystem/type/agent/cadence, shows
what fires next, and surfaces slop signals (duplicate pile-ups, overdue backlog,
provider-degraded failures) with recommendations, plus the current autonomy gate.

Run it before a mass resume to judge whether agents would do high-value work or
churn on stale duplicates. Backed by AutonomyAuditService (same source as the
audit_scheduled_tasks MCP tool and GET /admin/scheduler/tasks/audit).`,
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runAutonomyAudit(auditEcosystemID, auditStatuses, auditJSON)
		},
	}
	auditCmd.Flags().IntVar(&auditEcosystemID, "ecosystem-id", 0, "Scope to one ecosystem by numeric ID (default: platform-wide)")
	auditCmd.Flags().StringVar(&auditStatuses, "statuses", "", "Comma-separated task statuses to audit (default: scheduled,paused)")
	auditCmd.Flags().BoolVar(&auditJSON, "json", false, "Print the full snapshot as JSON")

	var triggerJSON bool
	triggerCmd := &cobra.Command{
		Use:   "trigger",
		Short: "Fire an autonomy moment NOW for every active agent (a manual 'bump')",
		Long: `Immediately trigger a moment-of-autonomy for every active agent across all
active ecosystems, instead of waiting for the scheduled cadence. Paused agents
(operator- or degradation-paused) are skipped. This is the runtime complement to
'lf autonomy pause/resume' — a one-shot nudge that bumps the platform into doing
a round of autonomous work right now. Backed by the same path as the platform's
POST /agent-ops/system/trigger.`,
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runAutonomyTrigger(triggerJSON)
		},
	}
	triggerCmd.Flags().BoolVar(&triggerJSON, "json", false, "Print the result as JSON")

	var (
		convergeForce bool
		convergeJSON  bool
	)
	convergeCmd := &cobra.Command{
		Use:   "converge",
		Short: "Advance (or --force complete) launch convergence so deferred work flows",
		Long: `Launch convergence (seed -> vectorize -> onboard -> summarize -> active) gates
autonomous work after a reset: until it reaches 'active', a TASK_GUARD defers
most scheduled work — so the platform can look idle (0 tok/s, growing backlog)
with NO degradation and an 'active' autonomy gate. This is a SEPARATE gate from
'lf autonomy pause/resume'.

Without flags this nudges convergence forward (advances any phase whose metrics
or timeout are satisfied). With --force it completes convergence immediately —
the escape hatch for a lean/local seed where a content gate (e.g. summary_pct)
will never be met because the work was skipped. Local mode already shortens the
phase timeouts (so it self-clears in minutes); --force is the manual override.`,
		SilenceUsage:  true,
		SilenceErrors: true,
		RunE: func(cmd *cobra.Command, args []string) error {
			return c.runAutonomyConverge(convergeForce, convergeJSON)
		},
	}
	convergeCmd.Flags().BoolVar(&convergeForce, "force", false, "Force-complete convergence now (skip the metric/timeout gates)")
	convergeCmd.Flags().BoolVar(&convergeJSON, "json", false, "Print the result as JSON")

	cmd.AddCommand(pauseCmd, resumeCmd, statusCmd, auditCmd, triggerCmd, convergeCmd)
	return cmd
}

func (c *CLI) runAutonomyConverge(force, asJSON bool) error {
	container := compose.DefaultContainerName("api")
	out, err := executil.Command("docker", convergeDockerArgs(container, force)...).CombinedOutput()
	text := strings.TrimSpace(string(out))
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("autonomy converge failed: %v\n%s", err, text)))
		return nil
	}
	line := lastJSONLine(text)
	if asJSON {
		if line != "" {
			fmt.Println(line)
		} else {
			fmt.Println(`{"success":false,"error":"no result"}`)
		}
		return nil
	}
	var res map[string]any
	if line != "" {
		_ = json.Unmarshal([]byte(line), &res)
	}
	if res == nil {
		fmt.Println(ui.WarningMessage("autonomy converge: could not parse result"))
		if text != "" {
			fmt.Println(text)
		}
		return nil
	}
	before, _ := res["before"].(string)
	after, _ := res["after"].(string)
	if before == "" {
		before = "active"
	}
	if after == "" {
		after = "active"
	}
	if before == after {
		fmt.Println(infoLine(fmt.Sprintf("Launch convergence: phase=%s (no change).", after)))
	} else {
		fmt.Println(ui.SuccessMessage(fmt.Sprintf("Launch convergence advanced: %s -> %s — deferred work can now flow.", before, after)))
	}
	return nil
}

func (c *CLI) runAutonomyTrigger(asJSON bool) error {
	container := compose.DefaultContainerName("api")
	out, err := executil.Command("docker", triggerDockerArgs(container)...).CombinedOutput()
	text := strings.TrimSpace(string(out))
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("autonomy trigger failed: %v\n%s", err, text)))
		return nil
	}

	line := lastJSONLine(text)
	if asJSON {
		if line != "" {
			fmt.Println(line)
		} else {
			fmt.Println(`{"success":false,"error":"no result"}`)
		}
		return nil
	}

	var res map[string]any
	if line != "" {
		_ = json.Unmarshal([]byte(line), &res)
	}
	if res == nil {
		fmt.Println(ui.WarningMessage("autonomy trigger: could not parse result"))
		if text != "" {
			fmt.Println(text)
		}
		return nil
	}

	triggered := intOf(res["triggered"])
	ecos := intOf(res["ecosystems"])
	skipped := intOf(res["skipped_paused"])
	fmt.Println(ui.SuccessMessage(fmt.Sprintf(
		"Triggered %d autonomy moment(s) across %d active ecosystem(s).", triggered, ecos)))
	if skipped > 0 {
		fmt.Println(infoLine(fmt.Sprintf("Skipped %d paused agent(s).", skipped)))
	}
	if errs, ok := res["errors"].([]any); ok && len(errs) > 0 {
		fmt.Println(infoLine(fmt.Sprintf("%d error(s) — re-run with --json for detail.", len(errs))))
	}
	return nil
}

// intOf coerces a JSON number (float64) or int into an int for display.
func intOf(v any) int {
	switch n := v.(type) {
	case float64:
		return int(n)
	case int:
		return n
	default:
		return 0
	}
}

// scopeFor resolves whether an action is platform-wide: explicit --ecosystem
// scopes to that ecosystem; otherwise it defaults to platform-wide.
func scopeFor(platform bool, ecosystem string) bool {
	if ecosystem != "" {
		return false
	}
	return true // default platform-wide when no ecosystem is named
}

func (c *CLI) runAutonomy(action string, platform bool, ecosystem string, keepChat, force bool, reason string) error {
	container := compose.DefaultContainerName("api")
	out, err := executil.Command("docker", autonomyDockerArgs(container, action, platform, ecosystem, keepChat, force, reason)...).CombinedOutput()
	text := strings.TrimSpace(string(out))
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("autonomy %s failed: %v\n%s", action, err, text)))
		return nil
	}

	// The snippet prints a single JSON line last; parse the last non-empty line.
	var res map[string]any
	if line := lastJSONLine(text); line != "" {
		_ = json.Unmarshal([]byte(line), &res)
	}
	if res == nil {
		fmt.Println(ui.WarningMessage("autonomy " + action + ": could not parse result"))
		if text != "" {
			fmt.Println(text)
		}
		return nil
	}
	if ok, _ := res["success"].(bool); !ok {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("autonomy %s: %v", action, res["error"])))
		return nil
	}

	scope := "platform-wide (admin ecosystem)"
	if ecosystem != "" {
		scope = "ecosystem " + ecosystem
	}
	switch action {
	case "pause":
		chat := "interactive chat stays available"
		if keepChat == false {
			chat = "interactive chat is also paused"
		}
		fmt.Println(ui.SuccessMessage(fmt.Sprintf("Paused autonomous activity %s — %s.", scope, chat)))
		fmt.Println("  Blocked: " + joinAny(res["blocked"]))
		fmt.Println(infoLine("Resume with: lf autonomy resume" + scopeFlag(ecosystem)))
	case "resume":
		if a, _ := res["action"].(string); a == "noop" {
			fmt.Println(infoLine(fmt.Sprintf("autonomy resume %s: nothing to do (not paused).", scope)))
		} else {
			fmt.Println(ui.SuccessMessage(fmt.Sprintf("Resumed activity %s.", scope)))
			fmt.Println(infoLine("If a degradation threshold is still breached, the degradation sweep may re-pause."))
		}
	default: // status
		mode, _ := res["mode"].(string)
		fmt.Println(infoLine(fmt.Sprintf("Activity %s: mode=%s source=%v", scope, mode, res["source"])))
		if blocked := joinAny(res["blocked"]); blocked != "" {
			fmt.Println("  Blocked: " + blocked)
		}
	}
	return nil
}

func (c *CLI) runAutonomyAudit(ecosystemID int, statuses string, asJSON bool) error {
	container := compose.DefaultContainerName("api")
	ecoArg := ""
	if ecosystemID > 0 {
		ecoArg = fmt.Sprintf("%d", ecosystemID)
	}
	out, err := executil.Command("docker", auditDockerArgs(container, ecoArg, statuses)...).CombinedOutput()
	text := strings.TrimSpace(string(out))
	if err != nil {
		fmt.Println(ui.ErrorMessage(fmt.Sprintf("autonomy audit failed: %v\n%s", err, text)))
		return nil
	}

	line := lastJSONLine(text)
	if line == "" {
		fmt.Println(ui.WarningMessage("autonomy audit: could not parse result"))
		if text != "" {
			fmt.Println(text)
		}
		return nil
	}
	if asJSON {
		fmt.Println(line)
		return nil
	}

	var res map[string]any
	if err := json.Unmarshal([]byte(line), &res); err != nil {
		fmt.Println(ui.WarningMessage("autonomy audit: could not parse result"))
		fmt.Println(line)
		return nil
	}

	// render_audit_summary already folds in the autonomy gate, status counts,
	// and recommendations; strip markdown bold for terminal display.
	if md, _ := res["summary_markdown"].(string); md != "" {
		fmt.Println(strings.ReplaceAll(md, "**", ""))
	} else {
		fmt.Println(line)
	}
	if signals, ok := res["slop_signals"].([]any); ok && len(signals) > 0 {
		fmt.Println(infoLine(fmt.Sprintf("%d slop signal(s) flagged — full detail with --json", len(signals))))
	}
	return nil
}

// infoLine formats a secondary/info line (the ui package has no info style).
func infoLine(s string) string {
	return "  " + s
}

func scopeFlag(ecosystem string) string {
	if ecosystem != "" {
		return " --ecosystem " + ecosystem
	}
	return ""
}

// lastJSONLine returns the last line that looks like a JSON object.
func lastJSONLine(text string) string {
	lines := strings.Split(text, "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		l := strings.TrimSpace(lines[i])
		if strings.HasPrefix(l, "{") && strings.HasSuffix(l, "}") {
			return l
		}
	}
	return ""
}

func joinAny(v any) string {
	items, ok := v.([]any)
	if !ok {
		return ""
	}
	parts := make([]string, 0, len(items))
	for _, it := range items {
		parts = append(parts, fmt.Sprintf("%v", it))
	}
	return strings.Join(parts, ", ")
}
