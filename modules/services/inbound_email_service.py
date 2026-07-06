"""
Inbound Email Service

Service for processing inbound emails and creating agent conversations.
Handles email threading, conversation creation, and agent response triggering.
"""

import logging
from typing import Any, Dict, Optional
from datetime import datetime, timedelta, timezone
import uuid
from sqlalchemy.orm import Session

from modules.models import Agent, Conversation, Message
from modules.email_providers.base import InboundEmail
from modules.services.agent_email_routing_service import resolve_outbound_email_route

logger = logging.getLogger(__name__)


class InboundEmailService:
    """
    Service for processing inbound emails.
    
    Responsibilities:
    - Find or create conversations from emails
    - Add email as message to conversation
    - Trigger agent response
    - Handle email threading (reply chains)
    """
    
    def __init__(self, db: Session, ecosystem_id: int):
        self.db = db
        self.ecosystem_id = ecosystem_id
    
    async def process_inbound_email(
        self,
        agent: Agent,
        inbound_email: InboundEmail,
        mailbox_binding_id: Optional[int] = None,
        email_provider_id: Optional[int] = None,
    ) -> Conversation:
        """
        Process an inbound email and create/update conversation.
        
        Flow:
        1. Find existing conversation (by thread or create new)
        2. Add email as user message
        3. Trigger agent response (async)
        4. Return conversation
        
        Args:
            agent: Agent that received the email
            inbound_email: Parsed inbound email data
        
        Returns:
            Conversation object (new or existing)
        """
        try:
            logger.info(
                f"Processing inbound email for agent {agent.slug}: "
                f"from={inbound_email.from_email}, subject={inbound_email.subject}"
            )
            
            # Find or create conversation
            conversation = await self._find_or_create_conversation(
                agent,
                inbound_email,
                mailbox_binding_id=mailbox_binding_id,
                email_provider_id=email_provider_id,
            )
            
            # Add email as message
            message = self._add_email_as_message(conversation, inbound_email)
            
            # Trigger agent response (async, don't wait)
            await self._trigger_agent_response(conversation, agent, message)
            
            logger.info(
                f"Successfully processed inbound email: conversation_id={conversation.id}"
            )
            
            return conversation
            
        except Exception as e:
            logger.error(f"Failed to process inbound email: {e}", exc_info=True)
            raise
    
    async def _find_or_create_conversation(
        self,
        agent: Agent,
        inbound_email: InboundEmail,
        mailbox_binding_id: Optional[int] = None,
        email_provider_id: Optional[int] = None,
    ) -> Conversation:
        """
        Find existing conversation or create new one.
        
        Matching strategy:
        1. If email has In-Reply-To header, try to find by message_id
        2. If not found, search by sender + subject (within 24 hours)
        3. If not found, create new conversation
        
        Args:
            agent: Agent receiving the email
            inbound_email: Inbound email data
        
        Returns:
            Conversation (existing or new)
        """
        existing_conversation = None
        
        # Strategy 1: Match by In-Reply-To header (reply to existing conversation)
        if inbound_email.in_reply_to:
            existing_message = self.db.query(Message).filter(
                Message.conversation_id.isnot(None)
            ).filter(
                Message.message_metadata["email_message_id"].astext == inbound_email.in_reply_to
            ).first()
            
            if existing_message and existing_message.conversation:
                existing_conversation = existing_message.conversation
                logger.info(
                    f"Found existing conversation by In-Reply-To: "
                    f"conversation_id={existing_conversation.id}"
                )
        
        # Strategy 2: Match by sender + subject (recent emails)
        if not existing_conversation:
            # Clean subject (remove Re:, Fwd:, etc.)
            clean_subject = self._clean_email_subject(inbound_email.subject)
            
            # Search for recent conversations with same sender and subject
            cutoff = datetime.now(timezone.utc) - timedelta(days=1)
            
            recent_conversations = self.db.query(Conversation).filter(
                Conversation.agent_id == agent.id,
                Conversation.created_at >= cutoff
            ).all()
            
            for conv in recent_conversations:
                # Check if any message in this conversation is from the same sender
                # and has similar subject
                matching_message = self.db.query(Message).filter(
                    Message.conversation_id == conv.id,
                    Message.role == "user",
                    Message.message_metadata["email_from"].astext == inbound_email.from_email
                ).first()
                
                if matching_message:
                    # Check if subjects match (fuzzy)
                    stored_subject = (matching_message.message_metadata or {}).get("email_subject", "")
                    if self._subjects_match(clean_subject, stored_subject):
                        existing_conversation = conv
                        logger.info(
                            f"Found existing conversation by sender+subject: "
                            f"conversation_id={existing_conversation.id}"
                        )
                        break
        
        # Strategy 3: Create new conversation
        if not existing_conversation:
            conversation = Conversation(
                ecosystem_id=self.ecosystem_id,
                agent_id=agent.id,
                title=inbound_email.subject or f"Email from {inbound_email.from_email}",
                status="active",
                conversation_type="user-agent",
                langgraph_thread_id=str(uuid.uuid4()),
                conversation_metadata={
                    "channel": "email",
                    "email": {
                        "from": inbound_email.from_email,
                        "to": inbound_email.to_email,
                        "subject": inbound_email.subject,
                        "mailbox_binding_id": mailbox_binding_id,
                        "email_provider_id": email_provider_id,
                        "message_id": inbound_email.message_id,
                        "in_reply_to": inbound_email.in_reply_to,
                        "references": inbound_email.references,
                        "received_at": inbound_email.received_at.isoformat() if getattr(inbound_email, "received_at", None) else None,
                    },
                },
            )
            self.db.add(conversation)
            self.db.flush()  # Get conversation.id
            
            logger.info(f"Created new email conversation: conversation_id={conversation.id}")
            return conversation
        
        # Update existing conversation timestamp
        try:
            existing_conversation.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        self.db.add(existing_conversation)
        
        return existing_conversation
    
    def _add_email_as_message(
        self,
        conversation: Conversation,
        inbound_email: InboundEmail
    ) -> Message:
        """
        Add inbound email as user message to conversation.

        Args:
            conversation: Conversation to add message to
            inbound_email: Email data

        Returns:
            Created Message object
        """
        # Build message content
        content = inbound_email.body_text

        # Add attachment info to content
        if inbound_email.attachments:
            attachment_info = "\n\n[Attachments:\n"
            for att in inbound_email.attachments:
                attachment_info += f"  - {att.filename} ({att.content_type}, {len(att.content)} bytes)\n"
            attachment_info += "]"
            content += attachment_info

        # Structured auth-field extraction (OTP codes, magic links,
        # verification links). Pre-parsed onto the Message metadata so
        # downstream tooling — the wait_for_email MCP tool, audit
        # logging, agent prompts — can read structured fields instead
        # of re-parsing the body. Failure here is non-fatal: a bad
        # extractor run shouldn't drop a real inbound email on the
        # floor, it just means the auth fields stay empty.
        auth_metadata: Dict[str, Any] = {}
        try:
            from modules.services.inbound_email_parser import extract_auth_signals

            extraction = extract_auth_signals(
                body_text=inbound_email.body_text or "",
                body_html=inbound_email.body_html,
                sender_email=inbound_email.from_email,
            )
            auth_metadata = extraction.to_metadata_dict()
        except Exception as e:
            logger.warning(
                "Inbound auth extraction failed for message from %s: %s",
                inbound_email.from_email, e,
            )

        # Create message
        message_metadata = {
            "email_from": inbound_email.from_email,
            "email_from_name": inbound_email.from_name,
            "email_to": inbound_email.to_email,
            "mailbox_binding_id": (
                (conversation.conversation_metadata or {}).get("email", {}).get("mailbox_binding_id")
            ),
            "email_provider_id": (
                (conversation.conversation_metadata or {}).get("email", {}).get("email_provider_id")
            ),
            "email_subject": inbound_email.subject,
            "email_message_id": inbound_email.message_id,
            "email_in_reply_to": inbound_email.in_reply_to,
            "email_references": inbound_email.references,
            "email_cc": inbound_email.cc,
            "email_html": inbound_email.body_html,
            "email_provider": inbound_email.provider_name,
            "email_received_at": inbound_email.received_at.isoformat(),
            "has_attachments": len(inbound_email.attachments) > 0,
            "attachment_count": len(inbound_email.attachments),
            "spam_score": inbound_email.spam_score,
            "spf_result": inbound_email.spf_result,
            "dkim_result": inbound_email.dkim_result
        }
        # Merge auth extraction last — its keys are ``email_auth_*`` /
        # ``email_otp_*`` / ``email_magic_*`` / ``email_verification_*``
        # which never collide with the base email_* keys above.
        message_metadata.update(auth_metadata)

        message = Message(
            conversation_id=conversation.id,
            sender="user",
            role="user",
            content=content,
            sender_type="external_email",
            content_type="text",
            message_metadata=message_metadata,
            created_at=datetime.now(timezone.utc)
        )
        
        self.db.add(message)
        try:
            # message_count is maintained by the after_insert listener on
            # commit; only updated_at (not listener-owned) is touched here.
            conversation.updated_at = datetime.now(timezone.utc)
        except Exception:
            pass
        self.db.commit()
        
        logger.info(f"Added email as message: message_id={message.id}")
        
        return message
    
    async def _trigger_agent_response(
        self,
        conversation: Conversation,
        agent: Agent,
        user_message: Message
    ):
        """
        Trigger agent response to email (async, don't wait).
        
        Creates a task to:
        1. Generate agent response using LangGraph
        2. Send response email via outbound provider
        
        Args:
            conversation: Conversation
            agent: Agent to respond
            user_message: User's email message
        """
        try:
            # Activity control gate: inbound email auto-response should stop when paused.
            try:
                from modules.activity_control.gates import check_activity_allowed
                decision = check_activity_allowed(
                    self.db,
                    ecosystem_id=int(self.ecosystem_id),
                    category="inbound_email",
                    agent_id=int(agent.id),
                    conversation_id=int(conversation.id),
                )
                if not decision.allowed:
                    logger.info(
                        "Skipping inbound email auto-response: activity paused (%s): %s",
                        decision.scope,
                        decision.reason,
                    )
                    return
            except Exception:
                pass

            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority
            
            logger.info(
                f"Triggering agent response: agent_id={agent.id}, "
                f"conversation_id={conversation.id}"
            )

            # Execute agent and accumulate streamed content into an email body.
            executor = ConversationGraphExecutor(self.db)
            response_text_parts: list[str] = []
            blocked = False

            async for chunk in executor.execute_turn(
                conversation=conversation,
                user_message=user_message.content,
                user=None,
                metadata={
                    "activity_category": "inbound_email",
                    "channel": "email",
                },
                priority=LLMPriority.HIGH,
            ):
                if not isinstance(chunk, dict):
                    continue
                if chunk.get("type") == "activity_blocked":
                    blocked = True
                if chunk.get("type") in ("message", "content") and isinstance(chunk.get("content"), str):
                    response_text_parts.append(chunk["content"])
                if chunk.get("type") == "streaming_complete":
                    # Even on failure, don't send an email.
                    if chunk.get("success") is False:
                        blocked = True
                    break

            if blocked:
                logger.info("Inbound email response suppressed (blocked or failed).")
                return

            response = "".join(response_text_parts).strip()
            if not response:
                logger.info("No response generated for inbound email; skipping outbound send.")
                return
            
            # Send email response
            await self._send_email_response(
                agent=agent,
                conversation=conversation,
                user_message=user_message,
                agent_response=response
            )
            
            logger.info(f"Agent response sent successfully")
            
        except Exception as e:
            logger.error(f"Failed to trigger agent response: {e}", exc_info=True)
            # Don't raise - we don't want to fail the webhook if agent response fails
    
    async def _send_email_response(
        self,
        agent: Agent,
        conversation: Conversation,
        user_message: Message,
        agent_response: str
    ):
        """
        Send agent's response via email.
        
        Args:
            agent: Agent sending the response
            conversation: Conversation
            user_message: Original email message
            agent_response: Agent's response text
        """
        try:
            from modules.services.email_service import EmailService
            
            # Get email metadata from user message
            meta = user_message.message_metadata or {}
            from_email = meta.get("email_from")
            subject = meta.get("email_subject", "")
            message_id = meta.get("email_message_id")
            mailbox_binding_id = meta.get("mailbox_binding_id")
            email_provider_id = meta.get("email_provider_id")
            inbound_to = meta.get("email_to")
            
            if not from_email:
                logger.warning("Cannot send email response: no from_email in metadata")
                return
            
            # Build reply subject
            reply_subject = f"Re: {subject}" if not subject.startswith("Re:") else subject
            
            email_service = EmailService(self.db, self.ecosystem_id)

            route = resolve_outbound_email_route(
                self.db,
                self.ecosystem_id,
                agent.id,
                binding_id=mailbox_binding_id,
                mailbox_address=inbound_to,
                provider_id=email_provider_id,
            )

            if route:
                sender_address = route.binding.email_address or route.binding.mailbox_id
                result = await email_service.send_email(
                    to=[from_email],
                    subject=reply_subject,
                    body=agent_response,
                    from_address=sender_address,
                    from_name=agent.name,
                    reply_to=sender_address,
                    headers={
                        "In-Reply-To": message_id,
                        "References": message_id
                    } if message_id else {},
                    provider_id=route.provider.id,
                    metadata={
                        "agent_id": agent.id,
                        "mailbox_binding_id": route.binding.id,
                    },
                )
            elif agent.email:
                result = await email_service.send_email(
                    to=[from_email],
                    subject=reply_subject,
                    body=agent_response,
                    from_address=agent.email,
                    from_name=agent.name,
                    reply_to=agent.email,
                    headers={
                        "In-Reply-To": message_id,
                        "References": message_id
                    } if message_id else {},
                    metadata={"agent_id": agent.id},
                )
            else:
                logger.warning(
                    "Cannot send email response: no bound mailbox or agent email for agent %s",
                    agent.slug,
                )
                return
            
            if result.success:
                logger.info(f"Email response sent: message_id={result.message_id}")
            else:
                logger.error(f"Failed to send email response: {result.error_message}")
            
        except Exception as e:
            logger.error(f"Failed to send email response: {e}", exc_info=True)
    
    def _clean_email_subject(self, subject: str) -> str:
        """
        Clean email subject by removing Re:, Fwd:, etc.
        
        Args:
            subject: Raw subject line
        
        Returns:
            Cleaned subject
        """
        if not subject:
            return ""
        
        # Remove common prefixes
        prefixes = ["re:", "fwd:", "fw:", "aw:", "reply:", "forward:"]
        cleaned = subject.lower().strip()
        
        for prefix in prefixes:
            if cleaned.startswith(prefix):
                cleaned = cleaned[len(prefix):].strip()
        
        return cleaned
    
    def _subjects_match(self, subject1: str, subject2: str) -> bool:
        """
        Check if two subjects match (fuzzy matching).
        
        Args:
            subject1: First subject
            subject2: Second subject
        
        Returns:
            True if subjects match
        """
        clean1 = self._clean_email_subject(subject1).lower()
        clean2 = self._clean_email_subject(subject2).lower()
        
        # Exact match
        if clean1 == clean2:
            return True
        
        # One contains the other
        if clean1 in clean2 or clean2 in clean1:
            return True
        
        return False

