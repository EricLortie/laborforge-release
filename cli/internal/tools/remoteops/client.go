package remoteops

import (
	"bytes"
	"crypto/tls"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"path/filepath"
	"strings"
	"time"
)

const (
	maxResponseSize = 10 * 1024 * 1024 // 10MB max response
	maxSnipLength   = 2500
)

// Client is the remote ops API client
type Client struct {
	cfg    *Config
	client *http.Client
}

// NewClient creates a new remote ops client
func NewClient(cfg *Config) *Client {
	transport := &http.Transport{
		TLSClientConfig: &tls.Config{
			MinVersion: tls.VersionTLS12,
		},
	}

	return &Client{
		cfg: cfg,
		client: &http.Client{
			Transport: transport,
			Timeout:   30 * time.Second,
		},
	}
}

// LoadConfig loads config from environment or YAML file
func LoadConfig(projectRoot string) (*Config, error) {
	// Check environment variables first
	baseURL := strings.TrimSpace(os.Getenv("LABORFORGE_CLOUD_OPS_BASE_URL"))
	apiKey := strings.TrimSpace(os.Getenv("LABORFORGE_CLOUD_OPS_API_KEY"))

	if baseURL != "" && apiKey != "" {
		return &Config{
			BaseURL:     baseURL,
			APIKey:      apiKey,
			Provider:    "gcp",
			TargetType:  "gce_compose",
			DisplayName: "Cloud Instance",
		}, nil
	}

	// Try config file
	cfgPath := filepath.Join(projectRoot, "config", "cloud_ops.yaml")
	data, err := os.ReadFile(cfgPath)
	if err != nil {
		return nil, fmt.Errorf("cloud ops config not found: set LABORFORGE_CLOUD_OPS_BASE_URL and LABORFORGE_CLOUD_OPS_API_KEY env vars, or create %s", cfgPath)
	}

	return parseYAMLConfig(string(data))
}

// parseYAMLConfig parses a simple YAML config (minimal parser, no dependencies)
func parseYAMLConfig(text string) (*Config, error) {
	cfg := &Config{
		Provider:    "gcp",
		TargetType:  "gce_compose",
		DisplayName: "Cloud Instance",
	}

	inCloudOps := false
	for _, line := range strings.Split(text, "\n") {
		line = strings.TrimRight(line, "\r\n")
		if strings.TrimSpace(line) == "" || strings.HasPrefix(strings.TrimSpace(line), "#") {
			continue
		}

		indent := len(line) - len(strings.TrimLeft(line, " "))
		parts := strings.SplitN(strings.TrimSpace(line), ":", 2)
		if len(parts) != 2 {
			continue
		}

		key := strings.TrimSpace(parts[0])
		val := strings.TrimSpace(parts[1])

		// Strip quotes
		if (strings.HasPrefix(val, `"`) && strings.HasSuffix(val, `"`)) ||
			(strings.HasPrefix(val, `'`) && strings.HasSuffix(val, `'`)) {
			val = val[1 : len(val)-1]
		}

		if key == "cloud_ops" || key == "cloudOps" {
			inCloudOps = true
			continue
		}

		if inCloudOps && indent > 0 {
			switch key {
			case "base_url":
				cfg.BaseURL = val
			case "api_key":
				cfg.APIKey = val
			case "provider":
				cfg.Provider = val
			case "target_type":
				cfg.TargetType = val
			case "display_name":
				cfg.DisplayName = val
			}
		} else if indent == 0 {
			inCloudOps = false
		}
	}

	if cfg.BaseURL == "" || cfg.APIKey == "" || cfg.APIKey == "placeholder" {
		return nil, fmt.Errorf("cloud_ops.yaml missing base_url or api_key")
	}

	return cfg, nil
}

func (c *Client) url(path string) string {
	base := strings.TrimRight(c.cfg.BaseURL, "/")
	if !strings.HasPrefix(path, "/") {
		path = "/" + path
	}
	return base + path
}

