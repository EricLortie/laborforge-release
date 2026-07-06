package appservice

import (
	"context"
	"encoding/json"
	"fmt"
	"net/http"
	"time"
)

// PlatformStatusView is the rich platform census the Overview surfaces beyond the
// flat inventory counts. It comes from /api/public/status (the nested
// `public_stats` block), which carries the active/disabled splits, MCP instance
// health, engagement texture, capability surface, and cost that the flattened
// /api/public/stats `_flat` map drops. Reachable=false when the API is down.
type PlatformStatusView struct {
	Reachable bool   `json:"reachable"`
	Health    string `json:"health"`

	// Entities — the active/disabled split is what makes a flat "26 agents"
	// legible (25 active · 1 disabled), and a disabled agent is a real signal.
	AgentsTotal    int `json:"agents_total"`
	AgentsEnabled  int `json:"agents_enabled"`
	AgentsDisabled int `json:"agents_disabled"`
	UsersTotal     int `json:"users_total"`
	Ecosystems     int `json:"ecosystems"`

	// Infrastructure — servers are definitions; instances are what's running.
	// mcpInstancesHealthy vs mcpInstances is the hidden health signal.
	MCPServers          int `json:"mcp_servers"`
	MCPInstances        int `json:"mcp_instances"`
	MCPInstancesHealthy int `json:"mcp_instances_healthy"`
	ToolsDiscovered     int `json:"tools_discovered"`
	Models              int `json:"models"`
	Providers           int `json:"providers"`

	// Engagement texture.
	Conversations       int            `json:"conversations"`
	ConversationsByType map[string]int `json:"conversations_by_type"`
	Messages            int            `json:"messages"`
	MessagesFromAgents  int            `json:"messages_from_agents"`
	MessagesFromUsers   int            `json:"messages_from_users"`
	MessagesFromSystem  int            `json:"messages_from_system"`
	AvgResponseMs       float64        `json:"avg_response_ms"`
	TotalTokens         int            `json:"total_tokens"`

	// Content — a large draft-summary backlog with ~none completed is a pipeline
	// signal (often just gated behind an autonomy pause, so the UI reads it in
	// context rather than always alarming).
	Documents          int `json:"documents"`
	SummariesTotal     int `json:"summaries_total"`
	SummariesCompleted int `json:"summaries_completed"`
	SummariesDraft     int `json:"summaries_draft"`

	// Automation + cost.
	Workflows           int     `json:"workflows"`
	WorkflowRuns        int     `json:"workflow_runs"`
	ToolCalls           int     `json:"tool_calls"`
	ToolCallsFailed     int     `json:"tool_calls_failed"`
	ToolSuccessRate     float64 `json:"tool_success_rate"`
	ActionPointsCharged int     `json:"action_points_charged"`

	// Task lifetime totals (complements the Backlog pipeline view).
	TasksTotal     int `json:"tasks_total"`
	TasksScheduled int `json:"tasks_scheduled"`
	TasksCompleted int `json:"tasks_completed"`
	TasksFailed    int `json:"tasks_failed"`
}

