package llm

import (
	"bytes"
	"context"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"time"

	"github.com/laborforge/cli/internal/domain"
)

// BaseProvider provides common functionality for LLM providers
type BaseProvider struct {
	info       domain.ProviderInfo
	config     domain.ProviderConfig
	httpClient *http.Client
	configured bool
}

// NewBaseProvider creates a new base provider
func NewBaseProvider(info domain.ProviderInfo) *BaseProvider {
	return &BaseProvider{
		info: info,
		httpClient: &http.Client{
			Timeout: 120 * time.Second,
		},
	}
}

// Info returns provider metadata
func (p *BaseProvider) Info() domain.ProviderInfo {
	return p.info
}

// Configure configures the provider
func (p *BaseProvider) Configure(cfg domain.ProviderConfig) error {
	if p.info.KeyRequired && cfg.APIKey == "" {
		return fmt.Errorf("API key required for %s", p.info.Name)
	}
	p.config = cfg
	p.configured = true
	return nil
}

// Config returns the current configuration
func (p *BaseProvider) Config() domain.ProviderConfig {
	return p.config
}

// IsConfigured returns whether the provider is configured
func (p *BaseProvider) IsConfigured() bool {
	return p.configured
}

// HTTPClient returns the HTTP client
func (p *BaseProvider) HTTPClient() *http.Client {
	return p.httpClient
}

// SetHTTPClient sets a custom HTTP client
func (p *BaseProvider) SetHTTPClient(client *http.Client) {
	p.httpClient = client
}

// DoRequest performs an HTTP request with common handling
func (p *BaseProvider) DoRequest(ctx context.Context, method, url string, body any, headers map[string]string) ([]byte, error) {
	var bodyReader io.Reader
	if body != nil {
		jsonBody, err := json.Marshal(body)
		if err != nil {
			return nil, fmt.Errorf("failed to marshal request: %w", err)
		}
		bodyReader = bytes.NewReader(jsonBody)
	}

	req, err := http.NewRequestWithContext(ctx, method, url, bodyReader)
	if err != nil {
		return nil, fmt.Errorf("failed to create request: %w", err)
	}

	// Default headers
	req.Header.Set("Content-Type", "application/json")

	// Custom headers
	for k, v := range headers {
		req.Header.Set(k, v)
	}

	resp, err := p.httpClient.Do(req)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer func() { _ = resp.Body.Close() }()

	respBody, err := io.ReadAll(resp.Body)
	if err != nil {
		return nil, fmt.Errorf("failed to read response: %w", err)
	}

	if resp.StatusCode < 200 || resp.StatusCode >= 300 {
		return nil, &APIError{
			StatusCode: resp.StatusCode,
			Body:       string(respBody),
		}
	}

	return respBody, nil
}

// APIError represents an API error response
type APIError struct {
	StatusCode int
	Body       string
}

func (e *APIError) Error() string {
	return fmt.Sprintf("API error %d: %s", e.StatusCode, e.Body)
}

// IsAuthError returns true if this is an authentication error
func (e *APIError) IsAuthError() bool {
	return e.StatusCode == 401 || e.StatusCode == 403
}

// IsRateLimitError returns true if this is a rate limit error
func (e *APIError) IsRateLimitError() bool {
	return e.StatusCode == 429
}

// ParseError extracts error message from common API error formats
func ParseError(body []byte) string {
	// Try OpenAI format
	var openaiErr struct {
		Error struct {
			Message string `json:"message"`
		} `json:"error"`
	}
	if err := json.Unmarshal(body, &openaiErr); err == nil && openaiErr.Error.Message != "" {
		return openaiErr.Error.Message
	}

	// Try simple message format
	var simpleErr struct {
		Message string `json:"message"`
		Error   string `json:"error"`
	}
	if err := json.Unmarshal(body, &simpleErr); err == nil {
		if simpleErr.Message != "" {
			return simpleErr.Message
		}
		if simpleErr.Error != "" {
			return simpleErr.Error
		}
	}

	return string(body)
}
