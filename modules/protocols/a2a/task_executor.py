"""
A2A Task Executor

Bridges A2A protocol tasks with LaborForge's internal conversation system.
Handles task creation, message routing, and state management.
"""

import logging
import uuid
from datetime import datetime, timezone
from typing import Any, AsyncGenerator, Dict, List, Optional, Tuple

from sqlalchemy.orm import Session

from modules.models import A2ATask, Agent, Conversation, Message, Ecosystem

logger = logging.getLogger(__name__)

# Default per-agent rate limits (can be overridden via FederationConfig)
DEFAULT_PER_AGENT_HOUR_LIMIT = 100
DEFAULT_PER_AGENT_DAY_LIMIT = 1000

# Default anonymous (per-IP) rate limits for callers with no verified peer
# identity — the per-agent analog of public chat's anonymous IP limit. Override
# via FederationConfig.inbound_settings["a2a"]["anonymous"].
DEFAULT_ANON_IP_HOUR_LIMIT = 20
DEFAULT_ANON_IP_DAY_LIMIT = 200


def check_per_agent_rate_limit(
    instance_id: Optional[str],
    ecosystem_slug: str,
    agent_slug: str,
    db: Session,
    ip: Optional[str] = None,
) -> Tuple[bool, Optional[str], Dict[str, Any]]:
    """
    Rate-limit one external A2A invocation per (caller, ecosystem, agent).

    Identity-aware, so a single limiter covers both caller kinds rather than
    leaving anonymous callers unprotected:

    * **federated peer** (``instance_id`` present) — keyed on the verified peer
      id; limits from ``inbound_settings.a2a.per_agent_{hour,day}_limit``.
    * **anonymous** (no verified ``instance_id``, ``ip`` present) — keyed on the
      caller IP; limits from
      ``inbound_settings.a2a.anonymous.per_ip_{hour,day}_limit``. This is the
      per-agent analog of public chat's anonymous IP limit and only bites
      callers admitted to ``public``-policy agents.

    The coarse endpoint-layer limit (30 req/min/IP, all methods) still applies
    on top of this. Fails OPEN (allows) when Redis is unavailable — the endpoint
    limit and the invocation access policy remain in force.

    Returns ``(is_allowed, error_message, stats_dict)``.
    """
    try:
        from modules.cache_manager import rate_limit_incr
    except ImportError:
        # Redis not available - allow request but log warning
        logger.warning("[A2A] Redis not available for per-agent rate limiting")
        return True, None, {"redis_available": False}

    # Don't charge quota for a request the platform can't serve. When the shared
    # LLM backbone is account-down (provider-level circuit open/half-open), the
    # turn fails regardless of the meter — charging it would penalize the caller
    # for our outage (the exact "failed message still counts against quota" bug).
    # We only skip the meter; the invocation still proceeds and surfaces the real
    # backbone error. Fail-open: llm_backbone_blocked never raises and is cached.
    try:
        from modules.tasks._llm_gate import llm_backbone_blocked

        blocked, _reason = llm_backbone_blocked(db=db)
        if blocked:
            return True, None, {"rate_limit": "skipped_backbone_down"}
    except Exception:
        logger.debug("[A2A] backbone-readiness meter gate failed (fail-open)", exc_info=True)

    # Get rate limit config from FederationConfig
    from modules.models import FederationConfig

    config = db.query(FederationConfig).filter(
        FederationConfig.is_active == True  # noqa: E712
    ).first()
    a2a_settings = {}
    if config and config.inbound_settings:
        a2a_settings = config.inbound_settings.get("a2a", {}) or {}

    if instance_id:
        # Federated peer tier — keyed on the verified instance id.
        per_hour = a2a_settings.get("per_agent_hour_limit", DEFAULT_PER_AGENT_HOUR_LIMIT)
        per_day = a2a_settings.get("per_agent_day_limit", DEFAULT_PER_AGENT_DAY_LIMIT)
        identity = instance_id[:16]
        scope, kind = "agent_rate", "instance"
    else:
        # Anonymous tier — keyed on caller IP. Operators can disable it.
        anon = a2a_settings.get("anonymous", {})
        anon = anon if isinstance(anon, dict) else {}
        if anon.get("enabled", True) is False:
            return True, None, {"anonymous_rate_limit": "disabled"}
        if not ip:
            # Nothing to key on; the endpoint-layer IP limit is the backstop.
            return True, None, {"anonymous_rate_limit": "no_ip"}
        per_hour = anon.get("per_ip_hour_limit", DEFAULT_ANON_IP_HOUR_LIMIT)
        per_day = anon.get("per_ip_day_limit", DEFAULT_ANON_IP_DAY_LIMIT)
        identity = ip[:45]  # IPv6 max textual length
        scope, kind = "anon_rate", "ip"

    hour_key = f"a2a:{scope}:{identity}:{ecosystem_slug}:{agent_slug}:hour"
    day_key = f"a2a:{scope}:{identity}:{ecosystem_slug}:{agent_slug}:day"

    stats = {
        "caller_kind": kind,
        "identity": identity,
        "ecosystem_slug": ecosystem_slug,
        "agent_slug": agent_slug,
        "limits": {
            "per_hour": per_hour,
            "per_day": per_day,
        },
    }

    try:
        # Hourly window (TTL: 3600s). rate_limit_incr returns None when Redis is
        # unavailable — treat that as fail-open.
        hour_count = rate_limit_incr(hour_key, ttl_seconds=3600)
        stats["hourly_count"] = hour_count
        if hour_count is not None and hour_count > per_hour:
            logger.warning(
                "[A2A] %s hourly rate limit exceeded: %s agent=%s/%s count=%s/%s",
                kind, identity, ecosystem_slug, agent_slug, hour_count, per_hour,
            )
            return (
                False,
                f"Agent rate limit exceeded: {hour_count}/{per_hour} requests/hour",
                stats,
            )

        # Daily window (TTL: 86400s).
        day_count = rate_limit_incr(day_key, ttl_seconds=86400)
        stats["daily_count"] = day_count
        if day_count is not None and day_count > per_day:
            logger.warning(
                "[A2A] %s daily rate limit exceeded: %s agent=%s/%s count=%s/%s",
                kind, identity, ecosystem_slug, agent_slug, day_count, per_day,
            )
            return (
                False,
                f"Agent rate limit exceeded: {day_count}/{per_day} requests/day",
                stats,
            )

        return True, None, stats

    except Exception as e:
        # On error, allow request but log
        logger.warning(f"[A2A] Per-agent rate limit check failed: {e}")
        stats["error"] = str(e)
        return True, None, stats


