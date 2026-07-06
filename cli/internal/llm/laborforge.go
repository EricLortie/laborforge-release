// Package llm provides LLM client implementations including LaborForge API integration.
package llm

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/http/cookiejar"
	"os"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/config"
)

// LaborForgeClient connects to the LaborForge API to chat with agents
type LaborForgeClient struct {
	baseURL        string
	ecosystemID    string
	token          string
	client         *http.Client
	conversationID int
	agentID        int
	agentSlug      string
	usePublicAPI   bool // Use public endpoints (no auth required)
}

// LaborForgeAgent represents an agent from the LaborForge API
type LaborForgeAgent struct {
	ID                int      `json:"id"`
	Name              string   `json:"name"`
	Slug              string   `json:"slug"`
	Persona           string   `json:"persona"`
	PublicDescription string   `json:"public_description"` // Public API field
	Model             string   `json:"model"`
	Provider          string   `json:"provider"`
	Enabled           bool     `json:"enabled"`
	ChatEnabled       bool     `json:"chat_enabled"` // Public API field
	CanChat           bool     `json:"can_chat"`     // Public API field
	IsPlatformAgent   bool     `json:"is_platform_agent"`
	IsDegraded        bool     `json:"is_degraded"`   // Health status
	HealthStatus      string   `json:"health_status"` // "healthy", "degraded", "disabled"
	HealthReason      string   `json:"health_reason"` // Reason for degradation
	Capabilities      []string `json:"capabilities"`
	EcosystemID       int      `json:"ecosystem_id"`
	EcosystemName     string   `json:"ecosystem_name,omitempty"`
	Ecosystem         *struct {
		ID   int    `json:"id"`
		Slug string `json:"slug"`
		Name string `json:"name"`
	} `json:"ecosystem,omitempty"` // Nested ecosystem from public API
}

// IsAvailable returns true if the agent can be chatted with (not degraded/disabled)
func (a *LaborForgeAgent) IsAvailable() bool {
	// Must have chat capability
	canChat := a.Enabled || a.ChatEnabled || a.CanChat
	if !canChat {
		return false
	}
	// Must not be degraded or disabled
	if a.IsDegraded {
		return false
	}
	if a.HealthStatus == "disabled" || a.HealthStatus == "degraded" {
		return false
	}
	return true
}

// GetDescription returns the agent's description (persona or public_description)
func (a *LaborForgeAgent) GetDescription() string {
	if a.Persona != "" {
		return a.Persona
	}
	return a.PublicDescription
}

// GetEcosystemName returns the ecosystem name from either field
func (a *LaborForgeAgent) GetEcosystemName() string {
	if a.EcosystemName != "" {
		return a.EcosystemName
	}
	if a.Ecosystem != nil {
		return a.Ecosystem.Name
	}
	return ""
}

// LaborForgeConversation represents a conversation
type LaborForgeConversation struct {
	ID        int    `json:"id"`
	AgentID   int    `json:"agent_id"`
	AgentName string `json:"agent_name"`
	Title     string `json:"title"`
	Status    string `json:"status"`
}

// LaborForgeMessage represents a message in a conversation
type LaborForgeMessage struct {
	ID        int       `json:"id"`
	Role      string    `json:"role"`
	Content   string    `json:"content"`
	Sender    string    `json:"sender,omitempty"`
	CreatedAt time.Time `json:"created_at"`
}

// NewLaborForgeClient creates a new client for the LaborForge API
func NewLaborForgeClient(cfg config.LLMConfig) (*LaborForgeClient, error) {
	baseURL := os.Getenv("LABORFORGE_API_URL")
	if baseURL == "" {
		baseURL = "http://localhost:17000"
	}

	ecosystemID := os.Getenv("LABORFORGE_ECOSYSTEM_ID")
	if ecosystemID == "" {
		ecosystemID = "1"
	}

	token := os.Getenv("LABORFORGE_API_TOKEN")

	// Use public API when no token is available (default for CLI)
	usePublicAPI := token == ""

	// Create cookie jar for guest session tracking
	jar, err := cookiejar.New(nil)
	if err != nil {
		return nil, fmt.Errorf("failed to create cookie jar: %w", err)
	}

	return &LaborForgeClient{
		baseURL:      strings.TrimSuffix(baseURL, "/"),
		ecosystemID:  ecosystemID,
		token:        token,
		usePublicAPI: usePublicAPI,
		client: &http.Client{
			Timeout: 120 * time.Second, // Longer timeout for LLM responses
			Jar:     jar,               // Enable cookie handling for guest sessions
		},
	}, nil
}

// doRequest performs an HTTP request with ecosystem header
func (c *LaborForgeClient) doRequest(method, path string, body io.Reader) (*http.Response, error) {
	req, err := http.NewRequest(method, c.baseURL+path, body)
	if err != nil {
		return nil, err
	}

	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Ecosystem-ID", c.ecosystemID)
	if c.token != "" {
		req.Header.Set("Authorization", "Bearer "+c.token)
	}

	return c.client.Do(req)
}

