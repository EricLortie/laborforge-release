"""
Skill Call Node - Execute skills from workflows.

Enables workflows to execute parameterized prompt templates (skills) as workflow steps,
bridging the gap between low-level tools and high-level workflow orchestration.
"""

import logging
import time
from typing import Dict, Any, List, Optional

from modules.workflows.nodes.base import WorkflowNode, NodeExecutionError

logger = logging.getLogger(__name__)


class SkillCallNode(WorkflowNode):
    """
    Execute a skill within a workflow.

    This node enables workflows to call skills (parameterized prompt templates),
    allowing complex procedural knowledge to be invoked as single workflow steps.

    Config:
        skill_slug: Slug of the skill to execute (e.g., "summarize-document")
        parameters: Dict of skill parameters (supports {{state.key}} interpolation)
        output_key: Key to store skill output (default: "skill_result")
        agent_id: Optional agent ID to use for execution (uses default if not specified)

    Output State:
        <output_key>: Output content from the skill execution
        <output_key>_execution_id: ID of the skill execution record
        skill_name: Name of the executed skill
        skill_duration_ms: Execution duration in milliseconds

    Example:
        ```yaml
        - id: summarize
          type: skill_call
          config:
            skill_slug: "summarize-document"
            parameters:
              content: "{{state.document_content}}"
              format: "bullet_points"
              max_length: "500 words"
            output_key: "summary"
        ```
    """

    # Required config keys for compiler validation
    required_config_keys = ["skill_slug"]

    @classmethod
    def validate_config(cls, config: Dict[str, Any]) -> List[str]:
        """
        Validate node configuration.

        Args:
            config: Node configuration dictionary

        Returns:
            List of validation error messages (empty if valid)
        """
        errors = []

        # Validate skill_slug
        skill_slug = config.get("skill_slug")
        if skill_slug:
            if not isinstance(skill_slug, str):
                errors.append("'skill_slug' must be a string")
            elif len(skill_slug) < 2:
                errors.append("'skill_slug' must be at least 2 characters")

        # Validate parameters if provided
        parameters = config.get("parameters")
        if parameters is not None and not isinstance(parameters, dict):
            errors.append("'parameters' must be a dictionary")

        # Validate output_key if provided
        output_key = config.get("output_key")
        if output_key is not None and not isinstance(output_key, str):
            errors.append("'output_key' must be a string")

        # Validate agent_id if provided
        agent_id = config.get("agent_id")
        if agent_id is not None and not isinstance(agent_id, (int, str)):
            errors.append("'agent_id' must be an integer or string template")

        return errors

    def __init__(self, node_id: str, config: Dict[str, Any], label: str = None):
        super().__init__(node_id, "skill_call", config, label)

    async def execute(self, state: Dict[str, Any]) -> Dict[str, Any]:
        """
        Execute a skill with the given parameters.

        Args:
            state: Current workflow state

        Returns:
            Dict with state updates including skill output
        """
        from modules.database import SessionLocal
        from modules.services.skill_service import SkillService
        from modules.services.skill_execution_service import SkillExecutionService

        # Get configuration
        skill_slug = self._get_config_value("skill_slug", required=True)
        parameters = self._get_config_value("parameters", default={})
        output_key = self._get_config_value("output_key", default="skill_result")
        agent_id = self._get_config_value("agent_id", default=None)

        # Get ecosystem_id from state
        ecosystem_id = self._get_state_value(state, "ecosystem_id")
        if not ecosystem_id:
            raise NodeExecutionError(
                self.node_id,
                "ecosystem_id not found in workflow state"
            )

        # Interpolate skill_slug if it's a template
        skill_slug = self._interpolate(skill_slug, state)

        # Interpolate parameters from state
        interpolated_params = self._interpolate_dict(parameters, state)

        # Interpolate agent_id if it's a template
        if agent_id and isinstance(agent_id, str):
            agent_id = self._interpolate(agent_id, state)
            if agent_id:
                try:
                    agent_id = int(agent_id)
                except (ValueError, TypeError):
                    logger.warning(f"Could not convert agent_id '{agent_id}' to int, using None")
                    agent_id = None

        # Get conversation_id from state if available
        conversation_id = self._get_state_value(state, "conversation_id")

        db = SessionLocal()
        try:
            # Resolve the skill
            logger.debug(f"Resolving skill: {skill_slug} for ecosystem {ecosystem_id}")
            skill_service = SkillService(db, ecosystem_id)
            skill = skill_service.resolve_skill(skill_slug)

            if not skill:
                raise NodeExecutionError(
                    self.node_id,
                    f"Skill '{skill_slug}' not found in ecosystem {ecosystem_id}"
                )

            # Execute the skill
            logger.info(f"Executing skill: {skill.name} (slug: {skill_slug})")
            start_time = time.time()

            execution_service = SkillExecutionService(db, ecosystem_id)
            execution = await execution_service.execute(
                skill=skill,
                parameters=interpolated_params,
                agent_id=agent_id,
                conversation_id=conversation_id,
            )

            duration_ms = int((time.time() - start_time) * 1000)

            if execution.status == "failed":
                raise NodeExecutionError(
                    self.node_id,
                    f"Skill execution failed: {execution.error_message}"
                )

            logger.info(f"Skill {skill.name} executed successfully in {duration_ms}ms")

            return {
                "state": {
                    output_key: execution.output,
                    f"{output_key}_execution_id": execution.id,
                    "skill_name": skill.name,
                    "skill_slug": skill.slug,
                    "skill_duration_ms": execution.duration_ms,
                    "skill_input_tokens": execution.input_tokens,
                    "skill_output_tokens": execution.output_tokens,
                },
                "logs": [
                    f"Skill '{skill.name}' executed in {duration_ms}ms",
                    f"Output tokens: {execution.output_tokens}, Input tokens: {execution.input_tokens}",
                ]
            }

        except NodeExecutionError:
            raise

        except Exception as e:
            logger.error(f"Skill call failed: {e}", exc_info=True)
            raise NodeExecutionError(
                self.node_id,
                f"Failed to execute skill '{skill_slug}': {str(e)}",
                original_error=e
            )

        finally:
            db.close()
