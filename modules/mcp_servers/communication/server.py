"""
Communication MCP Server - Core Implementation

Email, SMS, and phone communications using ecosystem-configured providers.
Migrated to standardized MCP framework.

Implements MCP 2025-11-25 specification with:
- Tool titles for human-readable display
- Annotations for behavior hints
"""

import logging
import uuid
from typing import Dict, Any, Optional, List
from datetime import datetime, timezone

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


class CommunicationServer(BaseMCPServer):
    """
    Communication MCP Server implementation.

    Provides tools for sending emails, SMS messages, and making phone calls
    using ecosystem-configured providers.
    """

    SERVER_NAME = "communication-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Email, SMS, and phone communications for agents"
    _draft_store: Dict[str, Dict[str, Any]] = {}

    @staticmethod
    def _decode_email_header(value: Optional[str]) -> str:
        """Decode MIME encoded email headers into unicode text."""
        if not value:
            return ""
        from email.header import decode_header

        decoded_parts = []
        for part, charset in decode_header(value):
            if isinstance(part, bytes):
                decoded_parts.append(part.decode(charset or "utf-8", errors="replace"))
            else:
                decoded_parts.append(part)
        return "".join(decoded_parts).strip()

    @staticmethod
    def _parse_address_header(value: Optional[str]) -> Dict[str, str]:
        """Split a display header into name/address parts."""
        from email.utils import parseaddr

        name, address = parseaddr(value or "")
        return {
            "name": CommunicationServer._decode_email_header(name),
            "email": (address or "").strip(),
            "raw": CommunicationServer._decode_email_header(value or ""),
        }

    @classmethod
    def _parse_email_message(cls, raw_email: bytes, include_body: bool = False) -> Dict[str, Any]:
        """Parse an RFC822 email payload into a transport-safe dict."""
        from email import message_from_bytes

        msg = message_from_bytes(raw_email)
        from_header = cls._parse_address_header(msg.get("From"))
        to_header = cls._parse_address_header(msg.get("To"))
        cc_header = cls._decode_email_header(msg.get("Cc"))
        references = [part.strip() for part in (msg.get("References") or "").split() if part.strip()]

        body_text = ""
        body_html = None
        attachments: List[Dict[str, Any]] = []
        if include_body:
            if msg.is_multipart():
                for part in msg.walk():
                    content_type = (part.get_content_type() or "").lower()
                    disposition = (part.get("Content-Disposition") or "").lower()
                    try:
                        if content_type == "text/plain" and "attachment" not in disposition:
                            payload = part.get_payload(decode=True) or b""
                            body_text = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                        elif content_type == "text/html" and "attachment" not in disposition:
                            payload = part.get_payload(decode=True) or b""
                            body_html = payload.decode(part.get_content_charset() or "utf-8", errors="replace")
                        elif "attachment" in disposition:
                            filename = cls._decode_email_header(part.get_filename())
                            attachments.append(
                                {
                                    "filename": filename,
                                    "content_type": content_type,
                                    "size_bytes": len(part.get_payload(decode=True) or b""),
                                }
                            )
                    except Exception:
                        continue
            else:
                payload = msg.get_payload(decode=True) or b""
                body_text = payload.decode(msg.get_content_charset() or "utf-8", errors="replace")

        return {
            "message_id": msg.get("Message-ID"),
            "subject": cls._decode_email_header(msg.get("Subject")),
            "from": from_header,
            "to": to_header,
            "cc": cc_header,
            "date": cls._decode_email_header(msg.get("Date")),
            "in_reply_to": msg.get("In-Reply-To"),
            "references": references,
            "body_text": body_text,
            "body_html": body_html,
            "attachments": attachments,
        }

    @staticmethod
    def _get_email_provider_row(db, ecosystem_id: int, provider_name: Optional[str] = None):
        """Return the configured email provider row for an ecosystem."""
        from modules.models import EmailProvider

        query = db.query(EmailProvider).filter(
            EmailProvider.ecosystem_id == ecosystem_id,
            EmailProvider.is_active == True,  # noqa: E712
        )
        if provider_name:
            query = query.filter(EmailProvider.provider_name == provider_name)
        else:
            query = query.filter(EmailProvider.is_default == True)  # noqa: E712
        provider_row = query.order_by(EmailProvider.id.desc()).first()
        if provider_row or provider_name:
            return provider_row
        return (
            db.query(EmailProvider)
            .filter(
                EmailProvider.ecosystem_id == ecosystem_id,
                EmailProvider.is_active == True,  # noqa: E712
            )
            .order_by(EmailProvider.is_default.desc(), EmailProvider.id.desc())
            .first()
        )

    async def _resolve_email_attachments(
        self,
        db,
        ecosystem_id: int,
        specs: Optional[List[Dict[str, Any]]],
        *,
        max_count: int = 10,
        max_total_bytes: int = 25 * 1024 * 1024,
    ):
        """Resolve agent-supplied attachment specs into EmailAttachment objects.

        Each spec dict is one of:

        - ``{"file_id": int, "filename"?: str, "content_type"?: str}`` —
          reference into ``FileRecord``. Resolved via ``FileStorageService``
          using the configured storage backend. Filename and content_type
          fall back to the FileRecord's stored values if omitted. This is
          the preferred shape for anything non-trivial.
        - ``{"filename": str, "content_type": str, "data_base64": str}`` —
          inline payload. Useful for small one-offs the agent generates on
          the fly. Inflates tool-call args and conversation logs, so
          oversized inline payloads should go through file storage instead.

        Per-tool guardrails: we cap attachment count and total size at the
        MCP boundary so we fail fast before the provider layer's own
        ``validate_message`` runs and before bytes get marshalled into a
        provider-specific request body.
        """
        from modules.email_providers.base import EmailAttachment

        if not specs:
            return []

        if not isinstance(specs, list):
            raise ValueError("attachments must be a list of dicts")
        if len(specs) > max_count:
            raise ValueError(
                f"too many attachments ({len(specs)} > {max_count})"
            )

        resolved: list = []
        total_bytes = 0
        file_service = None  # lazy: only build it if a file_id ref shows up

        for i, spec in enumerate(specs):
            if not isinstance(spec, dict):
                raise ValueError(f"attachment {i}: must be a dict")

            if "file_id" in spec:
                from modules.models import FileRecord
                from modules.services.file_storage_service import (
                    FileStorageService,
                )

                file_id = spec["file_id"]
                if not isinstance(file_id, int):
                    raise ValueError(
                        f"attachment {i}: file_id must be an int"
                    )

                file_record = (
                    db.query(FileRecord)
                    .filter(
                        FileRecord.id == file_id,
                        FileRecord.ecosystem_id == ecosystem_id,
                    )
                    .first()
                )
                if not file_record:
                    raise ValueError(
                        f"attachment {i}: file_id {file_id} not found in "
                        f"ecosystem {ecosystem_id}"
                    )

                if file_service is None:
                    file_service = FileStorageService(db, ecosystem_id)
                file_data = await file_service.download_file(file_id)
                if file_data is None:
                    raise ValueError(
                        f"attachment {i}: file_id {file_id} could not be "
                        f"downloaded from configured storage"
                    )
                try:
                    content_bytes = file_data.read()
                finally:
                    close = getattr(file_data, "close", None)
                    if callable(close):
                        try:
                            close()
                        except Exception:
                            pass

                filename = (
                    spec.get("filename") or file_record.original_filename
                )
                content_type = (
                    spec.get("content_type")
                    or file_record.content_type
                    or "application/octet-stream"
                )
                resolved.append(
                    EmailAttachment(
                        filename=filename,
                        content=content_bytes,
                        content_type=content_type,
                    )
                )
                total_bytes += len(content_bytes)

            elif "data_base64" in spec:
                import base64

                filename = spec.get("filename")
                if not filename:
                    raise ValueError(
                        f"attachment {i}: filename is required for inline "
                        f"attachments"
                    )
                content_type = (
                    spec.get("content_type") or "application/octet-stream"
                )
                try:
                    content_bytes = base64.b64decode(
                        spec["data_base64"], validate=True
                    )
                except Exception as e:
                    raise ValueError(
                        f"attachment {i}: invalid base64 data ({e})"
                    )
                resolved.append(
                    EmailAttachment(
                        filename=filename,
                        content=content_bytes,
                        content_type=content_type,
                    )
                )
                total_bytes += len(content_bytes)

            else:
                raise ValueError(
                    f"attachment {i}: must include either 'file_id' (preferred) "
                    f"or both 'filename' + 'data_base64'"
                )

            if total_bytes > max_total_bytes:
                raise ValueError(
                    f"attachments exceed total size limit "
                    f"({total_bytes} > {max_total_bytes} bytes)"
                )

        return resolved

    @classmethod
    def _get_imap_config(cls, provider_row) -> Dict[str, Any]:
        """Validate and return IMAP config from an email provider row."""
        inbound_config = dict(getattr(provider_row, "inbound_config", None) or {})
        if inbound_config.get("method") != "imap":
            raise ValueError("Configured email provider does not have IMAP inbox access enabled")
        required_fields = ["imap_host", "imap_username", "imap_password"]
        missing = [field for field in required_fields if not inbound_config.get(field)]
        if missing:
            raise ValueError(f"Inbound IMAP configuration incomplete: missing {', '.join(missing)}")
        return inbound_config

    @mcp_tool(
        name="send_notification",
        title="Send Email",
        description=(
            "Send an email notification to a specific recipient. Optional "
            "attachments accept either {file_id} references into the "
            "ecosystem's file storage (preferred) or inline {filename, "
            "content_type, data_base64} payloads (small one-offs only)."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _send_notification(
        self,
        to_email: str,
        subject: str,
        message: str,
        html_content: Optional[str] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send an email notification to a specific recipient."""
        from modules.services.email_service import EmailService

        if not to_email:
            return {"status": "error", "error": "to_email is required"}
        if not subject:
            return {"status": "error", "error": "subject is required"}
        if not message:
            return {"status": "error", "error": "message is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            try:
                resolved_attachments = await self._resolve_email_attachments(
                    db, ecosystem_id, attachments,
                )
            except ValueError as e:
                return {"status": "error", "error": str(e)}

            email_service = EmailService(db, ecosystem_id)
            if agent_id:
                result = await email_service.send_from_agent_binding(
                    agent_id=agent_id,
                    to=[to_email],
                    subject=subject,
                    body=message,
                    body_html=html_content,
                    attachments=resolved_attachments or None,
                )
            else:
                result = await email_service.send_email(
                    to=[to_email],
                    subject=subject,
                    body=message,
                    body_html=html_content,
                    attachments=resolved_attachments or None,
                )

            return {
                "status": "success",
                "message_id": result.message_id,
                "to": to_email,
                "subject": subject,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }

        except ValueError as e:
            logger.warning(f"Email not configured for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "hint": "Email provider may not be configured for this ecosystem",
            }
        except Exception as e:
            logger.exception(f"Error sending notification: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="trigger_inbound_poll",
        title="Trigger Inbound Email Poll Now",
        description=(
            "Run the inbound email polling job immediately for the "
            "current ecosystem, bypassing the scheduled cadence. Use "
            "this right after kicking off an action that's expected to "
            "send a verification email (clicking 'send magic link', "
            "submitting an OTP request) so the platform pulls the new "
            "mail without waiting for the next Celery tick. Returns a "
            "per-provider summary: how many providers were scanned, "
            "polled, errored; and how many inbound emails were "
            "dispatched into the platform. Typical pattern: "
            "trigger_inbound_poll → wait_for_email."
        ),
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _trigger_inbound_poll(
        self,
        provider_id: Optional[int] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Force an inbound email poll for this ecosystem now.

        Args:
            provider_id: When set, only that EmailProvider is polled.
                Must belong to ``ecosystem_id``; cross-ecosystem
                triggers are rejected.
            ecosystem_id: Tenant scope (injected by the framework).
                Required — on-demand polls are always tenant-scoped.

        Returns:
            On success: ``{"status": "success", "summary": {
              providers_scanned, providers_polled,
              providers_skipped, providers_errored,
              emails_dispatched, per_provider: [...]}}``
            On error: ``{"status": "error", "error": str}``
        """
        from modules.scheduler.inbound_email_polling import (
            poll_inbound_emails_job,
        )

        if ecosystem_id is None:
            return {
                "status": "error",
                "error": "ecosystem_id is required",
                "hint": (
                    "On-demand polls must be tenant-scoped. The MCP "
                    "framework normally injects ecosystem_id from the "
                    "calling agent's context."
                ),
            }

        # Validate provider_id belongs to this ecosystem before
        # poking the polling job (cheaper than letting the job query
        # all providers and finding zero matches).
        provider_ids: Optional[list] = None
        if provider_id is not None:
            from modules.models import EmailProvider

            db = self._get_db_session()
            try:
                provider = (
                    db.query(EmailProvider)
                    .filter(EmailProvider.id == int(provider_id))
                    .first()
                )
                if provider is None:
                    return {
                        "status": "error",
                        "error": f"EmailProvider {provider_id} not found",
                    }
                if int(provider.ecosystem_id) != int(ecosystem_id):
                    return {
                        "status": "error",
                        "error": (
                            f"EmailProvider {provider_id} does not "
                            f"belong to ecosystem {ecosystem_id}"
                        ),
                        "hint": "Cross-tenant inbound polling is not permitted.",
                    }
                provider_ids = [int(provider_id)]
            finally:
                db.close()

        try:
            summary = await poll_inbound_emails_job(
                ecosystem_id=int(ecosystem_id),
                provider_ids=provider_ids,
                bypass_watch_due_check=True,
            )
        except Exception as e:
            logger.exception("trigger_inbound_poll failed: %s", e)
            return {"status": "error", "error": str(e)}

        return {"status": "success", "summary": summary}

    @mcp_tool(
        name="wait_for_email",
        title="Wait for Inbound Email",
        description=(
            "Long-poll for the next inbound email to a specific agent "
            "matching given filters (sender / subject / body pattern). "
            "Returns the matching message — including structured auth "
            "fields (otp_code, magic_link, verification_link) extracted "
            "by the inbound parser — or a timeout sentinel after "
            "timeout_seconds. This is the agent-facing surface for "
            "auth flows where the agent expects a verification email "
            "to arrive imminently (login codes, magic links, account "
            "confirmations)."
        ),
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _wait_for_email(
        self,
        agent_id: int,
        from_address: Optional[str] = None,
        subject_pattern: Optional[str] = None,
        body_pattern: Optional[str] = None,
        since_iso: Optional[str] = None,
        timeout_seconds: int = 120,
        poll_interval_seconds: int = 3,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Wait for the next inbound email matching filter criteria.

        Implementation notes:

        - Polls Message rows where ``sender_type == 'external_email'``
          and ``conversation.agent_id == agent_id``, filtered by the
          three optional pattern matchers. Returns the **earliest**
          matching row by ``created_at``.
        - ``since_iso`` defaults to "now minus poll_interval" so a
          message that arrived in the same second as the call is still
          eligible. Avoids a race where the call's start-of-poll-time
          excludes a message that landed milliseconds earlier.
        - ``subject_pattern`` and ``body_pattern`` are regex; bad
          patterns are rejected up front with a clear error rather
          than crashing mid-loop.
        - The structured auth fields (``otp_code_best``,
          ``magic_link_best``, ``verification_link_best``) are surfaced
          at the top level of the response when matched, because they
          are the whole point of this call for the dominant use case.

        Returns:
            On match: {"status": "success", "matched": True, "message_id": int,
                       "from_email": str, "subject": str, "body_text": str,
                       "otp_code": str|None, "magic_link": str|None,
                       "verification_link": str|None, "received_at": iso,
                       "auth_signal_detected": bool,
                       "otp_candidates": [...], "magic_link_candidates": [...],
                       "verification_link_candidates": [...]}.
            On timeout: {"status": "success", "matched": False,
                         "timeout": True, "timeout_seconds": int,
                         "polled_until_iso": iso}.
            On error: {"status": "error", "error": str, "hint": str}.
        """
        import asyncio
        import re

        from datetime import datetime, timedelta, timezone
        from modules.models import Agent, Conversation, Message

        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not agent_id:
            return {"status": "error", "error": "agent_id is required"}

        # Clamp timeout / poll to sane bounds. A 10-minute timeout is
        # the operational ceiling — beyond that, the caller should
        # restructure as a scheduled task rather than a long-poll.
        timeout_seconds = max(5, min(600, int(timeout_seconds)))
        poll_interval_seconds = max(1, min(30, int(poll_interval_seconds)))

        # Pre-compile regex patterns so we fail fast on syntactic
        # errors rather than per-iteration during polling.
        try:
            subject_re = re.compile(subject_pattern, re.IGNORECASE) if subject_pattern else None
        except re.error as e:
            return {
                "status": "error",
                "error": f"Invalid subject_pattern regex: {e}",
                "hint": "subject_pattern is a Python re-module regex; check escaping.",
            }
        try:
            body_re = re.compile(body_pattern, re.IGNORECASE | re.DOTALL) if body_pattern else None
        except re.error as e:
            return {
                "status": "error",
                "error": f"Invalid body_pattern regex: {e}",
                "hint": "body_pattern is a Python re-module regex; check escaping.",
            }

        # Resolve since-cutoff. Default = (now - poll_interval) so a
        # message that arrived during the caller's setup phase isn't
        # excluded.
        if since_iso:
            try:
                since_dt = datetime.fromisoformat(since_iso.replace("Z", "+00:00"))
                if since_dt.tzinfo is None:
                    since_dt = since_dt.replace(tzinfo=timezone.utc)
            except ValueError as e:
                return {
                    "status": "error",
                    "error": f"Invalid since_iso: {e}",
                    "hint": "Use ISO-8601 with timezone, e.g. 2026-05-22T12:34:56Z.",
                }
        else:
            since_dt = datetime.now(timezone.utc) - timedelta(seconds=poll_interval_seconds)

        # Validate agent exists and belongs to this ecosystem.
        db = self._get_db_session()
        try:
            agent = db.query(Agent).filter(Agent.id == agent_id).first()
            if agent is None:
                return {"status": "error", "error": f"Agent {agent_id} not found"}
            if agent.ecosystem_id is not None and int(agent.ecosystem_id) != int(ecosystem_id):
                return {
                    "status": "error",
                    "error": f"Agent {agent_id} not in ecosystem {ecosystem_id}",
                    "hint": "Cross-ecosystem polling is not permitted.",
                }
            from_address_normalized = (from_address or "").strip().lower() or None
        finally:
            db.close()

        deadline = datetime.now(timezone.utc) + timedelta(seconds=timeout_seconds)

        # Poll loop. We re-open the db session each iteration so a
        # long-poll holds no open transaction across sleeps — critical
        # for connection-pool health under load.
        while True:
            now = datetime.now(timezone.utc)
            if now >= deadline:
                return {
                    "status": "success",
                    "matched": False,
                    "timeout": True,
                    "timeout_seconds": timeout_seconds,
                    "polled_until_iso": now.isoformat(),
                    "filters": {
                        "from_address": from_address,
                        "subject_pattern": subject_pattern,
                        "body_pattern": body_pattern,
                        "since_iso": since_dt.isoformat(),
                    },
                }

            db = self._get_db_session()
            try:
                # Pull recent inbound emails for this agent ordered
                # ascending by created_at so the *earliest* match wins
                # — important for chronological intent (the user sees
                # multiple login emails, the first should win).
                candidates = (
                    db.query(Message)
                    .join(Conversation, Conversation.id == Message.conversation_id)
                    .filter(
                        Conversation.agent_id == agent_id,
                        Conversation.ecosystem_id == ecosystem_id,
                        Message.sender_type == "external_email",
                        Message.created_at >= since_dt,
                    )
                    .order_by(Message.created_at.asc(), Message.id.asc())
                    .limit(50)
                    .all()
                )

                for msg in candidates:
                    meta = msg.message_metadata or {}
                    if from_address_normalized:
                        sender = (meta.get("email_from") or "").strip().lower()
                        if not sender or from_address_normalized not in sender:
                            continue
                    if subject_re is not None:
                        subj = meta.get("email_subject") or ""
                        if not subject_re.search(subj):
                            continue
                    if body_re is not None:
                        body_t = msg.content or meta.get("email_html") or ""
                        if not body_re.search(body_t):
                            continue

                    # Match. Project to the response shape.
                    return {
                        "status": "success",
                        "matched": True,
                        "timeout": False,
                        "message_id": int(msg.id),
                        "conversation_id": int(msg.conversation_id),
                        "from_email": meta.get("email_from"),
                        "from_name": meta.get("email_from_name"),
                        "subject": meta.get("email_subject"),
                        "body_text": msg.content,
                        "received_at": (
                            msg.created_at.isoformat() if msg.created_at else None
                        ),
                        # Structured auth fields — the whole point of
                        # this call for the dominant use case.
                        "auth_signal_detected": bool(meta.get("email_auth_signal_detected")),
                        "otp_code": meta.get("email_otp_code_best"),
                        "magic_link": meta.get("email_magic_link_best"),
                        "verification_link": meta.get("email_verification_link_best"),
                        "otp_candidates": meta.get("email_otp_candidates") or [],
                        "magic_link_candidates": meta.get("email_magic_link_candidates") or [],
                        "verification_link_candidates": meta.get(
                            "email_verification_link_candidates"
                        ) or [],
                    }
            finally:
                db.close()

            # No match yet — sleep until next poll, but never past the
            # deadline (don't overrun the timeout by a poll interval).
            sleep_for = min(
                poll_interval_seconds,
                max(0.1, (deadline - datetime.now(timezone.utc)).total_seconds()),
            )
            await asyncio.sleep(sleep_for)

    @mcp_tool(
        name="send_bulk_notifications",
        title="Send Bulk Emails",
        description=(
            "Send an email notification to multiple recipients. The same "
            "attachments are sent to every recipient — resolved once at the "
            "start, then reused per send."
        ),
        progress=True,
        estimated_duration=DurationEstimate.SLOW,
    )
    async def _send_bulk_notifications(
        self,
        to_emails: List[str],
        subject: str,
        message: str,
        html_content: Optional[str] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send an email notification to multiple recipients."""
        from modules.services.email_service import EmailService

        if not to_emails or len(to_emails) == 0:
            return {"status": "error", "error": "to_emails list is required"}
        if not subject:
            return {"status": "error", "error": "subject is required"}
        if not message:
            return {"status": "error", "error": "message is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            try:
                resolved_attachments = await self._resolve_email_attachments(
                    db, ecosystem_id, attachments,
                )
            except ValueError as e:
                return {"status": "error", "error": str(e)}

            email_service = EmailService(db, ecosystem_id)

            results = []
            success_count = 0
            fail_count = 0

            for email in to_emails:
                try:
                    if agent_id:
                        result = await email_service.send_from_agent_binding(
                            agent_id=agent_id,
                            to=[email],
                            subject=subject,
                            body=message,
                            body_html=html_content,
                            attachments=resolved_attachments or None,
                        )
                    else:
                        result = await email_service.send_email(
                            to=[email],
                            subject=subject,
                            body=message,
                            body_html=html_content,
                            attachments=resolved_attachments or None,
                        )
                    results.append(
                        {
                            "email": email,
                            "status": "sent",
                            "message_id": result.message_id,
                        }
                    )
                    success_count += 1
                except Exception as e:
                    results.append(
                        {
                            "email": email,
                            "status": "failed",
                            "error": str(e),
                        }
                    )
                    fail_count += 1

            return {
                "status": "success" if fail_count == 0 else "partial",
                "total": len(to_emails),
                "success_count": success_count,
                "fail_count": fail_count,
                "results": results,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }

        except ValueError as e:
            logger.warning(f"Email not configured for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "hint": "Email provider may not be configured for this ecosystem",
            }
        except Exception as e:
            logger.exception(f"Error sending bulk notifications: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_email_provider_stats",
        title="Get Email Stats",
        description="Get email sending statistics for the current provider",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_email_provider_stats(
        self,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Get email sending statistics for the current provider."""
        from modules.models import EmailProvider

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            providers = (
                db.query(EmailProvider)
                .filter(
                    EmailProvider.ecosystem_id == ecosystem_id,
                    EmailProvider.is_active == True,
                )
                .all()
            )

            if not providers:
                return {
                    "status": "success",
                    "providers": [],
                    "message": "No email providers configured for this ecosystem",
                }

            stats = []
            for provider in providers:
                stats.append(
                    {
                        "provider_name": provider.provider_name,
                        "is_default": provider.is_default,
                        "daily_limit": provider.daily_limit,
                        "daily_sent_count": provider.daily_sent_count or 0,
                        "remaining_today": (
                            (provider.daily_limit - (provider.daily_sent_count or 0))
                            if provider.daily_limit
                            else None
                        ),
                        "from_address": provider.from_address,
                        "from_name": provider.from_name,
                    }
                )

            return {
                "status": "success",
                "providers": stats,
                "count": len(stats),
            }

        except Exception as e:
            logger.exception(f"Error getting email provider stats: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="call_webhook",
        title="Call Webhook (Generic HTTP)",
        description=(
            "Make a safety-checked outbound HTTP request to any external API. "
            "Refuses private IPs, loopback, and cloud metadata addresses (SSRF "
            "protection). Auth secrets are looked up from ecosystem.secrets by "
            "the auth_secret_ref name — agents never see the secret value "
            "directly. Tenants can restrict which hostnames are allowed via "
            "ecosystem.settings.comms_preferences.http_egress.host_allowlist."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _call_webhook(
        self,
        url: str,
        method: str = "GET",
        body: Optional[Any] = None,
        headers: Optional[Dict[str, str]] = None,
        auth_scheme: str = "none",
        auth_secret_ref: Optional[str] = None,
        auth_header_name: Optional[str] = None,
        timeout_s: float = 15.0,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Generic HTTP egress for agents.

        Resolves auth_secret_ref to a value via the credential service,
        applies host allowlist from cascading config, then runs the
        SSRF-safe :func:`call_webhook` from `modules.comms.http_egress`.
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not url:
            return {"status": "error", "error": "url is required"}

        from modules.comms.http_egress import call_webhook as _call_webhook_impl
        from modules.comms.http_egress import HTTPEgressViolation  # noqa: F401

        # Resolve auth secret from ecosystem.secrets via the credential
        # service. Agents pass auth_secret_ref (a string name); the
        # service looks up the actual value. Secrets never travel
        # through the agent's tool call args, so they stay out of
        # conversation logs.
        #
        # We use UnifiedCredentialService.get_tool_api_key here because
        # that's the credential bucket designed for "agent references a
        # named API token by string" — the same path used by other
        # external-tool integrations.
        resolved_secret: Optional[str] = None
        if auth_scheme != "none" and auth_secret_ref:
            try:
                from modules.services.credential_service import (
                    UnifiedCredentialService,
                )
                db = self._get_db_session()
                try:
                    resolved_secret = UnifiedCredentialService(
                        db, ecosystem_id,
                    ).get_tool_api_key(auth_secret_ref)
                finally:
                    db.close()
            except Exception as exc:
                logger.warning(
                    "[CALL_WEBHOOK] secret lookup failed for ref=%s: %s",
                    auth_secret_ref, exc,
                )
                return {
                    "status": "error",
                    "error": (
                        f"could not resolve auth secret {auth_secret_ref!r} "
                        f"in ecosystem.secrets: {exc}"
                    ),
                }
            if not resolved_secret:
                return {
                    "status": "error",
                    "error": (
                        f"auth secret {auth_secret_ref!r} not found or empty "
                        f"in ecosystem.secrets — set it via "
                        f"UnifiedCredentialService.set_tool_api_key("
                        f"{auth_secret_ref!r}, ...) before agents can use it"
                    ),
                }

        # Resolve tenant host allowlist (optional) from cascading config.
        allowlist: Optional[List[str]] = None
        try:
            from modules.cascading_config import CascadingConfigManager
            db = self._get_db_session()
            try:
                cfg = CascadingConfigManager(db).get_setting(
                    ecosystem_id,
                    "comms_preferences.http_egress.host_allowlist",
                    default=None,
                )
                if isinstance(cfg, list):
                    allowlist = [str(h) for h in cfg if h]
            finally:
                db.close()
        except Exception:
            logger.debug(
                "[CALL_WEBHOOK] allowlist lookup failed; defaulting to permissive",
                exc_info=True,
            )

        try:
            result = await _call_webhook_impl(
                url=url,
                method=method,
                body=body,
                headers=headers,
                auth_scheme=auth_scheme,  # type: ignore[arg-type]
                auth_secret=resolved_secret,
                auth_header_name=auth_header_name,
                timeout_s=timeout_s,
                host_allowlist=allowlist,
            )
        except Exception as exc:
            logger.exception("[CALL_WEBHOOK] unexpected error")
            return {"status": "error", "error": str(exc)}

        return {
            "status": "success" if result.success else "error",
            "http_status": result.status_code,
            "body": result.body,
            "binary_body_size": result.binary_body_size,
            "response_headers": dict(result.response_headers),
            "error": result.error_message,
            "error_kind": result.error_kind,
        }

    @mcp_tool(
        name="send_message",
        title="Send Message (Universal Messaging)",
        description=(
            "Send a message via any configured universal-messaging channel "
            "(WhatsApp, Telegram, Signal, RCS, iMessage). Uses the tenant's "
            "comms_preferences routing to pick the provider; pass 'provider' "
            "to override. For SMS specifically, use send_sms (legacy)."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _send_message_universal(
        self,
        channel: str,
        to: str,
        body: Optional[str] = None,
        media_urls: Optional[List[str]] = None,
        template_name: Optional[str] = None,
        template_variables: Optional[Dict[str, str]] = None,
        in_reply_to: Optional[str] = None,
        purpose: Optional[str] = None,
        provider: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send through the Phase 1 universal-messaging surface.

        The tool resolves provider via the Phase 0 router, instantiates
        through the Phase 1 factory, and sends through the Phase 0
        instrumented_send wrapper so DLQ + breaker + anomaly all apply
        uniformly.
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not channel or not to:
            return {"status": "error", "error": "channel and to are required"}
        if not body and not media_urls and not template_name:
            return {
                "status": "error",
                "error": "one of body, media_urls, or template_name is required",
            }

        # Lazy imports — only pull in messaging deps when this tool is used.
        import hashlib
        from modules.comms.instrumented_send import instrumented_send
        from modules.comms.routing import (
            NoProviderAvailable,
            TenantCommsPreferences,
            build_router,
        )
        from modules.comms.reliability.circuit_breaker import (
            ProviderCircuitBreaker,
        )
        from modules.messaging_providers import (
            MediaAttachment,
            TemplateSpec,
            get_messaging_provider,
        )
        from modules.models import Ecosystem

        db = self._get_db_session()
        try:
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            if not ecosystem:
                return {
                    "status": "error",
                    "error": f"ecosystem {ecosystem_id} not found",
                }
            prefs = TenantCommsPreferences.parse(
                (ecosystem.settings or {}).get("comms_preferences")
            )
            # Single source of truth: if the tenant hasn't set explicit routing
            # for this channel, default to the enabled CommsProviderInstance(s)
            # configured for it (what the Messaging settings UI writes). This
            # keeps comms_preferences an OPTIONAL advanced override (primary +
            # fallback / fanout / purpose-routing) instead of a second config an
            # operator must set before a configured channel can be used at all.
            if channel not in prefs.by_channel:
                import dataclasses
                from modules.comms.routing import ChannelRouteSpec, RoutePattern
                from modules.models import CommsProviderInstance
                configured = (
                    db.query(CommsProviderInstance)
                    .filter(
                        CommsProviderInstance.ecosystem_id == ecosystem_id,
                        CommsProviderInstance.channel == channel,
                        CommsProviderInstance.enabled.is_(True),
                    )
                    .order_by(CommsProviderInstance.created_at)
                    .all()
                )
                if configured:
                    prefs = dataclasses.replace(
                        prefs,
                        by_channel={
                            **prefs.by_channel,
                            channel: ChannelRouteSpec(
                                channel=channel,
                                pattern=RoutePattern.PRIMARY_FALLBACK,
                                primary=str(configured[0].provider_name),
                                fallback=(
                                    str(configured[1].provider_name)
                                    if len(configured) > 1
                                    else None
                                ),
                            ),
                        },
                    )
            try:
                router = build_router(
                    channel=channel,
                    ecosystem_id=ecosystem_id,
                    prefs=prefs,
                    breaker=ProviderCircuitBreaker(),
                )
                candidates = router.resolve(
                    purpose=purpose, provider_override=provider
                )
            except NoProviderAvailable as exc:
                return {
                    "status": "error",
                    "error": str(exc),
                    "reason": exc.reason,
                    "hint": (
                        "Set ecosystem.settings.comms_preferences for this "
                        "channel; see EXTERNAL_COMMS_PHASE1_*.md"
                    ),
                }

            # Build typed payload once.
            media = [
                MediaAttachment(kind="image", mime_type="image/jpeg", url=u)
                for u in (media_urls or [])
                if u
            ]
            template = (
                TemplateSpec(
                    name=template_name,
                    variables=dict(template_variables or {}),
                )
                if template_name else None
            )
            ikey_basis = (
                f"{ecosystem_id}|{channel}|{to}|{(body or '')[:200]}|"
                f"{template_name or ''}|{','.join(media_urls or [])}"
            )
            idempotency_key = (
                f"msg:{hashlib.sha256(ikey_basis.encode()).hexdigest()[:32]}"
            )

            # Walk the candidate list — fanout sends to all; primary_fallback
            # tries each in order until one succeeds.
            attempts: List[Dict[str, Any]] = []
            from modules.comms.routing.config import RoutePattern
            is_fanout = router.spec.pattern == RoutePattern.FANOUT

            for candidate in candidates:
                try:
                    provider_inst = get_messaging_provider(
                        name=candidate.name,
                        ecosystem_id=ecosystem_id,
                        db=db,
                    )
                except Exception as inst_exc:
                    attempts.append({
                        "provider": candidate.name,
                        "status": "instantiate_failed",
                        "error": str(inst_exc),
                    })
                    continue

                outcome = await instrumented_send(
                    db=db,
                    ecosystem_id=ecosystem_id,
                    channel=channel,
                    provider_name=candidate.name,
                    idempotency_key=f"{idempotency_key}:{candidate.name}",
                    payload={
                        "to": to,
                        "body": body,
                        "media_urls": list(media_urls or []),
                        "template_name": template_name,
                        "template_variables": dict(template_variables or {}),
                        "in_reply_to": in_reply_to,
                        "purpose": purpose,
                    },
                    send_coro=lambda p=provider_inst: p.send_message(
                        to=to,
                        body=body,
                        idempotency_key=idempotency_key,
                        media=media or None,
                        template=template,
                        in_reply_to=in_reply_to,
                    ),
                    agent_id=agent_id,
                    recipient=to,
                )
                result = outcome.result
                attempts.append({
                    "provider": candidate.name,
                    "status": outcome.status,
                    "success": getattr(result, "success", False),
                    "provider_message_id": getattr(result, "provider_message_id", None),
                    "error": (
                        getattr(result, "error_message", None) or outcome.last_error
                    ),
                    "dlq_enqueued": outcome.enqueued_to_dlq,
                })
                if outcome.status == "sent" and not is_fanout:
                    # primary+fallback / purpose-routed: stop on first success
                    break

            any_success = any(a.get("success") for a in attempts)
            return {
                "status": "success" if any_success else "error",
                "channel": channel,
                "to": to,
                "attempts": attempts,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }
        except Exception as exc:
            logger.exception("send_message failed")
            return {"status": "error", "error": str(exc)}
        finally:
            db.close()

    @mcp_tool(
        name="send_sms",
        title="Send SMS",
        description="Send an SMS message using the configured phone provider",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _send_sms(
        self,
        to_number: str,
        message: str,
        from_number: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send an SMS message using the configured phone provider."""
        from modules.services.phone_provider_service import PhoneProviderService
        from modules.phone_providers.base import OutboundSmsRequest

        if not to_number:
            return {"status": "error", "error": "to_number is required"}
        if not message:
            return {"status": "error", "error": "message is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            phone_service = PhoneProviderService(db, ecosystem_id)
            provider, provider_cfg = await phone_service.get_provider_instance()

            # Use provided from_number or fall back to provider's default
            sender_number = from_number
            if not sender_number:
                # Try to get default from provider config
                sender_number = (provider_cfg.provider_config or {}).get("default_from_number")
            if not sender_number:
                return {
                    "status": "error",
                    "error": "from_number is required (no default configured)",
                    "hint": "Specify from_number or configure default_from_number in phone provider settings",
                }

            # Create SMS request
            sms_request = OutboundSmsRequest(
                to_number_e164=to_number,
                from_number_e164=sender_number,
                body=message,
            )

            result = await provider.send_sms(sms_request)

            if result.success:
                return {
                    "status": "success",
                    "message_id": result.provider_id,
                    "to_number": to_number,
                    "from_number": sender_number,
                    "message": "SMS sent successfully",
                    "sent_at": datetime.now(timezone.utc).isoformat(),
                }
            else:
                return {
                    "status": "error",
                    "error": result.error_message or "SMS sending failed",
                    "to_number": to_number,
                }

        except ValueError as e:
            logger.warning(f"Phone provider not configured for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "hint": "Phone provider (Twilio) needs to be configured for SMS functionality",
            }
        except Exception as e:
            logger.exception(f"Error sending SMS: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="make_phone_call",
        title="Make Phone Call",
        description="Initiate a phone call using the configured phone provider",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _make_phone_call(
        self,
        to_number: str,
        from_number: Optional[str] = None,
        message: Optional[str] = None,
        webhook_base_url: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Initiate a phone call using the configured phone provider."""
        from modules.services.phone_provider_service import PhoneProviderService
        from modules.phone_providers.base import OutboundCallRequest
        from modules.models import PhoneNumberBinding, PhoneSession

        if not to_number:
            return {"status": "error", "error": "to_number is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            phone_service = PhoneProviderService(db, ecosystem_id)
            provider, provider_cfg = await phone_service.get_provider_instance()

            public_base_url = webhook_base_url or (provider_cfg.provider_config or {}).get("public_base_url")
            if not public_base_url:
                return {
                    "status": "error",
                    "error": "public_base_url is required for outbound calls",
                    "hint": "Configure public_base_url in phone provider settings",
                }
            public_base_url = str(public_base_url).rstrip("/")

            caller_number = from_number
            binding = None
            if not caller_number:
                binding = db.query(PhoneNumberBinding).filter(
                    PhoneNumberBinding.ecosystem_id == ecosystem_id,
                    PhoneNumberBinding.binding_type == "ecosystem",
                    PhoneNumberBinding.is_active == True,
                ).order_by(PhoneNumberBinding.created_at.asc()).first()
                if binding:
                    caller_number = binding.phone_number_e164
            if not caller_number:
                caller_number = (provider_cfg.provider_config or {}).get("default_from_number")
            if not caller_number:
                return {
                    "status": "error",
                    "error": "from_number is required (no default configured)",
                    "hint": "Specify from_number, configure default_from_number, or create an ecosystem phone binding",
                }

            session = PhoneSession(
                ecosystem_id=ecosystem_id,
                provider_id=provider_cfg.id,
                binding_id=binding.id if binding else None,
                agent_id=binding.agent_id if (binding and binding.binding_type == "agent") else None,
                conversation_id=None,
                direction="outbound",
                from_number_e164=caller_number,
                to_number_e164=to_number,
                provider_call_id="pending",
                provider_stream_id=None,
                status="initiated",
                session_metadata={
                    "initiating_agent_id": agent_id,
                    "initial_message": message,
                },
            )
            db.add(session)
            db.commit()
            db.refresh(session)

            answer_url = f"{public_base_url}/api/phone/webhook/twilio/outbound-answer/{session.id}"
            status_url = f"{public_base_url}/api/phone/webhook/twilio/status"

            # Create call request
            call_request = OutboundCallRequest(
                to_number_e164=to_number,
                from_number_e164=caller_number,
                answer_url=answer_url,
                status_callback_url=status_url,
            )

            result = await provider.start_outbound_call(call_request)

            if result.success and result.provider_id:
                session.provider_call_id = result.provider_id
                session.status = "created"
                db.commit()
                return {
                    "status": "success",
                    "call_id": result.provider_id,
                    "phone_session_id": session.id,
                    "to_number": to_number,
                    "from_number": caller_number,
                    "message": "Call initiated successfully",
                    "initiated_at": datetime.now(timezone.utc).isoformat(),
                }
            else:
                session.status = "failed"
                session.session_metadata = {
                    **(session.session_metadata or {}),
                    "error_message": result.error_message or "Call initiation failed",
                }
                db.commit()
                return {
                    "status": "error",
                    "error": result.error_message or "Call initiation failed",
                    "phone_session_id": session.id,
                    "to_number": to_number,
                }

        except ValueError as e:
            logger.warning(f"Phone provider not configured for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "hint": "Phone provider (Twilio) needs to be configured for call functionality",
            }
        except Exception as e:
            logger.exception(f"Error initiating phone call: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="notify_ecosystem_admin",
        title="Notify Ecosystem Admin",
        description="Send an email notification to the ecosystem administrator",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _notify_ecosystem_admin(
        self,
        subject: str,
        message: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Send an email notification to the ecosystem administrator.

        Use this to escalate issues, report errors, or alert admins.

        Args:
            subject: Email subject line
            message: Email body content

        Returns:
            Status of the notification send attempt
        """
        from modules.models import Ecosystem, UserEcosystemMembership, User
        from modules.services.email_service import EmailService

        if not subject:
            return {"status": "error", "error": "subject is required"}
        if not message:
            return {"status": "error", "error": "message is required"}
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Get ecosystem to find admin
            ecosystem = (
                db.query(Ecosystem).filter(Ecosystem.id == ecosystem_id).first()
            )
            if not ecosystem:
                return {
                    "status": "error",
                    "error": f"Ecosystem {ecosystem_id} not found",
                }

            # Find admin user(s) - look for owner or admin role members
            admin_memberships = (
                db.query(UserEcosystemMembership)
                .filter(
                    UserEcosystemMembership.ecosystem_id == ecosystem_id,
                    UserEcosystemMembership.role.in_(["owner", "admin"]),
                )
                .all()
            )

            if not admin_memberships:
                return {
                    "status": "error",
                    "error": "No admin users found for this ecosystem",
                    "hint": "Ecosystem needs at least one user with 'owner' or 'admin' role",
                }

            # Get admin user emails
            admin_user_ids = [m.user_id for m in admin_memberships]
            admin_users = (
                db.query(User)
                .filter(
                    User.id.in_(admin_user_ids),
                    User.email.isnot(None),
                )
                .all()
            )

            if not admin_users:
                return {
                    "status": "error",
                    "error": "No admin users with email addresses found",
                }

            # Prepare email content with agent context if available
            full_subject = f"[{ecosystem.name}] {subject}"
            full_message = message
            if agent_id:
                from modules.models import Agent

                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if agent:
                    full_message = f"Notification from agent: {agent.name}\n\n{message}"

            # Send to all admin users
            email_service = EmailService(db, ecosystem_id)

            results = []
            success_count = 0
            fail_count = 0

            for admin_user in admin_users:
                try:
                    result = await email_service.send_email(
                        to=[admin_user.email],
                        subject=full_subject,
                        body=full_message,
                    )
                    results.append(
                        {
                            "email": admin_user.email,
                            "status": "sent",
                            "message_id": result.message_id,
                        }
                    )
                    success_count += 1
                except Exception as e:
                    results.append(
                        {
                            "email": admin_user.email,
                            "status": "failed",
                            "error": str(e),
                        }
                    )
                    fail_count += 1

            return {
                "status": "success" if fail_count == 0 else "partial",
                "total_admins": len(admin_users),
                "success_count": success_count,
                "fail_count": fail_count,
                "results": results,
                "sent_at": datetime.now(timezone.utc).isoformat(),
            }

        except ValueError as e:
            logger.warning(f"Email not configured for ecosystem {ecosystem_id}: {e}")
            return {
                "status": "error",
                "error": str(e),
                "hint": "Email provider may not be configured for this ecosystem",
            }
        except Exception as e:
            logger.exception(f"Error notifying ecosystem admin: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="send_email",
        title="Send Email",
        description="Send an email to a recipient. Alias for send_notification.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _send_email(
        self,
        to_email: str,
        subject: str,
        message: str,
        html_content: Optional[str] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Send an email to a recipient.

        This is an alias for send_notification, provided for backward compatibility
        and clearer semantics when the intent is specifically to send email.

        Args:
            to_email: Recipient email address
            subject: Email subject line
            message: Plain text email body
            html_content: Optional HTML version of the email body
            attachments: Optional list of attachment specs. Each spec is either
                ``{"file_id": int, "filename"?: str, "content_type"?: str}``
                (preferred — references a row in FileRecord scoped to this
                ecosystem) or
                ``{"filename": str, "content_type": str, "data_base64": str}``
                (inline — for small one-offs the agent generated on the fly).
            ecosystem_id: Ecosystem context for provider selection
            agent_id: Optional agent making the request

        Returns:
            Result with status, message_id, and sent timestamp
        """
        return await self._send_notification(
            to_email=to_email,
            subject=subject,
            message=message,
            html_content=html_content,
            attachments=attachments,
            ecosystem_id=ecosystem_id,
            agent_id=agent_id,
        )

    @mcp_tool(
        name="list_emails",
        title="List Emails",
        description="List recent emails from the configured IMAP inbox.",
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
    )
    async def _list_emails(
        self,
        limit: int = 25,
        mailbox: str = "INBOX",
        unread_only: bool = False,
        search_query: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """List emails from the configured mailbox."""
        import imaplib

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            provider_row = self._get_email_provider_row(db, ecosystem_id, provider_name)
            if not provider_row:
                return {"status": "error", "error": "No active email provider configured"}
            inbound_config = self._get_imap_config(provider_row)

            imap = (
                imaplib.IMAP4_SSL(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
                if inbound_config.get("use_ssl", True)
                else imaplib.IMAP4(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
            )
            try:
                imap.login(inbound_config["imap_username"], inbound_config["imap_password"])
                status, _ = imap.select(mailbox)
                if status != "OK":
                    return {"status": "error", "error": f"Could not open mailbox {mailbox}"}

                search_terms = ["UNSEEN" if unread_only else "ALL"]
                if search_query:
                    search_terms.extend(["TEXT", f'"{search_query}"'])
                status, data = imap.uid("search", None, *search_terms)
                if status != "OK":
                    return {"status": "error", "error": "Failed to search mailbox"}

                uids = [uid.decode() for uid in (data[0] or b"").split() if uid][-limit:]
                emails = []
                for uid in reversed(uids):
                    fetch_status, payload = imap.uid(
                        "fetch",
                        uid,
                        "(RFC822.SIZE FLAGS BODY.PEEK[HEADER.FIELDS (FROM TO CC SUBJECT DATE MESSAGE-ID IN-REPLY-TO REFERENCES)])",
                    )
                    if fetch_status != "OK" or not payload or not payload[0]:
                        continue
                    raw_header = payload[0][1] if isinstance(payload[0], tuple) else b""
                    parsed = self._parse_email_message(raw_header, include_body=False)
                    emails.append(
                        {
                            "uid": uid,
                            "message_id": parsed.get("message_id"),
                            "subject": parsed.get("subject"),
                            "from": parsed.get("from"),
                            "to": parsed.get("to"),
                            "cc": parsed.get("cc"),
                            "date": parsed.get("date"),
                        }
                    )

                return {"status": "success", "emails": emails, "count": len(emails), "mailbox": mailbox}
            finally:
                try:
                    imap.close()
                except Exception:
                    pass
                try:
                    imap.logout()
                except Exception:
                    pass
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception("Error listing emails: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="search_emails",
        title="Search Emails",
        description="Search recent emails using IMAP text search.",
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
    )
    async def _search_emails(
        self,
        query: str,
        limit: int = 25,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Search emails by text query."""
        if not query:
            return {"status": "error", "error": "query is required"}
        return await self._list_emails(
            limit=limit,
            mailbox=mailbox,
            unread_only=False,
            search_query=query,
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )

    @mcp_tool(
        name="get_email",
        title="Get Email",
        description="Fetch the full contents of an email by IMAP UID.",
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
    )
    async def _get_email(
        self,
        message_uid: str,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Fetch a single full email body."""
        import imaplib

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not message_uid:
            return {"status": "error", "error": "message_uid is required"}

        db = self._get_db_session()
        try:
            provider_row = self._get_email_provider_row(db, ecosystem_id, provider_name)
            if not provider_row:
                return {"status": "error", "error": "No active email provider configured"}
            inbound_config = self._get_imap_config(provider_row)

            imap = (
                imaplib.IMAP4_SSL(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
                if inbound_config.get("use_ssl", True)
                else imaplib.IMAP4(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
            )
            try:
                imap.login(inbound_config["imap_username"], inbound_config["imap_password"])
                status, _ = imap.select(mailbox)
                if status != "OK":
                    return {"status": "error", "error": f"Could not open mailbox {mailbox}"}
                fetch_status, payload = imap.uid("fetch", message_uid, "(RFC822)")
                if fetch_status != "OK" or not payload or not payload[0]:
                    return {"status": "not_found", "message": "Email not found"}
                raw_email = payload[0][1] if isinstance(payload[0], tuple) else b""
                parsed = self._parse_email_message(raw_email, include_body=True)
                parsed["uid"] = message_uid
                parsed["mailbox"] = mailbox
                return {"status": "success", "email": parsed}
            finally:
                try:
                    imap.close()
                except Exception:
                    pass
                try:
                    imap.logout()
                except Exception:
                    pass
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception("Error getting email: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="mark_as_read",
        title="Mark As Read",
        description="Mark an email as read in the IMAP mailbox.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mark_as_read(
        self,
        message_uid: str,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Mark an email as read."""
        return await self._update_email_flags(
            message_uid=message_uid,
            mailbox=mailbox,
            add_flags=["\\Seen"],
            remove_flags=[],
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )

    @mcp_tool(
        name="mark_as_unread",
        title="Mark As Unread",
        description="Mark an email as unread in the IMAP mailbox.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _mark_as_unread(
        self,
        message_uid: str,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Mark an email as unread."""
        return await self._update_email_flags(
            message_uid=message_uid,
            mailbox=mailbox,
            add_flags=[],
            remove_flags=["\\Seen"],
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )

    async def _update_email_flags(
        self,
        message_uid: str,
        mailbox: str,
        add_flags: List[str],
        remove_flags: List[str],
        ecosystem_id: Optional[int],
        provider_name: Optional[str],
    ) -> Dict[str, Any]:
        """Shared IMAP flag mutation helper."""
        import imaplib

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not message_uid:
            return {"status": "error", "error": "message_uid is required"}

        db = self._get_db_session()
        try:
            provider_row = self._get_email_provider_row(db, ecosystem_id, provider_name)
            if not provider_row:
                return {"status": "error", "error": "No active email provider configured"}
            inbound_config = self._get_imap_config(provider_row)
            imap = (
                imaplib.IMAP4_SSL(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
                if inbound_config.get("use_ssl", True)
                else imaplib.IMAP4(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
            )
            try:
                imap.login(inbound_config["imap_username"], inbound_config["imap_password"])
                status, _ = imap.select(mailbox)
                if status != "OK":
                    return {"status": "error", "error": f"Could not open mailbox {mailbox}"}
                for flag in add_flags:
                    imap.uid("store", message_uid, "+FLAGS", f"({flag})")
                for flag in remove_flags:
                    imap.uid("store", message_uid, "-FLAGS", f"({flag})")
                return {"status": "success", "message_uid": message_uid}
            finally:
                try:
                    imap.close()
                except Exception:
                    pass
                try:
                    imap.logout()
                except Exception:
                    pass
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception("Error updating email flags: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="move_email",
        title="Move Email",
        description="Move an email to a different mailbox/folder.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _move_email(
        self,
        message_uid: str,
        destination_mailbox: str,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Move an email to another IMAP mailbox."""
        import imaplib

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not message_uid or not destination_mailbox:
            return {"status": "error", "error": "message_uid and destination_mailbox are required"}

        db = self._get_db_session()
        try:
            provider_row = self._get_email_provider_row(db, ecosystem_id, provider_name)
            if not provider_row:
                return {"status": "error", "error": "No active email provider configured"}
            inbound_config = self._get_imap_config(provider_row)
            imap = (
                imaplib.IMAP4_SSL(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
                if inbound_config.get("use_ssl", True)
                else imaplib.IMAP4(
                    inbound_config["imap_host"],
                    inbound_config.get("imap_port", 993),
                    timeout=10,
                )
            )
            try:
                imap.login(inbound_config["imap_username"], inbound_config["imap_password"])
                status, _ = imap.select(mailbox)
                if status != "OK":
                    return {"status": "error", "error": f"Could not open mailbox {mailbox}"}
                copy_status, _ = imap.uid("copy", message_uid, destination_mailbox)
                if copy_status != "OK":
                    return {
                        "status": "error",
                        "error": f"Failed to copy message to mailbox {destination_mailbox}",
                    }
                imap.uid("store", message_uid, "+FLAGS", "(\\Deleted)")
                imap.expunge()
                return {
                    "status": "success",
                    "message_uid": message_uid,
                    "destination_mailbox": destination_mailbox,
                }
            finally:
                try:
                    imap.close()
                except Exception:
                    pass
                try:
                    imap.logout()
                except Exception:
                    pass
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.exception("Error moving email: %s", e)
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="archive_email",
        title="Archive Email",
        description="Archive an email by moving it to a configured archive mailbox.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _archive_email(
        self,
        message_uid: str,
        archive_mailbox: str = "Archive",
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Archive an email."""
        return await self._move_email(
            message_uid=message_uid,
            destination_mailbox=archive_mailbox,
            mailbox=mailbox,
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )

    @mcp_tool(
        name="label_email",
        title="Label Email",
        description="Apply a label by moving the email to a label-named mailbox.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _label_email(
        self,
        message_uid: str,
        label: str,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Best-effort label support via IMAP mailbox move semantics."""
        if not label:
            return {"status": "error", "error": "label is required"}
        return await self._move_email(
            message_uid=message_uid,
            destination_mailbox=label,
            mailbox=mailbox,
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )

    @mcp_tool(
        name="reply_to_email",
        title="Reply To Email",
        description=(
            "Reply to an email using the configured outbound email provider. "
            "Optional attachments use the same {file_id}/inline shape as send_email."
        ),
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _reply_to_email(
        self,
        message_uid: str,
        message: str,
        html_content: Optional[str] = None,
        attachments: Optional[List[Dict[str, Any]]] = None,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Reply to an existing email thread."""
        from modules.services.email_service import EmailService

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not message_uid or not message:
            return {"status": "error", "error": "message_uid and message are required"}

        email_result = await self._get_email(
            message_uid=message_uid,
            mailbox=mailbox,
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )
        if email_result.get("status") != "success":
            return email_result

        original = email_result["email"]
        subject = original.get("subject") or ""
        if not subject.lower().startswith("re:"):
            subject = f"Re: {subject}"

        db = self._get_db_session()
        try:
            try:
                resolved_attachments = await self._resolve_email_attachments(
                    db, ecosystem_id, attachments,
                )
            except ValueError as e:
                return {"status": "error", "error": str(e)}

            email_service = EmailService(db, ecosystem_id)
            send_result = await email_service.send_email(
                to=[original.get("from", {}).get("email")],
                subject=subject,
                body=message,
                body_html=html_content,
                attachments=resolved_attachments or None,
                headers={
                    "In-Reply-To": original.get("message_id") or "",
                    "References": " ".join(original.get("references") or [original.get("message_id") or ""]).strip(),
                },
                provider_name=provider_name,
            )
            if not send_result.success:
                return {"status": "error", "error": send_result.error_message or "Reply failed"}
            return {
                "status": "success",
                "message_id": send_result.message_id,
                "reply_to_message_uid": message_uid,
            }
        finally:
            db.close()

    @mcp_tool(
        name="forward_email",
        title="Forward Email",
        description="Forward an email to a new recipient.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _forward_email(
        self,
        message_uid: str,
        to_email: str,
        prepend_message: Optional[str] = None,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Forward an existing email."""
        from modules.services.email_service import EmailService

        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not message_uid or not to_email:
            return {"status": "error", "error": "message_uid and to_email are required"}

        email_result = await self._get_email(
            message_uid=message_uid,
            mailbox=mailbox,
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )
        if email_result.get("status") != "success":
            return email_result

        original = email_result["email"]
        forward_body = "\n\n".join(
            part for part in [
                prepend_message,
                "---------- Forwarded message ----------",
                f"From: {original.get('from', {}).get('raw')}",
                f"Date: {original.get('date')}",
                f"Subject: {original.get('subject')}",
                f"To: {original.get('to', {}).get('raw')}",
                "",
                original.get("body_text") or "",
            ] if part
        )

        db = self._get_db_session()
        try:
            email_service = EmailService(db, ecosystem_id)
            send_result = await email_service.send_email(
                to=[to_email],
                subject=f"Fwd: {original.get('subject') or ''}".strip(),
                body=forward_body,
                provider_name=provider_name,
            )
            if not send_result.success:
                return {"status": "error", "error": send_result.error_message or "Forward failed"}
            return {"status": "success", "message_id": send_result.message_id, "to": to_email}
        finally:
            db.close()

    @mcp_tool(
        name="get_email_thread",
        title="Get Email Thread",
        description="Best-effort thread reconstruction using subject and references.",
        estimated_duration=DurationEstimate.MODERATE,
        read_only=True,
    )
    async def _get_email_thread(
        self,
        message_uid: str,
        mailbox: str = "INBOX",
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Best-effort thread lookup for a mailbox email."""
        target_result = await self._get_email(
            message_uid=message_uid,
            mailbox=mailbox,
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )
        if target_result.get("status") != "success":
            return target_result

        target = target_result["email"]
        subject = (target.get("subject") or "").lower().removeprefix("re: ").removeprefix("fwd: ").strip()
        refs = set(target.get("references") or [])
        if target.get("message_id"):
            refs.add(target["message_id"])
        if target.get("in_reply_to"):
            refs.add(target["in_reply_to"])

        listing = await self._list_emails(
            limit=100,
            mailbox=mailbox,
            unread_only=False,
            ecosystem_id=ecosystem_id,
            provider_name=provider_name,
        )
        if listing.get("status") != "success":
            return listing

        thread = []
        for item in listing.get("emails", []):
            candidate_subject = (item.get("subject") or "").lower().removeprefix("re: ").removeprefix("fwd: ").strip()
            candidate_message_id = item.get("message_id")
            if candidate_subject == subject or (candidate_message_id and candidate_message_id in refs):
                thread.append(item)

        return {"status": "success", "thread": list(reversed(thread)), "count": len(thread)}

    @mcp_tool(
        name="create_draft",
        title="Create Draft",
        description="Create an in-platform email draft for later sending.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_draft(
        self,
        to_email: str,
        subject: str,
        message: str,
        html_content: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
        provider_name: Optional[str] = None,
    ) -> Dict[str, Any]:
        """Create a temporary draft payload."""
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not to_email or not subject or not message:
            return {"status": "error", "error": "to_email, subject, and message are required"}
        draft_id = str(uuid.uuid4())
        self._draft_store[draft_id] = {
            "to_email": to_email,
            "subject": subject,
            "message": message,
            "html_content": html_content,
            "ecosystem_id": ecosystem_id,
            "provider_name": provider_name,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        return {"status": "success", "draft_id": draft_id}

    @mcp_tool(
        name="send_draft",
        title="Send Draft",
        description="Send a previously created in-platform draft.",
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _send_draft(
        self,
        draft_id: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """Send a stored draft and remove it from the in-memory store."""
        draft = self._draft_store.get(draft_id)
        if not draft:
            return {"status": "not_found", "message": "Draft not found"}
        if ecosystem_id and draft.get("ecosystem_id") != ecosystem_id:
            return {"status": "error", "error": "Draft ecosystem does not match request"}

        result = await self._send_email(
            to_email=draft["to_email"],
            subject=draft["subject"],
            message=draft["message"],
            html_content=draft.get("html_content"),
            ecosystem_id=draft["ecosystem_id"],
        )
        if result.get("status") == "success":
            self._draft_store.pop(draft_id, None)
        return result

    @mcp_tool(
        name="list_notification_templates",
        title="List Templates",
        description="List available notification templates for emails and in-app notifications",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_notification_templates(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List available notification templates.

        Returns templates that can be used for sending structured notifications
        with variable substitution.

        Args:
            ecosystem_id: Optional ecosystem context (templates are system-wide)

        Returns:
            List of templates with their types, names, and variable placeholders
        """
        db = self._get_db_session()
        try:
            from modules.models import NotificationTemplate

            templates = db.query(NotificationTemplate).all()

            result = []
            for t in templates:
                result.append({
                    "type": t.type,
                    "name": t.name,
                    "description": t.description,
                    "title_template": t.title_template,
                    "message_template": t.message_template[:200] + "..." if len(t.message_template or "") > 200 else t.message_template,
                    "has_email_template": bool(t.email_subject_template),
                    "default_priority": t.default_priority,
                })

            return {
                "status": "success",
                "count": len(result),
                "templates": result,
            }

        except Exception as e:
            logger.exception(f"Error listing notification templates: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    async def _health_check(self) -> Dict[str, Any]:
        """Check the health status of the Communication MCP Server."""
        db = self._get_db_session()
        try:
            from sqlalchemy import text

            db.execute(text("SELECT 1"))

            return {
                "status": "healthy",
                "service": self.SERVER_NAME,
                "version": self.SERVER_VERSION,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "tools_count": len(self._tool_definitions),
            }
        except Exception as e:
            return {
                "status": "unhealthy",
                "service": self.SERVER_NAME,
                "error": str(e),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        finally:
            db.close()
