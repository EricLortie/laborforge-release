"""
MCP Apps UI Component System

Provides a scalable system for creating and managing UI components:
- Component templates with consistent structure
- Shared utilities library auto-injected
- Component manifest for registration
- Generator for scaffolding new components
"""

import json
import logging
from pathlib import Path
from typing import Dict, List, Optional, Any
from dataclasses import dataclass, field, asdict

logger = logging.getLogger(__name__)


# =============================================================================
# Shared JavaScript Utilities (injected into all components)
# =============================================================================

MCP_SHARED_UTILS = '''
<script>
/**
 * MCP Apps Shared Utilities
 * Common functions for all UI components
 */
(function() {
  'use strict';

  // =========================================================================
  // DOM Utilities
  // =========================================================================

  window.mcpUtils = {
    /**
     * Escape HTML to prevent XSS
     */
    escapeHtml(text) {
      const div = document.createElement('div');
      div.textContent = text || '';
      return div.innerHTML;
    },

    /**
     * Create element with attributes and children
     */
    createElement(tag, attrs = {}, children = []) {
      const el = document.createElement(tag);
      Object.entries(attrs).forEach(([key, value]) => {
        if (key === 'className') el.className = value;
        else if (key === 'innerHTML') el.innerHTML = value;
        else if (key.startsWith('on')) el[key] = value;
        else el.setAttribute(key, value);
      });
      children.forEach(child => {
        if (typeof child === 'string') el.appendChild(document.createTextNode(child));
        else if (child) el.appendChild(child);
      });
      return el;
    },

    /**
     * Query selector shorthand
     */
    $(selector, context = document) {
      return context.querySelector(selector);
    },

    /**
     * Query selector all shorthand
     */
    $$(selector, context = document) {
      return Array.from(context.querySelectorAll(selector));
    },

    // =========================================================================
    // Formatting Utilities
    // =========================================================================

    /**
     * Format number with K/M suffix
     */
    formatNumber(num) {
      if (num >= 1000000) return (num / 1000000).toFixed(1) + 'M';
      if (num >= 1000) return (num / 1000).toFixed(1) + 'K';
      return num.toString();
    },

    /**
     * Format bytes to human readable
     */
    formatBytes(bytes) {
      if (!bytes) return '';
      if (bytes >= 1048576) return (bytes / 1048576).toFixed(1) + ' MB';
      if (bytes >= 1024) return (bytes / 1024).toFixed(1) + ' KB';
      return bytes + ' bytes';
    },

    /**
     * Format relative time
     */
    formatRelativeTime(dateStr) {
      if (!dateStr) return '';
      const date = new Date(dateStr);
      const now = new Date();
      const diffMs = now - date;
      const diffMins = Math.floor(diffMs / 60000);
      const diffHours = Math.floor(diffMs / 3600000);
      const diffDays = Math.floor(diffMs / 86400000);

      if (diffMins < 1) return 'just now';
      if (diffMins < 60) return `${diffMins}m ago`;
      if (diffHours < 24) return `${diffHours}h ago`;
      if (diffDays < 7) return `${diffDays}d ago`;
      return date.toLocaleDateString('en-US', { month: 'short', day: 'numeric' });
    },

    /**
     * Format date
     */
    formatDate(dateStr, options = {}) {
      if (!dateStr) return '';
      const date = new Date(dateStr);
      return date.toLocaleDateString('en-US', {
        month: 'short',
        day: 'numeric',
        ...options
      });
    },

    /**
     * Truncate text with ellipsis
     */
    truncate(text, maxLength = 100) {
      if (!text || text.length <= maxLength) return text;
      return text.substring(0, maxLength) + '...';
    },

    /**
     * Get initials from name
     */
    getInitials(name, maxChars = 2) {
      return (name || '?')
        .split(' ')
        .map(w => w[0])
        .join('')
        .substring(0, maxChars)
        .toUpperCase();
    },

    /**
     * Highlight search terms in text
     */
    highlightTerms(text, query) {
      if (!query || !text) return this.escapeHtml(text);
      const escaped = this.escapeHtml(text);
      const words = query.split(/\\s+/).filter(w => w.length > 2);
      let result = escaped;
      words.forEach(word => {
        const regex = new RegExp(`(${word})`, 'gi');
        result = result.replace(regex, '<mark>$1</mark>');
      });
      return result;
    },

    // =========================================================================
    // UI Utilities
    // =========================================================================

    /**
     * Show loading state
     */
    showLoading(container) {
      container.innerHTML = '<div class="mcp-loading"><div class="mcp-spinner"></div></div>';
    },

    /**
     * Show error state
     */
    showError(container, message) {
      container.innerHTML = `
        <div class="mcp-error-state">
          <div class="mcp-error-icon">⚠️</div>
          <div class="mcp-error-message">${this.escapeHtml(message)}</div>
        </div>
      `;
    },

    /**
     * Show empty state
     */
    showEmpty(container, message, hint = '') {
      container.innerHTML = `
        <div class="mcp-empty-state">
          <div class="mcp-empty-message">${this.escapeHtml(message)}</div>
          ${hint ? `<div class="mcp-empty-hint">${this.escapeHtml(hint)}</div>` : ''}
        </div>
      `;
    },

    /**
     * Copy text to clipboard
     */
    async copyToClipboard(text) {
      try {
        await navigator.clipboard.writeText(text);
        return true;
      } catch {
        return false;
      }
    },

    // =========================================================================
    // Data Utilities
    // =========================================================================

    /**
     * Get nested property safely
     */
    get(obj, path, defaultValue = undefined) {
      const result = path.split('.').reduce((o, k) => (o || {})[k], obj);
      return result !== undefined ? result : defaultValue;
    },

    /**
     * Deep merge objects
     */
    merge(target, ...sources) {
      sources.forEach(source => {
        Object.keys(source || {}).forEach(key => {
          const targetVal = target[key];
          const sourceVal = source[key];
          if (sourceVal && typeof sourceVal === 'object' && !Array.isArray(sourceVal)) {
            target[key] = this.merge(targetVal || {}, sourceVal);
          } else {
            target[key] = sourceVal;
          }
        });
      });
      return target;
    }
  };

  // =========================================================================
  // Component Base Class
  // =========================================================================

  window.MCPComponent = class MCPComponent {
    constructor(container, options = {}) {
      this.container = typeof container === 'string'
        ? document.querySelector(container)
        : container;
      this.options = options;
      this.data = null;

      // Auto-connect to MCP App
      this.init();
    }

    async init() {
      try {
        await window.mcpApp.connect();
        window.mcpApp.ontoolresult = (data) => this.setData(data);

        const initialData = window.mcpApp.getData();
        if (initialData && Object.keys(initialData).length > 0) {
          this.setData(initialData);
        }
      } catch (e) {
        console.error('[MCPComponent] Init error:', e);
        this.onError(e);
      }
    }

    setData(data) {
      this.data = data;
      this.render();
    }

    render() {
      // Override in subclass
      console.warn('[MCPComponent] render() not implemented');
    }

    onError(error) {
      mcpUtils.showError(this.container, error.message || 'An error occurred');
    }

    async updateContext(text) {
      await window.mcpApp.updateModelContext({
        content: [{ type: 'text', text }]
      });
    }

    async callTool(name, args = {}) {
      return await window.mcpApp.callServerTool({ name, arguments: args });
    }
  };

})();
</script>
'''

