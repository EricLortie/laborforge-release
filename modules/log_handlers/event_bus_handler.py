"""
Event Bus Error Handler - Pipes ERROR and CRITICAL logs to monitoring WebSocket.

This handler emits error-level logs to the monitoring event bus so they appear
in real-time on the /monitoring page, alongside task/workflow/agent errors.
"""

import logging
import traceback
import asyncio
from datetime import datetime, timezone
from typing import Dict, Any, Optional

logger = logging.getLogger(__name__)


class EventBusErrorHandler(logging.Handler):
    """
    Logging handler that emits ERROR and CRITICAL logs to monitoring event bus.
    
    This enables real-time error visibility in the /monitoring page without
    needing to switch to the /logging page for queries.
    
    Features:
    - Only emits ERROR (40) and CRITICAL (50) level logs
    - Includes exception info and traceback when available
    - Extracts ecosystem_id and agent_id from log record extras
    - Rate-limited to prevent overwhelming the event bus
    - Non-blocking (uses asyncio.create_task)
    """
    
    def __init__(self):
        super().__init__()
        self.last_emit_time: Dict[str, float] = {}
        self.rate_limit_seconds = 1.0  # Max 1 error per (logger, level, exc_type) per second
        # Reference to the main asyncio loop. Background threads with no running
        # loop of their own (e.g. the OpenTelemetry OTLP exporter's gRPC thread)
        # hand their publishes to this loop via run_coroutine_threadsafe. It is
        # captured lazily the first time emit() runs on a loop thread (see
        # _emit_to_event_bus); attempted here too in case the handler happens to
        # be constructed inside a running loop.
        self._main_loop: Optional[asyncio.AbstractEventLoop] = None
        try:
            self._main_loop = asyncio.get_running_loop()
        except RuntimeError:
            pass

    def _get_rate_limit_key(self, record: logging.LogRecord) -> str:
        """Build a rate limit key that distinguishes different error types."""
        exc_type = ""
        if record.exc_info and record.exc_info[0]:
            exc_type = record.exc_info[0].__name__
        # Use (logger, level, exc_type) to avoid incorrectly deduplicating different errors
        return f"{record.name}:{record.levelno}:{exc_type}"

    def emit(self, record: logging.LogRecord):
        """
        Emit log record to event bus if WARNING, ERROR, or CRITICAL.

        Args:
            record: The log record to potentially emit
        """
        # WARNING (30), ERROR (40), and CRITICAL (50)
        if record.levelno < logging.WARNING:
            return

        try:
            # Rate limit per (logger, level, exc_type) to prevent spam while
            # still allowing different error types through
            import time
            now = time.time()
            rate_key = self._get_rate_limit_key(record)

            if rate_key in self.last_emit_time:
                if now - self.last_emit_time[rate_key] < self.rate_limit_seconds:
                    # Skip, too frequent for this specific error type
                    return

            self.last_emit_time[rate_key] = now
            
            # Build event data
            event_data = self._build_event_data(record)
            
            # Extract ecosystem/agent context if available
            ecosystem_id = getattr(record, 'ecosystem_id', None)
            agent_id = getattr(record, 'agent_id', None)
            
            # Determine event type
            from modules.monitoring.event_bus import MonitoringEventType
            
            if record.levelno >= logging.CRITICAL:
                event_type = MonitoringEventType.LOG_CRITICAL
            elif record.levelno >= logging.ERROR:
                event_type = MonitoringEventType.LOG_ERROR
            elif record.levelno >= logging.WARNING:
                event_type = MonitoringEventType.LOG_WARNING
            else:
                # Shouldn't happen given the check above, but be safe
                return
            
            # Emit to event bus (non-blocking)
            self._emit_to_event_bus(
                event_type=event_type,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                data=event_data
            )
            
        except Exception as e:
            # Don't let handler errors break logging
            # Use handleError to log the exception through normal channels
            self.handleError(record)
    
    def _build_event_data(self, record: logging.LogRecord) -> Dict[str, Any]:
        """
        Build event data dictionary from log record.
        
        Args:
            record: The log record
            
        Returns:
            Dictionary with structured event data
        """
        event_data = {
            "logger": record.name,
            "level": record.levelname,
            "message": record.getMessage(),
            "pathname": record.pathname,
            "filename": record.filename,
            "lineno": record.lineno,
            "funcName": record.funcName,
            "timestamp": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
        }
        
        # Add exception info if available
        if record.exc_info:
            exc_type, exc_value, exc_tb = record.exc_info
            
            event_data["exc_info"] = {
                "type": exc_type.__name__ if exc_type else None,
                "message": str(exc_value) if exc_value else None,
                "traceback": self._format_traceback(exc_type, exc_value, exc_tb) if exc_tb else None,
            }
        
        # Add stack info if available (Python 3.2+)
        if hasattr(record, 'stack_info') and record.stack_info:
            event_data["stack_info"] = record.stack_info
        
        # Add process/thread info
        event_data["process"] = record.process
        event_data["thread"] = record.thread
        event_data["threadName"] = record.threadName
        
        # Add any custom attributes from extras
        # Common extras: ecosystem_id, agent_id, conversation_id, task_id
        for attr in ['ecosystem_id', 'agent_id', 'conversation_id', 'task_id', 
                     'user_id', 'request_id', 'category']:
            if hasattr(record, attr):
                event_data[attr] = getattr(record, attr)
        
        return event_data
    
    def _format_traceback(
        self, 
        exc_type: Optional[type], 
        exc_value: Optional[BaseException], 
        exc_tb: Optional[Any]
    ) -> Optional[str]:
        """
        Format exception traceback, truncated to max 50 lines.
        
        Args:
            exc_type: Exception type
            exc_value: Exception instance
            exc_tb: Traceback object
            
        Returns:
            Formatted traceback string (max 50 lines) or None
        """
        if not exc_tb:
            return None
        
        try:
            # Format full traceback
            tb_lines = traceback.format_exception(exc_type, exc_value, exc_tb)
            
            # Truncate to 50 lines to prevent huge payloads
            MAX_LINES = 50
            if len(tb_lines) > MAX_LINES:
                tb_lines = tb_lines[:MAX_LINES]
                tb_lines.append(f"\n... (traceback truncated, {len(tb_lines) - MAX_LINES} more lines)\n")
            
            return ''.join(tb_lines)
        except Exception:
            return "(Failed to format traceback)"
    
    def _emit_to_event_bus(
        self,
        event_type: 'MonitoringEventType',
        ecosystem_id: Optional[int],
        agent_id: Optional[int],
        data: Dict[str, Any]
    ):
        """
        Emit event to monitoring event bus (non-blocking).

        Schedules ``event_bus.publish`` without blocking the logging call,
        working from both loop threads and threads that have no running loop.

        Args:
            event_type: Type of monitoring event
            ecosystem_id: Optional ecosystem context
            agent_id: Optional agent context
            data: Event data dictionary
        """
        try:
            from modules.monitoring.event_bus import event_bus, MonitoringEvent

            event = MonitoringEvent(
                event_type=event_type,
                ecosystem_id=ecosystem_id,
                agent_id=agent_id,
                data=data
            )

            try:
                loop = asyncio.get_running_loop()
            except RuntimeError:
                loop = None

            if loop is not None:
                # On a loop thread: remember it so cross-thread emits have
                # somewhere to schedule, then publish directly (non-blocking).
                self._main_loop = loop
                loop.create_task(event_bus.publish(event))
                return

            # No running loop in THIS thread — e.g. the OpenTelemetry OTLP
            # exporter's gRPC thread, or synchronous startup code. Hand the
            # coroutine to the captured main loop if it's alive.
            #
            # The previous implementation called asyncio.new_event_loop() +
            # set_event_loop() and then asyncio.create_task(); but create_task
            # needs a *running* loop, so it raised "no running event loop" for
            # every WARNING+ logged off-loop — silently dropping the monitoring
            # event AND printing a stderr line each time (a flood whenever the
            # OTLP exporter could not reach Phoenix).
            main_loop = self._main_loop
            if main_loop is not None and main_loop.is_running():
                asyncio.run_coroutine_threadsafe(event_bus.publish(event), main_loop)
                return

            # No loop available to run the publish. Drop the monitoring mirror
            # for this record rather than crash the logging call — the record is
            # still delivered by the console/DB handlers; only the live
            # /monitoring stream misses this one entry.
            return

        except Exception as e:
            # Never let a monitoring-mirror failure break logging. This path is
            # now only reachable on genuinely unexpected errors (the routine
            # off-loop case is handled above), so it no longer floods stderr.
            import sys
            print(
                f"EventBusErrorHandler: Failed to emit to event bus: {e}",
                file=sys.stderr
            )

