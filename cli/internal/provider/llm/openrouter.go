package llm

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/laborforge/cli/internal/domain"
)

const (
	openRouterBaseURL = "https://openrouter.ai/api/v1"
)

// OpenRouterProvider implements the LLM provider for OpenRouter
type OpenRouterProvider struct {
	*BaseProvider
}

// NewOpenRouterProvider creates a new OpenRouter provider
func NewOpenRouterProvider() *OpenRouterProvider {
	return &OpenRouterProvider{
		BaseProvider: NewBaseProvider(domain.ProviderInfo{
			ID:          "openrouter",
			Name:        "OpenRouter",
			Type:        domain.ProviderTypeLLM,
			Description: "Access 100+ AI models through a single API",
			DocsURL:     "https://openrouter.ai/docs",
			KeyRequired: true,
			KeyPrefix:   "sk-or-",
			KeyHint:     "Get your API key at https://openrouter.ai/keys",
		}),
	}
}

// ValidateKey validates an OpenRouter API key
func (p *OpenRouterProvider) ValidateKey(ctx context.Context, key string) error {
	headers := map[string]string{
		"Authorization": "Bearer " + key,
	}

	_, err := p.DoRequest(ctx, "GET", openRouterBaseURL+"/auth/key", nil, headers)
	if err != nil {
		if apiErr, ok := err.(*APIError); ok && apiErr.IsAuthError() {
			return fmt.Errorf("invalid API key")
		}
		return fmt.Errorf("failed to validate key: %w", err)
	}

	return nil
}

// ListModels returns available models from OpenRouter
func (p *OpenRouterProvider) ListModels(ctx context.Context) ([]domain.Model, error) {
	headers := map[string]string{
		"Authorization": "Bearer " + p.config.APIKey,
	}

	resp, err := p.DoRequest(ctx, "GET", openRouterBaseURL+"/models", nil, headers)
	if err != nil {
		return nil, fmt.Errorf("failed to list models: %w", err)
	}

	var result struct {
		Data []struct {
			ID          string `json:"id"`
			Name        string `json:"name"`
			Description string `json:"description"`
			Context     int    `json:"context_length"`
		} `json:"data"`
	}

	if err := json.Unmarshal(resp, &result); err != nil {
		return nil, fmt.Errorf("failed to parse models: %w", err)
	}

	models := make([]domain.Model, len(result.Data))
	for i, m := range result.Data {
		models[i] = domain.Model{
			ID:          m.ID,
			Name:        m.Name,
			Description: m.Description,
			ContextSize: m.Context,
		}
	}

	return models, nil
}

// Chat sends a chat request to OpenRouter
func (p *OpenRouterProvider) Chat(ctx context.Context, req domain.ChatRequest) (*domain.ChatResponse, error) {
	model := req.Model
	if model == "" {
		model = p.config.DefaultModel
	}
	if model == "" {
		model = "anthropic/claude-sonnet-4"
	}

	// Build request body
	body := map[string]any{
		"model":    model,
		"messages": p.convertMessages(req.Messages),
	}

	if req.MaxTokens > 0 {
		body["max_tokens"] = req.MaxTokens
	}
	if req.Temperature > 0 {
		body["temperature"] = req.Temperature
	}
	if len(req.Tools) > 0 {
		body["tools"] = p.convertTools(req.Tools)
	}

	headers := map[string]string{
		"Authorization": "Bearer " + p.config.APIKey,
		"HTTP-Referer":  "https://laborforge.io",
		"X-Title":       "LaborForge CLI",
	}

	resp, err := p.DoRequest(ctx, "POST", openRouterBaseURL+"/chat/completions", body, headers)
	if err != nil {
		return nil, fmt.Errorf("chat request failed: %w", err)
	}

	return p.parseResponse(resp)
}

// convertMessages converts domain messages to OpenAI format
func (p *OpenRouterProvider) convertMessages(msgs []domain.ChatMessage) []map[string]string {
	result := make([]map[string]string, len(msgs))
	for i, m := range msgs {
		result[i] = map[string]string{
			"role":    m.Role,
			"content": m.Content,
		}
	}
	return result
}

// convertTools converts domain tools to OpenAI format
func (p *OpenRouterProvider) convertTools(tools []domain.ToolDef) []map[string]any {
	result := make([]map[string]any, len(tools))
	for i, t := range tools {
		result[i] = map[string]any{
			"type": "function",
			"function": map[string]any{
				"name":        t.Name,
				"description": t.Description,
				"parameters":  t.Parameters,
			},
		}
	}
	return result
}

// parseResponse parses the OpenAI-format response
func (p *OpenRouterProvider) parseResponse(data []byte) (*domain.ChatResponse, error) {
	var resp struct {
		ID      string `json:"id"`
		Model   string `json:"model"`
		Choices []struct {
			Message struct {
				Role      string `json:"role"`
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
		Usage struct {
			PromptTokens     int `json:"prompt_tokens"`
			CompletionTokens int `json:"completion_tokens"`
			TotalTokens      int `json:"total_tokens"`
		} `json:"usage"`
	}

	if err := json.Unmarshal(data, &resp); err != nil {
		return nil, fmt.Errorf("failed to parse response: %w", err)
	}

	if len(resp.Choices) == 0 {
		return nil, fmt.Errorf("no response from model")
	}

	choice := resp.Choices[0]
	result := &domain.ChatResponse{
		Content: choice.Message.Content,
		Model:   resp.Model,
		Usage: &domain.Usage{
			PromptTokens:     resp.Usage.PromptTokens,
			CompletionTokens: resp.Usage.CompletionTokens,
			TotalTokens:      resp.Usage.TotalTokens,
		},
	}

	// Convert tool calls
	if len(choice.Message.ToolCalls) > 0 {
		result.ToolCalls = make([]domain.ToolCall, len(choice.Message.ToolCalls))
		for i, tc := range choice.Message.ToolCalls {
			result.ToolCalls[i] = domain.ToolCall{
				ID:        tc.ID,
				Name:      tc.Function.Name,
				Arguments: tc.Function.Arguments,
			}
		}
	}

	return result, nil
}

func init() {
	// Auto-register with global registry
	RegisterGlobal(NewOpenRouterProvider())
}