// PlatformStatus fetches the nested public census. Best-effort: a down or
// slow API returns a non-reachable view rather than a hard error, so the
// Overview degrades to its docker-derived tiers.
func (s *Service) PlatformStatus(ctx context.Context) (*PlatformStatusView, error) {
	url := s.apiURL + "/api/public/status"
	req, err := http.NewRequestWithContext(ctx, http.MethodGet, url, nil)
	if err != nil {
		return &PlatformStatusView{}, err
	}
	req.Header.Set("X-Ecosystem-ID", "1")

	// This census is expensive to compute (counts across many tables) and is
	// server-cached ~30s; a cold recompute can take ~10s, so the timeout is
	// generous. The frontend fetches it off the hot refresh path (cached,
	// non-blocking), so a slow call here never stalls the Overview.
	resp, err := (&http.Client{Timeout: 15 * time.Second}).Do(req)
	if err != nil {
		return &PlatformStatusView{}, nil // not reachable; caller degrades
	}
	defer resp.Body.Close()
	if resp.StatusCode != http.StatusOK {
		return &PlatformStatusView{}, fmt.Errorf("status api: status %d", resp.StatusCode)
	}

	var p struct {
		PlatformStatus string `json:"platform_status"`
		PublicStats    struct {
			Entities struct {
				Ecosystems     int `json:"ecosystems"`
				AgentsTotal    int `json:"agentsTotal"`
				AgentsEnabled  int `json:"agentsEnabled"`
				AgentsDisabled int `json:"agentsDisabled"`
				UsersTotal     int `json:"usersTotal"`
			} `json:"entities"`
			Engagement struct {
				Conversations       int            `json:"conversations"`
				ConversationsByType map[string]int `json:"conversationsByType"`
				Messages            int            `json:"messages"`
				MessagesFromAgents  int            `json:"messagesFromAgents"`
				MessagesFromUsers   int            `json:"messagesFromUsers"`
				MessagesFromSystem  int            `json:"messagesFromSystem"`
				AvgResponseTimeMs   float64        `json:"avgResponseTimeMs"`
				TotalTokens         int            `json:"totalTokens"`
			} `json:"engagement"`
			Content struct {
				Documents          int `json:"documents"`
				Summaries          int `json:"summaries"`
				SummariesCompleted int `json:"summariesCompleted"`
				SummariesDraft     int `json:"summariesDraft"`
			} `json:"content"`
			Automation struct {
				Workflows            int     `json:"workflows"`
				WorkflowRuns         int     `json:"workflowRuns"`
				ToolCalls            int     `json:"toolCalls"`
				ToolCallsFailed      int     `json:"toolCallsFailed"`
				ToolCallsSuccessRate float64 `json:"toolCallsSuccessRate"`
				ActionPointsCharged  int     `json:"actionPointsCharged"`
			} `json:"automation"`
			Infrastructure struct {
				McpServers          int `json:"mcpServers"`
				McpInstances        int `json:"mcpInstances"`
				McpInstancesHealthy int `json:"mcpInstancesHealthy"`
				ToolsDiscovered     int `json:"toolsDiscovered"`
				Models              int `json:"models"`
				Providers           int `json:"providers"`
			} `json:"infrastructure"`
			Tasks struct {
				Total     int `json:"total"`
				Scheduled int `json:"scheduled"`
				Completed int `json:"completed"`
				Failed    int `json:"failed"`
			} `json:"tasks"`
		} `json:"public_stats"`
	}
	if err := json.NewDecoder(resp.Body).Decode(&p); err != nil {
		return &PlatformStatusView{}, err
	}

	ps := p.PublicStats
	return &PlatformStatusView{
		Reachable:           true,
		Health:              p.PlatformStatus,
		AgentsTotal:         ps.Entities.AgentsTotal,
		AgentsEnabled:       ps.Entities.AgentsEnabled,
		AgentsDisabled:      ps.Entities.AgentsDisabled,
		UsersTotal:          ps.Entities.UsersTotal,
		Ecosystems:          ps.Entities.Ecosystems,
		MCPServers:          ps.Infrastructure.McpServers,
		MCPInstances:        ps.Infrastructure.McpInstances,
		MCPInstancesHealthy: ps.Infrastructure.McpInstancesHealthy,
		ToolsDiscovered:     ps.Infrastructure.ToolsDiscovered,
		Models:              ps.Infrastructure.Models,
		Providers:           ps.Infrastructure.Providers,
		Conversations:       ps.Engagement.Conversations,
		ConversationsByType: ps.Engagement.ConversationsByType,
		Messages:            ps.Engagement.Messages,
		MessagesFromAgents:  ps.Engagement.MessagesFromAgents,
		MessagesFromUsers:   ps.Engagement.MessagesFromUsers,
		MessagesFromSystem:  ps.Engagement.MessagesFromSystem,
		AvgResponseMs:       ps.Engagement.AvgResponseTimeMs,
		TotalTokens:         ps.Engagement.TotalTokens,
		Documents:           ps.Content.Documents,
		SummariesTotal:      ps.Content.Summaries,
		SummariesCompleted:  ps.Content.SummariesCompleted,
		SummariesDraft:      ps.Content.SummariesDraft,
		Workflows:           ps.Automation.Workflows,
		WorkflowRuns:        ps.Automation.WorkflowRuns,
		ToolCalls:           ps.Automation.ToolCalls,
		ToolCallsFailed:     ps.Automation.ToolCallsFailed,
		ToolSuccessRate:     ps.Automation.ToolCallsSuccessRate,
		ActionPointsCharged: ps.Automation.ActionPointsCharged,
		TasksTotal:          ps.Tasks.Total,
		TasksScheduled:      ps.Tasks.Scheduled,
		TasksCompleted:      ps.Tasks.Completed,
		TasksFailed:         ps.Tasks.Failed,
	}, nil
}
