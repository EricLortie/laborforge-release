"""
Policy Engine for Terminal Command Classification

Evaluates commands against policies to determine:
- Classification (reversible, needs_backup, catastrophic)
- Action (allow, block, backup_first)
- Risk score

Design Philosophy: Guardrails, not gates.
Only truly catastrophic commands are blocked.
Everything else is allowed and audited.
"""

import re
import logging
from typing import Any, Dict, List, Optional, Tuple
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

logger = logging.getLogger(__name__)


@dataclass
class PolicyResult:
    """Result of policy evaluation."""
    action: str  # allow, block, backup_first
    classification: str  # reversible, needs_backup, catastrophic
    risk_score: float  # 0.0 - 1.0
    policy_name: Optional[str] = None
    policy_id: Optional[int] = None
    rollback_template: Optional[str] = None
    message: Optional[str] = None


class PolicyEngine:
    """
    Evaluates terminal commands against security policies.

    Policies are loaded from database and cached.
    Supports ecosystem-specific and global policies.
    """

    # Built-in catastrophe prevention (always applied, cannot be overridden)
    HARDCODED_BLOCKS = [
        # Catastrophic filesystem destruction
        # Matches rm with any combination of -r/-R/-f/-F flags targeting root paths
        (r'^rm\s+(-[rfRF]+\s+)*(/|/\*|\*)\s*$', 'rm -rf / protection'),
        # Matches rm -rf /path or rm -r -f /path (flags can be combined or separate)
        # Only matches root-level directories (e.g., /usr, /home) not deeper paths (/home/user/temp)
        (r'^rm\s+(-[rfRF]\s+)*-[rfRF]+\s+/[a-z]+(?=\s|$)', 'rm -rf /path protection'),
        (r'^rm\s+-rf\s+\*\s*$', 'rm -rf * protection'),

        # Direct disk destruction
        (r'dd\s+.*of=/dev/(sd|hd|nvme|vd|xvd)', 'dd to disk device'),
        (r'dd\s+.*of=/dev/null\s+.*if=/dev/(sd|hd|nvme|vd)', 'dd disk wipe'),

        # Filesystem formatting (mkfs, mkfs.ext4, mkfs.xfs, etc.)
        (r'mkfs(\.[a-z0-9]+)?\s+', 'filesystem formatting'),
        (r'^format\s+[a-zA-Z]:', 'Windows format command'),

        # Recursive permission destruction
        (r'chmod\s+(-R\s+)?777\s+/', 'recursive chmod 777 on root'),
        (r'chown\s+-R\s+.*\s+/', 'recursive chown on root'),

        # Fork bombs and resource exhaustion
        (r':\s*\(\s*\)\s*\{\s*:\s*\|\s*:\s*&\s*\}\s*;', 'fork bomb'),

        # Dangerous curl|bash patterns
        (r'curl\s+.*\|\s*(ba)?sh', 'curl piped to shell'),
        (r'wget\s+.*\|\s*(ba)?sh', 'wget piped to shell'),
    ]

    def __init__(self, db_session=None, ecosystem_id: Optional[int] = None):
        """
        Initialize the policy engine.

        Args:
            db_session: SQLAlchemy database session
            ecosystem_id: Ecosystem to load policies for (None = global only)
        """
        self.db = db_session
        self.ecosystem_id = ecosystem_id
        self._policies_cache: Optional[List[Dict]] = None
        self._cache_time: Optional[datetime] = None
        self._cache_ttl = timedelta(minutes=5)

    def evaluate(
        self,
        command: str,
        agent_id: Optional[int] = None,
        context: Optional[Dict[str, Any]] = None
    ) -> PolicyResult:
        """
        Evaluate a command against policies.

        Args:
            command: The command to evaluate
            agent_id: Optional agent making the request
            context: Additional context (working_directory, etc.)

        Returns:
            PolicyResult with action and classification
        """
        command = command.strip()

        # 1. Check hardcoded blocks first (cannot be overridden)
        block_reason = self._check_hardcoded_blocks(command)
        if block_reason:
            logger.warning(f"Command blocked by hardcoded rule: {block_reason}")
            return PolicyResult(
                action="block",
                classification="catastrophic",
                risk_score=1.0,
                policy_name=f"hardcoded:{block_reason}",
                message=f"Command blocked for safety: {block_reason}"
            )

        # 2. Load and evaluate database policies
        policies = self._get_policies(agent_id)

        for policy in policies:
            if not policy.get("enabled", True):
                continue

            pattern = policy.get("command_pattern", "")
            pattern_type = policy.get("pattern_type", "regex")

            if self._matches_pattern(command, pattern, pattern_type):
                return PolicyResult(
                    action=policy.get("action", "allow"),
                    classification=policy.get("classification", "reversible"),
                    risk_score=policy.get("risk_score", 0.5),
                    policy_name=policy.get("name"),
                    policy_id=policy.get("id"),
                    rollback_template=policy.get("rollback_template"),
                    message=policy.get("description")
                )

        # 3. Default: allow with moderate classification
        return PolicyResult(
            action="allow",
            classification="reversible",
            risk_score=0.3,
            policy_name="default:allow",
            message="No specific policy matched, allowed by default"
        )

    def _check_hardcoded_blocks(self, command: str) -> Optional[str]:
        """Check command against hardcoded block patterns."""
        for pattern, reason in self.HARDCODED_BLOCKS:
            try:
                if re.search(pattern, command, re.IGNORECASE):
                    return reason
            except re.error as e:
                logger.error(f"Invalid regex pattern '{pattern}': {e}")
        return None

    def _matches_pattern(self, command: str, pattern: str, pattern_type: str) -> bool:
        """Check if command matches a pattern."""
        try:
            if pattern_type == "exact":
                return command == pattern
            elif pattern_type == "glob":
                import fnmatch
                return fnmatch.fnmatch(command, pattern)
            else:  # regex (default)
                return bool(re.search(pattern, command, re.IGNORECASE))
        except Exception as e:
            logger.error(f"Pattern matching error: {e}")
            return False

    def _get_policies(self, agent_id: Optional[int] = None) -> List[Dict]:
        """
        Get policies from database, with caching.

        Policies are ordered by priority (higher = checked first).
        """
        # Check cache
        if self._policies_cache is not None and self._cache_time is not None:
            if datetime.now(timezone.utc) - self._cache_time < self._cache_ttl:
                return self._policies_cache

        # Load from database
        if self.db is None:
            self._policies_cache = []
            self._cache_time = datetime.now(timezone.utc)
            return []

        try:
            from modules.models import TerminalPolicy

            # Build query for applicable policies
            query = self.db.query(TerminalPolicy).filter(
                TerminalPolicy.enabled == True
            )

            # Filter by ecosystem (global + ecosystem-specific)
            if self.ecosystem_id:
                query = query.filter(
                    (TerminalPolicy.ecosystem_id == None) |
                    (TerminalPolicy.ecosystem_id == self.ecosystem_id)
                )
            else:
                query = query.filter(TerminalPolicy.ecosystem_id == None)

            # Order by priority (descending - higher priority first)
            query = query.order_by(TerminalPolicy.priority.desc())

            policies = query.all()

            self._policies_cache = [
                {
                    "id": p.id,
                    "name": p.name,
                    "description": p.description,
                    "priority": p.priority,
                    "command_pattern": p.command_pattern,
                    "pattern_type": p.pattern_type,
                    "classification": p.classification,
                    "action": p.action,
                    "risk_score": p.risk_score,
                    "rollback_template": p.rollback_template,
                    "enabled": p.enabled,
                }
                for p in policies
            ]
            self._cache_time = datetime.now(timezone.utc)

            logger.debug(f"Loaded {len(self._policies_cache)} policies from database")
            return self._policies_cache

        except Exception as e:
            logger.error(f"Error loading policies from database: {e}")
            self._policies_cache = []
            self._cache_time = datetime.now(timezone.utc)
            return []

    def invalidate_cache(self):
        """Invalidate the policy cache to force reload."""
        self._policies_cache = None
        self._cache_time = None

    def classify_command(self, command: str) -> Tuple[str, float]:
        """
        Quick classification without full policy evaluation.

        Returns:
            Tuple of (classification, risk_score)
        """
        result = self.evaluate(command)
        return result.classification, result.risk_score

    def is_blocked(self, command: str) -> Tuple[bool, Optional[str]]:
        """
        Quick check if command would be blocked.

        Returns:
            Tuple of (is_blocked, reason)
        """
        result = self.evaluate(command)
        if result.action == "block":
            return True, result.message
        return False, None

    def suggest_rollback(self, command: str) -> Optional[str]:
        """
        Suggest a rollback command based on the executed command.

        Returns:
            Rollback command template or None
        """
        result = self.evaluate(command)
        return result.rollback_template
