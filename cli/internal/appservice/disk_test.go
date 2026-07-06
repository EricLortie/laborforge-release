package appservice

import (
	"context"
	"strings"
	"testing"
)

func TestDiskPruneSummary(t *testing.T) {
	f := &fakeRunner{out: "Total reclaimed space: 1.2GB"}
	s := &Service{runner: f}
	out, err := s.DiskPrune(context.Background())
	if err != nil {
		t.Fatalf("DiskPrune: %v", err)
	}
	if !strings.Contains(out, "build cache") || !strings.Contains(out, "reclaimed") {
		t.Errorf("prune summary missing expected content: %q", out)
	}
	// The safe set runs builder + image prune (not stopped containers).
	if !f.ran("builder prune") || !f.ran("image prune") {
		t.Errorf("expected builder + image prune, calls=%v", f.calls)
	}
	if f.ran("container prune") {
		t.Errorf("safe prune must not remove stopped containers")
	}
}
