// Package memorytools exposes CLI tools for the LaborForge memory system.
// These are thin HTTP wrappers over the `/admin/memory/*` FastAPI routes,
// so ops can run purge + audit operations without curl-and-copy.
package memorytools

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"os"
	"strings"
	"time"

	"github.com/laborforge/cli/internal/config"
	"github.com/laborforge/cli/internal/tools"
)

// -----------------------------------------------------------------------------
// MemoryPurgeTool — POST /admin/memory/purge
// -----------------------------------------------------------------------------

// MemoryPurgeTool cascades deletion of memory data for an entity (user,
// agent, or ecosystem) across agent_memories, memory_links, retrieval_metrics,
// Redis cache, and any configured external providers. Supports dry-run.
//
// Backend: modules/services/memory_purge_service.py
// Admin endpoint: modules/api/admin.py :: purge_memory_for_entity
//
// Auth: requires a superuser session token. The tool looks for, in order:
//  1. args["token"] (explicit override)
//  2. env LABORFORGE_API_TOKEN
//  3. env LABORFORGE_ACCESS_TOKEN
//  4. ~/.laborforge/session.json (cookie dump from CLI login flow — future)
//
// Without a valid token, the backend returns 401/403 and we surface that
// error verbatim; the caller is expected to supply credentials out of band
// until the CLI grows a `lf login` flow.
type MemoryPurgeTool struct{}

func (t *MemoryPurgeTool) Name() string { return "memory_purge" }

func (t *MemoryPurgeTool) Description() string {
	return "Cascading GDPR/CCPA purge of memory data for a user, agent, or ecosystem. " +
		"Deletes agent_memories, memory_links, retrieval_metrics, log rows, and Redis " +
		"cache; notifies external memory providers (mem0/zep); writes an immutable " +
		"PurgeAudit row. Requires superuser auth. Use dry_run=true to preview counts."
}

func (t *MemoryPurgeTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"entity_type": map[string]any{
				"type":        "string",
				"description": "Entity type to purge",
				"enum":        []string{"user", "agent", "ecosystem"},
			},
			"entity_id": map[string]any{
				"type":        "integer",
				"description": "Numeric ID of the entity to purge",
			},
			"reason": map[string]any{
				"type": "string",
				"description": "Short reason; typical values: 'gdpr_article_17', 'user_delete', " +
					"'admin_cleanup', 'compliance_requested'. Stored in the immutable " +
					"PurgeAudit row.",
			},
			"ecosystem_id": map[string]any{
				"type":        "integer",
				"description": "Optional tenant scope. Omit for cross-tenant purges (ecosystem tear-down).",
			},
			"dry_run": map[string]any{
				"type":        "boolean",
				"description": "If true, count deletions but do not actually delete.",
				"default":     false,
			},
			"token": map[string]any{
				"type":        "string",
				"description": "Superuser API token (overrides env vars). Prefer LABORFORGE_API_TOKEN env.",
			},
		},
		"required": []string{"entity_type", "entity_id", "reason"},
	}
}

func (t *MemoryPurgeTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:    tools.CategoryHealth,
		RequiresAPI: true,
		Dangerous:   true,
	}
}

// MemoryPurgeRequest mirrors modules/api/admin.py::MemoryPurgeRequest.
type memoryPurgeRequest struct {
	EcosystemID *int   `json:"ecosystem_id,omitempty"`
	EntityType  string `json:"entity_type"`
	EntityID    int    `json:"entity_id"`
	Reason      string `json:"reason"`
	DryRun      bool   `json:"dry_run"`
}

