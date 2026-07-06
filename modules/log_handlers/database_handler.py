"""
Database Logging Handler

Custom logging handler that writes logs to PostgreSQL instead of files.
Integrates with Python's standard logging module.

This module provides the authoritative context management mechanism
for LaborForge logging via the LoggingContext context manager.

Basic Usage:
    from modules.log_handlers.database_handler import DatabaseHandler

    logger = logging.getLogger(__name__)
    handler = DatabaseHandler()
    logger.addHandler(handler)

Context Management (Preferred Pattern):
    from modules.log_handlers.database_handler import LoggingContext

    # Use LoggingContext for all context-aware logging
    with LoggingContext(
        ecosystem_id=1,
        user_id=123,
        agent_id=456,
        conversation_id=789,
        request_id="req-abc",
    ):
        logger.info("User action")  # Includes all context automatically
        logger.error("Something failed")  # Context propagates to error too

    # Context is automatically cleared when exiting the block

Migration from Deprecated Methods:
    # Old (deprecated):
    logger = MultiTenantLogger("mylogger")
    logger.set_user_context(user_id=123, ecosystem_id=1)
    logger.info("message")

    # New (preferred):
    from modules.log_handlers.database_handler import LoggingContext
    with LoggingContext(user_id=123, ecosystem_id=1):
        logger.info("message")
"""

import atexit
import logging
import os
import queue
import re
import threading
import uuid
from collections import OrderedDict
from datetime import datetime
from typing import Optional, Dict, Any
import time
from sqlalchemy.orm import Session
from sqlalchemy.exc import ProgrammingError, OperationalError, IntegrityError
from modules.database import SessionLocal
from modules.models import LogEntry, DetailedLogContext
from modules.security import sanitize_dict, SanitizationContext


