package packages

import (
	"encoding/json"
	"testing"

	"github.com/laborforge/cli/internal/tools"
)

// TestSigningStatusToolInterface ensures SigningStatusTool implements Tool interface
func TestSigningStatusToolInterface(t *testing.T) {
	var _ tools.Tool = (*SigningStatusTool)(nil)
}

// TestGenerateKeysToolInterface ensures GenerateKeysTool implements Tool interface
func TestGenerateKeysToolInterface(t *testing.T) {
	var _ tools.Tool = (*GenerateKeysTool)(nil)
}

// TestSignAllToolInterface ensures SignAllTool implements Tool interface
func TestSignAllToolInterface(t *testing.T) {
	var _ tools.Tool = (*SignAllTool)(nil)
}

// TestSignManifestToolInterface ensures SignManifestTool implements Tool interface
func TestSignManifestToolInterface(t *testing.T) {
	var _ tools.Tool = (*SignManifestTool)(nil)
}

// TestVerifyManifestToolInterface ensures VerifyManifestTool implements Tool interface
func TestVerifyManifestToolInterface(t *testing.T) {
	var _ tools.Tool = (*VerifyManifestTool)(nil)
}

// TestAuditRecoverToolInterface ensures AuditRecoverTool implements Tool interface
func TestAuditRecoverToolInterface(t *testing.T) {
	var _ tools.Tool = (*AuditRecoverTool)(nil)
}

// TestSigningStatusToolName tests tool naming
func TestSigningStatusToolName(t *testing.T) {
	tool := &SigningStatusTool{}
	if tool.Name() != "package_signing_status" {
		t.Errorf("Expected name 'package_signing_status', got '%s'", tool.Name())
	}
}

// TestGenerateKeysToolName tests tool naming
func TestGenerateKeysToolName(t *testing.T) {
	tool := &GenerateKeysTool{}
	if tool.Name() != "package_generate_keys" {
		t.Errorf("Expected name 'package_generate_keys', got '%s'", tool.Name())
	}
}

// TestSignAllToolName tests tool naming
func TestSignAllToolName(t *testing.T) {
	tool := &SignAllTool{}
	if tool.Name() != "package_sign_all" {
		t.Errorf("Expected name 'package_sign_all', got '%s'", tool.Name())
	}
}

// TestSignManifestToolName tests tool naming
func TestSignManifestToolName(t *testing.T) {
	tool := &SignManifestTool{}
	if tool.Name() != "package_sign_manifest" {
		t.Errorf("Expected name 'package_sign_manifest', got '%s'", tool.Name())
	}
}

// TestVerifyManifestToolName tests tool naming
func TestVerifyManifestToolName(t *testing.T) {
	tool := &VerifyManifestTool{}
	if tool.Name() != "package_verify_manifest" {
		t.Errorf("Expected name 'package_verify_manifest', got '%s'", tool.Name())
	}
}

// TestAuditRecoverToolName tests tool naming
func TestAuditRecoverToolName(t *testing.T) {
	tool := &AuditRecoverTool{}
	if tool.Name() != "package_audit_recover" {
		t.Errorf("Expected name 'package_audit_recover', got '%s'", tool.Name())
	}
}

// TestToolDescriptions tests that all tools have descriptions
func TestToolDescriptions(t *testing.T) {
	toolsToTest := []tools.Tool{
		&SigningStatusTool{},
		&GenerateKeysTool{},
		&SignAllTool{},
		&SignManifestTool{},
		&VerifyManifestTool{},
		&AuditRecoverTool{},
	}

	for _, tool := range toolsToTest {
		desc := tool.Description()
		if desc == "" {
			t.Errorf("Tool %s has empty description", tool.Name())
		}
		if len(desc) < 20 {
			t.Errorf("Tool %s has very short description: %s", tool.Name(), desc)
		}
	}
}

// TestSigningStatusParameters tests parameter schema
func TestSigningStatusParameters(t *testing.T) {
	tool := &SigningStatusTool{}
	params := tool.Parameters()

	typeVal, ok := params["type"].(string)
	if !ok || typeVal != "object" {
		t.Error("Expected type to be 'object'")
	}
}

// TestGenerateKeysParameters tests parameter schema
func TestGenerateKeysParameters(t *testing.T) {
	tool := &GenerateKeysTool{}
	params := tool.Parameters()

	props, ok := params["properties"].(map[string]any)
	if !ok {
		t.Fatal("Expected properties map")
	}

	force, ok := props["force"].(map[string]any)
	if !ok {
		t.Error("Expected 'force' property")
	}

	forceType, ok := force["type"].(string)
	if !ok || forceType != "boolean" {
		t.Error("Expected force type to be 'boolean'")
	}
}

// TestSignAllParameters tests parameter schema
func TestSignAllParameters(t *testing.T) {
	tool := &SignAllTool{}
	params := tool.Parameters()

	props, ok := params["properties"].(map[string]any)
	if !ok {
		t.Fatal("Expected properties map")
	}

	// Check force parameter
	if _, ok := props["force"].(map[string]any); !ok {
		t.Error("Expected 'force' property")
	}

	// Check dry_run parameter
	if _, ok := props["dry_run"].(map[string]any); !ok {
		t.Error("Expected 'dry_run' property")
	}
}

