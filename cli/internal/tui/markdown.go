package tui

import (
	"strings"
	"sync"

	"github.com/charmbracelet/glamour"
	"github.com/charmbracelet/lipgloss"
)

var (
	markdownRenderer     *glamour.TermRenderer
	markdownRendererOnce sync.Once
	markdownWidth        int = 80
)

// SetMarkdownWidth sets the width for markdown rendering
func SetMarkdownWidth(width int) {
	if width > 20 {
		markdownWidth = width
		// Reset renderer to pick up new width
		markdownRenderer = nil
		markdownRendererOnce = sync.Once{}
	}
}

// getMarkdownRenderer returns a cached glamour renderer
func getMarkdownRenderer() *glamour.TermRenderer {
	markdownRendererOnce.Do(func() {
		// Create custom style based on dark theme
		r, err := glamour.NewTermRenderer(
			glamour.WithAutoStyle(),
			glamour.WithWordWrap(markdownWidth),
		)
		if err == nil {
			markdownRenderer = r
		}
	})
	return markdownRenderer
}

// RenderMarkdown renders markdown content for the terminal
func RenderMarkdown(content string) string {
	renderer := getMarkdownRenderer()
	if renderer == nil {
		// Fallback to plain text if renderer fails
		return content
	}

	rendered, err := renderer.Render(content)
	if err != nil {
		return content
	}

	// Trim extra whitespace that glamour adds
	return strings.TrimSpace(rendered)
}

// RenderMarkdownWithStyle renders markdown with an optional label prefix
func RenderMarkdownWithStyle(label, content string, labelStyle lipgloss.Style) string {
	styledLabel := labelStyle.Render(label)
	renderedContent := RenderMarkdown(content)
	return styledLabel + "\n" + renderedContent
}
