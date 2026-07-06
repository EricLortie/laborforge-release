package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

// CallEntityRef is a slim named + routable reference to an in-app entity
// (ecosystem or agent). ID is the DB primary key; Slug is the URL segment.
type CallEntityRef struct {
	ID   int    `json:"id"`
	Name string `json:"name"`
	Slug string `json:"slug"`
}

// GenerationCallView is one provider call in the live feed, from
// /api/public/metrics/generation-calls. Modality spans llm/embedding/tts/stt/
// image_gen/video_gen. Active marks an in-flight (started + recent) call.
// TotalTokens, DurationMs and CostUsd are pointers because the API sends null
// while a call is in flight or when cost visibility is off.
// Ecosystem is always present; Agent, ConversationSlug, WorkflowSlug are set
// only when the call originated from those contexts.
type GenerationCallView struct {
	ID               int64          `json:"id"`
	Modality         string         `json:"modality"`
	Provider         string         `json:"provider"`
	Model            string         `json:"model"`
	Operation        string         `json:"operation"`
	Status           string         `json:"status"`
	Active           bool           `json:"active"`
	TotalTokens      *int           `json:"totalTokens"`
	InputTokens      *int           `json:"inputTokens"`
	OutputTokens     *int           `json:"outputTokens"`
	DurationMs       *int           `json:"durationMs"`
	CreatedAt        string         `json:"createdAt"`
	ErrorType        string         `json:"errorType"`
	ErrorMessage     string         `json:"errorMessage"`
	CostUsd          *float64       `json:"costUsd"`
	Ecosystem        *CallEntityRef `json:"ecosystem"`
	Agent            *CallEntityRef `json:"agent"`
	ConversationSlug string         `json:"conversationSlug"`
	WorkflowSlug     string         `json:"workflowSlug"`
	WorkflowName     string         `json:"workflowName"`
	// TraceID is the OpenTelemetry trace_id of the turn this call belongs to
	// (resolved server-side via the call's Message — ProviderCallAttempt has no
	// trace_id of its own). Empty when the call never produced a saved message
	// (background/non-conversational calls) — there is then nothing to expand.
	TraceID string `json:"traceId"`
}

// RelatedCallView is one sibling provider call sharing a trace (a GenerationCallTrace result).
type RelatedCallView struct {
	ID        int64          `json:"id"`
	Modality  string         `json:"modality"`
	Provider  string         `json:"provider"`
	Model     string         `json:"model"`
	Status    string         `json:"status"`
	CreatedAt string         `json:"createdAt"`
	Ecosystem *CallEntityRef `json:"ecosystem"`
	Agent     *CallEntityRef `json:"agent"`
}

// TraceToolCallView is one MCP tool call sharing a trace (a GenerationCallTrace result).
type TraceToolCallView struct {
	ID               int64          `json:"id"`
	ToolName         string         `json:"toolName"`
	Success          bool           `json:"success"`
	DurationMs       *int           `json:"durationMs"`
	Timestamp        string         `json:"timestamp"`
	ErrorMessage     string         `json:"errorMessage"`
	Ecosystem        *CallEntityRef `json:"ecosystem"`
	Agent            *CallEntityRef `json:"agent"`
	ConversationSlug string         `json:"conversationSlug"`
}

// TraceView is one call's turn expanded — the Generation Calls "expand" action's result.
type TraceView struct {
	TraceID      string              `json:"traceId"`
	ToolCalls    []TraceToolCallView `json:"toolCalls"`
	RelatedCalls []RelatedCallView   `json:"relatedCalls"`
}

// GenerationFeedView is the feed payload. CostVisible mirrors the API's gate
// (is_platform_public_cost_visible) so the UI knows whether CostUsd is meaningful.
type GenerationFeedView struct {
	Calls       []GenerationCallView `json:"calls"`
	CostVisible bool                 `json:"costVisible"`
}

// GenerationCalls fetches the recent provider-call feed. Best-effort: returns an
// error when the API isn't reachable (the feed panel hides itself then).
func (s *Service) GenerationCalls(ctx context.Context) (*GenerationFeedView, error) {
	url := s.apiURL + "/api/public/metrics/generation-calls?limit=30"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := (&http.Client{Timeout: 6 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("generation-calls api: status %d", resp.StatusCode)
	}
	var v GenerationFeedView
	if err := json.NewDecoder(resp.Body).Decode(&v); err != nil {
		return nil, err
	}
	return &v, nil
}

// GenerationCallTrace expands one call into its turn: the tool calls and
// sibling provider calls sharing its trace_id (Generation Calls "expand"
// action). A call with no trace (background/non-conversational) returns an
// empty-but-valid TraceView, not an error.
func (s *Service) GenerationCallTrace(ctx context.Context, callID int64) (*TraceView, error) {
	url := fmt.Sprintf("%s/api/public/metrics/generation-calls/%d/trace", s.apiURL, callID)
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return nil, err
	}
	resp, err := (&http.Client{Timeout: 6 * time.Second}).Do(req)
	if err != nil {
		return nil, err
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return nil, fmt.Errorf("generation-call-trace api: status %d", resp.StatusCode)
	}
	var v TraceView
	if err := json.NewDecoder(resp.Body).Decode(&v); err != nil {
		return nil, err
	}
	return &v, nil
}
