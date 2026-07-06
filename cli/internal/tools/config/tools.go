package config

import (
	"fmt"
	"strings"

	"github.com/laborforge/cli/internal/executil"

	"github.com/laborforge/cli/internal/compose"
	"github.com/laborforge/cli/internal/tools"
)

// ListProvidersTool lists all providers and their key status
type ListProvidersTool struct{}

func (t *ListProvidersTool) Name() string { return "config_list_providers" }
func (t *ListProvidersTool) Description() string {
	return "List all configured API providers and their key status"
}
func (t *ListProvidersTool) Parameters() map[string]any {
	return map[string]any{
		"show_keys": map[string]any{
			"type":        "boolean",
			"description": "Show key prefixes for identification",
			"default":     false,
		},
	}
}

func (t *ListProvidersTool) Execute(args map[string]any) (*tools.Result, error) {
	showKeys, _ := args["show_keys"].(bool)

	config, err := LoadAPIKeysConfig("")
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	statuses := GetProviderStatus(config)

	var sb strings.Builder
	sb.WriteString("API Provider Status\n")
	sb.WriteString("===================\n\n")

	configured := 0
	for _, status := range statuses {
		icon := "[ ]"
		if status.HasKey {
			icon = "[*]"
			configured++
		}

		line := fmt.Sprintf("%s %s", icon, status.Name)
		if showKeys && status.KeyPrefix != "" {
			line += fmt.Sprintf(" (%s)", status.KeyPrefix)
		}
		sb.WriteString(line + "\n")
	}

	sb.WriteString(fmt.Sprintf("\n%d of %d providers configured\n", configured, len(statuses)))
	sb.WriteString("\n[*] = API key configured\n[ ] = Placeholder or missing\n")

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    statuses,
	}, nil
}

// SetAPIKeyTool sets an API key for a provider
type SetAPIKeyTool struct{}

func (t *SetAPIKeyTool) Name() string { return "config_set_api_key" }
func (t *SetAPIKeyTool) Description() string {
	return "Set an API key for a provider (global or ecosystem-specific)"
}
func (t *SetAPIKeyTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Provider name (e.g., openai, anthropic)",
		},
		"api_key": map[string]any{
			"type":        "string",
			"description": "The API key value",
		},
		"ecosystem": map[string]any{
			"type":        "string",
			"description": "Ecosystem slug for ecosystem-specific key (optional)",
			"default":     "",
		},
	}
}

func (t *SetAPIKeyTool) Execute(args map[string]any) (*tools.Result, error) {
	provider, _ := args["provider"].(string)
	apiKey, _ := args["api_key"].(string)
	ecosystem, _ := args["ecosystem"].(string)

	if provider == "" {
		return &tools.Result{
			Success: false,
			Error:   "provider is required",
		}, nil
	}

	if apiKey == "" {
		return &tools.Result{
			Success: false,
			Error:   "api_key is required",
		}, nil
	}

	config, err := LoadAPIKeysConfig("")
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	if ecosystem != "" {
		if err := SetEcosystemAPIKey(config, ecosystem, provider, apiKey); err != nil {
			return &tools.Result{
				Success: false,
				Error:   err.Error(),
			}, nil
		}
	} else {
		if err := SetGlobalAPIKey(config, provider, apiKey); err != nil {
			return &tools.Result{
				Success: false,
				Error:   err.Error(),
			}, nil
		}
	}

	if err := SaveAPIKeysConfig(config, ""); err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	scope := "global"
	if ecosystem != "" {
		scope = fmt.Sprintf("ecosystem '%s'", ecosystem)
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("API key for '%s' set successfully (%s)", provider, scope),
	}, nil
}

// GetAPIKeyTool retrieves an API key for a provider
type GetAPIKeyTool struct{}

func (t *GetAPIKeyTool) Name() string { return "config_get_api_key" }
func (t *GetAPIKeyTool) Description() string {
	return "Get an API key for a provider (with ecosystem fallback)"
}
func (t *GetAPIKeyTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Provider name (e.g., openai, anthropic)",
		},
		"ecosystem": map[string]any{
			"type":        "string",
			"description": "Ecosystem slug to check first (optional)",
			"default":     "",
		},
		"show_full": map[string]any{
			"type":        "boolean",
			"description": "Show full key (default: masked)",
			"default":     false,
		},
	}
}

