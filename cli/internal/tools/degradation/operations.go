package degradation

import (
	"context"
	"encoding/json"
	"fmt"
	"os/exec"
	"time"

	"github.com/laborforge/cli/internal/executil"
)

// GetDegradationStatus retrieves the degradation status of all entities
func GetDegradationStatus(ctx context.Context, env string) (*StatusResult, error) {
	script := `
import json
from modules.database import SessionLocal
from modules.models import DegradationState, Agent, Ecosystem

db = SessionLocal()
try:
    states = db.query(DegradationState).filter(
        DegradationState.status != "healthy"
    ).all()

    result = {
        "total_degraded": len(states),
        "by_status": {},
        "healthy": len(states) == 0,
    }

    for s in states:
        entity_name = ""
        if s.scope == "agent" and s.entity_id:
            agent = db.query(Agent).filter(Agent.id == s.entity_id).first()
            entity_name = agent.name if agent else ""
        elif s.scope == "ecosystem" and s.entity_id:
            eco = db.query(Ecosystem).filter(Ecosystem.id == s.entity_id).first()
            entity_name = eco.name if eco else ""

        state_data = {
            "id": s.id,
            "scope": s.scope,
            "entity_id": s.entity_id,
            "entity_name": entity_name,
            "status": s.status,
            "reason": s.reason,
            "threshold_key": s.threshold_key,
            "threshold_value": s.threshold_value,
            "actual_value": s.actual_value,
            "recovery_mode": s.recovery_mode,
            "recovery_attempts": s.recovery_attempts or 0,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        }

        status_key = s.status
        if status_key not in result["by_status"]:
            result["by_status"][status_key] = []
        result["by_status"][status_key].append(state_data)

    print(json.dumps(result))
finally:
    db.close()
`

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to get degradation status: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var result StatusResult
	if err := json.Unmarshal(output, &result); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	return &result, nil
}

// DiagnoseEntity performs root cause analysis on a specific entity
func DiagnoseEntity(ctx context.Context, scope DegradationScope, entityID *int, env string) (*DiagnosisResult, error) {
	entityIDStr := "None"
	if entityID != nil {
		entityIDStr = fmt.Sprintf("%d", *entityID)
	}

	script := fmt.Sprintf(`
import json
from datetime import datetime, timedelta
from modules.database import SessionLocal
from modules.models import DegradationState, DegradationEvent, Agent, Ecosystem

db = SessionLocal()
try:
    query = db.query(DegradationState).filter(DegradationState.scope == "%s")
    entity_id = %s
    if entity_id is not None:
        query = query.filter(DegradationState.entity_id == entity_id)
    else:
        query = query.filter(DegradationState.entity_id.is_(None))

    state = query.first()
    result = {"found": state is not None}

    if state:
        # Get entity info
        entity_info = {"type": state.scope}
        if state.scope == "agent" and state.entity_id:
            agent = db.query(Agent).filter(Agent.id == state.entity_id).first()
            if agent:
                entity_info.update({
                    "id": agent.id,
                    "name": agent.name,
                    "provider": agent.provider,
                    "model": agent.model,
                    "is_active": agent.enabled,
                })
        elif state.scope == "ecosystem" and state.entity_id:
            eco = db.query(Ecosystem).filter(Ecosystem.id == state.entity_id).first()
            if eco:
                entity_info.update({
                    "id": eco.id,
                    "name": eco.name,
                    "is_active": eco.is_active,
                })
        else:
            entity_info["name"] = "Platform"

        # State data
        result["state"] = {
            "id": state.id,
            "scope": state.scope,
            "entity_id": state.entity_id,
            "status": state.status,
            "reason": state.reason,
            "threshold_key": state.threshold_key,
            "threshold_value": state.threshold_value,
            "actual_value": state.actual_value,
            "recovery_mode": state.recovery_mode,
            "recovery_attempts": state.recovery_attempts or 0,
        }
        result["entity_info"] = entity_info

        # Recent events
        cutoff = datetime.utcnow() - timedelta(hours=24)
        events = db.query(DegradationEvent).filter(
            DegradationEvent.scope == "%s",
            DegradationEvent.entity_id == entity_id,
            DegradationEvent.created_at >= cutoff,
        ).order_by(DegradationEvent.created_at.desc()).limit(5).all()

        result["recent_events"] = [{
            "id": e.id,
            "scope": e.scope,
            "entity_id": e.entity_id,
            "event_type": e.event_type,
            "previous_status": e.previous_status,
            "new_status": e.new_status,
            "reason": e.reason[:200] if e.reason else None,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        } for e in events]

        # Generate recommendations
        recommendations = []
        if state.recovery_mode == "auto":
            recommendations.append("This entity will auto-recover when metrics improve")
        elif state.recovery_mode == "agent":
            recommendations.append("Admin Agent should review and decide on recovery")
        else:
            recommendations.append("Manual intervention required")

        if state.recovery_attempts and state.recovery_attempts > 2:
            recommendations.append(f"WARNING: {state.recovery_attempts} failed recovery attempts - investigate root cause")

        result["recommendations"] = recommendations

    print(json.dumps(result))
finally:
    db.close()
`, scope, entityIDStr, scope)

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to diagnose entity: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var result DiagnosisResult
	if err := json.Unmarshal(output, &result); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	return &result, nil
}

