# Privacy & Visibility Architecture: Community of Communities

> ⚠️ **Stale — superseded design draft (never implemented).** This 2025-10 proposal describes a visibility taxonomy (`unlisted / read-only / interactive / community / template`) that **never shipped**. The platform's actual access model is the ladder `private / participants / ecosystem / authenticated / public`, enforced in `modules/api/access.py` + `modules/permissions/access_policy.py`. For the current, code-verified model see [`docs/audit/ACCESS_CAPABILITY_MATRIX.md`](../../audit/ACCESS_CAPABILITY_MATRIX.md). Kept for history. *(See [`docs/audit/STALE_DOCS.md`](../../audit/STALE_DOCS.md).)*

## Executive Summary

This document defines a comprehensive privacy and visibility model for LaborForge that transforms it from a private multi-tenant platform into a "community of communities" where ecosystems can be shared, discovered, and interacted with while respecting privacy boundaries.

**Core Principle**: Every element in LaborForge should have explicit, granular visibility controls that allow ecosystem owners to share exactly what they want, how they want, with whom they want.

---

## 1. Visibility Levels Taxonomy

### 1.1 Primary Visibility States

| Level | Description | Discovery | Viewing | Interaction | Cloning/Forking |
|-------|-------------|-----------|---------|-------------|-----------------|
| **private** | Only ecosystem members | ❌ No | Members only | Members only | ❌ No |
| **unlisted** | Hidden from search, link-accessible | ❌ No | Anyone with link | Configurable | Configurable |
| **read-only** | Public viewing, no interaction | ✅ Yes | Anyone | ❌ No | Configurable |
| **interactive** | Public viewing + limited interaction | ✅ Yes | Anyone | Limited (configurable) | Configurable |
| **community** | Full public access with interaction | ✅ Yes | Anyone | Yes (rate-limited) | ✅ Yes (with attribution) |
| **template** | Optimized for cloning | ✅ Yes | Anyone | Demo only | ✅ Yes (encouraged) |
| **deprecated** | Historical/archived, view-only | ⚠️ Limited | Anyone | ❌ No | ❌ No |

### 1.2 Secondary Visibility Modifiers

- **discoverable**: Controls whether it appears in search/browse
- **indexable**: Controls search engine indexing (SEO)
- **forkable**: Can others clone/derive from this
- **attribution_required**: Must credit original when forking
- **commercial_use_allowed**: Can be used in commercial projects
- **modification_allowed**: Can forks be modified
- **verified**: Official/verified badge (granted by platform)
- **featured**: Highlighted in discovery (curated)

---

## 2. Ecosystem Element Privacy Matrix

### 2.1 Ecosystem-Level Privacy

```yaml
Ecosystem:
  visibility: [private, unlisted, read-only, interactive, community, template]
  
  # What's controllable:
  basic_info:
    - name
    - description
    - logo
    - tags
    - categories
    
  settings:
    discoverable: boolean           # Appears in search
    indexable: boolean              # SEO indexing
    show_member_count: boolean
    show_activity_metrics: boolean
    show_creation_date: boolean
    require_approval_to_join: boolean
    
  granular_visibility:
    agents: [inherit, custom]       # Can override per-agent
    conversations: [inherit, custom]
    documents: [inherit, custom]
    system_prompts: [inherit, custom]
    tools: [inherit, custom]
    settings: [private, members, public]
    
  interaction_permissions:
    chat_with_agents: [members, anyone, anyone_with_rate_limit]
    view_conversations: [members, authenticated, anyone]
    fork_ecosystem: boolean
    suggest_improvements: [members, authenticated, anyone]
    rate_and_review: [members, authenticated, anyone]
```

### 2.2 Agent-Level Privacy

