"""
Remote Agent Client

Client for invoking agents on remote LaborForge instances via federation.
"""

import logging
import time
import uuid
from datetime import datetime, timezone
from typing import Any, Dict, Optional

import httpx
from sqlalchemy.orm import Session

from modules.models import FederatedPeer, FederatedInvocationTrace
from modules.federation.signing import MAX_HOP_COUNT, sign_federation_request

from modules.federation.a2a_listing import extract_a2a_listings

logger = logging.getLogger(__name__)

# Synchronous A2A SendMessage executes the remote agent inline, so the call can
# take as long as a full agent turn (especially on local models). The 30s
# default timeout used for lightweight federation calls is far too short.
A2A_INVOKE_TIMEOUT = 300.0


def _extract_a2a_response_text(task: Dict[str, Any]) -> str:
    """Pull the agent's reply text out of an A2A task result.

    Prefers the last agent message in history (the authoritative turn output),
    falling back to artifacts. Skips the "No response generated" placeholder.
    Returns "" when nothing usable is present.
    """
    def _parts_text(parts) -> str:
        chunks = []
        for p in parts or []:
            if isinstance(p, dict) and p.get("text"):
                chunks.append(p["text"])
        return "\n".join(chunks)

    for msg in reversed(task.get("history") or task.get("messages") or []):
        if isinstance(msg, dict) and msg.get("role") == "agent":
            text = _parts_text(msg.get("parts"))
            if text:
                return text
    for artifact in task.get("artifacts") or []:
        text = _parts_text(artifact.get("parts"))
        if text and text.strip() != "No response generated":
            return text
    return ""


