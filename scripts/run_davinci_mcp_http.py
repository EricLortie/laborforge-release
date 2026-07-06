#!/usr/bin/env python
"""
Run the DaVinci Resolve MCP server with HTTP/SSE transport.

This exposes the MCP server at http://localhost:8888/mcp
Docker containers connect via http://host.docker.internal:8888/mcp
"""

import os
import sys
import argparse
import logging

# Get the resolve MCP base directory
resolve_mcp_base = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "external", "davinci-resolve-mcp"
)
resolve_mcp_src = os.path.join(resolve_mcp_base, "src")

# Add both the base and src directories to path
sys.path.insert(0, resolve_mcp_base)
sys.path.insert(0, resolve_mcp_src)

# Change to the src directory so relative imports work
os.chdir(resolve_mcp_src)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("davinci-mcp-http")


class HostHeaderMiddleware:
    """Middleware to normalize Host header for Docker connections."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] == "http":
            # Normalize host.docker.internal to localhost
            headers = dict(scope.get("headers", []))
            host = headers.get(b"host", b"").decode()
            if "host.docker.internal" in host:
                # Replace the host header with localhost
                new_headers = [
                    (b"host", b"localhost:8888") if k == b"host" else (k, v)
                    for k, v in scope.get("headers", [])
                ]
                scope = dict(scope)
                scope["headers"] = new_headers

        await self.app(scope, receive, send)


def main():
    parser = argparse.ArgumentParser(
        description="Run DaVinci Resolve MCP server with HTTP transport"
    )
    parser.add_argument("--port", type=int, default=8888, help="Port (default: 8888)")
    parser.add_argument("--host", default="0.0.0.0", help="Host (default: 0.0.0.0)")
    args = parser.parse_args()

    logger.info(f"Starting DaVinci Resolve MCP server on {args.host}:{args.port}")
    logger.info(f"MCP endpoint: http://localhost:{args.port}/mcp")
    logger.info(f"Docker endpoint: http://host.docker.internal:{args.port}/mcp")
    logger.info(f"Working directory: {os.getcwd()}")

    # Import the resolve MCP server module
    try:
        from resolve_mcp_server import mcp
        logger.info("DaVinci Resolve MCP server module loaded successfully")
    except ImportError as e:
        logger.error(f"Failed to import resolve_mcp_server: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    # Get the streamable HTTP app
    try:
        app = mcp.streamable_http_app()
        # Wrap with middleware to handle Docker host header
        app = HostHeaderMiddleware(app)
        logger.info("Created streamable HTTP app with Docker host support")
    except Exception as e:
        logger.error(f"Failed to create HTTP app: {e}")
        import traceback
        traceback.print_exc()
        sys.exit(1)

    # Run with uvicorn
    import uvicorn
    uvicorn.run(app, host=args.host, port=args.port)


if __name__ == "__main__":
    main()