// ListEcosystems retrieves all ecosystems with their status
func ListEcosystems(ctx context.Context, env string) ([]EcosystemInfo, error) {
	script := `
import json
from modules.database import SessionLocal
from modules.models import Ecosystem

db = SessionLocal()
try:
    ecosystems = db.query(Ecosystem).all()
    result = [{
        "id": e.id,
        "name": e.name,
        "slug": e.slug,
        "is_active": e.is_active,
    } for e in ecosystems]
    print(json.dumps(result))
finally:
    db.close()
`

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to list ecosystems: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var ecosystems []EcosystemInfo
	if err := json.Unmarshal(output, &ecosystems); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	return ecosystems, nil
}

// RecoverEcosystem recovers an ecosystem and optionally its agents
func RecoverEcosystem(ctx context.Context, ecosystemID int, includeAgents bool, env string) (*RecoveryResult, error) {
	// Convert Go bool to Python bool literal
	includeAgentsPython := "False"
	if includeAgents {
		includeAgentsPython = "True"
	}

	script := fmt.Sprintf(`
import json
import asyncio
from modules.tasks.self_healing_tasks import recover_ecosystem_and_agents

async def main():
    result = await recover_ecosystem_and_agents(
        ecosystem_id=%d,
        include_agents=%s,
        actor_id=1,
    )
    print(json.dumps(result))

asyncio.run(main())
`, ecosystemID, includeAgentsPython)

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to recover ecosystem: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var rawResult map[string]any
	if err := json.Unmarshal(output, &rawResult); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	// Convert to our typed result
	result := &RecoveryResult{
		Success: rawResult["error"] == nil,
	}

	if errMsg, ok := rawResult["error"].(string); ok {
		result.Errors = []string{errMsg}
	}

	if ecoData, ok := rawResult["ecosystem"].(map[string]any); ok {
		result.EcosystemResult = &EcosystemRecovery{
			Name:   getString(ecoData, "name"),
			Status: getString(ecoData, "status"),
		}
	}

	if agents, ok := rawResult["agents"].([]any); ok {
		for _, a := range agents {
			if agentData, ok := a.(map[string]any); ok {
				result.AgentResults = append(result.AgentResults, AgentRecovery{
					Name:   getString(agentData, "name"),
					Status: getString(agentData, "status"),
					Reason: getString(agentData, "reason"),
				})
			}
		}
	}

	if errors, ok := rawResult["errors"].([]any); ok {
		for _, e := range errors {
			if errStr, ok := e.(string); ok {
				result.Errors = append(result.Errors, errStr)
			}
		}
	}

	return result, nil
}