class RemoteAgentClient:
    """
    Client for invoking agents on remote LaborForge instances.

    Handles:
    - Signed request authentication
    - Invocation tracing
    - Hop counting and loop detection
    - Response time tracking
    - Error handling and retries
    """

    def __init__(
        self,
        db: Session,
        instance_service,  # PlatformInstanceService
        peer: FederatedPeer,
        timeout: float = 30.0,
    ):
        """
        Initialize remote agent client.

        Args:
            db: Database session
            instance_service: PlatformInstanceService for signing
            peer: The remote peer to communicate with
            timeout: HTTP timeout in seconds
        """
        self.db = db
        self.instance_service = instance_service
        self.peer = peer
        self.timeout = timeout

    def can_invoke(self) -> tuple[bool, Optional[str]]:
        """
        Check if we can invoke agents on this peer.

        Returns:
            Tuple of (can_invoke, reason_if_not)
        """
        if self.peer.trust_level == "blocked":
            return False, "Peer is blocked"

        if self.peer.trust_level not in ("trusted",):
            return False, f"Peer trust level '{self.peer.trust_level}' does not allow invocation"

        if not self.peer.is_reachable:
            return False, "Peer is not reachable"

        if not self.peer.allow_outbound_invocations:
            return False, "Outbound invocations disabled for this peer"

        if not self.peer.federation_enabled:
            return False, "Federation disabled on peer"

        return True, None

    async def invoke(
        self,
        ecosystem_slug: str,
        agent_slug: str,
        message: str,
        context: Optional[Dict[str, Any]] = None,
        trace_id: Optional[str] = None,
        hop_number: int = 0,
        invoker_agent_slug: Optional[str] = None,
    ) -> Dict[str, Any]:
        """
        Invoke an agent on the remote instance.

        Args:
            ecosystem_slug: Target ecosystem on remote instance
            agent_slug: Target agent slug
            message: Message to send to the agent
            context: Optional context dict (conversation_id, etc.)
            trace_id: Trace ID for request chain (generated if not provided)
            hop_number: Current hop in invocation chain
            invoker_agent_slug: Slug of local agent making the call (if any)

        Returns:
            Dict with response data including:
            - message: Agent's response
            - metadata: Response metadata
            - trace_id: The trace ID used

        Raises:
            FederationError: If invocation fails
        """
        # Normalize optional context so the .get() calls below are always safe,
        # even on the hop-0 path where callers omit context entirely.
        context = context or {}

        # Check if invocation is allowed
        can_invoke, reason = self.can_invoke()
        if not can_invoke:
            raise FederationError(f"Cannot invoke remote agent: {reason}")

        # Check hop limit
        if hop_number >= MAX_HOP_COUNT:
            raise FederationError(f"Max hop count exceeded: {hop_number}")

        # Generate trace ID if not provided
        if not trace_id:
            trace_id = str(uuid.uuid4())

        # Get our instance identity
        our_identity = self.instance_service.ensure_instance_identity()

        # Create invocation trace record
        trace = FederatedInvocationTrace(
            trace_id=trace_id,
            origin_instance_id=our_identity.instance_id if hop_number == 0 else context.get("origin_instance_id", our_identity.instance_id),
            origin_ecosystem_slug=context.get("origin_ecosystem_slug") if hop_number > 0 else None,
            origin_agent_slug=invoker_agent_slug if hop_number == 0 else context.get("origin_agent_slug"),
            from_instance_id=None if hop_number == 0 else our_identity.instance_id,
            from_agent_slug=invoker_agent_slug,
            hop_number=hop_number,
            to_instance_id=self.peer.instance_id,
            to_ecosystem_slug=ecosystem_slug,
            to_agent_slug=agent_slug,
            request_message_preview=message[:500] if message else None,
            received_at=datetime.now(timezone.utc),
            status="pending",
        )
        self.db.add(trace)
        self.db.commit()

        try:
            # Build the A2A JSON-RPC SendMessage request. The peer's A2A server is
            # a JSON-RPC 2.0 endpoint at /a2a/v1/ (method "SendMessage"); the
            # target agent is selected via configuration.skillId. Caller identity
            # rides the X-Federation-* / X-A2A-Agent-ID headers that the server's
            # _extract_caller_info reads. (The endpoint does not verify a request
            # signature today — inbound-signature verification is a separate
            # hardening item; the old body-embedded signature went to a REST path
            # that never existed, so every federated invocation 404'd.)
            rpc_request = {
                "jsonrpc": "2.0",
                "id": trace_id,
                "method": "SendMessage",
                "params": {
                    "message": {
                        "role": "user",
                        "parts": [{"kind": "text", "text": message}],
                        "messageId": str(uuid.uuid4()),
                    },
                    "configuration": {"skillId": agent_slug},
                    "metadata": {
                        "invoker_type": "instance",
                        "ecosystem_slug": ecosystem_slug,
                        "origin_instance_id": our_identity.instance_id if hop_number == 0 else context.get("origin_instance_id"),
                        "origin_ecosystem_slug": context.get("origin_ecosystem_slug"),
                        "origin_agent_slug": invoker_agent_slug or context.get("origin_agent_slug"),
                        "trace_id": trace_id,
                        "hop_number": hop_number,
                    },
                },
            }

            # Sign the request body so the peer can VERIFY our identity (Ed25519
            # over the canonical body via the embedded `federation` block). The
            # peer anonymizes any caller whose signature doesn't match the
            # claimed instance's public key — this is what blocks header-only
            # impersonation of a trusted peer.
            rpc_request = sign_federation_request(
                rpc_request, self.instance_service, trace_id, hop_number
            )

            headers = {
                "Content-Type": "application/json",
                "Accept": "application/json",
                "X-Federation-Instance-ID": our_identity.instance_id,
                "X-Federation-Trace-ID": trace_id,
                "X-Federation-Hop": str(hop_number),
            }
            if invoker_agent_slug:
                headers["X-A2A-Agent-ID"] = invoker_agent_slug

            url = f"{self.peer.base_url.rstrip('/')}/a2a/v1/"

            # SendMessage runs the remote agent synchronously, so use a generous
            # timeout (a full agent turn, esp. on local models, dwarfs the 30s
            # default used for lightweight calls).
            invoke_timeout = max(self.timeout, A2A_INVOKE_TIMEOUT)

            trace.started_at = datetime.now(timezone.utc)
            trace.status = "executing"
            self.db.commit()

            start_time = time.time()

            async with httpx.AsyncClient(timeout=invoke_timeout) as client:
                response = await client.post(url, json=rpc_request, headers=headers)

            elapsed_ms = int((time.time() - start_time) * 1000)

            # Update peer stats
            self.peer.record_request_sent()
            self.peer.record_invocation(
                direction="sent",
                success=response.status_code == 200,
                response_time_ms=elapsed_ms,
            )

            if response.status_code != 200:
                error_msg = f"Remote invocation failed: HTTP {response.status_code}: {response.text[:200]}"
                trace.status = "failed"
                trace.completed_at = datetime.now(timezone.utc)
                trace.response_time_ms = elapsed_ms
                trace.error_message = error_msg
                self.db.commit()
                raise FederationError(error_msg)

            data = response.json()

            # JSON-RPC error envelope (method-not-found, internal error, …)
            if isinstance(data, dict) and data.get("error"):
                err = data["error"]
                error_msg = f"Remote invocation failed: {err.get('message', err) if isinstance(err, dict) else err}"
                trace.status = "failed"
                trace.completed_at = datetime.now(timezone.utc)
                trace.response_time_ms = elapsed_ms
                trace.error_message = error_msg
                self.db.commit()
                raise FederationError(error_msg)

            task = (data.get("result") if isinstance(data, dict) else None) or {}
            response_text = _extract_a2a_response_text(task)

            trace.status = "completed"
            trace.completed_at = datetime.now(timezone.utc)
            trace.response_time_ms = elapsed_ms
            self.db.commit()

            logger.info(
                f"[Federation] Invoked {agent_slug}@{self.peer.instance_id[:8]}... "
                f"in {elapsed_ms}ms (trace={trace_id[:8]}...)"
            )

            return {
                "message": response_text,
                "task": task,
                "trace_id": trace_id,
                "hop_number": hop_number,
                "remote_instance_id": self.peer.instance_id,
            }

        except httpx.TimeoutException:
            trace.status = "timeout"
            trace.completed_at = datetime.now(timezone.utc)
            trace.error_message = f"Request timed out after {self.timeout}s"
            self.db.commit()

            self.peer.record_invocation(direction="sent", success=False)
            raise FederationError(f"Remote invocation timed out after {self.timeout}s")

        except httpx.RequestError as e:
            trace.status = "failed"
            trace.completed_at = datetime.now(timezone.utc)
            trace.error_message = str(e)
            self.db.commit()

            self.peer.record_invocation(direction="sent", success=False)
            raise FederationError(f"Remote invocation failed: {e}")

        except FederationError:
            raise

        except Exception as e:
            trace.status = "failed"
            trace.completed_at = datetime.now(timezone.utc)
            trace.error_message = str(e)
            self.db.commit()

            logger.exception(f"[Federation] Unexpected error during remote invocation: {e}")
            raise FederationError(f"Remote invocation failed: {e}")

    async def search_agents(
        self,
        query: Optional[str] = None,
        limit: int = 20,
    ) -> Dict[str, Any]:
        """
        Search for agents on the remote instance via A2A.

        Args:
            query: Optional search query
            limit: Maximum number of agents to return

        Returns:
            Dict with agents list and metadata
        """
        if not self.peer.is_reachable:
            raise FederationError("Peer is not reachable")

        if not self.peer.a2a_enabled:
            raise FederationError("A2A not enabled on peer")

        url = f"{self.peer.base_url.rstrip('/')}/a2a/v1/skills"
        params = {"limit": limit}
        if query:
            params["search"] = query

        try:
            async with httpx.AsyncClient(timeout=self.timeout) as client:
                response = await client.get(url, params=params)

            self.peer.record_request_sent()

            if response.status_code == 200:
                data = response.json()
                agents = extract_a2a_listings(data)
                data = {**data, "agents": agents}
                # Add source metadata to each agent
                for agent in agents:
                    agent["_source_instance_id"] = self.peer.instance_id
                    agent["_source_url"] = self.peer.base_url
                return data
            else:
                raise FederationError(f"Agent search failed: HTTP {response.status_code}")

        except httpx.TimeoutException:
            raise FederationError(f"Agent search timed out after {self.timeout}s")
        except httpx.RequestError as e:
            raise FederationError(f"Agent search failed: {e}")


