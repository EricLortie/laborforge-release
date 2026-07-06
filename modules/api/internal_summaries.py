"""
Internal Summaries API Endpoints

These endpoints provide JWT-authenticated access to summary operations
for internal service-to-service communication (MCP servers, etc.).

Key differences from public endpoints:
- Use JWT auth instead of user session auth
- Designed for Docker-internal network only (no external exposure)
- Provide audit trail with service identity in logs
- Extract ecosystem_id and agent_id from JWT claims

All endpoints require:
- Authorization: Bearer <jwt_token>
- Token must be signed with INTERNAL_SERVICE_JWT_SECRET
- Token must be valid (not expired, correct audience)
"""

import logging
import json
from typing import Optional, List, Dict, Any, Union
from datetime import datetime, timezone, timedelta
import hashlib
from fastapi import APIRouter, Depends, HTTPException, Header, Query
from sqlalchemy import and_, or_
from sqlalchemy.orm import Session
from pydantic import BaseModel, Field

from modules.database import SessionLocal
from modules.models import Summary
from modules.api.internal_auth import verify_internal_jwt
from modules.security.conversation_audit import (
    ensure_audit_state,
    merge_audit_state_into_metadata,
)

# NOTE: Internal routers are mounted under `/api` in `runtime/api.py`.
# Keep this router prefix *without* `/api` to avoid double-prefix paths like `/api/api/internal/...`.
router = APIRouter(tags=["internal-summaries"], prefix="/internal/summaries")
logger = logging.getLogger(__name__)


def _resolve_entity_ecosystem_id(db: Session, subject_type: str, subject_id: int) -> Optional[int]:
    """
    Look up the ecosystem_id for an entity being summarized.

    This ensures Summaries are created with the entity's ecosystem_id, not the
    calling agent's ecosystem_id (which may be different for system agents).

    Args:
        db: Database session
        subject_type: Type of entity (conversation, document, content, etc.)
        subject_id: ID of the entity

    Returns:
        ecosystem_id of the entity, or None if entity not found or has no ecosystem_id
    """
    # Map subject_type to model class
    from modules import models

    type_to_model = {
        "conversation": models.Conversation,
        "content": models.Content,
        "document": models.Content,  # Alias
        "task": models.Task,
        "agent": models.Agent,
        "ecosystem": models.Ecosystem,
        "workflow": models.LangGraphWorkflow,
        "workflow_execution": models.WorkflowExecution,
        "social_room": models.SocialRoom,
        "social_post": models.SocialPost,
        "skill": models.Skill,
    }

    model_class = type_to_model.get(subject_type)
    if not model_class:
        return None

    try:
        entity = db.query(model_class).filter(model_class.id == subject_id).first()
        if entity and hasattr(entity, "ecosystem_id"):
            return entity.ecosystem_id
    except Exception as e:
        logger.warning(f"Failed to resolve entity ecosystem_id for {subject_type}/{subject_id}: {e}")

    return None


def _stable_json_dumps(obj: Any) -> str:
    try:
        return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True, default=str)
    except Exception:
        return ""


def _social_post_fingerprint(db: Session, *, post_id: int) -> Optional[str]:
    """
    Deterministic fingerprint of a social post's "summary-relevant" state.
    Used to avoid re-summarizing when nothing has changed.
    """
    try:
        from modules.models import SocialPost

        p = db.query(SocialPost).filter(SocialPost.id == int(post_id)).first()
        if not p:
            return None
        payload = {
            "id": int(p.id),
            "title": (p.title or "").strip(),
            "content": (p.content or "").strip(),
            "tags": list(p.tags or []),
            "visibility": (p.visibility or "").strip(),
            "post_type": (p.post_type or "").strip(),
            "comment_count": int(p.comment_count or 0),
            "reaction_counts": p.reaction_counts or {},
            "edited_at": p.edited_at.isoformat() if getattr(p, "edited_at", None) else None,
            "created_at": p.created_at.isoformat() if getattr(p, "created_at", None) else None,
        }
        raw = _stable_json_dumps(payload).encode("utf-8", errors="ignore")
        return hashlib.sha256(raw).hexdigest()
    except Exception:
        return None


def _merge_social_post_snapshot_into_extended_data(
    db: Session, *, subject_type: str, subject_id: int, extended_data: Dict[str, Any]
) -> Dict[str, Any]:
    if (subject_type or "").strip() != "social_post":
        return extended_data
    fp = _social_post_fingerprint(db, post_id=int(subject_id))
    if not fp:
        return extended_data
    out = dict(extended_data or {})
    out.setdefault("snapshots", {})
    try:
        if isinstance(out.get("snapshots"), dict):
            out["snapshots"]["social_post_fingerprint_v1"] = fp
        else:
            out["snapshots"] = {"social_post_fingerprint_v1": fp}
    except Exception:
        out["snapshots"] = {"social_post_fingerprint_v1": fp}
    return out


