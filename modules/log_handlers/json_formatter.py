# modules/logging/json_formatter.py
"""
JSON Formatter for structured logging.

Context Management:
    For new code, prefer using LoggingContext from database_handler::

        from modules.log_handlers.database_handler import LoggingContext

        with LoggingContext(
            ecosystem_id=eco_id,
            user_id=user_id,
            agent_id=agent_id
        ):
            logger.info("Message with full context")

    The set_log_context() function is retained for backward compatibility
    and for cases where context managers aren't practical (e.g., middleware).
"""
import json
import logging
from datetime import datetime, timezone
from typing import Dict, Any
from contextvars import ContextVar

# Context propagation; set these at request entry, agent, tools.
# Note: For new code, prefer LoggingContext from database_handler.py
CTX: Dict[str, ContextVar] = {
    "request_id": ContextVar("request_id", default=None),
    "ecosystem_id": ContextVar("ecosystem_id", default=None),
    "tenant_id": ContextVar("tenant_id", default=None),
    "ecosystem_name": ContextVar("ecosystem_name", default=None),
    "agent_id": ContextVar("agent_id", default=None),
    "conversation_id": ContextVar("conversation_id", default=None),
    "session_id": ContextVar("session_id", default=None),
    "provider": ContextVar("provider", default=None),
    "model": ContextVar("model", default=None),
}

REDACT_KEYS = {"api_key", "authorization", "password", "secret", "token", "cookie", "set-cookie"}


def set_log_context(**kwargs):
    """Set logging context via ContextVars.

    For new code, prefer LoggingContext from database_handler::

        from modules.log_handlers.database_handler import LoggingContext
        with LoggingContext(ecosystem_id=1, user_id=123):
            logger.info("...")

    This function is retained for backward compatibility and cases where
    the context manager pattern isn't practical (e.g., middleware).
    """
    for k, v in kwargs.items():
        if k in CTX:
            CTX[k].set(v)

def _sanitize(v):
    if isinstance(v, dict):
        return {k: ("[REDACTED]" if k.lower() in REDACT_KEYS else _sanitize(val)) for k, val in v.items()}
    if isinstance(v, (list, tuple)):
        return [_sanitize(x) for x in v]
    return v

class ContextFilter(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        for k, var in CTX.items():
            val = var.get()
            if val is not None: setattr(record, k, val)
        return True

class JsonFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        payload = {
            "ts": datetime.fromtimestamp(record.created, timezone.utc).isoformat().replace('+00:00', 'Z'),
            "lvl": record.levelno,
            "logger": record.name,
            "msg": record.getMessage(),
            "request_id": getattr(record, "request_id", None),
            "ecosystem_id": getattr(record, "ecosystem_id", None),
            "tenant_id": getattr(record, "tenant_id", None),
            "ecosystem_name": getattr(record, "ecosystem_name", None),
            "agent_id": getattr(record, "agent_id", None),
            "conversation_id": getattr(record, "conversation_id", None),
            "session_id": getattr(record, "session_id", None),
            "provider": getattr(record, "provider", None),
            "model": getattr(record, "model", None),
            "event_category": getattr(record, "event_category", None),
            "error_category": getattr(record, "error_category", None),
            "duration_ms": getattr(record, "duration_ms", None),
            "tokens_used": getattr(record, "tokens_used", None),
        }
        return json.dumps(_sanitize(payload), ensure_ascii=False)

def build_json_logger(name: str, level: int = logging.INFO) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(level)
    handler = logging.StreamHandler()
    handler.setFormatter(JsonFormatter())
    handler.addFilter(ContextFilter())
    logger.handlers = [handler]
    logger.propagate = False
    return logger 