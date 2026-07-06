package llm

import (
	"bufio"
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"strings"

	"github.com/laborforge/cli/internal/config"
)

const openRouterBaseURL = "https://openrouter.ai/api/v1"

// OpenRouterClient implements the Client interface for OpenRouter
type OpenRouterClient struct {
	apiKey  string
	model   string
	baseURL string
	client  *http.Client
}

// NewOpenRouterClient creates a new OpenRouter client
func NewOpenRouterClient(cfg config.LLMConfig) (*OpenRouterClient, error) {
	if cfg.APIKey == "" {
		return nil, fmt.Errorf("OpenRouter API key is required")
	}

	baseURL := cfg.BaseURL
	if baseURL == "" {
		baseURL = openRouterBaseURL
	}

	model := cfg.Model
	if model == "" {
		model = "anthropic/claude-sonnet-4"
	}

	return &OpenRouterClient{
		apiKey:  cfg.APIKey,
		model:   model,
		baseURL: baseURL,
		client:  &http.Client{},
	}, nil
}

type openRouterRequest struct {
	Model    string              `json:"model"`
	Messages []openRouterMessage `json:"messages"`
	Tools    []openRouterTool    `json:"tools,omitempty"`
	Stream   bool                `json:"stream,omitempty"`
}

// openRouterStreamChunk represents a streaming response chunk (SSE)
type openRouterStreamChunk struct {
	Choices []struct {
		Delta struct {
			Content   string `json:"content"`
			ToolCalls []struct {
				Index    int    `json:"index"`
				ID       string `json:"id"`
				Type     string `json:"type"`
				Function struct {
					Name      string `json:"name"`
					Arguments string `json:"arguments"`
				} `json:"function"`
			} `json:"tool_calls"`
		} `json:"delta"`
		FinishReason string `json:"finish_reason"`
	} `json:"choices"`
}

type openRouterMessage struct {
	Role       string               `json:"role"`
	Content    string               `json:"content,omitempty"`
	ToolCalls  []openRouterToolCall `json:"tool_calls,omitempty"`
	ToolCallID string               `json:"tool_call_id,omitempty"`
}

type openRouterToolCall struct {
	ID       string `json:"id"`
	Type     string `json:"type"`
	Function struct {
		Name      string `json:"name"`
		Arguments string `json:"arguments"`
	} `json:"function"`
}

type openRouterTool struct {
	Type     string                 `json:"type"`
	Function openRouterToolFunction `json:"function"`
}

type openRouterToolFunction struct {
	Name        string         `json:"name"`
	Description string         `json:"description"`
	Parameters  map[string]any `json:"parameters"`
}

type openRouterResponse struct {
	Choices []struct {
		Message struct {
			Content   string `json:"content"`
			ToolCalls []struct {
				ID       string `json:"id"`
				Type     string `json:"type"`
				Function struct {
					Name      string `json:"name"`
					Arguments string `json:"arguments"`
				} `json:"function"`
			} `json:"tool_calls"`
		} `json:"message"`
	} `json:"choices"`
	Error *struct {
		Message string `json:"message"`
	} `json:"error"`
}

