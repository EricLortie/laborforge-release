package appservice

import (
	"context"
	"strings"
	"testing"
)

func TestExclusiveGateRefusesOverlap(t *testing.T) {
	var g exclusiveGate
	release, err := g.begin("a reset")
	if err != nil {
		t.Fatalf("first begin: %v", err)
	}
	if _, err := g.begin("a rebuild"); err == nil {
		t.Fatal("second begin succeeded while the first was in flight")
	} else if !strings.Contains(err.Error(), "a reset") {
		t.Errorf("refusal should name the in-flight op, got: %v", err)
	}
	release()
	release2, err := g.begin("a rebuild")
	if err != nil {
		t.Fatalf("begin after release: %v", err)
	}
	release2()
}

// The gate must actually be wired into the mutating journeys: while any
// exclusive op is in flight, StartStack (and its siblings) refuse.
func TestMutatingJourneysShareTheGate(t *testing.T) {
	t.Setenv("LABORFORGE_REPO", mkRepo(t, true))
	s := &Service{runner: &fakeRunner{out: "ok"}}

	release, err := s.excl.begin("a reset")
	if err != nil {
		t.Fatal(err)
	}
	defer release()

	if _, err := s.StartStack(context.Background(), nil); err == nil {
		t.Error("StartStack ran during an exclusive op")
	}
	if _, err := s.StopStack(context.Background()); err == nil {
		t.Error("StopStack ran during an exclusive op")
	}
	if _, err := s.RestartStack(context.Background()); err == nil {
		t.Error("RestartStack ran during an exclusive op")
	}
	if _, err := s.GitPull(context.Background()); err == nil {
		t.Error("GitPull ran during an exclusive op")
	}
	if _, err := s.RebuildStream(context.Background(), func(string) {}); err == nil {
		t.Error("RebuildStream ran during an exclusive op")
	}
	if _, err := s.UpdateStack(context.Background(), func(string) {}); err == nil {
		t.Error("UpdateStack ran during an exclusive op")
	}
	if _, err := s.RunReset(context.Background(), "", nil, nil, nil, "", nil, nil, "", false, false, func(string) {}); err == nil {
		t.Error("RunReset ran during an exclusive op")
	}
	if _, err := s.RunSmoke(context.Background(), "core", func(string) {}); err == nil {
		t.Error("RunSmoke ran during an exclusive op")
	}
	if _, err := s.RunBootstrap(context.Background(), func(string) {}); err == nil {
		t.Error("RunBootstrap ran during an exclusive op")
	}
	if _, err := s.Backup(context.Background()); err == nil {
		t.Error("Backup ran during an exclusive op")
	}
}

// A refused call must not corrupt the current op's tracked state (the old
// opTracker cross-talk bug): the in-flight op stays Running with its own kind.
func TestRefusedCallDoesNotTouchOpTracker(t *testing.T) {
	t.Setenv("LABORFORGE_REPO", mkRepo(t, true))
	s := &Service{runner: &fakeRunner{out: "ok"}}

	release, err := s.excl.begin("a rebuild")
	if err != nil {
		t.Fatal(err)
	}
	defer release()
	rec := s.ops.start("rebuild", "Rebuilding core services")
	rec("building…")

	if _, err := s.GitPull(context.Background()); err == nil {
		t.Fatal("GitPull should have been refused")
	}

	cur := s.ops.snapshot()
	if cur == nil || cur.Kind != "rebuild" || !cur.Running {
		t.Errorf("op state corrupted by refused call: %+v", cur)
	}
	s.ops.finish(true)
}
