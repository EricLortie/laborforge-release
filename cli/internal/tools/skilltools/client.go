package skilltools

import (
	"encoding/json"
	"fmt"
	"io"
	"net/http"
	"net/url"
	"os"
	"strings"
	"time"
)

// APIClient handles communication with the LaborForge API
type APIClient struct {
	baseURL     string
	ecosystemID string
	client      *http.Client
}

// NewAPIClient creates a new client for the LaborForge API
func NewAPIClient() *APIClient {
	baseURL := os.Getenv("LABORFORGE_API_URL")
	if baseURL == "" {
		baseURL = "http://localhost:17000"
	}

	ecosystemID := os.Getenv("LABORFORGE_ECOSYSTEM_ID")
	if ecosystemID == "" {
		ecosystemID = "1" // Default to admin ecosystem
	}

	return &APIClient{
		baseURL:     strings.TrimSuffix(baseURL, "/"),
		ecosystemID: ecosystemID,
		client: &http.Client{
			Timeout: 30 * time.Second,
		},
	}
}

// RegistryInfo represents a skill registry
type RegistryInfo struct {
	Slug        string `json:"slug"`
	Name        string `json:"name"`
	Description string `json:"description"`
	AdapterType string `json:"adapter_type"`
	IsEnabled   bool   `json:"is_enabled"`
	IsSystem    bool   `json:"is_system"`
}

// RegistryListResponse is the response from listing registries
type RegistryListResponse struct {
	Registries []RegistryInfo `json:"registries"`
	Total      int            `json:"total"`
}

// SkillResult represents a skill from search results
type SkillResult struct {
	Slug         string   `json:"slug"`
	Name         string   `json:"name"`
	Description  string   `json:"description"`
	Category     string   `json:"category"`
	Author       string   `json:"author,omitempty"`
	Stars        int      `json:"stars,omitempty"`
	Downloads    int      `json:"downloads,omitempty"`
	Version      string   `json:"version,omitempty"`
	Tags         []string `json:"tags,omitempty"`
	RegistrySlug string   `json:"registry_slug,omitempty"`
	IsImported   bool     `json:"is_imported,omitempty"`
	LocalSkillID int      `json:"local_skill_id,omitempty"`
}

// SearchResponse is the response from skill search
type SearchResponse struct {
	Results []SkillResult `json:"results"`
	Total   int           `json:"total"`
	Query   string        `json:"query,omitempty"`
}

// SkillPreview represents detailed skill info before import
type SkillPreview struct {
	Slug            string                 `json:"slug"`
	Name            string                 `json:"name"`
	Description     string                 `json:"description"`
	Category        string                 `json:"category"`
	Author          string                 `json:"author,omitempty"`
	Version         string                 `json:"version,omitempty"`
	PromptTemplate  string                 `json:"prompt_template,omitempty"`
	InputSchema     map[string]interface{} `json:"input_schema,omitempty"`
	RequiredTools   []string               `json:"required_tools,omitempty"`
	Tags            []string               `json:"tags,omitempty"`
	License         string                 `json:"license,omitempty"`
	Homepage        string                 `json:"homepage,omitempty"`
	AlreadyImported bool                   `json:"already_imported"`
	LocalSkillID    int                    `json:"local_skill_id,omitempty"`
}

// ImportResponse is the response from importing a skill
type ImportResponse struct {
	Success   bool   `json:"success"`
	SkillID   int    `json:"skill_id,omitempty"`
	SkillSlug string `json:"skill_slug,omitempty"`
	Message   string `json:"message,omitempty"`
	Error     string `json:"error,omitempty"`
}

// SyncResponse is the response from syncing a skill
type SyncResponse struct {
	Success    bool   `json:"success"`
	WasUpdated bool   `json:"was_updated"`
	OldVersion string `json:"old_version,omitempty"`
	NewVersion string `json:"new_version,omitempty"`
	Message    string `json:"message,omitempty"`
	Error      string `json:"error,omitempty"`
}