// Chat sends messages to OpenRouter and returns the response
func (c *OpenRouterClient) Chat(messages []Message, tools []ToolDefinition) (*Response, error) {
	// Convert messages with proper tool call handling
	orMessages := make([]openRouterMessage, 0, len(messages))
	for _, m := range messages {
		orMsg := openRouterMessage{
			Role:       m.Role,
			Content:    m.Content,
			ToolCallID: m.ToolCallID,
		}

		// Convert tool calls if present (for assistant messages)
		if len(m.ToolCalls) > 0 {
			orMsg.ToolCalls = make([]openRouterToolCall, len(m.ToolCalls))
			for j, tc := range m.ToolCalls {
				argsJSON, _ := json.Marshal(tc.Arguments)
				orMsg.ToolCalls[j] = openRouterToolCall{
					ID:   tc.ID,
					Type: "function",
				}
				orMsg.ToolCalls[j].Function.Name = tc.Name
				orMsg.ToolCalls[j].Function.Arguments = string(argsJSON)
			}
		}

		orMessages = append(orMessages, orMsg)
	}

	// Convert tools
	var orTools []openRouterTool
	if len(tools) > 0 {
		orTools = make([]openRouterTool, len(tools))
		for i, t := range tools {
			orTools[i] = openRouterTool{
				Type:     "function",
				Function: openRouterToolFunction(t),
			}
		}
	}

	reqBody := openRouterRequest{
		Model:    c.model,
		Messages: orMessages,
		Tools:    orTools,
	}

	jsonBody, err := json.Marshal(reqBody)
	if err != nil {
		return nil, fmt.Errorf("failed to marshal request: %w", err)
	}

	req, err := http.NewRequest("POST", c.baseURL+"/chat/completions", bytes.NewBuffer(jsonBody))
	if err != nil {
		return nil, fmt.Errorf("failed to create request: %w", err)
	}

	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+c.apiKey)
	req.Header.Set("HTTP-Referer", "https://laborforge.io")
	req.Header.Set("X-Title", "LaborForge CLI")

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("failed to read response: %w", err)
	}

	var orResp openRouterResponse
	if err := json.Unmarshal(body, &orResp); err != nil {
		return nil, fmt.Errorf("failed to parse response: %w", err)
	}

	// Check HTTP status code first
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("API error (HTTP %d): %s", resp.StatusCode, string(body))
	}

	if orResp.Error != nil {
		return nil, fmt.Errorf("API error: %s (raw: %s)", orResp.Error.Message, string(body))
	}

	if len(orResp.Choices) == 0 {
		return nil, fmt.Errorf("no response from API")
	}

	choice := orResp.Choices[0]
	response := &Response{
		Content: choice.Message.Content,
	}

	// Parse tool calls
	if len(choice.Message.ToolCalls) > 0 {
		response.ToolCalls = make([]ToolCall, len(choice.Message.ToolCalls))
		for i, tc := range choice.Message.ToolCalls {
			var args map[string]any
			if err := json.Unmarshal([]byte(tc.Function.Arguments), &args); err != nil {
				args = make(map[string]any)
			}
			response.ToolCalls[i] = ToolCall{
				ID:        tc.ID,
				Name:      tc.Function.Name,
				Arguments: args,
			}
		}
	}

	return response, nil
}

// SupportsStreaming returns true since OpenRouter supports streaming
func (c *OpenRouterClient) SupportsStreaming() bool {
	return true
}

