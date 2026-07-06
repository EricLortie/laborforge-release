package llm

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"

	"github.com/laborforge/cli/internal/domain"
)

func TestNewBaseProvider(t *testing.T) {
	info := domain.ProviderInfo{
		ID:          "test",
		Name:        "Test Provider",
		Type:        domain.ProviderTypeLLM,
		Description: "A test provider",
		KeyRequired: true,
		KeyPrefix:   "test-",
	}

	provider := NewBaseProvider(info)
	if provider == nil {
		t.Fatal("NewBaseProvider() returned nil")
	}

	gotInfo := provider.Info()
	if gotInfo.ID != info.ID {
		t.Errorf("Info().ID = %q, want %q", gotInfo.ID, info.ID)
	}
	if gotInfo.Name != info.Name {
		t.Errorf("Info().Name = %q, want %q", gotInfo.Name, info.Name)
	}
}

func TestBaseProviderConfigure(t *testing.T) {
	info := domain.ProviderInfo{ID: "test", Name: "Test"}
	provider := NewBaseProvider(info)

	cfg := domain.ProviderConfig{
		APIKey:       "test-key-123",
		BaseURL:      "https://api.test.com",
		DefaultModel: "test-model",
	}

	err := provider.Configure(cfg)
	if err != nil {
		t.Errorf("Configure() error: %v", err)
	}

	// Verify config is stored
	if provider.config.APIKey != cfg.APIKey {
		t.Errorf("config.APIKey = %q, want %q", provider.config.APIKey, cfg.APIKey)
	}
}

func TestBaseProviderConfigureRequiresKey(t *testing.T) {
	info := domain.ProviderInfo{ID: "test", Name: "Test", KeyRequired: true}
	provider := NewBaseProvider(info)

	cfg := domain.ProviderConfig{
		APIKey: "", // Empty key
	}

	err := provider.Configure(cfg)
	if err == nil {
		t.Error("Configure() should error when API key required but not provided")
	}
}

func TestBaseProviderDoRequest(t *testing.T) {
	// Create test server
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		// Check method
		if r.Method != "POST" {
			t.Errorf("Expected POST, got %s", r.Method)
		}

		// Check content type
		if ct := r.Header.Get("Content-Type"); ct != "application/json" {
			t.Errorf("Expected Content-Type application/json, got %s", ct)
		}

		// Check custom header
		if auth := r.Header.Get("X-Auth"); auth != "test-auth" {
			t.Errorf("Expected X-Auth header, got %s", auth)
		}

		// Parse request body
		var body map[string]any
		json.NewDecoder(r.Body).Decode(&body)

		// Send response
		w.Header().Set("Content-Type", "application/json")
		json.NewEncoder(w).Encode(map[string]any{
			"result":  "success",
			"message": body["message"],
		})
	}))
	defer server.Close()

	info := domain.ProviderInfo{ID: "test", Name: "Test"}
	provider := NewBaseProvider(info)

	ctx := context.Background()
	headers := map[string]string{"X-Auth": "test-auth"}
	body := map[string]any{"message": "hello"}

	resp, err := provider.DoRequest(ctx, "POST", server.URL, body, headers)
	if err != nil {
		t.Fatalf("DoRequest() error: %v", err)
	}

	var result map[string]any
	if err := json.Unmarshal(resp, &result); err != nil {
		t.Fatalf("Failed to parse response: %v", err)
	}

	if result["result"] != "success" {
		t.Errorf("Expected result=success, got %v", result["result"])
	}
}

func TestBaseProviderDoRequestError(t *testing.T) {
	// Create test server that returns error
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusUnauthorized)
		json.NewEncoder(w).Encode(map[string]any{
			"error": map[string]any{
				"message": "Invalid API key",
				"type":    "authentication_error",
			},
		})
	}))
	defer server.Close()

	info := domain.ProviderInfo{ID: "test", Name: "Test"}
	provider := NewBaseProvider(info)

	ctx := context.Background()
	_, err := provider.DoRequest(ctx, "GET", server.URL, nil, nil)

	if err == nil {
		t.Fatal("DoRequest() should return error for 401 response")
	}

	apiErr, ok := err.(*APIError)
	if !ok {
		t.Fatalf("Error should be *APIError, got %T", err)
	}

	if apiErr.StatusCode != http.StatusUnauthorized {
		t.Errorf("APIError.StatusCode = %d, want %d", apiErr.StatusCode, http.StatusUnauthorized)
	}

	if !apiErr.IsAuthError() {
		t.Error("APIError.IsAuthError() should return true for 401")
	}
}