```yaml
Agent:
  # Inherits ecosystem visibility by default, can override
  visibility: [inherit, private, unlisted, read-only, interactive, community]
  
  what_is_visible:
    name: always
    description: always
    capabilities: configurable
    instructions/system_prompt: [hidden, summary, full]
    tools_available: [hidden, names_only, full_descriptions]
    model_provider: [hidden, provider_only, full_details]
    performance_metrics: [hidden, basic, detailed]
    conversation_examples: [hidden, anonymized, full]
    
  interaction_permissions:
    chat_enabled: boolean
    chat_rate_limit: {requests_per_hour, requests_per_day}
    conversation_visibility: [private, logged_in, public]
    can_be_forked: boolean
    can_be_embedded: boolean        # Embed widget in external sites
    
  attribution:
    creator_visible: boolean
    ecosystem_visible: boolean
    creation_date_visible: boolean
    fork_count_visible: boolean
    usage_count_visible: boolean
```

### 2.3 Conversation-Level Privacy

```yaml
Conversation:
  # Most sensitive - defaults to private
  visibility: [private, ecosystem_members, authenticated, unlisted, public]
  
  granular_controls:
    messages:
      user_messages: [hidden, anonymized, full]
      agent_responses: [hidden, anonymized, full]
      tool_calls: [hidden, tool_names_only, full]
      artifacts: [hidden, summary, full]
      
    metadata:
      participant_names: [hidden, anonymized, usernames_only, full]
      timestamps: [hidden, relative, absolute]
      token_usage: [hidden, approximate, exact]
      model_used: [hidden, shown]
      
  sharing:
    share_link_enabled: boolean
    share_link_expires: timestamp | null
    share_link_password: string | null
    embeddable: boolean
    downloadable: [no, participants_only, anyone_with_link, public]
    
  use_cases:
    - private: Personal conversations, sensitive data
    - ecosystem_members: Team collaboration
    - unlisted: Share specific conversations via link
    - public: Demo conversations, showcases, tutorials
```

### 2.4 Document/Knowledge Base Privacy

```yaml
Document:
  visibility: [private, ecosystem, unlisted, public]
  
  controls:
    content_visible: boolean
    metadata_visible: boolean
    chunks_visible: boolean
    embedding_model_visible: boolean
    download_enabled: boolean
    
  use_cases:
    - private: Proprietary knowledge, internal docs
    - ecosystem: Team knowledge base
    - public: Open source docs, shared knowledge
```

### 2.5 System Prompt Privacy

```yaml
SystemPrompt:
  # Highly sensitive intellectual property
  visibility: [hidden, summary, partial, full]
  
  options:
    - hidden: No information shown
    - summary: "This agent is optimized for X and Y"
    - partial: Show framework, hide specifics
    - full: Complete prompt visible
    
  default: hidden  # Protect IP by default
```

### 2.6 Tool/MCP Server Privacy

```yaml
Tool:
  visibility: [private, ecosystem, public]
  
  what_is_visible:
    name: always_if_listed
    description: always_if_listed
    parameters: configurable
    implementation: [hidden, endpoint_only, full]
    usage_examples: configurable
    
  permissions:
    can_be_used_by: [ecosystem_only, authenticated, public]
    rate_limits: configured_per_visibility
    requires_approval: boolean
```

### 2.7 Memory/Reflection Privacy

```yaml
Memory:
  # Memories are always private to ecosystem by default
  visibility: [private, ecosystem, never_public]
  
  sharing:
    can_export: [owner_only, admins, members]
    can_be_used_in_forks: boolean (anonymized)
    
  note: "Memories contain sensitive learnings and should rarely be public"
```

---

## 3. Database Schema Changes

### 3.1 Core Privacy Tables

