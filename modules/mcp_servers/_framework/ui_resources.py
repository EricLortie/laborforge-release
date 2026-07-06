"""
MCP Framework UI Resources

Implementation of MCP Apps UI resource handling per SEP-1865.
Provides the infrastructure for serving interactive UI resources via the ui:// scheme.

Updated for MCP 2025-11-25 specification with:
- Blob support for binary content (images, PDFs)
- Resource annotations (audience, priority, lastModified)
- Resource size tracking
- Subscription support for change notifications

Features:
- Serves HTML/JS UI components from server's ui/ directory
- Injects MCP Apps SDK for host communication
- Supports postMessage-based bidirectional communication
- Caches resources for performance
- Supports binary blob resources

References:
- https://modelcontextprotocol.io/specification/2025-11-25/server/resources
"""

import base64
import logging
import mimetypes
import os
import re
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Optional, Any

logger = logging.getLogger(__name__)

# Initialize mimetypes
mimetypes.init()

# Binary MIME types that should use blob encoding
BINARY_MIME_TYPES = {
    "image/png", "image/jpeg", "image/gif", "image/webp", "image/svg+xml",
    "image/bmp", "image/ico", "image/tiff",
    "application/pdf",
    "application/zip", "application/gzip", "application/x-tar",
    "application/octet-stream",
    "audio/mpeg", "audio/wav", "audio/ogg",
    "video/mp4", "video/webm", "video/ogg",
    "font/woff", "font/woff2", "font/ttf", "font/otf",
}

# MCP Apps SDK - Injected into all UI components
# This provides the App class for communication with the MCP host
MCP_APPS_SDK = '''
<script>
/**
 * MCP Apps SDK - Communication bridge between UI components and MCP host
 * Implements SEP-1865 MCP Apps Extension
 */
(function() {
  'use strict';

  class MCPApp {
    constructor() {
      this._messageId = 0;
      this._pendingCalls = new Map();
      this._connected = false;
      this._hostOrigin = '*'; // Will be restricted after handshake

      // Event handlers (set by UI component)
      this.ontoolresult = null;
      this.onconnected = null;
      this.onerror = null;

      // Listen for messages from host
      window.addEventListener('message', this._handleMessage.bind(this));
    }

    /**
     * Connect to the MCP host
     * @returns {Promise<void>}
     */
    async connect() {
      return new Promise((resolve, reject) => {
        const timeout = setTimeout(() => {
          reject(new Error('Connection timeout'));
        }, 5000);

        this._sendToHost({
          jsonrpc: '2.0',
          method: 'mcp.app.connect',
          params: { version: '1.0' },
          id: this._nextId()
        });

        const handler = (event) => {
          if (event.data?.method === 'mcp.app.connected') {
            clearTimeout(timeout);
            this._connected = true;
            this._hostOrigin = event.origin;
            window.removeEventListener('message', handler);
            if (this.onconnected) this.onconnected();
            resolve();
          }
        };
        window.addEventListener('message', handler);

        // Auto-resolve if no host (standalone testing)
        setTimeout(() => {
          if (!this._connected) {
            clearTimeout(timeout);
            this._connected = true;
            console.log('[MCP Apps] Running in standalone mode');
            resolve();
          }
        }, 100);
      });
    }

    /**
     * Call a tool on the MCP server
     * @param {Object} params - { name: string, arguments: object }
     * @returns {Promise<any>}
     */
    async callServerTool(params) {
      if (!this._connected) {
        throw new Error('Not connected to MCP host');
      }

      const id = this._nextId();
      return new Promise((resolve, reject) => {
        this._pendingCalls.set(id, { resolve, reject });

        this._sendToHost({
          jsonrpc: '2.0',
          method: 'mcp.tool.call',
          params: params,
          id: id
        });

        // Timeout after 30 seconds
        setTimeout(() => {
          if (this._pendingCalls.has(id)) {
            this._pendingCalls.delete(id);
            reject(new Error('Tool call timeout'));
          }
        }, 30000);
      });
    }

    /**
     * Update the model context with user interaction
     * @param {Object} params - { content: Array<{type: string, text: string}> }
     */
    async updateModelContext(params) {
      this._sendToHost({
        jsonrpc: '2.0',
        method: 'mcp.context.update',
        params: params,
        id: this._nextId()
      });
    }

    /**
     * Request the host to close this UI
     */
    close() {
      this._sendToHost({
        jsonrpc: '2.0',
        method: 'mcp.app.close',
        id: this._nextId()
      });
    }

    /**
     * Set the initial data for the component
     * Called by the framework when rendering
     * @param {Object} data - Tool result data
     */
    setData(data) {
      this._data = data;
      if (this.ontoolresult) {
        this.ontoolresult(data);
      }
    }

    /**
     * Get the current data
     * @returns {Object}
     */
    getData() {
      return this._data || {};
    }

    _nextId() {
      return ++this._messageId;
    }

    _sendToHost(message) {
      if (window.parent !== window) {
        window.parent.postMessage(message, this._hostOrigin);
      }
    }

    _handleMessage(event) {
      const data = event.data;
      if (!data || typeof data !== 'object') return;

      // Handle JSON-RPC responses
      if (data.id && this._pendingCalls.has(data.id)) {
        const { resolve, reject } = this._pendingCalls.get(data.id);
        this._pendingCalls.delete(data.id);

        if (data.error) {
          reject(new Error(data.error.message || 'Unknown error'));
        } else {
          resolve(data.result);
        }
        return;
      }

      // Handle tool results pushed from host
      if (data.method === 'mcp.tool.result') {
        if (this.ontoolresult) {
          this.ontoolresult(data.params);
        }
        return;
      }

      // Handle errors
      if (data.method === 'mcp.error') {
        if (this.onerror) {
          this.onerror(data.params);
        }
        return;
      }
    }
  }

  // Export to global scope
  window.MCPApp = MCPApp;
  window.mcpApp = new MCPApp();
})();
</script>
'''

