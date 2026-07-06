"""
Skills MCP Server - Core Implementation

Provides tools for agents to discover and execute reusable skills.
Skills are parameterized prompt templates that encapsulate procedural knowledge.

Also includes external registry tools for discovering and importing skills
from external sources like ClawHub and MCP Registry.

Migrated to standardized MCP framework.
"""

import logging
import json
from typing import Dict, Any, Optional, List
from datetime import datetime

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


def _coerce_skill_parameters(tool_name: str, parameters: Any) -> Any:
    """
    Defensive parameter-shape coercion for execute_skill / preview_skill.

    Frontier-model agents (Hipster Harmonizer, observed 2026-06-03 in
    conv 800 while triaging a Tarot of the Times incident) routinely
    produce stringified JSON when a tool's schema asks for a "JSON
    object" — confusing the literal/encoded distinction. The
    signatures here are ``parameters: Optional[Dict[...]]``, so a
    string crashes downstream with an unhelpful error. The agent's
    paraphrase of that failure ("the parameters field needs to be a
    proper dict, not a string") was indistinguishable from a tool-
    surface bug.

    Behaviour:

    - ``None`` or already-dict → passes through.
    - String → ``json.loads`` once. If it yields a dict, use it; if
      it yields any other type or fails to parse, return a structured
      ``{"status": "error", "error": "..."}`` payload that names the
      shape problem and shows the agent what good input looks like.
      Callers check ``isinstance(result, dict) and result.get("status")
      == "error"`` to short-circuit on the failure path.
    - Any other non-dict type → same structured error.

    F12 in the 2026-06-03 friction audit.
    """
    if parameters is None or isinstance(parameters, dict):
        return parameters

    if isinstance(parameters, str):
        try:
            decoded = json.loads(parameters)
        except Exception:
            return {
                "status": "error",
                "error": (
                    f"{tool_name} received `parameters` as a non-JSON string. "
                    "Pass `parameters` as a structured JSON object, e.g. "
                    '{"target_agent_id": 42, "tier": "shallow"} — not as a '
                    "JSON-encoded string and not as freeform text."
                ),
            }
        if not isinstance(decoded, dict):
            return {
                "status": "error",
                "error": (
                    f"{tool_name} received `parameters` as a JSON-encoded "
                    f"{type(decoded).__name__}, but a JSON object (dict) is "
                    'required. Pass `parameters` as e.g. {"key": "value"}.'
                ),
            }
        return decoded

    return {
        "status": "error",
        "error": (
            f"{tool_name} received `parameters` as {type(parameters).__name__}, "
            "but a JSON object (dict) is required. Pass `parameters` as a "
            'structured object, e.g. {"key": "value"}.'
        ),
    }


