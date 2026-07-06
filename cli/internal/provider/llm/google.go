package llm

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/laborforge/cli/internal/domain"
)

const (
	googleBaseURL = "https://generativelanguage.googleapis.com/v1beta"
)

// GoogleProvider implements the LLM provider for Google AI
type GoogleProvider struct {
	*BaseProvider
}

// NewGoogleProvider creates a new Google AI provider
func NewGoogleProvider() *GoogleProvider {
	return &GoogleProvider{
		BaseProvider: NewBaseProvider(domain.ProviderInfo{
			ID:          "google",
			Name:        "Google AI",
			Type:        domain.ProviderTypeLLM,
			Description: "Gemini models from Google AI Studio",
			DocsURL:     "https://ai.google.dev",
			KeyRequired: true,
			KeyPrefix:   "AI",
			KeyHint:     "Get your API key at https://aistudio.google.com/app/apikey",
		}),
	}
}

// ValidateKey validates a Google API key
func (p *GoogleProvider) ValidateKey(ctx context.Context, key string) error {
	url := fmt.Sprintf("%s/models?key=%s", googleBaseURL, key)
	_, err := p.DoRequest(ctx, "GET", url, nil, nil)
	if err != nil {
		if apiErr, ok := err.(*APIError); ok && apiErr.IsAuthError() {
			return fmt.Errorf("invalid API key")
		}
		return fmt.Errorf("failed to validate key: %w", err)
	}
	return nil
}

// ListModels returns available Google AI models
func (p *GoogleProvider) ListModels(ctx context.Context) ([]domain.Model, error) {
	url := fmt.Sprintf("%s/models?key=%s", googleBaseURL, p.config.APIKey)
	resp, err := p.DoRequest(ctx, "GET", url, nil, nil)
	if err != nil {
		return nil, fmt.Errorf("failed to list models: %w", err)
	}

	var result struct {
		Models []struct {
			Name                       string   `json:"name"`
			DisplayName                string   `json:"displayName"`
			Description                string   `json:"description"`
			InputTokenLimit            int      `json:"inputTokenLimit"`
			OutputTokenLimit           int      `json:"outputTokenLimit"`
			SupportedGenerationMethods []string `json:"supportedGenerationMethods"`
		} `json:"models"`
	}

	if err := json.Unmarshal(resp, &result); err != nil {
		return nil, fmt.Errorf("failed to parse models: %w", err)
	}

	// Filter to models that support generateContent
	models := make([]domain.Model, 0)
	for _, m := range result.Models {
		// Check if it supports chat
		supportsChat := false
		for _, method := range m.SupportedGenerationMethods {
			if method == "generateContent" {
				supportsChat = true
				break
			}
		}
		if !supportsChat {
			continue
		}

		// Extract model ID from name (format: "models/gemini-1.5-pro")
		id := m.Name
		if len(id) > 7 && id[:7] == "models/" {
			id = id[7:]
		}

		models = append(models, domain.Model{
			ID:          id,
			Name:        m.DisplayName,
			Description: m.Description,
			ContextSize: m.InputTokenLimit,
			MaxTokens:   m.OutputTokenLimit,
			Default:     id == "gemini-1.5-pro" || id == "gemini-2.0-flash",
		})
	}

	return models, nil
}

// Chat sends a chat request to Google AI
func (p *GoogleProvider) Chat(ctx context.Context, req domain.ChatRequest) (*domain.ChatResponse, error) {
	model := req.Model
	if model == "" {
		model = p.config.DefaultModel
	}
	if model == "" {
		model = "gemini-2.0-flash"
	}

	// Build contents array
	contents := make([]map[string]any, 0)
	var systemInstruction string

	for _, m := range req.Messages {
		if m.Role == "system" {
			systemInstruction = m.Content
			continue
		}

		role := m.Role
		if role == "assistant" {
			role = "model"
		}

		contents = append(contents, map[string]any{
			"role": role,
			"parts": []map[string]string{
				{"text": m.Content},
			},
		})
	}

	// Build request body
	body := map[string]any{
		"contents": contents,
	}

	if systemInstruction != "" {
		body["systemInstruction"] = map[string]any{
			"parts": []map[string]string{
				{"text": systemInstruction},
			},
		}
	}

	// Generation config
	genConfig := map[string]any{}
	if req.MaxTokens > 0 {
		genConfig["maxOutputTokens"] = req.MaxTokens
	}
	if req.Temperature > 0 {
		genConfig["temperature"] = req.Temperature
	}
	if len(genConfig) > 0 {
		body["generationConfig"] = genConfig
	}

	// Tools
	if len(req.Tools) > 0 {
		body["tools"] = []map[string]any{
			{"functionDeclarations": p.convertTools(req.Tools)},
		}
	}

	url := fmt.Sprintf("%s/models/%s:generateContent?key=%s", googleBaseURL, model, p.config.APIKey)
	resp, err := p.DoRequest(ctx, "POST", url, body, nil)
	if err != nil {
		return nil, fmt.Errorf("chat request failed: %w", err)
	}

	return p.parseResponse(resp, model)
}

// convertTools converts domain tools to Google AI format
func (p *GoogleProvider) convertTools(tools []domain.ToolDef) []map[string]any {
	result := make([]map[string]any, len(tools))
	for i, t := range tools {
		result[i] = map[string]any{
			"name":        t.Name,
			"description": t.Description,
			"parameters":  t.Parameters,
		}
	}
	return result
}

// parseResponse parses the Google AI response
func (p *GoogleProvider) parseResponse(data []byte, model string) (*domain.ChatResponse, error) {
	var resp struct {
		Candidates []struct {
			Content struct {
				Parts []struct {
					Text         string `json:"text,omitempty"`
					FunctionCall *struct {
						Name string         `json:"name"`
						Args map[string]any `json:"args"`
					} `json:"functionCall,omitempty"`
				} `json:"parts"`
				Role string `json:"role"`
			} `json:"content"`
			FinishReason  string `json:"finishReason"`
			SafetyRatings []struct {
				Category    string `json:"category"`
				Probability string `json:"probability"`
			} `json:"safetyRatings"`
		} `json:"candidates"`
		UsageMetadata struct {
			PromptTokenCount     int `json:"promptTokenCount"`
			CandidatesTokenCount int `json:"candidatesTokenCount"`
			TotalTokenCount      int `json:"totalTokenCount"`
		} `json:"usageMetadata"`
	}

	if err := json.Unmarshal(data, &resp); err != nil {
		return nil, fmt.Errorf("failed to parse response: %w", err)
	}

	if len(resp.Candidates) == 0 {
		return nil, fmt.Errorf("no response from model")
	}

	result := &domain.ChatResponse{
		Model: model,
		Usage: &domain.Usage{
			PromptTokens:     resp.UsageMetadata.PromptTokenCount,
			CompletionTokens: resp.UsageMetadata.CandidatesTokenCount,
			TotalTokens:      resp.UsageMetadata.TotalTokenCount,
		},
	}

	// Process parts
	for _, part := range resp.Candidates[0].Content.Parts {
		if part.Text != "" {
			result.Content += part.Text
		}
		if part.FunctionCall != nil {
			args, _ := json.Marshal(part.FunctionCall.Args)
			result.ToolCalls = append(result.ToolCalls, domain.ToolCall{
				ID:        part.FunctionCall.Name, // Google doesn't provide IDs
				Name:      part.FunctionCall.Name,
				Arguments: string(args),
			})
		}
	}

	return result, nil
}

func init() {
	RegisterGlobal(NewGoogleProvider())
}
