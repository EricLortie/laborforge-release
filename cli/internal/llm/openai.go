package llm

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"

	"github.com/laborforge/cli/internal/config"
)

const openAIBaseURL = "https://api.openai.com/v1"

// OpenAIClient implements the Client interface for OpenAI
type OpenAIClient struct {
	apiKey  string
	model   string
	baseURL string
	client  *http.Client
}

// NewOpenAIClient creates a new OpenAI client
func NewOpenAIClient(cfg config.LLMConfig) (*OpenAIClient, error) {
	if cfg.APIKey == "" {
		return nil, fmt.Errorf("OpenAI API key is required")
	}

	baseURL := cfg.BaseURL
	if baseURL == "" {
		baseURL = openAIBaseURL
	}

	model := cfg.Model
	if model == "" {
		model = "gpt-4o"
	}

	return &OpenAIClient{
		apiKey:  cfg.APIKey,
		model:   model,
		baseURL: baseURL,
		client:  &http.Client{},
	}, nil
}

// Chat sends messages to OpenAI and returns the response
func (c *OpenAIClient) Chat(messages []Message, tools []ToolDefinition) (*Response, error) {
	// OpenAI uses similar format to OpenRouter
	type oaiMessage struct {
		Role    string `json:"role"`
		Content string `json:"content"`
	}

	type oaiToolFunction struct {
		Name        string         `json:"name"`
		Description string         `json:"description"`
		Parameters  map[string]any `json:"parameters"`
	}

	type oaiTool struct {
		Type     string          `json:"type"`
		Function oaiToolFunction `json:"function"`
	}

	type oaiRequest struct {
		Model    string       `json:"model"`
		Messages []oaiMessage `json:"messages"`
		Tools    []oaiTool    `json:"tools,omitempty"`
	}

	oaiMessages := make([]oaiMessage, len(messages))
	for i, m := range messages {
		oaiMessages[i] = oaiMessage{
			Role:    m.Role,
			Content: m.Content,
		}
	}

	var oaiTools []oaiTool
	if len(tools) > 0 {
		oaiTools = make([]oaiTool, len(tools))
		for i, t := range tools {
			oaiTools[i] = oaiTool{
				Type:     "function",
				Function: oaiToolFunction(t),
			}
		}
	}

	reqBody := oaiRequest{
		Model:    c.model,
		Messages: oaiMessages,
		Tools:    oaiTools,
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

	resp, err := c.client.Do(req)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	body, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("failed to read response: %w", err)
	}

	type oaiResponse struct {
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

	var oaiResp oaiResponse
	if err := json.Unmarshal(body, &oaiResp); err != nil {
		return nil, fmt.Errorf("failed to parse response: %w", err)
	}

	if oaiResp.Error != nil {
		return nil, fmt.Errorf("API error: %s", oaiResp.Error.Message)
	}

	if len(oaiResp.Choices) == 0 {
		return nil, fmt.Errorf("no response from API")
	}

	choice := oaiResp.Choices[0]
	response := &Response{
		Content: choice.Message.Content,
	}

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