// ImportedSkill represents a skill that was imported from external registry
type ImportedSkill struct {
	ID             int    `json:"id"`
	Slug           string `json:"slug"`
	Name           string `json:"name"`
	Description    string `json:"description"`
	Category       string `json:"category"`
	SourceRegistry string `json:"source_registry"`
	SourceSlug     string `json:"source_slug"`
	SourceVersion  string `json:"source_version"`
	SyncPolicy     string `json:"sync_policy"`
	LastSyncedAt   string `json:"last_synced_at,omitempty"`
	NeedsSync      bool   `json:"needs_sync"`
}

// ImportedSkillsResponse is the response from listing imported skills
type ImportedSkillsResponse struct {
	Skills []ImportedSkill `json:"skills"`
	Total  int             `json:"total"`
}

// doRequest performs an HTTP request with ecosystem header
func (c *APIClient) doRequest(method, path string, body io.Reader) (*http.Response, error) {
	req, err := http.NewRequest(method, c.baseURL+path, body)
	if err != nil {
		return nil, err
	}

	req.Header.Set("Content-Type", "application/json")
	req.Header.Set("X-Ecosystem-ID", c.ecosystemID)

	return c.client.Do(req)
}

// ListRegistries returns available skill registries
func (c *APIClient) ListRegistries() (*RegistryListResponse, error) {
	resp, err := c.doRequest("GET", "/api/skills/external/registries", nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var result RegistryListResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return &result, nil
}

// SearchSkills searches for skills in a registry
func (c *APIClient) SearchSkills(registrySlug, query string, limit int) (*SearchResponse, error) {
	params := url.Values{}
	if query != "" {
		params.Set("query", query)
	}
	if limit > 0 {
		params.Set("limit", fmt.Sprintf("%d", limit))
	}

	path := fmt.Sprintf("/api/skills/external/registries/%s/search?%s", registrySlug, params.Encode())
	resp, err := c.doRequest("GET", path, nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var result SearchResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return &result, nil
}

// PreviewSkill gets detailed info about a skill before import
func (c *APIClient) PreviewSkill(registrySlug, skillSlug string) (*SkillPreview, error) {
	path := fmt.Sprintf("/api/skills/external/registries/%s/skills/%s/preview", registrySlug, skillSlug)
	resp, err := c.doRequest("GET", path, nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var result SkillPreview
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return &result, nil
}

// ImportSkill imports a skill from a registry
func (c *APIClient) ImportSkill(registrySlug, skillSlug string, syncPolicy string) (*ImportResponse, error) {
	reqBody := map[string]string{
		"skill_slug":  skillSlug,
		"sync_policy": syncPolicy,
	}
	bodyBytes, _ := json.Marshal(reqBody)

	path := fmt.Sprintf("/api/skills/external/registries/%s/import", registrySlug)
	resp, err := c.doRequest("POST", path, strings.NewReader(string(bodyBytes)))
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	var result ImportResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("failed to decode response: %s", string(body))
	}

	if resp.StatusCode != http.StatusOK && resp.StatusCode != http.StatusCreated {
		if result.Error != "" {
			return nil, fmt.Errorf("import failed: %s", result.Error)
		}
		return nil, fmt.Errorf("import failed with status %d", resp.StatusCode)
	}

	return &result, nil
}

// SyncSkill syncs an imported skill with its source
func (c *APIClient) SyncSkill(skillID int) (*SyncResponse, error) {
	path := fmt.Sprintf("/api/skills/external/%d/sync", skillID)
	resp, err := c.doRequest("POST", path, nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	var result SyncResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return &result, nil
}

// ListImportedSkills lists skills imported from external registries
func (c *APIClient) ListImportedSkills() (*ImportedSkillsResponse, error) {
	resp, err := c.doRequest("GET", "/api/skills/external/imported", nil)
	if err != nil {
		return nil, fmt.Errorf("request failed: %w", err)
	}
	defer resp.Body.Close()

	if resp.StatusCode != http.StatusOK {
		body, _ := io.ReadAll(resp.Body)
		return nil, fmt.Errorf("API error (status %d): %s", resp.StatusCode, string(body))
	}

	var result ImportedSkillsResponse
	if err := json.NewDecoder(resp.Body).Decode(&result); err != nil {
		return nil, fmt.Errorf("failed to decode response: %w", err)
	}

	return &result, nil
}