```sql
-- Ecosystem visibility and privacy
ALTER TABLE ecosystems ADD COLUMN visibility VARCHAR(20) DEFAULT 'private';
ALTER TABLE ecosystems ADD COLUMN visibility_config JSONB DEFAULT '{}'::jsonb;
ALTER TABLE ecosystems ADD COLUMN interaction_config JSONB DEFAULT '{}'::jsonb;
ALTER TABLE ecosystems ADD COLUMN discoverable BOOLEAN DEFAULT false;
ALTER TABLE ecosystems ADD COLUMN indexable BOOLEAN DEFAULT false;
ALTER TABLE ecosystems ADD COLUMN verified BOOLEAN DEFAULT false;
ALTER TABLE ecosystems ADD COLUMN featured BOOLEAN DEFAULT false;
ALTER TABLE ecosystems ADD COLUMN fork_enabled BOOLEAN DEFAULT false;
ALTER TABLE ecosystems ADD COLUMN attribution_required BOOLEAN DEFAULT true;
ALTER TABLE ecosystems ADD COLUMN commercial_use_allowed BOOLEAN DEFAULT false;
ALTER TABLE ecosystems ADD COLUMN view_count INTEGER DEFAULT 0;
ALTER TABLE ecosystems ADD COLUMN interaction_count INTEGER DEFAULT 0;
ALTER TABLE ecosystems ADD COLUMN fork_count INTEGER DEFAULT 0;
ALTER TABLE ecosystems ADD COLUMN forked_from_id INTEGER REFERENCES ecosystems(id);
ALTER TABLE ecosystems ADD COLUMN tags TEXT[] DEFAULT ARRAY[]::TEXT[];
ALTER TABLE ecosystems ADD COLUMN categories TEXT[] DEFAULT ARRAY[]::TEXT[];

CREATE INDEX idx_ecosystems_visibility ON ecosystems(visibility) WHERE discoverable = true;
CREATE INDEX idx_ecosystems_tags ON ecosystems USING GIN(tags);
CREATE INDEX idx_ecosystems_categories ON ecosystems USING GIN(categories);

-- Agent visibility and privacy
ALTER TABLE agents ADD COLUMN visibility VARCHAR(20) DEFAULT 'inherit';
ALTER TABLE agents ADD COLUMN visibility_config JSONB DEFAULT '{}'::jsonb;
ALTER TABLE agents ADD COLUMN interaction_config JSONB DEFAULT '{}'::jsonb;
ALTER TABLE agents ADD COLUMN chat_enabled BOOLEAN DEFAULT false;
ALTER TABLE agents ADD COLUMN chat_rate_limit JSONB DEFAULT '{"per_hour": 10, "per_day": 100}'::jsonb;
ALTER TABLE agents ADD COLUMN fork_enabled BOOLEAN DEFAULT false;
ALTER TABLE agents ADD COLUMN embed_enabled BOOLEAN DEFAULT false;
ALTER TABLE agents ADD COLUMN view_count INTEGER DEFAULT 0;
ALTER TABLE agents ADD COLUMN chat_count INTEGER DEFAULT 0;
ALTER TABLE agents ADD COLUMN fork_count INTEGER DEFAULT 0;
ALTER TABLE agents ADD COLUMN forked_from_id INTEGER REFERENCES agents(id);
ALTER TABLE agents ADD COLUMN public_description TEXT;
ALTER TABLE agents ADD COLUMN tags TEXT[] DEFAULT ARRAY[]::TEXT[];

CREATE INDEX idx_agents_visibility ON agents(visibility);
CREATE INDEX idx_agents_chat_enabled ON agents(chat_enabled) WHERE visibility != 'private';

-- Conversation visibility
ALTER TABLE conversations ADD COLUMN visibility VARCHAR(20) DEFAULT 'private';
ALTER TABLE conversations ADD COLUMN visibility_config JSONB DEFAULT '{}'::jsonb;
ALTER TABLE conversations ADD COLUMN share_link_token VARCHAR(64) UNIQUE;
ALTER TABLE conversations ADD COLUMN share_link_expires_at TIMESTAMP;
ALTER TABLE conversations ADD COLUMN share_link_password_hash VARCHAR(255);
ALTER TABLE conversations ADD COLUMN embeddable BOOLEAN DEFAULT false;
ALTER TABLE conversations ADD COLUMN view_count INTEGER DEFAULT 0;

CREATE INDEX idx_conversations_visibility ON conversations(visibility);
CREATE INDEX idx_conversations_share_token ON conversations(share_link_token) WHERE share_link_token IS NOT NULL;

-- Document visibility
ALTER TABLE documents ADD COLUMN visibility VARCHAR(20) DEFAULT 'private';
ALTER TABLE documents ADD COLUMN download_enabled BOOLEAN DEFAULT false;
ALTER TABLE documents ADD COLUMN view_count INTEGER DEFAULT 0;

CREATE INDEX idx_documents_visibility ON documents(visibility);
```