func TestBaseProviderDoRequestRateLimit(t *testing.T) {
	// Create test server that returns rate limit error
	server := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "application/json")
		w.WriteHeader(http.StatusTooManyRequests)
		json.NewEncoder(w).Encode(map[string]any{
			"error": map[string]any{
				"message": "Rate limit exceeded",
			},
		})
	}))
	defer server.Close()

	info := domain.ProviderInfo{ID: "test", Name: "Test"}
	provider := NewBaseProvider(info)

	ctx := context.Background()
	_, err := provider.DoRequest(ctx, "GET", server.URL, nil, nil)

	if err == nil {
		t.Fatal("DoRequest() should return error for 429 response")
	}

	apiErr, ok := err.(*APIError)
	if !ok {
		t.Fatalf("Error should be *APIError, got %T", err)
	}

	if !apiErr.IsRateLimitError() {
		t.Error("APIError.IsRateLimitError() should return true for 429")
	}
}

func TestAPIError(t *testing.T) {
	tests := []struct {
		name        string
		statusCode  int
		isAuth      bool
		isRateLimit bool
	}{
		{"auth error 401", 401, true, false},
		{"auth error 403", 403, true, false},
		{"rate limit", 429, false, true},
		{"server error", 500, false, false},
		{"bad request", 400, false, false},
		{"not found", 404, false, false},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			err := &APIError{
				StatusCode: tt.statusCode,
				Body:       "test error",
			}

			if err.IsAuthError() != tt.isAuth {
				t.Errorf("IsAuthError() = %v, want %v", err.IsAuthError(), tt.isAuth)
			}
			if err.IsRateLimitError() != tt.isRateLimit {
				t.Errorf("IsRateLimitError() = %v, want %v", err.IsRateLimitError(), tt.isRateLimit)
			}
		})
	}
}

func TestAPIErrorError(t *testing.T) {
	err := &APIError{
		StatusCode: 401,
		Body:       "Invalid API key",
	}

	errStr := err.Error()
	if errStr == "" {
		t.Error("Error() should not return empty string")
	}

	// Should contain status code
	if !strings.Contains(errStr, "401") {
		t.Errorf("Error() should contain status code, got %q", errStr)
	}
}

func TestParseError(t *testing.T) {
	tests := []struct {
		name     string
		body     string
		expected string
	}{
		{
			name:     "OpenAI format",
			body:     `{"error":{"message":"Invalid API key","type":"authentication_error"}}`,
			expected: "Invalid API key",
		},
		{
			name:     "simple message",
			body:     `{"message":"Something went wrong"}`,
			expected: "Something went wrong",
		},
		{
			name:     "error string",
			body:     `{"error":"Bad request"}`,
			expected: "Bad request",
		},
		{
			name:     "plain text",
			body:     `Plain error text`,
			expected: "Plain error text",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			result := ParseError([]byte(tt.body))
			if result != tt.expected {
				t.Errorf("ParseError() = %q, want %q", result, tt.expected)
			}
		})
	}
}

func TestBaseProviderConfig(t *testing.T) {
	info := domain.ProviderInfo{ID: "test", Name: "Test"}
	provider := NewBaseProvider(info)

	cfg := domain.ProviderConfig{
		APIKey:       "test-key",
		DefaultModel: "test-model",
	}
	provider.Configure(cfg)

	got := provider.Config()
	if got.APIKey != cfg.APIKey {
		t.Errorf("Config().APIKey = %q, want %q", got.APIKey, cfg.APIKey)
	}
}

func TestBaseProviderIsConfigured(t *testing.T) {
	info := domain.ProviderInfo{ID: "test", Name: "Test"}
	provider := NewBaseProvider(info)

	if provider.IsConfigured() {
		t.Error("IsConfigured() should be false before Configure()")
	}

	provider.Configure(domain.ProviderConfig{})

	if !provider.IsConfigured() {
		t.Error("IsConfigured() should be true after Configure()")
	}
}

func TestBaseProviderHTTPClient(t *testing.T) {
	info := domain.ProviderInfo{ID: "test", Name: "Test"}
	provider := NewBaseProvider(info)

	client := provider.HTTPClient()
	if client == nil {
		t.Error("HTTPClient() should not return nil")
	}

	// Set custom client
	customClient := &http.Client{}
	provider.SetHTTPClient(customClient)

	if provider.HTTPClient() != customClient {
		t.Error("SetHTTPClient() should set the client")
	}
}
