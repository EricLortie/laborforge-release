package appservice

import (
	"context"
	"testing"
)

func TestModelTagInstalled(t *testing.T) {
	installed := map[string]bool{
		"qwen3:8b":        true,
		"bge-m3:latest":   true,
		"qwen3:8b-q4_K_M": true,
	}
	cases := []struct {
		want   string
		expect bool
	}{
		{"qwen3:8b", true},
		{"bge-m3", true},
		{"qwen3:8b-q4_K_M", true},
		{"llama3.1:8b", false},
	}
	for _, tc := range cases {
		if got := modelTagInstalled(tc.want, installed); got != tc.expect {
			t.Errorf("modelTagInstalled(%q) = %v, want %v", tc.want, got, tc.expect)
		}
	}
}

func TestCategorizeOllamaModels(t *testing.T) {
	text, vision, embed := categorizeOllamaModels([]string{
		"qwen3:8b", "gemma3:4b", "bge-m3:latest", "nomic-embed-text",
	})
	if len(text) != 1 || text[0] != "qwen3:8b" {
		t.Fatalf("text = %v, want [qwen3:8b]", text)
	}
	if len(vision) != 1 || vision[0] != "gemma3:4b" {
		t.Fatalf("vision = %v, want [gemma3:4b]", vision)
	}
	if len(embed) != 2 {
		t.Fatalf("embed = %v, want 2 entries", embed)
	}
}

func TestModelCatalogHiddenWhenNotLocal(t *testing.T) {
	s := New()
	cat, err := s.ModelCatalog(context.Background(), false, "", "", "", false)
	if err != nil {
		t.Fatal(err)
	}
	if cat.UseLocal {
		t.Fatal("expected UseLocal=false when use_local_models is off")
	}
}

func TestEnvFileHasKey(t *testing.T) {
	content := "# dev\nAPP_SECRET=abc\nAUTH_SECRET=\nINTERNAL_SERVICE_JWT_SECRET=xyz\n"
	if !envFileHasKey(content, "APP_SECRET") {
		t.Fatal("expected APP_SECRET present")
	}
	if envFileHasKey(content, "AUTH_SECRET") {
		t.Fatal("empty AUTH_SECRET should not count as ready")
	}
	if !envFileHasKey(content, "INTERNAL_SERVICE_JWT_SECRET") {
		t.Fatal("expected INTERNAL_SERVICE_JWT_SECRET present")
	}
}