### 3.2 Community Feature Tables

```sql
-- Ecosystem followers/subscriptions
CREATE TABLE ecosystem_followers (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    notification_enabled BOOLEAN DEFAULT true,
    followed_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(ecosystem_id, user_id)
);

CREATE INDEX idx_ecosystem_followers_ecosystem ON ecosystem_followers(ecosystem_id);
CREATE INDEX idx_ecosystem_followers_user ON ecosystem_followers(user_id);

-- Ecosystem ratings and reviews
CREATE TABLE ecosystem_reviews (
    id SERIAL PRIMARY KEY,
    ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating INTEGER NOT NULL CHECK (rating >= 1 AND rating <= 5),
    title VARCHAR(255),
    review_text TEXT,
    helpful_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(ecosystem_id, user_id)
);

CREATE INDEX idx_ecosystem_reviews_ecosystem ON ecosystem_reviews(ecosystem_id);
CREATE INDEX idx_ecosystem_reviews_rating ON ecosystem_reviews(rating);

-- Agent ratings and reviews
CREATE TABLE agent_reviews (
    id SERIAL PRIMARY KEY,
    agent_id INTEGER NOT NULL REFERENCES agents(id) ON DELETE CASCADE,
    user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    rating INTEGER NOT NULL CHECK (rating >= 1 AND rating <= 5),
    review_text TEXT,
    use_case TEXT,
    performance_rating INTEGER CHECK (performance_rating >= 1 AND performance_rating <= 5),
    ease_of_use_rating INTEGER CHECK (ease_of_use_rating >= 1 AND ease_of_use_rating <= 5),
    helpful_count INTEGER DEFAULT 0,
    created_at TIMESTAMP DEFAULT NOW(),
    updated_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(agent_id, user_id)
);

CREATE INDEX idx_agent_reviews_agent ON agent_reviews(agent_id);
CREATE INDEX idx_agent_reviews_rating ON agent_reviews(rating);

-- Public interaction rate limiting
CREATE TABLE public_interaction_limits (
    id SERIAL PRIMARY KEY,
    identifier VARCHAR(255) NOT NULL,  -- IP address or user_id
    identifier_type VARCHAR(20) NOT NULL,  -- 'ip' or 'user'
    resource_type VARCHAR(50) NOT NULL,  -- 'agent_chat', 'ecosystem_view', etc.
    resource_id INTEGER NOT NULL,
    interaction_count INTEGER DEFAULT 0,
    window_start TIMESTAMP DEFAULT NOW(),
    window_end TIMESTAMP NOT NULL,
    UNIQUE(identifier, resource_type, resource_id, window_start)
);

CREATE INDEX idx_public_interaction_limits_lookup ON public_interaction_limits(identifier, resource_type, resource_id, window_end);

-- Ecosystem forks/derivatives
CREATE TABLE ecosystem_forks (
    id SERIAL PRIMARY KEY,
    original_ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id),
    forked_ecosystem_id INTEGER NOT NULL REFERENCES ecosystems(id),
    forked_by_user_id INTEGER NOT NULL REFERENCES users(id),
    fork_type VARCHAR(20) DEFAULT 'full',  -- 'full', 'partial', 'template'
    customizations JSONB DEFAULT '{}'::jsonb,
    forked_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(original_ecosystem_id, forked_ecosystem_id)
);

CREATE INDEX idx_ecosystem_forks_original ON ecosystem_forks(original_ecosystem_id);
CREATE INDEX idx_ecosystem_forks_forked ON ecosystem_forks(forked_ecosystem_id);

-- Agent forks/derivatives
CREATE TABLE agent_forks (
    id SERIAL PRIMARY KEY,
    original_agent_id INTEGER NOT NULL REFERENCES agents(id),
    forked_agent_id INTEGER NOT NULL REFERENCES agents(id),
    forked_by_user_id INTEGER NOT NULL REFERENCES users(id),
    customizations JSONB DEFAULT '{}'::jsonb,
    forked_at TIMESTAMP DEFAULT NOW(),
    UNIQUE(original_agent_id, forked_agent_id)
);

CREATE INDEX idx_agent_forks_original ON agent_forks(original_agent_id);
CREATE INDEX idx_agent_forks_forked ON agent_forks(forked_agent_id);

-- Public interaction analytics
CREATE TABLE public_interactions (
    id SERIAL PRIMARY KEY,
    resource_type VARCHAR(50) NOT NULL,  -- 'ecosystem', 'agent', 'conversation'
    resource_id INTEGER NOT NULL,
    interaction_type VARCHAR(50) NOT NULL,  -- 'view', 'chat', 'fork', 'rate', 'share'
    user_id INTEGER REFERENCES users(id),  -- null for anonymous
    identifier VARCHAR(255),  -- IP or session for anonymous
    metadata JSONB DEFAULT '{}'::jsonb,
    created_at TIMESTAMP DEFAULT NOW()
);

CREATE INDEX idx_public_interactions_resource ON public_interactions(resource_type, resource_id, interaction_type);
CREATE INDEX idx_public_interactions_user ON public_interactions(user_id) WHERE user_id IS NOT NULL;
CREATE INDEX idx_public_interactions_created ON public_interactions(created_at);
```