class SkillsServer(BaseMCPServer):
    """
    Skills MCP Server implementation.

    Provides tools for agents to:
    - List available skills in their ecosystem
    - Get detailed information about specific skills
    - Execute skills with parameters
    - View execution history
    """

    SERVER_NAME = "skills-mcp-server"
    SERVER_VERSION = "1.1.0"
    SERVER_DESCRIPTION = "Discover, execute, and import skills from local and external registries"

    @mcp_tool(
        name="list_available_skills",
        title="List Available Skills",
        description="List skills available to the current agent, including system and ecosystem skills",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_available_skills(
        self,
        category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List skills available to the current agent.

        Args:
            category: Filter by category (coding, research, content, admin, etc.)
            search: Search term for name/description
            limit: Maximum number of results
            ecosystem_id: Ecosystem context
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)

            skills = service.get_accessible_skills(
                category=category,
                search=search,
                limit=limit,
            )

            # Format for agent consumption
            skill_list = []
            for skill in skills:
                skill_list.append({
                    "slug": skill.slug,
                    "name": skill.name,
                    "description": skill.description,
                    "category": skill.category,
                    "visibility": skill.visibility,
                    "is_system": skill.is_system,
                    "required_tools": skill.required_tools or [],
                    "tags": skill.tags or [],
                    "icon": skill.icon,
                    "execution_count": skill.execution_count,
                })

            return {
                "status": "success",
                "count": len(skill_list),
                "skills": skill_list,
                "categories": service.get_categories(),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_skill_details",
        title="Get Skill Details",
        description="Get detailed information about a skill including its input parameters",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_skill_details(
        self,
        skill_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get detailed information about a skill.

        Args:
            skill_slug: The slug of the skill to get details for
            ecosystem_id: Ecosystem context
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)
            skill = service.resolve_skill(skill_slug)

            if not skill:
                return {
                    "status": "error",
                    "error": f"Skill '{skill_slug}' not found",
                }

            # Get input parameter details from schema
            input_schema = skill.input_schema or {}
            parameters = []
            if input_schema.get("properties"):
                required = input_schema.get("required", [])
                for name, prop in input_schema["properties"].items():
                    parameters.append({
                        "name": name,
                        "type": prop.get("type", "string"),
                        "description": prop.get("description", ""),
                        "required": name in required,
                        "enum": prop.get("enum"),
                        "default": prop.get("default"),
                    })

            return {
                "status": "success",
                "skill": {
                    "slug": skill.slug,
                    "name": skill.name,
                    "description": skill.description,
                    "category": skill.category,
                    "prompt_template": skill.prompt_template,
                    "parameters": parameters,
                    "input_schema": input_schema,
                    "output_format": skill.output_format,
                    "required_tools": skill.required_tools or [],
                    "required_capabilities": skill.required_capabilities or [],
                    "visibility": skill.visibility,
                    "is_system": skill.is_system,
                    "version": skill.version,
                    "author": skill.author,
                    "tags": skill.tags or [],
                    "icon": skill.icon,
                    "execution_count": skill.execution_count,
                },
            }
        finally:
            db.close()

    @mcp_tool(
        name="execute_skill",
        title="Execute Skill",
        description=(
            "Execute a skill with the given parameters and return the result. "
            "IMPORTANT: `parameters` must be a real JSON object — e.g. "
            '{"target": "agent-42", "depth": "shallow"} — NOT a JSON-encoded '
            "string. The agent runtime will JSON-decode a string once as a "
            "fallback, but a structured object is the contract."
        ),
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
    )
    async def _execute_skill(
        self,
        skill_slug: str,
        parameters: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        conversation_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Execute a skill with the given parameters.

        Args:
            skill_slug: The slug of the skill to execute
            parameters: Input parameters as a JSON object (dict). Stringified
                JSON is coerced as a defensive fallback — see the param-shape
                note on the tool description.
            ecosystem_id: Ecosystem context
            agent_id: Agent executing the skill
            conversation_id: Conversation context (optional)
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        # Defensive parameter-shape coercion (see _coerce_skill_parameters).
        coerced = _coerce_skill_parameters("execute_skill", parameters)
        if isinstance(coerced, dict) and coerced.get("status") == "error":
            return coerced
        parameters = coerced

        from modules.services.skill_service import SkillService
        from modules.services.skill_execution_service import SkillExecutionService

        db = self._get_db_session()
        try:
            # Resolve skill
            service = SkillService(db, ecosystem_id)
            skill = service.resolve_skill(skill_slug)

            if not skill:
                return {
                    "status": "error",
                    "error": f"Skill '{skill_slug}' not found",
                }

            # Execute skill
            execution_service = SkillExecutionService(db, ecosystem_id)
            execution = await execution_service.execute(
                skill=skill,
                parameters=parameters or {},
                agent_id=agent_id,
                conversation_id=conversation_id,
            )

            return {
                "status": "success" if execution.status == "completed" else execution.status,
                "execution_id": execution.id,
                "output": execution.output,
                "resolved_prompt": execution.resolved_prompt,
                "duration_ms": execution.duration_ms,
                "input_tokens": execution.input_tokens,
                "output_tokens": execution.output_tokens,
                "error_message": execution.error_message,
            }
        except ValueError as e:
            return {
                "status": "error",
                "error": str(e),
            }
        except Exception as e:
            logger.error(f"Skill execution failed: {e}")
            return {
                "status": "error",
                "error": f"Execution failed: {str(e)}",
            }
        finally:
            db.close()

    @mcp_tool(
        name="preview_skill",
        title="Preview Skill",
        description=(
            "Preview how a skill's prompt will be resolved with given "
            "parameters (without executing). IMPORTANT: `parameters` must "
            'be a real JSON object — e.g. {"target": "agent-42"} — NOT a '
            "JSON-encoded string."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _preview_skill(
        self,
        skill_slug: str,
        parameters: Optional[Dict[str, Any]] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Preview the resolved prompt without executing the skill.

        Useful for testing skill templates before execution.

        Args:
            skill_slug: The slug of the skill to preview
            parameters: Input parameters as a JSON object (dict). Stringified
                JSON is coerced as a defensive fallback — see the param-shape
                note on the tool description.
            ecosystem_id: Ecosystem context
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        # Defensive parameter-shape coercion (see _coerce_skill_parameters).
        coerced = _coerce_skill_parameters("preview_skill", parameters)
        if isinstance(coerced, dict) and coerced.get("status") == "error":
            return coerced
        parameters = coerced

        from modules.services.skill_service import SkillService
        from modules.services.skill_execution_service import SkillExecutionService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)
            skill = service.resolve_skill(skill_slug)

            if not skill:
                return {
                    "status": "error",
                    "error": f"Skill '{skill_slug}' not found",
                }

            # Preview the resolved prompt
            execution_service = SkillExecutionService(db, ecosystem_id)
            try:
                resolved_prompt = execution_service.preview_prompt(
                    skill=skill,
                    parameters=parameters or {},
                )
            except ValueError as e:
                return {
                    "status": "error",
                    "error": f"Parameter validation failed: {str(e)}",
                }

            return {
                "status": "success",
                "skill_slug": skill.slug,
                "skill_name": skill.name,
                "resolved_prompt": resolved_prompt,
                "parameters_used": parameters or {},
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_skill_execution_history",
        title="Get Skill Execution History",
        description="Get recent skill execution history",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_skill_execution_history(
        self,
        skill_slug: Optional[str] = None,
        limit: int = 10,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get recent skill execution history.

        Args:
            skill_slug: Filter by specific skill (optional)
            limit: Maximum number of results
            ecosystem_id: Ecosystem context
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)

            # Resolve skill_id if slug provided
            skill_id = None
            if skill_slug:
                skill = service.resolve_skill(skill_slug)
                if skill:
                    skill_id = skill.id
                else:
                    return {
                        "status": "error",
                        "error": f"Skill '{skill_slug}' not found",
                    }

            executions = service.get_skill_executions(
                skill_id=skill_id,
                limit=limit,
            )

            execution_list = []
            for exec in executions:
                execution_list.append({
                    "id": exec.id,
                    "skill_id": exec.skill_id,
                    "status": exec.status,
                    "input_parameters": exec.input_parameters,
                    "output_preview": (exec.output or "")[:200] + "..." if exec.output and len(exec.output) > 200 else exec.output,
                    "duration_ms": exec.duration_ms,
                    "input_tokens": exec.input_tokens,
                    "output_tokens": exec.output_tokens,
                    "total_cost_usd": exec.total_cost_usd,
                    "error_message": exec.error_message,
                    "started_at": exec.started_at.isoformat() if exec.started_at else None,
                    "completed_at": exec.completed_at.isoformat() if exec.completed_at else None,
                })

            return {
                "status": "success",
                "count": len(execution_list),
                "executions": execution_list,
            }
        finally:
            db.close()

    @mcp_tool(
        name="list_skill_categories",
        title="List Skill Categories",
        description="List all available skill categories",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_skill_categories(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List all skill categories available to the ecosystem.

        Args:
            ecosystem_id: Ecosystem context
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)
            categories = service.get_categories()

            return {
                "status": "success",
                "categories": categories,
                "count": len(categories),
            }
        finally:
            db.close()

    @mcp_tool(
        name="create_skill",
        title="Create Skill",
        description="Create a new reusable skill (parameterized prompt template) in your ecosystem",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_skill(
        self,
        name: str,
        prompt_template: str,
        description: Optional[str] = None,
        category: Optional[str] = None,
        input_schema: Optional[Dict[str, Any]] = None,
        output_format: Optional[str] = None,
        required_tools: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create a new skill that can be discovered and executed by agents.

        Skills encapsulate procedural knowledge as reusable prompt templates.
        Use this to formalize processes, document how to perform tasks, and
        make your methods available to yourself and other agents.

        Args:
            name: Display name for the skill (e.g., "Daily Health Report")
            prompt_template: The prompt template with {{variable}} placeholders
            description: What this skill does and when to use it
            category: Category for organization (e.g., "reporting", "analysis", "content")
            input_schema: JSON Schema defining input parameters (properties, required, types)
            output_format: Guidance for response format (e.g., "markdown", "json", "bullet_points")
            required_tools: MCP tools this skill needs to execute properly
            tags: Tags for searchability
            slug: URL-safe identifier (auto-generated from name if not provided)
            ecosystem_id: Ecosystem context

        Example input_schema:
            {
                "type": "object",
                "properties": {
                    "date": {"type": "string", "description": "Report date"},
                    "focus_areas": {"type": "array", "items": {"type": "string"}}
                },
                "required": ["date"]
            }

        Example prompt_template:
            "Generate a daily health report for {{date}}.
            {{#if focus_areas}}Focus on: {{focus_areas}}{{/if}}
            Include: status summary, key metrics, issues found, recommendations."
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not name:
            return {"status": "error", "error": "name is required"}

        if not prompt_template:
            return {"status": "error", "error": "prompt_template is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)

            skill = service.create_skill(
                name=name,
                prompt_template=prompt_template,
                slug=slug,
                description=description,
                category=category,
                input_schema=input_schema,
                output_format=output_format,
                required_tools=required_tools,
                tags=tags,
            )

            return {
                "status": "success",
                "message": f"Created skill '{skill.name}'",
                "skill": {
                    "id": skill.id,
                    "slug": skill.slug,
                    "name": skill.name,
                    "description": skill.description,
                    "category": skill.category,
                    "visibility": skill.visibility,
                },
            }
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.error(f"Failed to create skill: {e}")
            return {"status": "error", "error": f"Failed to create skill: {str(e)}"}
        finally:
            db.close()

    @mcp_tool(
        name="update_skill",
        title="Update Skill",
        description="Update an existing skill that you own",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _update_skill(
        self,
        skill_slug: str,
        name: Optional[str] = None,
        prompt_template: Optional[str] = None,
        description: Optional[str] = None,
        category: Optional[str] = None,
        input_schema: Optional[Dict[str, Any]] = None,
        output_format: Optional[str] = None,
        required_tools: Optional[List[str]] = None,
        tags: Optional[List[str]] = None,
        backend: Optional[str] = None,
        is_active: Optional[bool] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Update an existing skill that belongs to your ecosystem.

        Use this to refine prompts, add parameters, or improve skill quality
        based on execution experience.

        Args:
            skill_slug: The slug of the skill to update
            name: New display name
            prompt_template: Updated prompt template
            description: Updated description
            category: Updated category
            input_schema: Updated parameter schema
            output_format: Updated output format guidance
            required_tools: Updated tool requirements
            tags: Updated tags
            backend: Compute backend for the skill. Set "plugin:<slug>.<entry_point>"
                to make the skill run a sandboxed tenant plugin (deterministic,
                zero-LLM) instead of prompting a model. The referenced plugin must
                be approved+active to actually run. Pass "" to revert to the LLM
                prompt path.
            is_active: Set False to deactivate the skill (it stops resolving/listing)
                or True to reactivate it. Reversible — prefer this over delete_skill.
            ecosystem_id: Ecosystem context
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)

            # Resolve skill to get ID. active_only=False so a deactivated skill
            # can still be edited/re-wired (management acts on inactive skills too).
            skill = service.resolve_skill(skill_slug, active_only=False)
            if not skill:
                return {"status": "error", "error": f"Skill '{skill_slug}' not found"}

            # Check ownership
            if skill.ecosystem_id != ecosystem_id:
                return {
                    "status": "error",
                    "error": "Cannot update skills from other ecosystems. Use fork_skill to create your own copy.",
                }

            # Build updates dict
            updates = {}
            if name is not None:
                updates["name"] = name
            if prompt_template is not None:
                updates["prompt_template"] = prompt_template
            if description is not None:
                updates["description"] = description
            if category is not None:
                updates["category"] = category
            if input_schema is not None:
                updates["input_schema"] = input_schema
            if output_format is not None:
                updates["output_format"] = output_format
            if required_tools is not None:
                updates["required_tools"] = required_tools
            if tags is not None:
                updates["tags"] = tags
            if backend is not None:
                updates["backend"] = backend
            if is_active is not None:
                updates["is_active"] = is_active

            if not updates:
                return {"status": "error", "error": "No updates provided"}

            updated = service.update_skill(skill.id, **updates)

            if not updated:
                return {"status": "error", "error": "Failed to update skill"}

            return {
                "status": "success",
                "message": f"Updated skill '{updated.slug}'",
                "skill": {
                    "id": updated.id,
                    "slug": updated.slug,
                    "name": updated.name,
                    "description": updated.description,
                    "category": updated.category,
                },
            }
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.error(f"Failed to update skill: {e}")
            return {"status": "error", "error": f"Failed to update skill: {str(e)}"}
        finally:
            db.close()

    @mcp_tool(
        name="fork_skill",
        title="Fork Skill",
        description="Fork (copy) a skill from another ecosystem to customize for your own use",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _fork_skill(
        self,
        skill_slug: str,
        new_name: Optional[str] = None,
        new_slug: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Fork a skill to create your own copy that you can customize.

        This is useful when you find a skill from another ecosystem (or a system skill)
        that almost meets your needs but requires modifications.

        Args:
            skill_slug: The slug of the skill to fork
            new_name: Custom name for your forked skill (default: "Original Name (Fork)")
            new_slug: Custom slug for your forked skill (default: "original-slug-fork")
            ecosystem_id: Ecosystem context

        The forked skill:
        - Belongs to your ecosystem
        - Can be fully customized
        - Starts with visibility="ecosystem" (only your ecosystem can see it)
        - Tracks its source for attribution
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)

            # Resolve source skill
            source = service.resolve_skill(skill_slug)
            if not source:
                return {"status": "error", "error": f"Skill '{skill_slug}' not found"}

            # Fork the skill
            forked = service.fork_skill(
                skill_id=source.id,
                new_slug=new_slug,
                new_name=new_name,
            )

            if not forked:
                return {"status": "error", "error": "Failed to fork skill"}

            return {
                "status": "success",
                "message": f"Forked '{source.name}' as '{forked.name}'",
                "skill": {
                    "id": forked.id,
                    "slug": forked.slug,
                    "name": forked.name,
                    "description": forked.description,
                    "category": forked.category,
                    "source_skill_id": forked.source_skill_id,
                },
                "source": {
                    "slug": source.slug,
                    "name": source.name,
                    "ecosystem_id": source.ecosystem_id,
                },
            }
        except Exception as e:
            logger.error(f"Failed to fork skill: {e}")
            return {"status": "error", "error": f"Failed to fork skill: {str(e)}"}
        finally:
            db.close()

    @mcp_tool(
        name="delete_skill",
        title="Delete Skill",
        description="Delete a skill that you own",
        destructive=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _delete_skill(
        self,
        skill_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Delete a skill that belongs to your ecosystem.

        This permanently removes the skill. Execution history is preserved.

        Args:
            skill_slug: The slug of the skill to delete
            ecosystem_id: Ecosystem context
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)

            # Resolve skill (active_only=False so a deactivated skill can be deleted)
            skill = service.resolve_skill(skill_slug, active_only=False)
            if not skill:
                return {"status": "error", "error": f"Skill '{skill_slug}' not found"}

            # Check ownership
            if skill.ecosystem_id != ecosystem_id:
                return {
                    "status": "error",
                    "error": "Cannot delete skills from other ecosystems",
                }

            skill_name = skill.name
            deleted = service.delete_skill(skill.id)

            if not deleted:
                return {"status": "error", "error": "Failed to delete skill"}

            return {
                "status": "success",
                "message": f"Deleted skill '{skill_name}'",
            }
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.error(f"Failed to delete skill: {e}")
            return {"status": "error", "error": f"Failed to delete skill: {str(e)}"}
        finally:
            db.close()

    async def _set_skill_active(
        self,
        skill_slug: str,
        active: bool,
        ecosystem_id: Optional[int],
    ) -> Dict[str, Any]:
        """Shared body for deactivate_skill / reactivate_skill (mediated write).

        Routes through SkillService.update_skill(is_active=...) with the same
        ecosystem-ownership check as the other skill-mutation tools. Reversible.
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)
            # active_only=False so reactivate_skill can find a deactivated skill.
            skill = service.resolve_skill(skill_slug, active_only=False)
            if not skill:
                return {"status": "error", "error": f"Skill '{skill_slug}' not found"}
            if skill.ecosystem_id != ecosystem_id:
                return {
                    "status": "error",
                    "error": "Cannot modify skills from other ecosystems",
                }
            updated = service.update_skill(skill.id, is_active=active)
            if not updated:
                return {"status": "error", "error": "Failed to update skill"}
            return {
                "status": "success",
                "message": f"{'Reactivated' if active else 'Deactivated'} skill '{updated.slug}'",
                "skill": {
                    "slug": updated.slug,
                    "name": updated.name,
                    "is_active": updated.is_active,
                },
            }
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            logger.error(f"Failed to set skill active={active}: {e}")
            return {"status": "error", "error": f"Failed to update skill: {str(e)}"}
        finally:
            db.close()

    @mcp_tool(
        name="deactivate_skill",
        title="Deactivate Skill",
        description="Deactivate a skill you own so it stops resolving and listing (reversible)",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _deactivate_skill(
        self,
        skill_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Deactivate an owned skill (sets is_active=False).

        The skill stops resolving and listing but is NOT destroyed — prefer this
        over delete_skill. Reverse it with reactivate_skill.

        Args:
            skill_slug: The slug of the skill to deactivate
            ecosystem_id: Ecosystem context
        """
        return await self._set_skill_active(skill_slug, False, ecosystem_id)

    @mcp_tool(
        name="reactivate_skill",
        title="Reactivate Skill",
        description="Reactivate a skill you previously deactivated",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _reactivate_skill(
        self,
        skill_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Reactivate an owned skill (sets is_active=True).

        Args:
            skill_slug: The slug of the skill to reactivate
            ecosystem_id: Ecosystem context
        """
        return await self._set_skill_active(skill_slug, True, ecosystem_id)

    # =========================================================================
    # Plugin authoring tools
    # =========================================================================
    # Mediated write: agent -> MCP tool -> ingest_uploaded_plugin -> AST risk
    # audit -> PluginService. The agent never touches the DB; this server holds
    # the RLS-scoped session. Unsigned tenant code is NEVER auto-approved — it
    # lands 'pending' (or 'rejected' if too risky) for a human/superuser gate.

    @mcp_tool(
        name="create_plugin",
        title="Create Plugin",
        # Description avoids the words "sandbox"/"execute code" on purpose: the
        # capability inferrer keyword-tags tools, and those words would add an
        # incidental `integration.code` tag — letting any code-capable agent
        # author plugins. Keep this tool tagged ONLY plugins.create.
        description="Author a tenant plugin (runnable logic) in your ecosystem. It is risk-audited and lands 'pending' for human approval — never auto-approved.",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _create_plugin(
        self,
        manifest: Dict[str, Any],
        files: Dict[str, str],
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Create/upload a tenant plugin package.

        The plugin's source is statically risk-scanned (AST). Unsigned tenant
        code is NEVER auto-approved: it lands approval_state='pending' (or
        'rejected' if the risk score is too high) and a human/superuser must
        approve it before PluginRuntime will execute it. Use list_plugins to see
        approval state.

        Args:
            manifest: Plugin package manifest (JSON object). Requires
                format_version, package_id, display_name, description, version,
                plugin_slug, runtime, entry_points (each: name, hook,
                deterministic, input_schema, output_schema), and source_files
                (paths that must be present in `files`).
            files: Mapping of source file path -> source code, e.g.
                {"plugin.py": "def biif(components): ..."}.
            ecosystem_id: Ecosystem context.
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        manifest = _coerce_skill_parameters("create_plugin", manifest)
        if isinstance(manifest, dict) and manifest.get("status") == "error":
            return manifest
        if not isinstance(manifest, dict) or not manifest:
            return {"status": "error", "error": "manifest (a JSON object) is required"}
        files = _coerce_skill_parameters("create_plugin", files)
        if isinstance(files, dict) and files.get("status") == "error":
            return files
        if not isinstance(files, dict) or not files:
            return {"status": "error", "error": "files (path -> source) is required"}

        from modules.api.plugins import ingest_uploaded_plugin

        db = self._get_db_session()
        try:
            result = ingest_uploaded_plugin(db, ecosystem_id, manifest, files, user_id=None)
            return {"status": "success", **result}
        except ValueError as e:
            return {"status": "error", "error": str(e)}
        except Exception as e:
            detail = getattr(e, "detail", None) or str(e)
            logger.error(f"Failed to create plugin: {e}")
            return {"status": "error", "error": f"Failed to create plugin: {detail}"}
        finally:
            db.close()

    @mcp_tool(
        name="list_plugins",
        title="List Plugins",
        description="List the tenant plugins in your ecosystem (plus cascaded platform plugins), with approval state and risk score",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_plugins(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List plugins visible to your ecosystem (own + cascaded platform plugins).

        Args:
            ecosystem_id: Ecosystem context.
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from sqlalchemy import or_

        from modules.models import TenantPlugin

        db = self._get_db_session()
        try:
            rows = (
                db.query(TenantPlugin)
                .filter(
                    or_(
                        TenantPlugin.ecosystem_id == ecosystem_id,
                        TenantPlugin.ecosystem_id.is_(None),
                    )
                )
                .all()
            )
            plugins = [
                {
                    "id": p.id,
                    "slug": p.slug,
                    "ecosystem_id": p.ecosystem_id,
                    "approval_state": p.approval_state,
                    "risk_score": p.risk_score,
                    "is_active": p.is_active,
                    "entry_points": [ep.get("name") for ep in (p.entry_points or [])],
                }
                for p in rows
            ]
            return {"status": "success", "count": len(plugins), "plugins": plugins}
        finally:
            db.close()

    # =========================================================================
    # External Registry Tools
    # =========================================================================
    # These tools enable discovery and import of skills from external registries
    # like ClawHub and MCP Registry.

    @mcp_tool(
        name="list_skill_registries",
        title="List Skill Registries",
        description="List available external skill registries (ClawHub, MCP Registry, etc.)",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_skill_registries(
        self,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List available skill registries.

        Returns all registries accessible to the ecosystem including
        system registries and ecosystem-specific registries.

        Args:
            ecosystem_id: Ecosystem ID to list registries for
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        try:
            from modules.services.external_skill_service import ExternalSkillService

            db = self._get_db_session()
            try:
                service = ExternalSkillService(db, ecosystem_id)
                registries = service.list_registries()
                return {
                    "status": "success",
                    "registries": registries,
                    "count": len(registries),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing skill registries: {e}")
            return {
                "status": "error",
                "error": str(e),
                "registries": [],
            }

    @mcp_tool(
        name="search_external_skills",
        title="Search External Skills",
        description="Search for skills in an external registry like ClawHub or MCP Registry",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _search_external_skills(
        self,
        registry: str,
        query: str,
        category: Optional[str] = None,
        limit: int = 20,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for skills in an external registry.

        Searches the specified registry for skills matching the query.
        Results include skill metadata without full content.

        Args:
            registry: Registry slug (e.g., "clawhub", "mcp-registry")
            query: Search query string
            category: Optional category filter
            limit: Maximum results to return (default 20, max 100)
            ecosystem_id: Ecosystem ID for access control
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not registry:
            return {"status": "error", "error": "registry is required"}

        if not query:
            return {"status": "error", "error": "query is required"}

        try:
            from modules.services.external_skill_service import ExternalSkillService

            db = self._get_db_session()
            try:
                service = ExternalSkillService(db, ecosystem_id)
                result = await service.search_registry(
                    registry_slug=registry,
                    query=query,
                    category=category,
                    limit=min(limit, 100),
                )

                return {
                    "status": "success",
                    "query": result.query,
                    "registry": result.registry_slug,
                    "total_count": result.total_count,
                    "skills": [
                        {
                            "slug": s.slug,
                            "name": s.name,
                            "description": s.description,
                            "category": s.category,
                            "author": s.author,
                            "version": s.version,
                            "tags": s.tags,
                            "verified": s.verified,
                        }
                        for s in result.skills
                    ],
                    "has_more": result.has_more,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error searching external skills: {e}")
            return {
                "status": "error",
                "error": str(e),
                "skills": [],
            }

    @mcp_tool(
        name="preview_external_skill",
        title="Preview External Skill",
        description="Preview a skill from an external registry without importing it",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _preview_external_skill(
        self,
        registry: str,
        skill_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Preview a skill from an external registry without importing.

        Fetches full skill content including prompt template, dependencies,
        and metadata for review before import.

        Args:
            registry: Registry slug (e.g., "clawhub")
            skill_slug: Skill identifier in the registry
            ecosystem_id: Ecosystem ID for access control
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not registry:
            return {"status": "error", "error": "registry is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        try:
            from modules.services.external_skill_service import ExternalSkillService

            db = self._get_db_session()
            try:
                service = ExternalSkillService(db, ecosystem_id)
                preview = await service.preview_skill(
                    registry_slug=registry,
                    skill_slug=skill_slug,
                )

                if not preview:
                    return {
                        "status": "error",
                        "error": f"Skill '{skill_slug}' not found in registry '{registry}'",
                    }

                return {
                    "status": "success",
                    "skill": preview,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error previewing external skill: {e}")
            return {
                "status": "error",
                "error": str(e),
            }

    @mcp_tool(
        name="import_external_skill",
        title="Import External Skill",
        description="Import a skill from an external registry to your ecosystem",
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
    )
    async def _import_external_skill(
        self,
        registry: str,
        skill_slug: str,
        visibility: str = "ecosystem",
        sync_policy: str = "manual",
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Import a skill from an external registry.

        Creates a local copy of the skill with external source tracking.
        The skill can be synced with its source based on the sync_policy.

        Args:
            registry: Registry slug (e.g., "clawhub")
            skill_slug: Skill identifier in the registry
            visibility: Skill visibility (ecosystem, system, public)
            sync_policy: How to sync updates (manual, daily, on_access)
            ecosystem_id: Ecosystem to import skill into
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not registry:
            return {"status": "error", "error": "registry is required"}

        if not skill_slug:
            return {"status": "error", "error": "skill_slug is required"}

        try:
            from modules.services.external_skill_service import ExternalSkillService

            db = self._get_db_session()
            try:
                service = ExternalSkillService(db, ecosystem_id)
                result = await service.import_skill(
                    registry_slug=registry,
                    skill_slug=skill_slug,
                    visibility=visibility,
                    sync_policy=sync_policy,
                )

                return {
                    "status": "success" if result.success else "error",
                    "skill_id": result.skill_id,
                    "skill_slug": result.skill_slug,
                    "source_version": result.source_version,
                    "warnings": result.warnings,
                    "error": result.error,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error importing external skill: {e}")
            return {
                "status": "error",
                "error": str(e),
            }

    @mcp_tool(
        name="sync_imported_skill",
        title="Sync Imported Skill",
        description="Sync an imported skill with its external source registry",
        estimated_duration=DurationEstimate.MODERATE,
        progress=True,
    )
    async def _sync_imported_skill(
        self,
        skill_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Sync an imported skill with its external source.

        Fetches the latest version from the source registry and updates
        the local skill if changes are detected.

        Args:
            skill_id: Local skill ID to sync
            ecosystem_id: Ecosystem ID for access control
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_id:
            return {"status": "error", "error": "skill_id is required"}

        try:
            from modules.services.external_skill_service import ExternalSkillService

            db = self._get_db_session()
            try:
                service = ExternalSkillService(db, ecosystem_id)
                result = await service.sync_skill(skill_id)

                return {
                    "status": "success" if result.success else "error",
                    "skill_id": result.skill_id,
                    "was_updated": result.was_updated,
                    "previous_version": result.previous_version,
                    "new_version": result.new_version,
                    "changed_fields": result.changed_fields,
                    "warnings": result.warnings,
                    "error": result.error,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error syncing imported skill: {e}")
            return {
                "status": "error",
                "error": str(e),
            }

    @mcp_tool(
        name="list_imported_skills",
        title="List Imported Skills",
        description="List skills that have been imported from external registries",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_imported_skills(
        self,
        registry: Optional[str] = None,
        sync_policy: Optional[str] = None,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        List skills imported from external registries.

        Returns all imported skills with their source tracking information.

        Args:
            registry: Optional filter by source registry
            sync_policy: Optional filter by sync policy (manual, daily, on_access)
            ecosystem_id: Ecosystem ID
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        try:
            from modules.services.external_skill_service import ExternalSkillService

            db = self._get_db_session()
            try:
                service = ExternalSkillService(db, ecosystem_id)
                skills = service.get_imported_skills(
                    registry_slug=registry,
                    sync_policy=sync_policy,
                )

                return {
                    "status": "success",
                    "skills": skills,
                    "count": len(skills),
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error listing imported skills: {e}")
            return {
                "status": "error",
                "error": str(e),
                "skills": [],
            }

    @mcp_tool(
        name="check_skill_diff",
        title="Check Skill Diff",
        description="Compare an imported skill with its source to check for updates",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _check_skill_diff(
        self,
        skill_id: int,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Compare an imported skill with its external source.

        Returns detailed differences between the local skill and
        the current version in the external registry.

        Args:
            skill_id: Local skill ID to compare
            ecosystem_id: Ecosystem ID for access control
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not skill_id:
            return {"status": "error", "error": "skill_id is required"}

        try:
            from modules.services.external_skill_service import ExternalSkillService

            db = self._get_db_session()
            try:
                service = ExternalSkillService(db, ecosystem_id)
                result = await service.get_skill_diff(skill_id)

                return {
                    "status": "success" if not result.error else "error",
                    "skill_id": result.skill_id,
                    "registry": result.registry_slug,
                    "source_slug": result.source_slug,
                    "has_differences": result.has_differences,
                    "local_version": result.local_version,
                    "remote_version": result.remote_version,
                    "changed_fields": result.changed_fields,
                    "error": result.error,
                }
            finally:
                db.close()

        except Exception as e:
            logger.error(f"Error checking skill diff: {e}")
            return {
                "status": "error",
                "error": str(e),
            }

    # =========================================================================
    # Smart Discovery & Analytics Tools
    # =========================================================================

    @mcp_tool(
        name="suggest_skills_for_task",
        title="Suggest Skills for Task",
        description="Analyze a task description and recommend relevant skills that could help accomplish it",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _suggest_skills_for_task(
        self,
        task_description: str,
        max_suggestions: int = 5,
        include_external: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Analyze a task and suggest relevant skills.

        This tool helps agents discover skills they might not know about by
        analyzing the task at hand and matching it to available skills based on:
        - Keyword matching in skill names/descriptions
        - Category inference from task type
        - Required capabilities alignment
        - Historical success rates for similar tasks

        Args:
            task_description: Description of the task to accomplish
            max_suggestions: Maximum number of skills to suggest (default 5)
            include_external: Also search external registries for matches
            ecosystem_id: Ecosystem context

        Returns:
            Ranked list of skill suggestions with relevance scores and explanations
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not task_description:
            return {"status": "error", "error": "task_description is required"}

        from modules.services.skill_service import SkillService

        db = self._get_db_session()
        try:
            service = SkillService(db, ecosystem_id)

            # Get all accessible skills
            all_skills = service.get_accessible_skills(limit=200)

            # Task analysis - extract key indicators
            task_lower = task_description.lower()

            # Category inference based on task keywords
            category_keywords = {
                "coding": ["code", "programming", "debug", "fix", "implement", "refactor", "review", "commit", "git"],
                "research": ["research", "investigate", "find out", "learn about", "explore", "study", "analyze"],
                "content": ["write", "draft", "compose", "edit", "create content", "document", "blog", "article"],
                "analysis": ["analyze", "compare", "evaluate", "assess", "examine", "insights", "patterns"],
                "communication": ["email", "message", "respond", "reply", "communicate", "notify"],
                "admin": ["configure", "setup", "manage", "admin", "monitor", "diagnose", "troubleshoot"],
                "security": ["security", "audit", "risk", "vulnerability", "compliance", "access"],
                "collaboration": ["delegate", "assign", "collaborate", "team", "specialist", "help from"],
                "knowledge": ["remember", "recall", "search", "find", "knowledge", "memory", "context"],
                "social": ["post", "share", "engage", "social", "community", "room"],
                "automation": ["automate", "workflow", "schedule", "trigger", "batch"],
                "troubleshooting": ["error", "bug", "issue", "problem", "fix", "debug", "not working"],
            }

            # Score each skill
            suggestions = []
            for skill in all_skills:
                score = 0.0
                reasons = []

                # Name/slug matching
                skill_name_lower = (skill.name or "").lower()
                skill_slug_lower = (skill.slug or "").lower()
                skill_desc_lower = (skill.description or "").lower()

                # Direct keyword matches in task vs skill name/description
                task_words = set(task_lower.split())
                name_words = set(skill_name_lower.split())
                desc_words = set(skill_desc_lower.split())

                name_overlap = len(task_words & name_words)
                desc_overlap = len(task_words & desc_words)

                if name_overlap > 0:
                    score += name_overlap * 0.3
                    reasons.append(f"Name matches: {name_overlap} keywords")

                if desc_overlap > 1:
                    score += min(desc_overlap * 0.1, 0.3)
                    reasons.append(f"Description matches: {desc_overlap} keywords")

                # Category inference
                skill_category = (skill.category or "").lower()
                for category, keywords in category_keywords.items():
                    if any(kw in task_lower for kw in keywords):
                        if skill_category == category:
                            score += 0.4
                            reasons.append(f"Category match: {category}")
                            break

                # Tag matching
                skill_tags = [t.lower() for t in (skill.tags or [])]
                for tag in skill_tags:
                    if tag in task_lower or any(word in tag for word in task_words if len(word) > 3):
                        score += 0.15
                        reasons.append(f"Tag match: {tag}")

                # Boost highly-used skills slightly
                if skill.execution_count > 10:
                    score += 0.1
                    reasons.append(f"Well-tested ({skill.execution_count} executions)")

                # Boost system skills slightly (proven patterns)
                if skill.is_system:
                    score += 0.05

                if score > 0.1:
                    suggestions.append({
                        "slug": skill.slug,
                        "name": skill.name,
                        "description": skill.description,
                        "category": skill.category,
                        "relevance_score": round(min(score, 1.0), 2),
                        "reasons": reasons[:3],  # Top 3 reasons
                        "required_tools": skill.required_tools or [],
                        "is_system": skill.is_system,
                    })

            # Sort by relevance score
            suggestions.sort(key=lambda x: x["relevance_score"], reverse=True)
            suggestions = suggestions[:max_suggestions]

            # Infer suggested categories for the task
            inferred_categories = []
            for category, keywords in category_keywords.items():
                if any(kw in task_lower for kw in keywords):
                    inferred_categories.append(category)

            result = {
                "status": "success",
                "task_analyzed": task_description[:200],
                "inferred_categories": inferred_categories[:3],
                "suggestions": suggestions,
                "suggestion_count": len(suggestions),
            }

            # If no good matches, provide guidance
            if not suggestions:
                result["guidance"] = (
                    "No existing skills closely match this task. Consider: "
                    "1) Use list_available_skills() to browse by category, "
                    "2) Search external registries with search_external_skills(), "
                    "3) Create a new skill with create_skill() if you develop an effective approach."
                )

            return result

        except Exception as e:
            logger.error(f"Error suggesting skills: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="semantic_skill_search",
        title="Semantic Skill Search",
        description="Search for skills using natural language - finds skills semantically related to your problem description",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _semantic_skill_search(
        self,
        query: str,
        limit: int = 10,
        min_similarity: float = 0.5,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Search for skills using semantic similarity.

        Unlike keyword search, this understands the meaning of your query
        and finds skills that are conceptually related, even if they use
        different terminology.

        Args:
            query: Natural language description of what you're trying to do
            limit: Maximum results to return
            min_similarity: Minimum similarity threshold (0.0-1.0)
            ecosystem_id: Ecosystem context

        Example queries:
        - "I need to understand why this code isn't working"
        - "Help me write professional correspondence"
        - "Find someone who can help with data analysis"
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        if not query:
            return {"status": "error", "error": "query is required"}

        db = self._get_db_session()
        try:
            # Try to use vector search if available
            try:
                from modules.services.skill_service import SkillService
                from modules.providers.factory import get_embedding_client
                from modules.models import Skill
                import numpy as np

                service = SkillService(db, ecosystem_id)

                # Get embedding for the query
                embedding_client = get_embedding_client(db, ecosystem_id)
                if embedding_client:
                    query_embedding = await embedding_client.embed_text(query)

                    # Get all skills and compute similarity
                    all_skills = service.get_accessible_skills(limit=200)

                    results = []
                    for skill in all_skills:
                        # Create skill text for embedding
                        skill_text = f"{skill.name}. {skill.description or ''}. Category: {skill.category or 'general'}. Tags: {', '.join(skill.tags or [])}"

                        # Get skill embedding
                        skill_embedding = await embedding_client.embed_text(skill_text)

                        # Compute cosine similarity
                        similarity = np.dot(query_embedding, skill_embedding) / (
                            np.linalg.norm(query_embedding) * np.linalg.norm(skill_embedding)
                        )

                        if similarity >= min_similarity:
                            results.append({
                                "slug": skill.slug,
                                "name": skill.name,
                                "description": skill.description,
                                "category": skill.category,
                                "similarity": round(float(similarity), 3),
                                "tags": skill.tags or [],
                            })

                    # Sort by similarity
                    results.sort(key=lambda x: x["similarity"], reverse=True)
                    results = results[:limit]

                    return {
                        "status": "success",
                        "query": query,
                        "search_type": "semantic",
                        "results": results,
                        "count": len(results),
                    }

            except ImportError:
                pass  # Fall back to enhanced keyword search
            except Exception as e:
                logger.debug(f"Semantic search unavailable, falling back to keyword: {e}")

            # Fallback: Enhanced keyword search with fuzzy matching
            from modules.services.skill_service import SkillService

            service = SkillService(db, ecosystem_id)

            # Expand query with synonyms (simple approach)
            query_lower = query.lower()
            expansions = {
                "write": ["compose", "draft", "create", "author"],
                "fix": ["debug", "repair", "resolve", "troubleshoot"],
                "find": ["search", "discover", "locate", "lookup"],
                "help": ["assist", "support", "guide"],
                "analyze": ["examine", "evaluate", "assess", "review"],
                "explain": ["describe", "clarify", "interpret"],
                "code": ["programming", "software", "implementation"],
                "email": ["message", "correspondence", "communication"],
            }

            search_terms = set(query_lower.split())
            for term in list(search_terms):
                if term in expansions:
                    search_terms.update(expansions[term])

            # Score skills
            all_skills = service.get_accessible_skills(limit=200)
            results = []

            for skill in all_skills:
                skill_text = f"{skill.name} {skill.description or ''} {skill.category or ''} {' '.join(skill.tags or [])}".lower()

                # Count matching terms
                matches = sum(1 for term in search_terms if term in skill_text)
                if matches > 0:
                    # Normalize score
                    score = min(matches / max(len(search_terms), 1), 1.0)
                    if score >= min_similarity * 0.5:  # Lower threshold for keyword fallback
                        results.append({
                            "slug": skill.slug,
                            "name": skill.name,
                            "description": skill.description,
                            "category": skill.category,
                            "similarity": round(score, 3),
                            "tags": skill.tags or [],
                        })

            results.sort(key=lambda x: x["similarity"], reverse=True)
            results = results[:limit]

            return {
                "status": "success",
                "query": query,
                "search_type": "keyword_expanded",
                "results": results,
                "count": len(results),
                "note": "Using keyword matching. Semantic search available when embedding provider is configured.",
            }

        except Exception as e:
            logger.error(f"Error in semantic skill search: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    @mcp_tool(
        name="get_skill_analytics",
        title="Get Skill Analytics",
        description="Get usage analytics for skills - most used, success rates, costs, and trends",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.MODERATE,
    )
    async def _get_skill_analytics(
        self,
        time_range: str = "30d",
        category: Optional[str] = None,
        top_n: int = 10,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        """
        Get skill usage analytics and insights.

        Provides data-driven insights about skill usage patterns to help
        identify which skills are most valuable, which need improvement,
        and usage trends.

        Args:
            time_range: Time range for analytics (7d, 30d, 90d, all)
            category: Optional category filter
            top_n: Number of top skills to return in rankings
            ecosystem_id: Ecosystem context

        Returns:
            Analytics including:
            - Most used skills
            - Success/failure rates
            - Cost analysis
            - Category distribution
            - Recommendations
        """
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from datetime import datetime, timedelta
        from sqlalchemy import func, and_
        from modules.models import Skill, SkillExecution

        db = self._get_db_session()
        try:
            # Parse time range
            time_map = {
                "7d": timedelta(days=7),
                "30d": timedelta(days=30),
                "90d": timedelta(days=90),
                "all": timedelta(days=365 * 10),
            }
            delta = time_map.get(time_range, timedelta(days=30))
            since = datetime.utcnow() - delta

            # Base query for executions in time range
            exec_query = db.query(SkillExecution).filter(
                SkillExecution.ecosystem_id == ecosystem_id,
                SkillExecution.created_at >= since,
            )

            if category:
                # Join with skills to filter by category
                exec_query = exec_query.join(Skill).filter(Skill.category == category)

            executions = exec_query.all()

            # Aggregate stats
            total_executions = len(executions)
            successful = sum(1 for e in executions if e.status == "completed")
            failed = sum(1 for e in executions if e.status == "failed")
            total_cost = sum(e.total_cost_usd or 0 for e in executions)
            total_tokens = sum((e.input_tokens or 0) + (e.output_tokens or 0) for e in executions)

            # Success rate
            success_rate = (successful / total_executions * 100) if total_executions > 0 else 0

            # Most used skills
            skill_usage = {}
            skill_success = {}
            skill_cost = {}
            for e in executions:
                skill_id = e.skill_id
                skill_usage[skill_id] = skill_usage.get(skill_id, 0) + 1
                if e.status == "completed":
                    skill_success[skill_id] = skill_success.get(skill_id, 0) + 1
                skill_cost[skill_id] = skill_cost.get(skill_id, 0) + (e.total_cost_usd or 0)

            # Get skill details for top used
            top_skill_ids = sorted(skill_usage.keys(), key=lambda x: skill_usage[x], reverse=True)[:top_n]
            top_skills = []
            for skill_id in top_skill_ids:
                skill = db.query(Skill).filter(Skill.id == skill_id).first()
                if skill:
                    usage = skill_usage[skill_id]
                    successes = skill_success.get(skill_id, 0)
                    top_skills.append({
                        "slug": skill.slug,
                        "name": skill.name,
                        "category": skill.category,
                        "executions": usage,
                        "success_rate": round(successes / usage * 100, 1) if usage > 0 else 0,
                        "total_cost": round(skill_cost.get(skill_id, 0), 4),
                    })

            # Category distribution
            category_stats = {}
            for e in executions:
                skill = db.query(Skill).filter(Skill.id == e.skill_id).first()
                if skill and skill.category:
                    cat = skill.category
                    if cat not in category_stats:
                        category_stats[cat] = {"executions": 0, "cost": 0}
                    category_stats[cat]["executions"] += 1
                    category_stats[cat]["cost"] += e.total_cost_usd or 0

            # Skills needing attention (low success rate with significant usage)
            needs_attention = []
            for skill_id, usage in skill_usage.items():
                if usage >= 5:  # Minimum sample size
                    successes = skill_success.get(skill_id, 0)
                    rate = successes / usage
                    if rate < 0.7:  # Less than 70% success
                        skill = db.query(Skill).filter(Skill.id == skill_id).first()
                        if skill:
                            needs_attention.append({
                                "slug": skill.slug,
                                "name": skill.name,
                                "executions": usage,
                                "success_rate": round(rate * 100, 1),
                                "recommendation": "Review skill template and error patterns",
                            })

            # Underutilized skills (exist but rarely used)
            from modules.services.skill_service import SkillService
            service = SkillService(db, ecosystem_id)
            all_skills = service.get_accessible_skills(limit=100)
            underutilized = []
            for skill in all_skills:
                if skill.id not in skill_usage and skill.execution_count < 3:
                    underutilized.append({
                        "slug": skill.slug,
                        "name": skill.name,
                        "category": skill.category,
                        "total_executions": skill.execution_count,
                    })
            underutilized = underutilized[:5]  # Top 5

            return {
                "status": "success",
                "time_range": time_range,
                "summary": {
                    "total_executions": total_executions,
                    "success_rate": round(success_rate, 1),
                    "total_cost_usd": round(total_cost, 4),
                    "total_tokens": total_tokens,
                    "unique_skills_used": len(skill_usage),
                },
                "top_skills": top_skills,
                "category_distribution": category_stats,
                "needs_attention": needs_attention[:5],
                "underutilized": underutilized,
                "recommendations": self._generate_skill_recommendations(
                    top_skills, needs_attention, underutilized, category_stats
                ),
            }

        except Exception as e:
            logger.error(f"Error getting skill analytics: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    def _generate_skill_recommendations(
        self,
        top_skills: List[Dict],
        needs_attention: List[Dict],
        underutilized: List[Dict],
        category_stats: Dict,
    ) -> List[str]:
        """Generate actionable recommendations based on analytics."""
        recommendations = []

        # High-failure skills
        if needs_attention:
            slugs = [s["slug"] for s in needs_attention[:2]]
            recommendations.append(
                f"Review skills with low success rates: {', '.join(slugs)}. "
                "Check execution history for common failure patterns."
            )

        # Underutilized skills
        if underutilized:
            recommendations.append(
                f"Consider promoting underutilized skills like '{underutilized[0]['slug']}' - "
                "they may solve problems agents are handling manually."
            )

        # Category gaps
        common_categories = {"coding", "content", "analysis", "research", "communication"}
        used_categories = set(category_stats.keys())
        missing = common_categories - used_categories
        if missing:
            recommendations.append(
                f"No skill usage in categories: {', '.join(missing)}. "
                "Consider if agents are aware of these skills."
            )

        # High-cost skills
        if top_skills:
            high_cost = [s for s in top_skills if s.get("total_cost", 0) > 1.0]
            if high_cost:
                recommendations.append(
                    f"Skill '{high_cost[0]['slug']}' has high cost. "
                    "Consider optimizing its prompt template for efficiency."
                )

        if not recommendations:
            recommendations.append("Skill usage looks healthy. Continue monitoring for trends.")

        return recommendations

    # ==================================================================
    # Skills v2: resources & bundles
    # ==================================================================
    # These tools surface the new SkillResource + SkillBundle primitives.
    # Multi-step skills (skill.workflow_id IS NOT NULL) execute via the
    # WorkflowExecutor — no extra MCP tool needed for that path; the
    # existing `execute_skill` tool routes both single-prompt and
    # workflow-backed skills uniformly through SkillExecutionService.
    # ==================================================================

    @mcp_tool(
        name="list_skill_resources",
        title="List Skill Resources",
        description=(
            "List the reference materials (notes, examples, templates, schemas, "
            "scripts, attached files) bundled with a skill. Lightweight by default — "
            "use get_skill_resource to fetch full content."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_skill_resources(
        self,
        skill_slug: Optional[str] = None,
        skill_id: Optional[int] = None,
        include_inline_content: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not (skill_slug or skill_id):
            return {"status": "error", "error": "skill_slug or skill_id is required"}

        from modules.services.skill_resource_service import (
            SkillResourceService,
            SkillResourceError,
        )

        db = self._get_db_session()
        try:
            svc = SkillResourceService(db=db, ecosystem_id=ecosystem_id)
            try:
                resources = svc.list_resources(
                    skill_id=skill_id,
                    skill_slug=skill_slug,
                    include_inline_content=include_inline_content,
                )
            except SkillResourceError as e:
                return {"status": "error", "error": str(e)}
            return {
                "status": "success",
                "skill_slug": skill_slug,
                "skill_id": skill_id,
                "resources": resources,
                "count": len(resources),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_skill_resource",
        title="Get Skill Resource",
        description=(
            "Fetch one bundled resource (full content). For file-backed resources, "
            "set return_blob_content=true to receive base64-encoded bytes; "
            "otherwise only the FileRecord metadata is returned."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_skill_resource(
        self,
        resource_slug: str,
        skill_slug: Optional[str] = None,
        skill_id: Optional[int] = None,
        return_blob_content: bool = False,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not (skill_slug or skill_id):
            return {"status": "error", "error": "skill_slug or skill_id is required"}
        if not resource_slug:
            return {"status": "error", "error": "resource_slug is required"}

        from modules.services.skill_resource_service import (
            SkillResourceService,
            SkillResourceError,
        )

        db = self._get_db_session()
        try:
            svc = SkillResourceService(db=db, ecosystem_id=ecosystem_id)
            try:
                resource = await svc.get_resource(
                    resource_slug=resource_slug,
                    skill_id=skill_id,
                    skill_slug=skill_slug,
                    return_blob_content=return_blob_content,
                )
            except SkillResourceError as e:
                return {"status": "error", "error": str(e)}
            return {"status": "success", "resource": resource}
        finally:
            db.close()

    @mcp_tool(
        name="list_skill_bundles",
        title="List Skill Bundles",
        description=(
            "List composable skill bundles accessible to this ecosystem (own bundles "
            "first, then system bundles, then public). Bundles group related skills "
            "for end-to-end workflows like 'research-report' or 'incident-postmortem'."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _list_skill_bundles(
        self,
        category: Optional[str] = None,
        search: Optional[str] = None,
        limit: int = 20,
        offset: int = 0,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}

        from modules.services.skill_bundle_service import SkillBundleService

        db = self._get_db_session()
        try:
            svc = SkillBundleService(db=db, ecosystem_id=ecosystem_id)
            bundles = svc.list_accessible_bundles(
                category=category,
                search=search,
                limit=limit,
                offset=offset,
            )
            return {
                "status": "success",
                "bundles": [b.to_dict() for b in bundles],
                "count": len(bundles),
            }
        finally:
            db.close()

    @mcp_tool(
        name="get_skill_bundle",
        title="Get Skill Bundle",
        description=(
            "Fetch a skill bundle by slug with its ordered members and per-member "
            "role hints (e.g., 'planner', 'researcher', 'drafter'). Use the returned "
            "skill slugs with get_skill_details / execute_skill."
        ),
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_skill_bundle(
        self,
        bundle_slug: str,
        ecosystem_id: Optional[int] = None,
    ) -> Dict[str, Any]:
        if not ecosystem_id:
            return {"status": "error", "error": "ecosystem_id is required"}
        if not bundle_slug:
            return {"status": "error", "error": "bundle_slug is required"}

        from modules.services.skill_bundle_service import SkillBundleService

        db = self._get_db_session()
        try:
            svc = SkillBundleService(db=db, ecosystem_id=ecosystem_id)
            bundle = svc.resolve_bundle(bundle_slug)
            if bundle is None:
                return {
                    "status": "not_found",
                    "error": f"bundle {bundle_slug!r} not accessible",
                }
            return {"status": "success", "bundle": svc.get_bundle_summary(bundle)}
        finally:
            db.close()
