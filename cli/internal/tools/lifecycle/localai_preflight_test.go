package lifecycle

import (
	"os"
	"path/filepath"
	"testing"
)

func TestResolveLocalImageModelsDir_OverrideWins(t *testing.T) {
	t.Setenv("LF_LOCAL_MODELS_IMAGE_DIR", "/custom/models")
	if got := resolveLocalImageModelsDir(); got != "/custom/models" {
		t.Errorf("resolveLocalImageModelsDir() = %q, want /custom/models", got)
	}
}

func TestLocalImageSteps_DefaultAndOverride(t *testing.T) {
	t.Setenv("LF_LOCAL_MODELS_IMAGE_STEPS", "")
	if got := localImageSteps(); got != defaultLocalImageSteps {
		t.Errorf("localImageSteps() = %d, want default %d", got, defaultLocalImageSteps)
	}
	t.Setenv("LF_LOCAL_MODELS_IMAGE_STEPS", "20")
	if got := localImageSteps(); got != 20 {
		t.Errorf("localImageSteps() with override = %d, want 20", got)
	}
	// Non-positive / garbage falls back to the default.
	t.Setenv("LF_LOCAL_MODELS_IMAGE_STEPS", "0")
	if got := localImageSteps(); got != defaultLocalImageSteps {
		t.Errorf("localImageSteps() with 0 = %d, want default %d", got, defaultLocalImageSteps)
	}
}

func TestResolveLocalImageModelsDir_DefaultUnderHome(t *testing.T) {
	t.Setenv("LF_LOCAL_MODELS_IMAGE_DIR", "")
	home, err := os.UserHomeDir()
	if err != nil || home == "" {
		t.Skip("no home dir on this system")
	}
	want := filepath.Join(home, ".laborforge", "localai-models")
	if got := resolveLocalImageModelsDir(); got != want {
		t.Errorf("resolveLocalImageModelsDir() = %q, want %q", got, want)
	}
}