# Additional base styles for component states
MCP_COMPONENT_STYLES = '''
<style>
  /* Error State */
  .mcp-error-state {
    text-align: center;
    padding: 24px;
    color: var(--mcp-error);
  }

  .mcp-error-icon {
    font-size: 32px;
    margin-bottom: 8px;
  }

  .mcp-error-message {
    font-size: 14px;
  }

  /* Empty State */
  .mcp-empty-state {
    text-align: center;
    padding: 32px;
    color: var(--mcp-text-secondary);
  }

  .mcp-empty-message {
    font-size: 14px;
    margin-bottom: 8px;
  }

  .mcp-empty-hint {
    font-size: 12px;
    opacity: 0.7;
  }

  /* Highlight */
  mark {
    background: rgba(59, 130, 246, 0.2);
    color: var(--mcp-text-primary);
    padding: 0 2px;
    border-radius: 2px;
  }

  /* Avatar utilities */
  .mcp-avatar {
    width: 40px;
    height: 40px;
    border-radius: 50%;
    background: linear-gradient(135deg, var(--mcp-accent), #8b5cf6);
    color: white;
    display: flex;
    align-items: center;
    justify-content: center;
    font-weight: 600;
    overflow: hidden;
  }

  .mcp-avatar img {
    width: 100%;
    height: 100%;
    object-fit: cover;
  }

  .mcp-avatar-sm { width: 32px; height: 32px; font-size: 12px; }
  .mcp-avatar-lg { width: 56px; height: 56px; font-size: 20px; }

  /* Icon utilities */
  .mcp-icon {
    width: 40px;
    height: 40px;
    border-radius: 8px;
    display: flex;
    align-items: center;
    justify-content: center;
    font-size: 18px;
  }

  .mcp-icon-primary { background: var(--mcp-accent); color: white; }
  .mcp-icon-success { background: var(--mcp-success); color: white; }
  .mcp-icon-warning { background: var(--mcp-warning); color: white; }
  .mcp-icon-error { background: var(--mcp-error); color: white; }

  /* Grid utilities */
  .mcp-grid { display: grid; gap: 12px; }
  .mcp-grid-2 { grid-template-columns: repeat(2, 1fr); }
  .mcp-grid-3 { grid-template-columns: repeat(3, 1fr); }

  /* Flex utilities */
  .mcp-flex { display: flex; }
  .mcp-flex-col { flex-direction: column; }
  .mcp-flex-wrap { flex-wrap: wrap; }
  .mcp-items-center { align-items: center; }
  .mcp-justify-between { justify-content: space-between; }
  .mcp-gap-2 { gap: 8px; }
  .mcp-gap-3 { gap: 12px; }
  .mcp-gap-4 { gap: 16px; }

  /* Spacing utilities */
  .mcp-mb-2 { margin-bottom: 8px; }
  .mcp-mb-3 { margin-bottom: 12px; }
  .mcp-mb-4 { margin-bottom: 16px; }
  .mcp-p-3 { padding: 12px; }
  .mcp-p-4 { padding: 16px; }

  /* Text utilities */
  .mcp-text-sm { font-size: 12px; }
  .mcp-text-lg { font-size: 16px; }
  .mcp-text-xl { font-size: 18px; }
  .mcp-text-muted { color: var(--mcp-text-secondary); }
  .mcp-text-bold { font-weight: 600; }
  .mcp-text-center { text-align: center; }

  /* Truncate */
  .mcp-truncate {
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }
</style>
'''


