package mcp

import (
	"encoding/json"
	"fmt"
	"os"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/tools"
)

// ExternalDepsTool installs external MCP server dependencies
type ExternalDepsTool struct{}

// ExternalRepo represents an external repository configuration
type ExternalRepo struct {
	URL               string   `json:"url"`
	Branch            string   `json:"branch"`
	TargetDir         string   `json:"target_dir"`
	PostCloneCommands []string `json:"post_clone_commands"`
	AutoInstall       bool     `json:"auto_install"`
}

// MCPManifest represents the relevant parts of an MCP server manifest
type MCPManifest struct {
	PackageID    string        `json:"package_id"`
	DisplayName  string        `json:"display_name"`
	InstallType  string        `json:"install_type"`
	ExternalRepo *ExternalRepo `json:"external_repo"`
}

func init() {
	tools.Register(&ExternalDepsTool{})
}

func (t *ExternalDepsTool) Name() string {
	return "mcp_external_deps"
}

func (t *ExternalDepsTool) Description() string {
	return "Install external MCP server dependencies (clone repos, run setup commands)"
}

func (t *ExternalDepsTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"server": map[string]any{
				"type":        "string",
				"description": "Specific MCP server to install (e.g., 'davinci-resolve'). If empty, installs all auto_install servers.",
			},
			"force": map[string]any{
				"type":        "boolean",
				"description": "Force reinstall even if already cloned",
			},
			"skip_post_clone": map[string]any{
				"type":        "boolean",
				"description": "Skip post-clone commands (pip install, go build, etc.)",
			},
			"list_only": map[string]any{
				"type":        "boolean",
				"description": "Only list external deps, don't install",
			},
		},
		"required": []string{},
	}
}

func (t *ExternalDepsTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryMCP,
		Dangerous:      false,
		RequiresAPI:    false,
		RequiresDocker: false,
	}
}

func (t *ExternalDepsTool) Execute(args map[string]any) (*tools.Result, error) {
	server, _ := args["server"].(string)
	force, _ := args["force"].(bool)
	skipPostClone, _ := args["skip_post_clone"].(bool)
	listOnly, _ := args["list_only"].(bool)

	// Find the repo root (where imports/packages is)
	repoRoot, err := findRepoRoot()
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("Failed to find repo root: %v", err),
		}, nil
	}

	// Scan for MCP server manifests with external repos
	manifests, err := scanExternalRepos(repoRoot)
	if err != nil {
		return &tools.Result{
			Success: false,
			Message: fmt.Sprintf("Failed to scan manifests: %v", err),
		}, nil
	}

	if len(manifests) == 0 {
		return &tools.Result{
			Success: true,
			Message: "No MCP servers with external repos found",
		}, nil
	}

	// Filter if specific server requested
	if server != "" {
		filtered := make([]MCPManifest, 0)
		for _, m := range manifests {
			if m.PackageID == server {
				filtered = append(filtered, m)
				break
			}
		}
		if len(filtered) == 0 {
			return &tools.Result{
				Success: false,
				Message: fmt.Sprintf("MCP server '%s' not found or has no external repo", server),
			}, nil
		}
		manifests = filtered
	}

	// List only mode
	if listOnly {
		var sb strings.Builder
		sb.WriteString("External MCP Server Dependencies:\n\n")
		for _, m := range manifests {
			status := "not installed"
			targetPath := filepath.Join(repoRoot, m.ExternalRepo.TargetDir)
			if _, err := os.Stat(targetPath); err == nil {
				status = "installed"
			}
			sb.WriteString(fmt.Sprintf("  • %s (%s)\n", m.DisplayName, m.PackageID))
			sb.WriteString(fmt.Sprintf("    Repo: %s\n", m.ExternalRepo.URL))
			sb.WriteString(fmt.Sprintf("    Target: %s\n", m.ExternalRepo.TargetDir))
			sb.WriteString(fmt.Sprintf("    Status: %s\n", status))
			sb.WriteString(fmt.Sprintf("    Auto-install: %v\n\n", m.ExternalRepo.AutoInstall))
		}
		return &tools.Result{
			Success: true,
			Message: sb.String(),
		}, nil
	}

	// Install external repos
	var results []string
	for _, m := range manifests {
		if !m.ExternalRepo.AutoInstall && server == "" {
			continue // Skip non-auto-install unless specifically requested
		}

		result, err := installExternalRepo(repoRoot, m, force, skipPostClone)
		if err != nil {
			results = append(results, fmt.Sprintf("❌ %s: %v", m.DisplayName, err))
		} else {
			results = append(results, fmt.Sprintf("✓ %s: %s", m.DisplayName, result))
		}
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("External dependencies installation complete:\n\n%s", strings.Join(results, "\n")),
	}, nil
}

