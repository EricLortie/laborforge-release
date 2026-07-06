package main

import (
	"net/http"
	"net/http/httptest"
	"strings"
	"testing"
)

func TestIsLocalOrigin(t *testing.T) {
	local := []string{
		"http://localhost:17003", "https://localhost",
		"http://127.0.0.1:17000", "http://laborforge.localhost",
		"https://hipster.localhost:443",
	}
	for _, o := range local {
		if !isLocalOrigin(o) {
			t.Errorf("isLocalOrigin(%q) = false, want true", o)
		}
	}
	remote := []string{"", "https://laborforge.app", "http://evil.com", "https://example.org"}
	for _, o := range remote {
		if isLocalOrigin(o) {
			t.Errorf("isLocalOrigin(%q) = true, want false", o)
		}
	}
}

func TestConsoleReturnAuth(t *testing.T) {
	called := false
	c := newConsoleServer("test", func() { called = true })

	// wrong token → 401, return action must NOT fire
	req := httptest.NewRequest(http.MethodPost, "/console/return", nil)
	req.Header.Set("X-Console-Token", "nope")
	w := httptest.NewRecorder()
	c.handleReturn(w, req)
	if w.Code != http.StatusUnauthorized {
		t.Fatalf("bad token: got %d, want 401", w.Code)
	}
	if called {
		t.Fatal("onReturn fired on a bad token")
	}

	// correct token → 204, return action fires
	req = httptest.NewRequest(http.MethodPost, "/console/return", nil)
	req.Header.Set("X-Console-Token", c.token)
	w = httptest.NewRecorder()
	c.handleReturn(w, req)
	if w.Code != http.StatusNoContent {
		t.Fatalf("good token: got %d, want 204", w.Code)
	}
	if !called {
		t.Fatal("onReturn did not fire on a good token")
	}

	// non-POST → 405
	req = httptest.NewRequest(http.MethodGet, "/console/return", nil)
	w = httptest.NewRecorder()
	c.handleReturn(w, req)
	if w.Code != http.StatusMethodNotAllowed {
		t.Fatalf("GET: got %d, want 405", w.Code)
	}
}

func TestConsoleInfo(t *testing.T) {
	c := newConsoleServer("9.9.9", nil)
	req := httptest.NewRequest(http.MethodGet, "/console/info", nil)
	w := httptest.NewRecorder()
	c.handleInfo(w, req)
	if w.Code != http.StatusOK {
		t.Fatalf("info: got %d, want 200", w.Code)
	}
	if body := w.Body.String(); !strings.Contains(body, `"console":true`) || !strings.Contains(body, `"9.9.9"`) {
		t.Errorf("info body = %s", body)
	}
}

func TestTokensAreDistinct(t *testing.T) {
	if newConsoleServer("v", nil).token == newConsoleServer("v", nil).token {
		t.Fatal("per-launch tokens are not distinct")
	}
}