# =============================================================================
# Component Manifest & Registry
# =============================================================================

@dataclass
class ComponentDefinition:
    """Definition of a UI component."""
    name: str
    description: str
    server: str
    tool_names: List[str] = field(default_factory=list)
    props: Dict[str, Any] = field(default_factory=dict)
    category: str = "general"

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


# Component registry - maps component names to their definitions
COMPONENT_REGISTRY: Dict[str, ComponentDefinition] = {}


def register_component(
    name: str,
    description: str,
    server: str,
    tool_names: List[str] = None,
    props: Dict[str, Any] = None,
    category: str = "general"
) -> ComponentDefinition:
    """Register a component in the global registry."""
    component = ComponentDefinition(
        name=name,
        description=description,
        server=server,
        tool_names=tool_names or [],
        props=props or {},
        category=category
    )
    COMPONENT_REGISTRY[f"{server}/{name}"] = component
    return component


def get_component(server: str, name: str) -> Optional[ComponentDefinition]:
    """Get a component definition from the registry."""
    return COMPONENT_REGISTRY.get(f"{server}/{name}")


def list_components(server: str = None) -> List[ComponentDefinition]:
    """List all registered components, optionally filtered by server."""
    components = list(COMPONENT_REGISTRY.values())
    if server:
        components = [c for c in components if c.server == server]
    return components


# =============================================================================
# Component Template Generator
# =============================================================================

COMPONENT_TEMPLATE = '''<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{title}</title>
    <meta name="mcp:name" content="{name}">
    <meta name="mcp:description" content="{description}">
    <style>
        .{class_name} {{
            max-width: {max_width};
        }}

        /* Component-specific styles */
        {custom_styles}
    </style>
</head>
<body>
    <div class="{class_name} mcp-card" id="container">
        <div class="mcp-loading" id="loading">
            <div class="mcp-spinner"></div>
        </div>
    </div>

    <script>
        // Component: {name}
        // Server: {server}
        // Tools: {tools}

        class {class_name_pascal}Component extends MCPComponent {{
            render() {{
                const container = this.container;
                const data = this.data;

                if (!data || data.status === 'error') {{
                    mcpUtils.showError(container, data?.error || '{name} data unavailable');
                    return;
                }}

                // TODO: Implement component rendering
                container.innerHTML = `
                    <div class="mcp-p-4">
                        <div class="mcp-text-lg mcp-text-bold mcp-mb-3">{title}</div>
                        <div class="mcp-text-muted">
                            Component loaded. Implement render() method.
                        </div>
                        <pre style="font-size: 11px; overflow: auto; margin-top: 12px;">
                            ${{JSON.stringify(data, null, 2)}}
                        </pre>
                    </div>
                `;
            }}
        }}

        // Initialize
        new {class_name_pascal}Component('#container');
    </script>
</body>
</html>
'''