class DatabaseHandler(logging.Handler):
    """
    Custom logging handler that writes logs to PostgreSQL.
    
    Features:
    - Automatic sanitization of sensitive data
    - Multi-tenant isolation (ecosystem_id)
    - Structured context storage
    - Performance metrics tracking
    """
    
    def __init__(self, level=logging.NOTSET):
        super().__init__(level)
        self.ecosystem_id = None
        self.user_id = None
        self.agent_id = None
        self.conversation_id = None
        self.request_id = None
        self.session_id = None
        self.provider = None
        self.model = None
        self.workflow_id = None
        self.task_id = None
        # When the database is mid-reset / not yet migrated, writes to log_entries can fail.
        # Avoid spamming Postgres logs and poisoning transactions by backing off for a bit.
        self._db_disabled_until_epoch: float = 0.0
        self._db_disabled_reason: Optional[str] = None
        # Write-side dedup/throttle. log_entries is append-only for the app role
        # (INSERT-only — UPDATE/DELETE are revoked), so we can't bump a counter on
        # an existing row. Instead we write the FIRST occurrence of a signature per
        # window and drop the rest, carrying the suppressed count forward into the
        # next window's first row. Stops one repeating error from writing thousands
        # of identical rows (observed: a single signature x7,239).
        self._dedup_lock = threading.Lock()
        self._dedup_cache: "OrderedDict[tuple, dict]" = OrderedDict()
        self._dedup_window_s: float = 60.0
        self._dedup_max_keys: int = 2000
        # ---- Async batch writer ------------------------------------------------
        # Move the DB write off the caller's thread: emit() enqueues built rows and
        # a daemon thread batch-inserts them (a cold synchronous write was measured
        # at ~1.7s on prod). Fail-safe: a full queue writes synchronously rather
        # than dropping; the writer restarts per-process after fork() (Celery prefork).
        self._async_max: int = 20000
        self._batch_max: int = 200
        self._async_queue: "queue.Queue" = queue.Queue(maxsize=self._async_max)
        self._writer_thread: Optional[threading.Thread] = None
        self._writer_pid: Optional[int] = None
        self._writer_start_lock = threading.Lock()
        self._overflow_sync_count: int = 0
        try:
            os.register_at_fork(after_in_child=self._after_fork)
        except (AttributeError, RuntimeError):
            pass
        atexit.register(self._flush_on_exit)
    
    def set_context(
        self,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        request_id: Optional[str] = None,
        session_id: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        workflow_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ):
        """Set context for subsequent log entries"""
        if ecosystem_id is not None:
            self.ecosystem_id = ecosystem_id
        if user_id is not None:
            self.user_id = user_id
        if agent_id is not None:
            self.agent_id = agent_id
        if conversation_id is not None:
            self.conversation_id = conversation_id
        if request_id is not None:
            self.request_id = request_id
        if session_id is not None:
            self.session_id = session_id
        if provider is not None:
            self.provider = provider
        if model is not None:
            self.model = model
        if workflow_id is not None:
            self.workflow_id = workflow_id
        if task_id is not None:
            self.task_id = task_id
    
    def clear_context(self):
        """Clear all context"""
        self.ecosystem_id = None
        self.user_id = None
        self.agent_id = None
        self.conversation_id = None
        self.request_id = None
        self.session_id = None
        self.provider = None
        self.model = None
        self.workflow_id = None
        self.task_id = None
    
    # Collapse variable parts (numbers, hex/uuid runs) so near-identical messages
    # share one dedup signature.
    _DEDUP_NORMALIZE = re.compile(r"[0-9a-fA-F]{8,}|\d+")

    def _dedup_should_suppress(self, record: logging.LogRecord, message: str):
        """Return (suppress, note).

        ``suppress`` True -> the caller drops this record (it is counted in-memory).
        ``note`` -> a suffix appended to the FIRST write of a new window when prior
        occurrences were suppressed, so the volume is never lost. Fail-open: any
        error returns (False, "") so a dedup bug can never drop a legitimate log.
        """
        try:
            template = self._DEDUP_NORMALIZE.sub("#", message)[:200]
            sig = (record.name, record.levelno, template)
            now = time.time()
            with self._dedup_lock:
                entry = self._dedup_cache.get(sig)
                if entry is not None and (now - entry["window_start"]) < self._dedup_window_s:
                    entry["suppressed"] += 1
                    self._dedup_cache.move_to_end(sig)
                    return True, ""
                # New window for this signature: write this one; carry forward any
                # count suppressed during the previous window.
                suppressed = entry["suppressed"] if entry is not None else 0
                self._dedup_cache[sig] = {"window_start": now, "suppressed": 0}
                self._dedup_cache.move_to_end(sig)
                while len(self._dedup_cache) > self._dedup_max_keys:
                    self._dedup_cache.popitem(last=False)
                if suppressed:
                    return False, (
                        f" [logging: +{suppressed} identical occurrence(s) suppressed "
                        f"in the last {int(self._dedup_window_s)}s]"
                    )
                return False, ""
        except Exception:
            return False, ""

    def _after_fork(self):
        """Reset writer state in a forked child.

        The writer thread does not survive ``fork()`` and the inherited queue/lock
        may be inconsistent, so we abandon them; the writer lazily restarts on this
        process's next emit. (Celery prefork forks worker children.)
        """
        self._writer_start_lock = threading.Lock()
        self._async_queue = queue.Queue(maxsize=self._async_max)
        self._writer_thread = None
        self._writer_pid = None

    def _ensure_writer(self):
        """Lazily start the background writer for THIS process (fork-safe)."""
        pid = os.getpid()
        t = self._writer_thread
        if t is not None and t.is_alive() and self._writer_pid == pid:
            return
        with self._writer_start_lock:
            t = self._writer_thread
            if t is not None and t.is_alive() and self._writer_pid == pid:
                return
            if self._writer_pid is not None and self._writer_pid != pid:
                # Fork fallback (if register_at_fork didn't run): abandon inherited queue.
                self._async_queue = queue.Queue(maxsize=self._async_max)
            self._writer_pid = pid
            self._writer_thread = threading.Thread(
                target=self._writer_loop, name="db-log-writer", daemon=True
            )
            self._writer_thread.start()

    def _writer_loop(self):
        """Drain the queue in batches and persist them. Must never die."""
        my_pid = self._writer_pid
        while True:
            try:
                if os.getpid() != my_pid:
                    return  # belongs to the pre-fork process
                batch = self._drain_batch()
                if batch:
                    self._persist_items(batch)
            except Exception:
                try:
                    import sys
                    print("db-log-writer recovered from error", file=sys.stderr)
                except Exception:
                    pass
                time.sleep(0.5)

    def _drain_batch(self):
        """Block up to 1s for the first item, then drain up to _batch_max more."""
        items = []
        try:
            items.append(self._async_queue.get(timeout=1.0))
        except queue.Empty:
            return items
        while len(items) < self._batch_max:
            try:
                items.append(self._async_queue.get_nowait())
            except queue.Empty:
                break
        return items

    def _enqueue_or_write(self, log_entry, detailed_log):
        """Queue built rows for the writer; fall back to a synchronous write (never
        drop) if the queue is full or the writer can't run."""
        try:
            self._ensure_writer()
            self._async_queue.put_nowait((log_entry, detailed_log))
        except queue.Full:
            self._overflow_sync_count += 1
            self._persist_items([(log_entry, detailed_log)])
        except Exception:
            # Any writer/queue failure -> synchronous fallback so the log survives.
            self._persist_items([(log_entry, detailed_log)])

    def _persist_items(self, items):
        """Insert a batch of (log_entry, detailed_log|None). Parents before children."""
        if not items:
            return
        if time.time() < self._db_disabled_until_epoch:
            return
        db = SessionLocal()
        try:
            db.add_all([le for le, _ in items])
            db.flush()  # log_entries before detailed_log_context (FK on log_id)
            details = [d for _, d in items if d is not None]
            if details:
                db.add_all(details)
            db.commit()
        except IntegrityError as e:
            db.rollback()
            self._handle_db_error(e)        # 30s backoff if it's an FK violation
            self._persist_individually(items)  # else retry rows one-by-one
        except (ProgrammingError, OperationalError) as e:
            db.rollback()
            self._handle_db_error(e)
        except Exception as e:
            db.rollback()
            try:
                import sys
                print(f"Error writing log batch to database: {e}", file=sys.stderr)
            except Exception:
                pass
        finally:
            db.close()

    def _persist_individually(self, items):
        """Retry a failed batch one row at a time so a single bad row isn't fatal."""
        for le, d in items:
            if time.time() < self._db_disabled_until_epoch:
                return
            db = SessionLocal()
            try:
                db.add(le)
                if d is not None:
                    db.flush()
                    db.add(d)
                db.commit()
            except (ProgrammingError, OperationalError) as e:
                db.rollback()
                self._handle_db_error(e)
            except Exception:
                db.rollback()  # skip this one bad row
            finally:
                db.close()

    def _handle_db_error(self, e):
        """Back off DB logging on table-missing / FK errors (e.g. during reset)."""
        msg = str(e)
        is_missing_table = (
            "relation \"log_entries\" does not exist" in msg
            or ("does not exist" in msg and "log_entries" in msg)
            or "UndefinedTable" in msg
        )
        try:
            import sys
            if is_missing_table:
                self._db_disabled_until_epoch = time.time() + 60.0
                self._db_disabled_reason = "log_entries table not available yet"
                print("Database logging temporarily disabled: log_entries table not available yet", file=sys.stderr)
                return
            if "log_entries_ecosystem_id_fkey" in msg or "violates foreign key constraint" in msg:
                self._db_disabled_until_epoch = time.time() + 30.0
                self._db_disabled_reason = "log_entries FK violation (likely invalid ecosystem_id during reset)"
                print("Database logging temporarily disabled: log_entries FK violation", file=sys.stderr)
                return
            print(f"Error writing log to database: {e}", file=sys.stderr)
        except Exception:
            pass

    def _flush_on_exit(self):
        """Drain remaining queued logs on shutdown (best-effort, bounded to 5s)."""
        try:
            deadline = time.time() + 5.0
            while time.time() < deadline:
                batch = []
                while len(batch) < self._batch_max:
                    try:
                        batch.append(self._async_queue.get_nowait())
                    except queue.Empty:
                        break
                if not batch:
                    break
                self._persist_items(batch)
        except Exception:
            pass

    def emit(self, record: logging.LogRecord):
        """
        Emit a log record to the database.
        
        Args:
            record: LogRecord from Python's logging module
        """
        try:
            # Backoff when DB logging is known to be unavailable (e.g., during reset/migrations)
            now = time.time()
            if now < self._db_disabled_until_epoch:
                return

            # Resolve the message once (needed for the dedup signature) and apply
            # write-side dedup/throttle: drop high-frequency repeats of the same
            # signature within the window (counted, not lost — the suppressed count
            # rides the next window's first row), so a single repeating error can't
            # flood log_entries with thousands of identical rows.
            try:
                message = record.getMessage()
            except Exception:
                message = str(record.msg) if record.msg else ""
            suppress, suppressed_note = self._dedup_should_suppress(record, message)
            if suppress:
                return
            if suppressed_note:
                message = message + suppressed_note

            # No synchronous session here — the DB write is handed to the
            # background batch writer (see _enqueue_or_write / _writer_loop).
            
            try:
                # message resolved + dedup-checked above (before the session)

                json_data = None
                if message.startswith('{') and message.endswith('}'):
                    try:
                        import json
                        json_data = json.loads(message)
                    except (json.JSONDecodeError, ValueError):
                        pass
                
                # Generate unique log ID
                if json_data and 'log_id' in json_data:
                    log_id = json_data['log_id']
                else:
                    log_id = str(uuid.uuid4())
                
                # Extract context from JSON or record
                if json_data:
                    # Use JSON data from MultiTenantLogger
                    category = json_data.get('category', 'system')
                    severity = json_data.get('severity', self._level_to_severity(record.levelno))
                    error_type = json_data.get('error_type')

                    # Auto-extract error_type from exception info if not set and this is an error
                    if not error_type and record.levelno >= logging.ERROR and record.exc_info:
                        exc_type = record.exc_info[0]
                        if exc_type is not None:
                            error_type = exc_type.__name__

                    message_text = json_data.get('message', message)
                    ecosystem_id = json_data.get('ecosystem_id')
                    request_id = json_data.get('request_id')
                    user_id = json_data.get('user_id')
                    agent_id = json_data.get('agent_id')
                    conversation_id = json_data.get('conversation_id')
                    session_id = json_data.get('session_id')
                    provider = json_data.get('provider')
                    model = json_data.get('model')
                    duration_ms = json_data.get('duration_ms')
                    status_code = json_data.get('status_code')
                    tenant_isolated = json_data.get('tenant_isolated', False)
                    # If the log is ERROR+ we always persist details so the UI is actionable,
                    # even if the emitting code didn't explicitly set has_details.
                    has_details = bool(json_data.get('has_details', False)) or record.levelno >= logging.ERROR
                    is_retryable = json_data.get('is_retryable')
                    
                    # Distributed tracing fields
                    trace_id = json_data.get('trace_id')
                    span_id = json_data.get('span_id')
                    parent_span_id = json_data.get('parent_span_id')
                    operation_name = json_data.get('operation_name')
                    
                    # Workflow/Task context
                    workflow_id = json_data.get('workflow_id')
                    task_id = json_data.get('task_id')
                    
                    # LLM token tracking
                    input_tokens = json_data.get('input_tokens')
                    output_tokens = json_data.get('output_tokens')
                    total_tokens = json_data.get('total_tokens')
                    cost = json_data.get('cost')
                    
                    # Tool execution context
                    tool_name = json_data.get('tool_name')
                    tool_input = json_data.get('tool_input')
                    tool_output = json_data.get('tool_output')
                    tool_success = json_data.get('tool_success')
                    
                    # Success flag
                    success = json_data.get('success')
                    
                    # Context is everything else
                    excluded_keys = [
                        'log_id', 'timestamp', 'level', 'message', 'logger', 
                        'category', 'severity', 'error_type', 'ecosystem_id',
                        'request_id', 'user_id', 'agent_id', 'conversation_id',
                        'session_id', 'provider', 'model', 'duration_ms',
                        'status_code', 'tenant_isolated', 'has_details', 'is_retryable',
                        'trace_id', 'span_id', 'parent_span_id', 'operation_name',
                        'workflow_id', 'task_id', 'input_tokens', 'output_tokens',
                        'total_tokens', 'cost', 'tool_name', 'tool_input', 'tool_output',
                        'tool_success', 'success'
                    ]
                    context = {k: v for k, v in json_data.items() if k not in excluded_keys}
                else:
                    # Extract context from record attributes
                    extra = getattr(record, '__dict__', {})
                    
                    # Get category and severity from extra or defaults
                    category = extra.get('category', 'system')
                    severity = extra.get('severity', self._level_to_severity(record.levelno))
                    error_type = extra.get('error_type')

                    # Auto-extract error_type from exception info if not set and this is an error
                    if not error_type and record.levelno >= logging.ERROR and record.exc_info:
                        exc_type = record.exc_info[0]
                        if exc_type is not None:
                            error_type = exc_type.__name__
                    message_text = message
                    ecosystem_id = self.ecosystem_id or extra.get('ecosystem_id')
                    request_id = self.request_id or extra.get('request_id')
                    user_id = self.user_id or extra.get('user_id')
                    agent_id = self.agent_id or extra.get('agent_id')
                    conversation_id = self.conversation_id or extra.get('conversation_id')
                    session_id = self.session_id or extra.get('session_id')
                    provider = self.provider or extra.get('provider')
                    model = self.model or extra.get('model')
                    duration_ms = extra.get('duration_ms')
                    status_code = extra.get('status_code')
                    tenant_isolated = self.ecosystem_id is not None
                    # If the log is ERROR+ we always persist details so the UI is actionable,
                    # even if the emitting code didn't explicitly set exc_info.
                    has_details = record.levelno >= logging.ERROR
                    is_retryable = extra.get('is_retryable')
                    
                    # Distributed tracing fields (try to get from context)
                    trace_id = extra.get('trace_id')
                    span_id = extra.get('span_id')
                    parent_span_id = extra.get('parent_span_id')
                    operation_name = extra.get('operation_name')
                    
                    # If not in extra, try to get from current trace context
                    if trace_id is None or span_id is None:
                        try:
                            from modules.log_handlers.tracing import get_trace_context
                            trace_ctx = get_trace_context()
                            trace_id = trace_id or trace_ctx.get('trace_id')
                            span_id = span_id or trace_ctx.get('span_id')
                            parent_span_id = parent_span_id or trace_ctx.get('parent_span_id')
                        except ImportError:
                            pass
                    
                    # Workflow/Task context (prefer handler context, fallback to extra)
                    workflow_id = self.workflow_id or extra.get('workflow_id')
                    task_id = self.task_id or extra.get('task_id')
                    
                    # LLM token tracking
                    input_tokens = extra.get('input_tokens')
                    output_tokens = extra.get('output_tokens')
                    total_tokens = extra.get('total_tokens')
                    cost = extra.get('cost')
                    
                    # Tool execution context
                    tool_name = extra.get('tool_name')
                    tool_input = extra.get('tool_input')
                    tool_output = extra.get('tool_output')
                    tool_success = extra.get('tool_success')
                    
                    # Success flag
                    success = extra.get('success')
                    
                    # Get context dict (everything in extra that's not standard)
                    excluded_keys = [
                        'name', 'msg', 'args', 'created', 'filename', 'funcName',
                        'levelname', 'levelno', 'lineno', 'module', 'msecs',
                        'message', 'pathname', 'process', 'processName',
                        'relativeCreated', 'thread', 'threadName', 'exc_info',
                        'exc_text', 'stack_info', 'category', 'severity', 'error_type',
                        'trace_id', 'span_id', 'parent_span_id', 'operation_name',
                        'workflow_id', 'task_id', 'input_tokens', 'output_tokens',
                        'total_tokens', 'cost', 'tool_name', 'tool_input', 'tool_output',
                        'tool_success', 'success'
                    ]
                    context = {k: v for k, v in extra.items() if k not in excluded_keys}
                
                # Normalize ecosystem_id: never write 0/negatives (FK to ecosystems).
                if ecosystem_id is not None:
                    try:
                        eco_int = int(ecosystem_id)
                        ecosystem_id = eco_int if eco_int > 0 else None
                    except Exception:
                        ecosystem_id = None
                # Tenant isolation should reflect normalized ecosystem_id.
                tenant_isolated = bool(ecosystem_id)

                # Sanitize message and context
                from modules.security import sanitize_for_logging
                safe_message = sanitize_for_logging(message_text)
                safe_context = sanitize_dict(context, SanitizationContext.LOGGING) if context else None
                
                # Parse timestamp from JSON if available
                if json_data and 'timestamp' in json_data:
                    try:
                        timestamp = datetime.fromisoformat(json_data['timestamp'].replace('Z', '+00:00'))
                    except (ValueError, AttributeError):
                        timestamp = datetime.fromtimestamp(record.created)
                else:
                    timestamp = datetime.fromtimestamp(record.created)
                
                # Determine log scope for multi-tenant isolation
                log_scope = self._determine_log_scope(ecosystem_id, category, record.name)
                
                # Create log entry
                log_entry = LogEntry(
                    log_id=log_id,
                    timestamp=timestamp,
                    level=record.levelno,
                    message=safe_message,
                    logger=record.name,
                    category=category,
                    severity=severity,
                    error_type=error_type,
                    ecosystem_id=ecosystem_id,
                    log_scope=log_scope,  # Multi-tenant isolation
                    tenant_isolated=tenant_isolated,
                    # Distributed tracing
                    trace_id=trace_id,
                    span_id=span_id,
                    parent_span_id=parent_span_id,
                    operation_name=operation_name,
                    # Context IDs
                    request_id=request_id,
                    user_id=user_id,
                    agent_id=agent_id,
                    conversation_id=conversation_id,
                    session_id=session_id,
                    # Workflow/Task
                    workflow_id=workflow_id,
                    task_id=task_id,
                    # LLM context
                    provider=provider,
                    model=model,
                    input_tokens=input_tokens,
                    output_tokens=output_tokens,
                    total_tokens=total_tokens,
                    cost=cost,
                    # Tool execution
                    tool_name=tool_name,
                    tool_input=tool_input,
                    tool_output=tool_output,
                    tool_success=tool_success,
                    # Performance
                    duration_ms=duration_ms,
                    status_code=status_code,
                    # Flags
                    success=success,
                    context=safe_context,
                    has_details=has_details,
                    is_retryable=is_retryable,
                )
                
                detailed_log = None
                
                # If there's detailed context or traceback, store separately
                detailed_context_data = json_data.get('detailed_context') if json_data else extra.get('detailed_context')

                # For ERROR+ logs, always store some detail context to make failures debuggable.
                if record.levelno >= logging.ERROR and not detailed_context_data:
                    detailed_context_data = {
                        "message": safe_message,
                        "logger": record.name,
                        "category": category,
                        "severity": severity,
                        "ecosystem_id": ecosystem_id,
                        "agent_id": agent_id,
                        "conversation_id": conversation_id,
                        "tool_name": tool_name,
                        "context": safe_context or {},
                    }

                if detailed_context_data or record.exc_info:
                    traceback_str = None
                    if record.exc_info:
                        import traceback
                        traceback_str = ''.join(traceback.format_exception(*record.exc_info))
                        # Sanitize traceback
                        from modules.security import sanitize_for_logging
                        traceback_str = sanitize_for_logging(traceback_str)
                    elif record.levelno >= logging.ERROR:
                        # No exc_info provided; store a lightweight stack trace snapshot so debugging isn't blind.
                        import traceback
                        traceback_str = sanitize_for_logging("".join(traceback.format_stack(limit=50)))
                    
                    # Sanitize detailed context
                    safe_detailed_context = sanitize_dict(
                        detailed_context_data, SanitizationContext.LOGGING
                    ) if detailed_context_data else {}
                    
                    detailed_log = DetailedLogContext(
                        log_id=log_id,
                        detailed_context=safe_detailed_context,
                        traceback=traceback_str,
                    )
                    
                    log_entry.has_details = True
                
                # Hand off to the background batch writer instead of a synchronous
                # INSERT+commit on the caller's thread (a cold write was ~1.7s on
                # prod). Fail-safe: a full queue writes synchronously, never drops.
                self._enqueue_or_write(log_entry, detailed_log)
                
            except Exception as e:
                # Building/enqueuing the entry failed (the DB write itself now
                # happens on the writer thread, which owns DB-error backoff).
                # Never propagate logging failures into the caller.
                import sys
                print(f"Error preparing log for database: {e}", file=sys.stderr)
                self.handleError(record)

        except (ProgrammingError, OperationalError, IntegrityError) as e:
            # Defensive: emit() no longer writes to the DB on the caller's thread
            # (the writer thread does), so this rarely fires — but keep the backoff
            # for any stray synchronous-fallback path during reset/migrations.
            msg = str(e)
            is_missing_table = (
                "relation \"log_entries\" does not exist" in msg
                or "does not exist" in msg and "log_entries" in msg
                or "UndefinedTable" in msg
            )
            if is_missing_table:
                # Back off for 60s to avoid log spam while DB is coming up
                self._db_disabled_until_epoch = time.time() + 60.0
                self._db_disabled_reason = "log_entries table not available yet"
                # Fall back to stderr once (avoid emoji for Windows compatibility)
                import sys
                print("Database logging temporarily disabled: log_entries table not available yet", file=sys.stderr)
                return

            # FK violations can happen during reset if a bad ecosystem_id is emitted.
            # Back off briefly to avoid hammering Postgres while the system stabilizes.
            if "log_entries_ecosystem_id_fkey" in msg or "violates foreign key constraint" in msg:
                self._db_disabled_until_epoch = time.time() + 30.0
                self._db_disabled_reason = "log_entries FK violation (likely invalid ecosystem_id during reset)"
                import sys
                print("Database logging temporarily disabled: log_entries FK violation", file=sys.stderr)
                return

            # For other DB errors, fall back (but don't crash the app)
            import sys
            print(f"Error writing log to database: {e}", file=sys.stderr)
            self.handleError(record)

        except Exception as e:
            # Don't let logging errors crash the application
            # Fall back to stderr
            import sys
            print(f"Error writing log to database: {e}", file=sys.stderr)
            self.handleError(record)
    
    def _level_to_severity(self, level: int) -> str:
        """Convert logging level to severity string"""
        if level >= logging.CRITICAL:
            return 'critical'
        elif level >= logging.ERROR:
            return 'high'
        elif level >= logging.WARNING:
            return 'medium'
        else:
            return 'low'
    
    def _determine_log_scope(self, ecosystem_id: Optional[str], category: str, logger: str) -> str:
        """
        Determine the log scope for multi-tenant isolation.
        
        Scopes:
        - 'ecosystem': Ecosystem-specific logs (agent, conversation, tool usage)
        - 'request': Request-scoped system logs (HTTP requests with ecosystem context)
        - 'global': Global system logs (startup, migrations, health checks)
        - 'multi_ecosystem': Cross-ecosystem operations (scheduler, email polling)
        
        Args:
            ecosystem_id: Ecosystem ID if available
            category: Log category
            logger: Logger name
            
        Returns:
            log_scope string
        """
        if ecosystem_id:
            # Has ecosystem context
            if category in ('agent', 'conversation', 'tool', 'user_action', 'chat'):
                return 'ecosystem'
            else:
                return 'request'  # System log with ecosystem context
        else:
            # No ecosystem context
            if category in ('startup', 'shutdown', 'migration', 'health', 'database') or \
               logger in ('startup', 'shutdown', 'alembic', 'database'):
                return 'global'
            else:
                return 'multi_ecosystem'  # Scheduler, email, cross-ecosystem ops


