package degradation

import (
	"context"
	"fmt"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/tools"
)

// DegradationStatusTool views degradation status across all entities
type DegradationStatusTool struct{}

func (t *DegradationStatusTool) Name() string { return "degradation_status" }
func (t *DegradationStatusTool) Description() string {
	return "View degradation status of all entities in the system"
}
func (t *DegradationStatusTool) Parameters() map[string]any {
	return map[string]any{
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *DegradationStatusTool) Execute(args map[string]any) (*tools.Result, error) {
	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	status, err := GetDegradationStatus(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if status.Healthy {
		return &tools.Result{
			Success: true,
			Message: "All systems healthy - no degraded or disabled entities found.",
			Data:    status,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Found %d degraded/disabled entities\n", status.TotalDegraded))
	sb.WriteString(strings.Repeat("=", 60) + "\n\n")

	for statusKey, states := range status.ByStatus {
		sb.WriteString(fmt.Sprintf("%s:\n", strings.ToUpper(statusKey)))
		for _, state := range states {
			// Build entity label safely handling nil EntityID
			var entityLabel string
			if state.EntityID != nil {
				entityLabel = fmt.Sprintf("%s:%d", state.Scope, *state.EntityID)
			} else {
				entityLabel = string(state.Scope)
			}
			if state.EntityName != "" {
				entityLabel += fmt.Sprintf(" (%s)", state.EntityName)
			}
			sb.WriteString(fmt.Sprintf("  - %s\n", entityLabel))
			if state.Reason != "" {
				sb.WriteString(fmt.Sprintf("    Reason: %s\n", state.Reason))
			}
			if state.ThresholdKey != "" {
				// Safely handle nil threshold values
				var valueStr, limitStr string
				if state.ActualValue != nil {
					valueStr = fmt.Sprintf("%.2f", *state.ActualValue)
				} else {
					valueStr = "N/A"
				}
				if state.ThresholdValue != nil {
					limitStr = fmt.Sprintf("%.2f", *state.ThresholdValue)
				} else {
					limitStr = "N/A"
				}
				sb.WriteString(fmt.Sprintf("    Threshold: %s (value=%s, limit=%s)\n",
					state.ThresholdKey, valueStr, limitStr))
			}
			sb.WriteString(fmt.Sprintf("    Recovery mode: %s\n", state.RecoveryMode))
		}
		sb.WriteString("\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    status,
	}, nil
}

// DiagnoseEntityTool performs root cause analysis on a specific entity
type DiagnoseEntityTool struct{}

func (t *DiagnoseEntityTool) Name() string { return "degradation_diagnose" }
func (t *DiagnoseEntityTool) Description() string {
	return "Diagnose a specific degraded entity with root cause analysis"
}
func (t *DiagnoseEntityTool) Parameters() map[string]any {
	return map[string]any{
		"scope": map[string]any{
			"type":        "string",
			"description": "Entity scope: agent, ecosystem, or platform",
		},
		"entity_id": map[string]any{
			"type":        "integer",
			"description": "Entity ID (not required for platform scope)",
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *DiagnoseEntityTool) Execute(args map[string]any) (*tools.Result, error) {
	scopeStr, _ := args["scope"].(string)
	if scopeStr == "" {
		return &tools.Result{
			Success: false,
			Error:   "scope is required (agent, ecosystem, or platform)",
		}, nil
	}

	scope := DegradationScope(scopeStr)
	if scope != ScopeAgent && scope != ScopeEcosystem && scope != ScopePlatform {
		return &tools.Result{
			Success: false,
			Error:   "invalid scope: must be agent, ecosystem, or platform",
		}, nil
	}

	var entityID *int
	if eid, ok := args["entity_id"].(float64); ok {
		id := int(eid)
		entityID = &id
	}

	if scope != ScopePlatform && entityID == nil {
		return &tools.Result{
			Success: false,
			Error:   "entity_id is required for agent and ecosystem scopes",
		}, nil
	}

	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	diagnosis, err := DiagnoseEntity(ctx, scope, entityID, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if !diagnosis.Found {
		return &tools.Result{
			Success: true,
			Message: "No degradation state found for this entity. Entity may be healthy or never evaluated.",
			Data:    diagnosis,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("DIAGNOSIS REPORT\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	if diagnosis.EntityInfo != nil {
		sb.WriteString(fmt.Sprintf("Entity: %s (%s", diagnosis.EntityInfo.Name, diagnosis.EntityInfo.Type))
		if diagnosis.EntityInfo.ID > 0 {
			sb.WriteString(fmt.Sprintf(":%d", diagnosis.EntityInfo.ID))
		}
		sb.WriteString(")\n")

		if diagnosis.EntityInfo.Provider != "" {
			sb.WriteString(fmt.Sprintf("Provider: %s\n", diagnosis.EntityInfo.Provider))
		}
		if diagnosis.EntityInfo.Model != "" {
			sb.WriteString(fmt.Sprintf("Model: %s\n", diagnosis.EntityInfo.Model))
		}
	}

	if diagnosis.State != nil {
		sb.WriteString(fmt.Sprintf("\nStatus: %s\n", strings.ToUpper(string(diagnosis.State.Status))))
		sb.WriteString(fmt.Sprintf("Reason: %s\n", diagnosis.State.Reason))

		if diagnosis.State.ThresholdKey != "" {
			sb.WriteString("\nThreshold:\n")
			sb.WriteString(fmt.Sprintf("  Key: %s\n", diagnosis.State.ThresholdKey))
			if diagnosis.State.ActualValue != nil {
				sb.WriteString(fmt.Sprintf("  Value: %.2f\n", *diagnosis.State.ActualValue))
			}
			if diagnosis.State.ThresholdValue != nil {
				sb.WriteString(fmt.Sprintf("  Limit: %.2f\n", *diagnosis.State.ThresholdValue))
			}
		}

		sb.WriteString("\nRecovery:\n")
		sb.WriteString(fmt.Sprintf("  Mode: %s\n", diagnosis.State.RecoveryMode))
		sb.WriteString(fmt.Sprintf("  Attempts: %d\n", diagnosis.State.RecoveryAttempts))
	}

	if len(diagnosis.RecentEvents) > 0 {
		sb.WriteString("\nRecent Events (last 24h):\n")
		for _, e := range diagnosis.RecentEvents {
			sb.WriteString(fmt.Sprintf("  - %s: %s (%s -> %s)\n",
				e.CreatedAt.Format("2006-01-02 15:04"),
				e.EventType, e.PreviousStatus, e.NewStatus))
			if e.Reason != "" {
				reason := e.Reason
				if len(reason) > 80 {
					reason = reason[:80] + "..."
				}
				sb.WriteString(fmt.Sprintf("    %s\n", reason))
			}
		}
	}

	if len(diagnosis.Recommendations) > 0 {
		sb.WriteString("\nRecommendations:\n")
		for _, r := range diagnosis.Recommendations {
			sb.WriteString(fmt.Sprintf("  - %s\n", r))
		}
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    diagnosis,
	}, nil
}

// RecoverEcosystemTool recovers an ecosystem and optionally its agents
type RecoverEcosystemTool struct{}

func (t *RecoverEcosystemTool) Name() string { return "degradation_recover_ecosystem" }
func (t *RecoverEcosystemTool) Description() string {
	return "Recover an ecosystem and optionally its agents"
}
func (t *RecoverEcosystemTool) Parameters() map[string]any {
	return map[string]any{
		"ecosystem_id": map[string]any{
			"type":        "integer",
			"description": "ID of the ecosystem to recover",
		},
		"include_agents": map[string]any{
			"type":        "boolean",
			"description": "Also recover disabled agents in this ecosystem",
			"default":     true,
		},
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *RecoverEcosystemTool) Execute(args map[string]any) (*tools.Result, error) {
	ecosystemID, ok := args["ecosystem_id"].(float64)
	if !ok {
		return &tools.Result{
			Success: false,
			Error:   "ecosystem_id is required",
		}, nil
	}

	includeAgents := true
	if ia, ok := args["include_agents"].(bool); ok {
		includeAgents = ia
	}

	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), 5*time.Minute)
	defer cancel()

	result, err := RecoverEcosystem(ctx, int(ecosystemID), includeAgents, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("RECOVERY RESULTS\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	if result.EcosystemResult != nil {
		sb.WriteString(fmt.Sprintf("Ecosystem: %s - %s\n",
			result.EcosystemResult.Name, result.EcosystemResult.Status))
	}

	recovered := []AgentRecovery{}
	skipped := []AgentRecovery{}
	for _, a := range result.AgentResults {
		if a.Status == "recovered" {
			recovered = append(recovered, a)
		} else if a.Status == "skipped" {
			skipped = append(skipped, a)
		}
	}

	if len(recovered) > 0 {
		sb.WriteString(fmt.Sprintf("\nRecovered %d agent(s):\n", len(recovered)))
		for _, a := range recovered {
			sb.WriteString(fmt.Sprintf("  - %s\n", a.Name))
		}
	}

	if len(skipped) > 0 {
		sb.WriteString(fmt.Sprintf("\nSkipped %d agent(s):\n", len(skipped)))
		for _, a := range skipped {
			reason := a.Reason
			if reason == "" {
				reason = "N/A"
			}
			sb.WriteString(fmt.Sprintf("  - %s (%s)\n", a.Name, reason))
		}
	}

	if len(result.Errors) > 0 {
		sb.WriteString(fmt.Sprintf("\nErrors (%d):\n", len(result.Errors)))
		for _, e := range result.Errors {
			sb.WriteString(fmt.Sprintf("  - %s\n", e))
		}
	}

	return &tools.Result{
		Success: result.Success,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// RecoverAllTool attempts to recover all degraded/disabled entities
type RecoverAllTool struct{}

func (t *RecoverAllTool) Name() string { return "degradation_recover_all" }
func (t *RecoverAllTool) Description() string {
	return "Recover all degraded/disabled entities in the system"
}
func (t *RecoverAllTool) Parameters() map[string]any {
	return map[string]any{
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *RecoverAllTool) Execute(args map[string]any) (*tools.Result, error) {
	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), 10*time.Minute)
	defer cancel()

	result, err := RecoverAllEntities(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if len(result.Recovered) == 0 && len(result.Skipped) == 0 && len(result.Failed) == 0 {
		return &tools.Result{
			Success: true,
			Message: "No entities need recovery.",
			Data:    result,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("BULK RECOVERY RESULTS\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")
	sb.WriteString(fmt.Sprintf("Recovered: %d\n", len(result.Recovered)))
	sb.WriteString(fmt.Sprintf("Skipped: %d\n", len(result.Skipped)))
	sb.WriteString(fmt.Sprintf("Failed: %d\n", len(result.Failed)))

	if len(result.Recovered) > 0 {
		sb.WriteString("\nRecovered entities:\n")
		maxShow := 10
		for i, r := range result.Recovered {
			if i >= maxShow {
				sb.WriteString(fmt.Sprintf("  ... and %d more\n", len(result.Recovered)-maxShow))
				break
			}
			entityID := "nil"
			if r.EntityID != nil {
				entityID = fmt.Sprintf("%d", *r.EntityID)
			}
			sb.WriteString(fmt.Sprintf("  - %s:%s\n", r.Scope, entityID))
		}
	}

	if len(result.Skipped) > 0 {
		sb.WriteString("\nSkipped entities (need manual review):\n")
		maxShow := 5
		for i, s := range result.Skipped {
			if i >= maxShow {
				break
			}
			entityID := "nil"
			if s.EntityID != nil {
				entityID = fmt.Sprintf("%d", *s.EntityID)
			}
			sb.WriteString(fmt.Sprintf("  - %s:%s - %s\n", s.Scope, entityID, s.Reason))
		}
	}

	if len(result.Failed) > 0 {
		sb.WriteString("\nFailed recoveries:\n")
		maxShow := 5
		for i, f := range result.Failed {
			if i >= maxShow {
				break
			}
			entityID := "nil"
			if f.EntityID != nil {
				entityID = fmt.Sprintf("%d", *f.EntityID)
			}
			sb.WriteString(fmt.Sprintf("  - %s:%s - %s\n", f.Scope, entityID, f.Error))
		}
	}

	return &tools.Result{
		Success: result.Success,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// SelfHealingCheckTool runs the admin protection self-healing check
type SelfHealingCheckTool struct{}

func (t *SelfHealingCheckTool) Name() string { return "degradation_self_healing" }
func (t *SelfHealingCheckTool) Description() string {
	return "Run self-healing check for admin ecosystem protection"
}
func (t *SelfHealingCheckTool) Parameters() map[string]any {
	return map[string]any{
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *SelfHealingCheckTool) Execute(args map[string]any) (*tools.Result, error) {
	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	result, err := RunSelfHealingCheck(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if result.Error != "" {
		return &tools.Result{
			Success: false,
			Error:   result.Error,
			Data:    result,
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("SELF-HEALING CHECK RESULTS\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n")

	if result.AdminEcosystem != nil {
		sb.WriteString(fmt.Sprintf("\nAdmin Ecosystem: %s\n", result.AdminEcosystem.Status))
		if result.AdminEcosystem.ActionTaken != "" {
			sb.WriteString(fmt.Sprintf("  Action: %s\n", result.AdminEcosystem.ActionTaken))
		}
	}

	if result.SystemAgents != nil {
		sb.WriteString(fmt.Sprintf("\nSystem Agents: %s\n", result.SystemAgents.Status))
		for _, agent := range result.SystemAgents.Recovered {
			sb.WriteString(fmt.Sprintf("  - Recovered: %s\n", agent.Name))
		}
	}

	if result.DegradationStates != nil {
		sb.WriteString(fmt.Sprintf("\nDegradation States: %s\n", result.DegradationStates.Status))
		for _, cleared := range result.DegradationStates.Cleared {
			entityID := "nil"
			if cleared.EntityID != nil {
				entityID = fmt.Sprintf("%d", *cleared.EntityID)
			}
			sb.WriteString(fmt.Sprintf("  - Cleared: %s:%s\n", cleared.Scope, entityID))
		}
	}

	if result.AllHealthy {
		sb.WriteString("\n[OK] All systems healthy - no recovery needed.\n")
	} else {
		sb.WriteString("\n[!] Recovery actions were taken.\n")
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// ResetBackoffTool resets the self-healing backoff state
type ResetBackoffTool struct{}

func (t *ResetBackoffTool) Name() string        { return "degradation_reset_backoff" }
func (t *ResetBackoffTool) Description() string { return "Reset self-healing backoff state if paused" }
func (t *ResetBackoffTool) Parameters() map[string]any {
	return map[string]any{
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *ResetBackoffTool) Execute(args map[string]any) (*tools.Result, error) {
	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	// First get current state
	state, err := GetBackoffState(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Current Self-Healing State:\n")
	sb.WriteString(fmt.Sprintf("  Consecutive failures: %d\n", state.ConsecutiveFailures))
	sb.WriteString(fmt.Sprintf("  Paused: %t\n", state.Paused))
	if state.LastAttemptAt != "" {
		sb.WriteString(fmt.Sprintf("  Last attempt: %s\n", state.LastAttemptAt))
	}
	if state.LastFailureReason != "" {
		reason := state.LastFailureReason
		if len(reason) > 100 {
			reason = reason[:100] + "..."
		}
		sb.WriteString(fmt.Sprintf("  Last error: %s\n", reason))
	}

	// Reset backoff
	result, err := ResetBackoff(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if result.Success {
		sb.WriteString("\n[OK] Self-healing backoff reset successfully!\n")
		sb.WriteString(fmt.Sprintf("  Previous failures: %d\n", result.PreviousFailures))
		sb.WriteString(fmt.Sprintf("  Was paused: %t\n", result.WasPaused))
		sb.WriteString("\nSelf-healing will resume on next scheduled check (every 5 minutes).\n")
	} else {
		sb.WriteString(fmt.Sprintf("\n[X] Reset failed: %s\n", result.Error))
	}

	return &tools.Result{
		Success: result.Success,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// ClearGracePeriodTool clears the degradation grace period
type ClearGracePeriodTool struct{}

func (t *ClearGracePeriodTool) Name() string { return "degradation_clear_grace" }
func (t *ClearGracePeriodTool) Description() string {
	return "Clear degradation grace period to re-enable monitoring"
}
func (t *ClearGracePeriodTool) Parameters() map[string]any {
	return map[string]any{
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *ClearGracePeriodTool) Execute(args map[string]any) (*tools.Result, error) {
	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	result, err := ClearGracePeriod(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var msg string
	if result.Success {
		msg = "[OK] Grace period cleared successfully.\nDegradation monitoring is now active."
	} else {
		msg = fmt.Sprintf("[X] Failed to clear grace period: %s", result.Error)
	}

	return &tools.Result{
		Success: result.Success,
		Message: msg,
		Data:    result,
	}, nil
}

// ListEcosystemsTool lists all ecosystems with their status
type ListEcosystemsTool struct{}

func (t *ListEcosystemsTool) Name() string { return "degradation_list_ecosystems" }
func (t *ListEcosystemsTool) Description() string {
	return "List all ecosystems with their active/inactive status"
}
func (t *ListEcosystemsTool) Parameters() map[string]any {
	return map[string]any{
		"env": map[string]any{
			"type":        "string",
			"description": "Environment (dev or prod)",
			"default":     "dev",
		},
	}
}

func (t *ListEcosystemsTool) Execute(args map[string]any) (*tools.Result, error) {
	env, _ := args["env"].(string)
	if env == "" {
		env = "dev"
	}

	ctx, cancel := context.WithTimeout(context.Background(), DefaultTimeout())
	defer cancel()

	ecosystems, err := ListEcosystems(ctx, env)
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("Available Ecosystems\n")
	sb.WriteString(strings.Repeat("=", 50) + "\n\n")

	for _, eco := range ecosystems {
		status := "active"
		if !eco.IsActive {
			status = "INACTIVE"
		}
		sb.WriteString(fmt.Sprintf("  %d: %s [%s]\n", eco.ID, eco.Name, status))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    ecosystems,
	}, nil
}
