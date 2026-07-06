package appservice

import (
	"context"
	"strings"
)

// SiteBase is the frontend origin the "Open site" buttons navigate to. There is
// one canonical local frontend (resolveFrontendURL / endpoints.go) and the
// buttons only appear once the stack is up, so there's no candidate probing or
// hostname guessing — just the resolved origin. Reachability is resolved in Go
// rather than with a webview fetch(), which is unreliable from the app origin.
func (s *Service) SiteBase(_ context.Context) string {
	return strings.TrimRight(s.frontendURL, "/")
}