# Base styles for UI components
MCP_APPS_BASE_STYLES = '''
<style>
  :root {
    --mcp-bg-primary: #ffffff;
    --mcp-bg-secondary: #f5f5f5;
    --mcp-text-primary: #1a1a1a;
    --mcp-text-secondary: #666666;
    --mcp-accent: #0066cc;
    --mcp-accent-hover: #0052a3;
    --mcp-border: #e0e0e0;
    --mcp-success: #22c55e;
    --mcp-warning: #f59e0b;
    --mcp-error: #ef4444;
    --mcp-radius: 8px;
    --mcp-shadow: 0 2px 8px rgba(0,0,0,0.1);
  }

  @media (prefers-color-scheme: dark) {
    :root {
      --mcp-bg-primary: #1a1a1a;
      --mcp-bg-secondary: #2a2a2a;
      --mcp-text-primary: #f0f0f0;
      --mcp-text-secondary: #a0a0a0;
      --mcp-accent: #3b82f6;
      --mcp-accent-hover: #60a5fa;
      --mcp-border: #404040;
    }
  }

  * {
    box-sizing: border-box;
    margin: 0;
    padding: 0;
  }

  body {
    font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, sans-serif;
    font-size: 14px;
    line-height: 1.5;
    color: var(--mcp-text-primary);
    background: var(--mcp-bg-primary);
    padding: 12px;
  }

  .mcp-card {
    background: var(--mcp-bg-secondary);
    border: 1px solid var(--mcp-border);
    border-radius: var(--mcp-radius);
    padding: 16px;
    margin-bottom: 12px;
  }

  .mcp-title {
    font-size: 16px;
    font-weight: 600;
    margin-bottom: 8px;
  }

  .mcp-subtitle {
    font-size: 12px;
    color: var(--mcp-text-secondary);
    margin-bottom: 12px;
  }

  .mcp-button {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    padding: 8px 16px;
    background: var(--mcp-accent);
    color: white;
    border: none;
    border-radius: var(--mcp-radius);
    font-size: 14px;
    cursor: pointer;
    transition: background 0.2s;
  }

  .mcp-button:hover {
    background: var(--mcp-accent-hover);
  }

  .mcp-button-secondary {
    background: transparent;
    color: var(--mcp-accent);
    border: 1px solid var(--mcp-accent);
  }

  .mcp-input {
    width: 100%;
    padding: 8px 12px;
    border: 1px solid var(--mcp-border);
    border-radius: var(--mcp-radius);
    font-size: 14px;
    background: var(--mcp-bg-primary);
    color: var(--mcp-text-primary);
  }

  .mcp-badge {
    display: inline-block;
    padding: 2px 8px;
    background: var(--mcp-accent);
    color: white;
    border-radius: 12px;
    font-size: 12px;
  }

  .mcp-badge-success { background: var(--mcp-success); }
  .mcp-badge-warning { background: var(--mcp-warning); }
  .mcp-badge-error { background: var(--mcp-error); }

  .mcp-list {
    list-style: none;
  }

  .mcp-list-item {
    padding: 12px;
    border-bottom: 1px solid var(--mcp-border);
  }

  .mcp-list-item:last-child {
    border-bottom: none;
  }

  .mcp-loading {
    display: flex;
    align-items: center;
    justify-content: center;
    padding: 24px;
  }

  .mcp-spinner {
    width: 24px;
    height: 24px;
    border: 2px solid var(--mcp-border);
    border-top-color: var(--mcp-accent);
    border-radius: 50%;
    animation: spin 0.8s linear infinite;
  }

  @keyframes spin {
    to { transform: rotate(360deg); }
  }
</style>
'''