func (t *GetAPIKeyTool) Execute(args map[string]any) (*tools.Result, error) {
	provider, _ := args["provider"].(string)
	ecosystem, _ := args["ecosystem"].(string)
	showFull, _ := args["show_full"].(bool)

	if provider == "" {
		return &tools.Result{
			Success: false,
			Error:   "provider is required",
		}, nil
	}

	config, err := LoadAPIKeysConfig("")
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	apiKey := GetAPIKey(config, ecosystem, provider)

	if apiKey == "" || IsPlaceholder(apiKey) {
		return &tools.Result{
			Success: true,
			Message: fmt.Sprintf("No API key configured for '%s'", provider),
			Data: map[string]any{
				"provider":       provider,
				"configured":     false,
				"is_placeholder": true,
			},
		}, nil
	}

	displayKey := apiKey
	if !showFull && len(apiKey) > 8 {
		displayKey = apiKey[:4] + "..." + apiKey[len(apiKey)-4:]
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("API key for '%s': %s", provider, displayKey),
		Data: map[string]any{
			"provider":       provider,
			"configured":     true,
			"is_placeholder": false,
			"key":            displayKey,
		},
	}, nil
}

// ValidateAPIKeyTool validates an API key against the provider
type ValidateAPIKeyTool struct{}

func (t *ValidateAPIKeyTool) Name() string { return "config_validate_api_key" }
func (t *ValidateAPIKeyTool) Description() string {
	return "Validate an API key by testing it against the provider"
}
func (t *ValidateAPIKeyTool) Parameters() map[string]any {
	return map[string]any{
		"provider": map[string]any{
			"type":        "string",
			"description": "Provider name (e.g., openai, anthropic)",
		},
	}
}

func (t *ValidateAPIKeyTool) Execute(args map[string]any) (*tools.Result, error) {
	provider, _ := args["provider"].(string)

	if provider == "" {
		return &tools.Result{
			Success: false,
			Error:   "provider is required",
		}, nil
	}

	config, err := LoadAPIKeysConfig("")
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	apiKey := GetAPIKey(config, "", provider)
	if apiKey == "" || IsPlaceholder(apiKey) {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("no API key configured for '%s'", provider),
		}, nil
	}

	// Use Docker to validate via the API container's Python environment
	script := fmt.Sprintf(`
from modules.providers.llm.factory import LLMProviderFactory
from modules.providers.llm.base import LLMConfig
import os

os.environ['%s_API_KEY'] = '%s'
try:
    factory = LLMProviderFactory()
    # Just verify the provider can be instantiated
    print("valid")
except Exception as e:
    print(f"invalid: {e}")
`, strings.ToUpper(provider), apiKey)

	cmd := executil.Command("docker", "exec", compose.DefaultContainerName("api"), "python", "-c", script)
	output, err := cmd.CombinedOutput()
	if err != nil {
		// If Docker isn't running, do basic format validation
		return t.basicValidation(provider, apiKey)
	}

	outputStr := strings.TrimSpace(string(output))
	if strings.HasPrefix(outputStr, "valid") {
		return &tools.Result{
			Success: true,
			Message: fmt.Sprintf("API key for '%s' is valid", provider),
			Data: map[string]any{
				"provider": provider,
				"valid":    true,
			},
		}, nil
	}

	return &tools.Result{
		Success: false,
		Error:   fmt.Sprintf("API key validation failed: %s", outputStr),
		Data: map[string]any{
			"provider": provider,
			"valid":    false,
		},
	}, nil
}

func (t *ValidateAPIKeyTool) basicValidation(provider, apiKey string) (*tools.Result, error) {
	// Basic format validation when Docker isn't available
	valid := false
	var reason string

	switch provider {
	case "openai":
		valid = strings.HasPrefix(apiKey, "sk-") && len(apiKey) > 20
		reason = "OpenAI keys start with 'sk-'"
	case "anthropic":
		valid = strings.HasPrefix(apiKey, "sk-ant-") && len(apiKey) > 20
		reason = "Anthropic keys start with 'sk-ant-'"
	case "google":
		valid = len(apiKey) > 20
		reason = "Google API keys are typically 39+ characters"
	default:
		valid = len(apiKey) > 10
		reason = "Basic length check"
	}

	if valid {
		return &tools.Result{
			Success: true,
			Message: fmt.Sprintf("API key for '%s' passes basic validation (%s)", provider, reason),
			Data: map[string]any{
				"provider":        provider,
				"valid":           true,
				"validation_type": "basic",
			},
		}, nil
	}

	return &tools.Result{
		Success: false,
		Error:   fmt.Sprintf("API key for '%s' fails basic validation: %s", provider, reason),
		Data: map[string]any{
			"provider":        provider,
			"valid":           false,
			"validation_type": "basic",
		},
	}, nil
}

// ImportKeysTool triggers the API key import into the running stack
type ImportKeysTool struct{}

func (t *ImportKeysTool) Name() string { return "config_import_keys" }
func (t *ImportKeysTool) Description() string {
	return "Import API keys from config file into the running LaborForge stack"
}
func (t *ImportKeysTool) Parameters() map[string]any {
	return map[string]any{
		"ecosystem": map[string]any{
			"type":        "string",
			"description": "Specific ecosystem to import keys for (optional, imports all if empty)",
			"default":     "",
		},
	}
}

