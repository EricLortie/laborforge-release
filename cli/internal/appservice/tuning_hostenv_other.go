//go:build !windows

package appservice

import "context"

// Off Windows the desktop Console doesn't manage a host Ollama engine, so the
// host-env knobs are no-ops. (PlatformTuning gates these behind GOOS=="windows"
// too, via OllamaManaged.)

func (s *Service) hostUserEnv(_ context.Context, _ string) string { return "" }

func (s *Service) setHostUserEnv(_ context.Context, _, _ string) bool { return false }

func (s *Service) restartOllama(_ context.Context) error { return nil }