class FederationError(Exception):
    """Exception raised for federation-related errors."""
    pass


def get_remote_client(
    db: Session,
    peer_instance_id: str,
    instance_service=None,
) -> RemoteAgentClient:
    """
    Get a RemoteAgentClient for a peer by instance ID.

    Args:
        db: Database session
        peer_instance_id: The instance ID of the peer
        instance_service: Optional PlatformInstanceService (created if not provided)

    Returns:
        RemoteAgentClient configured for the peer

    Raises:
        FederationError: If peer not found or not invocable
    """
    peer = db.query(FederatedPeer).filter(
        FederatedPeer.instance_id == peer_instance_id
    ).first()

    if not peer:
        raise FederationError(f"Peer not found: {peer_instance_id}")

    if instance_service is None:
        from modules.services.platform_instance_service import PlatformInstanceService
        instance_service = PlatformInstanceService(db)

    return RemoteAgentClient(
        db=db,
        instance_service=instance_service,
        peer=peer,
    )


async def invoke_remote_agent(
    db: Session,
    peer_instance_id: str,
    ecosystem_slug: str,
    agent_slug: str,
    message: str,
    context: Optional[Dict[str, Any]] = None,
    trace_id: Optional[str] = None,
    hop_number: int = 0,
) -> Dict[str, Any]:
    """
    Convenience function to invoke a remote agent.

    Args:
        db: Database session
        peer_instance_id: Instance ID of the peer
        ecosystem_slug: Target ecosystem
        agent_slug: Target agent
        message: Message to send
        context: Optional context dict
        trace_id: Optional trace ID
        hop_number: Current hop number

    Returns:
        Agent response dict
    """
    client = get_remote_client(db, peer_instance_id)
    return await client.invoke(
        ecosystem_slug=ecosystem_slug,
        agent_slug=agent_slug,
        message=message,
        context=context,
        trace_id=trace_id,
        hop_number=hop_number,
    )
