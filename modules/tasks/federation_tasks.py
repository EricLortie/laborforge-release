"""
Federation Tasks

Background tasks for maintaining peer relationships and health monitoring.

Note: These tasks check if federation is enabled before executing.
Federation requires LABORFORGE_ENV=local or LABORFORGE_ENV=prod, or
explicit FEDERATION_ENABLED=true. If federation is disabled, tasks skip
execution to save resources.
"""
import logging
import os
from datetime import datetime, timezone
from typing import Dict, Any, List

from modules.celery_app import celery_app
from modules.tasks.base import DatabaseTask

logger = logging.getLogger(__name__)


def is_federation_enabled() -> bool:
    """
    Check if federation is enabled for this environment.

    Federation is enabled when:
    - FEDERATION_ENABLED=true explicitly, OR
    - LABORFORGE_ENV is 'local' or 'prod' (per MCP environment profiles)
    """
    # Explicit override
    explicit = os.environ.get("FEDERATION_ENABLED", "").lower()
    if explicit in ("true", "1", "yes"):
        return True
    if explicit in ("false", "0", "no"):
        return False

    # Check environment profile (federation in local and prod per mcp_environment_profiles.py)
    env = os.environ.get("LABORFORGE_ENV", "dev").lower()
    return env in ("local", "prod")


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.federation_tasks.check_peer_health',
    max_retries=1,
    soft_time_limit=270,  # 4.5 minutes
    time_limit=300  # 5 minutes
)
def check_peer_health(self) -> Dict[str, Any]:
    """
    Check the health of all known federated peers.

    For each non-blocked peer:
    1. Verify their Instance Card is still valid
    2. Update reachability status
    3. Track consecutive failures
    4. Optionally fetch A2A skill counts

    Runs every 10 minutes via Celery Beat.

    Returns:
        Dict with health check statistics
    """
    # Skip if federation is disabled
    if not is_federation_enabled():
        logger.debug("[Federation] Federation disabled, skipping peer health check")
        return {"status": "skipped", "reason": "Federation disabled"}

    from modules.models import FederatedPeer
    from modules.services.platform_instance_service import PlatformInstanceService

    try:
        logger.info("[Federation] Starting peer health checks")

        # Get all non-blocked peers
        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.trust_level != "blocked"
        ).all()

        if not peers:
            logger.info("[Federation] No peers to check")
            return {
                'success': True,
                'peers_checked': 0,
                'healthy': 0,
                'unhealthy': 0
            }

        svc = PlatformInstanceService(self.db)
        now = datetime.now(timezone.utc)

        healthy = 0
        unhealthy = 0
        errors: List[Dict[str, str]] = []

        for peer in peers:
            try:
                # Verify the peer's Instance Card
                is_valid, card, error = svc.verify_remote_instance(
                    base_url=peer.base_url,
                    timeout=10.0
                )

                peer.last_health_check = now

                if is_valid:
                    # Update peer with fresh data
                    peer.public_key = card.get("public_key", peer.public_key)
                    peer.key_version = card.get("key_version", peer.key_version)
                    peer.capabilities = card.get("capabilities", {})
                    peer.last_seen = now
                    peer.is_reachable = True
                    peer.consecutive_failures = 0

                    # If peer is still unknown but verifies, upgrade to verified
                    if peer.trust_level == "unknown":
                        peer.trust_level = "verified"
                        peer.last_verified = now

                    healthy += 1
                    logger.debug(f"[Federation] Peer {peer.instance_id[:8]}... is healthy")
                else:
                    # Mark as unreachable
                    peer.is_reachable = False
                    peer.consecutive_failures = (peer.consecutive_failures or 0) + 1
                    unhealthy += 1

                    errors.append({
                        'instance_id': peer.instance_id,
                        'error': error or 'Unknown error'
                    })

                    logger.warning(
                        f"[Federation] Peer {peer.instance_id[:8]}... unreachable "
                        f"(failures: {peer.consecutive_failures}): {error}"
                    )

            except Exception as e:
                peer.is_reachable = False
                peer.consecutive_failures = (peer.consecutive_failures or 0) + 1
                peer.last_health_check = now
                unhealthy += 1

                errors.append({
                    'instance_id': peer.instance_id,
                    'error': str(e)
                })

                logger.error(f"[Federation] Error checking peer {peer.instance_id[:8]}...: {e}")

        self.db.commit()

        logger.info(
            f"[Federation] Health check complete: "
            f"{healthy} healthy, {unhealthy} unhealthy out of {len(peers)} peers"
        )

        return {
            'success': True,
            'peers_checked': len(peers),
            'healthy': healthy,
            'unhealthy': unhealthy,
            'errors': errors if errors else None
        }

    except Exception as e:
        logger.error(f"[Federation] Peer health check failed: {e}")
        logger.exception("Full traceback:")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.federation_tasks.update_peer_agent_counts',
    max_retries=1,
    soft_time_limit=270,
    time_limit=300
)
def update_peer_agent_counts(self) -> Dict[str, Any]:
    """
    Update agent counts for all reachable peers via A2A.

    For each reachable, A2A-enabled peer:
    1. Query their A2A endpoint for agent count
    2. Update the peer record

    Runs hourly via Celery Beat.

    Returns:
        Dict with update statistics
    """
    # Skip if federation is disabled
    if not is_federation_enabled():
        logger.debug("[Federation] Federation disabled, skipping agent count update")
        return {"status": "skipped", "reason": "Federation disabled"}

    import httpx
    from modules.models import FederatedPeer

    try:
        logger.info("[Federation] Updating peer agent counts")

        # Get all reachable, A2A-enabled peers
        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.is_reachable == True,
            FederatedPeer.a2a_enabled == True,
            FederatedPeer.trust_level != "blocked"
        ).all()

        if not peers:
            logger.info("[Federation] No A2A-enabled peers to check")
            return {
                'success': True,
                'peers_updated': 0
            }

        updated = 0
        errors: List[Dict[str, str]] = []

        for peer in peers:
            try:
                # Query the peer's A2A endpoint
                adp_url = f"{peer.base_url.rstrip('/')}/a2a/v1/agents"

                with httpx.Client(timeout=10.0) as client:
                    resp = client.get(adp_url, params={'limit': 1})

                    if resp.status_code == 200:
                        data = resp.json()
                        peer.public_agent_count = data.get('total', 0)
                        updated += 1
                        logger.debug(
                            f"[Federation] Peer {peer.instance_id[:8]}... "
                            f"has {peer.public_agent_count} public agents"
                        )
                    else:
                        logger.warning(
                            f"[Federation] A2A query failed for {peer.instance_id[:8]}...: "
                            f"status {resp.status_code}"
                        )

            except Exception as e:
                errors.append({
                    'instance_id': peer.instance_id,
                    'error': str(e)
                })
                logger.error(
                    f"[Federation] Error updating agent count for {peer.instance_id[:8]}...: {e}"
                )

        self.db.commit()

        logger.info(f"[Federation] Updated agent counts for {updated}/{len(peers)} peers")

        return {
            'success': True,
            'peers_checked': len(peers),
            'peers_updated': updated,
            'errors': errors if errors else None
        }

    except Exception as e:
        logger.error(f"[Federation] Agent count update failed: {e}")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.federation_tasks.reset_daily_peer_counters',
    max_retries=1,
    soft_time_limit=60,
    time_limit=90
)
def reset_daily_peer_counters(self) -> Dict[str, Any]:
    """
    Reset daily request counters for all peers.

    Runs daily at midnight UTC via Celery Beat.

    Returns:
        Dict with reset statistics
    """
    # Skip if federation is disabled
    if not is_federation_enabled():
        logger.debug("[Federation] Federation disabled, skipping counter reset")
        return {"status": "skipped", "reason": "Federation disabled"}

    from modules.models import FederatedPeer

    try:
        logger.info("[Federation] Resetting daily peer counters")

        peers = self.db.query(FederatedPeer).all()

        for peer in peers:
            peer.reset_daily_counters()

        self.db.commit()

        logger.info(f"[Federation] Reset daily counters for {len(peers)} peers")

        return {
            'success': True,
            'peers_reset': len(peers)
        }

    except Exception as e:
        logger.error(f"[Federation] Daily counter reset failed: {e}")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.federation_tasks.update_peer_reputation',
    max_retries=1,
    soft_time_limit=120,
    time_limit=150
)
def update_peer_reputation(self) -> Dict[str, Any]:
    """
    Update reputation scores for peers based on recent behavior.

    Reputation is adjusted based on:
    - Consecutive failures (negative)
    - Successful invocations (positive)
    - Failed invocations (negative)

    Runs hourly via Celery Beat.

    Returns:
        Dict with reputation update statistics
    """
    # Skip if federation is disabled
    if not is_federation_enabled():
        logger.debug("[Federation] Federation disabled, skipping reputation update")
        return {"status": "skipped", "reason": "Federation disabled"}

    from modules.models import FederatedPeer

    try:
        logger.info("[Federation] Updating peer reputation scores")

        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.trust_level != "blocked"
        ).all()

        updated = 0
        for peer in peers:
            delta = 0.0

            # Penalize consecutive failures
            if peer.consecutive_failures and peer.consecutive_failures > 0:
                # -0.02 per failure, max -0.1
                delta -= min(0.1, peer.consecutive_failures * 0.02)

            # Penalize high invocation failure rate
            total_invocations = (peer.invocations_sent or 0) + (peer.invocations_received or 0)
            if total_invocations > 10:
                failure_rate = (peer.invocations_failed or 0) / total_invocations
                if failure_rate > 0.2:  # >20% failure rate
                    delta -= 0.05

            # Reward recent successful activity
            if peer.is_reachable and peer.last_seen:
                # Small positive boost for active, healthy peers
                delta += 0.01

            # Apply delta if non-zero
            if delta != 0:
                old_score = peer.reputation_score or 0.5
                peer.update_reputation(delta)
                updated += 1
                logger.debug(
                    f"[Federation] Peer {peer.instance_id[:8]}... reputation: "
                    f"{old_score:.2f} -> {peer.reputation_score:.2f}"
                )

        self.db.commit()

        logger.info(f"[Federation] Updated reputation for {updated}/{len(peers)} peers")

        return {
            'success': True,
            'peers_checked': len(peers),
            'peers_updated': updated
        }

    except Exception as e:
        logger.error(f"[Federation] Reputation update failed: {e}")
        raise self.retry(exc=e)


