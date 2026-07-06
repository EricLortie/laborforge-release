package llm

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/laborforge/cli/internal/domain"
)

const (
	anthropicBaseURL = "https://api.anthropic.com/v1"
	anthropicVersion = "2023-06-01"
)

// AnthropicProvider implements the LLM provider for Anthropic
type AnthropicProvider struct {
	*BaseProvider
}

// NewAnthropicProvider creates a new Anthropic provider
func NewAnthropicProvider() *AnthropicProvider {
	return &AnthropicProvider{
		BaseProvider: NewBaseProvider(domain.ProviderInfo{
			ID:          "anthropic",
			Name:        "Anthropic",
			Type:        domain.ProviderTypeLLM,
			Description: "Claude AI models directly from Anthropic",
			DocsURL:     "https://docs.anthropic.com",
			KeyRequired: true,
			KeyPrefix:   "sk-ant-",
			KeyHint:     "Get your API key at https://console.anthropic.com",
		}),
	}
}

// ValidateKey validates an Anthropic API key
func (p *AnthropicProvider) ValidateKey(ctx context.Context, key string) error {
	headers := map[string]string{
		"x-api-key":         key,
		"anthropic-version": anthropicVersion,
	}

	// Try a minimal request to validate the key
	body := map[string]any{
		"model":      "claude-3-haiku-20240307",
		"max_tokens": 1,
		"messages": []map[string]string{
			{"role": "user", "content": "hi"},
		},
	}

	_, err := p.DoRequest(ctx, "POST", anthropicBaseURL+"/messages", body, headers)
	if err != nil {
		if apiErr, ok := err.(*APIError); ok && apiErr.IsAuthError() {
			return fmt.Errorf("invalid API key")
		}
		// Even if the request fails for other reasons, key might be valid
		if apiErr, ok := err.(*APIError); ok && apiErr.StatusCode == 400 {
			// Bad request means auth worked
			return nil
		}
		return fmt.Errorf("failed to validate key: %w", err)
	}

	return nil
}

// ListModels returns available Anthropic models
func (p *AnthropicProvider) ListModels(ctx context.Context) ([]domain.Model, error) {
	// Anthropic doesn't have a models endpoint, return known models
	models := []domain.Model{
		{
			ID:          "claude-sonnet-4-20250514",
			Name:        "Claude Sonnet 4",
			Description: "Latest Claude Sonnet model with improved capabilities",
			ContextSize: 200000,
			Default:     true,
		},
		{
			ID:          "claude-3-5-sonnet-20241022",
			Name:        "Claude 3.5 Sonnet",
			Description: "High-performance model balancing speed and capability",
			ContextSize: 200000,
		},
		{
			ID:          "claude-3-5-haiku-20241022",
			Name:        "Claude 3.5 Haiku",
			Description: "Fastest Claude model for quick tasks",
			ContextSize: 200000,
		},
		{
			ID:          "claude-3-opus-20240229",
			Name:        "Claude 3 Opus",
			Description: "Most capable Claude 3 model",
			ContextSize: 200000,
		},
	}

	return models, nil
}

// Chat sends a chat request to Anthropic
func (p *AnthropicProvider) Chat(ctx context.Context, req domain.ChatRequest) (*domain.ChatResponse, error) {
	model := req.Model
	if model == "" {
		model = p.config.DefaultModel
	}
	if model == "" {
		model = "claude-sonnet-4-20250514"
	}

	// Extract system message and convert messages
	var systemPrompt string
	messages := make([]map[string]string, 0)

	for _, m := range req.Messages {
		if m.Role == "system" {
			systemPrompt = m.Content
		} else {
			messages = append(messages, map[string]string{
				"role":    m.Role,
				"content": m.Content,
			})
		}
	}

	// Build request body
	body := map[string]any{
		"model":      model,
		"messages":   messages,
		"max_tokens": 4096,
	}

	if req.MaxTokens > 0 {
		body["max_tokens"] = req.MaxTokens
	}
	if req.Temperature > 0 {
		body["temperature"] = req.Temperature
	}
	if systemPrompt != "" {
		body["system"] = systemPrompt
	}
	if len(req.Tools) > 0 {
		body["tools"] = p.convertTools(req.Tools)
	}

	headers := map[string]string{
		"x-api-key":         p.config.APIKey,
		"anthropic-version": anthropicVersion,
	}

	resp, err := p.DoRequest(ctx, "POST", anthropicBaseURL+"/messages", body, headers)
	if err != nil {
		return nil, fmt.Errorf("chat request failed: %w", err)
	}

	return p.parseResponse(resp)
}

// convertTools converts domain tools to Anthropic format
func (p *AnthropicProvider) convertTools(tools []domain.ToolDef) []map[string]any {
	result := make([]map[string]any, len(tools))
	for i, t := range tools {
		result[i] = map[string]any{
			"name":         t.Name,
			"description":  t.Description,
			"input_schema": t.Parameters,
		}
	}
	return result
}

// parseResponse parses the Anthropic response
func (p *AnthropicProvider) parseResponse(data []byte) (*domain.ChatResponse, error) {
	var resp struct {
		ID      string `json:"id"`
		Type    string `json:"type"`
		Role    string `json:"role"`
		Model   string `json:"model"`
		Content []struct {
			Type  string `json:"type"`
			Text  string `json:"text,omitempty"`
			ID    string `json:"id,omitempty"`
			Name  string `json:"name,omitempty"`
			Input any    `json:"input,omitempty"`
		} `json:"content"`
		Usage struct {
			InputTokens  int `json:"input_tokens"`
			OutputTokens int `json:"output_tokens"`
		} `json:"usage"`
	}

	if err := json.Unmarshal(data, &resp); err != nil {
		return nil, fmt.Errorf("failed to parse response: %w", err)
	}

	result := &domain.ChatResponse{
		Model: resp.Model,
		Usage: &domain.Usage{
			PromptTokens:     resp.Usage.InputTokens,
			CompletionTokens: resp.Usage.OutputTokens,
			TotalTokens:      resp.Usage.InputTokens + resp.Usage.OutputTokens,
		},
	}

	// Process content blocks
	for _, block := range resp.Content {
		switch block.Type {
		case "text":
			result.Content += block.Text
		case "tool_use":
			args, _ := json.Marshal(block.Input)
			result.ToolCalls = append(result.ToolCalls, domain.ToolCall{
				ID:        block.ID,
				Name:      block.Name,
				Arguments: string(args),
			})
		}
	}

	return result, nil
}

func init() {
	RegisterGlobal(NewAnthropicProvider())
}
