// Package degradation provides tools for managing system degradation states and self-healing.
// It enables viewing, diagnosing, and recovering degraded or disabled entities.
package degradation

import (
	"time"
)

// DegradationScope represents the scope of a degradation state
type DegradationScope string

const (
	ScopePlatform  DegradationScope = "platform"
	ScopeEcosystem DegradationScope = "ecosystem"
	ScopeAgent     DegradationScope = "agent"
)

// DegradationStatus represents the status of an entity
type DegradationStatus string

const (
	StatusHealthy  DegradationStatus = "healthy"
	StatusDegraded DegradationStatus = "degraded"
	StatusDisabled DegradationStatus = "disabled"
)

// RecoveryMode represents how an entity should be recovered
type RecoveryMode string

const (
	RecoveryAuto   RecoveryMode = "auto"
	RecoveryAgent  RecoveryMode = "agent"
	RecoveryManual RecoveryMode = "manual"
)

// DegradationState represents the degradation state of an entity
type DegradationState struct {
	ID               int               `json:"id"`
	Scope            DegradationScope  `json:"scope"`
	EntityID         *int              `json:"entity_id,omitempty"`
	EntityName       string            `json:"entity_name,omitempty"`
	Status           DegradationStatus `json:"status"`
	Reason           string            `json:"reason,omitempty"`
	ThresholdKey     string            `json:"threshold_key,omitempty"`
	ThresholdValue   *float64          `json:"threshold_value,omitempty"`
	ActualValue      *float64          `json:"actual_value,omitempty"`
	RecoveryMode     RecoveryMode      `json:"recovery_mode"`
	RecoveryAttempts int               `json:"recovery_attempts"`
	CreatedAt        time.Time         `json:"created_at"`
	UpdatedAt        time.Time         `json:"updated_at"`
}

// DegradationEvent represents a state change event
type DegradationEvent struct {
	ID             int              `json:"id"`
	Scope          DegradationScope `json:"scope"`
	EntityID       *int             `json:"entity_id,omitempty"`
	EventType      string           `json:"event_type"`
	PreviousStatus string           `json:"previous_status"`
	NewStatus      string           `json:"new_status"`
	Reason         string           `json:"reason,omitempty"`
	CreatedAt      time.Time        `json:"created_at"`
}

// StatusResult represents the result of viewing degradation status
type StatusResult struct {
	TotalDegraded int                           `json:"total_degraded"`
	ByStatus      map[string][]DegradationState `json:"by_status"`
	Healthy       bool                          `json:"healthy"`
	Message       string                        `json:"message,omitempty"`
}

// DiagnosisResult represents the result of diagnosing an entity
type DiagnosisResult struct {
	Found           bool               `json:"found"`
	State           *DegradationState  `json:"state,omitempty"`
	EntityInfo      *EntityInfo        `json:"entity_info,omitempty"`
	RecentEvents    []DegradationEvent `json:"recent_events,omitempty"`
	Recommendations []string           `json:"recommendations,omitempty"`
	Message         string             `json:"message,omitempty"`
}

// EntityInfo contains additional entity information
type EntityInfo struct {
	Type     string `json:"type"` // "agent", "ecosystem", "platform"
	ID       int    `json:"id,omitempty"`
	Name     string `json:"name"`
	Provider string `json:"provider,omitempty"`
	Model    string `json:"model,omitempty"`
	IsActive bool   `json:"is_active"`
}

// RecoveryResult represents the result of a recovery operation
type RecoveryResult struct {
	Success         bool               `json:"success"`
	EcosystemResult *EcosystemRecovery `json:"ecosystem,omitempty"`
	AgentResults    []AgentRecovery    `json:"agents,omitempty"`
	Errors          []string           `json:"errors,omitempty"`
	Message         string             `json:"message,omitempty"`
}

// EcosystemRecovery represents recovery status for an ecosystem
type EcosystemRecovery struct {
	ID     int    `json:"id"`
	Name   string `json:"name"`
	Status string `json:"status"` // "recovered", "skipped", "failed"
	Error  string `json:"error,omitempty"`
}