func findRepoRoot() (string, error) {
	// Start from current directory and look for imports/packages
	dir, err := os.Getwd()
	if err != nil {
		return "", err
	}

	for {
		if _, err := os.Stat(filepath.Join(dir, "imports", "packages")); err == nil {
			return dir, nil
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			return "", fmt.Errorf("could not find repo root (no imports/packages found)")
		}
		dir = parent
	}
}

// ListAutoInstallExternalRepos returns the display names of every MCP
// server package whose manifest declares an `external_repo` block with
// `auto_install: true`. Used by the reset CLI menu to render a
// data-driven description of what the "Install External Deps" toggle
// will actually install — rather than hardcoding tenant-specific names
// in the menu text.
//
// Returns an empty slice (not an error) if the package tree can't be
// located, so the caller can fall back to a generic description string
// without dropping the menu entry.
func ListAutoInstallExternalRepos() []string {
	repoRoot, err := findRepoRoot()
	if err != nil {
		return nil
	}
	manifests, err := scanExternalRepos(repoRoot)
	if err != nil {
		return nil
	}
	names := make([]string, 0, len(manifests))
	for _, m := range manifests {
		if m.ExternalRepo != nil && m.ExternalRepo.AutoInstall {
			names = append(names, m.PackageID)
		}
	}
	return names
}

func scanExternalRepos(repoRoot string) ([]MCPManifest, error) {
	mcpServersDir := filepath.Join(repoRoot, "imports", "packages", "mcp_servers")

	entries, err := os.ReadDir(mcpServersDir)
	if err != nil {
		return nil, err
	}

	var manifests []MCPManifest
	for _, entry := range entries {
		if !entry.IsDir() {
			continue
		}

		manifestPath := filepath.Join(mcpServersDir, entry.Name(), "manifest.json")
		data, err := os.ReadFile(manifestPath)
		if err != nil {
			continue // No manifest, skip
		}

		var manifest MCPManifest
		if err := json.Unmarshal(data, &manifest); err != nil {
			continue // Invalid manifest, skip
		}

		if manifest.ExternalRepo != nil && manifest.ExternalRepo.URL != "" {
			manifests = append(manifests, manifest)
		}
	}

	return manifests, nil
}

func installExternalRepo(repoRoot string, manifest MCPManifest, force, skipPostClone bool) (string, error) {
	repo := manifest.ExternalRepo
	targetPath := filepath.Join(repoRoot, repo.TargetDir)

	// Check if already exists
	if _, err := os.Stat(targetPath); err == nil {
		if !force {
			return "already installed (use force=true to reinstall)", nil
		}
		// Remove existing for force reinstall
		if err := os.RemoveAll(targetPath); err != nil {
			return "", fmt.Errorf("failed to remove existing: %v", err)
		}
	}

	// Ensure parent directory exists
	parentDir := filepath.Dir(targetPath)
	if err := os.MkdirAll(parentDir, 0755); err != nil {
		return "", fmt.Errorf("failed to create parent dir: %v", err)
	}

	// Clone the repo
	branch := repo.Branch
	if branch == "" {
		branch = "main"
	}

	cmd := executil.Command("git", "clone", "--branch", branch, "--depth", "1", repo.URL, targetPath)
	cmd.Dir = repoRoot
	output, err := cmd.CombinedOutput()
	if err != nil {
		return "", fmt.Errorf("git clone failed: %v\n%s", err, string(output))
	}

	// Run post-clone commands
	if !skipPostClone && len(repo.PostCloneCommands) > 0 {
		for _, cmdStr := range repo.PostCloneCommands {
			parts := strings.Fields(cmdStr)
			if len(parts) == 0 {
				continue
			}

			cmd := executil.Command(parts[0], parts[1:]...)
			cmd.Dir = targetPath
			output, err := cmd.CombinedOutput()
			if err != nil {
				return "", fmt.Errorf("post-clone command '%s' failed: %v\n%s", cmdStr, err, string(output))
			}
		}
	}

	return "installed successfully", nil
}
