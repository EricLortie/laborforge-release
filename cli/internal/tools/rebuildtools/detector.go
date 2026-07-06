package rebuildtools

import (
	"encoding/json"
	"os"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"
)

const deploymentStateFile = ".laborforge_deploy_state.json"

// GetCurrentCommit returns the current git commit hash
func GetCurrentCommit(projectRoot string) (string, error) {
	cmd := executil.Command("git", "rev-parse", "HEAD")
	cmd.Dir = projectRoot
	output, err := cmd.Output()
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(output)), nil
}

// GetCurrentCommitShort returns the short commit hash
func GetCurrentCommitShort(projectRoot string) (string, error) {
	cmd := executil.Command("git", "rev-parse", "--short", "HEAD")
	cmd.Dir = projectRoot
	output, err := cmd.Output()
	if err != nil {
		return "", err
	}
	return strings.TrimSpace(string(output)), nil
}

// GetChangedFiles returns files changed between two commits
func GetChangedFiles(projectRoot, fromCommit, toCommit string) ([]string, error) {
	if toCommit == "" {
		toCommit = "HEAD"
	}
	cmd := executil.Command("git", "diff", "--name-only", fromCommit, toCommit)
	cmd.Dir = projectRoot
	output, err := cmd.Output()
	if err != nil {
		return nil, err
	}

	lines := strings.Split(strings.TrimSpace(string(output)), "\n")
	var files []string
	for _, line := range lines {
		line = strings.TrimSpace(line)
		if line != "" {
			files = append(files, line)
		}
	}
	return files, nil
}

// GetUncommittedChanges returns uncommitted file changes (staged and unstaged)
func GetUncommittedChanges(projectRoot string) ([]string, error) {
	// Get both staged and unstaged changes
	cmd := executil.Command("git", "status", "--porcelain")
	cmd.Dir = projectRoot
	output, err := cmd.Output()
	if err != nil {
		return nil, err
	}

	lines := strings.Split(strings.TrimSpace(string(output)), "\n")
	var files []string
	for _, line := range lines {
		line = strings.TrimSpace(line)
		if line == "" {
			continue
		}
		// Parse porcelain format: XY filename or XY -> newname for renames
		if len(line) > 3 {
			filename := strings.TrimSpace(line[3:])
			// Handle renames (old -> new)
			if idx := strings.Index(filename, " -> "); idx != -1 {
				filename = filename[idx+4:]
			}
			files = append(files, filename)
		}
	}
	return files, nil
}

// LoadDeploymentState loads the deployment state from disk
func LoadDeploymentState(projectRoot string) (*DeploymentState, error) {
	stateFile := filepath.Join(projectRoot, deploymentStateFile)
	data, err := os.ReadFile(stateFile)
	if err != nil {
		if os.IsNotExist(err) {
			return &DeploymentState{
				ServiceVersions: make(map[string]string),
			}, nil
		}
		return nil, err
	}

	var state DeploymentState
	if err := json.Unmarshal(data, &state); err != nil {
		return nil, err
	}
	if state.ServiceVersions == nil {
		state.ServiceVersions = make(map[string]string)
	}
	return &state, nil
}

// SaveDeploymentState saves the deployment state to disk
func SaveDeploymentState(projectRoot string, state *DeploymentState) error {
	stateFile := filepath.Join(projectRoot, deploymentStateFile)
	data, err := json.MarshalIndent(state, "", "  ")
	if err != nil {
		return err
	}
	return os.WriteFile(stateFile, data, 0644)
}