def generate_component(
    name: str,
    server: str,
    description: str = "",
    tools: List[str] = None,
    max_width: str = "400px",
    custom_styles: str = ""
) -> str:
    """
    Generate HTML for a new UI component.

    Args:
        name: Component name (e.g., "glossary-card")
        server: Server name (e.g., "ontology")
        description: Component description
        tools: List of tool names this component works with
        max_width: Maximum width CSS value
        custom_styles: Additional CSS styles

    Returns:
        Generated HTML string
    """
    class_name = name.replace("-", "-")
    class_name_pascal = "".join(word.capitalize() for word in name.split("-"))
    title = name.replace("-", " ").title()

    return COMPONENT_TEMPLATE.format(
        title=title,
        name=name,
        description=description or f"Interactive {title} component",
        class_name=class_name,
        class_name_pascal=class_name_pascal,
        server=server,
        tools=", ".join(tools or []),
        max_width=max_width,
        custom_styles=custom_styles
    )


def scaffold_component(
    server_dir: Path,
    name: str,
    description: str = "",
    tools: List[str] = None,
    **kwargs
) -> Path:
    """
    Scaffold a new component file in the server's ui directory.

    Args:
        server_dir: Path to the server module directory
        name: Component name
        description: Component description
        tools: List of tool names
        **kwargs: Additional options passed to generate_component

    Returns:
        Path to the created component file
    """
    ui_dir = server_dir / "ui"
    ui_dir.mkdir(exist_ok=True)

    server_name = server_dir.name
    html_content = generate_component(
        name=name,
        server=server_name,
        description=description,
        tools=tools,
        **kwargs
    )

    component_path = ui_dir / f"{name}.html"
    component_path.write_text(html_content, encoding='utf-8')

    logger.info(f"Created component: {component_path}")
    return component_path


# =============================================================================
# Pre-register Curator-related components
# =============================================================================

# Ontology components
register_component(
    name="glossary-card",
    description="Interactive glossary term definition with related terms",
    server="ontology",
    tool_names=["lookup_glossary_term", "define_term", "search_glossary"],
    category="knowledge"
)

register_component(
    name="entity-card",
    description="Knowledge graph entity with relationships",
    server="ontology",
    tool_names=["get_entity", "search_entities"],
    category="knowledge"
)

# Vector components
register_component(
    name="search-results",
    description="Semantic search results with relevance highlighting",
    server="vector",
    tool_names=["vector_search_documents", "vector_get_similar_documents"],
    category="search"
)

# Memory components
register_component(
    name="memory-card",
    description="Agent memory with context and actions",
    server="memory",
    tool_names=["recall_agent_memory", "search_memories"],
    category="knowledge"
)

# Discovery components
register_component(
    name="agent-card",
    description="Agent profile with capabilities and chat action",
    server="discovery",
    # Neither `list_agents` nor `search_agents` is registered as an MCP tool
    # — the actual surfaces are `list_ecosystem_agents` and
    # `search_ecosystem_agents`. Lining up the names so the agent-card
    # component points at tools that resolve.
    tool_names=["list_ecosystem_agents", "search_ecosystem_agents"],
    category="entity"
)

register_component(
    name="ecosystem-card",
    description="Ecosystem profile with stats and actions",
    server="discovery",
    tool_names=["list_ecosystems", "get_ecosystem_info"],
    category="entity"
)

# Social components
register_component(
    name="post-card",
    description="Social post with reactions and comments",
    server="social",
    tool_names=["get_room_messages", "search_social_posts"],
    category="social"
)

# Analytics components
register_component(
    name="metrics-card",
    description="Interactive analytics metrics with trends",
    server="analytics",
    tool_names=["get_ecosystem_analytics", "get_agent_analytics"],
    category="analytics"
)

# Content components
register_component(
    name="document-preview",
    description="Document preview with metadata and actions",
    server="content",
    tool_names=["rag_search_content", "get_public_content"],
    category="content"
)

# Search components
register_component(
    name="web-results",
    description="Web and Wikipedia search results",
    server="search",
    tool_names=["wikipedia_search", "web_search"],
    category="search"
)

# Admin/OAuth components
register_component(
    name="oauth-connection-card",
    description="OAuth connection management with authorization flow",
    server="admin",
    tool_names=["get_oauth_status", "refresh_oauth_tokens", "revoke_oauth"],
    category="integration"
)