class A2ATaskExecutor:
    """
    Executes A2A tasks by mapping them to LaborForge conversations.

    Flow:
    1. SendMessage → Create A2ATask + Conversation → Invoke agent → Return task
    2. GetTask → Fetch A2ATask + Conversation history → Return task state
    3. CancelTask → Update A2ATask status → Cancel any running work
    """

    def __init__(self, db: Session):
        self.db = db

    async def send_message(
        self,
        message: Dict[str, Any],
        configuration: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        caller_info: Optional[Dict[str, Any]] = None,
    ) -> Tuple[Dict[str, Any], Optional[str]]:
        """
        Handle SendMessage JSON-RPC method.

        Creates a task, routes to the appropriate agent, and executes.

        Args:
            message: A2A Message object with parts, role, etc.
            configuration: SendMessageConfiguration (skill selection, etc.)
            metadata: Optional metadata dict
            caller_info: Caller identity (instance_id, agent_id, ip)

        Returns:
            Tuple of (result_dict, error_message)
        """
        try:
            # Extract message content
            parts = message.get("parts", [])
            text_content = self._extract_text_from_parts(parts)

            if not text_content:
                return None, "Message must contain at least one text part"

            # Get or create context
            context_id = message.get("contextId")
            task_id = message.get("taskId")
            message_id = message.get("messageId", str(uuid.uuid4()))

            # Determine target agent/skill
            skill_id = None
            if configuration:
                skill_id = configuration.get("acceptedOutputModes", [None])[0]
                # Or from skill targeting
                skill_id = skill_id or configuration.get("skillId")

            # Check for existing task or create new one
            if task_id:
                task = self._get_task(task_id)
                if not task:
                    return None, f"Task not found: {task_id}"
                # Continue existing task
                result = await self._continue_task(task, text_content, message_id)
            else:
                # Create new task
                result = await self._create_task(
                    text_content=text_content,
                    message_id=message_id,
                    context_id=context_id,
                    skill_id=skill_id,
                    metadata=metadata,
                    caller_info=caller_info,
                )

            return result, None

        except Exception as e:
            logger.exception(f"[A2A] SendMessage failed: {e}")
            return None, str(e)

    async def get_task(
        self,
        task_id: str,
        history_length: int = 10,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Handle GetTask JSON-RPC method.

        Args:
            task_id: A2A task UUID
            history_length: Number of history messages to include

        Returns:
            Tuple of (task_dict, error_message)
        """
        task = self._get_task(task_id)
        if not task:
            return None, f"Task not found: {task_id}"

        return task.to_a2a_task(
            include_history=True,
            history_length=history_length,
        ), None

    async def cancel_task(
        self,
        task_id: str,
    ) -> Tuple[Optional[Dict[str, Any]], Optional[str]]:
        """
        Handle CancelTask JSON-RPC method.

        Args:
            task_id: A2A task UUID

        Returns:
            Tuple of (task_dict, error_message)
        """
        task = self._get_task(task_id)
        if not task:
            return None, f"Task not found: {task_id}"

        # Only cancel if not already in terminal state
        terminal_states = {"completed", "failed", "cancelled", "rejected"}
        if task.status in terminal_states:
            return None, f"Task already in terminal state: {task.status}"

        # Update task status
        task.status = "cancelled"
        task.status_message = "Task cancelled by client request"
        task.completed_at = datetime.now(timezone.utc)

        # Cancel any running agent execution
        cancelled_details = self._cancel_task_execution(task)
        if cancelled_details:
            task.status_message = f"Task cancelled by client request. {cancelled_details}"

        self.db.commit()

        return task.to_a2a_task(), None

    def _cancel_task_execution(self, task: A2ATask) -> Optional[str]:
        """
        Cancel any running execution associated with this A2A task.

        Returns:
            String describing what was cancelled, or None if nothing was cancelled.
        """
        cancelled_actions = []

        # 1. Pause the associated conversation if it exists
        if task.conversation_id:
            conversation = self.db.query(Conversation).filter(
                Conversation.id == task.conversation_id
            ).first()

            if conversation and not conversation.execution_paused:
                conversation.execution_paused = True
                conversation.execution_paused_reason = f"A2A task {task.task_id} cancelled"
                cancelled_actions.append("Conversation paused")

        # 2. Publish cancellation signal to Redis for graph executor
        try:
            from modules.cache_manager import RedisCacheManager

            cache = RedisCacheManager()
            cancel_key = cache.build_key("a2a", "cancel", task.task_id)
            cache.set(cancel_key, {"cancelled_at": datetime.now(timezone.utc).isoformat()}, ttl=3600)
            cancelled_actions.append("Cancellation signal published")
        except Exception as e:
            logger.warning(f"Failed to publish cancellation signal for task {task.task_id}: {e}")

        # 3. Try to revoke any associated Celery tasks
        try:
            from modules.models import Task as LFTask
            from modules.celery_app import celery_app

            # Find any LaborForge Task linked to this conversation
            if task.conversation_id:
                lf_tasks = self.db.query(LFTask).filter(
                    LFTask.conversation_id == task.conversation_id,
                    LFTask.status.in_(["pending", "in_progress", "working"]),
                    LFTask.celery_task_id.isnot(None)
                ).all()

                for lf_task in lf_tasks:
                    try:
                        celery_app.control.revoke(lf_task.celery_task_id, terminate=True)
                        lf_task.status = "cancelled"
                        cancelled_actions.append(f"Celery task {lf_task.celery_task_id} revoked")
                    except Exception as revoke_error:
                        logger.warning(f"Failed to revoke Celery task {lf_task.celery_task_id}: {revoke_error}")
        except Exception as e:
            logger.warning(f"Failed to revoke Celery tasks for A2A task {task.task_id}: {e}")

        return "; ".join(cancelled_actions) if cancelled_actions else None

    async def list_tasks(
        self,
        context_id: Optional[str] = None,
        status: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
    ) -> Tuple[List[Dict[str, Any]], int]:
        """
        Handle ListTasks JSON-RPC method.

        Args:
            context_id: Filter by context
            status: Filter by status
            limit: Max results
            offset: Pagination offset

        Returns:
            Tuple of (tasks_list, total_count)
        """
        query = self.db.query(A2ATask)

        if context_id:
            query = query.filter(A2ATask.context_id == context_id)
        if status:
            query = query.filter(A2ATask.status == status)

        total = query.count()
        tasks = query.order_by(A2ATask.created_at.desc()).offset(offset).limit(limit).all()

        return [t.to_a2a_task() for t in tasks], total

    # -------------------------------------------------------------------------
    # Internal methods
    # -------------------------------------------------------------------------

    def _get_task(self, task_id: str) -> Optional[A2ATask]:
        """Get task by ID."""
        return self.db.query(A2ATask).filter(A2ATask.task_id == task_id).first()

    def _enforce_invocation_access(
        self,
        agent,
        caller_info: Optional[Dict[str, Any]],
        *,
        task_id: str,
        context_id: str,
        skill_id: Optional[str],
        metadata: Optional[Dict[str, Any]],
    ) -> Optional[A2ATask]:
        """Gate federated invocation by the agent's invocation-access policy.

        The federation analog of the public-chat access gate: the caller's
        federation trust tier (anonymous / verified peer / trusted peer) is
        checked against the agent's resolved invocation policy
        (configurable, cascading agent -> ecosystem -> admin -> derived from
        access_level). Returns a *committed* rejected ``A2ATask`` when the
        caller may not invoke the agent, else ``None`` (proceed).
        """
        from modules.federation.invocation_policy import evaluate

        decision = evaluate(self.db, agent, caller_info)
        if decision["allowed"]:
            return None

        mode, tier = decision["mode"], decision["tier"]
        task = A2ATask(
            task_id=task_id,
            context_id=context_id,
            status="rejected",
            status_message=(
                f"Federation invocation denied: agent policy '{mode}' does not "
                f"permit a '{tier}' caller"
            ),
            skill_id=skill_id,
            metadata={
                **(metadata or {}),
                "federation_access": {"mode": mode, "caller_tier": tier},
            },
            caller_instance_id=caller_info.get("instance_id") if caller_info else None,
            caller_agent_id=caller_info.get("agent_id") if caller_info else None,
            caller_ip=caller_info.get("ip") if caller_info else None,
        )
        self.db.add(task)
        self.db.commit()
        logger.info(
            "[A2A] Invocation denied by policy: agent=%s/%s mode=%s caller_tier=%s instance=%s",
            agent.ecosystem.slug if agent.ecosystem else "?",
            agent.slug,
            mode,
            tier,
            ((caller_info.get("instance_id") if caller_info else None) or "anon")[:16],
        )
        return task

    async def _create_task(
        self,
        text_content: str,
        message_id: str,
        context_id: Optional[str] = None,
        skill_id: Optional[str] = None,
        metadata: Optional[Dict[str, Any]] = None,
        caller_info: Optional[Dict[str, Any]] = None,
    ) -> Dict[str, Any]:
        """
        Create a new A2A task and execute it.

        This creates:
        1. A2ATask record
        2. Conversation with the target agent
        3. Executes the agent turn
        4. Returns the task with response
        """
        # Generate IDs
        task_id = str(uuid.uuid4())
        if not context_id:
            context_id = str(uuid.uuid4())

        # Determine if this is a federated request (check ecosystem federation settings)
        is_federated = bool(caller_info and caller_info.get("instance_id"))

        # Find the target agent (with federation check if federated)
        agent, error = self._resolve_agent(skill_id, check_federation=is_federated)
        if not agent:
            # Create a rejected task
            task = A2ATask(
                task_id=task_id,
                context_id=context_id,
                status="rejected",
                status_message=error or "No agent available",
                skill_id=skill_id,
                metadata=metadata or {},
                caller_instance_id=caller_info.get("instance_id") if caller_info else None,
                caller_agent_id=caller_info.get("agent_id") if caller_info else None,
                caller_ip=caller_info.get("ip") if caller_info else None,
            )
            self.db.add(task)
            self.db.commit()
            return task.to_a2a_task()

        # Federation invocation access policy (the federation analog of public
        # chat): does this caller's trust tier permit invoking this agent?
        denied = self._enforce_invocation_access(
            agent,
            caller_info,
            task_id=task_id,
            context_id=context_id,
            skill_id=skill_id,
            metadata=metadata,
        )
        if denied is not None:
            return denied.to_a2a_task()

        # Rate-limit every EXTERNAL A2A invocation. The shared limiter keys on
        # the federated peer's instance_id when present, else on the caller IP
        # (anonymous tier — the per-agent analog of public chat's anon IP limit).
        # Internal in-process calls (caller_info is None) are exempt.
        if caller_info is not None:
            ecosystem_slug = agent.ecosystem.slug if agent.ecosystem else "unknown"
            allowed, rate_error, rate_stats = check_per_agent_rate_limit(
                instance_id=caller_info.get("instance_id"),
                ecosystem_slug=ecosystem_slug,
                agent_slug=agent.slug,
                db=self.db,
                ip=caller_info.get("ip"),
            )

            if not allowed:
                # Create a rate-limited rejected task
                task = A2ATask(
                    task_id=task_id,
                    context_id=context_id,
                    status="rejected",
                    status_message=rate_error or "Rate limit exceeded",
                    skill_id=skill_id,
                    metadata={
                        **(metadata or {}),
                        "rate_limit_stats": rate_stats,
                    },
                    caller_instance_id=caller_info.get("instance_id"),
                    caller_agent_id=caller_info.get("agent_id"),
                    caller_ip=caller_info.get("ip"),
                )
                self.db.add(task)
                self.db.commit()

                logger.info(
                    "[A2A] Task rejected (rate limit): caller=%s agent=%s/%s",
                    rate_stats.get("identity", "?"), ecosystem_slug, agent.slug,
                )
                return task.to_a2a_task()

        # Create conversation
        conversation = Conversation(
            title=f"A2A Task: {task_id[:8]}",
            agent_id=agent.id,
            ecosystem_id=agent.ecosystem_id,
            conversation_type="a2a-task",
            conversation_metadata={
                "a2a_task_id": task_id,
                "a2a_context_id": context_id,
            },
        )
        self.db.add(conversation)
        self.db.flush()  # Get conversation ID

        # Create task
        task = A2ATask(
            task_id=task_id,
            context_id=context_id,
            conversation_id=conversation.id,
            agent_id=agent.id,
            ecosystem_id=agent.ecosystem_id,
            status="working",
            skill_id=skill_id or agent.slug,
            message_count=1,
            last_message_id=message_id,
            metadata=metadata or {},
            caller_instance_id=caller_info.get("instance_id") if caller_info else None,
            caller_agent_id=caller_info.get("agent_id") if caller_info else None,
            caller_ip=caller_info.get("ip") if caller_info else None,
        )
        self.db.add(task)
        self.db.commit()

        # Execute agent turn
        try:
            response_text = await self._execute_agent_turn(
                conversation=conversation,
                agent=agent,
                user_message=text_content,
            )

            # Update task with completion
            task.status = "completed"
            task.completed_at = datetime.now(timezone.utc)
            task.artifacts = [{
                "name": "response",
                "parts": [{"text": response_text}],
            }]
            self.db.commit()

        except Exception as e:
            logger.exception(f"[A2A] Agent execution failed: {e}")
            task.status = "failed"
            task.status_message = str(e)
            task.completed_at = datetime.now(timezone.utc)
            self.db.commit()

        return task.to_a2a_task(include_history=True)

    async def send_message_streaming(
        self,
        message: Dict[str, Any],
        configuration: Optional[Dict[str, Any]] = None,
        metadata: Optional[Dict[str, Any]] = None,
        caller_info: Optional[Dict[str, Any]] = None,
    ) -> AsyncGenerator[Dict[str, Any], None]:
        """Streaming variant of SendMessage — yields SSE-shaped events.

        The blocking ``send_message`` collects every execute_turn chunk
        into a single text blob and returns at the end; this method yields
        each chunk as it arrives so federated peers using ``/a2a/v1/stream``
        get a real token-by-token feed instead of one big payload after
        the full round-trip.

        Yielded event shape (each dict becomes one ``event: <name>\\ndata: <json>\\n\\n``):

          - ``{event: "taskCreated", data: <A2ATask>}`` — sent once the
            task row is committed.
          - ``{event: "chunk", data: <execute_turn chunk>}`` — for each
            content / tool_call / tool_result chunk from the graph
            executor.
          - ``{event: "taskComplete", data: <A2ATask with artifacts>}`` —
            sent after the graph executor returns and the task is
            updated with status=completed/failed.
          - ``{event: "error", data: {error: str}}`` — terminal failure
            (no taskCreated/taskComplete will follow).

        Continuing an existing task (``message.taskId`` set) is not yet
        supported on the streaming path; falls back to the blocking
        ``send_message`` and yields a single ``taskComplete``. New tasks
        get the full token stream.
        """
        try:
            parts = message.get("parts", [])
            text_content = self._extract_text_from_parts(parts)
            if not text_content:
                yield {"event": "error", "data": {"error": "Message must contain at least one text part"}}
                return

            context_id = message.get("contextId")
            task_id = message.get("taskId")
            message_id = message.get("messageId", str(uuid.uuid4()))

            # Continuing an existing task — fall back to the blocking path
            # for now and emit a single taskComplete. Federated peers that
            # advertise streaming still see taskCreated/taskComplete events
            # so the wire format stays compatible.
            if task_id:
                result, error = await self.send_message(
                    message=message,
                    configuration=configuration,
                    metadata=metadata,
                    caller_info=caller_info,
                )
                if error:
                    yield {"event": "error", "data": {"error": error}}
                    return
                yield {"event": "taskCreated", "data": result}
                yield {"event": "taskComplete", "data": result}
                return

            # New task — set up + stream
            skill_id = None
            if configuration:
                skill_id = configuration.get("acceptedOutputModes", [None])[0]
                skill_id = skill_id or configuration.get("skillId")

            is_federated = bool(caller_info and caller_info.get("instance_id"))
            agent, error = self._resolve_agent(skill_id, check_federation=is_federated)
            if not agent:
                # Mirror _create_task: create a rejected task row + emit it
                # as taskCreated, then taskComplete.
                task = A2ATask(
                    task_id=str(uuid.uuid4()),
                    context_id=context_id or str(uuid.uuid4()),
                    status="rejected",
                    status_message=error or "No agent available",
                    skill_id=skill_id,
                    metadata=metadata or {},
                    caller_instance_id=caller_info.get("instance_id") if caller_info else None,
                    caller_agent_id=caller_info.get("agent_id") if caller_info else None,
                    caller_ip=caller_info.get("ip") if caller_info else None,
                )
                self.db.add(task)
                self.db.commit()
                payload = task.to_a2a_task()
                yield {"event": "taskCreated", "data": payload}
                yield {"event": "taskComplete", "data": payload}
                return

            # Federation invocation access policy — mirror _create_task. Gate
            # before the rate-limit check so a disallowed caller never runs.
            denied = self._enforce_invocation_access(
                agent,
                caller_info,
                task_id=str(uuid.uuid4()),
                context_id=context_id or str(uuid.uuid4()),
                skill_id=skill_id,
                metadata=metadata,
            )
            if denied is not None:
                payload = denied.to_a2a_task()
                yield {"event": "taskCreated", "data": payload}
                yield {"event": "taskComplete", "data": payload}
                return

            # Rate-limit every external invocation — mirror _create_task. Shared
            # limiter keys on instance_id (federated) or caller IP (anonymous);
            # internal in-process calls (caller_info None) are exempt.
            if caller_info is not None:
                ecosystem_slug = agent.ecosystem.slug if agent.ecosystem else "unknown"
                allowed, rate_error, rate_stats = check_per_agent_rate_limit(
                    instance_id=caller_info.get("instance_id"),
                    ecosystem_slug=ecosystem_slug,
                    agent_slug=agent.slug,
                    db=self.db,
                    ip=caller_info.get("ip"),
                )
                if not allowed:
                    task = A2ATask(
                        task_id=str(uuid.uuid4()),
                        context_id=context_id or str(uuid.uuid4()),
                        status="rejected",
                        status_message=rate_error or "Rate limit exceeded",
                        skill_id=skill_id,
                        metadata={**(metadata or {}), "rate_limit_stats": rate_stats},
                        caller_instance_id=caller_info.get("instance_id"),
                        caller_agent_id=caller_info.get("agent_id"),
                        caller_ip=caller_info.get("ip"),
                    )
                    self.db.add(task)
                    self.db.commit()
                    logger.info(
                        "[A2A] Streaming task rejected (rate limit): caller=%s agent=%s/%s",
                        rate_stats.get("identity", "?"), ecosystem_slug, agent.slug,
                    )
                    payload = task.to_a2a_task()
                    yield {"event": "taskCreated", "data": payload}
                    yield {"event": "taskComplete", "data": payload}
                    return

            # Create the conversation + task rows
            new_task_id = str(uuid.uuid4())
            new_context_id = context_id or str(uuid.uuid4())
            conversation = Conversation(
                title=f"A2A Task: {new_task_id[:8]}",
                agent_id=agent.id,
                ecosystem_id=agent.ecosystem_id,
                conversation_type="a2a-task",
                is_active=True,
                metadata={"a2a_task_id": new_task_id, "a2a_context_id": new_context_id},
            )
            self.db.add(conversation)
            self.db.flush()
            task = A2ATask(
                task_id=new_task_id,
                context_id=new_context_id,
                conversation_id=conversation.id,
                agent_id=agent.id,
                ecosystem_id=agent.ecosystem_id,
                status="working",
                skill_id=skill_id or agent.slug,
                message_count=1,
                last_message_id=message_id,
                metadata=metadata or {},
                caller_instance_id=caller_info.get("instance_id") if caller_info else None,
                caller_agent_id=caller_info.get("agent_id") if caller_info else None,
                caller_ip=caller_info.get("ip") if caller_info else None,
            )
            self.db.add(task)
            self.db.commit()

            # Emit taskCreated as soon as the row is durable
            yield {"event": "taskCreated", "data": task.to_a2a_task()}

            # Stream chunks from the graph executor
            from modules.conversations.graph_executor import ConversationGraphExecutor
            from modules.providers.llm_priority import LLMPriority

            if conversation.agent_id != agent.id:
                conversation.agent_id = agent.id
                self.db.flush()

            executor = ConversationGraphExecutor(self.db)
            response_text = ""
            from modules.conversations.chat_surface import (
                ChatSurface,
                default_turn_metadata,
            )
            try:
                async for chunk in executor.execute_turn(
                    conversation=conversation,
                    user_message=text_content,
                    user=None,
                    metadata=default_turn_metadata(
                        ChatSurface.A2A_SENDMESSAGE_STREAMING,
                        extra={"is_a2a": True},
                    ),
                    priority=LLMPriority.NORMAL,
                    persist_user_message=True,
                ):
                    if isinstance(chunk, dict):
                        ctype = chunk.get("type")
                        if ctype == "content":
                            response_text += chunk.get("content", "")
                        elif ctype == "complete" and "response" in chunk:
                            response_text = chunk["response"]
                    # Yield every chunk through — federated peers can
                    # filter on type themselves.
                    yield {"event": "chunk", "data": chunk if isinstance(chunk, dict) else {"raw": str(chunk)}}

                task.status = "completed"
                task.completed_at = datetime.now(timezone.utc)
                task.artifacts = [{"name": "response", "parts": [{"text": response_text or "No response generated"}]}]
                self.db.commit()
            except Exception as exec_err:
                logger.exception(f"[A2A] Streaming agent execution failed: {exec_err}")
                task.status = "failed"
                task.status_message = str(exec_err)
                task.completed_at = datetime.now(timezone.utc)
                self.db.commit()
                # Don't yield error here — yield taskComplete with the
                # failed status so peers see a single terminal event.

            yield {"event": "taskComplete", "data": task.to_a2a_task(include_history=True)}

        except Exception as e:
            logger.exception(f"[A2A] SendMessage streaming failed: {e}")
            yield {"event": "error", "data": {"error": str(e)}}

    async def _continue_task(
        self,
        task: A2ATask,
        text_content: str,
        message_id: str,
    ) -> Dict[str, Any]:
        """
        Continue an existing task with a new message.
        """
        if not task.conversation:
            return {
                "error": "Task has no associated conversation",
                "task": task.to_a2a_task(),
            }

        # Update task status
        task.status = "working"
        task.message_count += 1
        task.last_message_id = message_id
        self.db.commit()

        # Execute next turn
        try:
            agent = task.agent
            if not agent:
                agent = self.db.query(Agent).filter(Agent.id == task.agent_id).first()

            response_text = await self._execute_agent_turn(
                conversation=task.conversation,
                agent=agent,
                user_message=text_content,
            )

            # Update task
            task.status = "completed"
            task.completed_at = datetime.now(timezone.utc)
            task.artifacts = task.artifacts or []
            task.artifacts.append({
                "name": f"response_{task.message_count}",
                "parts": [{"text": response_text}],
            })
            self.db.commit()

        except Exception as e:
            logger.exception(f"[A2A] Agent execution failed: {e}")
            task.status = "failed"
            task.status_message = str(e)
            self.db.commit()

        return task.to_a2a_task(include_history=True)

    def _check_ecosystem_federation(self, ecosystem: Ecosystem) -> Tuple[bool, Optional[str]]:
        """
        Check if federation is enabled for an ecosystem.

        Args:
            ecosystem: The target ecosystem

        Returns:
            Tuple of (is_allowed, error_message)
        """
        if not ecosystem:
            return False, "Ecosystem not found"

        if not ecosystem.is_active:
            return False, f"Ecosystem '{ecosystem.slug}' is not active"

        # Check per-ecosystem federation setting
        if not ecosystem.ap_federation_enabled:
            logger.warning(
                f"[A2A] Federation disabled for ecosystem '{ecosystem.slug}'"
            )
            return False, f"Federation is disabled for ecosystem '{ecosystem.slug}'"

        return True, None

    def _resolve_agent(
        self,
        skill_id: Optional[str],
        check_federation: bool = True,
    ) -> Tuple[Optional[Agent], Optional[str]]:
        """
        Resolve a skill ID to an agent.

        Skills map to agents by slug.

        Args:
            skill_id: The skill/agent ID to resolve
            check_federation: Whether to verify ecosystem federation is enabled

        Returns:
            Tuple of (agent, error_message)
        """
        agent = None

        if skill_id:
            # Try to find by slug
            agent = self.db.query(Agent).filter(
                Agent.slug == skill_id,
                Agent.is_active == True,
            ).first()

            if not agent:
                # Try to find by ID
                try:
                    agent_id = int(skill_id)
                    agent = self.db.query(Agent).filter(
                        Agent.id == agent_id,
                        Agent.is_active == True,
                    ).first()
                except ValueError:
                    pass

        if not agent:
            # Fall back to a default public agent
            # Look for an agent marked as default or first public agent
            agent = self.db.query(Agent).filter(
                Agent.is_active == True,
                Agent.visibility == "public",
            ).first()

        if not agent:
            return None, f"No agent found for skill: {skill_id}" if skill_id else "No default agent available"

        # Check ecosystem federation if this is a federated request
        if check_federation and agent.ecosystem:
            allowed, error = self._check_ecosystem_federation(agent.ecosystem)
            if not allowed:
                return None, error

        return agent, None

    async def _execute_agent_turn(
        self,
        conversation: Conversation,
        agent: Agent,
        user_message: str,
    ) -> str:
        """
        Execute a single agent turn.

        Creates messages and invokes the agent via the graph executor.
        """
        from modules.conversations.graph_executor import ConversationGraphExecutor
        from modules.providers.llm_priority import LLMPriority

        # Ensure conversation is linked to the agent
        if conversation.agent_id != agent.id:
            conversation.agent_id = agent.id
            self.db.flush()

        # Create graph executor
        executor = ConversationGraphExecutor(self.db)

        # Execute via graph executor - collect all chunks to get final response
        # execute_turn handles user message persistence internally
        from modules.conversations.chat_surface import (
            ChatSurface,
            default_turn_metadata,
        )

        response_text = ""
        async for chunk in executor.execute_turn(
            conversation=conversation,
            user_message=user_message,
            user=None,  # A2A has no user
            metadata=default_turn_metadata(
                ChatSurface.A2A_SENDMESSAGE,
                extra={"is_a2a": True},
            ),
            priority=LLMPriority.NORMAL,  # A2A isn't interactive
            persist_user_message=True,
        ):
            # Extract text from chunks
            if isinstance(chunk, dict):
                if chunk.get("type") == "content":
                    response_text += chunk.get("content", "")
                elif chunk.get("type") == "complete":
                    # Final chunk may have full response
                    if "response" in chunk:
                        response_text = chunk["response"]
                    break

        return response_text or "No response generated"

    def _extract_text_from_parts(self, parts: List[Dict[str, Any]]) -> str:
        """
        Extract text content from A2A message parts.
        """
        texts = []
        for part in parts:
            if "text" in part:
                texts.append(part["text"])
            elif "data" in part:
                # Convert data to string representation
                texts.append(str(part["data"]))
        return "\n".join(texts)


# Convenience function
def get_task_executor(db: Session) -> A2ATaskExecutor:
    """Get an A2A task executor instance."""
    return A2ATaskExecutor(db)