def _extract_ecosystem_id(claims: dict, request_headers: dict) -> int:
    """
    Extract ecosystem_id from JWT claims or fallback to header.
    
    Args:
        claims: JWT claims dictionary
        request_headers: Request headers dictionary
    
    Returns:
        Ecosystem ID
    
    Raises:
        HTTPException: If ecosystem_id not found
    """
    # Try JWT claims first
    ecosystem_id = claims.get("ecosystem_id")
    if ecosystem_id:
        return int(ecosystem_id)
    
    # Fallback to header
    ecosystem_id = request_headers.get("X-Ecosystem-ID")
    if ecosystem_id:
        return int(ecosystem_id)
    
    raise HTTPException(
        status_code=400,
        detail="ecosystem_id required in JWT claims or X-Ecosystem-ID header"
    )


def _parse_key_points(key_points: Union[List[str], str]) -> List[str]:
    """
    Parse key_points from various input formats.
    
    Args:
        key_points: Can be list, JSON string, newline-separated, or comma-separated
    
    Returns:
        List of key point strings
    """
    if isinstance(key_points, list):
        return [str(kp).strip() for kp in key_points if kp and str(kp).strip()]
    
    if isinstance(key_points, str):
        # Try parsing as JSON array first
        try:
            parsed = json.loads(key_points)
            if isinstance(parsed, list):
                return [str(kp).strip() for kp in parsed if kp and str(kp).strip()]
        except json.JSONDecodeError:
            pass
        
        # Try newline-separated
        if '\n' in key_points:
            return [kp.strip('- ').strip() for kp in key_points.split('\n') if kp.strip()]
        
        # Try comma-separated
        if ',' in key_points:
            return [kp.strip() for kp in key_points.split(',') if kp.strip()]
        
        # Single point
        return [key_points.strip()] if key_points.strip() else []
    
    return []


def _parse_tags(tags: Optional[Union[List[str], str]]) -> List[str]:
    """
    Parse tags from various input formats.
    
    Args:
        tags: Can be None, list, JSON string, or comma-separated string
    
    Returns:
        List of tag strings
    """
    if tags is None:
        return []
    
    if isinstance(tags, list):
        normalized = [str(tag).strip() for tag in tags if tag and str(tag).strip()]
        # Deduplicate while preserving order
        seen = set()
        out: List[str] = []
        for t in normalized:
            if t not in seen:
                seen.add(t)
                out.append(t)
        return out
    
    if isinstance(tags, str):
        # Try parsing as JSON array first
        try:
            parsed = json.loads(tags)
            if isinstance(parsed, list):
                normalized = [str(tag).strip() for tag in parsed if tag and str(tag).strip()]
                seen = set()
                out: List[str] = []
                for t in normalized:
                    if t not in seen:
                        seen.add(t)
                        out.append(t)
                return out
        except json.JSONDecodeError:
            pass
        
        # Try comma-separated
        if ',' in tags:
            normalized = [tag.strip() for tag in tags.split(',') if tag.strip()]
            seen = set()
            out: List[str] = []
            for t in normalized:
                if t not in seen:
                    seen.add(t)
                    out.append(t)
            return out
        
        # Single tag
        single = tags.strip()
        return [single] if single else []
    
    return []


def _parse_extended_data(extended_data: Optional[Union[Dict[str, Any], str]]) -> Dict[str, Any]:
    """
    Parse extended_data from various input formats.
    
    Args:
        extended_data: Can be None, dict, or JSON string
    
    Returns:
        Dictionary of extended data
    """
    if extended_data is None:
        return {}
    
    if isinstance(extended_data, dict):
        return extended_data
    
    if isinstance(extended_data, str):
        try:
            parsed = json.loads(extended_data)
            if isinstance(parsed, dict):
                return parsed
        except json.JSONDecodeError:
            logger.warning(f"extended_data is not valid JSON, using empty dict: {extended_data[:100]}")
    
    return {}


def _update_conversation_summarization_metadata(
    db: Session, conversation_id: int, summary: "Summary"
) -> None:
    """
    Update conversation's summarization metadata after successful summary creation/update.

    This is CRITICAL to prevent infinite summarization loops. Without this update,
    the scheduler keeps seeing stale metadata and creates new summarization tasks
    every 15 minutes for the same conversation.

    Updates:
    - status: "completed"
    - summary_updated_at: summary's updated_at timestamp
    - summary_id: the summary record ID
    - summary_version: the summary version
    - message_count_at_summary: current message count (for milestone tracking)
    - last_success_at: current timestamp
    """
    from modules.models import Conversation

    try:
        conv = db.query(Conversation).filter(Conversation.id == conversation_id).first()
        if not conv:
            logger.warning(f"Conversation {conversation_id} not found for metadata update")
            return

        # Get current metadata or initialize
        meta = conv.conversation_metadata or {}
        smeta = meta.get("summarization", {})

        # Update summarization metadata
        now_iso = datetime.now(timezone.utc).isoformat()
        smeta.update({
            "status": "completed",
            "summary_id": summary.id,
            "summary_version": summary.version,
            "summary_updated_at": summary.updated_at.isoformat() if summary.updated_at else now_iso,
            "message_count_at_summary": conv.message_count or 0,
            "last_success_at": now_iso,
        })

        # Merge back and save
        meta["summarization"] = smeta
        conv.conversation_metadata = meta

        db.commit()
        logger.debug(
            f"Updated conversation {conversation_id} summarization metadata: "
            f"status=completed, summary_id={summary.id}, version={summary.version}"
        )

    except Exception as e:
        logger.warning(f"Failed to update conversation {conversation_id} metadata: {e}")
        # Don't raise - this is best-effort