class UIResourceManager:
    """
    Manages MCP Apps UI resources for a server.

    Implements SEP-1865 MCP Apps Extension for serving interactive UI components.
    UI components are HTML files that include the MCP Apps SDK for communication
    with the host application.

    Features:
        - Automatic SDK injection into UI components
        - Dark mode support via CSS variables
        - Caching for performance
        - Metadata extraction from HTML files

    Usage:
        # In server module
        ui_manager = UIResourceManager("analytics", Path(__file__).parent / "ui")

        # List available UIs
        resources = ui_manager.list_resources()

        # Read a specific UI
        content = ui_manager.read_resource("ui://analytics/dashboard")

    UI Resource URI Format:
        ui://server-name/component-name

    Example URIs:
        ui://analytics/dashboard
        ui://memory/browser
        ui://ontology/graph-explorer

    HTML Component Structure:
        Components should be self-contained HTML files. The SDK is automatically
        injected, providing the `window.mcpApp` object for host communication:

        ```html
        <!DOCTYPE html>
        <html>
        <head>
            <title>My Component</title>
            <!-- MCP Apps SDK is auto-injected here -->
        </head>
        <body>
            <div id="app"></div>
            <script>
                // Use the injected mcpApp object
                mcpApp.ontoolresult = (data) => {
                    document.getElementById('app').innerHTML = data.content;
                };

                // Call server tools
                mcpApp.callServerTool({
                    name: 'get_details',
                    arguments: { id: '123' }
                }).then(result => console.log(result));

                // Update model context on user interaction
                document.querySelector('button').onclick = () => {
                    mcpApp.updateModelContext({
                        content: [{ type: 'text', text: 'User clicked the button' }]
                    });
                };
            </script>
        </body>
        </html>
        ```
    """

    def __init__(self, server_name: str, ui_dir: Optional[Path] = None):
        """
        Initialize UI resource manager.

        Args:
            server_name: Name of the MCP server (used in URI scheme)
            ui_dir: Directory containing UI files (HTML/CSS/JS)
        """
        self.server_name = server_name
        self.ui_dir = Path(ui_dir) if ui_dir else None
        self._resource_cache: Dict[str, str] = {}
        self._metadata_cache: Dict[str, Dict[str, str]] = {}

    def list_resources(self) -> List[Dict[str, Any]]:
        """
        List available UI resources.

        Returns:
            List of resource definitions in MCP 2025-11-25 format

        Example Response:
            [
                {
                    "uri": "ui://analytics/dashboard",
                    "name": "Analytics Dashboard",
                    "title": "Analytics Dashboard",
                    "description": "Real-time metrics visualization",
                    "mimeType": "text/html",
                    "size": 12345,
                    "annotations": {
                        "audience": ["user", "assistant"],
                        "priority": "normal"
                    }
                }
            ]
        """
        resources = []

        if self.ui_dir and self.ui_dir.exists():
            # Scan for all supported file types
            for file_path in self.ui_dir.iterdir():
                if not file_path.is_file():
                    continue

                component_name = file_path.stem
                uri = f"ui://{self.server_name}/{component_name}"
                extension = file_path.suffix.lower()

                # Determine MIME type
                mime_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"

                # For HTML files, extract metadata
                if extension == ".html":
                    metadata = self._extract_metadata(file_path)
                    name = metadata.get("name", component_name.replace("-", " ").replace("_", " ").title())
                    description = metadata.get("description", f"UI component: {component_name}")
                else:
                    name = component_name.replace("-", " ").replace("_", " ").title()
                    description = f"{extension[1:].upper()} resource: {component_name}"

                # Get file stats for annotations
                try:
                    stat = file_path.stat()
                    size = stat.st_size
                    last_modified = datetime.fromtimestamp(stat.st_mtime).isoformat()
                except Exception:
                    size = None
                    last_modified = None

                resource = {
                    "uri": uri,
                    "name": name,
                    "title": name,  # MCP 2025-11-25
                    "description": description,
                    "mimeType": mime_type,
                }

                # Add size if available
                if size is not None:
                    resource["size"] = size

                # Add annotations (MCP 2025-11-25)
                annotations = {
                    "audience": ["user", "assistant"],
                    "priority": "normal",
                }
                if last_modified:
                    annotations["lastModified"] = last_modified
                resource["annotations"] = annotations

                resources.append(resource)

        return resources

    def _extract_metadata(self, html_file: Path) -> Dict[str, str]:
        """
        Extract metadata from HTML file (title, meta tags).

        Caches results for performance.
        """
        uri = f"ui://{self.server_name}/{html_file.stem}"

        if uri in self._metadata_cache:
            return self._metadata_cache[uri]

        metadata = {}

        try:
            content = html_file.read_text(encoding='utf-8')

            # Extract title
            title_match = re.search(r'<title>([^<]+)</title>', content, re.IGNORECASE)
            if title_match:
                metadata["name"] = title_match.group(1).strip()

            # Extract meta description
            desc_match = re.search(
                r'<meta\s+name=["\']description["\']\s+content=["\']([^"\']+)["\']',
                content,
                re.IGNORECASE
            )
            if desc_match:
                metadata["description"] = desc_match.group(1).strip()

            # Extract custom MCP metadata
            mcp_name_match = re.search(
                r'<meta\s+name=["\']mcp:name["\']\s+content=["\']([^"\']+)["\']',
                content,
                re.IGNORECASE
            )
            if mcp_name_match:
                metadata["name"] = mcp_name_match.group(1).strip()

            mcp_desc_match = re.search(
                r'<meta\s+name=["\']mcp:description["\']\s+content=["\']([^"\']+)["\']',
                content,
                re.IGNORECASE
            )
            if mcp_desc_match:
                metadata["description"] = mcp_desc_match.group(1).strip()

        except Exception as e:
            logger.debug(f"Error extracting metadata from {html_file}: {e}")

        self._metadata_cache[uri] = metadata
        return metadata

    def read_resource(self, uri: str) -> Optional[Dict[str, Any]]:
        """
        Read a UI resource by URI.

        For HTML files, automatically injects the MCP Apps SDK and base styles.
        For binary files (images, PDFs, etc.), returns base64-encoded blob content.

        MCP 2025-11-25 features:
        - text field for text content (HTML, CSS, JS, JSON)
        - blob field for binary content (images, PDFs, etc.)

        Args:
            uri: Resource URI (e.g., "ui://analytics/dashboard")

        Returns:
            Resource content dict or None if not found

        Example Response (text):
            {
                "contents": [
                    {
                        "uri": "ui://analytics/dashboard",
                        "mimeType": "text/html",
                        "text": "<html>...</html>"
                    }
                ]
            }

        Example Response (blob):
            {
                "contents": [
                    {
                        "uri": "ui://analytics/chart",
                        "mimeType": "image/png",
                        "blob": "base64-encoded-data..."
                    }
                ]
            }
        """
        # Check cache first (text resources only)
        if uri in self._resource_cache:
            return {
                "contents": [
                    {
                        "uri": uri,
                        "mimeType": "text/html",
                        "text": self._resource_cache[uri],
                    }
                ]
            }

        # Parse URI
        if not uri.startswith("ui://"):
            logger.warning(f"Invalid UI resource URI: {uri}")
            return None

        parts = uri[5:].split("/", 1)  # Remove "ui://" prefix
        if len(parts) != 2:
            logger.warning(f"Invalid UI resource URI format: {uri}")
            return None

        server_name, component_name = parts

        if server_name != self.server_name:
            logger.warning(f"URI server {server_name} doesn't match {self.server_name}")
            return None

        # Look for the file
        if not self.ui_dir or not self.ui_dir.exists():
            return None

        # Try different extensions
        file_path = None
        for extension in [".html", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".pdf", ".json", ".css", ".js"]:
            candidate = self.ui_dir / f"{component_name}{extension}"
            if candidate.exists():
                file_path = candidate
                break

        # Also try exact match (component_name might include extension)
        if file_path is None:
            candidate = self.ui_dir / component_name
            if candidate.exists():
                file_path = candidate

        if file_path is None:
            return None

        # Determine MIME type
        mime_type = mimetypes.guess_type(str(file_path))[0] or "application/octet-stream"

        try:
            # Handle binary vs text content
            if mime_type in BINARY_MIME_TYPES:
                # Binary content - use blob encoding
                raw_content = file_path.read_bytes()
                blob_content = base64.b64encode(raw_content).decode('ascii')

                return {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": mime_type,
                            "blob": blob_content,
                        }
                    ]
                }
            else:
                # Text content
                raw_content = file_path.read_text(encoding='utf-8')

                # Inject SDK and styles into HTML
                if mime_type == "text/html":
                    content = self._inject_sdk(raw_content)
                    self._resource_cache[uri] = content
                else:
                    content = raw_content

                return {
                    "contents": [
                        {
                            "uri": uri,
                            "mimeType": mime_type,
                            "text": content,
                        }
                    ]
                }
        except Exception as e:
            logger.error(f"Error reading UI resource {uri}: {e}")
            return None

    def _inject_sdk(self, html_content: str) -> str:
        """
        Inject MCP Apps SDK, shared utilities, and base styles into HTML content.

        The SDK is injected:
        - After <head> tag if present
        - At the beginning of the document otherwise

        The SDK provides:
        - window.MCPApp class
        - window.mcpApp singleton instance
        - window.mcpUtils utility functions
        - window.MCPComponent base class
        - Base CSS variables and utility styles
        """
        # Import component utilities
        from modules.mcp_servers._framework.ui_components import (
            MCP_SHARED_UTILS,
            MCP_COMPONENT_STYLES
        )

        injection = MCP_APPS_BASE_STYLES + MCP_COMPONENT_STYLES + MCP_APPS_SDK + MCP_SHARED_UTILS

        # Check if SDK is already present (avoid double injection)
        if 'window.MCPApp' in html_content or 'class MCPApp' in html_content:
            return html_content

        # Try to inject after <head>
        head_match = re.search(r'(<head[^>]*>)', html_content, re.IGNORECASE)
        if head_match:
            insert_pos = head_match.end()
            return html_content[:insert_pos] + injection + html_content[insert_pos:]

        # Try to inject after <!DOCTYPE html>
        doctype_match = re.search(r'(<!DOCTYPE[^>]*>)', html_content, re.IGNORECASE)
        if doctype_match:
            insert_pos = doctype_match.end()
            return html_content[:insert_pos] + '\n<head>' + injection + '</head>\n' + html_content[insert_pos:]

        # Fallback: wrap in full HTML structure
        return f'''<!DOCTYPE html>
<html>
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    {injection}
</head>
<body>
{html_content}
</body>
</html>'''

    def has_resources(self) -> bool:
        """Check if any UI resources are available."""
        return len(self.list_resources()) > 0

    def get_resource_uri(self, component_name: str) -> str:
        """Generate a resource URI for a component name."""
        return f"ui://{self.server_name}/{component_name}"