// RecoverAllEntities attempts to recover all degraded/disabled entities
func RecoverAllEntities(ctx context.Context, env string) (*BulkRecoveryResult, error) {
	script := `
import json
import asyncio
from modules.database import SessionLocal
from modules.models import DegradationState
from modules.services.degradation_action_service import DegradationActionService
from modules.services.degradation_thresholds import DegradationScope

async def main():
    db = SessionLocal()
    try:
        states = db.query(DegradationState).filter(
            DegradationState.status.in_(["degraded", "disabled"])
        ).all()

        result = {
            "success": True,
            "recovered": [],
            "skipped": [],
            "failed": [],
        }

        if not states:
            print(json.dumps(result))
            return

        service = DegradationActionService(db)

        for state in states:
            if state.recovery_attempts and state.recovery_attempts > 2:
                result["skipped"].append({
                    "scope": state.scope,
                    "entity_id": state.entity_id,
                    "reason": f"Failed {state.recovery_attempts} recovery attempts",
                })
                continue

            try:
                scope_enum = DegradationScope(state.scope)
                recovery = await service.manual_recover(
                    scope=scope_enum,
                    entity_id=state.entity_id,
                    actor_id=1,
                )

                if recovery.success:
                    result["recovered"].append({
                        "scope": state.scope,
                        "entity_id": state.entity_id,
                    })
                else:
                    result["failed"].append({
                        "scope": state.scope,
                        "entity_id": state.entity_id,
                        "error": recovery.error,
                    })
            except Exception as e:
                result["failed"].append({
                    "scope": state.scope,
                    "entity_id": state.entity_id,
                    "error": str(e),
                })

        result["success"] = len(result["failed"]) == 0
        print(json.dumps(result))
    finally:
        db.close()

asyncio.run(main())
`

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to recover entities: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var result BulkRecoveryResult
	if err := json.Unmarshal(output, &result); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	return &result, nil
}

// RunSelfHealingCheck runs the admin protection self-healing check
func RunSelfHealingCheck(ctx context.Context, env string) (*SelfHealingResult, error) {
	script := `
import json
import asyncio
from modules.tasks.self_healing_tasks import check_and_recover_admin

async def main():
    result = await check_and_recover_admin()
    print(json.dumps(result))

asyncio.run(main())
`

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to run self-healing check: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var rawResult map[string]any
	if err := json.Unmarshal(output, &rawResult); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	result := &SelfHealingResult{
		Success: rawResult["error"] == nil,
	}

	if errMsg, ok := rawResult["error"].(string); ok {
		result.Error = errMsg
		return result, nil
	}

	// Parse admin ecosystem status
	if adminEco, ok := rawResult["admin_ecosystem"].(map[string]any); ok {
		result.AdminEcosystem = &AdminEcosystemStatus{
			Status:      getString(adminEco, "status"),
			ActionTaken: getString(adminEco, "action_taken"),
		}
	}

	// Parse system agents status
	if sysAgents, ok := rawResult["system_agents"].(map[string]any); ok {
		result.SystemAgents = &SystemAgentsStatus{
			Status: getString(sysAgents, "status"),
		}
		if recovered, ok := sysAgents["recovered"].([]any); ok {
			for _, a := range recovered {
				if agentData, ok := a.(map[string]any); ok {
					result.SystemAgents.Recovered = append(result.SystemAgents.Recovered, AgentRecovery{
						Name: getString(agentData, "name"),
					})
				}
			}
		}
	}

	// Parse degradation states
	if degStates, ok := rawResult["degradation_states"].(map[string]any); ok {
		result.DegradationStates = &DegradationClearStatus{
			Status: getString(degStates, "status"),
		}
		if cleared, ok := degStates["cleared"].([]any); ok {
			for _, c := range cleared {
				if clearedData, ok := c.(map[string]any); ok {
					entity := ClearedEntity{
						Scope: DegradationScope(getString(clearedData, "scope")),
					}
					if eid, ok := clearedData["entity_id"].(float64); ok {
						id := int(eid)
						entity.EntityID = &id
					}
					result.DegradationStates.Cleared = append(result.DegradationStates.Cleared, entity)
				}
			}
		}
	}

	// Check if all healthy
	result.AllHealthy = true
	if result.AdminEcosystem != nil && result.AdminEcosystem.Status != "ok" {
		result.AllHealthy = false
	}
	if result.SystemAgents != nil && result.SystemAgents.Status != "ok" {
		result.AllHealthy = false
	}
	if result.DegradationStates != nil && result.DegradationStates.Status != "ok" {
		result.AllHealthy = false
	}

	return result, nil
}

