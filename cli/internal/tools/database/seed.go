package database

import (
	"os"
	"path/filepath"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// SeedTool seeds the database
type SeedTool struct{}

func (t *SeedTool) Name() string { return "db_seed" }

func (t *SeedTool) Description() string {
	return "Seed the LaborForge database with initial data from YAML imports"
}

func (t *SeedTool) Parameters() map[string]any {
	return map[string]any{
		"type": "object",
		"properties": map[string]any{
			"bundle": map[string]any{
				"type":        "string",
				"description": "Bundle to seed (minimal, standard, full)",
				"enum":        []string{"minimal", "standard", "full"},
				"default":     "standard",
			},
			"skip_branding": map[string]any{
				"type":        "boolean",
				"description": "Skip ecosystem branding image generation",
				"default":     false,
			},
			"environment": map[string]any{
				"type":        "string",
				"description": "Environment overlay to apply (local, production). Affects which ecosystems are seeded and their is_platform settings.",
				"enum":        []string{"local", "production"},
				"default":     "local",
			},
			"only": map[string]any{
				"type":        "string",
				"description": "Surgical 'update and maintain' seed: reconcile ONLY these comma-separated scopes against YAML on an already-seeded DB, skipping the full pipeline + launch tail. Examples: jobs | agents | jobs,skills | mcp | prompts | providers. Empty = full seed.",
			},
		},
	}
}

func (t *SeedTool) Metadata() tools.ToolMetadata {
	return tools.ToolMetadata{
		Category:       tools.CategoryDatabase,
		RequiresDocker: true,
		RequiresAPI:    true,
	}
}

func (t *SeedTool) Execute(args map[string]any) (*tools.Result, error) {
	bundle, _ := args["bundle"].(string)
	if bundle == "" {
		bundle = "standard"
	}
	skipBranding, _ := args["skip_branding"].(bool)
	environment, _ := args["environment"].(string)
	if environment == "" {
		environment = "local"
	}
	only, _ := args["only"].(string)

	// Validate api_keys.yaml exists before seeding
	if !apiKeysFileExists() {
		return &tools.Result{
			Success: false,
			Error:   "config/api_keys.yaml not found. Copy config/api_keys_template.yaml to config/api_keys.yaml and configure your API keys first.",
		}, nil
	}

	// Build environment variables
	envVars := []string{}
	if skipBranding {
		envVars = append(envVars, "-e", "ENABLE_ECOSYSTEM_BRANDING_SEEDING=false")
	}

	// Pass environment overlay to Python seeder
	envVars = append(envVars, "-e", "SEEDING_ENVIRONMENT="+environment)

	// Scoped ("update and maintain") seed: reconcile only the named scopes
	// (validated Python-side; an unknown scope fails closed). Empty = full seed.
	if only != "" {
		envVars = append(envVars, "-e", "SEED_ONLY="+only)
	}

	// Map bundle to seeding strategy environment variable
	// The Python seeder uses SEEDING_STRATEGY env var
	switch bundle {
	case "minimal":
		envVars = append(envVars, "-e", "SEEDING_STRATEGY=minimal")
		envVars = append(envVars, "-e", "SEED_PROFILE=oss_minimal")
	case "full":
		envVars = append(envVars, "-e", "SEEDING_STRATEGY=full")
		if environment == "production" {
			envVars = append(envVars, "-e", "SEED_PROFILE=prod_launch")
		} else {
			envVars = append(envVars, "-e", "SEED_PROFILE=local_launch_dev")
		}
	default: // standard
		envVars = append(envVars, "-e", "SEEDING_STRATEGY=development")
		envVars = append(envVars, "-e", "SEED_PROFILE=local_launch_dev")
	}

	// Run seed script in the api container (use explicit entrypoint)
	dockerArgs := []string{"exec"}
	dockerArgs = append(dockerArgs, envVars...)
	dockerArgs = append(dockerArgs, compose.DefaultContainerName("api"),
		"python", "scripts/seed/run_seed.py")

	cmd := executil.Command("docker", dockerArgs...)
	cmd.Stdout = os.Stdout
	cmd.Stderr = os.Stderr

	if err := cmd.Run(); err != nil {
		return &tools.Result{
			Success: false,
			Error:   "Failed to seed database: " + err.Error(),
		}, nil
	}

	// Run post-seed health check
	healthOK := runPostSeedHealthCheck()

	msg := "Database seeded successfully with " + bundle + " bundle (" + environment + " environment)"
	if only != "" {
		msg = "Scoped seed complete (only=" + only + ", " + environment + " environment)"
	}

	return &tools.Result{
		Success: true,
		Message: msg,
		Data: map[string]any{
			"bundle":        bundle,
			"environment":   environment,
			"only":          only,
			"skip_branding": skipBranding,
			"health_check":  healthOK,
		},
	}, nil
}

// apiKeysFileExists checks if config/api_keys.yaml exists
// Searches up parent directories to handle running from subdirectories
func apiKeysFileExists() bool {
	cwd, err := os.Getwd()
	if err != nil {
		return false
	}

	// Search current directory and up to 5 parent directories
	dir := cwd
	for i := 0; i < 6; i++ {
		testPath := filepath.Join(dir, "config", "api_keys.yaml")
		if info, err := os.Stat(testPath); err == nil && info.Size() > 100 {
			return true
		}
		parent := filepath.Dir(dir)
		if parent == dir {
			break // Reached root
		}
		dir = parent
	}
	return false
}

// runPostSeedHealthCheck verifies the API is healthy after seeding
func runPostSeedHealthCheck() bool {
	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"),
		"python", "-c", "import requests; r = requests.get('http://localhost:8000/health'); exit(0 if r.ok else 1)")
	return cmd.Run() == nil
}
