package lifecycle

import (
	"os"
	"path/filepath"
	"testing"
)

func TestGetContainerPrefix(t *testing.T) {
	tests := []struct {
		name        string
		composeFile string
		fileContent string
		wantPrefix  string
	}{
		{
			name:        "empty compose file path returns dev prefix",
			composeFile: "",
			wantPrefix:  ContainerPrefix,
		},
		{
			name:        "dev compose file returns dev prefix",
			composeFile: "docker/docker-compose.dev.yml",
			fileContent: "name: laborforge-dev\nservices:\n  api:\n",
			wantPrefix:  "laborforge-dev-",
		},
		{
			name:        "prod compose file returns prod prefix",
			composeFile: "docker/docker-compose.yml",
			fileContent: "name: laborforge\nservices:\n  api:\n",
			wantPrefix:  "laborforge-",
		},
		{
			name:        "custom project name returns custom prefix",
			composeFile: "docker/docker-compose.yml",
			fileContent: "name: myproject\nservices:\n  api:\n",
			wantPrefix:  "myproject-",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			var testFile string
			if tt.composeFile != "" && tt.fileContent != "" {
				// Create temp file with content
				tmpDir := t.TempDir()
				testFile = filepath.Join(tmpDir, filepath.Base(tt.composeFile))
				if err := os.WriteFile(testFile, []byte(tt.fileContent), 0644); err != nil {
					t.Fatalf("failed to create test file: %v", err)
				}
			} else {
				testFile = tt.composeFile
			}

			got := GetContainerPrefix(testFile)
			if got != tt.wantPrefix {
				t.Errorf("GetContainerPrefix(%q) = %q, want %q", tt.composeFile, got, tt.wantPrefix)
			}
		})
	}
}

func TestGetContainerName(t *testing.T) {
	tests := []struct {
		name        string
		composeFile string
		serviceName string
		want        string
	}{
		{
			name:        "empty compose file uses dev prefix",
			composeFile: "",
			serviceName: "api",
			want:        "laborforge-dev-api-1",
		},
		{
			name:        "mcp service name",
			composeFile: "",
			serviceName: "mcp-admin",
			want:        "laborforge-dev-mcp-admin-1",
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			got := GetContainerName(tt.composeFile, tt.serviceName)
			if got != tt.want {
				t.Errorf("GetContainerName(%q, %q) = %q, want %q", tt.composeFile, tt.serviceName, got, tt.want)
			}
		})
	}
}

func TestExtractMCPServiceName(t *testing.T) {
	tests := []struct {
		containerName string
		want          string
	}{
		{"laborforge-dev-mcp-admin-1", "mcp-admin"},
		{"laborforge-dev-mcp-content-1", "mcp-content"},
		{"laborforge-dev-mcp-memory-1", "mcp-memory"},
		{"laborforge-mcp-admin-1", "mcp-admin"}, // prod prefix
		{"laborforge-dev-api-1", ""},            // not an MCP service
		{"laborforge-dev-worker-1", ""},         // not an MCP service
		{"random-container", ""},                // unknown format
	}

	for _, tt := range tests {
		t.Run(tt.containerName, func(t *testing.T) {
			got := extractMCPServiceName(tt.containerName)
			if got != tt.want {
				t.Errorf("extractMCPServiceName(%q) = %q, want %q", tt.containerName, got, tt.want)
			}
		})
	}
}

// TestWaitForDockerHealthy_NoContainer tests behavior when container doesn't exist
// This is a unit test that doesn't require Docker
func TestWaitForDockerHealthy_Timeout(t *testing.T) {
	// Test with a non-existent container - should timeout quickly
	// Using 1 second timeout to keep test fast
	result := waitForDockerHealthy("nonexistent-container-12345", 1)
	if result {
		t.Error("waitForDockerHealthy should return false for non-existent container")
	}
}

// Integration tests (require Docker) - skip if Docker not available
func TestWaitForDockerHealthy_Integration(t *testing.T) {
	if testing.Short() {
		t.Skip("skipping integration test in short mode")
	}

	// Check if Docker is available
	if !dockerComposeV2Exists() {
		t.Skip("Docker not available, skipping integration test")
	}

	// Test with a container that should exist if the stack is running
	// This test is informational - it passes regardless of stack state
	result := waitForDockerHealthy("laborforge-dev-postgres-1", 5)
	t.Logf("waitForDockerHealthy(postgres, 5s) = %v (depends on stack state)", result)
}
