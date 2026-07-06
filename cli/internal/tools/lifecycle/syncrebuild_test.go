package lifecycle

import (
	"strings"
	"testing"
)

func TestIsMCPService(t *testing.T) {
	cases := map[string]bool{
		"mcp-admin":  true,
		"mcp-memory": true,
		"api":        false,
		"worker":     false,
		"frontend":   false,
	}
	for name, want := range cases {
		if got := IsMCPService(name); got != want {
			t.Errorf("IsMCPService(%q) = %v, want %v", name, got, want)
		}
	}
}

func TestSplitSyncServices(t *testing.T) {
	nonMCP, mcp := SplitSyncServices([]string{"api", "mcp-admin", "worker", "mcp-admin", "mcp-memory", "", "api"})
	if got := strings.Join(nonMCP, ","); got != "api,worker" {
		t.Errorf("nonMCP = %q, want api,worker", got)
	}
	if got := strings.Join(mcp, ","); got != "mcp-admin,mcp-memory" {
		t.Errorf("mcp = %q, want mcp-admin,mcp-memory (deduped, order-preserving)", got)
	}
}

func TestSplitSyncServicesEmpty(t *testing.T) {
	nonMCP, mcp := SplitSyncServices(nil)
	if nonMCP != nil || mcp != nil {
		t.Errorf("empty input should yield nil slices, got %v / %v", nonMCP, mcp)
	}
}
