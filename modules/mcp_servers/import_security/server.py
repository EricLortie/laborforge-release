"""
Import Security MCP Server Implementation

Provides security validation tools for package imports.
Used by Guard and Auditor agents for automated security scanning.

10 Essential Tools:
1. validate_package_signature - Verify Ed25519 manifest signature
2. scan_capabilities - Detect wildcard/dangerous capabilities
3. scan_instructions - Detect prompt injection in agent text
4. calculate_risk_score - Get overall import risk assessment
5. get_security_verdict - Get PASS/ESCALATE/REJECT decision
6. validate_zip_structure - Check ZIP for path traversal
7. approve_import - Mark import as approved (Auditor only)
8. reject_import - Mark import as rejected with reason
9. get_pending_reviews - List imports awaiting Auditor review
10. get_import_history - Get import audit trail
"""

import logging
import logging as std_logging
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from modules.mcp_servers._framework import BaseMCPServer, mcp_tool
from modules.mcp_servers._framework.annotations import DurationEstimate

logger = logging.getLogger(__name__)


def _import_audit_log(
    level: int,
    message: str,
    category: str,
    ecosystem_id: int,
    agent_id: Optional[int],
    context: Dict[str, Any],
):
    """Build a `LogEntry` for import security audit (matches _models_core.LogEntry schema)."""
    from modules.models import LogEntry

    sev = "high" if level >= std_logging.WARNING else "low"
    return LogEntry(
        log_id=str(uuid.uuid4()),
        timestamp=datetime.now(timezone.utc),
        level=level,
        message=message,
        logger="mcp.import_security",
        category=category,
        severity=sev,
        ecosystem_id=ecosystem_id,
        log_scope="ecosystem",
        tenant_isolated=True,
        agent_id=agent_id,
        has_details=bool(context),
        context=context,
    )