class CreateSummaryRequest(BaseModel):
    """Request model for creating/updating a summary"""
    subject_type: str
    subject_id: int
    title: str = Field(..., min_length=10, max_length=200)
    source_title: Optional[str] = Field(None, max_length=255)
    summary: str = Field(..., min_length=50)
    key_points: Union[List[str], str]
    sentiment: str = Field("neutral", pattern="^(positive|negative|neutral|mixed|escalation_needed)$")
    # NOTE:
    # This endpoint is called by automated agents via MCP tool calls. Smaller/OSS models sometimes
    # confuse "status" with "action" and send values like "created" or "updated".
    # If we validate strictly here, we fail BEFORE we can normalize, creating brittle 422s that
    # unnecessarily break autonomous workflows. We therefore accept any string and normalize
    # to the canonical enum server-side.
    status: str = Field("ongoing", max_length=64)
    # Category is used for downstream filtering in the UI and internal dashboards.
    # The document corpus includes editorial-style sources that may label content as "opinion".
    # Keep this enum-like validation strict, but include "opinion" to prevent internal pipeline failures.
    category: Optional[str] = Field(
        None,
        # Accept a small set of common synonyms used by upstream summarizers/tools and normalize
        # them server-side to keep the pipeline resilient without loosening categories arbitrarily.
        pattern="^(support|feature_request|bug_report|brainstorm|research|decision|escalation|governance|performance_review|technical_documentation|technical_reference|general|other|analysis|summary|report|task|workflow|conversation|onboarding|training|opinion|announcement|documentation|reference|document)$",
    )
    tags: Optional[Union[List[str], str]] = None
    extended_data: Optional[Union[Dict[str, Any], str]] = None
    confidence: float = Field(0.8, ge=0.0, le=1.0)
    expires_in_days: Optional[int] = None


class ConversationSummarizationStatusUpsertRequest(BaseModel):
    status: str = Field(..., pattern="^(missing|up_to_date|stale|queued|running|failed)$")
    reason: Optional[str] = None
    revision_suggested: Optional[bool] = None
    revision_instructions: Optional[str] = None
    summary_id: Optional[int] = None
    summary_version: Optional[int] = None
    summary_updated_at: Optional[str] = None
    queued_at: Optional[str] = None
    # Cadence bookkeeping (used by scheduler to avoid spammy reschedules)
    message_count_at_summary: Optional[int] = None
    ramp_index: Optional[int] = None
    last_scheduled_at: Optional[str] = None
    last_checked_at: Optional[str] = None
    last_success_at: Optional[str] = None
    last_error_at: Optional[str] = None
    last_error: Optional[str] = None


class ConversationSummaryUpdateArtifactRequest(BaseModel):
    # Optional override for the summary we want to reflect; if omitted we look up the latest.
    summary_id: Optional[int] = None
    revision_suggested: Optional[bool] = None
    revision_instructions: Optional[str] = None


class ConversationAuditStatusUpsertRequest(BaseModel):
    enabled: Optional[bool] = None
    status: Optional[str] = Field(None, pattern="^(active|monitoring|restricted|disabled)$")
    mode: Optional[str] = None
    trigger_source: Optional[str] = None
    flag_count_total: Optional[int] = None
    last_flagged_at: Optional[str] = None
    last_flag_summary: Optional[Dict[str, Any]] = None
    restriction: Optional[Dict[str, Any]] = None
    resource_refs: Optional[Dict[str, Any]] = None
    # Optional escalation append; when provided, appended to bounded history.
    escalation: Optional[Dict[str, Any]] = None


