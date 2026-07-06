"""
Resource Reference Standardization System

Provides unified resource reference objects and enrichment functions
to ensure consistent resource linking across the entire application.

All resources (agents, conversations, tasks, memory, content, ecosystems)
are referenced through standardized ResourceReference objects that guarantee:
- display_name is always present (aliased if needed)
- url_path is always present (standardized URL pattern)
- slug is present for resources that have slugs (agents, ecosystems)
- summary is present if available

This eliminates inconsistencies in:
- URL building (slug vs ID patterns)
- Display name fallbacks
- Resource linking across components
"""

import logging
from typing import Dict, Any, Optional, Union, List, TYPE_CHECKING
from dataclasses import dataclass
from sqlalchemy.orm import Session

from modules.models import (
    Agent,
    Ecosystem,
    Conversation,
    Task,
    AgentMemory,
    Content,
    User,
    EcosystemDocument,
    Summary,
    Notification,
    AgentAvatar,
    EcosystemVectorCollection,
    Skill,
    JobTemplate,
    InternalProject,
)

logger = logging.getLogger(__name__)


def _coerce_resource_id(value: Any, label: str = "resource_id") -> Optional[int]:
    """
    Coerce a resource ID to an integer or None.
    
    Handles the common bug where JSON/YAML/HTTP parameters pass the string "None"
    instead of Python None, or pass stringified integers.
    
    Returns:
        int if valid integer value, None if null/missing/invalid
    """
    if value is None:
        return None
    if isinstance(value, bool):
        return int(value)
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        raw = value.strip()
        lowered = raw.lower()
        if lowered in ("", "none", "null", "undefined"):
            return None
        try:
            return int(raw)
        except ValueError:
            logger.warning("Invalid %s value '%s' (expected int/None); treating as None", label, value)
            return None
    try:
        return int(value)
    except (ValueError, TypeError):
        logger.warning("Invalid %s value '%s' (expected int/None); treating as None", label, value)
        return None


def _resolve_catalog_identifier(resource_type: str, resource_id: Union[int, str], db: Session):
    """Resolve a discovery-catalog entity to ``(identifier, display_name)``.

    ``identifier`` is the slug (skill/job) or key (project) used in the public
    ``/discover/...`` URL. Looks up by numeric id first, then by slug/key, so the
    caller can pass either. Returns ``(None, None)`` when the row is not found.
    """
    is_numeric = isinstance(resource_id, int) or (isinstance(resource_id, str) and resource_id.isdigit())
    if resource_type == "skill":
        row = db.query(Skill).filter(Skill.id == resource_id).first() if is_numeric else None
        if not row:
            row = db.query(Skill).filter(Skill.slug == str(resource_id)).first()
        return (row.slug, row.name) if row else (None, None)
    if resource_type == "job":
        row = db.query(JobTemplate).filter(JobTemplate.id == resource_id).first() if is_numeric else None
        if not row:
            row = db.query(JobTemplate).filter(JobTemplate.slug == str(resource_id)).first()
        return (row.slug, getattr(row, "display_name", None) or row.slug) if row else (None, None)
    if resource_type == "project":
        row = db.query(InternalProject).filter(InternalProject.id == resource_id).first() if is_numeric else None
        if not row:
            row = db.query(InternalProject).filter(InternalProject.key == str(resource_id)).first()
        return (row.key, row.name) if row else (None, None)
    return (None, None)


@dataclass
class ResourceReference:
    """
    Unified resource reference with guaranteed fields.
    
    All resources should be referenced through this class to ensure
    consistency in display names, URLs, and linking.
    """
    resource_type: str  # 'agent', 'conversation', 'task', 'memory', 'content', 'document', 'summary', 'notification', 'avatar', 'collection', 'ecosystem', 'user', 'workflow'
    resource_id: Union[int, str]  # ID or slug depending on type
    display_name: str  # Always present (aliased if needed)
    slug: Optional[str] = None  # Present for agents/ecosystems, None for others
    summary: Optional[str] = None  # Present if available, None otherwise
    url_path: str = ""  # Standardized URL path (relative, without /ecosystem/{slug} prefix)
    
    def to_dict(self) -> Dict[str, Any]:
        """Convert to dictionary for JSON serialization."""
        return {
            "type": self.resource_type,
            "id": self.resource_id,
            "displayName": self.display_name,
            "slug": self.slug,
            "summary": self.summary,
            "urlPath": self.url_path,
            "mcpUri": self.to_mcp_uri(),
        }

    def to_mcp_uri(self) -> str:
        """
        Emit the canonical MCP resource URI for this reference.

        Format: ``lf://entity/{resource_type}/{identifier}``

        Prefers `slug` when available (agents/ecosystems have stable slugs),
        falling back to `resource_id`. The URI is stable across renames of
        the display name but not across slug changes, which matches
        user expectations (slug IS the long-lived identifier).

        MCP clients dereference this via ``resources/read`` on a server
        that registers the ``lf://entity/{resource_type}/{resource_id}``
        template handler (see plan phase 2).
        """
        identifier = self.slug if self.slug else self.resource_id
        return f"lf://entity/{self.resource_type}/{identifier}"


