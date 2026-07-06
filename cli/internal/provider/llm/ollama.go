package llm

import (
	"context"
	"encoding/json"
	"fmt"

	"github.com/laborforge/cli/internal/domain"
)

const (
	ollamaDefaultURL = "http://localhost:11434"
)

// OllamaProvider implements the LLM provider for Ollama
type OllamaProvider struct {
	*BaseProvider
	baseURL string
}

// NewOllamaProvider creates a new Ollama provider
func NewOllamaProvider() *OllamaProvider {
	return &OllamaProvider{
		BaseProvider: NewBaseProvider(domain.ProviderInfo{
			ID:          "ollama",
			Name:        "Ollama",
			Type:        domain.ProviderTypeLLM,
			Description: "Run LLMs locally with Ollama",
			DocsURL:     "https://ollama.ai",
			KeyRequired: false,
			KeyHint:     "No API key needed - Ollama runs locally",
		}),
		baseURL: ollamaDefaultURL,
	}
}

// Configure configures the Ollama provider
func (p *OllamaProvider) Configure(cfg domain.ProviderConfig) error {
	if err := p.BaseProvider.Configure(cfg); err != nil {
		return err
	}

	// Use custom base URL if provided
	if cfg.BaseURL != "" {
		p.baseURL = cfg.BaseURL
	}

	return nil
}

// ValidateKey validates that Ollama is running (no key needed)
func (p *OllamaProvider) ValidateKey(ctx context.Context, key string) error {
	// Just check if Ollama is running
	_, err := p.DoRequest(ctx, "GET", p.baseURL+"/api/tags", nil, nil)
	if err != nil {
		return fmt.Errorf("Ollama not running at %s - make sure Ollama is installed and running", p.baseURL)
	}
	return nil
}

// ListModels returns available Ollama models
func (p *OllamaProvider) ListModels(ctx context.Context) ([]domain.Model, error) {
	resp, err := p.DoRequest(ctx, "GET", p.baseURL+"/api/tags", nil, nil)
	if err != nil {
		return nil, fmt.Errorf("failed to list models: %w", err)
	}

	var result struct {
		Models []struct {
			Name       string `json:"name"`
			ModifiedAt string `json:"modified_at"`
			Size       int64  `json:"size"`
			Digest     string `json:"digest"`
			Details    struct {
				Format            string `json:"format"`
				Family            string `json:"family"`
				ParameterSize     string `json:"parameter_size"`
				QuantizationLevel string `json:"quantization_level"`
			} `json:"details"`
		} `json:"models"`
	}

	if err := json.Unmarshal(resp, &result); err != nil {
		return nil, fmt.Errorf("failed to parse models: %w", err)
	}

	models := make([]domain.Model, len(result.Models))
	for i, m := range result.Models {
		desc := m.Details.Family
		if m.Details.ParameterSize != "" {
			desc += " " + m.Details.ParameterSize
		}

		models[i] = domain.Model{
			ID:          m.Name,
			Name:        m.Name,
			Description: desc,
			Default:     i == 0, // First model is default
		}
	}

	return models, nil
}

// Chat sends a chat request to Ollama
func (p *OllamaProvider) Chat(ctx context.Context, req domain.ChatRequest) (*domain.ChatResponse, error) {
	model := req.Model
	if model == "" {
		model = p.config.DefaultModel
	}
	if model == "" {
		model = "llama3.2" // Common default model
	}

	// Build messages in Ollama format
	messages := make([]map[string]string, len(req.Messages))
	for i, m := range req.Messages {
		messages[i] = map[string]string{
			"role":    m.Role,
			"content": m.Content,
		}
	}

	// Build request body
	body := map[string]any{
		"model":    model,
		"messages": messages,
		"stream":   false,
	}

	if req.Temperature > 0 {
		body["options"] = map[string]any{
			"temperature": req.Temperature,
		}
	}

	// Note: Ollama tool support varies by model

	resp, err := p.DoRequest(ctx, "POST", p.baseURL+"/api/chat", body, nil)
	if err != nil {
		return nil, fmt.Errorf("chat request failed: %w", err)
	}

	return p.parseResponse(resp)
}

// parseResponse parses the Ollama response
func (p *OllamaProvider) parseResponse(data []byte) (*domain.ChatResponse, error) {
	var resp struct {
		Model   string `json:"model"`
		Message struct {
			Role    string `json:"role"`
			Content string `json:"content"`
		} `json:"message"`
		Done               bool `json:"done"`
		TotalDuration      int  `json:"total_duration"`
		PromptEvalCount    int  `json:"prompt_eval_count"`
		EvalCount          int  `json:"eval_count"`
		PromptEvalDuration int  `json:"prompt_eval_duration"`
		EvalDuration       int  `json:"eval_duration"`
	}

	if err := json.Unmarshal(data, &resp); err != nil {
		return nil, fmt.Errorf("failed to parse response: %w", err)
	}

	result := &domain.ChatResponse{
		Content: resp.Message.Content,
		Model:   resp.Model,
		Usage: &domain.Usage{
			PromptTokens:     resp.PromptEvalCount,
			CompletionTokens: resp.EvalCount,
			TotalTokens:      resp.PromptEvalCount + resp.EvalCount,
		},
	}

	return result, nil
}

// IsAvailable checks if Ollama is available
func (p *OllamaProvider) IsAvailable(ctx context.Context) bool {
	_, err := p.DoRequest(ctx, "GET", p.baseURL+"/api/tags", nil, nil)
	return err == nil
}

// PullModel pulls a model from the Ollama library
func (p *OllamaProvider) PullModel(ctx context.Context, model string) error {
	body := map[string]any{
		"name":   model,
		"stream": false,
	}

	_, err := p.DoRequest(ctx, "POST", p.baseURL+"/api/pull", body, nil)
	if err != nil {
		return fmt.Errorf("failed to pull model: %w", err)
	}

	return nil
}

func init() {
	RegisterGlobal(NewOllamaProvider())
}
