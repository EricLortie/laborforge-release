// Package system provides system detection and prerequisite tools for the LaborForge CLI.
package system

import (
	"os/exec"

	"github.com/laborforge/cli/internal/executil"
)

// commandExists checks if a command is available in PATH
func commandExists(cmd string) bool {
	_, err := exec.LookPath(cmd)
	return err == nil
}

// dockerComposeV2Exists checks if docker compose v2 is available
func dockerComposeV2Exists() bool {
	cmd := executil.Command("docker", "compose", "version")
	return cmd.Run() == nil
}
