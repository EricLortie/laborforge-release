package computercontrol

import (
	"bytes"
	"encoding/json"
	"fmt"
	"net/http"
	"os"
	"runtime"
	"strings"
	"sync"
	"time"

	"github.com/gorilla/websocket"
)

// Daemon manages the computer control WebSocket connection
type Daemon struct {
	serverURL        string
	session          *ControlSession
	executor         *ActionExecutor
	conn             *websocket.Conn
	stopChan         chan struct{}
	doneChan         chan struct{}
	mu               sync.Mutex
	running          bool
	reconnectWait    time.Duration
	maxReconnect     int
	oversightTracker *OversightTracker
}

// DaemonConfig holds daemon configuration
type DaemonConfig struct {
	ServerURL        string           `json:"server_url"`
	ClientName       string           `json:"client_name"`
	PermissionConfig PermissionConfig `json:"permission_config"`
	CLIInstanceID    string           `json:"cli_instance_id,omitempty"`
	EcosystemID      int              `json:"ecosystem_id,omitempty"`
}

// NewDaemon creates a new computer control daemon
func NewDaemon(config DaemonConfig) *Daemon {
	return &Daemon{
		serverURL:        config.ServerURL,
		executor:         NewActionExecutor(config.PermissionConfig),
		stopChan:         make(chan struct{}),
		doneChan:         make(chan struct{}),
		reconnectWait:    5 * time.Second,
		maxReconnect:     10,
		oversightTracker: NewOversightTracker(),
		session: &ControlSession{
			ServerURL: config.ServerURL,
		},
	}
}

// Start initiates the daemon connection
func (d *Daemon) Start(config DaemonConfig) error {
	d.mu.Lock()
	if d.running {
		d.mu.Unlock()
		return fmt.Errorf("daemon already running")
	}
	d.running = true
	d.mu.Unlock()

	// Register session with server
	session, err := d.registerSession(config)
	if err != nil {
		d.running = false
		return fmt.Errorf("failed to register session: %w", err)
	}
	d.session = session

	// Connect WebSocket
	if err := d.connectWebSocket(); err != nil {
		d.running = false
		return fmt.Errorf("failed to connect WebSocket: %w", err)
	}

	// Start message loop in background
	go d.messageLoop()

	return nil
}

// Stop gracefully shuts down the daemon
func (d *Daemon) Stop() error {
	d.mu.Lock()
	if !d.running {
		d.mu.Unlock()
		return nil
	}
	d.mu.Unlock()

	close(d.stopChan)

	// Wait for message loop to finish
	select {
	case <-d.doneChan:
	case <-time.After(5 * time.Second):
		// Force close
	}

	d.mu.Lock()
	defer d.mu.Unlock()

	if d.conn != nil {
		d.conn.WriteMessage(websocket.CloseMessage,
			websocket.FormatCloseMessage(websocket.CloseNormalClosure, "daemon stopped"))
		d.conn.Close()
		d.conn = nil
	}

	d.running = false
	return nil
}

// IsRunning returns the daemon's running state
func (d *Daemon) IsRunning() bool {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.running
}

// GetSession returns the current session info
func (d *Daemon) GetSession() *ControlSession {
	d.mu.Lock()
	defer d.mu.Unlock()
	return d.session
}

