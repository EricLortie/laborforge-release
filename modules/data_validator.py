"""
Data Validator for YAML Import System

Validates YAML data against defined schemas before database import.
Includes security validation for capabilities and instructions.
"""

import re
import logging
from typing import Dict, Any, List, Optional
from modules.schema_definitions import SchemaDefinitions, ValidationResult
from modules.import_package.security import (
    validate_capabilities,
    validate_instructions,
    scan_for_prompt_injection,
    SecurityValidationResult,
)

logger = logging.getLogger(__name__)

class DataValidator:
    """Validates YAML data against defined schemas.

    Args:
        trust_internal: If True, skip security checks that are meant for
                       external package imports (wildcards, risk scoring).
                       Use True for internal platform seeding, False for
                       untrusted external imports.
    """

    def __init__(self, trust_internal: bool = False):
        self.schemas = SchemaDefinitions.get_all_schemas()
        self.trust_internal = trust_internal
    
    def validate_ecosystem(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate ecosystem data."""
        logger.info(f"Validating ecosystem: {data.get('name', 'Unknown')}")
        return self._validate_entity(data, "ecosystem")
    
    def validate_agent(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate agent data against schema with security checks."""
        # Base schema validation
        base_result = self._validate_entity(data, "agent")

        # Security rule validation
        security_result = self._validate_agent_rules(data)

        # Merge results
        errors = base_result.errors + security_result.errors
        warnings = base_result.warnings + security_result.warnings
        info = base_result.info + security_result.info

        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            info=info
        )
    
    def validate_user(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate user data against schema."""
        base_result = self._validate_entity(data, "user")
        errors = list(base_result.errors)
        warnings = list(base_result.warnings)
        info = list(base_result.info)

        membership_role_slug = data.get("membership_role_slug")
        if membership_role_slug is not None and not isinstance(membership_role_slug, str):
            errors.append("Field membership_role_slug should be string")

        org_role_assignments = data.get("org_role_assignments")
        if org_role_assignments is not None:
            if not isinstance(org_role_assignments, list):
                errors.append("Field org_role_assignments should be list")
            else:
                valid_assignment_types = {"primary", "backup", "delegate", "trainee"}
                for index, assignment in enumerate(org_role_assignments):
                    if not isinstance(assignment, dict):
                        errors.append(f"org_role_assignments[{index}] should be an object")
                        continue
                    role_slug = assignment.get("role_slug")
                    if not isinstance(role_slug, str) or not role_slug.strip():
                        errors.append(f"org_role_assignments[{index}] missing required role_slug")
                    assignment_type = assignment.get("assignment_type")
                    if assignment_type is not None and assignment_type not in valid_assignment_types:
                        errors.append(
                            f"org_role_assignments[{index}].assignment_type must be one of "
                            f"{sorted(valid_assignment_types)}"
                        )
                    priority = assignment.get("priority")
                    if priority is not None and not isinstance(priority, int):
                        errors.append(f"org_role_assignments[{index}].priority should be integer")

        team_memberships = data.get("team_memberships")
        if team_memberships is not None:
            if not isinstance(team_memberships, list):
                errors.append("Field team_memberships should be list")
            else:
                valid_membership_roles = {"lead", "member", "observer"}
                for index, membership in enumerate(team_memberships):
                    if not isinstance(membership, dict):
                        errors.append(f"team_memberships[{index}] should be an object")
                        continue
                    team_slug = membership.get("team_slug")
                    if not isinstance(team_slug, str) or not team_slug.strip():
                        errors.append(f"team_memberships[{index}] missing required team_slug")
                    membership_role = membership.get("role")
                    if membership_role is not None and membership_role not in valid_membership_roles:
                        errors.append(
                            f"team_memberships[{index}].role must be one of "
                            f"{sorted(valid_membership_roles)}"
                        )

        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            info=info,
        )
    
    def validate_tool_config(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate tool configuration data against schema."""
        return self._validate_entity(data, "tool_config")
    
    def validate_system_tool(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate system tool data against schema."""
        return self._validate_entity(data, "system_tool")

    def validate_job(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate job data against schema."""
        return self._validate_entity(data, "job")
    
    def _validate_entity(self, data: Dict[str, Any], entity_type: str) -> ValidationResult:
        """Validate an entity against its schema."""
        # Get display name - try common identifier fields
        display_name = (
            data.get('name') or
            data.get('display_name') or
            data.get('slug') or
            data.get('email') or
            'Unknown'
        )
        logger.info(f"Starting validation for {entity_type}: {display_name}")
        
        schema = self.schemas.get(entity_type, {})
        if not schema:
            logger.error(f"No schema found for entity type: {entity_type}")
            return ValidationResult(is_valid=False, errors=[f"No schema for {entity_type}"], warnings=[], info=[])
        
        errors = []
        warnings = []
        info = []
        
        # Check required fields
        required_fields = schema.get("required_fields", [])
        logger.info(f"Checking required fields: {required_fields}")
        for field in required_fields:
            if field not in data or data[field] is None or data[field] == "":
                error_msg = f"Missing required field: {field}"
                logger.error(f"  {error_msg}")
                errors.append(error_msg)
            else:
                logger.info(f"  [OK] Found required field: {field} = {data[field]}")
        
        # Check optional fields that shouldn't be empty strings
        optional_fields = schema.get("optional_fields", [])
        logger.info(f"Checking optional fields: {optional_fields}")
        for field in optional_fields:
            if field in data and data[field] == "":
                logger.debug(f"  Optional field {field} is empty string (converting to None)")
                data[field] = None  # Convert empty string to None for optional fields
        
        # Check field types
        field_types = schema.get("field_types", {})
        logger.info(f"Checking field types...")
        for field, expected_type in field_types.items():
            if field in data and data[field] is not None:
                actual_type = type(data[field]).__name__
                if expected_type == "string" and not isinstance(data[field], str):
                    error_msg = f"Field {field} should be string, got {actual_type}"
                    logger.error(f"  {error_msg}")
                    errors.append(error_msg)
                elif expected_type == "boolean" and not isinstance(data[field], bool):
                    error_msg = f"Field {field} should be boolean, got {actual_type}"
                    logger.error(f"  {error_msg}")
                    errors.append(error_msg)
                elif expected_type == "integer" and not isinstance(data[field], int):
                    error_msg = f"Field {field} should be integer, got {actual_type}"
                    logger.error(f"  {error_msg}")
                    errors.append(error_msg)
                elif expected_type == "list" and not isinstance(data[field], list):
                    error_msg = f"Field {field} should be list, got {actual_type}"
                    logger.error(f"  {error_msg}")
                    errors.append(error_msg)
                elif expected_type == "object" and not isinstance(data[field], dict):
                    error_msg = f"Field {field} should be object, got {actual_type}"
                    logger.error(f"  {error_msg}")
                    errors.append(error_msg)
                else:
                    logger.info(f"  ✓ Field {field} type OK: {actual_type}")
        
        # Check validation rules
        validation_rules = schema.get("validation_rules", {})
        logger.info(f"Checking validation rules...")
        for field, rule in validation_rules.items():
            if field in data and data[field] is not None:
                rule_result = self._validate_rule(field, data[field], rule, schema)
                if not rule_result.is_valid:
                    errors.extend(rule_result.errors)
                if rule_result.warnings:
                    warnings.extend(rule_result.warnings)
                if rule_result.info:
                    info.extend(rule_result.info)
        
        is_valid = len(errors) == 0
        logger.info(f"Validation result for {entity_type}: {'PASS' if is_valid else 'FAIL'}")
        if errors:
            logger.error(f"  Errors: {errors}")
        if warnings:
            logger.warning(f"  Warnings: {warnings}")
        
        return ValidationResult(is_valid=is_valid, errors=errors, warnings=warnings, info=info)
    
    def _validate_field(self, field: str, value: Any, expected_type: str, schema: Dict[str, Any]) -> ValidationResult:
        """Validate a single field against its expected type and rules."""
        errors = []
        warnings = []
        info = []
        
        # Type validation
        if expected_type == "string" and not isinstance(value, str):
            errors.append(f"Field {field} must be a string, got {type(value).__name__}")
        elif expected_type == "boolean" and not isinstance(value, bool):
            errors.append(f"Field {field} must be a boolean, got {type(value).__name__}")
        elif expected_type == "integer" and not isinstance(value, int):
            errors.append(f"Field {field} must be an integer, got {type(value).__name__}")
        elif expected_type == "float" and not isinstance(value, (int, float)):
            errors.append(f"Field {field} must be a number, got {type(value).__name__}")
        elif expected_type == "list" and not isinstance(value, list):
            errors.append(f"Field {field} must be a list, got {type(value).__name__}")
        elif expected_type == "object" and not isinstance(value, dict):
            errors.append(f"Field {field} must be an object, got {type(value).__name__}")
        
        # Specific validation rules
        if field in schema.get("validation_rules", {}):
            rule = schema["validation_rules"][field]
            validation_result = self._validate_rule(field, value, rule, schema)
            errors.extend(validation_result.errors)
            warnings.extend(validation_result.warnings)
        
        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            info=info
        )
    
    def _validate_rule(self, field: str, value: Any, rule: str, schema: Dict[str, Any]) -> ValidationResult:
        """Validate a field against a specific rule."""
        errors = []
        warnings = []
        info = []
        
        if rule == "boolean":
            if not isinstance(value, bool):
                errors.append(f"Field {field} must be a boolean")
        
        elif rule == "json_object":
            if not isinstance(value, dict):
                errors.append(f"Field {field} must be a JSON object")
        
        elif rule == "positive_integer":
            if not isinstance(value, int) or value <= 0:
                errors.append(f"Field {field} must be a positive integer")
        
        elif rule == "float_0_to_1":
            if not isinstance(value, (int, float)) or value < 0 or value > 1:
                errors.append(f"Field {field} must be a float between 0 and 1")
        
        elif rule == "list_of_strings":
            if not isinstance(value, list):
                errors.append(f"Field {field} must be a list")
            else:
                for item in value:
                    if not isinstance(item, str):
                        errors.append(f"Field {field} must contain only strings")
        
        elif rule == "list_of_objects":
            if not isinstance(value, list):
                errors.append(f"Field {field} must be a list")
            else:
                for i, item in enumerate(value):
                    if not isinstance(item, dict):
                        errors.append(f"Field {field}[{i}] must be an object/dict")
        
        elif rule == "ecosystem_visibility":
            valid_levels = [
                "private",
                "unlisted",
                "read-only",
                "interactive",
                "community",
                "template",
                "deprecated"
            ]
            if value not in valid_levels:
                errors.append(
                    f"Field {field} must be one of: {', '.join(valid_levels)}"
                )
        
        elif rule == "agent_visibility":
            valid_levels = [
                "inherit",
                "private",
                "unlisted",
                "read-only",
                "interactive",
                "community"
            ]
            if value not in valid_levels:
                errors.append(
                    f"Field {field} must be one of: {', '.join(valid_levels)}"
                )
        
        elif rule == "valid_memory_scope":
            valid_scopes = schema.get("valid_memory_scopes", [])
            if value not in valid_scopes:
                errors.append(f"Field {field} must be one of: {', '.join(valid_scopes)}")
        
        elif rule == "valid_role":
            valid_roles = schema.get("valid_roles", [])
            if value not in valid_roles:
                errors.append(f"Field {field} must be one of: {', '.join(valid_roles)}")
        
        elif rule == "valid_email":
            if not isinstance(value, str) or '@' not in value or '.' not in value:
                errors.append(f"Field {field} must be a valid email address")
        
        elif rule.startswith("^") and rule.endswith("$"):
            # Regex pattern validation
            if not isinstance(value, str) or not re.match(rule, value):
                errors.append(f"Field {field} must match pattern: {rule}")
        
        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            info=info
        )
    
    def _validate_ecosystem_rules(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate ecosystem-specific rules."""
        from modules.constants import is_reserved_ecosystem_slug

        errors = []
        warnings = []
        info = []

        # Validate slug format
        slug = data.get("slug", "")
        if slug:
            if not re.match(r"^[a-z0-9-]+$", slug):
                errors.append("Slug must contain only lowercase letters, numbers, and hyphens")
            elif not re.match(r"^[a-z0-9]", slug):
                errors.append("Slug must start with a letter or number")
            elif slug.endswith("-"):
                errors.append("Slug cannot end with a hyphen")
            elif "--" in slug:
                errors.append("Slug cannot contain consecutive hyphens")
            # Check reserved slugs (only for non-platform ecosystems during user creation)
            # Platform ecosystems (admin, brand, social) are allowed to use reserved slugs
            is_platform = data.get("is_platform", False)
            if not is_platform and is_reserved_ecosystem_slug(slug):
                errors.append(f"Slug '{slug}' is reserved and cannot be used for tenant ecosystems")
        
        # Validate chunk sizes
        chunk_size = data.get("default_chunk_size")
        chunk_overlap = data.get("default_chunk_overlap")
        
        if chunk_size is not None and chunk_overlap is not None:
            if chunk_overlap >= chunk_size:
                errors.append("Chunk overlap must be less than chunk size")
        
        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            info=info
        )
    
    def _validate_agent_rules(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate agent-specific rules including security checks."""
        errors = []
        warnings = []
        info = []

        agent_slug = data.get("slug", data.get("name", "unknown"))

        # Validate provider
        provider = data.get("provider", "")
        valid_providers = self.schemas["agent"].get("valid_providers", [])
        if provider and provider not in valid_providers:
            warnings.append(f"Provider '{provider}' is not in the standard list. Valid providers: {', '.join(valid_providers)}")

        # Validate memory scope
        memory_scope = data.get("memory_scope", "")
        valid_scopes = self.schemas["agent"].get("valid_memory_scopes", [])
        if memory_scope and memory_scope not in valid_scopes:
            errors.append(f"Memory scope '{memory_scope}' is invalid. Valid scopes: {', '.join(valid_scopes)}")

        # SECURITY: Validate capabilities (skip wildcard checks for trusted internal seeding)
        capabilities = data.get("capabilities", [])
        if capabilities and not self.trust_internal:
            cap_result = validate_capabilities(capabilities, agent_slug)
            if not cap_result.is_valid:
                errors.extend(cap_result.errors)
            warnings.extend(cap_result.warnings)
            if cap_result.risk_score > 0:
                info.append(f"Capability risk score: {cap_result.risk_score}")
        elif capabilities and self.trust_internal:
            # For trusted internal seeding, just validate capability format
            for cap in capabilities:
                if not isinstance(cap, str):
                    errors.append(f"Capability must be a string, got {type(cap).__name__}")
                elif cap and not cap.replace("*", "").replace(".", "").replace("_", "").replace("-", "").isalnum():
                    warnings.append(f"Capability '{cap}' has unusual characters")

        # `is_security_meta_agent: true` declares an agent whose ROLE is to
        # discuss safety/security patterns — guard, resilience-engineer,
        # the-communicator, etc. The prompt-injection scanner naturally
        # flags their instructions/persona for legitimate uses of
        # "ignore"/"bypass"/"override"/"reveal" keywords (their job is
        # to handle those patterns at runtime). Downgrade scanner warnings
        # to info for these agents — errors still surface even when the
        # flag is set.
        is_security_meta = bool(data.get("is_security_meta_agent", False))

        # SECURITY: Validate instructions for prompt injection (always run - even internal can have issues)
        instructions = data.get("instructions", "")
        if instructions:
            inst_result = validate_instructions(instructions, agent_slug)
            if not inst_result.is_valid:
                # For trusted internal, downgrade blocking errors to warnings
                if self.trust_internal:
                    warnings.extend(inst_result.errors)
                else:
                    errors.extend(inst_result.errors)
            if is_security_meta:
                # Move warnings to info: this agent is expected to discuss
                # safety patterns; warnings here are false positives.
                info.extend(inst_result.warnings)
            else:
                warnings.extend(inst_result.warnings)
            if inst_result.risk_score > 0:
                info.append(f"Instructions risk score: {inst_result.risk_score}")

        # SECURITY: Validate persona for prompt injection (always run)
        persona = data.get("persona", "")
        if persona:
            persona_result = scan_for_prompt_injection(persona, f"agent '{agent_slug}' persona")
            if not persona_result.is_valid:
                if self.trust_internal:
                    warnings.extend(persona_result.errors)
                else:
                    errors.extend(persona_result.errors)
            if is_security_meta:
                info.extend(persona_result.warnings)
            else:
                warnings.extend(persona_result.warnings)

        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            info=info
        )
    
    def _validate_user_rules(self, data: Dict[str, Any]) -> ValidationResult:
        """Validate user-specific rules."""
        errors = []
        warnings = []
        info = []

        # Validate role
        role = data.get("role", "")
        valid_roles = self.schemas["user"].get("valid_roles", [])
        if role and role not in valid_roles:
            errors.append(f"Role '{role}' is invalid. Valid roles: {', '.join(valid_roles)}")

        return ValidationResult(
            is_valid=len(errors) == 0,
            errors=errors,
            warnings=warnings,
            info=info
        )

    def validate_package_security(
        self,
        package_metadata: Dict[str, Any]
    ) -> "SecurityValidationResult":
        """
        Validate a package import for security issues.

        Performs comprehensive security validation including:
        - Signature verification status
        - Agent capability validation (blocks wildcards)
        - Prompt injection scanning
        - Risk score calculation

        Args:
            package_metadata: Package metadata with signature_valid flag,
                              agents list, and other package data.

        Returns:
            SecurityValidationResult with risk score and verdict
            (PASS, ESCALATE, or REJECT)
        """
        from modules.import_package.security import calculate_import_risk_score

        return calculate_import_risk_score(package_metadata)
    
    def validate_all(self, data: Dict[str, List[Dict[str, Any]]]) -> ValidationResult:
        """Validate all data across all entity types."""
        all_errors = []
        all_warnings = []
        all_info = []
        
        # YAMLImporter returns plural keys (ecosystems, agents, users, ...)
        # but SchemaDefinitions uses singular keys (ecosystem, agent, user, ...).
        entity_type_map = {
            "ecosystems": "ecosystem",
            "agents": "agent",
            "users": "user",
            "tool_configs": "tool_config",
            "system_tools": "system_tool",
            "jobs": "job",
        }

        # Some import keys exist for legacy or programmatic seed paths and are intentionally
        # not validated via YAML schemas (e.g., scheduled tasks are seeded programmatically).
        ignored_entity_types = {"tasks"}
        
        for entity_type, entities in data.items():
            if entity_type in ignored_entity_types:
                continue
            mapped_type = entity_type_map.get(entity_type, entity_type)
            if mapped_type not in self.schemas:
                all_warnings.append(f"Unknown entity type: {entity_type}")
                continue
            
            for i, entity in enumerate(entities):
                validation_result = self._validate_entity(entity, mapped_type)
                if not validation_result.is_valid:
                    all_errors.append(f"{entity_type}[{i}]: {', '.join(validation_result.errors)}")
                all_warnings.extend([f"{entity_type}[{i}]: {w}" for w in validation_result.warnings])
                all_info.extend([f"{entity_type}[{i}]: {info}" for info in validation_result.info])
        
        is_valid = len(all_errors) == 0
        
        return ValidationResult(
            is_valid=is_valid,
            errors=all_errors,
            warnings=all_warnings,
            info=all_info
        ) 