// GetBackoffState retrieves the current self-healing backoff state
func GetBackoffState(ctx context.Context, env string) (*BackoffState, error) {
	script := `
import json
from modules.database import SessionLocal
from modules.models import Ecosystem
from modules.constants import ADMIN_ECOSYSTEM_ID

db = SessionLocal()
try:
    admin_eco = db.query(Ecosystem).filter(Ecosystem.id == ADMIN_ECOSYSTEM_ID).first()
    result = {
        "consecutive_failures": 0,
        "paused": False,
    }

    if admin_eco:
        settings = admin_eco.settings or {}
        state = settings.get("self_healing_state", {})
        result = {
            "consecutive_failures": state.get("consecutive_failures", 0),
            "paused": state.get("paused", False),
            "last_attempt_at": state.get("last_attempt_at"),
            "last_failure_reason": state.get("last_failure_reason"),
        }

    print(json.dumps(result))
finally:
    db.close()
`

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to get backoff state: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var result BackoffState
	if err := json.Unmarshal(output, &result); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	return &result, nil
}

// ResetBackoff resets the self-healing backoff state
func ResetBackoff(ctx context.Context, env string) (*BackoffResetResult, error) {
	script := `
import json
from modules.tasks.self_healing_tasks import reset_self_healing_backoff

result = reset_self_healing_backoff()
print(json.dumps(result))
`

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to reset backoff: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var result BackoffResetResult
	if err := json.Unmarshal(output, &result); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	return &result, nil
}

// ClearGracePeriod clears the degradation grace period
func ClearGracePeriod(ctx context.Context, env string) (*GracePeriodResult, error) {
	script := `
import json
from modules.database import SessionLocal
from modules.services.threshold_monitor_service import clear_degradation_grace_period

db = SessionLocal()
try:
    success = clear_degradation_grace_period(db)
    result = {
        "success": success,
        "message": "Grace period cleared successfully" if success else "Failed to clear grace period",
    }
    print(json.dumps(result))
finally:
    db.close()
`

	containerName := fmt.Sprintf("laborforge-%s-api-1", env)
	cmd := executil.CommandContext(ctx, "docker", "exec", containerName, "python", "-c", script)

	output, err := cmd.Output()
	if err != nil {
		if exitErr, ok := err.(*exec.ExitError); ok {
			return nil, fmt.Errorf("failed to clear grace period: %s", string(exitErr.Stderr))
		}
		return nil, fmt.Errorf("failed to execute docker command: %w", err)
	}

	var result GracePeriodResult
	if err := json.Unmarshal(output, &result); err != nil {
		return nil, fmt.Errorf("failed to parse result: %w", err)
	}

	return &result, nil
}

// Helper function to safely get string from map
func getString(m map[string]any, key string) string {
	if v, ok := m[key].(string); ok {
		return v
	}
	return ""
}

// Default timeout for degradation operations
func DefaultTimeout() time.Duration {
	return 2 * time.Minute
}