---

## 4. Permission Resolution Logic

### 4.1 Visibility Resolution Hierarchy

```python
def resolve_visibility(resource, viewer):
    """
    Determines what a viewer can see and do with a resource.
    
    Resolution order:
    1. Is viewer the owner? → Full access
    2. Is viewer an ecosystem admin? → Admin access
    3. Is viewer an ecosystem member? → Member access
    4. Check resource visibility settings
    5. Check parent ecosystem visibility (for nested resources)
    6. Check rate limits for public resources
    7. Return computed permissions
    """
    
    # Owner check
    if viewer.id == resource.owner_id:
        return PermissionSet(all=True)
    
    # Ecosystem admin check
    if viewer.is_admin_of(resource.ecosystem_id):
        return PermissionSet(
            view=True, edit=True, delete=True,
            manage_permissions=True
        )
    
    # Member check
    if viewer.is_member_of(resource.ecosystem_id):
        return PermissionSet(
            view=True,
            edit=resource.member_edit_enabled,
            interact=True
        )
    
    # Public visibility resolution
    if resource.visibility == 'private':
        return PermissionSet(none=True)
    
    elif resource.visibility == 'unlisted':
        # Requires direct link knowledge
        return PermissionSet(
            view=True,
            interact=resource.unlisted_interaction_enabled
        )
    
    elif resource.visibility == 'read-only':
        return PermissionSet(
            view=True,
            interact=False
        )
    
    elif resource.visibility == 'interactive':
        # Check rate limits
        if check_rate_limit(viewer, resource):
            return PermissionSet(
                view=True,
                interact=True,
                limited=True
            )
        else:
            return PermissionSet(
                view=True,
                interact=False,
                rate_limited=True
            )
    
    elif resource.visibility == 'community':
        if check_rate_limit(viewer, resource):
            return PermissionSet(
                view=True,
                interact=True,
                fork=resource.fork_enabled,
                rate=True
            )
        else:
            return PermissionSet(
                view=True,
                rate_limited=True
            )
    
    elif resource.visibility == 'template':
        return PermissionSet(
            view=True,
            interact=True,  # Demo mode
            fork=True,
            download=True
        )
    
    return PermissionSet(none=True)
```

