package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/compose"
)

// RecoverResult summarizes a degradation-recovery run for the LaborForge tab.
type RecoverResult struct {
	Before  int      `json:"before"`  // active degradations before the run
	After   int      `json:"after"`   // active degradations after the run
	Cleared int      `json:"cleared"` // before - after (never negative)
	Ran     []string `json:"ran"`     // recovery workflows that were triggered
	Summary string   `json:"summary"` // one-line human summary for the UI
}

// RecoverDegradations triggers the recovery workflow appropriate to whatever the
// degradation system has currently paused — "clear degradation states by
// triggering the correct functionality depending on how it's reported".
//
// It runs inside the api container (consistent with how the Console runs resets
// and lifecycle), reads the active degradation_states, and dispatches by reason:
// provider/health-scored degradations get a fresh provider-health probe + circuit
// recovery first; then the canonical entity sweep (DegradationActionService
// re-enables each entity whose underlying condition has cleared, and leaves the
// genuinely-broken ones disabled) and an activity-pause reconcile. Returns a
// before/after summary so the operator sees what cleared.
func (s *Service) RecoverDegradations(ctx context.Context) (*RecoverResult, error) {
	api := compose.DefaultContainerName("api")
	out, err := s.runner.Run(ctx, "docker", "exec", api, "python", "-c", degradationRecoverScript)
	if err != nil {
		return nil, fmt.Errorf("recovery did not run (is the stack up?): %w", err)
	}
	js := lastJSONObject(string(out))
	if js == "" {
		return nil, fmt.Errorf("recovery produced no result: %s", tailLines(string(out), 3))
	}
	var res RecoverResult
	if err := json.Unmarshal([]byte(js), &res); err != nil {
		return nil, fmt.Errorf("could not read recovery result: %w", err)
	}
	res.Cleared = res.Before - res.After
	if res.Cleared < 0 {
		res.Cleared = 0
	}
	res.Summary = recoverSummary(res)
	return &res, nil
}

func recoverSummary(r RecoverResult) string {
	if r.Before == 0 {
		return "No active degradations — nothing to recover."
	}
	if r.After == 0 {
		return fmt.Sprintf("Cleared all %d degradation(s).", r.Before)
	}
	if r.Cleared == 0 {
		return fmt.Sprintf("%d degradation(s) still active — their condition hasn't cleared yet (they'll re-disable if still unhealthy).", r.After)
	}
	return fmt.Sprintf("Cleared %d of %d; %d still active (condition not yet cleared).", r.Cleared, r.Before, r.After)
}

// lastJSONObject returns the last line that parses as a JSON object — the recovery
// script prints framework warnings to stdout before its JSON result.
func lastJSONObject(out string) string {
	lines := strings.Split(strings.TrimSpace(out), "\n")
	for i := len(lines) - 1; i >= 0; i-- {
		line := strings.TrimSpace(lines[i])
		if strings.HasPrefix(line, "{") && strings.HasSuffix(line, "}") {
			return line
		}
	}
	return ""
}

func tailLines(out string, n int) string {
	lines := strings.Split(strings.TrimSpace(out), "\n")
	if len(lines) > n {
		lines = lines[len(lines)-n:]
	}
	return strings.Join(lines, " | ")
}

// degradationRecoverScript runs inside the api container. It dispatches recovery
// by the reported degradation reasons, then reports active counts before/after.
const degradationRecoverScript = `
import json
from modules.database import SessionLocal
from modules.models import DegradationState

ACTIVE = lambda q: q.filter(
    DegradationState.recovered_at.is_(None),
    DegradationState.status.in_(("degraded", "disabled")),
)

db = SessionLocal()
try:
    active = ACTIVE(db.query(DegradationState)).all()
    before = len(active)
    reasons = " ".join((s.reason or "").lower() for s in active)
finally:
    db.close()

ran = []
if before:
    # Provider/health-scored degradations: refresh the underlying signal first so
    # the sweep recovers against current health, not the stale failure window.
    if "provider" in reasons or "health score" in reasons or "backbone" in reasons:
        try:
            from modules.tasks.provider_health_probe import probe_provider_health
            probe_provider_health.apply()
            ran.append("provider_health_probe")
        except Exception:
            pass
        try:
            from modules.tasks.provider_health_tasks import attempt_circuit_recovery
            attempt_circuit_recovery.apply()
            ran.append("attempt_circuit_recovery")
        except Exception:
            pass
    # Canonical entity-level recovery: re-enable entities whose condition cleared.
    try:
        from modules.tasks.scheduled_tasks import sweep_stale_degradations, reconcile_degradation_activity_pauses
        sweep_stale_degradations.apply(kwargs={"base_cooldown_minutes": 0})
        ran.append("sweep_stale_degradations")
        reconcile_degradation_activity_pauses.apply()
        ran.append("reconcile_degradation_activity_pauses")
    except Exception:
        pass

db2 = SessionLocal()
try:
    after = ACTIVE(db2.query(DegradationState)).count()
finally:
    db2.close()

print(json.dumps({"before": before, "after": after, "ran": ran}))
`