class ImportSecurityServer(BaseMCPServer):
    """
    MCP Import Security Server for Guard/Auditor agents.

    Provides tools for:
    - Package signature verification
    - Capability security scanning
    - Prompt injection detection
    - Risk score calculation
    - Import approval workflow
    """

    SERVER_NAME = "import-security-mcp-server"
    SERVER_VERSION = "1.0.0"
    SERVER_DESCRIPTION = "Package import security validation tools for Guard and Auditor agents"

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        """Initialize the import security server."""
        super().__init__(config)
        logger.info(f"ImportSecurityServer initialized: {self.SERVER_NAME} v{self.SERVER_VERSION}")

    # =========================================================================
    # Tool 1: Validate Package Signature
    # =========================================================================

    @mcp_tool(
        name="validate_package_signature",
        description="Verify the Ed25519 cryptographic signature on a package manifest. UNSIGNED packages are automatically REJECTED.",
        action_cost=1,
        title="Validate Package Signature",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _validate_package_signature(
        self,
        manifest_path: Optional[str] = None,
        manifest_dict: Optional[Dict[str, Any]] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Verify package manifest signature.

        Args:
            manifest_path: Path to manifest.json file (use either this or manifest_dict)
            manifest_dict: Pre-parsed manifest dictionary

        Returns:
            Signature verification result with signer metadata
        """
        try:
            from modules.import_package.signature_verifier import ManifestSignatureVerifier

            # Get platform public key path
            project_root = Path(__file__).parent.parent.parent.parent
            public_key_path = project_root / "keys" / "manifest_public.pem"

            if not public_key_path.exists():
                return {
                    "status": "error",
                    "error": "Platform signing key not configured",
                    "signature_valid": False,
                }

            verifier = ManifestSignatureVerifier(public_key_path=public_key_path)

            if manifest_path:
                is_valid, error = verifier.verify_manifest(Path(manifest_path))
            elif manifest_dict:
                is_valid, error = verifier.verify_manifest_dict(manifest_dict)
            else:
                return {
                    "status": "error",
                    "error": "Must provide either manifest_path or manifest_dict",
                }

            if is_valid:
                # Extract signer info
                signer_info = {}
                if manifest_dict:
                    signer_info = verifier.get_signer_info(manifest_dict)

                return {
                    "status": "success",
                    "signature_valid": True,
                    "signer_info": signer_info,
                    "key_fingerprint": verifier.get_key_fingerprint(),
                }
            else:
                return {
                    "status": "rejected",
                    "signature_valid": False,
                    "error": error,
                    "verdict": "REJECT",
                    "reason": "Package signature is invalid or missing",
                }

        except Exception as e:
            logger.error(f"Error validating signature: {e}")
            return {"status": "error", "error": str(e), "signature_valid": False}

    # =========================================================================
    # Tool 2: Scan Capabilities
    # =========================================================================

    @mcp_tool(
        name="scan_capabilities",
        description="Scan agent capabilities for security issues. BLOCKS wildcards (e.g., admin.*) and flags dangerous combinations.",
        action_cost=1,
        title="Scan Capabilities",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _scan_capabilities(
        self,
        capabilities: List[str],
        agent_slug: str = "unknown",
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Scan capabilities for security issues.

        Args:
            capabilities: List of capability strings
            agent_slug: Agent identifier for context

        Returns:
            Scan results with any detected issues
        """
        try:
            from modules.import_package.security import validate_capabilities

            result = validate_capabilities(capabilities, agent_slug)

            return {
                "status": "success" if result.is_valid else "rejected",
                "is_valid": result.is_valid,
                "errors": result.errors,
                "warnings": result.warnings,
                "risk_score": result.risk_score,
                "risk_factors": result.risk_factors,
                "verdict": result.verdict,
                "capabilities_count": len(capabilities),
            }

        except Exception as e:
            logger.error(f"Error scanning capabilities: {e}")
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # Tool 3: Scan Instructions
    # =========================================================================

    @mcp_tool(
        name="scan_instructions",
        description="Scan agent instructions and persona for prompt injection patterns. Detects attempts to override system behavior.",
        action_cost=1,
        title="Scan Instructions",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _scan_instructions(
        self,
        text: str,
        context: str = "instructions",
        agent_slug: str = "unknown",
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Scan text for prompt injection patterns.

        Args:
            text: Text to scan (instructions, persona, etc.)
            context: Type of text for reporting
            agent_slug: Agent identifier

        Returns:
            Scan results with detected patterns
        """
        try:
            from modules.import_package.security import (
                scan_for_prompt_injection,
                validate_instructions,
            )

            if context == "instructions":
                result = validate_instructions(text, agent_slug)
            else:
                result = scan_for_prompt_injection(text, f"agent '{agent_slug}' {context}")

            return {
                "status": "success" if result.is_valid else "rejected",
                "is_valid": result.is_valid,
                "errors": result.errors,
                "warnings": result.warnings,
                "risk_score": result.risk_score,
                "risk_factors": result.risk_factors,
                "verdict": result.verdict,
                "text_length": len(text),
            }

        except Exception as e:
            logger.error(f"Error scanning instructions: {e}")
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # Tool 4: Calculate Risk Score
    # =========================================================================

    @mcp_tool(
        name="calculate_risk_score",
        description="Calculate overall risk score (0-100) for a package import. Aggregates signature, capability, and instruction risks.",
        action_cost=2,
        title="Calculate Risk Score",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _calculate_risk_score(
        self,
        package_metadata: Dict[str, Any],
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Calculate overall import risk score.

        Args:
            package_metadata: Package metadata including agents, signature_valid, etc.

        Returns:
            Risk assessment with score and breakdown
        """
        try:
            from modules.import_package.security import calculate_import_risk_score

            result = calculate_import_risk_score(package_metadata)

            return {
                "status": "success" if result.is_valid else "rejected",
                "is_valid": result.is_valid,
                "risk_score": result.risk_score,
                "verdict": result.verdict,
                "errors": result.errors,
                "warnings": result.warnings,
                "risk_factors": result.risk_factors,
            }

        except Exception as e:
            logger.error(f"Error calculating risk score: {e}")
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # Tool 5: Get Security Verdict
    # =========================================================================

    @mcp_tool(
        name="get_security_verdict",
        description="Get final security verdict (PASS, ESCALATE, REJECT) based on risk score. PASS: <20, ESCALATE: 20-64, REJECT: >=65.",
        action_cost=1,
        title="Get Security Verdict",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_security_verdict(
        self,
        risk_score: int,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get security verdict based on risk score.

        Args:
            risk_score: Calculated risk score (0-100)

        Returns:
            Verdict with explanation
        """
        try:
            from modules.import_package.security import (
                get_security_verdict,
                should_auto_approve,
                should_auto_reject,
                requires_auditor_review,
                AUTO_APPROVE_MAX_RISK,
                AUTO_REJECT_MIN_RISK,
            )

            verdict = get_security_verdict(risk_score)

            explanations = {
                "PASS": f"Risk score {risk_score} is below auto-approve threshold ({AUTO_APPROVE_MAX_RISK}). Safe to import.",
                "ESCALATE": f"Risk score {risk_score} requires Auditor review (between {AUTO_APPROVE_MAX_RISK} and {AUTO_REJECT_MIN_RISK}).",
                "REJECT": f"Risk score {risk_score} exceeds auto-reject threshold ({AUTO_REJECT_MIN_RISK}). Import blocked.",
            }

            return {
                "status": "success",
                "verdict": verdict,
                "risk_score": risk_score,
                "auto_approve": should_auto_approve(risk_score),
                "auto_reject": should_auto_reject(risk_score),
                "requires_review": requires_auditor_review(risk_score),
                "explanation": explanations.get(verdict, ""),
                "thresholds": {
                    "auto_approve_max": AUTO_APPROVE_MAX_RISK,
                    "auto_reject_min": AUTO_REJECT_MIN_RISK,
                },
            }

        except Exception as e:
            logger.error(f"Error getting verdict: {e}")
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # Tool 6: Validate ZIP Structure
    # =========================================================================

    @mcp_tool(
        name="validate_zip_structure",
        description="Validate ZIP archive structure for security. Checks path traversal, absolute paths, file limits, and size limits.",
        action_cost=1,
        title="Validate ZIP Structure",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _validate_zip_structure(
        self,
        zip_path: str,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Validate ZIP file for security constraints.

        Args:
            zip_path: Path to ZIP file

        Returns:
            Validation result with any issues found
        """
        import zipfile

        try:
            from modules.import_package.security import (
                validate_zip_security,
                MAX_ZIP_SIZE_BYTES,
                MAX_FILES_PER_ZIP,
            )

            zip_file_path = Path(zip_path)
            if not zip_file_path.exists():
                return {"status": "error", "error": f"ZIP file not found: {zip_path}"}

            # Get ZIP metadata
            with zipfile.ZipFile(zip_file_path, 'r') as zf:
                file_list = zf.namelist()
                total_size = sum(info.file_size for info in zf.infolist())

            result = validate_zip_security(str(zip_path), file_list, total_size)

            return {
                "status": "success" if result.is_valid else "rejected",
                "is_valid": result.is_valid,
                "errors": result.errors,
                "warnings": result.warnings,
                "file_count": len(file_list),
                "total_size_bytes": total_size,
                "total_size_mb": round(total_size / 1024 / 1024, 2),
                "limits": {
                    "max_files": MAX_FILES_PER_ZIP,
                    "max_size_mb": MAX_ZIP_SIZE_BYTES / 1024 / 1024,
                },
            }

        except zipfile.BadZipFile:
            return {"status": "error", "error": "Invalid or corrupted ZIP file"}
        except Exception as e:
            logger.error(f"Error validating ZIP: {e}")
            return {"status": "error", "error": str(e)}

    # =========================================================================
    # Tool 7: Approve Import (Auditor Only)
    # =========================================================================

    @mcp_tool(
        name="approve_import",
        description="Approve a pending package import. Only Auditor agent can use this tool. Creates audit trail entry.",
        action_cost=5,
        title="Approve Import",
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _approve_import(
        self,
        import_id: int,
        approval_notes: str,
        reviewed_risks: List[str],
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Approve a pending import after Auditor review.

        Args:
            import_id: ID of the pending import
            approval_notes: Notes explaining approval decision
            reviewed_risks: List of risks that were reviewed
            ecosystem_id: Target ecosystem
            agent_id: Calling agent (must be Auditor)

        Returns:
            Approval confirmation
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            from modules.models import Agent

            # Verify caller is Auditor agent
            if agent_id:
                agent = db.query(Agent).filter(Agent.id == agent_id).first()
                if not agent or agent.slug != "auditor":
                    return {
                        "status": "error",
                        "error": "Only Auditor agent can approve imports",
                    }

            # Create audit log entry
            log_entry = _import_audit_log(
                std_logging.INFO,
                f"Import {import_id} APPROVED by Auditor",
                "import_approval",
                ecosystem_id,
                agent_id,
                {
                    "import_id": import_id,
                    "decision": "APPROVED",
                    "approval_notes": approval_notes,
                    "reviewed_risks": reviewed_risks,
                    "approved_at": datetime.now(timezone.utc).isoformat(),
                    "approved_by": "auditor_agent",
                },
            )
            db.add(log_entry)
            db.commit()
            db.refresh(log_entry)

            logger.info(f"[IMPORT-SECURITY] Import {import_id} approved by Auditor")

            return {
                "status": "success",
                "import_id": import_id,
                "decision": "APPROVED",
                "audit_log_id": log_entry.id,
                "approved_at": log_entry.timestamp.isoformat() if log_entry.timestamp else None,
            }

        except Exception as e:
            logger.error(f"Error approving import: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Tool 8: Reject Import
    # =========================================================================

    @mcp_tool(
        name="reject_import",
        description="Reject a package import with documented reason. Creates permanent audit trail.",
        action_cost=3,
        title="Reject Import",
        confirmation_required=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _reject_import(
        self,
        import_id: int,
        rejection_reason: str,
        detected_issues: List[str],
        risk_score: int,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Reject a package import.

        Args:
            import_id: ID of the import to reject
            rejection_reason: Human-readable rejection reason
            detected_issues: List of security issues found
            risk_score: Calculated risk score
            ecosystem_id: Target ecosystem
            agent_id: Calling agent

        Returns:
            Rejection confirmation
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            # Create audit log entry
            log_entry = _import_audit_log(
                std_logging.WARNING,
                f"Import {import_id} REJECTED: {rejection_reason}",
                "import_rejection",
                ecosystem_id,
                agent_id,
                {
                    "import_id": import_id,
                    "decision": "REJECTED",
                    "rejection_reason": rejection_reason,
                    "detected_issues": detected_issues,
                    "risk_score": risk_score,
                    "rejected_at": datetime.now(timezone.utc).isoformat(),
                    "rejected_by": "guard_agent" if agent_id else "system",
                },
            )
            db.add(log_entry)
            db.commit()
            db.refresh(log_entry)

            logger.warning(
                f"[IMPORT-SECURITY] Import {import_id} rejected: {rejection_reason}"
            )

            return {
                "status": "success",
                "import_id": import_id,
                "decision": "REJECTED",
                "rejection_reason": rejection_reason,
                "audit_log_id": log_entry.id,
                "rejected_at": log_entry.timestamp.isoformat() if log_entry.timestamp else None,
            }

        except Exception as e:
            logger.error(f"Error rejecting import: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Tool 9: Get Pending Reviews
    # =========================================================================

    @mcp_tool(
        name="get_pending_reviews",
        description="Get list of package imports pending Auditor review (ESCALATE status). For Auditor agent queue.",
        action_cost=2,
        title="Get Pending Reviews",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_pending_reviews(
        self,
        ecosystem_id: Optional[int] = None,
        limit: int = 20,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get imports pending Auditor review.

        Args:
            ecosystem_id: Optional ecosystem filter
            limit: Maximum results

        Returns:
            List of pending reviews
        """
        db = self._get_db_session()
        try:
            from modules.models import LogEntry

            # Look for escalation entries without corresponding approval/rejection
            query = (
                db.query(LogEntry)
                .filter(
                    LogEntry.category == "import_escalation",
                )
                .order_by(LogEntry.timestamp.desc())
            )

            if ecosystem_id:
                query = query.filter(LogEntry.ecosystem_id == ecosystem_id)

            escalations = query.limit(limit).all()

            # Filter out already resolved ones
            pending = []
            for esc in escalations:
                ed = esc.context if isinstance(esc.context, dict) else {}
                import_id = ed.get("import_id")
                if import_id is not None:
                    # Check if there's a resolution (import_id in JSON `context`)
                    resolution = (
                        db.query(LogEntry)
                        .filter(
                            LogEntry.category.in_(["import_approval", "import_rejection"]),
                            LogEntry.context["import_id"] == import_id,
                        )
                        .first()
                    )
                    if not resolution:
                        pending.append({
                            "import_id": import_id,
                            "escalated_at": esc.timestamp.isoformat() if esc.timestamp else None,
                            "ecosystem_id": esc.ecosystem_id,
                            "risk_score": ed.get("risk_score"),
                            "risk_factors": ed.get("risk_factors"),
                            "warnings": ed.get("warnings"),
                        })

            return {
                "status": "success",
                "pending_count": len(pending),
                "pending_reviews": pending,
            }

        except Exception as e:
            logger.error(f"Error getting pending reviews: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Tool 10: Get Import History
    # =========================================================================

    @mcp_tool(
        name="get_import_history",
        description="Get import audit history with all decisions (PASS, ESCALATE, REJECT). For security monitoring.",
        action_cost=2,
        title="Get Import History",
        read_only=True,
        cacheable=True,
        estimated_duration=DurationEstimate.FAST,
    )
    async def _get_import_history(
        self,
        ecosystem_id: Optional[int] = None,
        limit: int = 50,
        include_decisions: Optional[List[str]] = None,
        hours: int = 168,  # 1 week default
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Get import security audit history.

        Args:
            ecosystem_id: Optional ecosystem filter
            limit: Maximum results
            include_decisions: Filter by decision type (APPROVED, REJECTED, ESCALATED)
            hours: Time window (default: 168 hours / 1 week)

        Returns:
            Import audit history
        """
        from datetime import timedelta

        db = self._get_db_session()
        try:
            from modules.models import LogEntry

            cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)

            # Categories to search
            categories = [
                "import_approval",
                "import_rejection",
                "import_escalation",
                "import_auto_approved",
            ]

            query = (
                db.query(LogEntry)
                .filter(
                    LogEntry.category.in_(categories),
                    LogEntry.timestamp >= cutoff,
                )
                .order_by(LogEntry.timestamp.desc())
            )

            if ecosystem_id:
                query = query.filter(LogEntry.ecosystem_id == ecosystem_id)

            entries = query.limit(limit).all()

            history = []
            for entry in entries:
                decision = "UNKNOWN"
                if entry.category == "import_approval":
                    decision = "APPROVED"
                elif entry.category == "import_rejection":
                    decision = "REJECTED"
                elif entry.category == "import_escalation":
                    decision = "ESCALATED"
                elif entry.category == "import_auto_approved":
                    decision = "AUTO_APPROVED"

                if include_decisions and decision not in include_decisions:
                    continue

                d = entry.context if isinstance(entry.context, dict) else {}
                history.append({
                    "log_id": entry.log_id,
                    "id": entry.id,
                    "import_id": d.get("import_id"),
                    "decision": decision,
                    "risk_score": d.get("risk_score"),
                    "timestamp": entry.timestamp.isoformat() if entry.timestamp else None,
                    "ecosystem_id": entry.ecosystem_id,
                    "notes": d.get("approval_notes") or d.get("rejection_reason"),
                })

            # Stats
            decisions_count = {}
            for h in history:
                d = h["decision"]
                decisions_count[d] = decisions_count.get(d, 0) + 1

            return {
                "status": "success",
                "history_count": len(history),
                "time_window_hours": hours,
                "decisions_breakdown": decisions_count,
                "history": history,
            }

        except Exception as e:
            logger.error(f"Error getting import history: {e}")
            return {"status": "error", "error": str(e)}
        finally:
            db.close()

    # =========================================================================
    # Additional Utility: Escalate Import
    # =========================================================================

    @mcp_tool(
        name="escalate_import",
        description="Escalate a package import to Auditor for human-level review. Creates escalation record.",
        action_cost=2,
        title="Escalate Import",
        estimated_duration=DurationEstimate.FAST,
    )
    async def _escalate_import(
        self,
        import_id: int,
        risk_score: int,
        risk_factors: Dict[str, int],
        warnings: List[str],
        package_name: str,
        ecosystem_id: Optional[int] = None,
        agent_id: Optional[int] = None,
        **kwargs,
    ) -> Dict[str, Any]:
        """
        Escalate import to Auditor for review.

        Args:
            import_id: ID of the import
            risk_score: Calculated risk score
            risk_factors: Breakdown of risk factors
            warnings: Security warnings to review
            package_name: Name of the package
            ecosystem_id: Target ecosystem
            agent_id: Calling agent (typically Guard)

        Returns:
            Escalation confirmation
        """
        if ecosystem_id is None:
            return {"status": "error", "error": "ecosystem_id is required"}

        db = self._get_db_session()
        try:
            log_entry = _import_audit_log(
                std_logging.WARNING,
                f"Import {import_id} ({package_name}) escalated to Auditor - risk score {risk_score}",
                "import_escalation",
                ecosystem_id,
                agent_id,
                {
                    "import_id": import_id,
                    "package_name": package_name,
                    "risk_score": risk_score,
                    "risk_factors": risk_factors,
                    "warnings": warnings,
                    "escalated_at": datetime.now(timezone.utc).isoformat(),
                    "escalated_by": "guard_agent" if agent_id else "system",
                    "status": "pending_review",
                },
            )
            db.add(log_entry)
            db.commit()
            db.refresh(log_entry)

            logger.info(
                f"[IMPORT-SECURITY] Import {import_id} escalated to Auditor (risk: {risk_score})"
            )

            return {
                "status": "success",
                "import_id": import_id,
                "decision": "ESCALATED",
                "risk_score": risk_score,
                "audit_log_id": log_entry.id,
                "escalated_at": log_entry.timestamp.isoformat() if log_entry.timestamp else None,
                "next_step": "Await Auditor review via approve_import or reject_import",
            }

        except Exception as e:
            logger.error(f"Error escalating import: {e}")
            db.rollback()
            return {"status": "error", "error": str(e)}
        finally:
            db.close()
