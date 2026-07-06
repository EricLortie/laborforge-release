"""End-to-end federation + A2A round-trip coverage.

These tests exercise the full agent-facing flow:

  agent
    -> FederationServer.invoke_remote_agent (MCP tool)
       -> RemoteAgentClient.invoke()
          -> httpx POST to peer's /a2a/v1/skills/agent:{slug}/invoke
          -> response back through the trace record

The transport (httpx), the DB session, and the platform instance service
(which signs requests) are mocked, so the test runs under bare pytest in
a worktree without the test stack. The shape of the round-trip and the
trust-gating decisions are what's actually covered.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_peer(
    *,
    instance_id="peer-1",
    base_url="https://peer.example.com",
    trust_level="trusted",
    is_reachable=True,
    allow_outbound=True,
    federation_enabled=True,
    a2a_enabled=True,
):
    """Build a fake FederatedPeer ORM row with the bits the client touches."""
    peer = MagicMock()
    peer.instance_id = instance_id
    peer.base_url = base_url
    peer.trust_level = trust_level
    peer.is_reachable = is_reachable
    peer.allow_outbound_invocations = allow_outbound
    peer.federation_enabled = federation_enabled
    peer.a2a_enabled = a2a_enabled
    peer.display_name = f"Peer {instance_id}"
    peer.description = "test peer"
    peer.reputation_score = 0.95
    peer.last_seen = datetime.now(timezone.utc)
    peer.protocol_version = "1.0"
    peer.capabilities = {}
    peer.first_seen = datetime.now(timezone.utc)
    peer.requests_sent = 0
    peer.requests_received = 0
    peer.invocations_sent = 0
    peer.invocations_received = 0
    peer.invocations_succeeded = 0
    peer.invocations_failed = 0
    peer.average_response_time_ms = 50
    peer.allow_inbound_invocations = True
    # The client calls these methods on the peer; we don't care what they do.
    peer.record_request_sent = MagicMock()
    peer.record_invocation = MagicMock()
    return peer


def _make_db_with_peer(peer):
    """Build a mock DB session whose query(FederatedPeer).filter(...).first() returns peer."""
    db = MagicMock()

    def _query(model, *_args, **_kwargs):
        chain = MagicMock()
        chain.filter.return_value.first.return_value = peer
        return chain

    db.query.side_effect = _query
    return db


def _make_instance_service(instance_id="local-instance"):
    svc = MagicMock()
    svc.ensure_instance_identity = MagicMock(
        return_value=SimpleNamespace(instance_id=instance_id)
    )
    return svc


def _httpx_response(*, status_code=200, json_body=None, text=""):
    response = MagicMock()
    response.status_code = status_code
    response.json = MagicMock(return_value=json_body or {})
    response.text = text
    return response


# ---------------------------------------------------------------------------
# RemoteAgentClient.can_invoke — trust gating
# ---------------------------------------------------------------------------


class TestCanInvokeGating:
    def test_trusted_reachable_peer_allowed(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer()
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        ok, reason = client.can_invoke()
        assert ok is True
        assert reason is None

    def test_blocked_peer_refused(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer(trust_level="blocked")
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        ok, reason = client.can_invoke()
        assert ok is False
        assert "blocked" in reason.lower()

    def test_unknown_peer_refused(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer(trust_level="unknown")
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        ok, reason = client.can_invoke()
        assert ok is False
        assert "unknown" in reason.lower() or "trust" in reason.lower()

    def test_verified_peer_refused_for_invocation(self):
        """Verified peers can be searched but not invoked. Only 'trusted' invokes."""
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer(trust_level="verified")
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        ok, reason = client.can_invoke()
        assert ok is False

    def test_unreachable_peer_refused(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer(is_reachable=False)
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        ok, reason = client.can_invoke()
        assert ok is False
        assert "reach" in reason.lower()

    def test_outbound_disabled_refused(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer(allow_outbound=False)
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        ok, reason = client.can_invoke()
        assert ok is False
        assert "outbound" in reason.lower()

    def test_federation_disabled_on_peer_refused(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer(federation_enabled=False)
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        ok, reason = client.can_invoke()
        assert ok is False


# ---------------------------------------------------------------------------
# RemoteAgentClient.invoke — the full A2A round-trip
# ---------------------------------------------------------------------------


class TestRemoteInvokeRoundTrip:
    @pytest.mark.asyncio
    async def test_happy_path_posts_to_a2a_endpoint_and_returns_response(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer()
        db = MagicMock()
        client = RemoteAgentClient(db, _make_instance_service(), peer)

        response_body = {
            "message": "Hello from the remote agent",
            "metadata": {"agent_slug": "research-agent"},
        }

        async_client = MagicMock()
        async_client.__aenter__ = AsyncMock(return_value=async_client)
        async_client.__aexit__ = AsyncMock(return_value=None)
        async_client.post = AsyncMock(return_value=_httpx_response(json_body=response_body))

        with patch(
            "modules.federation.remote_client.httpx.AsyncClient",
            return_value=async_client,
        ), patch(
            "modules.federation.remote_client.sign_federation_request",
            side_effect=lambda payload, **_kw: {**payload, "_signed": True},
        ):
            result = await client.invoke(
                ecosystem_slug="research-eco",
                agent_slug="research-agent",
                message="What's the latest on quantum cryptography?",
            )

        # The MCP tool's caller relies on these fields, so lock them in.
        assert result["message"] == "Hello from the remote agent"
        assert result["remote_instance_id"] == "peer-1"
        assert "trace_id" in result
        assert result["hop_number"] == 0

        # POST went to the right A2A skill-invoke URL.
        post_url = async_client.post.await_args.args[0]
        assert post_url == "https://peer.example.com/a2a/v1/skills/agent:research-agent/invoke"

        # The signed payload was sent (via the json= kwarg).
        kwargs = async_client.post.await_args.kwargs
        assert kwargs["json"]["_signed"] is True

        # Peer stats were updated for a successful invocation.
        peer.record_request_sent.assert_called_once()
        peer.record_invocation.assert_called_once()
        invocation_call = peer.record_invocation.call_args.kwargs
        assert invocation_call["direction"] == "sent"
        assert invocation_call["success"] is True

    @pytest.mark.asyncio
    async def test_refused_when_peer_untrusted(self):
        from modules.federation.remote_client import RemoteAgentClient, FederationError

        peer = _make_peer(trust_level="unknown")
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        with pytest.raises(FederationError, match="Cannot invoke"):
            await client.invoke(
                ecosystem_slug="x", agent_slug="y", message="hi",
            )

    @pytest.mark.asyncio
    async def test_hop_limit_refused(self):
        from modules.federation.remote_client import (
            FederationError,
            RemoteAgentClient,
        )
        from modules.federation.signing import MAX_HOP_COUNT

        peer = _make_peer()
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        with pytest.raises(FederationError, match="hop"):
            await client.invoke(
                ecosystem_slug="x",
                agent_slug="y",
                message="hi",
                hop_number=MAX_HOP_COUNT,
            )

    @pytest.mark.asyncio
    async def test_peer_returns_500_raises_federation_error(self):
        from modules.federation.remote_client import (
            FederationError,
            RemoteAgentClient,
        )

        peer = _make_peer()
        db = MagicMock()
        client = RemoteAgentClient(db, _make_instance_service(), peer)

        async_client = MagicMock()
        async_client.__aenter__ = AsyncMock(return_value=async_client)
        async_client.__aexit__ = AsyncMock(return_value=None)
        async_client.post = AsyncMock(
            return_value=_httpx_response(
                status_code=500,
                json_body={"detail": "internal error"},
                text='{"detail":"internal error"}',
            )
        )

        with patch(
            "modules.federation.remote_client.httpx.AsyncClient",
            return_value=async_client,
        ), patch(
            "modules.federation.remote_client.sign_federation_request",
            side_effect=lambda payload, **_kw: payload,
        ):
            with pytest.raises(FederationError, match="HTTP 500"):
                await client.invoke(
                    ecosystem_slug="x", agent_slug="y", message="hi",
                )

    @pytest.mark.asyncio
    async def test_timeout_raises_federation_error(self):
        import httpx as _httpx

        from modules.federation.remote_client import (
            FederationError,
            RemoteAgentClient,
        )

        peer = _make_peer()
        db = MagicMock()
        client = RemoteAgentClient(db, _make_instance_service(), peer, timeout=0.5)

        async_client = MagicMock()
        async_client.__aenter__ = AsyncMock(return_value=async_client)
        async_client.__aexit__ = AsyncMock(return_value=None)
        async_client.post = AsyncMock(side_effect=_httpx.TimeoutException("slow"))

        with patch(
            "modules.federation.remote_client.httpx.AsyncClient",
            return_value=async_client,
        ), patch(
            "modules.federation.remote_client.sign_federation_request",
            side_effect=lambda payload, **_kw: payload,
        ):
            with pytest.raises(FederationError, match="timed out"):
                await client.invoke(
                    ecosystem_slug="x", agent_slug="y", message="hi",
                )

        # Failed-invocation stats were still recorded.
        peer.record_invocation.assert_called_once()
        assert peer.record_invocation.call_args.kwargs["success"] is False


# ---------------------------------------------------------------------------
# RemoteAgentClient.search_agents — A2A discovery round-trip
# ---------------------------------------------------------------------------


class TestRemoteSearchRoundTrip:
    @pytest.mark.asyncio
    async def test_search_agents_hits_a2a_skills_endpoint(self):
        from modules.federation.remote_client import RemoteAgentClient

        peer = _make_peer()
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        body = {
            "agents": [
                {"id": "agent:research", "name": "Research Agent"},
                {"id": "agent:ops", "name": "Ops Agent"},
            ],
        }

        async_client = MagicMock()
        async_client.__aenter__ = AsyncMock(return_value=async_client)
        async_client.__aexit__ = AsyncMock(return_value=None)
        async_client.get = AsyncMock(return_value=_httpx_response(json_body=body))

        with patch(
            "modules.federation.remote_client.httpx.AsyncClient",
            return_value=async_client,
        ):
            result = await client.search_agents(query="research", limit=5)

        get_url = async_client.get.await_args.args[0]
        assert get_url == "https://peer.example.com/a2a/v1/skills"

        get_kwargs = async_client.get.await_args.kwargs
        assert get_kwargs["params"]["q"] == "research"
        assert get_kwargs["params"]["limit"] == 5

        # Each agent gets tagged with source attribution so federated_search
        # can show where results came from.
        for agent in result["agents"]:
            assert agent["_source_instance_id"] == "peer-1"
            assert agent["_source_url"] == "https://peer.example.com"

    @pytest.mark.asyncio
    async def test_search_refused_when_peer_unreachable(self):
        from modules.federation.remote_client import (
            FederationError,
            RemoteAgentClient,
        )

        peer = _make_peer(is_reachable=False)
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        with pytest.raises(FederationError, match="not reachable"):
            await client.search_agents(query="x")

    @pytest.mark.asyncio
    async def test_search_refused_when_a2a_disabled_on_peer(self):
        from modules.federation.remote_client import (
            FederationError,
            RemoteAgentClient,
        )

        peer = _make_peer(a2a_enabled=False)
        client = RemoteAgentClient(MagicMock(), _make_instance_service(), peer)

        with pytest.raises(FederationError, match="A2A"):
            await client.search_agents()


# ---------------------------------------------------------------------------
# FederationServer MCP tool wrapping — the full agent-facing path
# ---------------------------------------------------------------------------


class TestFederationServerInvokeTool:
    """End-to-end through the MCP tool surface, with mocked remote_client."""

    @pytest.mark.asyncio
    async def test_invoke_remote_agent_tool_returns_structured_success(self):
        from modules.mcp_servers.federation.server import FederationServer

        server = FederationServer({})

        fake_client = MagicMock()
        fake_client.can_invoke = MagicMock(return_value=(True, None))
        fake_client.invoke = AsyncMock(
            return_value={
                "message": "remote response",
                "trace_id": "trace-xyz",
                "hop_number": 0,
                "remote_instance_id": "peer-1",
                "metadata": {"latency_ms": 42},
            }
        )

        db = MagicMock()
        # Agent lookup returns None so invoker_slug is None — keeps the test simple.
        db.query.return_value.filter.return_value.first.return_value = None

        with patch(
            "modules.federation.remote_client.get_remote_client",
            return_value=fake_client,
        ):
            result = await server.invoke_remote_agent(
                peer_instance_id="peer-1",
                ecosystem_slug="research-eco",
                agent_slug="research-agent",
                message="hi",
                db=db,
                ecosystem_id=10,
            )

        assert result["success"] is True
        assert result["response"] == "remote response"
        assert result["trace_id"] == "trace-xyz"
        assert result["remote_instance_id"] == "peer-1"

        # The origin_ecosystem_id is threaded into the invocation context.
        invoke_kwargs = fake_client.invoke.await_args.kwargs
        assert invoke_kwargs["context"]["origin_ecosystem_id"] == 10

    @pytest.mark.asyncio
    async def test_invoke_remote_agent_tool_surfaces_can_invoke_refusal(self):
        from modules.mcp_servers.federation.server import FederationServer

        server = FederationServer({})

        fake_client = MagicMock()
        fake_client.can_invoke = MagicMock(return_value=(False, "Peer is blocked"))
        fake_client.invoke = AsyncMock()

        db = MagicMock()
        db.query.return_value.filter.return_value.first.return_value = None

        with patch(
            "modules.federation.remote_client.get_remote_client",
            return_value=fake_client,
        ):
            result = await server.invoke_remote_agent(
                peer_instance_id="peer-1",
                ecosystem_slug="x",
                agent_slug="y",
                message="hi",
                db=db,
            )

        assert result["success"] is False
        assert "blocked" in result["error"].lower()
        fake_client.invoke.assert_not_called()

    @pytest.mark.asyncio
    async def test_invoke_remote_agent_tool_requires_db(self):
        from modules.mcp_servers.federation.server import FederationServer

        server = FederationServer({})
        result = await server.invoke_remote_agent(
            peer_instance_id="peer-1",
            ecosystem_slug="x",
            agent_slug="y",
            message="hi",
            db=None,
        )

        assert result["success"] is False
        assert "Database" in result["error"]


class TestFederationServerListPeers:
    @pytest.mark.asyncio
    async def test_lists_peers_with_can_invoke_shortcut(self):
        from modules.mcp_servers.federation.server import FederationServer

        server = FederationServer({})

        peer_trusted = _make_peer(instance_id="trusted-peer", trust_level="trusted")
        peer_unknown = _make_peer(instance_id="unknown-peer", trust_level="unknown")

        db = MagicMock()
        db.query.return_value.order_by.return_value.all.return_value = [
            peer_trusted, peer_unknown,
        ]
        db.query.return_value.filter.return_value.order_by.return_value.all.return_value = [
            peer_trusted, peer_unknown,
        ]

        result = await server.list_federated_peers(
            trust_level=None, include_unreachable=True, db=db,
        )

        assert result["success"] is True
        peers_by_id = {p["instance_id"]: p for p in result["peers"]}
        # The shortcut flag the description promises.
        assert peers_by_id["trusted-peer"]["can_invoke"] is True
        assert peers_by_id["unknown-peer"]["can_invoke"] is False


class TestFederationServerSearchRemoteAgents:
    @pytest.mark.asyncio
    async def test_passes_query_and_limit_through(self):
        from modules.mcp_servers.federation.server import FederationServer

        server = FederationServer({})

        fake_client = MagicMock()
        fake_client.search_agents = AsyncMock(
            return_value={"agents": [{"id": "agent:x", "name": "X"}]}
        )

        db = MagicMock()

        with patch(
            "modules.federation.remote_client.get_remote_client",
            return_value=fake_client,
        ):
            result = await server.search_remote_agents(
                peer_instance_id="peer-1",
                query="research",
                limit=5,
                db=db,
            )

        assert result["success"] is True
        assert len(result["agents"]) == 1
        assert result["remote_instance_id"] == "peer-1"
        kwargs = fake_client.search_agents.await_args.kwargs
        assert kwargs["query"] == "research"
        assert kwargs["limit"] == 5