### 4.2 Nested Resource Visibility

```python
def resolve_nested_visibility(child_resource, parent_resource, viewer):
    """
    For nested resources (e.g., Agent within Ecosystem),
    resolve visibility considering both levels.
    """
    
    # Child can't be more visible than parent
    if child_resource.visibility == 'inherit':
        return resolve_visibility(parent_resource, viewer)
    
    parent_perms = resolve_visibility(parent_resource, viewer)
    child_perms = resolve_visibility(child_resource, viewer)
    
    # Intersection of permissions
    return PermissionSet.intersect(parent_perms, child_perms)
```

---

## 5. UI/UX Implementation

### 5.1 Public Discovery Homepage (Root `/`)

```typescript
interface PublicHomepage {
  sections: [
    {
      title: "Featured Ecosystems"
      items: Ecosystem[]  // curated, featured=true
    },
    {
      title: "Recently Active"
      items: Ecosystem[]  // sorted by recent activity
    },
    {
      title: "Popular Agents"
      items: Agent[]  // high ratings, many interactions
    },
    {
      title: "Community Templates"
      items: Ecosystem[]  // visibility='template'
    },
    {
      title: "Browse by Category"
      categories: Category[]
    }
  ]
  
  search: {
    query: string
    filters: {
      visibility: string[]
      categories: string[]
      tags: string[]
      has_agents: boolean
      rating_min: number
      activity_level: string
    }
  }
}
```

### 5.2 Ecosystem Privacy Settings UI

```typescript
interface EcosystemPrivacySettings {
  basic: {
    visibility: 'private' | 'unlisted' | 'read-only' | 'interactive' | 'community' | 'template'
    discoverable: boolean  // Show in search
    indexable: boolean     // Allow search engines
    description: string    // Public description
    tags: string[]
    categories: string[]
  }
  
  granular: {
    agents: {
      default_visibility: 'inherit' | 'custom'
      show_list: boolean
      allow_individual_override: boolean
    }
    
    conversations: {
      default_visibility: 'private' | 'members' | 'unlisted' | 'public'
      allow_user_override: boolean
    }
    
    system_prompts: {
      visibility: 'hidden' | 'summary' | 'partial' | 'full'
    }
    
    documents: {
      default_visibility: 'private' | 'ecosystem' | 'public'
      download_enabled: boolean
    }
    
    tools: {
      show_available_tools: boolean
      allow_external_use: boolean
    }
    
    settings: {
      show_member_count: boolean
      show_activity_metrics: boolean
      show_creation_date: boolean
    }
  }
  
  interaction: {
    chat_with_agents: {
      enabled: boolean
      who_can_chat: 'members' | 'authenticated' | 'anyone'
      rate_limit: {
        per_hour: number
        per_day: number
      }
    }
    
    forking: {
      enabled: boolean
      require_attribution: boolean
      allow_commercial_use: boolean
      allow_modifications: boolean
    }
    
    community: {
      allow_ratings: boolean
      allow_reviews: boolean
      require_approval_to_join: boolean
      who_can_rate: 'members' | 'authenticated' | 'anyone'
    }
  }
  
  advanced: {
    custom_domain: string | null
    embed_widget_enabled: boolean
    api_access_enabled: boolean
    webhook_notifications: boolean
  }
}
```

### 5.3 Privacy Control Preview