def schedule_peer_health_check() -> None:
    """
    Schedule an immediate peer health check.

    Use this to trigger an out-of-band health check, e.g., after
    adding new peers or when debugging connectivity issues.
    """
    try:
        check_peer_health.delay()
        logger.info("[Federation] Scheduled peer health check")
    except Exception as e:
        logger.warning(f"[Federation] Could not schedule health check (Celery not available?): {e}")


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.federation_tasks.apply_reputation_decay',
    max_retries=1,
    soft_time_limit=120,
    time_limit=150
)
def apply_reputation_decay(self) -> Dict[str, Any]:
    """
    Apply daily reputation decay using the trust service.

    Reputation scores decay toward the baseline (0.5) over time,
    ensuring that historical behavior doesn't permanently affect
    peer standings.

    Uses FederationTrustService.update_all_reputation_scores().

    Runs daily at 3 AM UTC via Celery Beat.

    Returns:
        Dict with decay update statistics
    """
    # Skip if federation is disabled
    if not is_federation_enabled():
        logger.debug("[Federation] Federation disabled, skipping reputation decay")
        return {"status": "skipped", "reason": "Federation disabled"}

    from modules.federation.trust_service import get_trust_service

    try:
        logger.info("[Federation] Applying reputation score decay")

        service = get_trust_service(self.db)
        result = service.update_all_reputation_scores()

        logger.info(f"[Federation] Reputation decay applied: {result}")

        return {
            'success': True,
            'task': 'apply_reputation_decay',
            **result
        }

    except Exception as e:
        logger.error(f"[Federation] Reputation decay failed: {e}")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.federation_tasks.refresh_peer_caches',
    max_retries=1,
    soft_time_limit=300,
    time_limit=360
)
def refresh_peer_caches(self) -> Dict[str, Any]:
    """
    Refresh agent caches for all trusted federated peers.

    Fetches updated agent listings from peers and stores in PeerAgentCache.

    Runs every 6 hours via Celery Beat.

    Returns:
        Dict with refresh statistics
    """
    # Skip if federation is disabled
    if not is_federation_enabled():
        logger.debug("[Federation] Federation disabled, skipping cache refresh")
        return {"status": "skipped", "reason": "Federation disabled"}

    import asyncio
    from modules.federation.discovery import get_discovery_service

    try:
        logger.info("[Federation] Refreshing peer agent caches")

        service = get_discovery_service(self.db)

        # Run async method in sync context
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            result = loop.run_until_complete(service.refresh_all_caches())
        finally:
            loop.close()

        logger.info(f"[Federation] Cache refresh complete: {result}")

        return {
            'success': True,
            'task': 'refresh_peer_caches',
            **result
        }

    except Exception as e:
        logger.error(f"[Federation] Cache refresh failed: {e}")
        raise self.retry(exc=e)


