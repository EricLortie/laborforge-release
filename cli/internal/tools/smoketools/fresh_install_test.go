package smoketools

import "testing"

func TestFreshInstallToolName(t *testing.T) {
	tool := &FreshInstallTool{}
	if tool.Name() != "fresh-install" {
		t.Fatalf("expected fresh-install, got %q", tool.Name())
	}
}

func TestFreshInstallToolRequiresConfirm(t *testing.T) {
	tool := &FreshInstallTool{}
	result, err := tool.Execute(map[string]any{"confirm": false})
	if err != nil {
		t.Fatalf("unexpected error: %v", err)
	}
	if result.Success {
		t.Fatal("expected failure without confirm=true")
	}
}

func TestParseBoolArg(t *testing.T) {
	if parseBoolArg(map[string]any{"confirm": "true"}, "confirm") != true {
		t.Fatal("expected string true")
	}
	if parseBoolArg(map[string]any{"confirm": true}, "confirm") != true {
		t.Fatal("expected bool true")
	}
	if parseBoolArg(map[string]any{}, "confirm") {
		t.Fatal("expected missing key false")
	}
}
