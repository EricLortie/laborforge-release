package llm

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/laborforge/cli/internal/domain"
)

const (
	openAIBaseURL = "https://api.openai.com/v1"
)

// OpenAIProvider implements the LLM provider for OpenAI
type OpenAIProvider struct {
	*BaseProvider
}

// NewOpenAIProvider creates a new OpenAI provider
func NewOpenAIProvider() *OpenAIProvider {
	return &OpenAIProvider{
		BaseProvider: NewBaseProvider(domain.ProviderInfo{
			ID:          "openai",
			Name:        "OpenAI",
			Type:        domain.ProviderTypeLLM,
			Description: "GPT models from OpenAI",
			DocsURL:     "https://platform.openai.com/docs",
			KeyRequired: true,
			KeyPrefix:   "sk-",
			KeyHint:     "Get your API key at https://platform.openai.com/api-keys",
		}),
	}
}

// ValidateKey validates an OpenAI API key
func (p *OpenAIProvider) ValidateKey(ctx context.Context, key string) error {
	headers := map[string]string{
		"Authorization": "Bearer " + key,
	}

	_, err := p.DoRequest(ctx, "GET", openAIBaseURL+"/models", nil, headers)
	if err != nil {
		if apiErr, ok := err.(*APIError); ok && apiErr.IsAuthError() {
			return fmt.Errorf("invalid API key")
		}
		return fmt.Errorf("failed to validate key: %w", err)
	}

	return nil
}

// ListModels returns available OpenAI models
func (p *OpenAIProvider) ListModels(ctx context.Context) ([]domain.Model, error) {
	headers := map[string]string{
		"Authorization": "Bearer " + p.config.APIKey,
	}

	resp, err := p.DoRequest(ctx, "GET", openAIBaseURL+"/models", nil, headers)
	if err != nil {
		return nil, fmt.Errorf("failed to list models: %w", err)
	}

	var result struct {
		Data []struct {
			ID      string `json:"id"`
			Object  string `json:"object"`
			OwnedBy string `json:"owned_by"`
		} `json:"data"`
	}

	if err := json.Unmarshal(resp, &result); err != nil {
		return nil, fmt.Errorf("failed to parse models: %w", err)
	}

	// Filter to chat models only
	chatModels := []domain.Model{
		{ID: "gpt-4o", Name: "GPT-4o", Description: "Most capable GPT-4 model", ContextSize: 128000, Default: true},
		{ID: "gpt-4o-mini", Name: "GPT-4o Mini", Description: "Fast and affordable GPT-4", ContextSize: 128000},
		{ID: "gpt-4-turbo", Name: "GPT-4 Turbo", Description: "GPT-4 Turbo with vision", ContextSize: 128000},
		{ID: "gpt-3.5-turbo", Name: "GPT-3.5 Turbo", Description: "Fast and cost-effective", ContextSize: 16385},
	}

	// Check which models are available
	available := make(map[string]bool)
	for _, m := range result.Data {
		available[m.ID] = true
	}

	models := make([]domain.Model, 0)
	for _, m := range chatModels {
		if available[m.ID] {
			models = append(models, m)
		}
	}

	// If no known models found, return the defaults
	if len(models) == 0 {
		return chatModels, nil
	}

	return models, nil
}

// Chat sends a chat request to OpenAI
func (p *OpenAIProvider) Chat(ctx context.Context, req domain.ChatRequest) (*domain.ChatResponse, error) {
	model := req.Model
	if model == "" {
		model = p.config.DefaultModel
	}
	if model == "" {
		model = "gpt-4o"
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
	}

	resp, err := p.DoRequest(ctx, "POST", openAIBaseURL+"/chat/completions", body, headers)
	if err != nil {
		return nil, fmt.Errorf("chat request failed: %w", err)
	}

	return p.parseResponse(resp)
}

// convertMessages converts domain messages to OpenAI format
func (p *OpenAIProvider) convertMessages(msgs []domain.ChatMessage) []map[string]string {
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
func (p *OpenAIProvider) convertTools(tools []domain.ToolDef) []map[string]any {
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

// parseResponse parses the OpenAI response
func (p *OpenAIProvider) parseResponse(data []byte) (*domain.ChatResponse, error) {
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
	RegisterGlobal(NewOpenAIProvider())
}