func (d *Daemon) registerSession(config DaemonConfig) (*ControlSession, error) {
	// Get display info (uses GetScreenSize from executor_cgo or executor_nocgo)
	width, height := GetScreenSize()

	// Get hostname
	hostname, _ := os.Hostname()

	// Build registration request
	req := SessionRegistrationRequest{
		ClientName:       config.ClientName,
		Hostname:         hostname,
		OSType:           runtime.GOOS,
		DisplayWidth:     width,
		DisplayHeight:    height,
		ScaleFactor:      1.0, // TODO: detect actual scale factor
		CLIInstanceID:    config.CLIInstanceID,
		PermissionConfig: config.PermissionConfig,
	}

	url := fmt.Sprintf("%s/api/computer-control/sessions/register", d.serverURL)

	body, err := json.Marshal(req)
	if err != nil {
		return nil, fmt.Errorf("failed to marshal request: %w", err)
	}

	// Create request with proper headers
	httpReq, err := http.NewRequest("POST", url, bytes.NewReader(body))
	if err != nil {
		return nil, fmt.Errorf("failed to create request: %w", err)
	}
	httpReq.Header.Set("Content-Type", "application/json")
	if config.EcosystemID > 0 {
		httpReq.Header.Set("X-Ecosystem-ID", fmt.Sprintf("%d", config.EcosystemID))
	}

	resp, err := http.DefaultClient.Do(httpReq)
	if err != nil {
		return nil, fmt.Errorf("failed to register: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("registration failed with status: %d", resp.StatusCode)
	}

	var response SessionRegistrationResponse
	if err := json.NewDecoder(resp.Body).Decode(&response); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	// Construct full WebSocket URL from server URL and relative path
	wsURL := response.WebSocketURL
	if !strings.HasPrefix(wsURL, "ws://") && !strings.HasPrefix(wsURL, "wss://") {
		// Convert http://... to ws://... or https://... to wss://...
		baseURL := d.serverURL
		if strings.HasPrefix(baseURL, "https://") {
			baseURL = "wss://" + strings.TrimPrefix(baseURL, "https://")
		} else if strings.HasPrefix(baseURL, "http://") {
			baseURL = "ws://" + strings.TrimPrefix(baseURL, "http://")
		}
		// Remove trailing slash from base
		baseURL = strings.TrimSuffix(baseURL, "/")
		// Ensure relative path starts with /
		if !strings.HasPrefix(wsURL, "/") {
			wsURL = "/" + wsURL
		}
		wsURL = baseURL + wsURL
	}

	return &ControlSession{
		SessionID:     response.SessionID,
		ServerURL:     d.serverURL,
		WebSocketURL:  wsURL,
		DisplayWidth:  width,
		DisplayHeight: height,
	}, nil
}

func (d *Daemon) connectWebSocket() error {
	if d.session == nil || d.session.WebSocketURL == "" {
		return fmt.Errorf("no WebSocket URL available")
	}

	conn, _, err := websocket.DefaultDialer.Dial(d.session.WebSocketURL, nil)
	if err != nil {
		return fmt.Errorf("WebSocket dial failed: %w", err)
	}

	d.mu.Lock()
	d.conn = conn
	d.session.Connected = true
	d.session.ConnectedAt = time.Now()
	d.mu.Unlock()

	// Start heartbeat
	go d.heartbeatLoop()

	return nil
}

func (d *Daemon) messageLoop() {
	defer close(d.doneChan)

	reconnectAttempts := 0

	for {
		select {
		case <-d.stopChan:
			return
		default:
		}

		d.mu.Lock()
		conn := d.conn
		d.mu.Unlock()

		if conn == nil {
			// Try to reconnect
			if reconnectAttempts >= d.maxReconnect {
				fmt.Printf("Max reconnection attempts reached, stopping daemon\n")
				return
			}
			reconnectAttempts++
			time.Sleep(d.reconnectWait)
			if err := d.connectWebSocket(); err != nil {
				fmt.Printf("Reconnection attempt %d failed: %v\n", reconnectAttempts, err)
				continue
			}
			reconnectAttempts = 0
			continue
		}

		// Read message
		_, message, err := conn.ReadMessage()
		if err != nil {
			if websocket.IsCloseError(err, websocket.CloseNormalClosure, websocket.CloseGoingAway) {
				return
			}
			fmt.Printf("WebSocket read error: %v\n", err)
			d.mu.Lock()
			d.conn = nil
			d.session.Connected = false
			d.mu.Unlock()
			continue
		}

		// Parse message
		var msg map[string]interface{}
		if err := json.Unmarshal(message, &msg); err != nil {
			fmt.Printf("Failed to parse message: %v\n", err)
			continue
		}

		// Handle message by type
		msgType, _ := msg["type"].(string)
		switch msgType {
		case "action":
			d.handleAction(message)
		case "heartbeat_ack":
			// Heartbeat acknowledged
		case "session_ended":
			fmt.Println("Session ended by server")
			return
		default:
			fmt.Printf("Unknown message type: %s\n", msgType)
		}
	}
}

func (d *Daemon) handleAction(message []byte) {
	var action ControlAction
	if err := json.Unmarshal(message, &action); err != nil {
		fmt.Printf("Failed to parse action: %v\n", err)
		return
	}

	// Check if action requires user approval based on permission mode
	// For now, execute directly - per_action mode would show a prompt
	// TODO: Implement per_action approval flow

	// Execute the action
	result := d.executor.Execute(action)

	// Record action for oversight tracking
	if d.oversightTracker != nil {
		entry := ActionFeedEntry{
			Timestamp:  time.Now(),
			ActionType: action.Action,
			Verdict:    "ok",
		}
		if !result.Success {
			entry.Verdict = "blocked"
		}
		d.oversightTracker.RecordAction(entry)
	}

	// Send result back
	d.sendResult(result)
}

func (d *Daemon) sendResult(result ActionResult) {
	d.mu.Lock()
	conn := d.conn
	d.mu.Unlock()

	if conn == nil {
		fmt.Printf("Cannot send result: not connected\n")
		return
	}

	data, err := json.Marshal(result)
	if err != nil {
		fmt.Printf("Failed to marshal result: %v\n", err)
		return
	}

	if err := conn.WriteMessage(websocket.TextMessage, data); err != nil {
		fmt.Printf("Failed to send result: %v\n", err)
	}
}

func (d *Daemon) heartbeatLoop() {
	ticker := time.NewTicker(30 * time.Second)
	defer ticker.Stop()

	for {
		select {
		case <-d.stopChan:
			return
		case <-ticker.C:
			d.mu.Lock()
			conn := d.conn
			d.mu.Unlock()

			if conn == nil {
				return
			}

			heartbeat := HeartbeatMessage{Type: "heartbeat"}
			data, _ := json.Marshal(heartbeat)
			if err := conn.WriteMessage(websocket.TextMessage, data); err != nil {
				fmt.Printf("Failed to send heartbeat: %v\n", err)
				return
			}
		}
	}
}

// OversightTracker tracks oversight status for transparency
type OversightTracker struct {
	mu              sync.RWMutex
	actionsExecuted int
	actionsFlagged  int
	actionsBlocked  int
	cumulativeRisk  float64
	peakRisk        float64
	lastActivity    time.Time
	guardConnected  bool
	actionFeed      []ActionFeedEntry
	maxFeedSize     int
}

// NewOversightTracker creates a new oversight tracker
func NewOversightTracker() *OversightTracker {
	return &OversightTracker{
		maxFeedSize: 100, // Keep last 100 actions
		actionFeed:  make([]ActionFeedEntry, 0, 100),
	}
}

// RecordAction records an action for oversight tracking
func (ot *OversightTracker) RecordAction(entry ActionFeedEntry) {
	ot.mu.Lock()
	defer ot.mu.Unlock()

	ot.actionsExecuted++
	ot.lastActivity = entry.Timestamp
	ot.cumulativeRisk += entry.RiskScore
	if entry.RiskScore > ot.peakRisk {
		ot.peakRisk = entry.RiskScore
	}

	switch entry.Verdict {
	case "flagged":
		ot.actionsFlagged++
	case "blocked":
		ot.actionsBlocked++
	}

	// Add to feed, maintaining max size
	if len(ot.actionFeed) >= ot.maxFeedSize {
		ot.actionFeed = ot.actionFeed[1:]
	}
	ot.actionFeed = append(ot.actionFeed, entry)
}

// GetStatus returns the current oversight status
func (ot *OversightTracker) GetStatus() OversightStatus {
	ot.mu.RLock()
	defer ot.mu.RUnlock()

	// Calculate risk level
	var riskLevel string
	switch {
	case ot.actionsBlocked > 0 || ot.peakRisk > 15:
		riskLevel = "high"
	case ot.actionsFlagged > 0 || ot.cumulativeRisk > 20:
		riskLevel = "medium"
	default:
		riskLevel = "low"
	}

	mode := "auto"
	if ot.guardConnected {
		mode = "guard_monitored"
	}

	return OversightStatus{
		Mode:            mode,
		GuardConnected:  ot.guardConnected,
		ActionsExecuted: ot.actionsExecuted,
		ActionsFlagged:  ot.actionsFlagged,
		ActionsBlocked:  ot.actionsBlocked,
		RiskLevel:       riskLevel,
		CumulativeRisk:  ot.cumulativeRisk,
		LastActivity:    ot.lastActivity,
	}
}

// GetRecentActions returns recent actions from the feed
func (ot *OversightTracker) GetRecentActions(limit int) []ActionFeedEntry {
	ot.mu.RLock()
	defer ot.mu.RUnlock()

	if limit <= 0 || limit > len(ot.actionFeed) {
		limit = len(ot.actionFeed)
	}

	start := len(ot.actionFeed) - limit
	if start < 0 {
		start = 0
	}

	result := make([]ActionFeedEntry, limit)
	copy(result, ot.actionFeed[start:])
	return result
}

// SetGuardConnected updates the Guard connection status
func (ot *OversightTracker) SetGuardConnected(connected bool) {
	ot.mu.Lock()
	defer ot.mu.Unlock()
	ot.guardConnected = connected
}

// Global daemon instance for CLI access
var (
	globalDaemon *Daemon
	daemonMu     sync.Mutex
)

// GetGlobalDaemon returns the global daemon instance
func GetGlobalDaemon() *Daemon {
	daemonMu.Lock()
	defer daemonMu.Unlock()
	return globalDaemon
}

// SetGlobalDaemon sets the global daemon instance
func SetGlobalDaemon(d *Daemon) {
	daemonMu.Lock()
	defer daemonMu.Unlock()
	globalDaemon = d
}

// GetOversightStatus returns the current oversight status for display
func (d *Daemon) GetOversightStatus() OversightStatus {
	if d.oversightTracker == nil {
		return OversightStatus{}
	}
	return d.oversightTracker.GetStatus()
}

// GetRecentActions returns recent actions for the action feed
func (d *Daemon) GetRecentActions(limit int) []ActionFeedEntry {
	if d.oversightTracker == nil {
		return nil
	}
	return d.oversightTracker.GetRecentActions(limit)
}

// DisplayOversightStatus prints the current oversight status to console
func (d *Daemon) DisplayOversightStatus() {
	status := d.GetOversightStatus()

	fmt.Println("\n=== Control Session Oversight ===")
	fmt.Printf("Mode:         %s\n", status.Mode)
	fmt.Printf("Guard:        %s\n", formatBool(status.GuardConnected, "Connected", "Not Connected"))
	fmt.Printf("Actions:      %d executed, %d flagged, %d blocked\n",
		status.ActionsExecuted, status.ActionsFlagged, status.ActionsBlocked)
	fmt.Printf("Risk Level:   %s (cumulative: %.1f)\n", status.RiskLevel, status.CumulativeRisk)
	if !status.LastActivity.IsZero() {
		fmt.Printf("Last Action:  %s\n", status.LastActivity.Format(time.RFC3339))
	}
	fmt.Println("=================================")
}

// DisplayActionFeed prints recent actions to console
func (d *Daemon) DisplayActionFeed(limit int) {
	actions := d.GetRecentActions(limit)

	fmt.Println("\n=== Recent Actions ===")
	if len(actions) == 0 {
		fmt.Println("No actions recorded yet")
		return
	}

	for _, action := range actions {
		verdictIcon := "✓"
		switch action.Verdict {
		case "flagged":
			verdictIcon = "⚠"
		case "blocked":
			verdictIcon = "✗"
		}

		target := action.Target
		if target == "" {
			target = "unknown"
		}

		fmt.Printf("[%s] %s %s: %s → %s %s\n",
			action.Timestamp.Format("15:04:05"),
			verdictIcon,
			action.ActionType,
			target,
			action.Verdict,
			formatRiskTier(action.RiskTier))
	}
	fmt.Println("====================")
}

// formatBool returns a formatted string based on boolean value
func formatBool(value bool, trueStr, falseStr string) string {
	if value {
		return trueStr
	}
	return falseStr
}

// formatRiskTier returns a formatted risk tier string
func formatRiskTier(tier string) string {
	switch tier {
	case "auto":
		return "(auto)"
	case "guard_async":
		return "(async)"
	case "guard_sync":
		return "(sync)"
	case "human":
		return "(human)"
	default:
		return ""
	}
}