func snip(text string, limit int) string {
	if len(text) <= limit {
		return text
	}
	return text[:limit] + "\n...[truncated]..."
}

func (c *Client) request(method, path string, payload interface{}, timeout int, includeOpsKey bool) *Response {
	url := c.url(path)

	var body io.Reader
	if payload != nil {
		data, err := json.Marshal(payload)
		if err != nil {
			return &Response{OK: false, URL: url, Error: err.Error()}
		}
		body = bytes.NewReader(data)
	}

	req, err := http.NewRequest(method, url, body)
	if err != nil {
		return &Response{OK: false, URL: url, Error: err.Error()}
	}

	req.Header.Set("Content-Type", "application/json")
	if includeOpsKey {
		req.Header.Set("X-LaborForge-Ops-Key", c.cfg.APIKey)
	}

	// Set custom timeout
	client := *c.client
	client.Timeout = time.Duration(timeout) * time.Second

	resp, err := client.Do(req)
	if err != nil {
		return &Response{OK: false, URL: url, Error: err.Error()}
	}
	defer resp.Body.Close()

	// Read response with size limit
	reader := io.LimitReader(resp.Body, maxResponseSize)
	rawBody, err := io.ReadAll(reader)
	if err != nil {
		return &Response{
			OK:         false,
			StatusCode: resp.StatusCode,
			URL:        url,
			Error:      err.Error(),
		}
	}

	contentType := strings.Split(resp.Header.Get("Content-Type"), ";")[0]
	rawText := snip(string(rawBody), maxSnipLength)

	response := &Response{
		OK:          resp.StatusCode >= 200 && resp.StatusCode < 300,
		StatusCode:  resp.StatusCode,
		URL:         url,
		ContentType: contentType,
		RawText:     rawText,
	}

	// Try to parse JSON
	if len(rawBody) > 0 && strings.Contains(contentType, "json") {
		var data map[string]interface{}
		if err := json.Unmarshal(rawBody, &data); err == nil {
			response.Data = data
		}
	}

	if !response.OK {
		response.Error = snip(string(rawBody), maxSnipLength)
	}

	return response
}

// GetStatus fetches the ops status endpoint
func (c *Client) GetStatus(timeout int) *Response {
	return c.request("GET", "/api/ops/status", nil, timeout, true)
}

// GetAnalytics fetches extended platform analytics
func (c *Client) GetAnalytics(timeout int) *Response {
	return c.request("GET", "/api/ops/analytics", nil, timeout, true)
}

// ProbePublic probes a public endpoint (no ops key)
func (c *Client) ProbePublic(path string, timeout int) *Response {
	return c.request("GET", path, nil, timeout, false)
}

// RequestAction requests an action to be performed
func (c *Client) RequestAction(actionType string, payload map[string]interface{}, timeout int) *Response {
	req := ActionRequest{
		ActionType: actionType,
		Payload:    payload,
	}
	return c.request("POST", "/api/ops/actions/request", req, timeout, true)
}

// ConfirmAction confirms a previously requested action
func (c *Client) ConfirmAction(actionID, confirmationToken string, timeout int) *Response {
	req := ActionConfirmation{
		ActionID:          actionID,
		ConfirmationToken: confirmationToken,
	}
	return c.request("POST", "/api/ops/actions/confirm", req, timeout, true)
}

// RunDiagnostics runs in-process diagnostics
func (c *Client) RunDiagnostics(timeout int) *Response {
	resp := c.RequestAction("diagnostics", map[string]interface{}{}, timeout)
	if !resp.OK || resp.Data == nil {
		return resp
	}
	actionID, _ := resp.Data["action_id"].(string)
	return c.ConfirmAction(actionID, "", timeout)
}

// RunErrorSummary gets error summary for the last N hours
func (c *Client) RunErrorSummary(hours int, timeout int) *Response {
	resp := c.RequestAction("error_summary", map[string]interface{}{"hours": hours}, timeout)
	if !resp.OK || resp.Data == nil {
		return resp
	}
	actionID, _ := resp.Data["action_id"].(string)
	return c.ConfirmAction(actionID, "", timeout)
}