def get_resource_display_name(
    resource_type: str,
    resource_id: Union[int, str],
    db: Session,
    fallback: Optional[str] = None
) -> str:
    """
    Get display name for any resource type with fallbacks.
    
    Args:
        resource_type: Type of resource ('agent', 'conversation', 'task', etc.)
        resource_id: ID or slug of the resource
        db: Database session
        fallback: Optional fallback string if resource not found
        
    Returns:
        Display name with fallback chain:
        - Agents: Use name
        - Conversations: Use title or "Conversation #{id}"
        - Tasks: Use description or "Task #{id}"
        - Memory: Use category or "Memory #{id}"
        - Content: Use title or filename or "Content #{id}"
        - Ecosystems: Use name
        - Users: Use username or "User #{id}"
    """
    try:
        # Coerce resource_id for types that expect integer IDs.
        # This prevents the common bug where JSON/YAML passes the string "None" instead of Python None.
        integer_id_types = {"summary", "document", "notification", "avatar", "collection", "content", "memory", "conversation"}
        if resource_type in integer_id_types:
            coerced_id = _coerce_resource_id(resource_id, f"{resource_type}_id")
            if coerced_id is None:
                return fallback or f"{resource_type.title()} (unknown)"
            resource_id = coerced_id
        
        if resource_type == "agent":
            agent = db.query(Agent).filter(Agent.id == resource_id).first()
            if agent:
                return agent.name
            # Try by slug
            agent = db.query(Agent).filter(Agent.slug == resource_id).first()
            if agent:
                return agent.name
            return fallback or f"Agent #{resource_id}"
        
        elif resource_type == "conversation":
            conversation = db.query(Conversation).filter(Conversation.id == resource_id).first()
            if conversation:
                if conversation.title:
                    return conversation.title
                return f"Conversation #{resource_id}"
            return fallback or f"Conversation #{resource_id}"
        
        elif resource_type == "task":
            task = None
            # Check if resource_id is a string (task_id) or integer (id)
            if isinstance(resource_id, str):
                # Try by task_id (UUID string) first for string IDs
                task = db.query(Task).filter(Task.task_id == resource_id).first()
            else:
                # Try by id (integer) first for integer IDs
                try:
                    task = db.query(Task).filter(Task.id == resource_id).first()
                except (ValueError, TypeError):
                    # If resource_id can't be converted to int, try task_id
                    task = db.query(Task).filter(Task.task_id == str(resource_id)).first()
            
            if task:
                if task.description:
                    # Truncate long descriptions
                    desc = task.description
                    if len(desc) > 80:
                        return desc[:80] + "..."
                    return desc
                return f"Task #{resource_id}"
            
            # Fallback: try the other field if first attempt didn't find it
            if isinstance(resource_id, str):
                # Already tried task_id, now try id (if it's numeric)
                try:
                    numeric_id = int(resource_id)
                    task = db.query(Task).filter(Task.id == numeric_id).first()
                except (ValueError, TypeError):
                    pass
            else:
                # Already tried id, now try task_id
                task = db.query(Task).filter(Task.task_id == str(resource_id)).first()
            
            if task:
                if task.description:
                    desc = task.description
                    if len(desc) > 80:
                        return desc[:80] + "..."
                    return desc
                return f"Task {str(resource_id)[:8]}..."
            return fallback or f"Task #{resource_id}"
        
        elif resource_type == "memory":
            memory = db.query(AgentMemory).filter(AgentMemory.memory_id == resource_id).first()
            if memory:
                if memory.memory_category:
                    return f"Memory: {memory.memory_category}"
                return f"Memory #{resource_id}"
            return fallback or f"Memory #{resource_id}"
        
        elif resource_type == "content":
            content = db.query(Content).filter(Content.id == resource_id).first()
            if content:
                if content.filename:
                    return content.filename
                return f"Content #{resource_id}"
            return fallback or f"Content #{resource_id}"

        elif resource_type == "document":
            document = db.query(EcosystemDocument).filter(EcosystemDocument.id == resource_id).first()
            if document:
                return document.filename or document.title or f"Document #{resource_id}"
            return fallback or f"Document #{resource_id}"

        elif resource_type == "summary":
            summary = db.query(Summary).filter(Summary.id == resource_id).first()
            if summary:
                return summary.title or f"Summary #{resource_id}"
            return fallback or f"Summary #{resource_id}"

        elif resource_type == "notification":
            notification = db.query(Notification).filter(Notification.id == resource_id).first()
            if notification:
                return notification.title or f"Notification #{resource_id}"
            return fallback or f"Notification #{resource_id}"

        elif resource_type == "avatar":
            avatar = db.query(AgentAvatar).filter(AgentAvatar.id == resource_id).first()
            if avatar:
                return f"Avatar: {avatar.avatar_type}" if avatar.avatar_type else f"Avatar #{resource_id}"
            return fallback or f"Avatar #{resource_id}"

        elif resource_type == "collection":
            collection = db.query(EcosystemVectorCollection).filter(EcosystemVectorCollection.id == resource_id).first()
            if collection:
                return collection.collection_name or f"Collection #{resource_id}"
            return fallback or f"Collection #{resource_id}"
        
        elif resource_type == "ecosystem":
            ecosystem = db.query(Ecosystem).filter(Ecosystem.id == resource_id).first()
            if ecosystem:
                return ecosystem.name
            # Try by slug
            ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == resource_id).first()
            if ecosystem:
                return ecosystem.name
            return fallback or f"Ecosystem #{resource_id}"
        
        elif resource_type == "user":
            user = db.query(User).filter(User.id == resource_id).first()
            if user:
                if user.username:
                    return user.username
                return f"User #{resource_id}"
            return fallback or f"User #{resource_id}"

        elif resource_type in ("skill", "job", "project"):
            _identifier, name = _resolve_catalog_identifier(resource_type, resource_id, db)
            if name:
                return name
            return fallback or f"{resource_type.title()} #{resource_id}"

        else:
            return fallback or f"{resource_type.title()} #{resource_id}"
    
    except Exception as e:
        logger.warning(f"Error getting display name for {resource_type} {resource_id}: {e}")
        return fallback or f"{resource_type.title()} #{resource_id}"


