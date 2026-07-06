package computercontrol

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/tools"
)

// StartControlTool starts a computer control session
type StartControlTool struct{}

func (t *StartControlTool) Name() string {
	return "start_control"
}

func (t *StartControlTool) Description() string {
	return "Start a computer control session, allowing remote agents to control this computer via screenshots and mouse/keyboard actions"
}

func (t *StartControlTool) Parameters() map[string]interface{} {
	return map[string]interface{}{
		"type": "object",
		"properties": map[string]interface{}{
			"server_url": map[string]interface{}{
				"type":        "string",
				"description": "LaborForge server URL (default: http://localhost:17000)",
			},
			"client_name": map[string]interface{}{
				"type":        "string",
				"description": "Name for this client (default: hostname)",
			},
			"permission_mode": map[string]interface{}{
				"type":        "string",
				"description": "Permission mode: per_action (ask each time), auto_approve (allow all), supervised (human watches)",
				"enum":        []string{"per_action", "auto_approve", "supervised"},
			},
			"allowed_actions": map[string]interface{}{
				"type":        "array",
				"items":       map[string]interface{}{"type": "string"},
				"description": "Actions to allow: screenshot, click, type, key, scroll, move (default: all)",
			},
			"ecosystem_id": map[string]interface{}{
				"type":        "integer",
				"description": "Ecosystem ID to associate with this session",
			},
		},
		"required": []string{},
	}
}

func (t *StartControlTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:  tools.CategoryComputerControl,
		Dangerous: false,
	}
}

func (t *StartControlTool) Execute(args map[string]interface{}) (*tools.Result, error) {
	// Check if daemon is already running
	if daemon := GetGlobalDaemon(); daemon != nil && daemon.IsRunning() {
		session := daemon.GetSession()
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("Control session already running (session_id: %s)", session.SessionID),
		}, nil
	}

	// Parse arguments
	serverURL := "http://localhost:17000"
	if url, ok := args["server_url"].(string); ok && url != "" {
		serverURL = url
	}

	clientName := "LaborForge CLI"
	if name, ok := args["client_name"].(string); ok && name != "" {
		clientName = name
	}

	permissionMode := "per_action"
	if mode, ok := args["permission_mode"].(string); ok && mode != "" {
		permissionMode = mode
	}

	allowedActions := []string{"screenshot", "click", "type", "key", "scroll", "move"}
	if actions, ok := args["allowed_actions"].([]interface{}); ok && len(actions) > 0 {
		allowedActions = make([]string, len(actions))
		for i, a := range actions {
			allowedActions[i] = fmt.Sprintf("%v", a)
		}
	}

	ecosystemID := 0
	if id, ok := args["ecosystem_id"].(float64); ok {
		ecosystemID = int(id)
	}

	// Create daemon config
	config := DaemonConfig{
		ServerURL:  serverURL,
		ClientName: clientName,
		PermissionConfig: PermissionConfig{
			Mode:           permissionMode,
			AllowedActions: allowedActions,
			BlockedRegions: []Region{},
			SessionTimeout: 60,
		},
		EcosystemID: ecosystemID,
	}

	// Create and start daemon
	daemon := NewDaemon(config)
	if err := daemon.Start(config); err != nil {
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("Failed to start control session: %v", err),
		}, nil
	}

	// Store global daemon
	SetGlobalDaemon(daemon)

	session := daemon.GetSession()
	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Control session started successfully"),
		Data: map[string]interface{}{
			"session_id":     session.SessionID,
			"server_url":     session.ServerURL,
			"display_width":  session.DisplayWidth,
			"display_height": session.DisplayHeight,
			"connected":      session.Connected,
		},
	}, nil
}

// StopControlTool stops the computer control session
type StopControlTool struct{}

func (t *StopControlTool) Name() string {
	return "stop_control"
}

func (t *StopControlTool) Description() string {
	return "Stop the current computer control session"
}

func (t *StopControlTool) Parameters() map[string]interface{} {
	return map[string]interface{}{
		"type":       "object",
		"properties": map[string]interface{}{},
		"required":   []string{},
	}
}

func (t *StopControlTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:  tools.CategoryComputerControl,
		Dangerous: false,
	}
}

func (t *StopControlTool) Execute(args map[string]interface{}) (*tools.Result, error) {
	daemon := GetGlobalDaemon()
	if daemon == nil || !daemon.IsRunning() {
		return &tools.Result{
			Success: false,
			Message: "No control session is running",
		}, nil
	}

	session := daemon.GetSession()
	sessionID := ""
	if session != nil {
		sessionID = session.SessionID
	}

	if err := daemon.Stop(); err != nil {
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("Failed to stop control session: %v", err),
		}, nil
	}

	SetGlobalDaemon(nil)

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Control session stopped (session_id: %s)", sessionID),
	}, nil
}

// ControlStatusTool shows the status of the computer control session
type ControlStatusTool struct{}

func (t *ControlStatusTool) Name() string {
	return "control_status"
}

func (t *ControlStatusTool) Description() string {
	return "Show the status of the current computer control session"
}

func (t *ControlStatusTool) Parameters() map[string]interface{} {
	return map[string]interface{}{
		"type":       "object",
		"properties": map[string]interface{}{},
		"required":   []string{},
	}
}

func (t *ControlStatusTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:  tools.CategoryComputerControl,
		Dangerous: false,
	}
}