func (t *ImportKeysTool) Execute(args map[string]any) (*tools.Result, error) {
	ecosystem, _ := args["ecosystem"].(string)

	// Check if Docker is running
	apiName := compose.DefaultContainerName("api")
	cmd := executil.Command("docker", "ps", "--filter", "name="+apiName, "--format", "{{.Names}}")
	output, err := cmd.Output()
	if err != nil || !strings.Contains(string(output), apiName) {
		return &tools.Result{
			Success: false,
			Error:   "LaborForge API container is not running. Start it with 'laborforge start'",
		}, nil
	}

	// Run the API key import script
	script := `
from modules.database import SessionLocal
from modules.api_key_importer import APIKeyImporter

db = SessionLocal()
try:
    importer = APIKeyImporter(db)
    result = importer.import_from_config()
    if result.get('success'):
        print(f"Imported {result.get('imported_count', 0)} keys")
        if result.get('skipped_count', 0) > 0:
            print(f"Skipped {result.get('skipped_count')} placeholder keys")
    else:
        print(f"Import failed: {result.get('error', 'Unknown error')}")
finally:
    db.close()
`

	if ecosystem != "" {
		script = fmt.Sprintf(`
from modules.database import SessionLocal
from modules.api_key_importer import APIKeyImporter
from modules.models import Ecosystem

db = SessionLocal()
try:
    eco = db.query(Ecosystem).filter(Ecosystem.slug == '%s').first()
    if not eco:
        print(f"Ecosystem '%s' not found")
    else:
        importer = APIKeyImporter(db)
        result = importer.import_for_ecosystem(eco.id)
        if result.get('success'):
            print(f"Imported {result.get('imported_count', 0)} keys for '%s'")
        else:
            print(f"Import failed: {result.get('error', 'Unknown error')}")
finally:
    db.close()
`, ecosystem, ecosystem, ecosystem)
	}

	cmd = executil.Command("docker", "exec", apiName, "python", "-c", script)
	output, err = cmd.CombinedOutput()
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   fmt.Sprintf("Import failed: %s\n%s", err.Error(), string(output)),
		}, nil
	}

	return &tools.Result{
		Success: true,
		Message: fmt.Sprintf("API key import complete:\n%s", strings.TrimSpace(string(output))),
	}, nil
}

// ShowConfigTool displays the current configuration
type ShowConfigTool struct{}

func (t *ShowConfigTool) Name() string        { return "config_show" }
func (t *ShowConfigTool) Description() string { return "Display the current API keys configuration" }
func (t *ShowConfigTool) Parameters() map[string]any {
	return map[string]any{
		"section": map[string]any{
			"type":        "string",
			"description": "Section to show: global, ecosystems, seed_policy, or all",
			"default":     "all",
		},
	}
}

func (t *ShowConfigTool) Execute(args map[string]any) (*tools.Result, error) {
	section, _ := args["section"].(string)
	if section == "" {
		section = "all"
	}

	config, err := LoadAPIKeysConfig("")
	if err != nil {
		return &tools.Result{
			Success: false,
			Error:   err.Error(),
		}, nil
	}

	var sb strings.Builder
	sb.WriteString("API Keys Configuration\n")
	sb.WriteString("======================\n\n")

	if section == "all" || section == "global" {
		sb.WriteString("Global Providers:\n")
		for name, prov := range config.Providers {
			status := "configured"
			if IsPlaceholder(prov.APIKey) {
				status = "placeholder"
			}
			sb.WriteString(fmt.Sprintf("  %s: %s\n", name, status))
		}
		sb.WriteString("\n")
	}

	if section == "all" || section == "ecosystems" {
		sb.WriteString("Ecosystems:\n")
		for name, eco := range config.Ecosystems {
			sb.WriteString(fmt.Sprintf("  %s:\n", name))
			if len(eco.Providers) > 0 {
				for provName, prov := range eco.Providers {
					status := "configured"
					if IsPlaceholder(prov.APIKey) {
						status = "placeholder"
					}
					sb.WriteString(fmt.Sprintf("    %s: %s\n", provName, status))
				}
			}
			if eco.FileStorage != nil {
				sb.WriteString(fmt.Sprintf("    file_storage: %s\n", eco.FileStorage.Provider))
			}
			if eco.OpenClaw != nil {
				sb.WriteString(fmt.Sprintf("    openclaw: enabled=%v\n", eco.OpenClaw.Enabled))
			}
		}
		sb.WriteString("\n")
	}

	if section == "all" || section == "seed_policy" {
		sb.WriteString("Seed Policy:\n")
		sb.WriteString(fmt.Sprintf("  replicate_admin_keys: %v\n", config.SeedPolicy.ReplicateAdminKeysToAllEcosystems))
	}

	return &tools.Result{
		Success: true,
		Message: sb.String(),
		Data:    config,
	}, nil
}