@router.post("/create")
async def create_summary_internal(
    request: CreateSummaryRequest,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID")
):
    """
    Create or update a summary for any entity (internal service access).
    
    Auth: JWT with any valid scope
    
    Returns:
        Summary creation/update result with summary_id
    """
    db = SessionLocal()
    try:
        # Extract ecosystem_id and agent_id
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        agent_id = claims.get("agent_id")
        
        # Validate required fields
        if not request.subject_type or not request.subject_id:
            raise HTTPException(
                status_code=400,
                detail="subject_type and subject_id are required"
            )
        
        if not request.title or len(request.title) < 10:
            raise HTTPException(
                status_code=400,
                detail="title must be at least 10 characters"
            )
        
        if not request.summary or len(request.summary) < 50:
            raise HTTPException(
                status_code=400,
                detail="summary must be at least 50 characters"
            )
        
        def _normalize_category(raw: Optional[str]) -> Optional[str]:
            if raw is None:
                return None
            s = str(raw).strip().lower()
            if not s:
                return None
            # Canonicalize common synonyms seen in the document-summary pipeline.
            if s == "documentation":
                return "technical_documentation"
            if s == "reference":
                return "technical_reference"
            if s == "document":
                # Best-effort: documents are treated as technical documentation for filtering.
                return "technical_documentation"
            return s

        def _normalize_status(raw: Optional[str]) -> str:
            """
            Normalize agent-provided status strings to the canonical Summary.status enum.
            This keeps the pipeline resilient without loosening the stored schema.
            """
            allowed = {"ongoing", "completed", "failed", "escalated", "requires_action", "archived", "draft"}
            if raw is None:
                return "ongoing"
            s = str(raw).strip().lower()
            if not s:
                return "ongoing"
            s = s.replace("-", "_").replace(" ", "_")

            # Common "action" confusion
            if s in {"created", "updated"}:
                return "completed"

            # Common synonyms
            if s in {"done", "complete"}:
                return "completed"
            if s in {"in_progress", "inprogress", "running", "active"}:
                return "ongoing"
            if s in {"requiresaction", "requires_action"}:
                return "requires_action"

            if s in allowed:
                return s

            # Default to ongoing rather than rejecting the request.
            return "ongoing"

        # Parse + normalize complex fields
        key_points = _parse_key_points(request.key_points) if request.key_points else []
        # key_points is optional - no validation required
        
        tags = _parse_tags(request.tags) if request.tags else []

        # Auto-generate tags if not provided - extract keywords from title and subject_type
        if len(tags) < 1:
            auto_tags = set()
            # Add subject_type as a tag
            if request.subject_type:
                auto_tags.add(request.subject_type.lower().replace("_", "-"))
            # Extract keywords from title (words > 3 chars, excluding common words)
            if request.title:
                stop_words = {"the", "and", "for", "with", "this", "that", "from", "into", "about", "summary", "update"}
                title_words = [w.lower().strip(".,!?:;\"'") for w in request.title.split() if len(w) > 3]
                auto_tags.update(w for w in title_words if w not in stop_words and w.isalpha())
            # Add sentiment if not neutral
            if request.sentiment and request.sentiment != "neutral":
                auto_tags.add(f"sentiment-{request.sentiment}")
            tags = list(auto_tags)[:10]  # Limit to 10 tags

            if len(tags) < 1:
                # Fallback to generic tag
                tags = ["auto-generated"]
        extended_data = _parse_extended_data(request.extended_data)
        # Server-side: attach deterministic snapshots for certain subject types.
        # This avoids repeated summarization runs when nothing has changed.
        extended_data = _merge_social_post_snapshot_into_extended_data(
            db, subject_type=request.subject_type, subject_id=int(request.subject_id), extended_data=extended_data
        )

        # Normalize category AFTER request validation. The regex includes a small synonym set,
        # but we store canonical values only.
        normalized_category = _normalize_category(request.category)
        normalized_status = _normalize_status(request.status)

        # Resolve the entity's ecosystem_id for the Summary record.
        # System agents (like Summarizer) run in the admin ecosystem but process entities
        # from other ecosystems. We should use the entity's ecosystem_id, not the agent's.
        entity_ecosystem_id = _resolve_entity_ecosystem_id(
            db, request.subject_type, int(request.subject_id)
        )
        # Use entity's ecosystem_id if found, otherwise fall back to JWT context
        summary_ecosystem_id = entity_ecosystem_id if entity_ecosystem_id is not None else ecosystem_id

        # Check if summary already exists
        # NOTE: The unique constraint is on (subject_type, subject_id) only, not ecosystem_id.
        # We must query without ecosystem_id filter to find existing summaries regardless of
        # which ecosystem originally created them. This prevents duplicate summary attempts
        # and ensures fingerprints are properly updated.
        existing_summary = db.query(Summary).filter(
            Summary.subject_type == request.subject_type,
            Summary.subject_id == request.subject_id,
        ).first()
        
        if existing_summary:
            # Update existing summary
            existing_summary.title = request.title
            existing_summary.source_title = request.source_title
            existing_summary.summary = request.summary
            existing_summary.key_points = key_points
            existing_summary.sentiment = request.sentiment
            existing_summary.status = normalized_status
            existing_summary.category = normalized_category
            existing_summary.tags = tags
            existing_summary.extended_data = extended_data
            existing_summary.confidence = request.confidence
            existing_summary.generated_by_agent_id = agent_id
            existing_summary.generation_method = "workflow"
            existing_summary.version += 1
            existing_summary.updated_at = datetime.now(timezone.utc)
            
            if request.expires_in_days:
                existing_summary.expires_at = datetime.now(timezone.utc) + timedelta(days=request.expires_in_days)
            
            db.commit()
            db.refresh(existing_summary)

            # Best-effort: enqueue SEO generation after summary update (public /discover pages only).
            try:
                if request.subject_type in ("ecosystem", "agent", "content", "social_post", "social_room"):
                    from modules.seo.subjects import discover_canonical_path_for_subject
                    from modules.seo.enqueue import enqueue_seo_generation

                    canonical_path = discover_canonical_path_for_subject(
                        db,
                        subject_type=request.subject_type,
                        subject_id=int(request.subject_id),
                    )
                    if canonical_path:
                        enqueue_seo_generation(
                            db,
                            ecosystem_id=summary_ecosystem_id,
                            subject_type=request.subject_type,
                            subject_id=int(request.subject_id),
                            canonical_path=canonical_path,
                            requesting_agent_id=int(agent_id) if agent_id is not None else None,
                        )
            except Exception:
                pass

            logger.info(
                "Updated summary %d for %s/%d (version %d) by %s (ecosystem=%d)",
                existing_summary.id,
                request.subject_type,
                request.subject_id,
                existing_summary.version,
                claims.get("sub"),
                summary_ecosystem_id
            )

            # Emit timeline event (best-effort)
            try:
                from modules.timeline.emitters import emit_summary_event
                emit_summary_event(db, existing_summary, event_type="summary_updated", include_snapshot=False)
            except Exception as e:
                logger.debug("Could not emit timeline event for summary update: %s", e)

            # Update conversation metadata if this is a conversation summary
            # This is CRITICAL for preventing infinite summarization loops
            if request.subject_type == "conversation":
                _update_conversation_summarization_metadata(
                    db, int(request.subject_id), existing_summary
                )

            return {
                "success": True,
                "summary_id": existing_summary.id,
                "action": "updated",
                "version": existing_summary.version,
                "subject_type": request.subject_type,
                "subject_id": request.subject_id,
                "title": request.title,
                "message": f"Summary updated successfully (version {existing_summary.version})"
            }
        else:
            # Create new summary
            new_summary = Summary(
                ecosystem_id=summary_ecosystem_id,
                subject_type=request.subject_type,
                subject_id=request.subject_id,
                title=request.title,
                source_title=request.source_title,
                summary=request.summary,
                key_points=key_points,
                sentiment=request.sentiment,
                status=normalized_status,
                category=normalized_category,
                tags=tags,
                generated_by_agent_id=agent_id,
                generation_method="workflow",
                confidence=request.confidence,
                requires_review=request.confidence < 0.7,
                version=1,
                view_count=0,
                helpful_count=0,
                unhelpful_count=0,
                extended_data=extended_data
            )
            
            if request.expires_in_days:
                new_summary.expires_at = datetime.now(timezone.utc) + timedelta(days=request.expires_in_days)
            
            db.add(new_summary)
            db.commit()
            db.refresh(new_summary)

            # Best-effort: enqueue SEO generation after summary creation (public /discover pages only).
            try:
                if request.subject_type in ("ecosystem", "agent", "content", "social_post", "social_room"):
                    from modules.seo.subjects import discover_canonical_path_for_subject
                    from modules.seo.enqueue import enqueue_seo_generation

                    canonical_path = discover_canonical_path_for_subject(
                        db,
                        subject_type=request.subject_type,
                        subject_id=int(request.subject_id),
                    )
                    if canonical_path:
                        enqueue_seo_generation(
                            db,
                            ecosystem_id=summary_ecosystem_id,
                            subject_type=request.subject_type,
                            subject_id=int(request.subject_id),
                            canonical_path=canonical_path,
                            requesting_agent_id=int(agent_id) if agent_id is not None else None,
                        )
            except Exception:
                pass

            logger.info(
                "Created summary %d for %s/%d with title '%s...' by %s (ecosystem=%d)",
                new_summary.id,
                request.subject_type,
                request.subject_id,
                request.title[:50],
                claims.get("sub"),
                summary_ecosystem_id
            )

            # Emit timeline event (best-effort)
            try:
                from modules.timeline.emitters import emit_summary_event
                emit_summary_event(db, new_summary, event_type="summary_generated", include_snapshot=False)
            except Exception as e:
                logger.debug("Could not emit timeline event for summary create: %s", e)

            # Update conversation metadata if this is a conversation summary
            # This is CRITICAL for preventing infinite summarization loops
            if request.subject_type == "conversation":
                _update_conversation_summarization_metadata(
                    db, int(request.subject_id), new_summary
                )

            # Queue ActivityPub Article publishing (best-effort)
            # Agent must have ap_auto_publish_summaries=True for this to actually publish
            if new_summary.generated_by_agent_id:
                try:
                    from modules.tasks.activitypub_tasks import publish_summary_to_activitypub
                    publish_summary_to_activitypub.delay(new_summary.id)
                    logger.debug(f"Queued ActivityPub Article for summary {new_summary.id}")
                except Exception as e:
                    logger.debug(f"Could not queue AP Article for summary: {e}")

            return {
                "success": True,
                "summary_id": new_summary.id,
                "action": "created",
                "version": 1,
                "subject_type": request.subject_type,
                "subject_id": request.subject_id,
                "title": request.title,
                "message": "Summary created successfully"
            }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to create summary for %s/%d: %s (issuer=%s, subject=%s)",
            request.subject_type if hasattr(request, 'subject_type') else 'unknown',
            request.subject_id if hasattr(request, 'subject_id') else 0,
            e,
            claims.get("iss"),
            claims.get("sub"),
            exc_info=True
        )
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to create summary"
        )
    finally:
        db.close()