func (t *ControlStatusTool) Execute(args map[string]interface{}) (*tools.Result, error) {
	daemon := GetGlobalDaemon()
	if daemon == nil {
		return &tools.Result{
			Success: true,
			Message: "No control session configured",
			Data: map[string]interface{}{
				"status": "not_configured",
			},
		}, nil
	}

	if !daemon.IsRunning() {
		return &tools.Result{
			Success: true,
			Message: "Control session not running",
			Data: map[string]interface{}{
				"status": "stopped",
			},
		}, nil
	}

	session := daemon.GetSession()
	if session == nil {
		return &tools.Result{
			Success: true,
			Message: "Control daemon running but no session",
			Data: map[string]interface{}{
				"status": "initializing",
			},
		}, nil
	}

	status := "disconnected"
	if session.Connected {
		status = "connected"
	}

	connectedDuration := ""
	if !session.ConnectedAt.IsZero() {
		connectedDuration = formatDuration(session.ConnectedAt)
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Control session %s (%s)", session.SessionID, status),
		Data: map[string]interface{}{
			"status":             status,
			"session_id":         session.SessionID,
			"server_url":         session.ServerURL,
			"websocket_url":      session.WebSocketURL,
			"display_width":      session.DisplayWidth,
			"display_height":     session.DisplayHeight,
			"connected":          session.Connected,
			"connected_duration": connectedDuration,
		},
	}, nil
}

func formatDuration(start interface{}) string {
	// Simple duration formatting
	switch t := start.(type) {
	case string:
		return t
	default:
		return ""
	}
}

// TestScreenshotTool takes a test screenshot to verify the setup works
type TestScreenshotTool struct{}

func (t *TestScreenshotTool) Name() string {
	return "test_screenshot"
}

func (t *TestScreenshotTool) Description() string {
	return "Take a test screenshot to verify computer control is working (does not require an active session)"
}

func (t *TestScreenshotTool) Parameters() map[string]interface{} {
	return map[string]interface{}{
		"type":       "object",
		"properties": map[string]interface{}{},
		"required":   []string{},
	}
}

func (t *TestScreenshotTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:  tools.CategoryComputerControl,
		Dangerous: false,
	}
}

func (t *TestScreenshotTool) Execute(args map[string]interface{}) (*tools.Result, error) {
	// Create a temporary executor with permissive config
	executor := NewActionExecutor(PermissionConfig{
		Mode:           "auto_approve",
		AllowedActions: []string{"screenshot"},
	})

	// Take screenshot
	action := ControlAction{
		Action:   "screenshot",
		ActionID: "test-screenshot",
	}

	result := executor.Execute(action)

	if !result.Success {
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("Screenshot failed: %s", result.Error),
		}, nil
	}

	// Truncate base64 for display
	imagePreview := result.Image
	if len(imagePreview) > 100 {
		imagePreview = imagePreview[:100] + "..."
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("Screenshot captured: %dx%d pixels", result.Width, result.Height),
		Data: map[string]interface{}{
			"width":         result.Width,
			"height":        result.Height,
			"image_preview": imagePreview,
			"image_size":    len(result.Image),
		},
	}, nil
}

// ListAllowedActionsTool shows available computer control actions
type ListAllowedActionsTool struct{}

func (t *ListAllowedActionsTool) Name() string {
	return "list_control_actions"
}

func (t *ListAllowedActionsTool) Description() string {
	return "List available computer control actions and their descriptions"
}

func (t *ListAllowedActionsTool) Parameters() map[string]interface{} {
	return map[string]interface{}{
		"type":       "object",
		"properties": map[string]interface{}{},
		"required":   []string{},
	}
}

func (t *ListAllowedActionsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:  tools.CategoryComputerControl,
		Dangerous: false,
	}
}

func (t *ListAllowedActionsTool) Execute(args map[string]interface{}) (*tools.Result, error) {
	actions := []map[string]string{
		{
			"action":      "screenshot",
			"description": "Capture the screen (full or region)",
			"parameters":  "region (optional): {x, y, width, height}",
		},
		{
			"action":      "left_click",
			"description": "Left-click at coordinates",
			"parameters":  "coordinate: [x, y]",
		},
		{
			"action":      "right_click",
			"description": "Right-click at coordinates",
			"parameters":  "coordinate: [x, y]",
		},
		{
			"action":      "double_click",
			"description": "Double-click at coordinates",
			"parameters":  "coordinate: [x, y]",
		},
		{
			"action":      "type",
			"description": "Type a text string",
			"parameters":  "text: string to type",
		},
		{
			"action":      "key",
			"description": "Press a key or key combination",
			"parameters":  "text: key name (e.g., 'enter', 'ctrl+s', 'alt+tab')",
		},
		{
			"action":      "mouse_move",
			"description": "Move cursor to coordinates",
			"parameters":  "coordinate: [x, y]",
		},
		{
			"action":      "scroll",
			"description": "Scroll at coordinates",
			"parameters":  "coordinate (optional): [x, y], scroll_direction: up/down/left/right, scroll_amount: int",
		},
	}

	// Format as text
	var lines []string
	for _, a := range actions {
		lines = append(lines, fmt.Sprintf("- %s: %s\n  Parameters: %s", a["action"], a["description"], a["parameters"]))
	}

	return &tools.Result{
		Success: true,
		Message: "Available computer control actions:\n\n" + strings.Join(lines, "\n\n"),
		Data: map[string]interface{}{
			"actions": actions,
		},
	}, nil
}