// ChatStream sends messages and streams the response via SSE
func (c *OpenRouterClient) ChatStream(messages []Message, tools []ToolDefinition) (<-chan StreamChunk, error) {
	// Convert messages with proper tool call handling
	orMessages := make([]openRouterMessage, 0, len(messages))
	for _, m := range messages {
		orMsg := openRouterMessage{
			Role:       m.Role,
			Content:    m.Content,
			ToolCallID: m.ToolCallID,
		}

		// Convert tool calls if present (for assistant messages)
		if len(m.ToolCalls) > 0 {
			orMsg.ToolCalls = make([]openRouterToolCall, len(m.ToolCalls))
			for j, tc := range m.ToolCalls {
				argsJSON, _ := json.Marshal(tc.Arguments)
				orMsg.ToolCalls[j] = openRouterToolCall{
					ID:   tc.ID,
					Type: "function",
				}
				orMsg.ToolCalls[j].Function.Name = tc.Name
				orMsg.ToolCalls[j].Function.Arguments = string(argsJSON)
			}
		}

		orMessages = append(orMessages, orMsg)
	}

	// Convert tools
	var orTools []openRouterTool
	if len(tools) > 0 {
		orTools = make([]openRouterTool, len(tools))
		for i, t := range tools {
			orTools[i] = openRouterTool{
				Type:     "function",
				Function: openRouterToolFunction(t),
			}
		}
	}

	reqBody := openRouterRequest{
		Model:    c.model,
		Messages: orMessages,
		Tools:    orTools,
		Stream:   true,
	}

	jsonBody, err := json.Marshal(reqBody)
	if err != nil {
		return nil, fmt.Errorf("failed to marshal request: %w", err)
	}

	req, err := http.NewRequest("POST", c.baseURL+"/chat/completions", bytes.NewBuffer(jsonBody))
	if err != nil {
		return nil, fmt.Errorf("failed to create request: %w", err)
	}

	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("Authorization", "Bearer "+c.apiKey)
	req.Header.Set("HTTP-Referer", "https://laborforge.io")
	req.Header.Set("X-Title", "LaborForge CLI")
	req.Header.Set("Accept", "text/event-stream")

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		resp.Body.Close()
		return nil, fmt.Errorf("API error (HTTP %d): %s", resp.StatusCode, string(body))
	}

	// Create channel for streaming chunks
	chunks := make(chan StreamChunk, 100)

	// Start goroutine to read SSE stream
	go func() {
		defer close(chunks)
		defer resp.Body.Close()

		reader := bufio.NewReader(resp.Body)

		// Track accumulated tool calls (they come in pieces)
		toolCallMap := make(map[int]*ToolCall)

		for {
			line, err := reader.ReadString('\n')
			if err != nil {
				if err != io.EOF {
					chunks <- StreamChunk{Error: fmt.Errorf("stream read error: %w", err)}
				}
				break
			}

			line = strings.TrimSpace(line)

			// Skip empty lines and comments
			if line == "" || strings.HasPrefix(line, ":") {
				continue
			}

			// Parse SSE data line
			if !strings.HasPrefix(line, "data: ") {
				continue
			}

			data := strings.TrimPrefix(line, "data: ")

			// Check for stream end
			if data == "[DONE]" {
				// Send final chunk with accumulated tool calls
				var toolCalls []ToolCall
				for _, tc := range toolCallMap {
					// Parse accumulated arguments JSON
					var args map[string]any
					if err := json.Unmarshal([]byte(tc.Arguments["_raw"].(string)), &args); err == nil {
						tc.Arguments = args
					}
					toolCalls = append(toolCalls, *tc)
				}

				chunks <- StreamChunk{
					Done:      true,
					ToolCalls: toolCalls,
				}
				break
			}

			// Parse JSON chunk
			var chunk openRouterStreamChunk
			if err := json.Unmarshal([]byte(data), &chunk); err != nil {
				continue // Skip malformed chunks
			}

			if len(chunk.Choices) == 0 {
				continue
			}

			delta := chunk.Choices[0].Delta

			// Handle content delta
			if delta.Content != "" {
				chunks <- StreamChunk{
					Content: delta.Content,
				}
			}

			// Handle tool call deltas (they stream incrementally)
			for _, tc := range delta.ToolCalls {
				existing, ok := toolCallMap[tc.Index]
				if !ok {
					// New tool call
					toolCallMap[tc.Index] = &ToolCall{
						ID:        tc.ID,
						Name:      tc.Function.Name,
						Arguments: map[string]any{"_raw": tc.Function.Arguments},
					}
				} else {
					// Append to existing tool call
					if tc.Function.Arguments != "" {
						existing.Arguments["_raw"] = existing.Arguments["_raw"].(string) + tc.Function.Arguments
					}
				}
			}

			// Check for finish reason
			if chunk.Choices[0].FinishReason != "" {
				// Send final chunk with tool calls if any
				var toolCalls []ToolCall
				for _, tc := range toolCallMap {
					rawArgs, ok := tc.Arguments["_raw"].(string)
					if ok && rawArgs != "" {
						var args map[string]any
						if err := json.Unmarshal([]byte(rawArgs), &args); err == nil {
							tc.Arguments = args
						}
					}
					toolCalls = append(toolCalls, *tc)
				}

				chunks <- StreamChunk{
					Done:      true,
					ToolCalls: toolCalls,
				}
				break
			}
		}
	}()

	return chunks, nil
}