# Context manager for setting logging context
class LoggingContext:
    """
    Context manager for setting logging context.

    Usage:
        with LoggingContext(ecosystem_id=1, user_id=123):
            logger.info("User action")  # Will include ecosystem_id and user_id

        # For workflow execution
        with LoggingContext(
            ecosystem_id=eco_id,
            workflow_id=str(workflow.id),
            task_id=str(execution.id)
        ):
            logger.info("Workflow step")  # Includes workflow context
    """

    def __init__(
        self,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        request_id: Optional[str] = None,
        session_id: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        workflow_id: Optional[str] = None,
        task_id: Optional[str] = None,
    ):
        self.context = {
            'ecosystem_id': ecosystem_id,
            'user_id': user_id,
            'agent_id': agent_id,
            'conversation_id': conversation_id,
            'request_id': request_id,
            'session_id': session_id,
            'provider': provider,
            'model': model,
            'workflow_id': workflow_id,
            'task_id': task_id,
        }
        self.handlers = []
    
    def __enter__(self):
        # Find all DatabaseHandler instances and set context
        import logging
        root_logger = logging.getLogger()
        for handler in root_logger.handlers:
            if isinstance(handler, DatabaseHandler):
                handler.set_context(**self.context)
                self.handlers.append(handler)
        return self
    
    def __exit__(self, exc_type, exc_val, exc_tb):
        # Clear context from all handlers
        for handler in self.handlers:
            handler.clear_context()
        return False


