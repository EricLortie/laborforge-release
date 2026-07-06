package main

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"net"
	"net/http"
	"strings"
)

// consoleControlPort is the fixed loopback port for the Console↔site control
// channel. See docs/plans/CONSOLE_SITE_CONTROL_CHANNEL.md.
const consoleControlPort = "38017"

// consoleServer is the out-of-band channel the navigated-to site uses to talk
// back to the Console (where no Wails bindings reach it). v1: identity + return.
type consoleServer struct {
	token    string // per-launch; required on mutating endpoints
	version  string // surfaced via /console/info for capability discovery
	onReturn func() // returns the Console to its own UI (WindowReloadApp)
}

func newConsoleServer(version string, onReturn func()) *consoleServer {
	return &consoleServer{token: randToken(), version: version, onReturn: onReturn}
}

// randToken returns a per-launch secret, or "" if the system CSPRNG fails —
// in which case the control channel stays down (start refuses) rather than
// running with a guessable static token on a mutating endpoint.
func randToken() string {
	b := make([]byte, 16)
	if _, err := rand.Read(b); err != nil {
		return ""
	}
	return hex.EncodeToString(b)
}

// start binds 127.0.0.1 only and serves the control endpoints. Non-fatal: if the
// port is taken (or no token could be generated) the channel is simply
// unavailable (the site won't show its Console UI), so it never blocks app
// startup.
func (c *consoleServer) start() {
	if c.token == "" {
		return
	}
	ln, err := net.Listen("tcp", "127.0.0.1:"+consoleControlPort)
	if err != nil {
		return
	}
	mux := http.NewServeMux()
	mux.HandleFunc("/console/info", c.handleInfo)
	mux.HandleFunc("/console/return", c.handleReturn)
	go func() { _ = http.Serve(ln, c.withCORS(mux)) }()
}

// withCORS allows only local (localhost / 127.0.0.1 / *.localhost) origins.
func (c *consoleServer) withCORS(next http.Handler) http.Handler {
	return http.HandlerFunc(func(w http.ResponseWriter, r *http.Request) {
		if origin := r.Header.Get("Origin"); isLocalOrigin(origin) {
			w.Header().Set("Access-Control-Allow-Origin", origin)
			w.Header().Set("Access-Control-Allow-Headers", "X-Console-Token, Content-Type")
			w.Header().Set("Access-Control-Allow-Methods", "GET, POST, OPTIONS")
			w.Header().Set("Vary", "Origin")
		}
		if r.Method == http.MethodOptions {
			w.WriteHeader(http.StatusNoContent)
			return
		}
		next.ServeHTTP(w, r)
	})
}

func isLocalOrigin(o string) bool {
	o = strings.ToLower(strings.TrimSpace(o))
	if o == "" {
		return false
	}
	return strings.HasPrefix(o, "http://localhost") || strings.HasPrefix(o, "https://localhost") ||
		strings.HasPrefix(o, "http://127.0.0.1") || strings.HasPrefix(o, "https://127.0.0.1") ||
		strings.Contains(o, ".localhost") // http(s)://<sub>.localhost[:port]
}

func (c *consoleServer) handleInfo(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodGet {
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	w.Header().Set("Content-Type", "application/json")
	_ = json.NewEncoder(w).Encode(map[string]any{
		"console":      true,
		"version":      c.version,
		"capabilities": []string{"return"},
	})
}

func (c *consoleServer) handleReturn(w http.ResponseWriter, r *http.Request) {
	if r.Method != http.MethodPost {
		w.WriteHeader(http.StatusMethodNotAllowed)
		return
	}
	// Defense in depth: an empty token never authorizes (start() already
	// refuses to serve without one, so this is unreachable in practice).
	if c.token == "" || r.Header.Get("X-Console-Token") != c.token {
		w.WriteHeader(http.StatusUnauthorized)
		return
	}
	if c.onReturn != nil {
		c.onReturn()
	}
	w.WriteHeader(http.StatusNoContent)
}
