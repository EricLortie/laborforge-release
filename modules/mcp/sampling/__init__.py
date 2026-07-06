"""
MCP Sampling Package

Implements the Sampling feature for MCP 2025-11-25 specification.
Enables servers to request LLM completions from the client.

This is a client-side feature where the server can request the client
to perform an LLM completion and return the result. Useful for:
- Agent-assisted tool execution
- Context-aware processing
- Multi-step reasoning

Usage:
    from modules.mcp.sampling import SamplingHandler

    handler = SamplingHandler.get_default()

    # Request a completion
    result = await handler.create_message(
        messages=[
            {"role": "user", "content": "Summarize: ..."}
        ],
        model_preferences={
            "costPriority": 0.5,
            "speedPriority": 0.8,
        },
        max_tokens=1000,
    )

References:
- https://modelcontextprotocol.io/specification/2025-11-25/client/sampling
"""

from modules.mcp.sampling.handler import SamplingHandler, get_sampling_handler

__all__ = [
    "SamplingHandler",
    "get_sampling_handler",
]
