"""
Federated Discovery Service

Handles searching agents across federated peer instances.
Includes:
- Parallel search across multiple peers
- Agent caching for fast local lookups
- Gossip protocol for peer discovery
- Seed server registration
"""

import asyncio
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy import or_, func
from sqlalchemy.orm import Session

from modules.models import FederatedPeer, PeerAgentCache, Agent, Ecosystem

from modules.federation.a2a_listing import extract_a2a_listings

logger = logging.getLogger(__name__)

# Cache TTL in hours
DEFAULT_CACHE_TTL_HOURS = 1
SEARCH_TIMEOUT_SECONDS = 5.0


class FederatedDiscoveryService:
    """
    Service for discovering agents across the federation.

    Provides:
    - Federated search across all peers
    - Agent cache management
    - Gossip protocol for peer discovery
    - Seed server registration
    """

    def __init__(self, db: Session):
        self.db = db

    # -------------------------------------------------------------------------
    # Federated Search
    # -------------------------------------------------------------------------

    async def search(
        self,
        query: Optional[str] = None,
        *,
        include_local: bool = True,
        include_remote: bool = True,
        use_cache: bool = True,
        live_search: bool = False,
        peer_ids: Optional[List[int]] = None,
        limit: int = 50,
        timeout: float = SEARCH_TIMEOUT_SECONDS,
    ) -> Dict[str, Any]:
        """
        Search for agents across local and federated instances.

        Args:
            query: Search query (matches name, slug, description)
            include_local: Include local agents in results
            include_remote: Include remote/federated agents
            use_cache: Use cached agent data (faster)
            live_search: Perform live search on peers (slower, more current)
            peer_ids: Limit to specific peer IDs (None = all reachable peers)
            limit: Maximum results per source
            timeout: Timeout for live searches

        Returns:
            Dict with local_results, remote_results, and metadata
        """
        results = {
            "local": [],
            "remote": [],
            "peers_searched": [],
            "peers_failed": [],
            "cache_hits": 0,
            "live_searches": 0,
            "query": query,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        # Local search
        if include_local:
            results["local"] = self._search_local(query, limit)

        # Remote search
        if include_remote:
            if use_cache and not live_search:
                # Use cached agent data
                remote, cache_hits = self._search_cache(query, peer_ids, limit)
                results["remote"] = remote
                results["cache_hits"] = cache_hits
                # Auto-fall back to a live search when the cache is empty/stale
                # but reachable, searchable peers exist — otherwise
                # federated_search silently returns nothing once the 1h cache
                # TTL lapses, even though the peers are up and serving agents.
                if not remote:
                    eligible = self.db.query(FederatedPeer).filter(
                        FederatedPeer.is_reachable == True,
                        FederatedPeer.trust_level.in_(["verified", "trusted"]),
                        FederatedPeer.allow_outbound_search == True,
                    ).count()
                    if eligible:
                        remote, searched, failed = await self._search_live(
                            query, peer_ids, limit, timeout
                        )
                        results["remote"] = remote
                        results["peers_searched"] = searched
                        results["peers_failed"] = failed
                        results["live_searches"] = len(searched)
            elif live_search:
                # Live search on peers
                remote, searched, failed = await self._search_live(
                    query, peer_ids, limit, timeout
                )
                results["remote"] = remote
                results["peers_searched"] = searched
                results["peers_failed"] = failed
                results["live_searches"] = len(searched)
            else:
                # Fallback to cache
                remote, cache_hits = self._search_cache(query, peer_ids, limit)
                results["remote"] = remote
                results["cache_hits"] = cache_hits

        return results

    def _search_local(self, query: Optional[str], limit: int) -> List[Dict]:
        """Search local agents."""
        q = self.db.query(Agent).filter(
            Agent.is_active == True,
            Agent.listed == True,
            Agent.access_level.in_(["public", "direct_link"]),
        )

        if query:
            search_pattern = f"%{query}%"
            q = q.filter(or_(
                Agent.slug.ilike(search_pattern),
                Agent.name.ilike(search_pattern),
                Agent.public_description.ilike(search_pattern),
                Agent.persona.ilike(search_pattern),
            ))

        agents = q.limit(limit).all()

        return [
            {
                "agent_slug": a.slug,
                "agent_name": a.name,
                "ecosystem_slug": a.ecosystem.slug if a.ecosystem else None,
                "description": a.public_description,
                "tagline": (a.persona or "")[:120] if a.persona else None,
                "provider": a.provider,
                "model": a.model,
                "is_public": a.access_level in ("public", "direct_link"),
                "source": {
                    "type": "local",
                    "instance_id": None,
                },
            }
            for a in agents
        ]

    def _search_cache(
        self,
        query: Optional[str],
        peer_ids: Optional[List[int]],
        limit: int,
    ) -> Tuple[List[Dict], int]:
        """Search cached agent data from peers."""
        q = self.db.query(PeerAgentCache).join(FederatedPeer)

        # Filter by reachable peers
        q = q.filter(
            FederatedPeer.is_reachable == True,
            FederatedPeer.trust_level.in_(["verified", "trusted"]),
            FederatedPeer.allow_outbound_search == True,
        )

        if peer_ids:
            q = q.filter(PeerAgentCache.peer_id.in_(peer_ids))

        if query:
            search_pattern = f"%{query}%"
            q = q.filter(or_(
                PeerAgentCache.agent_slug.ilike(search_pattern),
                PeerAgentCache.agent_name.ilike(search_pattern),
                PeerAgentCache.description.ilike(search_pattern),
            ))

        # Only include non-expired cache entries
        now = datetime.now(timezone.utc)
        q = q.filter(or_(
            PeerAgentCache.expires_at == None,
            PeerAgentCache.expires_at > now,
        ))

        cached = q.limit(limit).all()

        return [c.to_search_result() for c in cached], len(cached)

    async def _search_live(
        self,
        query: Optional[str],
        peer_ids: Optional[List[int]],
        limit: int,
        timeout: float,
    ) -> Tuple[List[Dict], List[str], List[str]]:
        """
        Perform live search on peer instances.

        Returns:
            Tuple of (results, peers_searched, peers_failed)
        """
        # Get peers to search
        q = self.db.query(FederatedPeer).filter(
            FederatedPeer.is_reachable == True,
            FederatedPeer.trust_level.in_(["verified", "trusted"]),
            FederatedPeer.a2a_enabled == True,
            FederatedPeer.allow_outbound_search == True,
        )

        if peer_ids:
            q = q.filter(FederatedPeer.id.in_(peer_ids))

        peers = q.all()

        if not peers:
            return [], [], []

        # Search in parallel
        async with httpx.AsyncClient(timeout=timeout) as client:
            tasks = [
                self._search_peer(client, peer, query, limit)
                for peer in peers
            ]
            results = await asyncio.gather(*tasks, return_exceptions=True)

        # Process results
        all_agents = []
        searched = []
        failed = []

        for peer, result in zip(peers, results):
            if isinstance(result, Exception):
                logger.warning(f"[Discovery] Peer {peer.instance_id[:8]}... search failed: {result}")
                failed.append(peer.instance_id)
            elif result:
                searched.append(peer.instance_id)
                for agent in result:
                    agent["source"] = {
                        "type": "live",
                        "peer_id": peer.id,
                        "instance_id": peer.instance_id,
                        "instance_name": peer.display_name,
                    }
                    all_agents.append(agent)

        return all_agents[:limit], searched, failed

    async def _search_peer(
        self,
        client: httpx.AsyncClient,
        peer: FederatedPeer,
        query: Optional[str],
        limit: int,
    ) -> List[Dict]:
        """Search a single peer via A2A."""
        url = f"{peer.base_url.rstrip('/')}/a2a/v1/skills"
        params = {"limit": limit}
        if query:
            params["search"] = query

        try:
            response = await client.get(url, params=params)
            if response.status_code == 200:
                data = response.json()
                return extract_a2a_listings(data)
            else:
                logger.warning(f"[Discovery] Peer {peer.instance_id[:8]}... returned {response.status_code}")
                return []
        except Exception as e:
            logger.warning(f"[Discovery] Peer {peer.instance_id[:8]}... error: {e}")
            raise

    # -------------------------------------------------------------------------
    # Cache Management
    # -------------------------------------------------------------------------

    async def refresh_peer_cache(
        self,
        peer: FederatedPeer,
        timeout: float = 10.0,
    ) -> Tuple[int, Optional[str]]:
        """
        Refresh the agent cache for a specific peer.

        Args:
            peer: The peer to refresh
            timeout: HTTP timeout

        Returns:
            Tuple of (agents_cached, error_message)
        """
        if not peer.a2a_enabled:
            return 0, "A2A not enabled on peer"

        if not peer.is_reachable:
            return 0, "Peer not reachable"

        url = f"{peer.base_url.rstrip('/')}/a2a/v1/skills"

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.get(url, params={"limit": 100})

            if response.status_code != 200:
                return 0, f"HTTP {response.status_code}"

            data = response.json()
            agents = extract_a2a_listings(data)

            # Update cache
            count = self._update_cache(peer, agents)

            # Update peer metadata
            peer.public_agent_count = count
            peer.last_seen = datetime.now(timezone.utc)
            self.db.commit()

            logger.info(f"[Discovery] Cached {count} agents from {peer.instance_id[:8]}...")
            return count, None

        except Exception as e:
            logger.warning(f"[Discovery] Cache refresh failed for {peer.instance_id[:8]}...: {e}")
            return 0, str(e)

    def _update_cache(self, peer: FederatedPeer, agents: List[Dict]) -> int:
        """Update cache for a peer with new agent data."""
        now = datetime.now(timezone.utc)
        expires = now + timedelta(hours=DEFAULT_CACHE_TTL_HOURS)

        # Delete old cache entries for this peer
        self.db.query(PeerAgentCache).filter(
            PeerAgentCache.peer_id == peer.id
        ).delete()

        # Insert new entries
        count = 0
        for agent in agents:
            cache_entry = PeerAgentCache(
                peer_id=peer.id,
                agent_slug=agent.get("id", agent.get("slug", "")),
                agent_name=agent.get("name", ""),
                ecosystem_slug=agent.get("ecosystem"),
                description=agent.get("description"),
                tagline=agent.get("tagline"),
                provider=agent.get("provider"),
                model=agent.get("model"),
                capabilities=agent.get("capabilities"),
                tags=agent.get("tags"),
                invoke_url=agent.get("endpoints", {}).get("invoke"),
                info_url=agent.get("endpoints", {}).get("info"),
                is_public=agent.get("is_public", True),
                visibility=agent.get("visibility", "public"),
                cached_at=now,
                expires_at=expires,
                raw_a2a_data=agent,
            )
            self.db.add(cache_entry)
            count += 1

        self.db.commit()
        return count

    async def refresh_all_caches(self) -> Dict[str, Any]:
        """
        Refresh agent cache for all reachable peers.

        Returns summary of refresh operation.
        """
        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.is_reachable == True,
            FederatedPeer.a2a_enabled == True,
            FederatedPeer.trust_level.in_(["verified", "trusted"]),
        ).all()

        results = {
            "peers_total": len(peers),
            "peers_refreshed": 0,
            "peers_failed": 0,
            "agents_cached": 0,
            "errors": [],
        }

        for peer in peers:
            count, error = await self.refresh_peer_cache(peer)
            if error:
                results["peers_failed"] += 1
                results["errors"].append({
                    "peer_id": peer.id,
                    "instance_id": peer.instance_id[:16],
                    "error": error,
                })
            else:
                results["peers_refreshed"] += 1
                results["agents_cached"] += count

        return results

    # -------------------------------------------------------------------------
    # Gossip Protocol
    # -------------------------------------------------------------------------

    async def gossip_peers(
        self,
        target_peer: FederatedPeer,
        timeout: float = 10.0,
    ) -> Tuple[List[Dict], Optional[str]]:
        """
        Exchange peer directory with a target peer (gossip protocol).

        Args:
            target_peer: Peer to exchange with
            timeout: HTTP timeout

        Returns:
            Tuple of (new_peers_discovered, error_message)
        """
        if not target_peer.is_reachable:
            return [], "Peer not reachable"

        # Get our peers to share
        our_peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.share_in_directory == True,
            FederatedPeer.trust_level.in_(["verified", "trusted"]),
        ).all()

        our_directory = [p.to_directory_entry() for p in our_peers]

        # Exchange with peer
        url = f"{target_peer.base_url.rstrip('/')}/api/federation/v1/gossip"

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    url,
                    json={"peers": our_directory},
                    headers={"Content-Type": "application/json"},
                )

            if response.status_code != 200:
                return [], f"HTTP {response.status_code}"

            data = response.json()
            their_peers = data.get("peers", [])

            # Process new peers
            new_peers = self._process_gossip_peers(their_peers, target_peer)

            logger.info(
                f"[Gossip] Exchanged with {target_peer.instance_id[:8]}...: "
                f"sent {len(our_directory)}, received {len(their_peers)}, "
                f"new: {len(new_peers)}"
            )

            return new_peers, None

        except Exception as e:
            logger.warning(f"[Gossip] Failed with {target_peer.instance_id[:8]}...: {e}")
            return [], str(e)

    def _process_gossip_peers(
        self,
        peers: List[Dict],
        referrer: FederatedPeer,
    ) -> List[Dict]:
        """Process peers received via gossip and add new ones."""
        new_peers = []

        for peer_data in peers:
            instance_id = peer_data.get("instance_id")
            if not instance_id:
                continue

            # Check if we already know this peer
            existing = self.db.query(FederatedPeer).filter(
                FederatedPeer.instance_id == instance_id
            ).first()

            if existing:
                # Update last seen if they're sharing fresh data
                continue

            # Add new peer
            new_peer = FederatedPeer(
                instance_id=instance_id,
                display_name=peer_data.get("display_name", f"Peer {instance_id[:8]}..."),
                description=peer_data.get("description"),
                base_url=peer_data.get("base_url", ""),
                public_key=peer_data.get("public_key", ""),
                key_version=peer_data.get("key_version", 1),
                trust_level="pending",  # New peers start as pending
                added_by="gossip",
                referrer_instance_id=referrer.instance_id,
                a2a_enabled=peer_data.get("a2a_enabled", True),
                federation_enabled=peer_data.get("federation_enabled", True),
                is_seed_server=peer_data.get("is_seed_server", False),
            )
            self.db.add(new_peer)
            new_peers.append(peer_data)

        if new_peers:
            self.db.commit()

        return new_peers

    # -------------------------------------------------------------------------
    # Seed Server Registration
    # -------------------------------------------------------------------------

    async def register_with_seed(
        self,
        seed_url: str,
        timeout: float = 15.0,
    ) -> Tuple[bool, Optional[str], Optional[Dict]]:
        """
        Register this instance with a seed server.

        Args:
            seed_url: URL of the seed server
            timeout: HTTP timeout

        Returns:
            Tuple of (success, error_message, seed_response)
        """
        from modules.services.platform_instance_service import PlatformInstanceService

        # Get our instance card
        instance_service = PlatformInstanceService(self.db)
        identity = instance_service.ensure_instance_identity()
        our_card = instance_service.get_instance_card()

        # Build registration payload
        payload = {
            "instance_card": our_card,
            "capabilities": {
                "a2a_enabled": True,
                "federation_enabled": True,
                "a2a_enabled": True,
            },
        }

        url = f"{seed_url.rstrip('/')}/api/federation/v1/register"

        try:
            async with httpx.AsyncClient(timeout=timeout) as client:
                response = await client.post(
                    url,
                    json=payload,
                    headers={"Content-Type": "application/json"},
                )

            if response.status_code == 200:
                data = response.json()

                # Add seed server as peer if not already known
                seed_instance_id = data.get("seed_instance_id")
                if seed_instance_id:
                    existing = self.db.query(FederatedPeer).filter(
                        FederatedPeer.instance_id == seed_instance_id
                    ).first()

                    if not existing:
                        seed_peer = FederatedPeer(
                            instance_id=seed_instance_id,
                            display_name=data.get("seed_name", "Seed Server"),
                            base_url=seed_url,
                            public_key=data.get("seed_public_key", ""),
                            trust_level="verified",
                            is_seed_server=True,
                            added_by="seed_registration",
                            a2a_enabled=True,
                            federation_enabled=True,
                        )
                        self.db.add(seed_peer)
                        self.db.commit()

                logger.info(f"[Seed] Registered with seed server: {seed_url}")
                return True, None, data

            else:
                error = f"HTTP {response.status_code}"
                try:
                    error = response.json().get("detail", error)
                except Exception:
                    pass
                return False, error, None

        except Exception as e:
            logger.warning(f"[Seed] Registration failed: {e}")
            return False, str(e), None

    async def accept_registration(
        self,
        instance_card: Dict[str, Any],
        capabilities: Dict[str, Any],
    ) -> Tuple[bool, Optional[str], Optional[Dict]]:
        """
        Accept a registration request from another instance (seed server mode).

        Args:
            instance_card: The registering instance's card
            capabilities: Their declared capabilities

        Returns:
            Tuple of (accepted, error_message, response_data)
        """
        from modules.services.platform_instance_service import PlatformInstanceService

        # Verify instance card
        instance_service = PlatformInstanceService(self.db)
        is_valid, error = instance_service.verify_instance_card(instance_card)

        if not is_valid:
            return False, f"Invalid instance card: {error}", None

        instance_id = instance_card.get("instance_id")
        public_key = instance_card.get("public_key")
        base_url = instance_card.get("endpoints", {}).get("instance_card_url", "")

        # Extract base URL from instance_card_url
        if base_url and "/api/" in base_url:
            base_url = base_url.split("/api/")[0]

        # Check if already registered
        existing = self.db.query(FederatedPeer).filter(
            FederatedPeer.instance_id == instance_id
        ).first()

        if existing:
            # Update existing peer
            existing.public_key = public_key
            existing.last_seen = datetime.now(timezone.utc)
            existing.a2a_enabled = capabilities.get("a2a_enabled", True)
            existing.federation_enabled = capabilities.get("federation_enabled", True)
            self.db.commit()
        else:
            # Create new peer
            new_peer = FederatedPeer(
                instance_id=instance_id,
                display_name=f"Instance {instance_id[:8]}...",
                base_url=base_url,
                public_key=public_key,
                key_version=instance_card.get("key_version", 1),
                trust_level="verified",  # Seed servers can auto-verify
                added_by="registration",
                a2a_enabled=capabilities.get("a2a_enabled", True),
                federation_enabled=capabilities.get("federation_enabled", True),
            )
            self.db.add(new_peer)
            self.db.commit()

        # Build response with our info
        our_identity = instance_service.ensure_instance_identity()
        our_card = instance_service.get_instance_card()

        response = {
            "registered": True,
            "seed_instance_id": our_identity.instance_id,
            "seed_name": "LaborForge",
            "seed_public_key": our_identity.public_key_b64,
            "instance_card": our_card,
        }

        logger.info(f"[Seed] Accepted registration from {instance_id[:16]}...")
        return True, None, response


def get_discovery_service(db: Session) -> FederatedDiscoveryService:
    """Get a FederatedDiscoveryService instance."""
    return FederatedDiscoveryService(db)
