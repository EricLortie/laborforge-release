package smoketools

import "testing"

func TestSmokeToolParametersCoreDefault(t *testing.T) {
	tool := &SmokeTool{}
	params := tool.Parameters()
	props, ok := params["properties"].(map[string]any)
	if !ok {
		t.Fatal("expected properties map")
	}
	suite, ok := props["suite"].(map[string]any)
	if !ok {
		t.Fatal("expected suite property")
	}
	if suite["default"] != "core" {
		t.Fatalf("expected default suite core, got %v", suite["default"])
	}
	enum, ok := suite["enum"].([]string)
	if !ok {
		t.Fatal("expected suite enum []string")
	}
	if enum[0] != "core" {
		t.Fatalf("expected core first in enum, got %v", enum)
	}
	eco, ok := props["ecosystem_id"].(map[string]any)
	if !ok {
		t.Fatal("expected ecosystem_id property")
	}
	if eco["default"] != 1 {
		t.Fatalf("expected default ecosystem_id 1, got %v", eco["default"])
	}
}