// RunTaskStatus gets task queue and execution status
func (c *Client) RunTaskStatus(limit int, timeout int) *Response {
	resp := c.RequestAction("task_status", map[string]interface{}{"limit": limit}, timeout)
	if !resp.OK || resp.Data == nil {
		return resp
	}
	actionID, _ := resp.Data["action_id"].(string)
	return c.ConfirmAction(actionID, "", timeout)
}

// RunModelSync syncs models from a provider API
func (c *Client) RunModelSync(provider string, timeout int) *Response {
	resp := c.RequestAction("model_sync", map[string]interface{}{"provider": provider}, timeout)
	if !resp.OK || resp.Data == nil {
		return resp
	}
	actionID, _ := resp.Data["action_id"].(string)
	return c.ConfirmAction(actionID, "", timeout)
}

// RunConversationDiagnostics fetches and analyzes conversations
func (c *Client) RunConversationDiagnostics(opts *ConversationDiagnostics, timeout int) *Response {
	payload := map[string]interface{}{
		"limit":               opts.Limit,
		"include_messages":    opts.IncludeMessages,
		"include_mcp_logs":    opts.IncludeMCPLogs,
		"include_empty_only":  opts.IncludeEmptyOnly,
		"include_errors_only": opts.IncludeErrorsOnly,
		"format":              opts.Format,
	}
	if opts.EcosystemID != nil {
		payload["ecosystem_id"] = *opts.EcosystemID
	}
	if opts.EcosystemSlug != "" {
		payload["ecosystem_slug"] = opts.EcosystemSlug
	}
	if opts.AgentID != nil {
		payload["agent_id"] = *opts.AgentID
	}
	if opts.AgentName != "" {
		payload["agent_name"] = opts.AgentName
	}
	if opts.ConversationType != "" {
		payload["conversation_type"] = opts.ConversationType
	}
	if opts.Status != "" {
		payload["status"] = opts.Status
	}
	if opts.Search != "" {
		payload["search"] = opts.Search
	}
	if opts.Hours != nil {
		payload["hours"] = *opts.Hours
	}

	resp := c.RequestAction("conversation_diagnostics", payload, timeout)
	if !resp.OK || resp.Data == nil {
		return resp
	}
	actionID, _ := resp.Data["action_id"].(string)
	return c.ConfirmAction(actionID, "", timeout)
}

// RunMCPDiagnostics diagnoses MCP tool availability
func (c *Client) RunMCPDiagnostics(opts *MCPDiagnostics, timeout int) *Response {
	payload := map[string]interface{}{
		"include_all_tools":   opts.IncludeAllTools,
		"include_permissions": opts.IncludePermissions,
		"check_discovery":     opts.CheckDiscovery,
	}
	if opts.AgentID != nil {
		payload["agent_id"] = *opts.AgentID
	}
	if opts.AgentName != "" {
		payload["agent_name"] = opts.AgentName
	}
	if opts.ToolName != "" {
		payload["tool_name"] = opts.ToolName
	}
	if opts.EcosystemID != nil {
		payload["ecosystem_id"] = *opts.EcosystemID
	}

	resp := c.RequestAction("mcp_diagnostics", payload, timeout)
	if !resp.OK || resp.Data == nil {
		return resp
	}
	actionID, _ := resp.Data["action_id"].(string)
	return c.ConfirmAction(actionID, "", timeout)
}

// RequestShellExec requests a shell command execution (requires confirmation)
func (c *Client) RequestShellExec(command string, timeoutSeconds int, workingDir string, timeout int) *Response {
	return c.RequestAction("shell_exec", map[string]interface{}{
		"command":         command,
		"timeout_seconds": timeoutSeconds,
		"working_dir":     workingDir,
	}, timeout)
}
