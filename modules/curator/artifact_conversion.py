"""
Shared conversion utilities for Curator artifacts.

These converters are used by both:
- `modules/curator/task_runner.py` (scheduled/background curator artifacts)
- `modules/services/contextual_artifacts_service.py` (on-demand contextual artifacts)
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from modules.utils import safe_str


def convert_contextual_artifact_to_structured(artifact: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """
    Convert ContextualArtifactsService artifact dict into the structured `messages.artifacts` format.

    Frontend expects artifact.display_type to be one of:

    Knowledge Artifacts:
    - definition: Term definitions with source attribution
    - content_link: Links to relevant ecosystem content with previews
    - reference: Academic or technical references with citations
    - keyword_match: Semantic matches from vector search
    - related_topic: Topics user might want to explore

    App Entity Artifacts:
    - agent: Reference to another agent that could help
    - ecosystem: Reference to relevant ecosystem
    - conversation: Link to related past conversation
    - document_ref: Reference to specific document
    - summary: Reference to existing summary
    - memory: Reference to agent memory
    - task: Reference to related task
    - workflow: Reference to useful workflow
    - social_post: Link to relevant social room post
    - analytics: Analytics/metrics snapshot
    - quick_action: Suggested action for user
    """
    display_type = safe_str(artifact.get("display_type")).strip()
    artifact_id = safe_str(artifact.get("artifact_id")).strip()
    title = safe_str(artifact.get("title")).strip() or "Context"
    content = safe_str(artifact.get("content"))
    description = safe_str(artifact.get("description"))
    source = safe_str(artifact.get("source"))
    source_url = safe_str(artifact.get("source_url"))
    source_type = safe_str(artifact.get("source_type"))
    source_id = artifact.get("source_id")
    access_level = safe_str(artifact.get("access_level")) or "public"
    relevance = artifact.get("relevance_score", 0.0)
    meta = artifact.get("metadata") if isinstance(artifact.get("metadata"), dict) else {}
    artifact_data = artifact.get("data") if isinstance(artifact.get("data"), dict) else {}

    if not artifact_id or not display_type:
        return None

    # Build data payload based on display type
    data: Dict[str, Any] = {}

    # === KNOWLEDGE ARTIFACTS ===
    if display_type == "definition":
        data = {
            "term": title,
            "definition": content,
            "source": source or None,
            "source_url": source_url or None,
        }
    elif display_type == "content_link":
        data = {
            "content_title": title,
            "content_preview": content or description,
            "url": source_url or meta.get("url") or artifact_data.get("url") or None,
            "content_type": meta.get("content_type") or artifact_data.get("content_type") or None,
            "category": meta.get("category") or artifact_data.get("category") or None,
            "thumbnail_url": meta.get("thumbnail_url") or artifact_data.get("thumbnail_url") or None,
        }
    elif display_type == "reference":
        data = {
            "source_title": title,
            "citation": content,
            "source_url": source_url or None,
            "author": meta.get("author") or artifact_data.get("author"),
            "date": meta.get("date") or artifact_data.get("date"),
            "publication": meta.get("publication") or artifact_data.get("publication"),
        }
    elif display_type == "keyword_match":
        data = {
            "document_title": title,
            "content_preview": content,
            "matched_keywords": meta.get("matched_keywords") or artifact_data.get("matched_keywords") or [],
            "similarity_score": meta.get("similarity_score") or artifact_data.get("similarity_score") or relevance or 0.0,
            "source_url": source_url or meta.get("source_url") or artifact_data.get("source_url") or None,
        }
    elif display_type == "related_topic":
        data = {
            "topic": title,
            "description": content or description,
            "explore_url": source_url or meta.get("explore_url") or artifact_data.get("explore_url") or None,
            "related_terms": meta.get("related_terms") or artifact_data.get("related_terms") or [],
        }

    # === APP ENTITY ARTIFACTS ===
    elif display_type == "agent":
        data = {
            "agent_id": source_id or artifact_data.get("agent_id"),
            "agent_name": title or artifact_data.get("agent_name"),
            "agent_slug": artifact_data.get("agent_slug"),
            "persona": content or description or artifact_data.get("persona"),
            "avatar_url": artifact_data.get("avatar_url"),
            "capabilities": artifact_data.get("capabilities") or [],
            "ecosystem_name": artifact_data.get("ecosystem_name"),
            "is_platform_agent": artifact_data.get("is_platform_agent", False),
            "is_available": artifact_data.get("is_available", True),
        }
    elif display_type == "ecosystem":
        data = {
            "ecosystem_id": source_id or artifact_data.get("ecosystem_id"),
            "ecosystem_name": title or artifact_data.get("ecosystem_name"),
            "ecosystem_slug": artifact_data.get("ecosystem_slug"),
            "description": content or description or artifact_data.get("description"),
            "logo_url": artifact_data.get("logo_url"),
            "member_count": artifact_data.get("member_count"),
            "agent_count": artifact_data.get("agent_count"),
            "is_public": artifact_data.get("is_public", True),
        }
    elif display_type == "conversation":
        data = {
            "conversation_id": source_id or artifact_data.get("conversation_id"),
            "title": title or artifact_data.get("title"),
            "agent_name": artifact_data.get("agent_name"),
            "agent_avatar_url": artifact_data.get("agent_avatar_url"),
            "message_count": artifact_data.get("message_count"),
            "last_message_preview": content or description or artifact_data.get("last_message_preview"),
            "created_at": artifact_data.get("created_at"),
            "status": artifact_data.get("status", "active"),
        }
    elif display_type == "document_ref":
        data = {
            "document_id": source_id or artifact_data.get("document_id"),
            "title": title or artifact_data.get("title"),
            "content_preview": content or description or artifact_data.get("content_preview"),
            "document_type": artifact_data.get("document_type"),
            "file_size": artifact_data.get("file_size"),
            "page_count": artifact_data.get("page_count"),
            "thumbnail_url": artifact_data.get("thumbnail_url"),
            "download_url": source_url or artifact_data.get("download_url"),
            "vectorized": artifact_data.get("vectorized", False),
            "chunk_count": artifact_data.get("chunk_count"),
        }
    elif display_type == "summary":
        data = {
            "summary_id": source_id or artifact_data.get("summary_id"),
            "title": title or artifact_data.get("title"),
            "summary_preview": content or description or artifact_data.get("summary_preview"),
            "source_type": source_type or artifact_data.get("source_type"),
            "source_id": artifact_data.get("source_id"),
            "created_at": artifact_data.get("created_at"),
            "word_count": artifact_data.get("word_count"),
        }
    elif display_type == "memory":
        data = {
            "memory_id": source_id or artifact_data.get("memory_id"),
            "title": title or artifact_data.get("title"),
            "memory_content": content or description or artifact_data.get("memory_content"),
            "memory_type": artifact_data.get("memory_type"),
            "agent_name": artifact_data.get("agent_name"),
            "importance": artifact_data.get("importance") or relevance,
            "created_at": artifact_data.get("created_at"),
        }
    elif display_type == "task":
        data = {
            "task_id": source_id or artifact_data.get("task_id"),
            "title": title or artifact_data.get("title"),
            "description": content or description or artifact_data.get("description"),
            "status": artifact_data.get("status"),
            "priority": artifact_data.get("priority"),
            "assigned_agent": artifact_data.get("assigned_agent"),
            "due_date": artifact_data.get("due_date"),
        }
    elif display_type == "workflow":
        data = {
            "workflow_id": source_id or artifact_data.get("workflow_id"),
            "workflow_name": title or artifact_data.get("workflow_name"),
            "description": content or description or artifact_data.get("description"),
            "workflow_type": artifact_data.get("workflow_type"),
            "step_count": artifact_data.get("step_count"),
            "estimated_duration": artifact_data.get("estimated_duration"),
            "trigger_url": source_url or artifact_data.get("trigger_url"),
        }
    elif display_type == "social_post":
        data = {
            "post_id": source_id or artifact_data.get("post_id"),
            "title": title or artifact_data.get("title"),
            "content_preview": content or description or artifact_data.get("content_preview"),
            "room_name": artifact_data.get("room_name"),
            "author_name": artifact_data.get("author_name"),
            "author_avatar_url": artifact_data.get("author_avatar_url"),
            "reaction_count": artifact_data.get("reaction_count"),
            "comment_count": artifact_data.get("comment_count"),
            "created_at": artifact_data.get("created_at"),
            "post_url": source_url or artifact_data.get("post_url"),
        }
    elif display_type == "analytics":
        data = {
            "title": title,
            "description": content or description,
            "metric_type": artifact_data.get("metric_type"),
            "current_value": artifact_data.get("current_value"),
            "previous_value": artifact_data.get("previous_value"),
            "change_percent": artifact_data.get("change_percent"),
            "time_range": artifact_data.get("time_range"),
            "chart_data": artifact_data.get("chart_data"),
            "dashboard_url": source_url or artifact_data.get("dashboard_url"),
        }
    elif display_type == "quick_action":
        data = {
            "action_label": title or artifact_data.get("action_label"),
            "action_description": content or description or artifact_data.get("action_description"),
            "action_type": artifact_data.get("action_type"),
            "action_url": source_url or artifact_data.get("action_url"),
            "action_payload": artifact_data.get("action_payload"),
            "icon": artifact_data.get("icon"),
            "confirmation_required": artifact_data.get("confirmation_required", False),
        }
    elif display_type == "status_brief":
        data = {
            "scope": artifact_data.get("scope", "platform"),
            "scope_label": artifact_data.get("scope_label") or title or "Operational brief",
            "status": artifact_data.get("status") or meta.get("status") or "warn",
            "summary": content or description or artifact_data.get("summary") or "",
            "generated_at": artifact_data.get("generated_at"),
            "cache_ttl_seconds": artifact_data.get("cache_ttl_seconds"),
            "capability_hints": artifact_data.get("capability_hints") or [],
            "key_metrics": artifact_data.get("key_metrics") or [],
            "highlights": artifact_data.get("highlights") or [],
            "notices": artifact_data.get("notices") or [],
            "actions": artifact_data.get("actions") or [],
            "awareness_label": artifact_data.get("awareness_label"),
        }

    # === UNKNOWN TYPE FALLBACK ===
    else:
        # Unknown contextual artifact types: store generic payload for debugging
        data = {
            "content": content,
            "description": description,
            "source": source or None,
            "source_url": source_url or None,
            "source_type": source_type or None,
            "source_id": source_id,
            # Include any artifact_data fields for extensibility
            **artifact_data,
        }

    return {
        "artifact_id": artifact_id,
        "display_type": display_type,
        "version": "1.0",
        "title": title,
        "data": data,
        "source_type": source_type or None,
        "source_id": source_id,
        "access_level": access_level,
        "metadata": {
            "source": "curator",
            "relevance_score": relevance,
            **(meta or {}),
        },
        "priority": int(meta.get("priority") or artifact_data.get("priority") or 0),
    }


