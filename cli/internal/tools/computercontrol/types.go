// Package computercontrol provides computer control functionality for the CLI.
// This enables remote agents to control the user's computer via screenshots
// and mouse/keyboard actions.
package computercontrol

import (
	"time"
)

// ControlSession represents an active control session
type ControlSession struct {
	SessionID     string    `json:"session_id"`
	ServerURL     string    `json:"server_url"`
	WebSocketURL  string    `json:"websocket_url"`
	Connected     bool      `json:"connected"`
	ConnectedAt   time.Time `json:"connected_at,omitempty"`
	DisplayWidth  int       `json:"display_width"`
	DisplayHeight int       `json:"display_height"`
}

// PermissionConfig defines what actions are allowed
type PermissionConfig struct {
	Mode           string   `json:"mode"`            // per_action, auto_approve, supervised
	AllowedAgents  []string `json:"allowed_agents"`  // Agent slugs (empty = all)
	AllowedActions []string `json:"allowed_actions"` // screenshot, click, type, etc.
	BlockedRegions []Region `json:"blocked_regions"` // Screen regions to never capture
	SessionTimeout int      `json:"session_timeout_minutes"`
}

// DefaultPermissionConfig returns a secure default configuration
func DefaultPermissionConfig() PermissionConfig {
	return PermissionConfig{
		Mode:           "per_action",
		AllowedAgents:  []string{},
		AllowedActions: []string{"screenshot", "click", "type", "key", "scroll", "move"},
		BlockedRegions: []Region{},
		SessionTimeout: 60,
	}
}

// Region defines a screen region
type Region struct {
	X      int `json:"x"`
	Y      int `json:"y"`
	Width  int `json:"width"`
	Height int `json:"height"`
}

// ControlAction represents an action request from the server
type ControlAction struct {
	Type            string   `json:"type"`             // "action"
	Action          string   `json:"action"`           // screenshot, left_click, type, etc.
	ActionID        string   `json:"action_id"`        // Unique action identifier
	Coordinate      []int    `json:"coordinate"`       // [x, y]
	Text            string   `json:"text"`             // For type/key actions
	Modifiers       []string `json:"modifiers"`        // ctrl, alt, shift
	ScrollDirection string   `json:"scroll_direction"` // up, down, left, right
	ScrollAmount    int      `json:"scroll_amount"`
	Region          *Region  `json:"region"` // For screenshot region
}

// ActionResult is sent back to server after action execution
type ActionResult struct {
	Type     string `json:"type"`      // "action_result"
	ActionID string `json:"action_id"` // Matches the request
	Success  bool   `json:"success"`
	Error    string `json:"error,omitempty"`
	Image    string `json:"image,omitempty"` // Base64 PNG screenshot
	Width    int    `json:"width,omitempty"`
	Height   int    `json:"height,omitempty"`
}

// HeartbeatMessage is sent periodically to keep the connection alive
type HeartbeatMessage struct {
	Type string `json:"type"` // "heartbeat"
}

// HeartbeatAck is the server's response to a heartbeat
type HeartbeatAck struct {
	Type string `json:"type"` // "heartbeat_ack"
}

// SessionRegistrationRequest is sent to register a new session
type SessionRegistrationRequest struct {
	ClientName       string           `json:"client_name"`
	Hostname         string           `json:"hostname"`
	OSType           string           `json:"os_type"`
	DisplayWidth     int              `json:"display_width"`
	DisplayHeight    int              `json:"display_height"`
	ScaleFactor      float64          `json:"scale_factor"`
	CLIInstanceID    string           `json:"cli_instance_id,omitempty"`
	PermissionConfig PermissionConfig `json:"permission_config"`
}

// SessionRegistrationResponse is returned after registering
type SessionRegistrationResponse struct {
	SessionID    string `json:"session_id"`
	WebSocketURL string `json:"websocket_url"`
}

// PermissionRequest is shown to the user for approval
type PermissionRequest struct {
	ActionID    string `json:"action_id"`
	Action      string `json:"action"`
	Description string `json:"description"`
	AgentName   string `json:"agent_name,omitempty"`
}

// PermissionResponse is sent after user approves/denies
type PermissionResponse struct {
	Type     string `json:"type"` // "permission_response"
	ActionID string `json:"action_id"`
	Approved bool   `json:"approved"`
}

// OversightStatus provides transparency into Guard monitoring
type OversightStatus struct {
	Mode            string    `json:"mode"`             // auto, guard_monitored, human_required
	GuardConnected  bool      `json:"guard_connected"`  // Whether Guard is monitoring
	ActionsExecuted int       `json:"actions_executed"` // Total actions in session
	ActionsFlagged  int       `json:"actions_flagged"`  // Actions flagged by Guard
	ActionsBlocked  int       `json:"actions_blocked"`  // Actions blocked by Guard
	RiskLevel       string    `json:"risk_level"`       // low, medium, high
	CumulativeRisk  float64   `json:"cumulative_risk"`  // Cumulative risk score
	LastActivity    time.Time `json:"last_activity"`    // Last action timestamp
}

// ActionFeedEntry represents an action in the live feed
type ActionFeedEntry struct {
	Timestamp   time.Time `json:"timestamp"`
	ActionType  string    `json:"action_type"`
	Target      string    `json:"target,omitempty"` // Target window/app
	RiskScore   float64   `json:"risk_score"`
	RiskTier    string    `json:"risk_tier"` // auto, guard_async, guard_sync, human
	Verdict     string    `json:"verdict"`   // ok, flagged, blocked
	VerdictNote string    `json:"verdict_note,omitempty"`
}

// OversightStatusResponse from the server API
type OversightStatusResponse struct {
	SessionID       string    `json:"session_id"`
	Status          string    `json:"status"`
	ActionsExecuted int       `json:"actions_executed"`
	ActionsFlagged  int       `json:"actions_flagged"`
	ActionsBlocked  int       `json:"actions_blocked"`
	CumulativeRisk  float64   `json:"cumulative_risk"`
	PeakRisk        float64   `json:"peak_risk"`
	RiskLevel       string    `json:"risk_level"`
	GuardConnected  bool      `json:"guard_connected"`
	LastActivityAt  time.Time `json:"last_activity_at"`
}
