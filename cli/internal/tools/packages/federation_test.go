package packages

import (
	"encoding/json"
	"testing"

	"github.com/laborforge/cli/internal/tools"
)

// TestFederationKeysToolInterface ensures FederationKeysTool implements Tool interface
func TestFederationKeysToolInterface(t *testing.T) {
	var _ tools.Tool = (*FederationKeysTool)(nil)
}

// TestVerifyFederatedPackageToolInterface ensures VerifyFederatedPackageTool implements Tool interface
func TestVerifyFederatedPackageToolInterface(t *testing.T) {
	var _ tools.Tool = (*VerifyFederatedPackageTool)(nil)
}

// TestFederationKeysToolName tests tool naming
func TestFederationKeysToolName(t *testing.T) {
	tool := &FederationKeysTool{}
	expected := "package_federation_keys"
	if tool.Name() != expected {
		t.Errorf("Expected name '%s', got '%s'", expected, tool.Name())
	}
}

// TestVerifyFederatedPackageToolName tests tool naming
func TestVerifyFederatedPackageToolName(t *testing.T) {
	tool := &VerifyFederatedPackageTool{}
	expected := "package_verify_federated"
	if tool.Name() != expected {
		t.Errorf("Expected name '%s', got '%s'", expected, tool.Name())
	}
}

// TestFederationKeysDescription tests description is present
func TestFederationKeysDescription(t *testing.T) {
	tool := &FederationKeysTool{}
	desc := tool.Description()

	if desc == "" {
		t.Error("Description should not be empty")
	}

	if len(desc) < 20 {
		t.Error("Description is too short")
	}

	// Should mention federation
	if !containsAny(desc, []string{"federation", "federated", "trust"}) {
		t.Error("Description should mention federation concepts")
	}
}

// TestVerifyFederatedPackageDescription tests description is present
func TestVerifyFederatedPackageDescription(t *testing.T) {
	tool := &VerifyFederatedPackageTool{}
	desc := tool.Description()

	if desc == "" {
		t.Error("Description should not be empty")
	}

	// Should mention verification
	if !containsAny(desc, []string{"verify", "Verify", "signature"}) {
		t.Error("Description should mention verification")
	}
}

// TestFederationKeysParameters tests parameter schema
func TestFederationKeysParameters(t *testing.T) {
	tool := &FederationKeysTool{}
	params := tool.Parameters()

	typeVal, ok := params["type"].(string)
	if !ok || typeVal != "object" {
		t.Error("Expected type to be 'object'")
	}

	props, ok := params["properties"].(map[string]any)
	if !ok {
		t.Fatal("Expected properties map")
	}

	// Check action parameter
	action, ok := props["action"].(map[string]any)
	if !ok {
		t.Fatal("Expected 'action' property")
	}

	actionType, ok := action["type"].(string)
	if !ok || actionType != "string" {
		t.Error("Expected action type to be 'string'")
	}

	// Check enum values
	enum, ok := action["enum"].([]string)
	if !ok {
		t.Fatal("Expected enum array for action")
	}

	expectedActions := []string{"list", "export", "import", "trust", "revoke"}
	for _, expected := range expectedActions {
		found := false
		for _, actual := range enum {
			if actual == expected {
				found = true
				break
			}
		}
		if !found {
			t.Errorf("Expected '%s' in action enum", expected)
		}
	}

	// Check instance_id parameter
	if _, ok := props["instance_id"].(map[string]any); !ok {
		t.Error("Expected 'instance_id' property")
	}

	// Check public_key parameter
	if _, ok := props["public_key"].(map[string]any); !ok {
		t.Error("Expected 'public_key' property")
	}
}

// TestVerifyFederatedPackageParameters tests parameter schema
func TestVerifyFederatedPackageParameters(t *testing.T) {
	tool := &VerifyFederatedPackageTool{}
	params := tool.Parameters()

	props, ok := params["properties"].(map[string]any)
	if !ok {
		t.Fatal("Expected properties map")
	}

	// Check manifest_path parameter
	manifestPath, ok := props["manifest_path"].(map[string]any)
	if !ok {
		t.Fatal("Expected 'manifest_path' property")
	}

	pathType, ok := manifestPath["type"].(string)
	if !ok || pathType != "string" {
		t.Error("Expected manifest_path type to be 'string'")
	}

	// Check instance_id parameter (optional)
	if _, ok := props["instance_id"].(map[string]any); !ok {
		t.Error("Expected 'instance_id' property")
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

// TestFederationKeysMetadata tests metadata
func TestFederationKeysMetadata(t *testing.T) {
	tool := &FederationKeysTool{}
	meta := tool.Metadata()

	if meta.Category != tools.CategoryPackages {
		t.Errorf("Expected category %v, got %v", tools.CategoryPackages, meta.Category)
	}

	if !meta.RequiresDocker {
		t.Error("Expected RequiresDocker to be true")
	}

	if !meta.RequiresAPI {
		t.Error("Expected RequiresAPI to be true (needs database)")
	}
}

// TestVerifyFederatedPackageMetadata tests metadata
func TestVerifyFederatedPackageMetadata(t *testing.T) {
	tool := &VerifyFederatedPackageTool{}
	meta := tool.Metadata()

	if meta.Category != tools.CategoryPackages {
		t.Errorf("Expected category %v, got %v", tools.CategoryPackages, meta.Category)
	}

	if !meta.RequiresDocker {
		t.Error("Expected RequiresDocker to be true")
	}
}

// TestVerifyFederatedMissingPath tests error when path is missing
func TestVerifyFederatedMissingPath(t *testing.T) {
	tool := &VerifyFederatedPackageTool{}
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

// TestFederationToolsAreValidJSONSchema tests that parameters are valid JSON schema
func TestFederationToolsAreValidJSONSchema(t *testing.T) {
	toolsToTest := []tools.Tool{
		&FederationKeysTool{},
		&VerifyFederatedPackageTool{},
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

			// Should have properties field
			if _, ok := params["properties"]; !ok {
				t.Error("Missing 'properties' field in schema")
			}
		})
	}
}

// TestFederationActionsDefault tests default action
func TestFederationActionsDefault(t *testing.T) {
	tool := &FederationKeysTool{}
	params := tool.Parameters()

	props := params["properties"].(map[string]any)
	action := props["action"].(map[string]any)

	defaultVal, ok := action["default"].(string)
	if !ok {
		t.Fatal("Expected default value for action")
	}

	if defaultVal != "list" {
		t.Errorf("Expected default action 'list', got '%s'", defaultVal)
	}
}

// Helper function to check if string contains any of the substrings
func containsAny(s string, substrings []string) bool {
	for _, sub := range substrings {
		if containsSubstring(s, sub) {
			return true
		}
	}
	return false
}

func containsSubstring(s, substr string) bool {
	return len(s) >= len(substr) && (s == substr || len(s) > 0 && (s[:len(substr)] == substr || containsSubstring(s[1:], substr)))
}
