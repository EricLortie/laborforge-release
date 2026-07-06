package compose

import (
	"strings"
	"testing"
)

func TestApplyEnvOverride(t *testing.T) {
	base := []string{"PATH=/bin", "FOO=old", "KEEP=1"}
	out := applyEnvOverride(base, map[string]string{"FOO": "new", "LF_PORT_17000": "18000"})

	got := map[string]string{}
	foo := 0
	for _, kv := range out {
		if i := strings.IndexByte(kv, '='); i >= 0 {
			got[kv[:i]] = kv[i+1:]
			if kv[:i] == "FOO" {
				foo++
			}
		}
	}
	if got["FOO"] != "new" {
		t.Errorf("FOO = %q, want new (override wins)", got["FOO"])
	}
	if foo != 1 {
		t.Errorf("FOO appears %d times, want exactly 1 (replaced, not duplicated)", foo)
	}
	if got["KEEP"] != "1" || got["PATH"] != "/bin" {
		t.Errorf("inherited vars dropped: KEEP=%q PATH=%q", got["KEEP"], got["PATH"])
	}
	if got["LF_PORT_17000"] != "18000" {
		t.Errorf("added LF_PORT_17000 = %q, want 18000", got["LF_PORT_17000"])
	}
}