// TestSignManifestParameters tests parameter schema
func TestSignManifestParameters(t *testing.T) {
	tool := &SignManifestTool{}
	params := tool.Parameters()

	props, ok := params["properties"].(map[string]any)
	if !ok {
		t.Fatal("Expected properties map")
	}

	manifestPath, ok := props["manifest_path"].(map[string]any)
	if !ok {
		t.Error("Expected 'manifest_path' property")
	}

	pathType, ok := manifestPath["type"].(string)
	if !ok || pathType != "string" {
		t.Error("Expected manifest_path type to be 'string'")
	}

	// Check required fields
	required, ok := params["required"].([]string)
	if !ok {
		t.Fatal("Expected required array")
	}

	found := false
	for _, r := range required {
		if r == "manifest_path" {
			found = true
			break
		}
	}
	if !found {
		t.Error("Expected 'manifest_path' in required array")
	}
}

// TestVerifyManifestParameters tests parameter schema
func TestVerifyManifestParameters(t *testing.T) {
	tool := &VerifyManifestTool{}
	params := tool.Parameters()

	required, ok := params["required"].([]string)
	if !ok {
		t.Fatal("Expected required array")
	}

	found := false
	for _, r := range required {
		if r == "manifest_path" {
			found = true
			break
		}
	}
	if !found {
		t.Error("Expected 'manifest_path' in required array")
	}
}

// TestAuditRecoverParameters tests parameter schema
func TestAuditRecoverParameters(t *testing.T) {
	tool := &AuditRecoverTool{}
	params := tool.Parameters()

	props, ok := params["properties"].(map[string]any)
	if !ok {
		t.Fatal("Expected properties map")
	}

	for _, key := range []string{"recover", "dry_run", "path_prefix"} {
		if _, ok := props[key].(map[string]any); !ok {
			t.Errorf("Expected %q property", key)
		}
	}
}

// TestToolMetadata tests metadata for all tools
func TestToolMetadata(t *testing.T) {
	tests := []struct {
		name          string
		tool          tools.ToolWithMetadata
		wantCategory  tools.Category
		wantDangerous bool
		wantDocker    bool
	}{
		{
			name:          "SigningStatus",
			tool:          &SigningStatusTool{},
			wantCategory:  tools.CategoryPackages,
			wantDangerous: false,
			wantDocker:    true,
		},
		{
			name:          "GenerateKeys",
			tool:          &GenerateKeysTool{},
			wantCategory:  tools.CategoryPackages,
			wantDangerous: true, // Can overwrite keys
			wantDocker:    true,
		},
		{
			name:          "SignAll",
			tool:          &SignAllTool{},
			wantCategory:  tools.CategoryPackages,
			wantDangerous: false,
			wantDocker:    true,
		},
		{
			name:          "SignManifest",
			tool:          &SignManifestTool{},
			wantCategory:  tools.CategoryPackages,
			wantDangerous: false,
			wantDocker:    true,
		},
		{
			name:          "VerifyManifest",
			tool:          &VerifyManifestTool{},
			wantCategory:  tools.CategoryPackages,
			wantDangerous: false,
			wantDocker:    true,
		},
		{
			name:          "AuditRecover",
			tool:          &AuditRecoverTool{},
			wantCategory:  tools.CategoryPackages,
			wantDangerous: true,
			wantDocker:    true,
		},
	}

	for _, tt := range tests {
		t.Run(tt.name, func(t *testing.T) {
			meta := tt.tool.Metadata()

			if meta.Category != tt.wantCategory {
				t.Errorf("Category = %v, want %v", meta.Category, tt.wantCategory)
			}

			if meta.Dangerous != tt.wantDangerous {
				t.Errorf("Dangerous = %v, want %v", meta.Dangerous, tt.wantDangerous)
			}

			if meta.RequiresDocker != tt.wantDocker {
				t.Errorf("RequiresDocker = %v, want %v", meta.RequiresDocker, tt.wantDocker)
			}
		})
	}
}

// TestSignManifestMissingPath tests error when path is missing
func TestSignManifestMissingPath(t *testing.T) {
	tool := &SignManifestTool{}
	result, err := tool.Execute(map[string]any{})

	if err != nil {
		t.Fatalf("Unexpected error: %v", err)
	}

	if result.Success {
		t.Error("Expected failure for missing manifest_path")
	}

	if result.Error != "manifest_path is required" {
		t.Errorf("Expected 'manifest_path is required' error, got: %s", result.Error)
	}
}

// TestVerifyManifestMissingPath tests error when path is missing
func TestVerifyManifestMissingPath(t *testing.T) {
	tool := &VerifyManifestTool{}
	result, err := tool.Execute(map[string]any{})

	if err != nil {
		t.Fatalf("Unexpected error: %v", err)
	}

	if result.Success {
		t.Error("Expected failure for missing manifest_path")
	}

	if result.Error != "manifest_path is required" {
		t.Errorf("Expected 'manifest_path is required' error, got: %s", result.Error)
	}
}

// TestParametersAreValidJSONSchema tests that parameters are valid JSON schema
func TestParametersAreValidJSONSchema(t *testing.T) {
	toolsToTest := []tools.Tool{
		&SigningStatusTool{},
		&GenerateKeysTool{},
		&SignAllTool{},
		&SignManifestTool{},
		&VerifyManifestTool{},
		&AuditRecoverTool{},
	}

	for _, tool := range toolsToTest {
		t.Run(tool.Name(), func(t *testing.T) {
			params := tool.Parameters()

			// Should be serializable to JSON
			_, err := json.Marshal(params)
			if err != nil {
				t.Errorf("Parameters not JSON serializable: %v", err)
			}

			// Should have type field
			if _, ok := params["type"]; !ok {
				t.Error("Missing 'type' field in schema")
			}
		})
	}
}