func (t *MemoryPurgeTool) Execute(args map[string]any) (*tools.Result, error) {
	entityType := asString(args, "entity_type")
	entityID := asInt(args, "entity_id")
	reason := asString(args, "reason")
	dryRun := asBool(args, "dry_run")

	if entityType == "" || entityID == 0 || reason == "" {
		return &tools.Result{
			Success: false,
			Error:   "entity_type, entity_id, and reason are required",
		}, nil
	}

	body := memoryPurgeRequest{
		EntityType: entityType,
		EntityID:   entityID,
		Reason:     reason,
		DryRun:     dryRun,
	}
	if v, ok := args["ecosystem_id"]; ok {
		if ecoID := toInt(v); ecoID != 0 {
			body.EcosystemID = &ecoID
		}
	}

	token := asString(args, "token")
	if token == "" {
		token = os.Getenv("LABORFORGE_API_TOKEN")
	}
	if token == "" {
		token = os.Getenv("LABORFORGE_ACCESS_TOKEN")
	}

	payload, err := json.Marshal(body)
	if err != nil {
		return &tools.Result{Success: false, Error: "marshal: " + err.Error()}, nil
	}

	apiURL := apiBaseURL() + "/admin/memory/purge"
	req, err := http.NewRequest(http.MethodPost, apiURL, bytes.NewReader(payload))
	if err != nil {
		return &tools.Result{Success: false, Error: "request: " + err.Error()}, nil
	}
	req.Header.Set("Content-Type", "application/json")
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}

	client := &http.Client{Timeout: 60 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return &tools.Result{Success: false, Error: "http: " + err.Error()}, nil
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(resp.Body)

	if resp.StatusCode == http.StatusUnauthorized || resp.StatusCode == http.StatusForbidden {
		return &tools.Result{
			Success: false,
			Error: fmt.Sprintf(
				"auth failed (status %d). Set LABORFORGE_API_TOKEN to a superuser token "+
					"or pass token=... explicitly.", resp.StatusCode,
			),
		}, nil
	}
	if resp.StatusCode >= 400 {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("server %d: %s", resp.StatusCode, strings.TrimSpace(string(raw))),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(raw, &result); err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("unparseable response: %s", strings.TrimSpace(string(raw))[:400]),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Memory Purge %s\n", strings.Repeat("=", 40)))
	if dryRun {
		sb.WriteString("[DRY RUN] No rows deleted.\n")
	}
	sb.WriteString(fmt.Sprintf("Entity: %s %d\n", entityType, entityID))
	sb.WriteString(fmt.Sprintf("Reason: %s\n", reason))
	if ms, ok := result["memories_deleted"].(float64); ok {
		sb.WriteString(fmt.Sprintf("  memories_deleted:           %d\n", int(ms)))
	}
	if vs, ok := result["vectors_deleted"].(float64); ok {
		sb.WriteString(fmt.Sprintf("  vectors_deleted:            %d\n", int(vs)))
	}
	if logs, ok := result["log_rows_deleted"].(float64); ok {
		sb.WriteString(fmt.Sprintf("  log_rows_deleted:           %d\n", int(logs)))
	}
	if ci, ok := result["cache_entries_invalidated"].(float64); ok {
		sb.WriteString(fmt.Sprintf("  cache_entries_invalidated:  %d\n", int(ci)))
	}
	if aid, ok := result["audit_id"].(float64); ok && aid > 0 {
		sb.WriteString(fmt.Sprintf("  audit_id:                   %d\n", int(aid)))
	}
	if providers, ok := result["external_providers_notified"].([]any); ok && len(providers) > 0 {
		sb.WriteString(fmt.Sprintf("  external_providers_notified: %v\n", providers))
	}
	if errDetails, ok := result["error_details"].(string); ok && errDetails != "" {
		sb.WriteString(fmt.Sprintf("  error_details:              %s\n", errDetails))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// -----------------------------------------------------------------------------
// MemoryPurgeAuditTool — GET /admin/memory/purge/audit
// -----------------------------------------------------------------------------

// MemoryPurgeAuditTool lists recent PurgeAudit rows — the immutable trail of
// every cascading purge executed by purge_entity. Useful for compliance review
// and for sanity-checking a planned purge's scope by looking at similar past
// entries.
type MemoryPurgeAuditTool struct{}

func (t *MemoryPurgeAuditTool) Name() string { return "memory_purge_audit" }

func (t *MemoryPurgeAuditTool) Description() string {
	return "List recent memory-purge audit rows (immutable, append-only). " +
		"Returns counts + metadata; never the purged content."
}

func (t *MemoryPurgeAuditTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"ecosystem_id": map[string]any{
				"type":        "integer",
				"description": "Filter to a single ecosystem; omit for all.",
			},
			"limit": map[string]any{
				"type":        "integer",
				"description": "Max rows to return (default 100).",
				"default":     100,
			},
			"token": map[string]any{
				"type":        "string",
				"description": "Superuser API token (overrides env vars).",
			},
		},
		"required": []string{},
	}
}

func (t *MemoryPurgeAuditTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:    tools.CategoryHealth,
		RequiresAPI: true,
	}
}