@celery_app.task(
    base=DatabaseTask,
    bind=True,
    name='modules.tasks.federation_tasks.execute_gossip_protocol',
    max_retries=1,
    soft_time_limit=300,
    time_limit=360
)
def execute_gossip_protocol(self) -> Dict[str, Any]:
    """
    Execute a round of the gossip protocol.

    Exchanges peer directories with trusted peers to discover new instances.

    Runs every 6 hours via Celery Beat.

    Returns:
        Dict with gossip statistics
    """
    # Skip if federation is disabled
    if not is_federation_enabled():
        logger.debug("[Federation] Federation disabled, skipping gossip protocol")
        return {"status": "skipped", "reason": "Federation disabled"}

    import asyncio
    from modules.models import FederatedPeer
    from modules.federation.discovery import get_discovery_service

    try:
        logger.info("[Federation] Executing gossip protocol round")

        service = get_discovery_service(self.db)

        # Get trusted, reachable peers for gossip
        peers = self.db.query(FederatedPeer).filter(
            FederatedPeer.trust_level.in_(["trusted", "verified"]),
            FederatedPeer.is_reachable == True,
        ).limit(10).all()

        if not peers:
            logger.info("[Federation] No peers available for gossip")
            return {
                'success': True,
                'task': 'execute_gossip_protocol',
                'peers_contacted': 0,
                'new_peers': 0
            }

        peers_contacted = 0
        new_peers_total = 0
        errors: List[Dict[str, str]] = []

        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        try:
            for peer in peers:
                try:
                    result = loop.run_until_complete(service.gossip_peers(peer))
                    peers_contacted += 1
                    new_peers_total += result.get("new_peers_added", 0)
                except Exception as e:
                    errors.append({
                        "peer_id": peer.id,
                        "instance_id": peer.instance_id[:8],
                        "error": str(e)[:100]
                    })
        finally:
            loop.close()

        logger.info(
            f"[Federation] Gossip complete: contacted {peers_contacted} peers, "
            f"discovered {new_peers_total} new peers"
        )

        return {
            'success': True,
            'task': 'execute_gossip_protocol',
            'peers_contacted': peers_contacted,
            'new_peers': new_peers_total,
            'errors': errors if errors else None
        }

    except Exception as e:
        logger.error(f"[Federation] Gossip protocol failed: {e}")
        raise self.retry(exc=e)
