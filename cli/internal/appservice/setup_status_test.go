package appservice

import (
	"context"
	"encoding/json"
	"net/http"
	"net/http/httptest"
	"testing"
)

func TestFetchNeedsSetup(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if r.URL.Path != "/api/setup/needs-setup" {
			t.Fatalf("unexpected path: %s", r.URL.Path)
		}
		_ = json.NewEncoder(w).Encode(NeedsSetupProbe{NeedsSetup: true, State: "empty"})
	}))
	defer srv.Close()

	probe, ok := fetchNeedsSetup(context.Background(), srv.URL)
	if !ok || probe == nil {
		t.Fatal("expected successful probe")
	}
	if !probe.NeedsSetup || probe.State != "empty" {
		t.Fatalf("unexpected probe: %+v", probe)
	}
}

func TestFetchNeedsSetupNon200(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		w.WriteHeader(http.StatusServiceUnavailable)
	}))
	defer srv.Close()

	if _, ok := fetchNeedsSetup(context.Background(), srv.URL); ok {
		t.Fatal("expected ok=false on non-200")
	}
}

func TestApplyUnseededOverlay(t *testing.T) {
	ready := &StatusView{
		Phase:     PhaseReady,
		Headline:  headlineFor(PhaseReady, &StatusView{}),
		CanLaunch: true,
	}
	applyUnseededOverlay(ready, &NeedsSetupProbe{NeedsSetup: true, State: "empty"})
	if ready.Phase != PhaseUnseeded {
		t.Fatalf("phase = %s, want %s", ready.Phase, PhaseUnseeded)
	}
	if !ready.NeedsSetup || ready.SetupState != "empty" {
		t.Fatalf("needs_setup fields: %+v", ready)
	}
	if ready.CanLaunch || ready.CanInstall {
		t.Error("unseeded should clear primary actions")
	}
	if ready.Headline == "" || ready.Headline == headlineFor(PhaseReady, &StatusView{}) {
		t.Errorf("expected unseeded headline, got %q", ready.Headline)
	}
}

func TestApplyUnseededOverlayNoOpWhenSeeded(t *testing.T) {
	ready := &StatusView{Phase: PhaseReady, Headline: "running"}
	applyUnseededOverlay(ready, &NeedsSetupProbe{NeedsSetup: false, State: "operational"})
	if ready.Phase != PhaseReady {
		t.Fatalf("phase should stay ready, got %s", ready.Phase)
	}
}

func TestApplyUnseededOverlayNoOpWhenStackDown(t *testing.T) {
	down := &StatusView{Phase: PhaseStackDown}
	applyUnseededOverlay(down, &NeedsSetupProbe{NeedsSetup: true, State: "empty"})
	if down.Phase != PhaseStackDown {
		t.Fatalf("phase should stay stack_down, got %s", down.Phase)
	}
}

func TestProbeSetupIfReady(t *testing.T) {
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		_ = json.NewEncoder(w).Encode(NeedsSetupProbe{NeedsSetup: true, State: "empty"})
	}))
	defer srv.Close()

	s := &Service{apiURL: srv.URL}
	v := &StatusView{Phase: PhaseReady, Headline: headlineFor(PhaseReady, &StatusView{})}
	s.probeSetupIfReady(context.Background(), v)
	if v.Phase != PhaseUnseeded {
		t.Fatalf("phase = %s, want %s", v.Phase, PhaseUnseeded)
	}
}

func TestProbeSetupIfReadySkipsWhenNotReady(t *testing.T) {
	called := false
	srv := httptest.NewServer(http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		called = true
	}))
	defer srv.Close()

	s := &Service{apiURL: srv.URL}
	v := &StatusView{Phase: PhaseStackDown}
	s.probeSetupIfReady(context.Background(), v)
	if called {
		t.Fatal("should not call needs-setup when stack is down")
	}
}

func TestHeadlineUnseeded(t *testing.T) {
	h := headlineFor(PhaseUnseeded, &StatusView{})
	if h == "" {
		t.Fatal("unseeded headline should be set")
	}
}
