"""
Database Logging Module

Provides database-backed structured logging and distributed tracing for LaborForge.
"""

from .database_handler import (
    DatabaseHandler,
    LoggingContext,
    TracedLoggingContext,
    get_database_handler,
    setup_database_logging,
)

from .tracing import (
    create_trace,
    create_span,
    get_current_trace_id,
    get_current_span_id,
    get_trace_context,
    inject_trace_context,
    extract_trace_context,
    trace_operation,
    Span,
)

__all__ = [
    'DatabaseHandler',
    'LoggingContext',
    'TracedLoggingContext',
    'get_database_handler',
    'setup_database_logging',
    'create_trace',
    'create_span',
    'get_current_trace_id',
    'get_current_span_id',
    'get_trace_context',
    'inject_trace_context',
    'extract_trace_context',
    'trace_operation',
    'Span',
]
