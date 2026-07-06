package appservice

import (
	"context"
	"testing"
)

func TestResolveEndpointsDefaults(t *testing.T) {
	t.Setenv(envAPIURL, "")
	t.Setenv(envFrontendURL, "")
	if got := resolveAPIURL(); got != defaultAPIURL {
		t.Errorf("api default = %q, want %q", got, defaultAPIURL)
	}
	if got := resolveFrontendURL(); got != defaultFrontendURL {
		t.Errorf("frontend default = %q, want %q", got, defaultFrontendURL)
	}
}

func TestResolveEndpointsEnvOverrideTrimsTrailingSlash(t *testing.T) {
	t.Setenv(envFrontendURL, "http://host:9/")
	if got := resolveFrontendURL(); got != "http://host:9" {
		t.Errorf("override = %q, want trimmed http://host:9", got)
	}
}

func TestSiteBaseUsesResolvedFrontend(t *testing.T) {
	s := &Service{frontendURL: "http://x:1/"}
	if got := s.SiteBase(context.Background()); got != "http://x:1" {
		t.Errorf("SiteBase = %q, want http://x:1", got)
	}
}