```typescript
interface PrivacyPreview {
  // Show what different user types will see
  views: {
    owner: ResourceView
    admin: ResourceView
    member: ResourceView
    authenticated_user: ResourceView
    anonymous_visitor: ResourceView
  }
  
  warnings: string[]  // e.g., "Your system prompt will be visible"
  suggestions: string[]  // e.g., "Consider making this read-only first"
}
```

---

## 6. Rate Limiting Strategy

### 6.1 Public Interaction Rate Limits

```yaml
rate_limits:
  # Per IP address (anonymous users)
  anonymous:
    ecosystem_views:
      per_hour: 100
      per_day: 500
    
    agent_chats:
      per_hour: 10
      per_day: 50
    
    conversation_views:
      per_hour: 50
      per_day: 200
  
  # Per authenticated user
  authenticated:
    ecosystem_views:
      per_hour: 500
      per_day: 2000
    
    agent_chats:
      per_hour: 50
      per_day: 500
    
    conversation_views:
      per_hour: 200
      per_day: 1000
  
  # Ecosystem owners can set custom limits
  custom_limits:
    min_per_hour: 1
    max_per_hour: 1000
    default: 10
```

### 6.2 Rate Limit Implementation

```python
def check_rate_limit(identifier, resource_type, resource_id, window='hour'):
    """
    Check if identifier has exceeded rate limit for resource.
    Returns (allowed: bool, remaining: int, reset_at: timestamp)
    """
    
    # Get or create rate limit record
    limit_record = get_or_create_limit_record(
        identifier=identifier,
        resource_type=resource_type,
        resource_id=resource_id,
        window=window
    )
    
    # Get applicable limit
    limit = get_rate_limit_for_resource(resource_type, resource_id, identifier)
    
    # Check if within limit
    if limit_record.interaction_count < limit:
        limit_record.interaction_count += 1
        limit_record.save()
        return (True, limit - limit_record.interaction_count, limit_record.window_end)
    else:
        return (False, 0, limit_record.window_end)
```

---

## 7. Security Considerations

### 7.1 Data Sanitization for Public Views

```python
def sanitize_for_public_view(resource, visibility_config):
    """
    Remove sensitive data based on visibility settings.
    """
    
    sanitized = resource.copy()
    
    # Always remove
    del sanitized['internal_id']
    del sanitized['api_keys']
    del sanitized['credentials']
    del sanitized['private_settings']
    
    # Conditional removal
    if not visibility_config.get('show_system_prompt'):
        sanitized['instructions'] = "[Hidden for privacy]"
    
    if not visibility_config.get('show_tools'):
        sanitized['tools'] = []
    
    if not visibility_config.get('show_model_details'):
        sanitized['model'] = "[Hidden]"
        sanitized['provider'] = "[Hidden]"
    
    # Anonymize user references
    if visibility_config.get('anonymize_users'):
        sanitized['created_by'] = "Anonymous"
    
    return sanitized
```

### 7.2 Content Security

- **XSS Prevention**: Sanitize all user-generated content in public views
- **Injection Prevention**: Validate and escape all public-facing data
- **Rate Limiting**: Prevent abuse of public resources
- **Spam Prevention**: Monitor for spam in reviews and comments
- **CORS**: Properly configure CORS for embed widgets
- **CSP**: Content Security Policy for embedded content

### 7.3 Privacy Safeguards

- **PII Detection**: Scan for personally identifiable information before making public
- **Credential Scanning**: Never expose API keys, passwords, tokens
- **Audit Logging**: Log all access to public resources
- **Revocation**: Allow owners to immediately revoke public access
- **Takedown**: Support DMCA and abuse reporting

---

## 8. Implementation Roadmap

### Phase 1: Foundation (2-3 weeks)
1. Database schema updates
2. Permission resolution logic
3. Basic privacy models (private, unlisted, public)
4. Admin UI for privacy settings

### Phase 2: Public Discovery (2-3 weeks)
1. Public homepage redesign
2. Search and filtering
3. Ecosystem/agent cards
4. Basic rate limiting

