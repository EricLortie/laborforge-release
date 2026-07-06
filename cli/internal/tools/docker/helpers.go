// Package docker provides Docker-related tools for the LaborForge CLI.
package docker

import (
	"fmt"
	"os"
	"os/exec"
	"path/filepath"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/dockerenv"
)

// dockerComposeV2Exists checks if docker compose v2 is available
func dockerComposeV2Exists() bool {
	cmd := executil.Command("docker", "compose", "version")
	return cmd.Run() == nil
}

// ensureDockerEnvSecrets provisions docker/.env's trust-domain secrets before a
// compose bring-up, so the `lf install` / `lf start` paths also work on a fresh
// clone (the `lf reset` path guards this itself, at its own chokepoint). The dev
// compose requires INTERNAL_SERVICE_JWT_SECRET with no fallback; without this a
// fresh clone fails compose interpolation before anything starts. Best-effort and
// idempotent: on failure the subsequent compose command surfaces the real error.
func ensureDockerEnvSecrets() {
	composeFile := findComposeFile()
	if composeFile == "" {
		return
	}
	// composeFile is <root>/docker/docker-compose*.yml (or <root>/docker-compose*.yml).
	root := filepath.Dir(composeFile)
	if filepath.Base(root) == "docker" {
		root = filepath.Dir(root)
	}
	if generated, err := dockerenv.EnsureSecrets(root); err != nil {
		fmt.Fprintf(os.Stderr, "[docker] WARN: could not provision docker/.env secrets: %v\n", err)
	} else if len(generated) > 0 {
		fmt.Printf("Generated local dev secrets in docker/.env (%s) — gitignored, dev-only.\n", strings.Join(generated, ", "))
	}
}

// findComposeFile looks for docker-compose file in common locations
// Searches up parent directories to handle running from subdirectories like cli/
func findComposeFile() string {
	candidates := []string{
		"docker/docker-compose.dev.yml",
		"docker/docker-compose.yml",
		"docker-compose.dev.yml",
		"docker-compose.yml",
	}

	// Get current working directory
	cwd, err := os.Getwd()
	if err != nil {
		return ""
	}

	// Search current directory and up to 5 parent directories
	dir := cwd
	for i := 0; i < 6; i++ {
		for _, candidate := range candidates {
			testPath := filepath.Join(dir, candidate)
			if _, err := os.Stat(testPath); err == nil {
				absPath, _ := filepath.Abs(testPath)
				return absPath
			}
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break // Reached root
		}
		dir = parent
	}

	return ""
}

// buildComposeArgs builds the base docker-compose command arguments
func buildComposeArgs(composeFile string) ([]string, bool) {
	args := []string{}
	useV2 := dockerComposeV2Exists()

	if useV2 {
		args = append(args, "compose")
	}

	if composeFile != "" {
		args = append(args, "-f", composeFile)
	}

	return args, useV2
}

// buildComposeArgsMulti builds docker-compose args with multiple compose files
func buildComposeArgsMulti(composeFiles []string) ([]string, bool) {
	args := []string{}
	useV2 := dockerComposeV2Exists()

	if useV2 {
		args = append(args, "compose")
	}

	for _, f := range composeFiles {
		if f != "" {
			args = append(args, "-f", f)
		}
	}

	return args, useV2
}

// runComposeCommand executes a docker-compose command
func runComposeCommand(args []string, useV2 bool) error {
	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", args...)
	} else {
		cmd = executil.Command("docker-compose", args[0:]...)
	}

	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr
	return cmd.Run()
}

// runComposeCommandWithOutput executes a docker-compose command and returns output
func runComposeCommandWithOutput(args []string, useV2 bool) ([]byte, error) {
	var cmd *exec.Cmd
	if useV2 {
		cmd = executil.Command("docker", args...)
	} else {
		cmd = executil.Command("docker-compose", args[0:]...)
	}
	return cmd.Output()
}
