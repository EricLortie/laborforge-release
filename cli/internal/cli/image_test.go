package cli

import (
	"os"
	"strings"
	"testing"
)

func TestIsLikelyImageModel(t *testing.T) {
	image := []string{
		"sd-1.5-ggml", "sdxl", "stable-diffusion-3-medium", "sd-3.5-large-ggml",
		"flux.1-schnell", "flux.1-dev-ggml", "dreamshaper", "qwen-image", "z-image-turbo",
	}
	for _, m := range image {
		if !isLikelyImageModel(m) {
			t.Errorf("isLikelyImageModel(%q) = false, want true", m)
		}
	}
	notImage := []string{"qwen2.5:7b", "bert-base", "whisper-large", "bge-m3", "llama3.1-8b"}
	for _, m := range notImage {
		if isLikelyImageModel(m) {
			t.Errorf("isLikelyImageModel(%q) = true, want false", m)
		}
	}
}

func TestImageUseDockerArgs(t *testing.T) {
	args := imageUseDockerArgs("laborforge-dev-api-1", "sd-1.5-ggml", "hipster-energy")
	joined := strings.Join(args, " ")
	for _, want := range []string{
		"exec", "LF_IMG_MODEL=sd-1.5-ggml", "LF_IMG_ECOSYSTEM=hipster-energy",
		"laborforge-dev-api-1", "python",
	} {
		if !strings.Contains(joined, want) {
			t.Errorf("imageUseDockerArgs missing %q in %q", want, joined)
		}
	}
	// Operator input must arrive via env vars, not interpolated into the snippet.
	if strings.Contains(imageUsePySnippet, "sd-1.5-ggml") {
		t.Error("model name must not be interpolated into the python snippet")
	}
}

func TestImageEngineBaseURL_PortOverride(t *testing.T) {
	t.Setenv("LF_PORT_18080", "")
	if got := imageEngineBaseURL(); got != "http://localhost:18080" {
		t.Errorf("default base URL = %q, want http://localhost:18080", got)
	}
	t.Setenv("LF_PORT_18080", "19999")
	if got := imageEngineBaseURL(); got != "http://localhost:19999" {
		t.Errorf("override base URL = %q, want http://localhost:19999", got)
	}
	_ = os.Unsetenv("LF_PORT_18080")
}