### Phase 3: Interaction (3-4 weeks)
1. Public agent chat
2. Conversation sharing
3. Advanced rate limiting
4. Embed widgets

### Phase 4: Community (3-4 weeks)
1. Ratings and reviews
2. Following/subscribing
3. Forking and templates
4. Community analytics

### Phase 5: Advanced (4-6 weeks)
1. Custom domains
2. Monetization hooks
3. API access for public resources
4. Advanced moderation tools

---

## 9. Migration Strategy

### 9.1 Existing Ecosystems

```python
def migrate_existing_ecosystems():
    """
    All existing ecosystems default to 'private' with no disruption.
    Owners must explicitly opt-in to public visibility.
    """
    
    # Set all to private
    db.execute("""
        UPDATE ecosystems
        SET visibility = 'private',
            discoverable = false,
            indexable = false
        WHERE visibility IS NULL
    """)
    
    # Send notification to owners
    notify_owners_about_privacy_options()
```

### 9.2 Gradual Rollout

1. **Week 1**: Enable privacy settings for superusers only
2. **Week 2**: Enable for ecosystem admins (opt-in beta)
3. **Week 3**: Enable public homepage (no ecosystems visible yet)
4. **Week 4**: Allow first ecosystems to go public
5. **Week 5+**: Full rollout, monitoring, iteration

---

## 10. Open Questions & Decisions Needed

### 10.1 Questions for Discussion

1. **Monetization**: Should we allow paid access to premium ecosystems/agents?
2. **API Access**: Should public resources be API-accessible? What limits?
3. **Commercial Use**: Default policy for forks? Should owners decide?
4. **Moderation**: Who moderates public content? Automated + manual?
5. **Verification**: How do we verify official/high-quality ecosystems?
6. **Export/Import**: Should we support ecosystem export for migration?
7. **Versioning**: Do we need version control for public ecosystems?
8. **Analytics**: What analytics do we expose to ecosystem owners?

### 10.2 Design Decisions

- **Default Visibility**: New ecosystems are `private` by default
- **Attribution**: Always required for forks (can't be disabled)
- **Rate Limits**: Conservative defaults, allow owners to increase
- **Moderation**: Community reporting + AI scanning + manual review
- **SEO**: Indexable only if explicitly enabled
- **Forking**: Creates new ecosystem, not a clone (encourages customization)

---

## 11. Success Metrics

### 11.1 Adoption Metrics
- % of ecosystems that enable public visibility
- % of ecosystems with > 10 followers
- Number of unique visitors to public ecosystems
- Number of ecosystem forks

### 11.2 Engagement Metrics
- Public agent chats per day
- Average rating for public ecosystems
- Review submission rate
- Time spent on public ecosystem pages

### 11.3 Quality Metrics
- Average ecosystem rating
- % of ecosystems with complete documentation
- Abuse report rate (should be < 1%)
- User satisfaction scores

---

## 12. Conclusion

This privacy and visibility architecture transforms LaborForge into a true "community of communities" platform while respecting privacy boundaries. The key principles are:

1. **Explicit Consent**: Nothing is public unless explicitly made so
2. **Granular Control**: Fine-grained control over what's shared
3. **Progressive Disclosure**: Start private, gradually open up
4. **Attribution**: Always credit original creators
5. **Rate Limiting**: Prevent abuse while enabling access
6. **Quality**: Encourage high-quality public content

By implementing this system, LaborForge becomes a platform where:
- **Creators** can showcase their work and build reputation
- **Users** can discover and learn from community ecosystems
- **Organizations** can share templates and best practices
- **Everyone** maintains control over their privacy

---

**Next Steps**:
1. Review and discuss this architecture
2. Refine based on feedback
3. Create detailed technical specifications
4. Begin Phase 1 implementation
5. Iterate based on user feedback

**Document Version**: 1.0  
**Last Updated**: 2025-10-16  
**Status**: Draft for Review