// ListAgents returns available agents in the ecosystem
func (c *LaborForgeClient) ListAgents() ([]LaborForgeAgent, error) {
	path := "/api/agents"
	if c.usePublicAPI {
		path = "/api/public/agents?limit=100" // Get more agents for selection
	}

	resp, err := c.doRequest("GET", path, nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	// Public API returns paginated response, authenticated API returns array
	if c.usePublicAPI {
		var paginatedResp struct {
			Total   int               `json:"total"`
			Skip    int               `json:"skip"`
			Limit   int               `json:"limit"`
			Results []LaborForgeAgent `json:"results"`
		}
		if err := json.NewDecoder(resp.Body).Decode(&paginatedResp); err != nil {
			return nil, fmt.Errorf("failed to decode response: %w", err)
		}
		return paginatedResp.Results, nil
	}

	var agents []LaborForgeAgent
	if err := json.NewDecoder(resp.Body).Decode(&agents); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return agents, nil
}

// GetAgent retrieves a specific agent by slug
func (c *LaborForgeClient) GetAgent(slug string) (*LaborForgeAgent, error) {
	path := "/api/agents/by-slug/" + slug
	if c.usePublicAPI {
		path = "/api/public/agents/" + slug
	}

	resp, err := c.doRequest("GET", path, nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var agent LaborForgeAgent
	if err := json.NewDecoder(resp.Body).Decode(&agent); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return &agent, nil
}

// SetAgent sets the agent to chat with
func (c *LaborForgeClient) SetAgent(agentID int, agentSlug string) {
	c.agentID = agentID
	c.agentSlug = agentSlug
	c.conversationID = 0 // Reset conversation when changing agent
}

// CreateConversation creates a new conversation with the current agent
func (c *LaborForgeClient) CreateConversation(title string) (*LaborForgeConversation, error) {
	if c.agentID == 0 {
		return nil, fmt.Errorf("no agent selected - call SetAgent first")
	}

	reqBody := map[string]any{
		"agent_id": c.agentID,
		"title":    title,
	}
	bodyBytes, _ := json.Marshal(reqBody)

	resp, err := c.doRequest("POST", "/api/conversations", bytes.NewReader(bodyBytes))
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusCreated {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var conv LaborForgeConversation
	if err := json.NewDecoder(resp.Body).Decode(&conv); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	c.conversationID = conv.ID
	return &conv, nil
}

// Chat sends a message and returns the response (implements Client interface)
func (c *LaborForgeClient) Chat(messages []Message, tools []ToolDefinition) (*Response, error) {
	// Get the last user message
	var userMessage string
	for i := len(messages) - 1; i >= 0; i-- {
		if messages[i].Role == "user" {
			userMessage = messages[i].Content
			break
		}
	}

	if userMessage == "" {
		return nil, fmt.Errorf("no user message found")
	}

	// For public API, use initiate endpoint for first message, then stream for subsequent
	if c.usePublicAPI {
		return c.chatPublic(userMessage)
	}

	// Authenticated API flow
	if c.conversationID == 0 {
		_, err := c.CreateConversation("CLI Chat")
		if err != nil {
			return nil, fmt.Errorf("failed to create conversation: %w", err)
		}
	}

	response, err := c.SendMessage(userMessage)
	if err != nil {
		return nil, err
	}

	return &Response{
		Content: response,
	}, nil
}

// chatPublic handles chat via public API endpoints
func (c *LaborForgeClient) chatPublic(message string) (*Response, error) {
	// First message: initiate conversation
	if c.conversationID == 0 {
		return c.initiatePublicChat(message)
	}

	// Subsequent messages: use streaming endpoint
	return c.sendPublicMessage(message)
}

// initiatePublicChat starts a new public chat with an agent
func (c *LaborForgeClient) initiatePublicChat(message string) (*Response, error) {
	if c.agentID == 0 {
		return nil, fmt.Errorf("no agent selected - call SetAgent first")
	}

	reqBody := map[string]any{
		"message": message,
	}
	bodyBytes, _ := json.Marshal(reqBody)

	path := fmt.Sprintf("/api/public/agents/%d/chat", c.agentID)
	resp, err := c.doRequest("POST", path, bytes.NewReader(bodyBytes))
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusCreated {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	// Parse response - initiate returns conversation info and first response
	var result struct {
		ConversationID int    `json:"conversation_id"`
		Content        string `json:"content"`
		Response       string `json:"response"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	c.conversationID = result.ConversationID

	content := result.Content
	if content == "" {
		content = result.Response
	}

	return &Response{
		Content: content,
	}, nil
}

// sendPublicMessage sends a message to an existing public conversation
func (c *LaborForgeClient) sendPublicMessage(message string) (*Response, error) {
	reqBody := map[string]any{
		"content": message,
	}
	bodyBytes, _ := json.Marshal(reqBody)

	path := fmt.Sprintf("/api/public/conversations/%d/messages/stream", c.conversationID)
	resp, err := c.doRequest("POST", path, bytes.NewReader(bodyBytes))
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	// Read SSE stream and collect full response
	var fullResponse strings.Builder
	scanner := bufio.NewScanner(resp.Body)

	for scanner.Scan() {
		line := scanner.Text()

		if line == "" || strings.HasPrefix(line, "event:") {
			continue
		}

		if strings.HasPrefix(line, "data:") {
			data := strings.TrimPrefix(line, "data:")
			data = strings.TrimSpace(data)

			if data == "[DONE]" {
				break
			}

			var chunk struct {
				Content string `json:"content"`
				Delta   string `json:"delta"`
			}
			if err := json.Unmarshal([]byte(data), &chunk); err != nil {
				continue
			}

			text := chunk.Delta
			if text == "" {
				text = chunk.Content
			}
			if text != "" {
				fullResponse.WriteString(text)
			}
		}
	}

	return &Response{
		Content: fullResponse.String(),
	}, scanner.Err()
}

// SendMessage sends a message to the current conversation and returns the response
func (c *LaborForgeClient) SendMessage(content string) (string, error) {
	if c.conversationID == 0 {
		return "", fmt.Errorf("no active conversation")
	}

	reqBody := map[string]any{
		"content": content,
		"role":    "user",
	}
	bodyBytes, _ := json.Marshal(reqBody)

	path := fmt.Sprintf("/api/conversations/%d/messages", c.conversationID)
	resp, err := c.doRequest("POST", path, bytes.NewReader(bodyBytes))
	if err != nil {
		return "", fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusCreated {
		body, _ := io.ReadAll(resp.Body)
		return "", fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var result struct {
		Content string `json:"content"`
		Role    string `json:"role"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return "", fmt.Errorf("failed to decode response: %w", err)
	}

	return result.Content, nil
}

// SendMessageStream sends a message and streams the response
func (c *LaborForgeClient) SendMessageStream(content string, onChunk func(chunk string)) (string, error) {
	if c.conversationID == 0 {
		return "", fmt.Errorf("no active conversation")
	}

	reqBody := map[string]any{
		"content": content,
		"role":    "user",
	}
	bodyBytes, _ := json.Marshal(reqBody)

	path := fmt.Sprintf("/api/conversations/%d/messages/stream", c.conversationID)
	resp, err := c.doRequest("POST", path, bytes.NewReader(bodyBytes))
	if err != nil {
		return "", fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return "", fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	// Read SSE stream
	var fullResponse strings.Builder
	scanner := bufio.NewScanner(resp.Body)

	for scanner.Scan() {
		line := scanner.Text()

		// Skip empty lines and event lines
		if line == "" || strings.HasPrefix(line, "event:") {
			continue
		}

		// Parse data lines
		if strings.HasPrefix(line, "data:") {
			data := strings.TrimPrefix(line, "data:")
			data = strings.TrimSpace(data)

			// Check for end of stream
			if data == "[DONE]" {
				break
			}

			// Parse JSON chunk
			var chunk struct {
				Content string `json:"content"`
				Delta   string `json:"delta"`
			}
			if err := json.Unmarshal([]byte(data), &chunk); err != nil {
				continue
			}

			text := chunk.Delta
			if text == "" {
				text = chunk.Content
			}

			if text != "" {
				fullResponse.WriteString(text)
				if onChunk != nil {
					onChunk(text)
				}
			}
		}
	}

	return fullResponse.String(), scanner.Err()
}

// GetConversationHistory retrieves messages from the current conversation
func (c *LaborForgeClient) GetConversationHistory() ([]LaborForgeMessage, error) {
	if c.conversationID == 0 {
		return nil, fmt.Errorf("no active conversation")
	}

	path := fmt.Sprintf("/api/conversations/%d/messages", c.conversationID)
	resp, err := c.doRequest("GET", path, nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var messages []LaborForgeMessage
	if err := json.NewDecoder(resp.Body).Decode(&messages); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return messages, nil
}

// GetCurrentAgent returns the currently selected agent
func (c *LaborForgeClient) GetCurrentAgent() (int, string) {
	return c.agentID, c.agentSlug
}

// HasAgent returns true if an agent is currently selected
func (c *LaborForgeClient) HasAgent() bool {
	return c.agentID != 0
}

// GetConversationID returns the current conversation ID
func (c *LaborForgeClient) GetConversationID() int {
	return c.conversationID
}

// IsHealthy checks if the LaborForge API is reachable
func (c *LaborForgeClient) IsHealthy() bool {
	resp, err := c.client.Get(c.baseURL + "/health")
	if err != nil {
		return false
	}
	defer resp.Body.Close()
	return resp.StatusCode == http.StatusOK
}