def build_resource_url(
    resource_type: str,
    resource_id: Union[int, str],
    ecosystem_slug: str,
    use_slug: bool = False
) -> str:
    """
    Build standardized URL path for any resource type.
    
    Returns relative URL path (without /ecosystem/{slug} prefix).
    The frontend will prepend the ecosystem slug.
    
    Args:
        resource_type: Type of resource
        resource_id: ID or slug of the resource
        ecosystem_slug: Ecosystem slug for URL construction
        use_slug: Whether to use slug in URL (for agents/ecosystems)
        
    Returns:
        Relative URL path like:
        - "agent/{slug}" for agents
        - "conversation/{slug}" for conversations
        - "workflows/{slug}" for workflows
        - "social/{post_slug}" for social posts
        - "tasks?task={task_id}" for tasks (UUID string)
        - "content/{id}" for content
        - "memories?memory={memory_id}" for memory (UUID string)
    """
    if resource_type == "agent":
        if use_slug and isinstance(resource_id, str):
            return f"agent/{resource_id}"
        return f"agent/{resource_id}"
    
    elif resource_type == "conversation":
        return f"conversation/{resource_id}"
    
    elif resource_type == "task":
        # Tasks use query parameter with numeric ID
        return f"tasks?task={resource_id}"
    
    elif resource_type == "memory":
        # Memory uses query parameter with UUID string
        return f"memories?memory={resource_id}"
    
    elif resource_type == "content":
        return f"content/{resource_id}"

    elif resource_type == "document":
        # Plan: map documents to content pages (document id used)
        return f"content/{resource_id}"

    elif resource_type == "summary":
        return f"summaries/{resource_id}"

    elif resource_type == "notification":
        return f"notifications/{resource_id}"

    elif resource_type == "collection":
        return f"vector-db/collections/{resource_id}"
    
    elif resource_type == "ecosystem":
        return ""  # Ecosystem is the base path
    
    elif resource_type == "user":
        return f"users/{resource_id}"
    
    elif resource_type == "workflow":
        return f"workflows/{resource_id}"

    # Catalog entities whose only detail surface is the public discovery shell.
    # These return ABSOLUTE paths (leading slash) — see the create_resource_reference
    # docstring for the absolute-vs-relative url_path convention. resource_id here is
    # the slug (skill/job) or key (project), supplied by create_resource_reference.
    elif resource_type == "skill":
        return f"/discover/skills/{resource_id}"

    elif resource_type == "job":
        return f"/discover/jobs/{resource_id}"

    elif resource_type == "project":
        return f"/discover/projects/{resource_id}"

    elif resource_type == "avatar":
        # Avatar URLs require agent slug; computed in create_resource_reference()
        return f"avatar/{resource_id}"

    else:
        logger.warning(f"Unknown resource type for URL building: {resource_type}")
        return f"{resource_type}/{resource_id}"


