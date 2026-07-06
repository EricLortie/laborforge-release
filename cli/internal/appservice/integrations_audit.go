package appservice

import (
	"context"
	"encoding/json"
	"net/http"
	"time"
)

// Integrations audit — the Console's Monitor → Integrations view. A REVIEW
// surface, not a configuration one: every integration the platform can use,
// whether it's configured (and via which credential layer), how much it's
// been used lately, and whether it's healthy. The platform half comes from
// the scrubbed public endpoint (names/booleans/counters only — key material
// never crosses this boundary); the host half (file-layer keys, local model
// engine) is read directly by the Console since it owns the host.

// IntegrationView mirrors one entry of /api/public/integrations-audit.
type IntegrationView struct {
	Key        string   `json:"key"`
	Label      string   `json:"label"`
	Domain     string   `json:"domain"` // llm|search|voice|email|comms|storage|registry|federation|agents
	Configured bool     `json:"configured"`
	Sources    []string `json:"sources,omitempty"` // credential layers holding a real value: file|db|env
	Calls7d    int64    `json:"calls_7d"`
	Errors7d   int64    `json:"errors_7d"`
	Cost7dUSD  float64  `json:"cost_7d_usd"`
	Tokens7d   int64    `json:"tokens_7d"`
	LastUsed   string   `json:"last_used,omitempty"`
	Breaker    string   `json:"breaker,omitempty"` // circuit-breaker state when one exists (open/half_open/closed)
	Degraded   bool     `json:"degraded"`
}

// IntegrationsHostView carries the truths only the host can know.
type IntegrationsHostView struct {
	OllamaAlive   bool           `json:"ollama_alive"`
	FileProviders []ProviderView `json:"file_providers"` // config/api_keys.yaml layer (LLM keys)
}

// IntegrationsAuditView is the full audit the view renders.
type IntegrationsAuditView struct {
	Reachable    bool                 `json:"reachable"` // platform API answered
	GeneratedAt  string               `json:"generated_at,omitempty"`
	Posture      string               `json:"posture,omitempty"` // install posture marker, when recorded
	Integrations []IntegrationView    `json:"integrations"`
	Host         IntegrationsHostView `json:"host"`
}

// IntegrationsAudit fetches the platform audit and merges host-side state.
// Degrades gracefully: with the API down the host block still populates, so
// the view stays useful on a stopped/unseeded stack.
func (s *Service) IntegrationsAudit(ctx context.Context) (*IntegrationsAuditView, error) {
	out := &IntegrationsAuditView{}

	// Host truths first — these never depend on the stack.
	out.Host.OllamaAlive = s.OllamaAlive(ctx)
	if ps, err := s.ProvidersStatus(ctx); err == nil && ps != nil {
		out.Host.FileProviders = ps.Providers
	}

	reqCtx, cancel := context.WithTimeout(ctx, 15*time.Second)
	defer cancel()
	req, _ := http.NewRequestWithContext(reqCtx, http.MethodGet, s.apiURL+"/api/public/integrations-audit", nil)
	resp, err := http.DefaultClient.Do(req)
	if err != nil {
		return out, nil // API down is a state, not an error — host block carries the view
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return out, nil
	}
	var payload struct {
		GeneratedAt  string            `json:"generated_at"`
		Posture      string            `json:"install_posture"`
		Integrations []IntegrationView `json:"integrations"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&payload); err != nil {
		return out, nil
	}
	out.Reachable = true
	out.GeneratedAt = payload.GeneratedAt
	out.Posture = payload.Posture
	out.Integrations = payload.Integrations
	return out, nil
}