func (t *MemoryPurgeAuditTool) Execute(args map[string]any) (*tools.Result, error) {
	q := ""
	if v, ok := args["ecosystem_id"]; ok {
		if id := toInt(v); id != 0 {
			q += fmt.Sprintf("ecosystem_id=%d&", id)
		}
	}
	limit := asInt(args, "limit")
	if limit == 0 {
		limit = 100
	}
	q += fmt.Sprintf("limit=%d", limit)

	token := asString(args, "token")
	if token == "" {
		token = os.Getenv("LABORFORGE_API_TOKEN")
	}
	if token == "" {
		token = os.Getenv("LABORFORGE_ACCESS_TOKEN")
	}

	apiURL := apiBaseURL() + "/admin/memory/purge/audit?" + q
	req, err := http.NewRequest(http.MethodGet, apiURL, nil)
	if err != nil {
		return &tools.Result{Success: false, Error: err.Error()}, nil
	}
	if token != "" {
		req.Header.Set("Authorization", "Bearer "+token)
	}

	client := &http.Client{Timeout: 30 * time.Second}
	resp, err := client.Do(req)
	if err != nil {
		return &tools.Result{Success: false, Error: "http: " + err.Error()}, nil
	}
	defer resp.Body.Close()
	raw, _ := io.ReadAll(resp.Body)

	if resp.StatusCode >= 400 {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("server %d: %s", resp.StatusCode, strings.TrimSpace(string(raw))),
		}, nil
	}

	var result map[string]any
	if err := json.Unmarshal(raw, &result); err != nil {
		return &tools.Result{Success: false, Error: "unparseable response"}, nil
	}

	audits, _ := result["audits"].([]any)
	var sb strings.Builder
	sb.WriteString(fmt.Sprintf("Memory Purge Audit (%d rows)\n", len(audits)))
	sb.WriteString(strings.Repeat("=", 60) + "\n")
	for _, a := range audits {
		row, ok := a.(map[string]any)
		if !ok {
			continue
		}
		sb.WriteString(fmt.Sprintf(
			"• [%s] %s %v  reason=%s  mem=%v vec=%v  success=%v\n",
			asStringM(row, "created_at"),
			asStringM(row, "entity_type"),
			row["entity_id"],
			asStringM(row, "reason"),
			row["memories_deleted"],
			row["vectors_deleted"],
			row["success"],
		))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    result,
	}, nil
}

// -----------------------------------------------------------------------------
// Helpers
// -----------------------------------------------------------------------------

func apiBaseURL() string {
	if v := os.Getenv("LABORFORGE_API_URL"); v != "" {
		return strings.TrimRight(v, "/")
	}
	cfg, err := config.Load()
	if err == nil {
		return cfg.Server.APIURL()
	}
	return "http://localhost:17000"
}

func asString(args map[string]any, k string) string {
	if v, ok := args[k]; ok {
		if s, ok := v.(string); ok {
			return s
		}
	}
	return ""
}

func asStringM(m map[string]any, k string) string {
	if v, ok := m[k]; ok {
		if s, ok := v.(string); ok {
			return s
		}
		return fmt.Sprint(v)
	}
	return ""
}

func asInt(args map[string]any, k string) int {
	if v, ok := args[k]; ok {
		return toInt(v)
	}
	return 0
}

func toInt(v any) int {
	switch n := v.(type) {
	case int:
		return n
	case int32:
		return int(n)
	case int64:
		return int(n)
	case float64:
		return int(n)
	case float32:
		return int(n)
	}
	return 0
}

func asBool(args map[string]any, k string) bool {
	if v, ok := args[k]; ok {
		if b, ok := v.(bool); ok {
			return b
		}
	}
	return false
}

func init() {
	tools.Register(&MemoryPurgeTool{})
	tools.Register(&MemoryPurgeAuditTool{})
}