def create_resource_reference(
    resource_type: str,
    resource_id: Union[int, str],
    db: Session,
    ecosystem_slug: Optional[str] = None,
    display_name: Optional[str] = None,
    slug: Optional[str] = None,
    summary: Optional[str] = None
) -> Optional[ResourceReference]:
    """
    Create a ResourceReference object for a resource.
    
    Args:
        resource_type: Type of resource
        resource_id: ID or slug of the resource
        db: Database session
        ecosystem_slug: Ecosystem slug (required for URL building)
        display_name: Optional display name (will be fetched if not provided)
        slug: Optional slug (will be fetched for agents/ecosystems if not provided)
        summary: Optional summary
        
    Returns:
        ResourceReference object or None if resource not found

    URL convention:
        ``url_path`` is normally *relative* and ecosystem-scoped — callers prepend
        ``/ecosystem/{slug}/``. Discovery-catalog types (skill/job/project) instead
        return an *absolute* path (leading ``/``, e.g. ``/discover/skills/{slug}``)
        because their only detail surface is the public discovery shell. Callers
        that build navigable links should treat a leading ``/`` as already-absolute
        and NOT prepend the ecosystem prefix.
    """
    try:
        # Coerce resource_id for types that expect integer IDs.
        # This prevents the common bug where JSON/YAML passes the string "None" instead of Python None,
        # which causes SQL errors like: WHERE summaries.id = 'None'
        integer_id_types = {"summary", "document", "notification", "avatar", "collection", "content", "memory", "conversation"}
        if resource_type in integer_id_types:
            coerced_id = _coerce_resource_id(resource_id, f"{resource_type}_id")
            if coerced_id is None:
                logger.debug("Resource ID '%s' coerced to None for type '%s'; returning None", resource_id, resource_type)
                return None
            resource_id = coerced_id
        
        # Get display name if not provided
        if not display_name:
            display_name = get_resource_display_name(resource_type, resource_id, db)
        
        # Get slug for resources that have slugs
        if resource_type in ["agent", "ecosystem"] and not slug:
            if resource_type == "agent":
                agent = db.query(Agent).filter(Agent.id == resource_id).first()
                if not agent:
                    agent = db.query(Agent).filter(Agent.slug == resource_id).first()
                if agent:
                    slug = agent.slug
                    if not display_name:
                        display_name = agent.name
            elif resource_type == "ecosystem":
                ecosystem = db.query(Ecosystem).filter(Ecosystem.id == resource_id).first()
                if not ecosystem:
                    ecosystem = db.query(Ecosystem).filter(Ecosystem.slug == resource_id).first()
                if ecosystem:
                    slug = ecosystem.slug
                    if not display_name:
                        display_name = ecosystem.name

        # Discovery-catalog entities link by slug (skill/job) or key (project).
        catalog_identifier = None
        if resource_type in ("skill", "job", "project"):
            catalog_identifier, catalog_name = _resolve_catalog_identifier(resource_type, resource_id, db)
            if catalog_identifier is None:
                logger.debug("Catalog %s '%s' not found; returning None", resource_type, resource_id)
                return None
            if resource_type in ("skill", "job") and not slug:
                slug = catalog_identifier
            if catalog_name and (not display_name or display_name.startswith(f"{resource_type.title()} #")):
                display_name = catalog_name

        # Get summary if not provided and resource supports it
        if summary is None:
            if resource_type == "conversation":
                conversation = db.query(Conversation).filter(Conversation.id == resource_id).first()
                if conversation and conversation.title:
                    summary = conversation.title
            elif resource_type == "task":
                task = None
                # Check if resource_id is a string (task_id) or integer (id)
                if isinstance(resource_id, str):
                    # Try by task_id (UUID string) first for string IDs
                    task = db.query(Task).filter(Task.task_id == resource_id).first()
                else:
                    # Try by id (integer) first for integer IDs
                    try:
                        task = db.query(Task).filter(Task.id == resource_id).first()
                    except (ValueError, TypeError):
                        # If resource_id can't be converted to int, try task_id
                        task = db.query(Task).filter(Task.task_id == str(resource_id)).first()
                
                # Fallback: try the other field if first attempt didn't find it
                if not task:
                    if isinstance(resource_id, str):
                        # Already tried task_id, now try id (if it's numeric)
                        try:
                            numeric_id = int(resource_id)
                            task = db.query(Task).filter(Task.id == numeric_id).first()
                        except (ValueError, TypeError):
                            pass
                    else:
                        # Already tried id, now try task_id
                        task = db.query(Task).filter(Task.task_id == str(resource_id)).first()
                
                if task and task.description:
                    summary = task.description
            elif resource_type == "memory":
                memory = db.query(AgentMemory).filter(AgentMemory.memory_id == resource_id).first()
                if memory and memory.content:
                    # Truncate long content
                    if len(memory.content) > 200:
                        summary = memory.content[:200] + "..."
                    else:
                        summary = memory.content
            elif resource_type == "content":
                content = db.query(Content).filter(Content.id == resource_id).first()
                if content:
                    summary = content.filename
        
        # Build URL path
        # Special case: avatars need the agent slug in the URL path
        if resource_type == "avatar":
            avatar = db.query(AgentAvatar).filter(AgentAvatar.id == resource_id).first()
            if avatar:
                agent = db.query(Agent).filter(Agent.id == avatar.agent_id).first()
                agent_identifier = agent.slug if agent and agent.slug else str(avatar.agent_id)
                url_path = f"agent/{agent_identifier}/avatar"
                if not display_name:
                    display_name = f"Avatar: {avatar.avatar_type}" if avatar.avatar_type else f"Avatar #{resource_id}"
            else:
                url_path = build_resource_url(resource_type, resource_id, ecosystem_slug or "", use_slug=False)
        elif resource_type in ("skill", "job", "project"):
            # Absolute /discover/... path keyed by slug (skill/job) or key (project).
            url_path = build_resource_url(resource_type, catalog_identifier, ecosystem_slug or "")
        else:
            use_slug_for_url = resource_type in ["agent", "ecosystem"] and slug is not None
            url_path = build_resource_url(
                resource_type,
                slug if use_slug_for_url else resource_id,
                ecosystem_slug or "",
                use_slug=use_slug_for_url
            )
        
        return ResourceReference(
            resource_type=resource_type,
            resource_id=resource_id,
            display_name=display_name,
            slug=slug,
            summary=summary,
            url_path=url_path
        )
    
    except Exception as e:
        logger.error(f"Error creating resource reference for {resource_type} {resource_id}: {e}")
        return None