class TracedLoggingContext:
    """
    Combined context manager for logging context AND distributed tracing.

    This ensures that both LoggingContext (ecosystem_id, agent_id, etc.)
    and distributed tracing (trace_id, span_id) are set together for
    all logs within the context.

    Usage:
        with TracedLoggingContext(
            operation_name="process_document",
            ecosystem_id=1,
            agent_id=5,
            conversation_id=123,
        ):
            logger.info("Processing...")  # Has ecosystem_id AND trace_id
            # Nested operations inherit trace context
            do_work()

    This is the preferred way to set context for any operation that should
    have full telemetry (both relational IDs and distributed tracing).
    """

    def __init__(
        self,
        operation_name: str,
        ecosystem_id: Optional[int] = None,
        user_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        request_id: Optional[str] = None,
        session_id: Optional[str] = None,
        provider: Optional[str] = None,
        model: Optional[str] = None,
        workflow_id: Optional[str] = None,
        task_id: Optional[str] = None,
        trace_attributes: Optional[Dict[str, Any]] = None,
    ):
        self.operation_name = operation_name
        self.logging_context_kwargs = {
            'ecosystem_id': ecosystem_id,
            'user_id': user_id,
            'agent_id': agent_id,
            'conversation_id': conversation_id,
            'request_id': request_id,
            'session_id': session_id,
            'provider': provider,
            'model': model,
            'workflow_id': workflow_id,
            'task_id': task_id,
        }
        self.trace_attributes = trace_attributes or {}

        # Add logging context fields to trace attributes
        for key, value in self.logging_context_kwargs.items():
            if value is not None and key not in self.trace_attributes:
                self.trace_attributes[key] = value

        self._logging_context = None
        self._trace_span = None

    def __enter__(self):
        # Set up logging context first
        self._logging_context = LoggingContext(**self.logging_context_kwargs)
        self._logging_context.__enter__()

        # Set up distributed tracing span
        try:
            from modules.log_handlers.tracing import create_span
            self._trace_span = create_span(
                operation_name=self.operation_name,
                attributes=self.trace_attributes
            )
            self._trace_span.__enter__()
        except Exception:
            # Tracing is optional; don't fail if it can't be set up
            self._trace_span = None

        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        # Clean up trace span first (inner context)
        if self._trace_span is not None:
            try:
                self._trace_span.__exit__(exc_type, exc_val, exc_tb)
            except Exception:
                pass

        # Then clean up logging context (outer context)
        if self._logging_context is not None:
            try:
                self._logging_context.__exit__(exc_type, exc_val, exc_tb)
            except Exception:
                pass

        return False

    def set_attribute(self, key: str, value: Any):
        """Set an attribute on the trace span (if active)."""
        if self._trace_span is not None:
            self._trace_span.set_attribute(key, value)


# Convenience function to get or create database handler
_db_handler = None


def get_database_handler() -> DatabaseHandler:
    """Get the global database handler instance"""
    global _db_handler
    if _db_handler is None:
        _db_handler = DatabaseHandler()
    return _db_handler


def setup_database_logging(level=logging.INFO):
    """
    Setup database logging for the application.
    
    Call this once at application startup.
    
    Args:
        level: Minimum logging level to capture
    """
    import logging
    
    # Get root logger
    root_logger = logging.getLogger()
    
    # Check if database handler already exists
    for handler in root_logger.handlers:
        if isinstance(handler, DatabaseHandler):
            return handler
    
    # Create and add database handler
    handler = DatabaseHandler(level=level)
    root_logger.addHandler(handler)
    
    return handler

