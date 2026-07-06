"""
Skill Execution Service

Handles the execution of skills with parameter validation,
template resolution, LLM invocation, and execution tracking.
"""

import logging
import json
import os
from datetime import datetime, timezone
from typing import Dict, Any, Optional

from sqlalchemy.orm import Session
from jsonschema import validate, ValidationError as JSONSchemaValidationError

from modules.models import Skill, SkillExecution, Agent
from modules.utils.template_engine import TemplateEngine
from modules.monitoring.event_bus import EventBus, MonitoringEventType
from modules.services.unified_cost_service import UnifiedCostService, UsageRecord, MODALITY_LLM

logger = logging.getLogger(__name__)


class SkillExecutionService:
    """
    Service for executing skills.

    Handles:
    - Parameter validation against input_schema
    - Template resolution with parameters
    - LLM invocation (via agent or direct)
    - Execution tracking and metrics
    """

    def __init__(self, db: Session, ecosystem_id: int):
        """
        Initialize skill execution service.

        Args:
            db: Database session
            ecosystem_id: Current ecosystem context
        """
        self.db = db
        self.ecosystem_id = ecosystem_id
        self.template_engine = TemplateEngine()
        self.event_bus = EventBus()

    def _validate_parameters(
        self,
        input_schema: Dict[str, Any],
        parameters: Dict[str, Any]
    ) -> None:
        """
        Validate parameters against the skill's input schema.

        Args:
            input_schema: JSON Schema for input validation
            parameters: Parameters to validate

        Raises:
            ValueError: If validation fails
        """
        if not input_schema:
            return

        try:
            validate(instance=parameters, schema=input_schema)
        except JSONSchemaValidationError as e:
            raise ValueError(f"Parameter validation failed: {e.message}")

    def _resolve_prompt(
        self,
        template: str,
        parameters: Dict[str, Any],
        skill_slug: Optional[str] = None,
    ) -> str:
        """
        Resolve the prompt template with parameters.

        Args:
            template: Prompt template with {{variable}} placeholders
            parameters: Parameters for substitution
            skill_slug: Optional slug for logging when template validation fails

        Returns:
            Resolved prompt string
        """
        tmpl_errors = self.template_engine.validate_template(template)
        if tmpl_errors:
            label = skill_slug or "unknown"
            msg = f"Skill '{label}' prompt_template validation: " + "; ".join(tmpl_errors)
            strict = os.environ.get("SKILL_TEMPLATE_STRICT", "").lower() in (
                "1",
                "true",
                "yes",
            )
            if strict:
                raise ValueError(msg)
            logger.warning(msg)

        return self.template_engine.resolve(template, parameters)

    async def _execute_via_workflow(
        self,
        *,
        skill: Skill,
        parameters: Dict[str, Any],
        skill_execution_id: int,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute a workflow-backed skill by delegating to the WorkflowExecutor.

        The skill's input parameters become the workflow's ``input_state``.
        Workflow context is enriched with skill provenance (skill_id,
        skill_execution_id) so downstream nodes — and the eventual plan
        reconstruction — can join workflow traces back to the skill that
        invoked them.

        Returns the same shape as ``_execute_via_llm`` so the caller in
        ``execute()`` can store output / token counts uniformly.
        """
        from modules.models import LangGraphWorkflow
        from modules.workflows.executor import execute_workflow

        workflow = (
            self.db.query(LangGraphWorkflow)
            .filter(LangGraphWorkflow.id == skill.workflow_id)
            .first()
        )
        if workflow is None:
            raise ValueError(
                f"skill {skill.slug!r} references workflow_id={skill.workflow_id} "
                f"but no such workflow exists"
            )
        if not workflow.is_active:
            raise ValueError(
                f"workflow {workflow.slug!r} backing skill {skill.slug!r} is inactive"
            )

        # Inject skill provenance into the workflow's input state under a
        # reserved key so the workflow can both read it (for context) and so
        # post-hoc plan reconstruction can join workflow rows back to skill
        # executions without searching free text.
        input_state: Dict[str, Any] = {
            **(parameters or {}),
            "_skill_context": {
                "skill_id": skill.id,
                "skill_slug": skill.slug,
                "skill_version": skill.version,
                "skill_execution_id": skill_execution_id,
                "agent_id": agent_id,
                "conversation_id": conversation_id,
                "user_id": user_id,
                "ecosystem_id": self.ecosystem_id,
            },
        }

        # Drain the streaming executor; the final event carries the
        # completed WorkflowExecution payload.
        final_status: Optional[str] = None
        final_output_state: Dict[str, Any] = {}
        execution_id: Optional[int] = None
        total_cost = 0.0
        async for event in execute_workflow(
            workflow=workflow,
            input_state=input_state,
            trigger_type="skill_execution",
            triggered_by_user_id=user_id,
        ):
            if "execution_id" in event and execution_id is None:
                execution_id = event["execution_id"]
            if event.get("completed"):
                final_status = event.get("status")
                final_output_state = event.get("output_state") or {}
                total_cost = float(event.get("total_cost_usd") or 0.0)
                break
            if event.get("error"):
                # Surface the workflow error to the skill execution caller.
                raise RuntimeError(
                    f"workflow {workflow.slug!r} failed: {event.get('error')}"
                )

        if final_status not in ("completed", None):
            raise RuntimeError(
                f"workflow {workflow.slug!r} ended with status {final_status!r}"
            )

        # The workflow's output_state is a dict; the skill caller expects a
        # serializable string for `output`. We JSON-encode the whole state so
        # downstream consumers (and reconstruction tools) can re-parse it.
        return {
            "content": json.dumps(final_output_state, default=str),
            "input_tokens": int(final_output_state.get("_total_input_tokens", 0) or 0),
            "output_tokens": int(final_output_state.get("_total_output_tokens", 0) or 0),
            "cost_usd": total_cost,
            "workflow_execution_id": execution_id,
        }

    async def _execute_via_plugin(
        self,
        skill: Skill,
        parameters: Dict[str, Any],
    ) -> Dict[str, Any]:
        """Execute a plugin-backed skill: compute via a tenant plugin, no LLM.

        ``skill.backend`` is ``"plugin:<slug>.<entry_point>"``. The (already
        input_schema-validated) ``parameters`` become the plugin's typed input;
        PluginRuntime resolves the approved plugin, runs it in a sandbox, and
        validates its output against the entry point's own output_schema. Zero
        LLM tokens. See docs/plans/TENANT_PLUGIN_SYSTEM.md §3.
        """
        import json as _json

        from modules.services.plugin_runtime import PluginRuntime

        spec = str(skill.backend)[len("plugin:"):]
        if "." not in spec:
            raise ValueError(
                f"invalid plugin backend '{skill.backend}' "
                "(expected 'plugin:<slug>.<entry_point>')"
            )
        plugin_slug, entry_point = spec.split(".", 1)

        result = PluginRuntime(self.db).invoke(
            plugin_slug,
            entry_point,
            parameters,
            ecosystem_id=self.ecosystem_id,
        )
        if not result.ok:
            raise RuntimeError(f"plugin backend '{skill.backend}' failed: {result.error}")
        return {
            "content": _json.dumps(result.output, default=str),
            "input_tokens": 0,
            "output_tokens": 0,
            "cost_usd": 0.0,
        }

    async def _execute_via_llm(
        self,
        prompt: str,
        skill: Skill,
        agent_id: Optional[int] = None,
        skill_execution_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute the resolved prompt via LLM.

        Args:
            prompt: Resolved prompt to execute
            skill: Skill being executed
            agent_id: Optional agent to use for execution

        Returns:
            Dict with content, input_tokens, output_tokens, cost_usd
        """
        try:
            if agent_id:
                # Use specified agent
                agent = self.db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent:
                    raise ValueError(f"Agent {agent_id} not found")

                # Execute via agent's LLM
                return await self._execute_with_agent(
                    prompt,
                    agent,
                    skill,
                    skill_execution_id=skill_execution_id,
                    conversation_id=conversation_id,
                )
            else:
                # Use a default approach - find a suitable agent or use direct LLM
                return await self._execute_direct_llm(
                    prompt,
                    skill,
                    skill_execution_id=skill_execution_id,
                    conversation_id=conversation_id,
                )

        except Exception as e:
            logger.error(f"LLM execution failed: {e}")
            raise

    async def _execute_with_agent(
        self,
        prompt: str,
        agent: Agent,
        skill: Skill,
        skill_execution_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute prompt using a specific agent.

        Args:
            prompt: Resolved prompt
            agent: Agent to use for execution
            skill: Skill being executed

        Returns:
            Execution result dict
        """
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider
        from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver
        from modules.services.model_name_parser import ModelNameParser

        if not agent.provider or not agent.model:
            raise RuntimeError(f"Agent {agent.id} has no configured provider/model for skill execution")

        provider_name = agent.provider
        raw_model = agent.model
        parsed_provider, _parsed_rest = ModelNameParser.parse_provider_model(raw_model)
        if parsed_provider:
            provider_name = parsed_provider

        call_spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(
                ecosystem_id=self.ecosystem_id,
                agent_id=agent.id,
                capability="text_generation",
                provider=provider_name,
            )
        )
        client = LiteLLMUnifiedProvider(
            provider=provider_name,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent.id,
            runtime_call_spec=call_spec,
        )
        _, resolved_native = call_spec.litellm_model.split("/", 1)

        # Build message for LLM
        messages = [{"role": "user", "content": prompt}]

        # Include output format guidance if provided
        if skill.output_format:
            messages.insert(0, {
                "role": "system",
                "content": f"Output format guidance: {skill.output_format}"
            })

        # Execute
        response = await client.acompletion(
            messages=messages,
            conversation_id=conversation_id,
            skill_execution_id=skill_execution_id,
            operation="skill_execution_agent",
            request_metadata={"skill_slug": skill.slug},
        )

        usage = getattr(response, "usage", None)
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
        cost = UnifiedCostService(self.db).calculate_cost(UsageRecord(
            provider=provider_name,
            model_name=resolved_native,
            modality=MODALITY_LLM,
            ecosystem_id=self.ecosystem_id,
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            skill_execution_id=skill_execution_id,
            agent_id=agent.id,
            conversation_id=conversation_id,
        ))

        return {
            "content": response.choices[0].message.content,
            "input_tokens": prompt_tokens,
            "output_tokens": completion_tokens,
            "cost_usd": cost.cost_usd or 0.0,
        }

    async def _execute_direct_llm(
        self,
        prompt: str,
        skill: Skill,
        skill_execution_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute prompt using a direct LLM call (no agent context).

        Args:
            prompt: Resolved prompt
            skill: Skill being executed

        Returns:
            Execution result dict
        """
        from modules.providers.litellm_unified import LiteLLMUnifiedProvider
        from modules.providers.unified_model_resolver import ModelResolutionScope, UnifiedModelResolver
        from modules.cascading_config import CascadingConfigManager

        model_config = CascadingConfigManager(self.db).get_default_model_config(
            self.ecosystem_id,
            "text_generation",
        )
        if not model_config or not model_config.get("provider") or not model_config.get("model"):
            raise RuntimeError(
                f"No text_generation model configured for ecosystem {self.ecosystem_id}"
            )

        provider_name = model_config["provider"]
        call_spec = UnifiedModelResolver().resolve_model(
            ModelResolutionScope(
                ecosystem_id=self.ecosystem_id,
                agent_id=None,
                capability="text_generation",
                provider=provider_name,
            )
        )
        native_model = call_spec.litellm_model.split("/", 1)[1]
        client = LiteLLMUnifiedProvider(
            provider=provider_name,
            ecosystem_id=self.ecosystem_id,
            runtime_call_spec=call_spec,
        )

        messages = [{"role": "user", "content": prompt}]

        if skill.output_format:
            messages.insert(0, {
                "role": "system",
                "content": f"Output format guidance: {skill.output_format}"
            })

        response = await client.acompletion(
            messages=messages,
            conversation_id=conversation_id,
            skill_execution_id=skill_execution_id,
            operation="skill_execution_direct",
            request_metadata={"skill_slug": skill.slug},
        )

        usage = getattr(response, "usage", None)
        prompt_tokens = int(getattr(usage, "prompt_tokens", 0) or 0) if usage else 0
        completion_tokens = int(getattr(usage, "completion_tokens", 0) or 0) if usage else 0
        cost = UnifiedCostService(self.db).calculate_cost(UsageRecord(
            provider=provider_name,
            model_name=native_model,
            modality=MODALITY_LLM,
            ecosystem_id=self.ecosystem_id,
            input_tokens=prompt_tokens,
            output_tokens=completion_tokens,
            skill_execution_id=skill_execution_id,
            conversation_id=conversation_id,
        ))

        return {
            "content": response.choices[0].message.content,
            "input_tokens": prompt_tokens,
            "output_tokens": completion_tokens,
            "cost_usd": cost.cost_usd or 0.0,
        }

    def _emit_event(
        self,
        event_type: str,
        execution: SkillExecution,
        error: Optional[Exception] = None
    ) -> None:
        """
        Emit monitoring event for skill execution.

        Args:
            event_type: Event type string
            execution: Skill execution record
            error: Optional error if execution failed
        """
        try:
            self.event_bus.emit(
                event_type,
                {
                    "execution_id": execution.id,
                    "skill_id": execution.skill_id,
                    "ecosystem_id": execution.ecosystem_id,
                    "status": execution.status,
                    "duration_ms": execution.duration_ms,
                    "error": str(error) if error else None,
                }
            )
        except Exception as e:
            logger.warning(f"Failed to emit skill execution event: {e}")

    async def execute(
        self,
        skill: Skill,
        parameters: Dict[str, Any],
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> SkillExecution:
        """
        Execute a skill and track the execution.

        Two execution paths:

        - **Single-prompt** (skill.workflow_id IS NULL): legacy path. Resolve
          the prompt template, run a single LLM call, return the response.
        - **Workflow-backed** (skill.workflow_id IS NOT NULL): delegate to
          ``WorkflowExecutor.execute_workflow``. The skill's ``input_schema``
          becomes the workflow's input contract; the workflow's
          ``output_state`` is captured as the skill's ``output``. The
          per-node execution trace is preserved by the workflow runtime
          (WorkflowExecution + WorkflowNodeExecution rows), so plan
          reconstruction can walk it later.

        Args:
            skill: Skill to execute
            parameters: Input parameters for the skill
            agent_id: Optional agent to use for execution
            conversation_id: Optional conversation context
            user_id: Optional user who triggered execution

        Returns:
            SkillExecution record with results
        """
        # 1. Validate parameters against input_schema
        self._validate_parameters(skill.input_schema or {}, parameters)

        # 2. Resolve prompt template (no-op stand-in for workflow-backed
        #    skills, which use parameters directly as workflow input_state).
        if skill.workflow_id is None:
            resolved_prompt = self._resolve_prompt(
                skill.prompt_template, parameters, skill_slug=skill.slug
            )
        else:
            # For workflow-backed skills, the "resolved prompt" is the
            # workflow's input contract — useful to log for debugging /
            # reconstruction without triggering template-engine validation
            # against a prompt that was never intended for direct LLM call.
            resolved_prompt = json.dumps(
                {"workflow_id": skill.workflow_id, "input_state": parameters},
                default=str,
            )

        # 3. Runtime security scan (Cisco AI Defense Skill Scanner)
        # Only scans user-provided parameters for injection attacks.
        # The skill template itself is scanned at creation/update time.
        security_scan_result = None
        if parameters:  # Only scan if there are user-provided parameters
            try:
                from modules.security.skill_scanner import get_scanner_service
                from modules.database import SessionLocal

                # Use a separate DB session for the scan to avoid conflicts
                db_scan = SessionLocal()
                try:
                    scanner = get_scanner_service(db_scan)
                    if scanner.is_available:
                        # Scan parameters using runtime_arguments method
                        # (parameters are the dynamic, potentially untrusted input)
                        security_scan_result = scanner.scan_runtime_arguments(
                            tool_name=f"skill:{skill.slug}",
                            arguments=parameters,
                            input_schema=skill.input_schema,
                            conversation_id=conversation_id,
                            ecosystem_id=self.ecosystem_id,
                        )
                        if not security_scan_result.is_safe:
                            logger.warning(
                                f"Security scan flagged skill '{skill.slug}' parameters: "
                                f"{security_scan_result.critical_count} critical, "
                                f"{security_scan_result.high_count} high severity findings"
                            )
                        db_scan.commit()
                finally:
                    db_scan.close()
            except ImportError:
                # Scanner not installed - continue without scanning
                pass
            except Exception as scan_error:
                logger.debug(f"Skill security scan failed (continuing): {scan_error}")

        # 4. Create execution record
        execution = SkillExecution(
            skill_id=skill.id,
            skill_version=skill.version,
            ecosystem_id=self.ecosystem_id,
            agent_id=agent_id,
            conversation_id=conversation_id,
            user_id=user_id,
            input_parameters=parameters,
            resolved_prompt=resolved_prompt,
            status="pending",
            started_at=datetime.now(timezone.utc),
            input_tokens=0,
            output_tokens=0,
            total_cost_usd=0.0,
        )
        self.db.add(execution)
        self.db.flush()  # Get ID without committing

        # 5. Emit start event
        self._emit_event("SKILL_EXECUTION_STARTED", execution)

        # 6. Execute — branch on skill kind
        try:
            execution.status = "running"
            self.db.flush()

            if skill.backend and str(skill.backend).startswith("plugin:"):
                # Plugin-backed: compute deterministically via a tenant plugin
                # instead of prompting an LLM (docs/plans/TENANT_PLUGIN_SYSTEM.md §3).
                result = await self._execute_via_plugin(
                    skill=skill,
                    parameters=parameters,
                )
            elif skill.workflow_id is not None:
                # Workflow-backed: hand off to the WorkflowExecutor. The
                # workflow's per-node trace is persisted by that runtime,
                # so we just record the final output + token totals here.
                result = await self._execute_via_workflow(
                    skill=skill,
                    parameters=parameters,
                    skill_execution_id=execution.id,
                    agent_id=agent_id,
                    conversation_id=conversation_id,
                    user_id=user_id,
                )
            else:
                result = await self._execute_via_llm(
                    resolved_prompt,
                    skill,
                    agent_id,
                    skill_execution_id=execution.id,
                    conversation_id=conversation_id,
                )

            execution.status = "completed"
            execution.output = result.get("content", "")
            execution.input_tokens = result.get("input_tokens", 0)
            execution.output_tokens = result.get("output_tokens", 0)
            execution.total_cost_usd = result.get("cost_usd", 0.0)

        except Exception as e:
            execution.status = "failed"
            execution.error_message = str(e)
            self._emit_event("SKILL_EXECUTION_FAILED", execution, error=e)
            logger.error(f"Skill execution failed: {e}")

        finally:
            # Calculate duration
            execution.completed_at = datetime.now(timezone.utc)
            if execution.started_at:
                execution.duration_ms = (
                    execution.completed_at - execution.started_at
                ).total_seconds() * 1000

            # Update skill stats
            skill.execution_count += 1
            skill.last_executed_at = execution.completed_at

            self.db.commit()

        # Emit completion event if successful
        if execution.status == "completed":
            self._emit_event("SKILL_EXECUTION_COMPLETED", execution)

        return execution

    def execute_sync(
        self,
        skill: Skill,
        parameters: Dict[str, Any],
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
        user_id: Optional[int] = None,
    ) -> SkillExecution:
        """
        Synchronous wrapper for execute().

        For use in contexts where async is not available.
        """
        import asyncio

        try:
            loop = asyncio.get_event_loop()
        except RuntimeError:
            loop = asyncio.new_event_loop()
            asyncio.set_event_loop(loop)

        return loop.run_until_complete(
            self.execute(skill, parameters, agent_id, conversation_id, user_id)
        )

    def preview_prompt(
        self,
        skill: Skill,
        parameters: Dict[str, Any],
    ) -> str:
        """
        Preview the resolved prompt without executing.

        Useful for debugging and testing skill templates.

        Args:
            skill: Skill to preview
            parameters: Input parameters

        Returns:
            Resolved prompt string
        """
        self._validate_parameters(skill.input_schema or {}, parameters)
        return self._resolve_prompt(
            skill.prompt_template, parameters, skill_slug=skill.slug
        )