def enrich_event_with_resource_refs(
    event: Any,  # AgentEvent model
    db: Session,
    ecosystem_slug: Optional[str] = None
) -> Dict[str, Any]:
    """
    Enrich event metadata with standardized resource references.
    
    Args:
        event: AgentEvent model instance
        db: Database session
        ecosystem_slug: Ecosystem slug (will be fetched if not provided)
        
    Returns:
        Dictionary with resource references:
        - agent_ref: ResourceReference (if agent_id present)
        - ecosystem_ref: ResourceReference (always present)
        - conversation_ref: ResourceReference (if applicable)
        - task_ref: ResourceReference (if applicable)
        - memory_ref: ResourceReference (if applicable)
        - content_ref: ResourceReference (if applicable)
    """
    refs = {}
    
    # Get ecosystem slug if not provided
    if not ecosystem_slug and event.ecosystem_id:
        ecosystem = db.query(Ecosystem).filter(Ecosystem.id == event.ecosystem_id).first()
        if ecosystem:
            ecosystem_slug = ecosystem.slug
    
    # Ecosystem reference (always present)
    if event.ecosystem_id:
        ecosystem_ref = create_resource_reference(
            "ecosystem",
            event.ecosystem_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if ecosystem_ref:
            refs["ecosystem"] = ecosystem_ref.to_dict()
    
    # Agent reference
    if event.agent_id:
        agent_ref = create_resource_reference(
            "agent",
            event.agent_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if agent_ref:
            refs["agent"] = agent_ref.to_dict()
    
    # Conversation reference (from metadata or source)
    metadata = event.event_metadata or {}
    if metadata.get("conversation_id"):
        conversation_ref = create_resource_reference(
            "conversation",
            metadata["conversation_id"],
            db,
            ecosystem_slug=ecosystem_slug
        )
        if conversation_ref:
            refs["conversation"] = conversation_ref.to_dict()
    
    # Task reference (from source_id or metadata)
    if event.source_type == "task" and event.source_id:
        task_ref = create_resource_reference(
            "task",
            event.source_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if task_ref:
            refs["task"] = task_ref.to_dict()
    elif metadata.get("task_id"):
        # Try to find task by task_id (UUID string)
        task = db.query(Task).filter(Task.task_id == metadata["task_id"]).first()
        if task:
            task_ref = create_resource_reference(
                "task",
                task.id,  # Use numeric ID for URL
                db,
                ecosystem_slug=ecosystem_slug
            )
            if task_ref:
                refs["task"] = task_ref.to_dict()
    
    # Memory reference
    if metadata.get("memory_id"):
        memory_ref = create_resource_reference(
            "memory",
            metadata["memory_id"],
            db,
            ecosystem_slug=ecosystem_slug
        )
        if memory_ref:
            refs["memory"] = memory_ref.to_dict()
    
    # Document reference
    if event.source_type == "document" and event.source_id:
        document_ref = create_resource_reference(
            "document",
            event.source_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if document_ref:
            refs["document"] = document_ref.to_dict()
    elif metadata.get("document_id"):
        document_ref = create_resource_reference(
            "document",
            metadata.get("document_id"),
            db,
            ecosystem_slug=ecosystem_slug
        )
        if document_ref:
            refs["document"] = document_ref.to_dict()

    # Content reference
    if event.source_type == "content" and event.source_id:
        content_ref = create_resource_reference(
            "content",
            event.source_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if content_ref:
            refs["content"] = content_ref.to_dict()
    elif metadata.get("content_id"):
        content_ref = create_resource_reference(
            "content",
            metadata.get("content_id"),
            db,
            ecosystem_slug=ecosystem_slug
        )
        if content_ref:
            refs["content"] = content_ref.to_dict()

    # Summary reference
    if event.source_type == "summary" and event.source_id:
        summary_ref = create_resource_reference(
            "summary",
            event.source_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if summary_ref:
            refs["summary"] = summary_ref.to_dict()
    elif metadata.get("summary_id"):
        summary_ref = create_resource_reference(
            "summary",
            metadata.get("summary_id"),
            db,
            ecosystem_slug=ecosystem_slug
        )
        if summary_ref:
            refs["summary"] = summary_ref.to_dict()

    # Notification reference
    if event.source_type == "notification" and event.source_id:
        notification_ref = create_resource_reference(
            "notification",
            event.source_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if notification_ref:
            refs["notification"] = notification_ref.to_dict()
    elif metadata.get("notification_id"):
        notification_ref = create_resource_reference(
            "notification",
            metadata.get("notification_id"),
            db,
            ecosystem_slug=ecosystem_slug
        )
        if notification_ref:
            refs["notification"] = notification_ref.to_dict()

    # Avatar reference
    if event.source_type == "agent_avatar" and event.source_id:
        avatar_ref = create_resource_reference(
            "avatar",
            event.source_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if avatar_ref:
            refs["avatar"] = avatar_ref.to_dict()
    elif metadata.get("avatar_id"):
        avatar_ref = create_resource_reference(
            "avatar",
            metadata.get("avatar_id"),
            db,
            ecosystem_slug=ecosystem_slug
        )
        if avatar_ref:
            refs["avatar"] = avatar_ref.to_dict()

    # Collection reference (vector collection)
    collection_id = metadata.get("collection_id") or metadata.get("vector_collection_id")
    if collection_id:
        collection_ref = create_resource_reference(
            "collection",
            collection_id,
            db,
            ecosystem_slug=ecosystem_slug
        )
        if collection_ref:
            refs["collection"] = collection_ref.to_dict()
    
    return refs


def get_event_display_name(event: Any) -> str:
    """
    Get display name for an event with fallback chain.
    
    Args:
        event: AgentEvent model instance
        
    Returns:
        Display name with fallback:
        1. event.title (if present)
        2. event.summary truncated (if present)
        3. event.event_type formatted
    """
    if event.title:
        return event.title
    
    if event.summary:
        # Truncate long summaries
        if len(event.summary) > 80:
            return event.summary[:80] + "..."
        return event.summary
    
    # Fallback to event type formatted
    return event.event_type.replace("_", " ").title()

