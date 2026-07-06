"""
Auditable Mixin for Workflow Nodes

Provides audit trail capabilities for tracking node operations.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional, TYPE_CHECKING

from .base import NodeMixin

if TYPE_CHECKING:
    from modules.workflows.state import WorkflowState

logger = logging.getLogger(__name__)


class AuditableMixin(NodeMixin):
    """
    Mixin that provides audit trail capabilities for workflow nodes.

    Creates audit log entries for node operations with configurable
    detail levels and persistence options.

    Configuration (under 'audit' namespace):
        enabled: bool = True
            Whether auditing is enabled for this node

        include_input: bool = False
            Whether to include input data in audit log (may contain sensitive data)

        include_output: bool = False
            Whether to include output data in audit log

        category: str = "workflow"
            Category for grouping audit entries

        persist_to_db: bool = True
            Whether to persist audit entries to database

        log_level: str = "info"
            Log level for audit messages: "debug", "info", "warning"

        redact_fields: List[str] = ["password", "secret", "token", "api_key"]
            Fields to redact from audit logs

    Usage:
        class MyNode(WorkflowNode, AuditableMixin):
            async def execute(self, state):
                # Start audit trail
                audit_id = await self._audit_start(state, "process_data")

                try:
                    result = await self._process(state)
                    await self._audit_complete(audit_id, result)
                    return {"state": {"result": result}}
                except Exception as e:
                    await self._audit_error(audit_id, e)
                    raise

    Audit entries include:
        - Unique audit ID
        - Timestamp
        - Operation name
        - Node ID and type
        - Workflow and execution context
        - Duration
        - Status (started, completed, failed)
        - Optional input/output data
    """

    CONFIG_NAMESPACE = "audit"

    # Fields to redact by default
    DEFAULT_REDACT_FIELDS = [
        "password",
        "secret",
        "token",
        "api_key",
        "apikey",
        "access_token",
        "refresh_token",
        "private_key",
        "credentials",
        "auth",
    ]

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._audit_entries: Dict[str, dict] = {}

    async def _audit_start(
        self,
        state: "WorkflowState",
        operation: str,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> str:
        """
        Start an audit trail entry for an operation.

        Args:
            state: Current workflow state
            operation: Name of the operation being performed
            metadata: Optional additional metadata

        Returns:
            Audit ID for tracking this operation
        """
        if not self._get_mixin_config_bool("enabled", True):
            return ""

        audit_id = str(uuid.uuid4())
        timestamp = datetime.now(timezone.utc)

        entry = {
            "audit_id": audit_id,
            "operation": operation,
            "status": "started",
            "started_at": timestamp.isoformat(),
            "node_id": getattr(self, 'node_id', 'unknown'),
            "node_type": getattr(self, 'node_type', 'unknown'),
            "workflow_id": getattr(state, 'workflow_id', None),
            "execution_id": getattr(state, 'execution_id', None),
            "ecosystem_id": getattr(state, 'ecosystem_id', None),
            "category": self._get_mixin_config("category", "workflow"),
            "metadata": metadata or {},
        }

        # Include input if configured
        if self._get_mixin_config_bool("include_input", False):
            if hasattr(state, 'state') and isinstance(state.state, dict):
                entry["input_data"] = self._redact_sensitive(dict(state.state))

        # Store entry for completion
        self._audit_entries[audit_id] = {
            "entry": entry,
            "start_time": timestamp,
        }

        # Log the start
        self._log_audit(entry)

        # Persist to database if configured
        if self._get_mixin_config_bool("persist_to_db", True):
            await self._persist_audit_entry(entry)

        return audit_id

    async def _audit_complete(
        self,
        audit_id: str,
        result: Any = None,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Complete an audit trail entry.

        Args:
            audit_id: Audit ID from _audit_start
            result: Operation result (included if include_output is True)
            metadata: Optional additional metadata
        """
        if not audit_id or audit_id not in self._audit_entries:
            return

        stored = self._audit_entries.pop(audit_id)
        entry = stored["entry"]
        start_time = stored["start_time"]

        end_time = datetime.now(timezone.utc)
        duration_ms = int((end_time - start_time).total_seconds() * 1000)

        entry.update({
            "status": "completed",
            "completed_at": end_time.isoformat(),
            "duration_ms": duration_ms,
        })

        if metadata:
            entry["metadata"].update(metadata)

        # Include output if configured
        if self._get_mixin_config_bool("include_output", False) and result is not None:
            entry["output_data"] = self._redact_sensitive(
                result if isinstance(result, dict) else {"result": result}
            )

        # Log completion
        self._log_audit(entry)

        # Persist update
        if self._get_mixin_config_bool("persist_to_db", True):
            await self._persist_audit_entry(entry)

    async def _audit_error(
        self,
        audit_id: str,
        error: Exception,
        metadata: Optional[Dict[str, Any]] = None,
    ) -> None:
        """
        Record an error in the audit trail.

        Args:
            audit_id: Audit ID from _audit_start
            error: The exception that occurred
            metadata: Optional additional metadata
        """
        if not audit_id or audit_id not in self._audit_entries:
            return

        stored = self._audit_entries.pop(audit_id)
        entry = stored["entry"]
        start_time = stored["start_time"]

        end_time = datetime.now(timezone.utc)
        duration_ms = int((end_time - start_time).total_seconds() * 1000)

        entry.update({
            "status": "failed",
            "failed_at": end_time.isoformat(),
            "duration_ms": duration_ms,
            "error": {
                "type": type(error).__name__,
                "message": str(error),
            },
        })

        if metadata:
            entry["metadata"].update(metadata)

        # Log error
        self._log_audit(entry, level="error")

        # Persist error
        if self._get_mixin_config_bool("persist_to_db", True):
            await self._persist_audit_entry(entry)

    def _redact_sensitive(self, data: Dict[str, Any]) -> Dict[str, Any]:
        """
        Redact sensitive fields from data.

        Args:
            data: Data dictionary

        Returns:
            Data with sensitive fields redacted
        """
        if not isinstance(data, dict):
            return data

        redact_fields = self._get_mixin_config_list(
            "redact_fields",
            self.DEFAULT_REDACT_FIELDS
        )

        result = {}
        for key, value in data.items():
            key_lower = key.lower()

            # Check if field should be redacted
            should_redact = any(
                field.lower() in key_lower
                for field in redact_fields
            )

            if should_redact:
                result[key] = "[REDACTED]"
            elif isinstance(value, dict):
                result[key] = self._redact_sensitive(value)
            elif isinstance(value, list):
                result[key] = [
                    self._redact_sensitive(item) if isinstance(item, dict) else item
                    for item in value
                ]
            else:
                result[key] = value

        return result

    def _log_audit(self, entry: dict, level: Optional[str] = None) -> None:
        """
        Log an audit entry.

        Args:
            entry: Audit entry dictionary
            level: Override log level
        """
        log_level = level or self._get_mixin_config("log_level", "info")

        message = (
            f"[AUDIT] {entry['operation']} - {entry['status']} "
            f"(node={entry['node_id']}, workflow={entry['workflow_id']}, "
            f"execution={entry['execution_id']})"
        )

        if "duration_ms" in entry:
            message += f" duration={entry['duration_ms']}ms"

        if "error" in entry:
            message += f" error={entry['error']['type']}: {entry['error']['message']}"

        self._log_mixin(log_level, message)

    async def _persist_audit_entry(self, entry: dict) -> None:
        """
        Persist audit entry to database.

        Args:
            entry: Audit entry dictionary
        """
        try:
            from modules.database import SessionLocal
            from modules.models import LogEntry

            db = SessionLocal()
            try:
                # Align with _models_core.LogEntry (log_id, timestamp, numeric level, context JSON)
                log_entry = LogEntry(
                    log_id=str(uuid.uuid4()),
                    timestamp=datetime.now(timezone.utc),
                    level=logging.INFO,
                    message=f"{entry['operation']} - {entry['status']}",
                    logger="workflow.auditable_mixin",
                    category=entry.get("category", "workflow"),
                    ecosystem_id=entry.get("ecosystem_id"),
                    workflow_id=str(entry["workflow_id"])
                    if entry.get("workflow_id") is not None
                    else None,
                    task_id=str(entry["execution_id"])
                    if entry.get("execution_id") is not None
                    else None,
                    log_scope="ecosystem" if entry.get("ecosystem_id") else "request",
                    tenant_isolated=bool(entry.get("ecosystem_id")),
                    has_details=entry.get("error") is not None,
                    context={
                        "audit_id": entry["audit_id"],
                        "node_id": entry["node_id"],
                        "node_type": entry["node_type"],
                        "workflow_id": entry["workflow_id"],
                        "execution_id": entry["execution_id"],
                        "operation": entry["operation"],
                        "status": entry["status"],
                        "duration_ms": entry.get("duration_ms"),
                        "error": entry.get("error"),
                    },
                )
                db.add(log_entry)
                db.commit()
            finally:
                db.close()
        except Exception as e:
            # Don't fail the operation if audit logging fails
            self._log_mixin("warning", f"Failed to persist audit entry: {e}")

    async def _get_audit_history(
        self,
        workflow_id: Optional[int] = None,
        execution_id: Optional[int] = None,
        limit: int = 100,
    ) -> list:
        """
        Retrieve audit history for a workflow or execution.

        Args:
            workflow_id: Filter by workflow ID
            execution_id: Filter by execution ID
            limit: Maximum entries to return

        Returns:
            List of audit entries
        """
        try:
            from modules.database import SessionLocal
            from modules.models import LogEntry

            db = SessionLocal()
            try:
                query = db.query(LogEntry).filter(
                    LogEntry.category == self._get_mixin_config("category", "workflow"),
                )

                if workflow_id is not None:
                    query = query.filter(LogEntry.workflow_id == str(workflow_id))

                if execution_id is not None:
                    query = query.filter(LogEntry.task_id == str(execution_id))

                entries = query.order_by(LogEntry.timestamp.desc()).limit(limit).all()

                return [
                    {
                        "id": e.id,
                        "log_id": e.log_id,
                        "timestamp": e.timestamp.isoformat() if e.timestamp else None,
                        "message": e.message,
                        **(e.context or {}),
                    }
                    for e in entries
                ]
            finally:
                db.close()
        except Exception as e:
            self._log_mixin("warning", f"Failed to retrieve audit history: {e}")
            return []