@router.get("/conversation-status/{conversation_id}")
async def get_conversation_summarization_status(
    conversation_id: int,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
):
    """
    Read summarization status from conversation_metadata.summarization.
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})

        from modules.models import Conversation

        conv = (
            db.query(Conversation)
            .filter(Conversation.id == int(conversation_id), Conversation.ecosystem_id == int(ecosystem_id))
            .first()
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")

        meta = conv.conversation_metadata or {}
        status = meta.get("summarization") if isinstance(meta.get("summarization"), dict) else {}
        return {"success": True, "conversation_id": conv.id, "ecosystem_id": ecosystem_id, "status": status or {}}
    finally:
        db.close()


@router.put("/conversation-status/{conversation_id}")
async def upsert_conversation_summarization_status(
    conversation_id: int,
    request: ConversationSummarizationStatusUpsertRequest,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
):
    """
    Merge summarization status into conversation_metadata.summarization.
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        from modules.models import Conversation

        conv = (
            db.query(Conversation)
            .filter(Conversation.id == int(conversation_id), Conversation.ecosystem_id == int(ecosystem_id))
            .first()
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")

        meta = conv.conversation_metadata or {}
        smeta = meta.get("summarization") if isinstance(meta.get("summarization"), dict) else {}
        smeta = smeta or {}

        smeta_next = dict(smeta)
        for k, v in request.model_dump(exclude_none=True).items():
            smeta_next[k] = v

        # Safe-by-default: if a caller marks the summary up_to_date but doesn't supply the
        # message_count_at_summary, fill it from the conversation row to prevent message-based
        # cadence from repeatedly treating the conversation as "past the next milestone".
        if (
            smeta_next.get("status") == "up_to_date"
            and smeta_next.get("message_count_at_summary") is None
            and getattr(conv, "message_count", None) is not None
        ):
            try:
                smeta_next["message_count_at_summary"] = int(conv.message_count or 0)
            except Exception:
                pass

        smeta_next["last_checked_at"] = smeta_next.get("last_checked_at") or datetime.now(timezone.utc).isoformat()

        meta_next = dict(meta)
        meta_next["summarization"] = smeta_next
        conv.conversation_metadata = meta_next
        db.commit()
        return {"success": True, "conversation_id": conv.id, "ecosystem_id": ecosystem_id, "status": smeta_next}
    finally:
        db.close()


@router.get("/conversation-audit-status/{conversation_id}")
async def get_conversation_audit_status(
    conversation_id: int,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
):
    """
    Read audit status from conversation_metadata.audit.
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        from modules.models import Conversation

        conv = (
            db.query(Conversation)
            .filter(Conversation.id == int(conversation_id), Conversation.ecosystem_id == int(ecosystem_id))
            .first()
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")

        state = ensure_audit_state(conv.conversation_metadata, default_enabled=False, trigger_source="summarizer")
        return {
            "success": True,
            "conversation_id": conv.id,
            "ecosystem_id": ecosystem_id,
            "audit_status": state if state.get("enabled") else {},
        }
    finally:
        db.close()


@router.put("/conversation-audit-status/{conversation_id}")
async def upsert_conversation_audit_status(
    conversation_id: int,
    request: ConversationAuditStatusUpsertRequest,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
):
    """
    Merge audit status into conversation_metadata.audit.
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        from modules.models import Conversation

        conv = (
            db.query(Conversation)
            .filter(Conversation.id == int(conversation_id), Conversation.ecosystem_id == int(ecosystem_id))
            .first()
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")

        state = ensure_audit_state(conv.conversation_metadata, default_enabled=False, trigger_source="summarizer")
        state_next = dict(state)

        payload = request.model_dump(exclude_none=True)
        escalation = payload.pop("escalation", None)
        for k, v in payload.items():
            state_next[k] = v

        if escalation and isinstance(escalation, dict):
            escalations = state_next.get("escalations")
            if not isinstance(escalations, list):
                escalations = []
            escalations.append(
                {
                    "agent_slug": escalation.get("agent_slug"),
                    "task_id": escalation.get("task_id"),
                    "reason": escalation.get("reason"),
                    "created_at": escalation.get("created_at") or datetime.now(timezone.utc).isoformat(),
                }
            )
            state_next["escalations"] = escalations[-20:]

        state_next["updated_at"] = datetime.now(timezone.utc).isoformat()

        conv.conversation_metadata = merge_audit_state_into_metadata(conv.conversation_metadata, state_next)
        db.commit()
        return {
            "success": True,
            "conversation_id": conv.id,
            "ecosystem_id": ecosystem_id,
            "audit_status": state_next,
        }
    finally:
        db.close()


@router.post("/conversation-summary-update-artifact/{conversation_id}")
async def upsert_conversation_summary_update_artifact(
    conversation_id: int,
    request: ConversationSummaryUpdateArtifactRequest,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID"),
):
    """
    Create or update a single hidden Message in the conversation that contains a SummaryUpdate artifact.

    Also stores a copy of the latest artifact payload under conversation_metadata.summarization.update_artifact
    so the UI can surface it without fetching hidden messages.
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        from modules.models import Conversation, Summary, Message

        conv = (
            db.query(Conversation)
            .filter(Conversation.id == int(conversation_id), Conversation.ecosystem_id == int(ecosystem_id))
            .first()
        )
        if not conv:
            raise HTTPException(status_code=404, detail="Conversation not found")

        summary: Optional[Summary] = None
        if request.summary_id is not None:
            summary = db.query(Summary).filter(Summary.id == int(request.summary_id)).first()
        if summary is None:
            summary = (
                db.query(Summary)
                .filter(Summary.subject_type == "conversation", Summary.subject_id == conv.id)
                .first()
            )

        if summary is None:
            raise HTTPException(status_code=400, detail="No summary exists for this conversation")

        revision_suggested = bool(request.revision_suggested) if request.revision_suggested is not None else False
        revision_instructions = (request.revision_instructions or "").strip() or None

        artifact_payload = {
            "artifact_id": f"summary_update_conv_{conv.id}",
            "display_type": "summary_update",
            "version": "1.0",
            "title": "Conversation summary update",
            "description": "Status and revision guidance for the conversation summary.",
            "data": {
                "conversation_id": conv.id,
                "summary_id": summary.id,
                "summary_title": summary.title,
                "summary_version": summary.version,
                "summary_updated_at": summary.updated_at.isoformat() if summary.updated_at else None,
                "revision_suggested": revision_suggested,
                "revision_instructions": revision_instructions,
            },
            "metadata": {"ecosystem_id": int(ecosystem_id)},
            "priority": 0,
        }

        existing = (
            db.query(Message)
            .filter(Message.conversation_id == conv.id, Message.response_type == "SummaryUpdate:1.0")
            .order_by(Message.created_at.desc(), Message.id.desc())
            .first()
        )

        should_update = True
        if existing and isinstance(existing.message_metadata, dict):
            prev = existing.message_metadata.get("summary_update") if isinstance(existing.message_metadata.get("summary_update"), dict) else {}
            if prev:
                if (
                    prev.get("summary_id") == summary.id
                    and prev.get("summary_version") == summary.version
                    and prev.get("summary_title") == summary.title
                    and prev.get("revision_suggested") == revision_suggested
                    and (prev.get("revision_instructions") or None) == revision_instructions
                ):
                    should_update = False

        if existing is None:
            existing = Message(
                conversation_id=conv.id,
                sender="system",
                sender_type="system",
                role="system",
                content="",
                response_type="SummaryUpdate:1.0",
                artifacts=[artifact_payload],
                display_hints={"hide_in_transcript": True},
                message_metadata={
                    "summary_update": {
                        "summary_id": summary.id,
                        "summary_version": summary.version,
                        "summary_title": summary.title,
                        "revision_suggested": revision_suggested,
                        "revision_instructions": revision_instructions,
                    }
                },
            )
            db.add(existing)
        elif should_update:
            existing.artifacts = [artifact_payload]
            existing.display_hints = {"hide_in_transcript": True}
            mm = existing.message_metadata or {}
            if not isinstance(mm, dict):
                mm = {}
            mm["summary_update"] = {
                "summary_id": summary.id,
                "summary_version": summary.version,
                "summary_title": summary.title,
                "revision_suggested": revision_suggested,
                "revision_instructions": revision_instructions,
            }
            existing.message_metadata = mm

        # Update conversation metadata so UI can read without fetching hidden messages.
        meta = conv.conversation_metadata or {}
        smeta = meta.get("summarization") if isinstance(meta.get("summarization"), dict) else {}
        smeta = smeta or {}
        smeta_next = dict(smeta)
        smeta_next["update_artifact"] = artifact_payload
        smeta_next["summary_id"] = summary.id
        smeta_next["summary_version"] = summary.version
        smeta_next["summary_updated_at"] = summary.updated_at.isoformat() if summary.updated_at else None
        smeta_next["revision_suggested"] = revision_suggested
        smeta_next["revision_instructions"] = revision_instructions
        smeta_next["last_success_at"] = datetime.now(timezone.utc).isoformat()
        meta_next = dict(meta)
        meta_next["summarization"] = smeta_next
        conv.conversation_metadata = meta_next

        db.commit()
        return {
            "success": True,
            "conversation_id": conv.id,
            "ecosystem_id": ecosystem_id,
            "updated": should_update,
            "artifact": artifact_payload,
        }
    finally:
        db.close()


@router.get("/by-subject/{subject_type}/{subject_id}")
async def get_summary_internal(
    subject_type: str,
    subject_id: int,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID")
):
    """
    Retrieve a summary by subject type and ID (internal service access).
    
    Auth: JWT with any valid scope
    
    Returns:
        Summary data or {"found": false} if not exists
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        
        summary = db.query(Summary).filter(
            Summary.ecosystem_id == ecosystem_id,
            Summary.subject_type == subject_type,
            Summary.subject_id == subject_id
        ).first()
        
        if not summary:
            return {
                "found": False,
                "subject_type": subject_type,
                "subject_id": subject_id,
                "message": "No summary exists for this entity"
            }
        
        # Increment view count
        summary.view_count += 1
        summary.last_viewed_at = datetime.now(timezone.utc)
        db.commit()
        
        logger.info(
            "Retrieved summary %d for %s/%d by %s (ecosystem=%d)",
            summary.id,
            subject_type,
            subject_id,
            claims.get("sub"),
            ecosystem_id
        )
        
        return {
            "found": True,
            "summary_id": summary.id,
            "ecosystem_id": summary.ecosystem_id,
            "subject_type": summary.subject_type,
            "subject_id": summary.subject_id,
            "title": summary.title,
            "summary": summary.summary,
            "key_points": summary.key_points,
            "sentiment": summary.sentiment,
            "status": summary.status,
            "category": summary.category,
            "tags": summary.tags,
            "confidence": summary.confidence,
            "version": summary.version,
            "view_count": summary.view_count,
            "helpful_count": summary.helpful_count,
            "unhelpful_count": summary.unhelpful_count,
            "is_stale": summary.is_stale,
            "extended_data": summary.extended_data,
            "created_at": summary.created_at.isoformat() if summary.created_at else None,
            "updated_at": summary.updated_at.isoformat() if summary.updated_at else None
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to get summary for %s/%d: %s (issuer=%s, subject=%s)",
            subject_type,
            subject_id,
            e,
            claims.get("iss"),
            claims.get("sub"),
            exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to retrieve summary"
        )
    finally:
        db.close()


@router.get("/list")
async def list_summaries_internal(
    subject_type: Optional[str] = Query(None),
    status: Optional[str] = Query(None),
    category: Optional[str] = Query(None),
    sentiment: Optional[str] = Query(None),
    only_stale: bool = Query(False),
    limit: int = Query(20, ge=1, le=100),
    offset: int = Query(0, ge=0),
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID")
):
    """
    List summaries with optional filtering (internal service access).
    
    Auth: JWT with any valid scope
    
    Returns:
        Paginated list of summaries
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        
        # Build query
        query = db.query(Summary).filter(Summary.ecosystem_id == ecosystem_id)
        
        if subject_type:
            query = query.filter(Summary.subject_type == subject_type)
        
        if status:
            query = query.filter(Summary.status == status)
        
        if category:
            query = query.filter(Summary.category == category)
        
        if sentiment:
            query = query.filter(Summary.sentiment == sentiment)
        
        if only_stale:
            # Find stale summaries (expired or not updated in 7+ days for ongoing)
            now = datetime.now(timezone.utc)
            seven_days_ago = now - timedelta(days=7)
            query = query.filter(
                or_(
                    Summary.expires_at < now,
                    and_(
                        Summary.status == "ongoing",
                        Summary.updated_at < seven_days_ago
                    )
                )
            )
        
        # Get total count
        total_count = query.count()
        
        # Apply pagination
        summaries = query.order_by(Summary.updated_at.desc()).offset(offset).limit(limit).all()
        
        results = []
        for s in summaries:
            results.append({
                "summary_id": s.id,
                "subject_type": s.subject_type,
                "subject_id": s.subject_id,
                "title": s.title,
                "sentiment": s.sentiment,
                "status": s.status,
                "category": s.category,
                "confidence": s.confidence,
                "version": s.version,
                "is_stale": s.is_stale,
                "view_count": s.view_count,
                "helpful_count": s.helpful_count,
                "unhelpful_count": s.unhelpful_count,
                "updated_at": s.updated_at.isoformat() if s.updated_at else None
            })
        
        logger.info(
            "Listed %d summaries (total=%d) for %s (ecosystem=%d)",
            len(results),
            total_count,
            claims.get("sub"),
            ecosystem_id
        )
        
        return {
            "summaries": results,
            "total_count": total_count,
            "limit": limit,
            "offset": offset,
            "filters_applied": {
                "subject_type": subject_type,
                "status": status,
                "category": category,
                "sentiment": sentiment,
                "only_stale": only_stale
            }
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to list summaries: %s (issuer=%s, subject=%s)",
            e,
            claims.get("iss"),
            claims.get("sub"),
            exc_info=True
        )
        raise HTTPException(
            status_code=500,
            detail="Failed to list summaries"
        )
    finally:
        db.close()


class FeedbackRequest(BaseModel):
    """Request model for updating summary feedback"""
    feedback: str  # "helpful" or "unhelpful"


@router.post("/{summary_id}/feedback")
async def update_summary_feedback_internal(
    summary_id: int,
    request: FeedbackRequest,
    claims: dict = Depends(verify_internal_jwt),
    x_ecosystem_id: Optional[int] = Header(None, alias="X-Ecosystem-ID")
):
    """
    Record user feedback on summary quality (internal service access).
    
    Auth: JWT with any valid scope
    
    Returns:
        Updated feedback counts
    """
    db = SessionLocal()
    try:
        ecosystem_id = _extract_ecosystem_id(claims, {"X-Ecosystem-ID": x_ecosystem_id})
        
        summary = db.query(Summary).filter(
            Summary.id == summary_id,
            Summary.ecosystem_id == ecosystem_id
        ).first()
        
        if not summary:
            raise HTTPException(
                status_code=404,
                detail=f"Summary {summary_id} not found in this ecosystem"
            )
        
        if request.feedback.lower() == "helpful":
            summary.helpful_count += 1
        elif request.feedback.lower() == "unhelpful":
            summary.unhelpful_count += 1
        else:
            raise HTTPException(
                status_code=400,
                detail="feedback must be 'helpful' or 'unhelpful'"
            )
        
        db.commit()
        db.refresh(summary)
        
        logger.info(
            "Updated feedback for summary %d: %s by %s (ecosystem=%d)",
            summary_id,
            request.feedback,
            claims.get("sub"),
            ecosystem_id
        )
        
        return {
            "success": True,
            "summary_id": summary_id,
            "feedback": request.feedback,
            "helpful_count": summary.helpful_count,
            "unhelpful_count": summary.unhelpful_count,
            "message": f"Feedback recorded: {request.feedback}"
        }
    
    except HTTPException:
        raise
    except Exception as e:
        logger.error(
            "Failed to update feedback for summary %d: %s (issuer=%s, subject=%s)",
            summary_id,
            e,
            claims.get("iss"),
            claims.get("sub"),
            exc_info=True
        )
        db.rollback()
        raise HTTPException(
            status_code=500,
            detail="Failed to update feedback"
        )
    finally:
        db.close()

