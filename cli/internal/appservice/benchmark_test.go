package appservice

import "testing"

func TestTokPerSecIsSleepProofRate(t *testing.T) {
	// 256 tokens generated in 4s of *generate* time => 64 tok/s, regardless of
	// how long the box sat idle before/after the call.
	if got := tokPerSec(256, 4_000_000_000); got != 64.0 {
		t.Errorf("tokPerSec(256, 4s) = %v, want 64.0", got)
	}
	if got := tokPerSec(10, 0); got != 0 {
		t.Errorf("zero duration must be 0 (no divide-by-zero), got %v", got)
	}
}

func TestIsCompactJSONGradesTheContract(t *testing.T) {
	cases := []struct {
		in   string
		want bool
	}{
		{`{"summary":"restart db","priority":3}`, true},
		{"```json\n{\"summary\":\"x\",\"priority\":1}\n```", true},         // tolerate a fence
		{`{"summary":"x"}`, false},                                         // missing priority
		{`Sure! Here is the JSON: {"summary":"x","priority":2}`, false},    // prose leak
		{`{ "Voice": "…", "Fresh evidence": "…", "Novelty": "…" }`, false}, // the 4b envelope leak
		{``, false},
	}
	for _, c := range cases {
		if got := isCompactJSON(c.in); got != c.want {
			t.Errorf("isCompactJSON(%q) = %v, want %v", c.in, got, c.want)
		}
	}
}

func TestBenchEndpointDefaultAndOverride(t *testing.T) {
	t.Setenv("LF_OLLAMA_ENDPOINT", "")
	t.Setenv("OLLAMA_HOST", "")
	if ep := benchEndpoint(); ep != "http://127.0.0.1:11434" {
		t.Errorf("default endpoint = %q", ep)
	}
	t.Setenv("OLLAMA_HOST", "localhost:9999")
	if ep := benchEndpoint(); ep != "http://localhost:9999" {
		t.Errorf("override endpoint = %q (should add scheme)", ep)
	}
}