// AgentRecovery represents recovery status for an agent
type AgentRecovery struct {
	ID     int    `json:"id"`
	Name   string `json:"name"`
	Slug   string `json:"slug"`
	Status string `json:"status"` // "recovered", "skipped", "failed"
	Reason string `json:"reason,omitempty"`
}

// BulkRecoveryResult represents results from recovering all entities
type BulkRecoveryResult struct {
	Success   bool              `json:"success"`
	Recovered []RecoveredEntity `json:"recovered"`
	Skipped   []SkippedEntity   `json:"skipped"`
	Failed    []FailedEntity    `json:"failed"`
	Message   string            `json:"message,omitempty"`
}

// RecoveredEntity represents a successfully recovered entity
type RecoveredEntity struct {
	Scope    DegradationScope `json:"scope"`
	EntityID *int             `json:"entity_id,omitempty"`
}

// SkippedEntity represents an entity that was skipped during recovery
type SkippedEntity struct {
	Scope    DegradationScope `json:"scope"`
	EntityID *int             `json:"entity_id,omitempty"`
	Reason   string           `json:"reason"`
}

// FailedEntity represents an entity that failed to recover
type FailedEntity struct {
	Scope    DegradationScope `json:"scope"`
	EntityID *int             `json:"entity_id,omitempty"`
	Error    string           `json:"error"`
}

// SelfHealingResult represents the result of a self-healing check
type SelfHealingResult struct {
	Success           bool                    `json:"success"`
	AdminEcosystem    *AdminEcosystemStatus   `json:"admin_ecosystem,omitempty"`
	SystemAgents      *SystemAgentsStatus     `json:"system_agents,omitempty"`
	DegradationStates *DegradationClearStatus `json:"degradation_states,omitempty"`
	AllHealthy        bool                    `json:"all_healthy"`
	Message           string                  `json:"message,omitempty"`
	Error             string                  `json:"error,omitempty"`
}

// AdminEcosystemStatus represents the admin ecosystem health status
type AdminEcosystemStatus struct {
	Status      string `json:"status"` // "ok", "recovered", "error"
	ActionTaken string `json:"action_taken,omitempty"`
}

// SystemAgentsStatus represents the status of system agents
type SystemAgentsStatus struct {
	Status    string          `json:"status"` // "ok", "recovered", "error"
	Recovered []AgentRecovery `json:"recovered,omitempty"`
}

// DegradationClearStatus represents cleared degradation states
type DegradationClearStatus struct {
	Status  string          `json:"status"` // "ok", "cleared", "error"
	Cleared []ClearedEntity `json:"cleared,omitempty"`
}

// ClearedEntity represents a cleared degradation state
type ClearedEntity struct {
	Scope    DegradationScope `json:"scope"`
	EntityID *int             `json:"entity_id,omitempty"`
}

// BackoffState represents the self-healing backoff state
type BackoffState struct {
	ConsecutiveFailures int    `json:"consecutive_failures"`
	Paused              bool   `json:"paused"`
	LastAttemptAt       string `json:"last_attempt_at,omitempty"`
	LastFailureReason   string `json:"last_failure_reason,omitempty"`
}

// BackoffResetResult represents the result of resetting backoff
type BackoffResetResult struct {
	Success          bool   `json:"success"`
	PreviousFailures int    `json:"previous_failures"`
	WasPaused        bool   `json:"was_paused"`
	Error            string `json:"error,omitempty"`
}

// GracePeriodResult represents the result of clearing the grace period
type GracePeriodResult struct {
	Success bool   `json:"success"`
	Message string `json:"message,omitempty"`
	Error   string `json:"error,omitempty"`
}

// EcosystemInfo represents basic ecosystem information
type EcosystemInfo struct {
	ID       int    `json:"id"`
	Name     string `json:"name"`
	Slug     string `json:"slug"`
	IsActive bool   `json:"is_active"`
}
